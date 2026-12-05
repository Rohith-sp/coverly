"""Background sync: rebuild a user's sessions and mirror them to Google Calendar (one way).

Triggered after schedule changes (debounced via `user_prefs.sync_due_at`) and by the minute loop
(`reminders.loop`). A due sync is claimed with one atomic UPDATE, so several workers never run
the same user's sync twice. No DB connection is held across a network call. Failures are
recorded on `google_accounts` and never raised to request handlers.
"""

import asyncio
import logging
from datetime import UTC, datetime, timedelta

import httpx
from fastapi import FastAPI

import db
import gcal
import sessions
import study
from config import get_settings

log = logging.getLogger(__name__)
RESYNC_EVERY = timedelta(hours=1)  # pick up new busy times on the user's calendar
_pending: dict[str, asyncio.Task[None]] = {}


def load_account(conn: db.Connection, ukey: str) -> db.Row | None:
    return conn.execute(
        "SELECT user_key, refresh_token_enc, calendar_id, scope, sync_status, sync_error,"
        " last_sync_at FROM google_accounts WHERE user_key=?",
        (ukey,),
    ).fetchone()


def _set_status(ukey: str, status: str, error: str | None, now: datetime) -> None:
    conn = db.connect()
    try:
        conn.execute(
            "UPDATE google_accounts SET sync_status=?, sync_error=?, last_sync_at=?"
            " WHERE user_key=?",
            (status, error, db.utc_param(conn, now), ukey),
        )
        conn.commit()
    finally:
        conn.close()


async def _ensure_calendar(
    http: httpx.AsyncClient, token: str, ukey: str, account: db.Row, tz_name: str
) -> str:
    cal_id = account["calendar_id"]
    if isinstance(cal_id, str) and cal_id and await gcal.calendar_exists(http, token, cal_id):
        return cal_id
    new_id = await gcal.create_calendar(http, token, tz_name)
    conn = db.connect()
    try:
        conn.execute("UPDATE google_accounts SET calendar_id=? WHERE user_key=?", (new_id, ukey))
        # A new calendar has none of our events: recreate them all.
        conn.execute(
            "UPDATE study_sessions SET google_event_id=NULL, event_hash=NULL WHERE user_key=?",
            (ukey,),
        )
        conn.execute("DELETE FROM study_sessions WHERE user_key=? AND active=0", (ukey,))
        conn.commit()
    finally:
        conn.close()
    return new_id


async def _push_events(
    http: httpx.AsyncClient, token: str, ukey: str, cal_id: str, tz_name: str, now: datetime
) -> None:
    conn = db.connect()
    try:
        rows = conn.execute(
            "SELECT * FROM study_sessions WHERE user_key=? AND (active=0 OR end_at >= ?)",
            (ukey, db.utc_param(conn, now)),
        ).fetchall()
    finally:
        conn.close()
    created: list[tuple[str, str, str]] = []  # (event_id, hash, session_key)
    removed: list[str] = []
    for r in rows:
        key = str(r["session_key"])
        event_id = r["google_event_id"] if isinstance(r["google_event_id"], str) else None
        if not r["active"]:
            if event_id:
                await gcal.delete_event(http, token, cal_id, event_id)
            removed.append(key)
            continue
        body = sessions.event_body(r, tz_name)
        digest = sessions.event_hash(body)
        if event_id and r["event_hash"] == digest:
            continue
        new_id = await gcal.upsert_event(http, token, cal_id, event_id, body)
        created.append((new_id, digest, key))
    conn = db.connect()
    try:
        conn.executemany(
            "UPDATE study_sessions SET google_event_id=?, event_hash=?"
            " WHERE user_key=? AND session_key=?",
            [(eid, h, ukey, k) for eid, h, k in created],
        )
        conn.executemany(
            "DELETE FROM study_sessions WHERE user_key=? AND session_key=?",
            [(ukey, k) for k in removed],
        )
        conn.commit()
    finally:
        conn.close()


async def run_sync(http: httpx.AsyncClient, ukey: str, now: datetime | None = None) -> None:
    """Rebuild sessions (respecting free/busy when Google is connected) and sync events."""
    now = now or datetime.now(UTC)
    cfg = get_settings()
    conn = db.connect()
    try:
        prefs = sessions.load_prefs(conn, ukey)
        account = load_account(conn, ukey) if cfg.google_configured else None
    finally:
        conn.close()
    token: str | None = None
    busy: list[tuple[datetime, datetime]] = []
    error: str | None = None
    if account is not None:
        try:
            token = await gcal.access_token(http, ukey, str(account["refresh_token_enc"]))
            busy = await gcal.free_busy(
                http, token, now, now + timedelta(days=sessions.HORIZON_DAYS + 1)
            )
        except gcal.GoogleError as exc:
            error = str(exc)
            log.warning("calendar sync failed user=%s stage=freebusy error=%s", ukey, exc)
            if exc.status in (400, 401):
                gcal.forget_access_token(ukey)
    conn = db.connect()
    try:
        desired = sessions.desired_sessions(conn, ukey, prefs, now, busy)
        sessions.store_sessions(conn, ukey, desired, now, prefs.timezone)
    finally:
        conn.close()
    if account is None:
        return
    if token is not None and error is None:
        try:
            cal_id = await _ensure_calendar(http, token, ukey, account, prefs.timezone)
            await _push_events(http, token, ukey, cal_id, prefs.timezone, now)
        except gcal.GoogleError as exc:
            error = str(exc)
            log.warning("calendar sync failed user=%s stage=events error=%s", ukey, exc)
    _set_status(ukey, "failed" if error else "ok", error, now)


async def run_if_due(http: httpx.AsyncClient, ukey: str) -> None:
    now = datetime.now(UTC)
    conn = db.connect()
    try:
        claimed = sessions.claim_due(conn, ukey, now)
    finally:
        conn.close()
    if not claimed:
        return
    try:
        await run_sync(http, ukey, now)
    except Exception:  # a sync must never take the worker down
        log.exception("sync crashed user=%s", ukey)


def _http(app: FastAPI) -> httpx.AsyncClient | None:
    client = getattr(app.state, "http", None)
    if isinstance(client, httpx.AsyncClient) and not client.is_closed:
        return client
    return None


def request_sync(app: FastAPI, ukey: str) -> None:
    """Debounced: mark the user due in `DEBOUNCE` and wake once after it. Never raises."""
    try:
        conn = db.connect()
        try:
            sessions.mark_due(conn, ukey, datetime.now(UTC))
        finally:
            conn.close()
    except Exception:  # sync is best effort; the minute loop retries
        log.exception("could not queue sync user=%s", ukey)
        return
    http = _http(app)
    if http is None or ukey in _pending:
        return
    tasks: set[asyncio.Task[None]] | None = getattr(app.state, "tasks", None)

    async def _later() -> None:
        try:
            await asyncio.sleep(sessions.DEBOUNCE.total_seconds() + 0.5)
            await run_if_due(http, ukey)
        finally:
            _pending.pop(ukey, None)

    try:
        task = asyncio.get_running_loop().create_task(_later())
    except RuntimeError:
        return
    _pending[ukey] = task
    if tasks is not None:
        tasks.add(task)
        task.add_done_callback(tasks.discard)


def mark_hourly(conn: db.Connection, now: datetime) -> None:
    """Queue a resync for connected users whose last sync is older than `RESYNC_EVERY`."""
    rows = conn.execute(
        "SELECT g.user_key, g.last_sync_at FROM google_accounts g"
        " JOIN user_prefs p ON p.user_key = g.user_key WHERE p.sync_due_at IS NULL"
    ).fetchall()
    for r in rows:
        last = study.as_utc(r["last_sync_at"])
        if last is None or now - last >= RESYNC_EVERY:
            sessions.mark_due(conn, str(r["user_key"]), now, timedelta(0))


async def disconnect(http: httpx.AsyncClient, ukey: str, delete_events: bool) -> tuple[bool, bool]:
    """Optionally delete Coverly events, revoke the token, forget the account.

    Returns (events_deleted, revoked). The local account is removed even if Google fails."""
    conn = db.connect()
    try:
        account = load_account(conn, ukey)
        event_rows = conn.execute(
            "SELECT google_event_id FROM study_sessions WHERE user_key=?"
            " AND google_event_id IS NOT NULL",
            (ukey,),
        ).fetchall()
    finally:
        conn.close()
    if account is None:
        return False, False
    deleted = revoked = False
    enc = str(account["refresh_token_enc"])
    cal_id = account["calendar_id"] if isinstance(account["calendar_id"], str) else None
    if delete_events and cal_id:
        try:
            token = await gcal.access_token(http, ukey, enc)
            if cal_id == "primary":
                for r in event_rows:
                    await gcal.delete_event(http, token, cal_id, str(r["google_event_id"]))
            else:
                await gcal.delete_calendar(http, token, cal_id)
            deleted = True
        except gcal.GoogleError as exc:
            log.warning("disconnect: event delete failed user=%s error=%s", ukey, exc)
    try:
        await gcal.revoke(http, enc)
        revoked = True
    except gcal.GoogleError as exc:
        log.warning("disconnect: revoke failed user=%s error=%s", ukey, exc)
    gcal.forget_access_token(ukey)
    conn = db.connect()
    try:
        conn.execute("DELETE FROM google_accounts WHERE user_key=?", (ukey,))
        conn.execute(
            "UPDATE study_sessions SET google_event_id=NULL, event_hash=NULL WHERE user_key=?",
            (ukey,),
        )
        conn.execute("DELETE FROM study_sessions WHERE user_key=? AND active=0", (ukey,))
        conn.commit()
    finally:
        conn.close()
    return deleted, revoked
