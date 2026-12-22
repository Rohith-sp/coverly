"""Request identity: proxy-aware client IP and the per-user/IP limit key."""

import ipaddress

from fastapi import Request
from starlette.types import Scope

from config import get_settings


def _parse_ip(raw: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    try:
        return ipaddress.ip_address(raw.strip())
    except ValueError:
        return None


def resolve_client_ip(peer: str | None, xff: str | None) -> str:
    """Client IP: the direct peer, or (if the peer is a trusted proxy) the rightmost
    untrusted hop in `X-Forwarded-For`. Spoofed left-hand entries are ignored."""
    nets = get_settings().trusted_proxy_networks
    peer_ip = _parse_ip(peer) if peer else None
    if peer_ip is None:
        return peer or "unknown"
    if not nets or not any(peer_ip in n for n in nets) or not xff:
        return str(peer_ip)
    for hop in reversed(xff.split(",")):
        ip = _parse_ip(hop)
        if ip is None:
            return str(peer_ip)  # malformed chain: do not trust it
        if not any(ip in n for n in nets):
            return str(ip)
    return str(peer_ip)


def _scope_client_ip(scope: Scope) -> str:
    client = scope.get("client")
    peer = str(client[0]) if client else None
    xff: str | None = None
    for key, value in scope.get("headers", ()):
        if key.lower() == b"x-forwarded-for":
            xff = value.decode("latin-1")
            break
    return resolve_client_ip(peer, xff)


def client_key(request: Request) -> str:
    """Rate-limit identity: verified user id when authenticated, else client IP.

    Call after auth ran (it reads `request.state.user_id` set by `get_current_user`);
    falls back to the proxy-aware client IP.
    """
    user_id = getattr(request.state, "user_id", None)
    if isinstance(user_id, str) and user_id:
        return f"user:{user_id}"
    return f"ip:{_scope_client_ip(request.scope)}"
