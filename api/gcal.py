"""Google OAuth 2.0 (authorization code + PKCE) and Calendar REST calls over httpx.

No Google SDK. Refresh tokens are Fernet-encrypted at rest with `TOKEN_ENCRYPTION_KEY`.
Scopes: `calendar.app.created` (create the "Coverly study" calendar and manage events on it;
`calendar.events` alone cannot create calendars) and `calendar.freebusy` (read busy times).
"""

import base64
import hashlib
import logging
import secrets
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from urllib.parse import quote, urlencode

import httpx
from cryptography.fernet import Fernet, InvalidToken

from config import get_settings

log = logging.getLogger(__name__)

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"  # noqa: S105 (URL, not a secret)
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
API = "https://www.googleapis.com/calendar/v3"
SCOPES = (
    "https://www.googleapis.com/auth/calendar.app.created",
    "https://www.googleapis.com/auth/calendar.freebusy",
)
CALENDAR_NAME = "Coverly study"
STATE_TTL = timedelta(minutes=10)
_TIMEOUT = httpx.Timeout(15.0, connect=5.0)
_token_cache: dict[str, tuple[str, float]] = {}


class GoogleError(Exception):
    """A Google API call failed (`status` 0 = network error)."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class PkcePair:
    verifier: str
    challenge: str


def reset_token_cache() -> None:
    _token_cache.clear()


def new_state() -> str:
    return secrets.token_urlsafe(32)


def new_pkce() -> PkcePair:
    verifier = secrets.token_urlsafe(64)
    digest = hashlib.sha256(verifier.encode()).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
    return PkcePair(verifier=verifier, challenge=challenge)


def auth_url(state: str, challenge: str) -> str:
    cfg = get_settings()
    params = {
        "client_id": cfg.google_client_id,
        "redirect_uri": cfg.google_redirect_uri,
        "response_type": "code",
        "scope": " ".join(SCOPES),
        "access_type": "offline",
        "prompt": "consent",
        "include_granted_scopes": "true",
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    return f"{AUTH_URL}?{urlencode(params)}"


def _fernet() -> Fernet:
    key = get_settings().token_encryption_key.strip()
    try:
        return Fernet(key.encode())
    except ValueError as exc:
        raise GoogleError(0, "TOKEN_ENCRYPTION_KEY is not a valid Fernet key") from exc


def encrypt(token: str) -> str:
    return _fernet().encrypt(token.encode()).decode()


def decrypt(blob: str) -> str:
    try:
        return _fernet().decrypt(blob.encode()).decode()
    except InvalidToken as exc:
        raise GoogleError(0, "stored Google token cannot be decrypted") from exc


async def _call(
    http: httpx.AsyncClient,
    method: str,
    url: str,
    *,
    token: str | None = None,
    json_body: object = None,
    form: dict[str, str] | None = None,
) -> httpx.Response:
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    try:
        resp = await http.request(
            method, url, headers=headers, json=json_body, data=form, timeout=_TIMEOUT
        )
    except httpx.HTTPError as exc:
        raise GoogleError(0, f"network error: {type(exc).__name__}") from exc
    if resp.status_code >= 400:
        raise GoogleError(resp.status_code, f"{method} {url.split('?')[0]} -> {resp.status_code}")
    return resp


def _json_dict(resp: httpx.Response) -> dict[str, object]:
    try:
        data: object = resp.json()
    except ValueError as exc:
        raise GoogleError(resp.status_code, "invalid JSON from Google") from exc
    if not isinstance(data, dict):
        raise GoogleError(resp.status_code, "unexpected JSON from Google")
    return data


@dataclass(frozen=True)
class Tokens:
    access_token: str
    expires_in: int
    refresh_token: str | None
    scope: str


async def exchange_code(http: httpx.AsyncClient, code: str, verifier: str) -> Tokens:
    cfg = get_settings()
    data = _json_dict(
        await _call(
            http,
            "POST",
            TOKEN_URL,
            form={
                "grant_type": "authorization_code",
                "code": code,
                "code_verifier": verifier,
                "client_id": cfg.google_client_id,
                "client_secret": cfg.google_client_secret,
                "redirect_uri": cfg.google_redirect_uri,
            },
        )
    )
    access = data.get("access_token")
    if not isinstance(access, str) or not access:
        raise GoogleError(200, "token response has no access_token")
    refresh = data.get("refresh_token")
    expires = data.get("expires_in")
    scope = data.get("scope")
    return Tokens(
        access_token=access,
        expires_in=int(expires) if isinstance(expires, int | float) else 3600,
        refresh_token=refresh if isinstance(refresh, str) and refresh else None,
        scope=scope if isinstance(scope, str) else "",
    )


def cache_access_token(user_key: str, token: str, expires_in: int) -> None:
    _token_cache[user_key] = (token, time.monotonic() + max(0, expires_in - 60))


def forget_access_token(user_key: str) -> None:
    _token_cache.pop(user_key, None)


async def access_token(http: httpx.AsyncClient, user_key: str, refresh_token_enc: str) -> str:
    cached = _token_cache.get(user_key)
    if cached is not None and cached[1] > time.monotonic():
        return cached[0]
    cfg = get_settings()
    data = _json_dict(
        await _call(
            http,
            "POST",
            TOKEN_URL,
            form={
                "grant_type": "refresh_token",
                "refresh_token": decrypt(refresh_token_enc),
                "client_id": cfg.google_client_id,
                "client_secret": cfg.google_client_secret,
            },
        )
    )
    token = data.get("access_token")
    if not isinstance(token, str) or not token:
        raise GoogleError(200, "refresh response has no access_token")
    expires = data.get("expires_in")
    cache_access_token(user_key, token, int(expires) if isinstance(expires, int | float) else 3600)
    return token


async def revoke(http: httpx.AsyncClient, refresh_token_enc: str) -> None:
    await _call(http, "POST", REVOKE_URL, form={"token": decrypt(refresh_token_enc)})


async def create_calendar(http: httpx.AsyncClient, token: str, tz_name: str) -> str:
    data = _json_dict(
        await _call(
            http,
            "POST",
            f"{API}/calendars",
            token=token,
            json_body={"summary": CALENDAR_NAME, "timeZone": tz_name},
        )
    )
    cal_id = data.get("id")
    if not isinstance(cal_id, str) or not cal_id:
        raise GoogleError(200, "calendar insert returned no id")
    return cal_id


async def calendar_exists(http: httpx.AsyncClient, token: str, calendar_id: str) -> bool:
    try:
        await _call(http, "GET", f"{API}/calendars/{quote(calendar_id, safe='')}", token=token)
    except GoogleError as exc:
        if exc.status in (404, 410):
            return False
        raise
    return True


async def delete_calendar(http: httpx.AsyncClient, token: str, calendar_id: str) -> None:
    try:
        await _call(http, "DELETE", f"{API}/calendars/{quote(calendar_id, safe='')}", token=token)
    except GoogleError as exc:
        if exc.status not in (404, 410):
            raise


def _parse_rfc3339(value: object) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


async def free_busy(
    http: httpx.AsyncClient, token: str, start: datetime, end: datetime
) -> list[tuple[datetime, datetime]]:
    data = _json_dict(
        await _call(
            http,
            "POST",
            f"{API}/freeBusy",
            token=token,
            json_body={
                "timeMin": start.astimezone(UTC).isoformat(),
                "timeMax": end.astimezone(UTC).isoformat(),
                "items": [{"id": "primary"}],
            },
        )
    )
    cals = data.get("calendars")
    primary = cals.get("primary") if isinstance(cals, dict) else None
    busy = primary.get("busy") if isinstance(primary, dict) else None
    out: list[tuple[datetime, datetime]] = []
    for b in busy if isinstance(busy, list) else []:
        if not isinstance(b, dict):
            continue
        s, e = _parse_rfc3339(b.get("start")), _parse_rfc3339(b.get("end"))
        if s is not None and e is not None and e > s:
            out.append((s, e))
    return out


def _events_url(calendar_id: str, event_id: str | None = None) -> str:
    base = f"{API}/calendars/{quote(calendar_id, safe='')}/events"
    return base if event_id is None else f"{base}/{quote(event_id, safe='')}"


async def insert_event(
    http: httpx.AsyncClient, token: str, calendar_id: str, body: dict[str, object]
) -> str:
    data = _json_dict(
        await _call(http, "POST", _events_url(calendar_id), token=token, json_body=body)
    )
    event_id = data.get("id")
    if not isinstance(event_id, str) or not event_id:
        raise GoogleError(200, "event insert returned no id")
    return event_id


async def upsert_event(
    http: httpx.AsyncClient,
    token: str,
    calendar_id: str,
    event_id: str | None,
    body: dict[str, object],
) -> str:
    """PATCH an existing event (restoring it if cancelled); recreate it when it is gone."""
    if event_id:
        try:
            await _call(
                http,
                "PATCH",
                _events_url(calendar_id, event_id),
                token=token,
                json_body={**body, "status": "confirmed"},
            )
            return event_id
        except GoogleError as exc:
            if exc.status not in (404, 410):
                raise
    return await insert_event(http, token, calendar_id, body)


async def delete_event(
    http: httpx.AsyncClient, token: str, calendar_id: str, event_id: str
) -> None:
    try:
        await _call(http, "DELETE", _events_url(calendar_id, event_id), token=token)
    except GoogleError as exc:
        if exc.status not in (404, 410):
            raise
