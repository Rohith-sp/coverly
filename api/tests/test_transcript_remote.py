import asyncio
from collections.abc import Iterator

import pytest

import db
import reminders
import transcript_queue as tq
import worker
from config import get_settings
from pipeline import transcripts
from schemas import Transcript, TranscriptLine

VID = "abcdefghijk"
VID2 = "bcdefghijkl"


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture(autouse=True)
def _videos(conn: db.Connection, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    for v in (VID, VID2):
        conn.execute(
            "INSERT INTO videos (id, title, channel_id, channel_title, duration_s, views, likes,"
            " description) VALUES (?, 't', 'c', 'c', 600, 1, 1, '')",
            (v,),
        )
    conn.commit()
    monkeypatch.setattr(transcripts, "_remote_ok", 0)
    monkeypatch.setattr(transcripts, "_remote_timeouts", 0)
    monkeypatch.setattr(transcripts, "_local_blocked_until", 0.0)
    yield


def _tr(vid: str = VID) -> Transcript:
    return Transcript(
        video_id=vid,
        language="en",
        source="manual",
        lines=[TranscriptLine(start_s=0, duration_s=2, text="hi")],
    )


def _mode(monkeypatch: pytest.MonkeyPatch, mode: str, wait: str = "5") -> None:
    monkeypatch.setenv("TRANSCRIPT_MODE", mode)
    monkeypatch.setenv("TRANSCRIPT_REMOTE_WAIT_S", wait)
    get_settings.cache_clear()


def _count(conn: db.Connection) -> int:
    row = conn.execute("SELECT COUNT(*) AS n FROM transcript_tasks").fetchone()
    assert row is not None
    return int(row["n"])


def test_enqueue_idempotent(conn: db.Connection) -> None:
    tq.enqueue(VID, ["en"])
    tq.enqueue(VID, ["en"])
    assert _count(conn) == 1


def test_claim_exclusive(conn: db.Connection) -> None:
    tq.enqueue(VID, ["en", "hi"])
    assert tq.claim_next("w1") == (VID, ["en", "hi"])
    assert tq.claim_next("w2") is None


def test_failed_requeued_after_backoff(
    conn: db.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TRANSCRIPT_RETRY_BACKOFF_S", "0")
    get_settings.cache_clear()
    tq.enqueue(VID, ["en"])
    tq.claim_next("w1")
    tq.finish(VID, "w1", "blocked")
    tq.enqueue(VID, ["en"])
    assert tq.claim_next("w2") is not None


def test_stale_claim_requeued(conn: db.Connection, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TRANSCRIPT_CLAIM_STALE_S", "10")
    get_settings.cache_clear()
    tq.enqueue(VID, ["en"])
    tq.claim_next("w1")
    assert tq.requeue_stale() == 0
    conn.execute("UPDATE transcript_tasks SET claimed_at='2000-01-01 00:00:00'")
    conn.commit()
    assert tq.requeue_stale() == 1
    assert tq.claim_next("w2") is not None


@pytest.mark.anyio
async def test_remote_wait_returns_when_worker_fills_cache(
    conn: db.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    _mode(monkeypatch, "remote")

    async def fake_worker() -> None:
        while (claimed := await asyncio.to_thread(tq.claim_next, "w")) is None:  # noqa: ASYNC110
            await asyncio.sleep(0.05)
        tq.store(_tr(claimed[0]))
        tq.finish(claimed[0], "w")

    task = asyncio.create_task(fake_worker())
    tr = await transcripts.fetch_transcript(VID, ["en"], asyncio.Semaphore(1))
    await task
    assert tr.source == "manual" and tr.lines and not tr.blocked
    assert transcripts.remote_stats() == (1, 0)


@pytest.mark.anyio
async def test_remote_timeout_degrades(
    conn: db.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    _mode(monkeypatch, "remote", wait="0.3")
    tr = await transcripts.fetch_transcript(VID, ["en"], asyncio.Semaphore(1))
    assert tr.source == "none" and tr.blocked
    assert transcripts.remote_stats() == (0, 1)


@pytest.mark.anyio
async def test_auto_switches_after_block(
    conn: db.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    _mode(monkeypatch, "auto", wait="0.2")
    calls: list[str] = []

    def blocked(video_id: str, languages: list[str]) -> Transcript:
        calls.append(video_id)
        return transcripts._empty(video_id, blocked=True)

    monkeypatch.setattr(transcripts, "_fetch_sync", blocked)
    sem = asyncio.Semaphore(1)
    await transcripts.fetch_transcript(VID, ["en"], sem)
    await transcripts.fetch_transcript(VID2, ["en"], sem)
    assert calls == [VID]  # second video skipped local during cooldown
    assert _count(conn) == 2


@pytest.mark.anyio
async def test_transcripts_role_skips_job_loop(
    conn: db.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    started: list[str] = []

    def fake_jobs(*a: object, **k: object) -> list[asyncio.Task[None]]:
        started.append("jobs")
        return []

    def fake_tr(*a: object, **k: object) -> list[asyncio.Task[None]]:
        started.append("tr")
        return []

    monkeypatch.setattr(worker, "start_workers", fake_jobs)
    monkeypatch.setattr(worker, "start_transcript_workers", fake_tr)

    async def fake_loop(*a: object, **k: object) -> None:
        started.append("loop")

    monkeypatch.setattr(reminders, "loop", fake_loop)
    monkeypatch.setattr(db, "init_pool", lambda: None)
    monkeypatch.setattr(db, "close_pool", lambda: None)
    monkeypatch.setattr(worker, "init_observability", lambda: None)
    monkeypatch.setattr(worker, "SHUTDOWN_GRACE_S", 0.1)

    async def run(role: str) -> None:
        started.clear()
        t = asyncio.create_task(worker._main(role))
        await asyncio.sleep(0.2)
        import os
        import signal

        os.kill(os.getpid(), signal.SIGINT)
        await asyncio.wait_for(t, 5)

    await run("transcripts")
    assert started == ["tr"]
    await run("jobs")
    assert "tr" not in started and "jobs" in started
