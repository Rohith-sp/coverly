"""Google Calendar connection, reminder preferences and Web Push endpoints."""

import logging
from datetime import UTC, datetime
from typing import Annotated

import httpx
import jwt
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import RedirectResponse

import db
import gcal
import push
import sessions
import study
import sync
from auth import CurrentUser
from config import get_settings
from db import get_conn
from schemas import (
    ConnectOut,
    DisconnectIn,
    GoogleStatus,
    IntegrationsOut,
    Ok,
    ProgressUpdate,
    PushActionIn,
    PushActionOut,
    PushStatus,
    PushSubscriptionIn,
    PushUnsubscribeIn,
    UserPrefs,
)

log = logging.getLogger(__name__)
router = APIRouter()
Conn = Annotated[db.Connection, Depends(get_conn)]


def _http(request: Request) -> httpx.AsyncClient:
    client = getattr(request.app.state, "http", None)
    if not isinstance(client, httpx.AsyncClient) or client.is_closed:
        raise HTTPException(503, "Server is starting up")
    return client


def _google_status(conn: db.Connection, ukey: str) -> GoogleStatus:
    configured = get_settings().google_configured
    acct = sync.load_account(conn, ukey) if configured else None
    if acct is None:
        return GoogleStatus(configured=configured, connected=False)
    last = study.as_utc(acct["last_sync_at"])
    status = str(acct["sync_status"])
    return GoogleStatus(
        configured=True,
        connected=True,
        sync_status=status if status in ("pending", "ok", "failed") else "pending",
        sync_error="calendar sync failed, retry" if status == "failed" else None,
        last_sync_at=None if last is None else last.isoformat(),
    )


@router.get("/me/integrations")
def get_integrations(conn: Conn, user: CurrentUser) -> IntegrationsOut:
    ukey = study.user_key(user)
    cfg = get_settings()
    return IntegrationsOut(
        google=_google_status(conn, ukey),
        push=PushStatus(
            configured=cfg.push_configured,
            public_key=cfg.vapid_public_key.strip() or None if cfg.push_configured else None,
            subscriptions=push.count_subscriptions(conn, ukey),
        ),
        prefs=sessions.load_prefs(conn, ukey),
        upcoming=sessions.upcoming(conn, ukey, datetime.now(UTC)),
    )


@router.put("/me/prefs")
def put_prefs(body: UserPrefs, request: Request, conn: Conn, user: CurrentUser) -> UserPrefs:
    ukey = study.user_key(user)
    sessions.save_prefs(conn, ukey, body, datetime.now(UTC))
    sync.request_sync(request.app, ukey)
    return body


# --------------------------------------------------------------------------- Google


def _require_google() -> None:
    if not get_settings().google_configured:
        raise HTTPException(503, "Google Calendar is not configured")


@router.post("/integrations/google/connect")
def google_connect(conn: Conn, user: CurrentUser) -> ConnectOut:
    """Start OAuth: returns Google's consent URL (state + PKCE kept server side, 10 min)."""
    _require_google()
    now = datetime.now(UTC)
    state = gcal.new_state()
    pkce = gcal.new_pkce()
    conn.execute("DELETE FROM oauth_states WHERE expires_at < ?", (db.utc_param(conn, now),))
    conn.execute(
        "INSERT INTO oauth_states (state, user_key, code_verifier, expires_at) VALUES (?,?,?,?)",
        (state, study.user_key(user), pkce.verifier, db.utc_param(conn, now + gcal.STATE_TTL)),
    )
    conn.commit()
    return ConnectOut(url=gcal.auth_url(state, pkce.challenge))


def _back(result: str) -> RedirectResponse:
    return RedirectResponse(f"{get_settings().web_origin}/settings?google={result}", 303)


@router.get("/integrations/google/callback", include_in_schema=False)
async def google_callback(
    request: Request,
    state: Annotated[str, Query(min_length=10, max_length=128)],
    code: Annotated[str | None, Query(max_length=2048)] = None,
    error: Annotated[str | None, Query(max_length=256)] = None,
) -> RedirectResponse:
    """Browser redirect target. The user is identified by the single-use `state` row."""
    _require_google()
    now = datetime.now(UTC)
    conn = db.connect()
    try:
        row = conn.execute(
            "SELECT user_key, code_verifier, expires_at FROM oauth_states WHERE state=?", (state,)
        ).fetchone()
        claimed = conn.execute("DELETE FROM oauth_states WHERE state=?", (state,)).rowcount == 1
        conn.commit()
    finally:
        conn.close()
    expires = None if row is None else study.as_utc(row["expires_at"])
    if row is None or not claimed or expires is None or expires < now:
        return _back("expired")
    if error or not code:
        return _back("denied")
    ukey = str(row["user_key"])
    try:
        tokens = await gcal.exchange_code(_http(request), code, str(row["code_verifier"]))
    except gcal.GoogleError as exc:
        log.warning("google oauth exchange failed status=%s", exc.status)
        return _back("error")
    granted = set(tokens.scope.split())
    if not set(gcal.SCOPES) <= granted:
        return _back("scopes")
    conn = db.connect()
    try:
        prior = sync.load_account(conn, ukey)
        refresh = tokens.refresh_token
        if refresh is None and prior is None:
            return _back("error")
        enc = gcal.encrypt(refresh) if refresh else str(prior["refresh_token_enc"])  # type: ignore[index]
        conn.execute(
            "INSERT INTO google_accounts (user_key, refresh_token_enc, scope, sync_status,"
            " connected_at) VALUES (?,?,?,'pending',?) ON CONFLICT (user_key) DO UPDATE SET"
            " refresh_token_enc=excluded.refresh_token_enc, scope=excluded.scope,"
            " sync_status='pending', sync_error=NULL",
            (ukey, enc, tokens.scope, db.utc_param(conn, now)),
        )
        conn.commit()
    finally:
        conn.close()
    gcal.cache_access_token(ukey, tokens.access_token, tokens.expires_in)
    sync.request_sync(request.app, ukey)
    return _back("connected")


@router.post("/integrations/google/sync")
def google_sync(request: Request, conn: Conn, user: CurrentUser) -> Ok:
    """Retry a failed sync now (still debounced and claimed like any other sync)."""
    _require_google()
    ukey = study.user_key(user)
    if sync.load_account(conn, ukey) is None:
        raise HTTPException(404, "Google Calendar is not connected")
    conn.execute(
        "UPDATE google_accounts SET sync_status='pending', sync_error=NULL WHERE user_key=?",
        (ukey,),
    )
    conn.commit()
    sync.request_sync(request.app, ukey)
    return Ok()


@router.post("/integrations/google/disconnect")
async def google_disconnect(request: Request, body: DisconnectIn, user: CurrentUser) -> Ok:
    _require_google()
    await sync.disconnect(_http(request), study.user_key(user), body.delete_events)
    return Ok()


# --------------------------------------------------------------------------- Push


def _require_push() -> None:
    if not get_settings().push_configured:
        raise HTTPException(503, "Push reminders are not configured")


@router.post("/push/subscriptions")
def push_subscribe(body: PushSubscriptionIn, request: Request, conn: Conn, user: CurrentUser) -> Ok:
    _require_push()
    ukey = study.user_key(user)
    push.save_subscription(conn, ukey, body.endpoint, body.keys.p256dh, body.keys.auth)
    sync.request_sync(request.app, ukey)
    return Ok()


@router.post("/push/unsubscribe")
def push_unsubscribe(body: PushUnsubscribeIn, conn: Conn, user: CurrentUser) -> Ok:
    push.delete_subscription(conn, study.user_key(user), body.endpoint)
    return Ok()


@router.post("/push/test")
async def push_test(user: CurrentUser) -> Ok:
    _require_push()
    sent = await push.send_to_user(
        study.user_key(user),
        {"title": "Coverly reminders are on", "body": "You will get a nudge before sessions."},
    )
    if sent == 0:
        raise HTTPException(404, "No working push subscription for this account")
    return Ok()


@router.post("/push/action")
def push_action(body: PushActionIn, request: Request, conn: Conn) -> PushActionOut:
    """Notification button handler. Authorized by the signed token, not a session cookie."""
    _require_push()
    try:
        claims = push.read_action_token(body.token)
    except jwt.PyJWTError as exc:
        raise HTTPException(401, "Invalid or expired action token") from exc
    ukey, plan_id = claims["sub"], claims["pid"]
    plan = conn.execute("SELECT user_id FROM plans WHERE id=?", (plan_id,)).fetchone()
    if plan is None:
        raise HTTPException(404, "Plan not found")
    if ukey and plan["user_id"] != ukey:
        raise HTTPException(403, "Not authorized for this plan")
    now = datetime.now(UTC)
    if body.action == "snooze":
        if not push.snooze(conn, ukey, claims["sk"], now):
            raise HTTPException(404, "Session is no longer scheduled")
        return PushActionOut(action="snooze")
    items = study.load_items(conn, plan_id) or []
    item = next((i for i in items if study.item_key(i) == claims["ik"]), None)
    if item is None:
        raise HTTPException(404, "Item is not in this plan's current result")
    status = "done" if body.action == "done" else "skipped"
    study.save_progress(conn, ukey, plan_id, item, ProgressUpdate(status=status), now)
    sync.request_sync(request.app, ukey)
    return PushActionOut(action=body.action)
