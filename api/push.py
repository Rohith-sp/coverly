"""Web Push (VAPID) reminders 15 minutes before each study session.

`tick` runs every minute (see `reminders.loop`). A reminder is claimed by inserting its
`push_log` row (primary key user + session + remind time), so with several workers exactly one
sends it, and a reminder is never sent twice. Quiet hours and a daily cap are enforced in the
user's time zone. Notification actions carry a signed, short-lived token for `/push/action`.
"""

import asyncio
import hashlib
import json
import logging
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import jwt
from pywebpush import WebPushException, webpush

import db
import study
from config import get_settings
from pipeline import schedule as sched

log = logging.getLogger(__name__)
SEND_WINDOW = timedelta(minutes=10)  # reminders older than this are dropped, not sent late
TOKEN_TTL = timedelta(hours=12)
SNOOZE = timedelta(hours=1)
PUSH_TTL_S = 15 * 60
_ALG = "HS256"


def _action_secret() -> bytes:
    """Signing key for action tokens, derived from the VAPID private key (never sent out)."""
    raw = get_settings().vapid_private_key.strip().encode()
    return hashlib.sha256(b"coverly-push-action:" + raw).digest()


def make_action_token(ukey: str, session_key: str, plan_id: str, item_key: str) -> str:
    now = datetime.now(UTC)
    claims = {
        "sub": ukey,
        "sk": session_key,
        "pid": plan_id,
        "ik": item_key,
        "iat": int(now.timestamp()),
        "exp": int((now + TOKEN_TTL).timestamp()),
        "aud": "coverly-push",
    }
    return jwt.encode(claims, _action_secret(), algorithm=_ALG)


def read_action_token(token: str) -> dict[str, str]:
    """Verified claims; raises `jwt.PyJWTError` when invalid or expired."""
    data: dict[str, Any] = jwt.decode(
        token,
        _action_secret(),
        algorithms=[_ALG],
        audience="coverly-push",
        options={"require": ["exp", "sub", "sk", "pid", "ik"]},
    )
    return {k: str(data[k]) for k in ("sub", "sk", "pid", "ik")}


def save_subscription(
    conn: db.Connection, ukey: str, endpoint: str, p256dh: str, auth: str
) -> None:
    conn.execute(
        "INSERT INTO push_subscriptions (endpoint, user_key, p256dh, auth, created_at)"
        " VALUES (?,?,?,?,?) ON CONFLICT (endpoint) DO UPDATE SET user_key=excluded.user_key,"
        " p256dh=excluded.p256dh, auth=excluded.auth",
        (endpoint, ukey, p256dh, auth, db.utc_param(conn, datetime.now(UTC))),
    )
    conn.commit()


def delete_subscription(conn: db.Connection, ukey: str, endpoint: str) -> None:
    conn.execute("DELETE FROM push_subscriptions WHERE endpoint=? AND user_key=?", (endpoint, ukey))
    conn.commit()


def count_subscriptions(conn: db.Connection, ukey: str) -> int:
    row = conn.execute(
        "SELECT COUNT(*) AS n FROM push_subscriptions WHERE user_key=?", (ukey,)
    ).fetchone()
    return 0 if row is None else int(row["n"])


def _send_one(sub: db.Row, payload: str) -> int:
    """Blocking send through pywebpush; returns the push service HTTP status (0 = network)."""
    cfg = get_settings()
    info = {"endpoint": sub["endpoint"], "keys": {"p256dh": sub["p256dh"], "auth": sub["auth"]}}
    try:
        resp = webpush(
            subscription_info=info,
            data=payload,
            vapid_private_key=cfg.vapid_private_key.strip(),
            vapid_claims={"sub": cfg.vapid_subject.strip()},
            ttl=PUSH_TTL_S,
            timeout=10.0,
        )
    except WebPushException as exc:
        status = getattr(exc.response, "status_code", 0)
        return int(status) if isinstance(status, int) else 0
    except (OSError, ValueError) as exc:
        log.warning("push send error=%s", type(exc).__name__)
        return 0
    code = getattr(resp, "status_code", 201)
    return int(code) if isinstance(code, int) else 201


async def send_to_user(ukey: str, payload: dict[str, object]) -> int:
    """Send to every subscription of the user; prune expired ones. Returns successes."""
    conn = db.connect()
    try:
        subs = conn.execute(
            "SELECT endpoint, p256dh, auth FROM push_subscriptions WHERE user_key=?", (ukey,)
        ).fetchall()
    finally:
        conn.close()
    body = json.dumps(payload)
    ok = 0
    gone: list[str] = []
    for sub in subs:
        status = await asyncio.to_thread(_send_one, sub, body)
        if 200 <= status < 300:
            ok += 1
        elif status in (404, 410):
            gone.append(str(sub["endpoint"]))
        else:
            log.warning("push failed user=%s status=%s", ukey, status)
    if gone:
        conn = db.connect()
        try:
            conn.executemany(
                "DELETE FROM push_subscriptions WHERE endpoint=?", [(e,) for e in gone]
            )
            conn.commit()
        finally:
            conn.close()
    return ok


def reminder_payload(row: db.Row, tz: ZoneInfo) -> dict[str, object]:
    start = study.as_utc(row["start_at"])
    end = study.as_utc(row["end_at"])
    if start is None or end is None:
        raise ValueError("session row without times")
    minutes = max(1, round((end - start).total_seconds() / 60))
    return {
        "title": f"Study: {row['title']}",
        "body": f"{row['plan_title']} · {minutes} min · {start.astimezone(tz):%H:%M}",
        "url": row["url"],
        "tag": f"coverly-{row['session_key']}",
        "token": make_action_token(
            str(row["user_key"]),
            str(row["session_key"]),
            str(row["plan_id"]),
            str(row["item_key"]),
        ),
    }


def _claim(conn: db.Connection, row: db.Row, remind_key: str, day: str, status: str) -> bool:
    cur = conn.execute(
        "INSERT INTO push_log (user_key, session_key, remind_at, local_day, status, sent_at)"
        " VALUES (?,?,?,?,?,?) ON CONFLICT (user_key, session_key, remind_at) DO NOTHING",
        (
            row["user_key"],
            row["session_key"],
            remind_key,
            day,
            status,
            db.utc_param(conn, datetime.now(UTC)),
        ),
    )
    conn.commit()
    return cur.rowcount == 1


async def tick(now: datetime | None = None) -> int:
    """Send due reminders. Returns how many sessions were notified."""
    if not get_settings().push_configured:
        return 0
    now = now or datetime.now(UTC)
    conn = db.connect()
    try:
        rows = conn.execute(
            "SELECT s.user_key, s.session_key, s.plan_id, s.item_key, s.plan_title, s.title,"
            " s.url, s.start_at, s.end_at, s.remind_at, p.timezone, p.quiet_start, p.quiet_end,"
            " p.max_push_per_day FROM study_sessions s"
            " JOIN user_prefs p ON p.user_key = s.user_key"
            " JOIN push_subscriptions ps ON ps.user_key = s.user_key"
            " WHERE s.active=1 AND s.remind_at <= ? AND s.remind_at > ?"
            " GROUP BY s.user_key, s.session_key, s.plan_id, s.item_key, s.plan_title, s.title,"
            " s.url, s.start_at, s.end_at, s.remind_at, p.timezone, p.quiet_start, p.quiet_end,"
            " p.max_push_per_day ORDER BY s.remind_at",
            (db.utc_param(conn, now), db.utc_param(conn, now - SEND_WINDOW)),
        ).fetchall()
        to_send: list[tuple[db.Row, str, str, ZoneInfo]] = []
        for r in rows:
            remind = study.as_utc(r["remind_at"])
            if remind is None:
                continue
            tz = ZoneInfo(str(r["timezone"]))
            local = remind.astimezone(tz)
            day = local.date().isoformat()
            key = remind.isoformat()
            if sched.in_quiet_hours(
                local.hour * 60 + local.minute, int(r["quiet_start"]), int(r["quiet_end"])
            ):
                _claim(conn, r, key, day, "quiet")
                continue
            sent = conn.execute(
                "SELECT COUNT(*) AS n FROM push_log WHERE user_key=? AND local_day=?"
                " AND status IN ('sending', 'sent')",
                (r["user_key"], day),
            ).fetchone()
            if sent is not None and int(sent["n"]) >= int(r["max_push_per_day"]):
                _claim(conn, r, key, day, "capped")
                continue
            if _claim(conn, r, key, day, "sending"):
                to_send.append((r, key, day, tz))
    finally:
        conn.close()
    notified = 0
    for r, key, _day, tz in to_send:
        ok = await send_to_user(str(r["user_key"]), reminder_payload(r, tz))
        conn = db.connect()
        try:
            conn.execute(
                "UPDATE push_log SET status=? WHERE user_key=? AND session_key=? AND remind_at=?",
                ("sent" if ok else "failed", r["user_key"], r["session_key"], key),
            )
            conn.commit()
        finally:
            conn.close()
        notified += 1 if ok else 0
    return notified


def snooze(conn: db.Connection, ukey: str, session_key: str, now: datetime) -> bool:
    cur = conn.execute(
        "UPDATE study_sessions SET remind_at=? WHERE user_key=? AND session_key=? AND active=1",
        (db.utc_param(conn, now + SNOOZE), ukey, session_key),
    )
    conn.commit()
    return cur.rowcount == 1
