"""Supabase Auth JWT verification (HS256 and asymmetric JWKS)."""

import logging
import time
from typing import Annotated

import httpx
import jwt
from fastapi import Depends, HTTPException, Request
from pydantic import BaseModel

from config import get_settings

log = logging.getLogger(__name__)

_ASYMMETRIC_ALGS = frozenset({"ES256", "RS256", "EdDSA"})
_JWKS_TTL_S = 3600.0
_JWKS_TIMEOUT = httpx.Timeout(10.0, connect=5.0)
_jwks_cache: dict[str, tuple[float, jwt.PyJWKSet]] = {}


class AuthUser(BaseModel):
    """Authenticated user extracted from a verified Supabase JWT."""

    user_id: str
    email: str | None = None
    email_verified: bool = True


def reset_jwks_cache() -> None:
    """Clear the cached JWKS keysets (intended for test isolation)."""
    _jwks_cache.clear()


def _extract_bearer_token(request: Request) -> str:
    header = request.headers.get("authorization")
    if not header:
        raise HTTPException(401, "Authentication required")
    scheme, _, token = header.strip().partition(" ")
    cleaned = token.strip()
    if scheme.lower() != "bearer" or not cleaned:
        raise HTTPException(401, "Authentication required")
    return cleaned


def _find_jwk(jwk_set: jwt.PyJWKSet, kid: str | None) -> jwt.PyJWK | None:
    if kid:
        for key in jwk_set.keys:
            if key.key_id == kid:
                return key
        return None
    return jwk_set.keys[0] if len(jwk_set.keys) == 1 else None


async def _fetch_jwks(request: Request, jwks_url: str) -> jwt.PyJWKSet:
    raw_http = getattr(request.app.state, "http", None)
    try:
        if isinstance(raw_http, httpx.AsyncClient) and not raw_http.is_closed:
            resp = await raw_http.get(jwks_url, timeout=_JWKS_TIMEOUT)
        else:
            async with httpx.AsyncClient(timeout=_JWKS_TIMEOUT) as client:
                resp = await client.get(jwks_url)
        resp.raise_for_status()
        data: object = resp.json()
    except httpx.HTTPError as exc:
        log.warning("jwks fetch failed error=%s", type(exc).__name__)
        raise HTTPException(503, "Authentication service unavailable") from exc
    except ValueError as exc:
        log.warning("jwks invalid json error=%s", type(exc).__name__)
        raise HTTPException(503, "Authentication service unavailable") from exc

    if not isinstance(data, dict):
        raise HTTPException(503, "Authentication service unavailable")
    try:
        return jwt.PyJWKSet.from_dict(data)
    except jwt.PyJWTError as exc:
        log.warning("jwks parse failed error=%s", type(exc).__name__)
        raise HTTPException(503, "Authentication service unavailable") from exc


async def _get_signing_key(request: Request, supabase_url: str, kid: str | None) -> jwt.PyJWK:
    jwks_url = f"{supabase_url}/auth/v1/.well-known/jwks.json"
    now = time.monotonic()
    cached = _jwks_cache.get(jwks_url)
    from_cache = cached is not None and (now - cached[0]) < _JWKS_TTL_S
    if cached is not None and from_cache:
        jwk_set = cached[1]
    else:
        jwk_set = await _fetch_jwks(request, jwks_url)
        _jwks_cache[jwks_url] = (time.monotonic(), jwk_set)
        from_cache = False

    key = _find_jwk(jwk_set, kid)
    if key is None and from_cache:
        jwk_set = await _fetch_jwks(request, jwks_url)
        _jwks_cache[jwks_url] = (time.monotonic(), jwk_set)
        key = _find_jwk(jwk_set, kid)
    if key is None:
        raise HTTPException(401, "Invalid or expired session")
    return key


def _is_email_verified(payload: dict[str, object]) -> bool:
    if "email_confirmed_at" in payload and not payload["email_confirmed_at"]:
        return False
    user_meta = payload.get("user_metadata")
    if isinstance(user_meta, dict):
        if user_meta.get("email_verified") is False:
            return False
        if "email_confirmed_at" in user_meta and not user_meta["email_confirmed_at"]:
            return False
    return True


async def get_current_user(request: Request) -> AuthUser | None:
    """Verify the Bearer JWT when auth is enabled; None only in local single-user mode.

    When `REQUIRE_AUTH` (or production) is on, never returns None: missing auth is a 401.
    """
    cfg = get_settings()
    if not cfg.auth_enabled:
        if cfg.auth_required:
            raise HTTPException(401, "Authentication required")
        return None

    token = _extract_bearer_token(request)
    try:
        header = jwt.get_unverified_header(token)
    except jwt.PyJWTError as exc:
        raise HTTPException(401, "Invalid or expired session") from exc

    alg = header.get("alg")
    kid_raw = header.get("kid")
    kid = kid_raw if isinstance(kid_raw, str) and kid_raw else None

    if alg == "HS256" and cfg.supabase_jwt_secret.strip():
        key: str | jwt.PyJWK = cfg.supabase_jwt_secret.strip()
    elif isinstance(alg, str) and alg in _ASYMMETRIC_ALGS and cfg.supabase_url:
        key = await _get_signing_key(request, cfg.supabase_url, kid)
    else:
        raise HTTPException(401, "Invalid or expired session")

    try:
        payload: dict[str, object] = jwt.decode(
            token,
            key,
            algorithms=[alg],
            audience="authenticated",
        )
    except jwt.PyJWTError as exc:
        raise HTTPException(401, "Invalid or expired session") from exc

    sub = payload.get("sub")
    if not isinstance(sub, str) or not sub.strip():
        raise HTTPException(401, "Invalid or expired session")

    email_raw = payload.get("email")
    email = email_raw if isinstance(email_raw, str) and email_raw else None
    email_verified = _is_email_verified(payload)
    if cfg.require_verified_email and not email_verified:
        raise HTTPException(403, "Email not verified. Please verify your email first.")

    user = AuthUser(user_id=sub.strip(), email=email, email_verified=email_verified)
    request.state.user_id = user.user_id
    return user


CurrentUser = Annotated[AuthUser | None, Depends(get_current_user)]
