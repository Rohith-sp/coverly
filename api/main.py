"""FastAPI app: security middleware, CORS, lifecycle, router registration."""

import asyncio
import ipaddress
import logging
import math
import re
import time
from collections import OrderedDict, deque
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse
from starlette.datastructures import MutableHeaders
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.types import ASGIApp, Message, Receive, Scope, Send

import auth
import db
import reminders
import worker
from config import get_settings
from routes import health, integrations, jobs, plans, results, study

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger(__name__)
MAX_BODY_BYTES = 100_000
_TOPICS_PATH_RE = re.compile(r"^/plans/[^/]+/topics$")
_RUN_PATH_RE = re.compile(r"^/plans/[^/]+/run$")


class _BodyTooLargeError(HTTPException):
    def __init__(self) -> None:
        super().__init__(status_code=413, detail="Request body too large")


class LimitBodyMiddleware:
    """Reject oversized or invalid Content-Length and chunked bodies exceeding `max_bytes`."""

    def __init__(self, app: ASGIApp, max_bytes: int = MAX_BODY_BYTES) -> None:
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        for key, value in scope.get("headers", ()):
            if key.lower() == b"content-length":
                try:
                    length = int(value.decode("latin-1").strip())
                except ValueError:
                    resp = JSONResponse({"detail": "Invalid Content-Length"}, status_code=400)
                    await resp(scope, receive, send)
                    return
                if length < 0:
                    resp = JSONResponse({"detail": "Invalid Content-Length"}, status_code=400)
                    await resp(scope, receive, send)
                    return
                if length > self.max_bytes:
                    resp = JSONResponse({"detail": "Request body too large"}, status_code=413)
                    await resp(scope, receive, send)
                    return

        total = 0
        response_started = False

        async def limited_receive() -> Message:
            nonlocal total
            message = await receive()
            if message["type"] == "http.request":
                body = message.get("body", b"")
                if isinstance(body, (bytes, bytearray)):
                    total += len(body)
                if total > self.max_bytes:
                    raise _BodyTooLargeError()
            return message

        async def tracked_send(message: Message) -> None:
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, limited_receive, tracked_send)
        except _BodyTooLargeError:
            if not response_started:
                resp = JSONResponse({"detail": "Request body too large"}, status_code=413)
                await resp(scope, receive, send)


class SecurityHeadersMiddleware:
    """Attach standard security headers and no-store cache control on API data routes."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path = str(scope.get("path", ""))
        no_store = (
            path == "/plans"
            or path.startswith("/plans/")
            or path == "/jobs"
            or path.startswith("/jobs/")
            or path.startswith(("/me/", "/integrations/", "/push/", "/today"))
        )

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["X-Content-Type-Options"] = "nosniff"
                headers["X-Frame-Options"] = "DENY"
                headers["Referrer-Policy"] = "no-referrer"
                headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
                headers["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'none'"
                if no_store:
                    headers["Cache-Control"] = "no-store"
            await send(message)

        await self.app(scope, receive, send_with_headers)


class _SlidingWindowLimiter:
    """Bounded in-memory per-IP sliding-window rate limiter (60s window)."""

    def __init__(self, max_entries: int = 10_000, window_s: float = 60.0) -> None:
        self._max_entries = max_entries
        self._window_s = window_s
        self._buckets: OrderedDict[tuple[str, str], deque[float]] = OrderedDict()

    def check(self, bucket: str, ip: str, limit: int) -> int | None:
        """Record a hit or return `Retry-After` seconds when the limit is reached."""
        now = time.monotonic()
        cutoff = now - self._window_s
        key = (bucket, ip)
        dq = self._buckets.get(key)
        if dq is None:
            dq = deque()
            self._buckets[key] = dq
        else:
            self._buckets.move_to_end(key)
        while dq and dq[0] <= cutoff:
            dq.popleft()
        if len(dq) >= limit:
            return max(1, math.ceil(dq[0] + self._window_s - now))
        dq.append(now)
        while len(self._buckets) > self._max_entries:
            self._buckets.popitem(last=False)
        return None

    def reset(self) -> None:
        self._buckets.clear()


_rate_limiter = _SlidingWindowLimiter()


def reset_rate_limiter() -> None:
    """Clear rate-limit counters (intended for test isolation)."""
    _rate_limiter.reset()


def _rate_limit_rule(method: str, path: str) -> tuple[str, int] | None:
    cfg = get_settings()
    if method == "POST" and path == "/plans":
        return ("write", cfg.rate_limit_write_rpm)
    if method == "PUT" and _TOPICS_PATH_RE.match(path):
        return ("write", cfg.rate_limit_write_rpm)
    if method == "POST" and _RUN_PATH_RE.match(path):
        return ("run", cfg.rate_limit_run_rpm)
    return None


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


async def _verified_user_id(scope: Scope) -> str | None:
    """User id from a verified Bearer token (None if absent or invalid)."""
    if not get_settings().auth_enabled or not any(
        k.lower() == b"authorization" for k, _ in scope.get("headers", ())
    ):
        return None
    try:
        user = await auth.get_current_user(Request(scope))
    except HTTPException:
        return None
    return user.user_id if user else None


def client_key(request: Request) -> str:
    """Rate-limit identity: verified user id when authenticated, else client IP.

    Call after auth ran (it reads `request.state.user_id` set by `get_current_user`);
    falls back to the proxy-aware client IP.
    """
    user_id = getattr(request.state, "user_id", None)
    if isinstance(user_id, str) and user_id:
        return f"user:{user_id}"
    return f"ip:{_scope_client_ip(request.scope)}"


class RateLimitMiddleware:
    """Enforce per-identity RPM limits on write and run endpoints."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        method = str(scope.get("method", ""))
        path = str(scope.get("path", "")).rstrip("/") or "/"
        rule = _rate_limit_rule(method, path)
        if rule is not None:
            bucket, limit = rule
            uid = await _verified_user_id(scope)
            ident = f"user:{uid}" if uid else f"ip:{_scope_client_ip(scope)}"
            retry_after = _rate_limiter.check(bucket, ident, limit)
            if retry_after is not None:
                resp = JSONResponse(
                    {"detail": "Rate limit exceeded"},
                    status_code=429,
                    headers={"Retry-After": str(retry_after)},
                )
                await resp(scope, receive, send)
                return

        await self.app(scope, receive, send)


class _InnerExceptionMiddleware:
    """Catch unhandled exceptions inside CORS/SecurityHeaders so 500s remain sanitized."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        response_started = False

        async def tracked_send(message: Message) -> None:
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, receive, tracked_send)
        except Exception:
            log.exception("Unhandled error during request")
            if not response_started:
                resp = JSONResponse({"detail": "Internal server error"}, status_code=500)
                await resp(scope, receive, send)


@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncIterator[None]:
    db.init_pool()
    conn = db.connect()
    try:
        db.init_schema(conn)
    finally:
        conn.close()
    tasks: set[asyncio.Task[None]] = set()
    application.state.tasks = tasks
    application.state.http = httpx.AsyncClient(
        timeout=httpx.Timeout(20.0, connect=5.0),
        limits=httpx.Limits(max_connections=40, max_keepalive_connections=20),
    )
    cfg = get_settings()
    if cfg.background_loop:
        loop_task = asyncio.create_task(reminders.loop(application.state.http))
        tasks.add(loop_task)
        loop_task.add_done_callback(tasks.discard)
    stop_workers = asyncio.Event()
    if cfg.run_mode == "inline":
        for wtask in worker.start_workers(
            application.state.http, stop_workers, cfg.worker_concurrency
        ):
            tasks.add(wtask)
            wtask.add_done_callback(tasks.discard)
    try:
        yield
    finally:
        stop_workers.set()
        pending = [t for t in tasks if not t.done()]
        for task in pending:
            task.cancel()
        if pending:
            done, still_pending = await asyncio.wait(pending, timeout=5.0)
            for task in done:
                if not task.cancelled():
                    exc = task.exception()
                    if exc is not None:
                        log.warning(
                            "Background task failed during shutdown: %s", type(exc).__name__
                        )
            if still_pending:
                log.warning("Shutdown timed out waiting for %d tasks", len(still_pending))
        await application.state.http.aclose()
        reminders.release_leader()
        db.close_pool()


_settings = get_settings()
_problems = _settings.startup_problems()
if _problems:
    raise RuntimeError("Invalid configuration: " + "; ".join(_problems))
app = FastAPI(
    title="Coverly API",
    lifespan=lifespan,
    docs_url="/docs" if _settings.docs_enabled else None,
    redoc_url="/redoc" if _settings.docs_enabled else None,
    openapi_url="/openapi.json" if _settings.docs_enabled else None,
)


@app.exception_handler(Exception)
async def _unhandled_exception(_request: Request, _exc: Exception) -> JSONResponse:
    return JSONResponse({"detail": "Internal server error"}, status_code=500)


app.add_middleware(_InnerExceptionMiddleware)
app.add_middleware(RateLimitMiddleware)
app.add_middleware(LimitBodyMiddleware)
app.add_middleware(GZipMiddleware, minimum_size=500)
app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=_settings.cors_origins,
    allow_methods=["GET", "POST", "PUT", "DELETE"],
    allow_headers=["Content-Type", "Authorization"],
)
_allowed_hosts = [h.strip() for h in _settings.allowed_hosts.split(",") if h.strip()]
if _allowed_hosts and _allowed_hosts != ["*"]:
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=_allowed_hosts)

app.include_router(health.router)
app.include_router(plans.router)
app.include_router(jobs.router)
app.include_router(results.router)
app.include_router(study.router)
app.include_router(integrations.router)
