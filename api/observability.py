"""Logging format and Sentry setup shared by the API and the worker entrypoint."""

import json
import logging
import sys
from datetime import UTC, datetime
from typing import Any

import sentry_sdk
from sentry_sdk.integrations.fastapi import FastApiIntegration
from sentry_sdk.integrations.starlette import StarletteIntegration
from sentry_sdk.types import Event, Hint

from config import get_settings

TEXT_FORMAT = "%(asctime)s %(levelname)s %(name)s %(message)s"
EXTRA_FIELDS = ("job_id", "stage", "video_id")
_SENSITIVE_HEADERS = {"authorization", "cookie", "set-cookie", "x-api-key"}


class JsonFormatter(logging.Formatter):
    """One JSON object per line: ts, level, logger, msg, plus job_id/stage/video_id if set."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        for key in EXTRA_FIELDS:
            value = getattr(record, key, None)
            if value is not None:
                payload[key] = value
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str)


class _StderrHandler(logging.StreamHandler):  # type: ignore[type-arg]
    """Writes to the current `sys.stderr` (looked up per record, so test capture is safe)."""

    def __init__(self) -> None:
        super().__init__()

    @property
    def stream(self) -> Any:
        return sys.stderr

    @stream.setter
    def stream(self, _value: Any) -> None:
        return


def configure_logging() -> None:
    """Install the root handler per `LOG_FORMAT` (json|text). Safe to call repeatedly."""
    handler = _StderrHandler()
    if get_settings().log_format == "json":
        handler.setFormatter(JsonFormatter())
    else:
        handler.setFormatter(logging.Formatter(TEXT_FORMAT))
    root = logging.getLogger()
    root.handlers[:] = [h for h in root.handlers if not isinstance(h, _StderrHandler)] + [handler]
    root.setLevel(logging.INFO)
    logging.getLogger("httpx").setLevel(logging.WARNING)


def _scrub(event: Event, _hint: Hint) -> Event | None:
    """Drop auth headers and cookies from the request context before sending."""
    request = event.get("request")
    if request:
        headers = request.get("headers")
        if isinstance(headers, dict):
            request["headers"] = {
                k: v for k, v in headers.items() if str(k).lower() not in _SENSITIVE_HEADERS
            }
        request.pop("cookies", None)
    return event


def init_sentry() -> bool:
    """Start Sentry when `SENTRY_DSN` is set. Returns whether it was enabled."""
    cfg = get_settings()
    if not cfg.sentry_dsn:
        return False
    sentry_sdk.init(
        dsn=cfg.sentry_dsn,
        environment=cfg.sentry_environment or cfg.env,
        traces_sample_rate=cfg.sentry_traces_sample_rate,
        send_default_pii=False,
        before_send=_scrub,
        integrations=[StarletteIntegration(), FastApiIntegration()],
    )
    return True


def init_observability() -> None:
    """Configure logging, then Sentry. Call once at process start (API and worker)."""
    configure_logging()
    init_sentry()
