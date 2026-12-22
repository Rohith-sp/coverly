import json
import logging
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

import db
import observability
from config import get_settings


def test_json_formatter_includes_extras() -> None:
    rec = logging.LogRecord("x.y", logging.WARNING, "f", 1, "hello %s", ("w",), None)
    rec.job_id = "j1"
    rec.video_id = "v1"
    out = json.loads(observability.JsonFormatter().format(rec))
    assert out["msg"] == "hello w"
    assert (out["level"], out["logger"], out["job_id"], out["video_id"]) == (
        "WARNING",
        "x.y",
        "j1",
        "v1",
    )
    assert "ts" in out
    assert "stage" not in out


def test_sentry_off_without_dsn(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SENTRY_DSN", "")
    get_settings.cache_clear()
    with patch("observability.sentry_sdk.init") as init:
        assert observability.init_sentry() is False
        init.assert_not_called()


def test_sentry_init_with_dsn(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SENTRY_DSN", "https://k@example.ingest.sentry.io/1")
    monkeypatch.setenv("SENTRY_TRACES_SAMPLE_RATE", "0.1")
    get_settings.cache_clear()
    with patch("observability.sentry_sdk.init") as init:
        assert observability.init_sentry() is True
        kwargs = init.call_args.kwargs
        assert kwargs["send_default_pii"] is False
        assert kwargs["traces_sample_rate"] == 0.1


def test_scrub_removes_auth_and_cookies() -> None:
    event = {"request": {"headers": {"Authorization": "x", "Accept": "y"}, "cookies": {"a": "b"}}}
    out = observability._scrub(event, {})  # type: ignore[arg-type]
    assert out is not None
    assert out["request"]["headers"] == {"Accept": "y"}
    assert "cookies" not in out["request"]


def test_ready_ok(client: TestClient) -> None:
    r = client.get("/health/ready")
    assert r.status_code == 200
    assert r.json() == {"ok": True}


def test_ready_503_on_db_failure(client: TestClient) -> None:
    with patch.object(db, "connect", side_effect=OSError("down")):
        r = client.get("/health/ready")
    assert r.status_code == 503
