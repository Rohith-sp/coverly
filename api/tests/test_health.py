import asyncio
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest
from fastapi import APIRouter
from fastapi.testclient import TestClient
from pydantic import ValidationError

from config import get_settings
from schemas import ParsedModule, ParsedPlan, PlanCreate, ResultItem, TopicOut, TopicRef


def test_health(client: TestClient) -> None:
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json() == {"ok": True, "quota_used_today": 0}
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["x-frame-options"] == "DENY"
    assert r.headers["referrer-policy"] == "no-referrer"
    assert r.headers["permissions-policy"] == "camera=(), microphone=(), geolocation=()"
    assert r.headers["content-security-policy"] == "default-src 'none'; frame-ancestors 'none'"


def test_no_store_on_plan_and_job_routes(client: TestClient) -> None:
    r_plan = client.get("/plans/missing")
    assert r_plan.status_code == 404
    assert r_plan.headers["cache-control"] == "no-store"

    r_job = client.get("/jobs/missing")
    assert r_job.status_code == 404
    assert r_job.headers["cache-control"] == "no-store"


def test_invalid_content_length_and_chunked_body_limit(client: TestClient) -> None:
    for bad in ("abc", "-1"):
        r = client.post("/plans", content=b"{}", headers={"Content-Length": bad})
        assert r.status_code == 400

    def chunks() -> Iterator[bytes]:
        for _ in range(12):
            yield b"x" * 10_000

    r_chunked = client.post(
        "/plans", content=chunks(), headers={"Content-Type": "application/json"}
    )
    assert r_chunked.status_code == 413


def test_rate_limiter_429_and_reset(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from main import reset_rate_limiter

    monkeypatch.setenv("RATE_LIMIT_RUN_RPM", "2")
    get_settings.cache_clear()
    try:
        assert client.post("/plans/missing/run").status_code == 404
        assert client.post("/plans/missing/run").status_code == 404
        blocked = client.post("/plans/missing/run")
        assert blocked.status_code == 429
        assert int(blocked.headers["retry-after"]) >= 1

        reset_rate_limiter()
        assert client.post("/plans/missing/run").status_code == 404
    finally:
        reset_rate_limiter()
        get_settings.cache_clear()


def test_schema_security_validations() -> None:
    ok = PlanCreate(text="Module 1\n\t- Topic A\r\n", level="beginner", language="en")
    assert "Module 1" in ok.text

    with pytest.raises(ValidationError):
        PlanCreate(text="bad\x00input", level="beginner", language="en")
    with pytest.raises(ValidationError):
        PlanCreate(text="bad\x07bell", level="beginner", language="en")
    with pytest.raises(ValidationError):
        PlanCreate(text="ok", level="beginner", language="en", budget_hours=float("nan"))

    with pytest.raises(ValidationError):
        ParsedPlan(title="Bad\x00Title", modules=[ParsedModule(name="M", topics=["T"])])
    with pytest.raises(ValidationError):
        ParsedModule(name="Bad\x00Mod", topics=["T"])
    with pytest.raises(ValidationError):
        ParsedModule(name="Mod", topics=["Bad\x00Topic"])

    valid_topic = TopicRef(topic_id="t1", name="T1", depth=1)
    item = ResultItem(
        video_id="abc",
        title="Video",
        channel="Chan",
        thumbnail="https://i.ytimg.com/vi/abc/mqdefault.jpg",
        start_s=0,
        end_s=60,
        url="https://youtu.be/abc?t=0",
        topics=[valid_topic],
        reason="Covers T1",
    )
    assert item.video_id == "abc"

    with pytest.raises(ValidationError):
        ResultItem(
            video_id="abc",
            title="Video",
            channel="Chan",
            thumbnail="https://i.ytimg.com/vi/abc/mqdefault.jpg",
            start_s=0,
            end_s=60,
            url="javascript:alert(1)",
            topics=[valid_topic],
            reason="Covers T1",
        )
    with pytest.raises(ValidationError):
        ResultItem(
            video_id="abc",
            title="Video",
            channel="Chan",
            thumbnail="https://evil.example.com/thumb.jpg",
            start_s=0,
            end_s=60,
            url="https://www.youtube.com/watch?v=abc",
            topics=[valid_topic],
            reason="Covers T1",
        )
    with pytest.raises(ValidationError):
        TopicOut(topic_id="a" * 65, name="Too long id")


def test_lifespan_http_and_task_cancellation_and_sanitized_500(db_path: Path) -> None:
    from main import app

    crash_router = APIRouter()

    @crash_router.get("/_test_boom")
    def boom() -> dict[str, str]:
        raise RuntimeError("secret-db-details")

    app.include_router(crash_router)
    try:
        with TestClient(app, raise_server_exceptions=False) as c:
            assert isinstance(app.state.http, httpx.AsyncClient)
            assert not app.state.http.is_closed
            r = c.get("/_test_boom", headers={"Origin": "http://localhost:3000"})
            assert r.status_code == 500
            assert r.json() == {"detail": "Internal server error"}
            assert r.headers["access-control-allow-origin"] == "http://localhost:3000"
            assert r.headers["x-content-type-options"] == "nosniff"
        assert app.state.http.is_closed
    finally:
        app.router.routes[:] = [
            route for route in app.router.routes if getattr(route, "path", None) != "/_test_boom"
        ]


@pytest.mark.anyio
async def test_lifespan_cancels_pending_tasks_on_shutdown(db_path: Path) -> None:
    from main import app, lifespan

    cancelled = False

    async def sleepy() -> None:
        nonlocal cancelled
        try:
            await asyncio.sleep(60)
        except asyncio.CancelledError:
            cancelled = True
            raise

    async with lifespan(app):
        task = asyncio.create_task(sleepy())
        app.state.tasks.add(task)
        await asyncio.sleep(0)

    assert cancelled
    assert task.done()
    assert app.state.http.is_closed
