"""Postgres-only code paths against a real server. Skipped unless TEST_PG_URL is set.

Example: TEST_PG_URL=postgresql://postgres:test@localhost:55432/coverly
"""

import asyncio
import os
import threading
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

import db
import jobs
import reminders
import transcript_queue
import worker
from config import get_settings
from pipeline import channels
from schemas import Video

PG_URL = os.environ.get("TEST_PG_URL", "")
pytestmark = pytest.mark.skipif(not PG_URL, reason="TEST_PG_URL not set")


@pytest.fixture
def pg(monkeypatch: pytest.MonkeyPatch) -> Iterator[db.Connection]:
    """Fresh empty `public` schema, app pointed at Postgres, yielding an open connection."""
    monkeypatch.setenv("DB_URL", PG_URL)
    get_settings.cache_clear()
    db.close_pool()
    c = db.connect()
    c.execute("DROP SCHEMA public CASCADE")
    c.execute("CREATE SCHEMA public")
    c.commit()
    yield c
    c.close()
    db.close_pool()
    get_settings.cache_clear()


@pytest.fixture
def pg_ready(pg: db.Connection) -> db.Connection:
    db.init_schema(pg)
    pg.execute(
        "INSERT INTO plans (id, title, raw_input, level, language) VALUES ('p','t','r','deep','en')"
    )
    pg.commit()
    return pg


def _versions(conn: db.Connection) -> list[int]:
    rows = conn.execute("SELECT version FROM schema_version ORDER BY version").fetchall()
    return [int(r["version"]) for r in rows]


def _tables(conn: db.Connection) -> set[str]:
    rows = conn.execute("SELECT tablename FROM pg_tables WHERE schemaname='public'").fetchall()
    return {str(r["tablename"]) for r in rows}


def test_localhost_dsn_does_not_force_ssl(pg: db.Connection) -> None:
    assert "sslmode" not in get_settings().postgres_url


def test_init_schema_and_migrations_idempotent(pg: db.Connection) -> None:
    db.init_schema(pg)
    expected = [v for v, _s, _p in db.MIGRATIONS]
    assert _versions(pg) == sorted({1, *expected})
    assert {1, 2, 3, 4, 5} <= set(_versions(pg))
    before = _tables(pg)
    db.init_schema(pg)
    assert _versions(pg) == sorted({1, *expected})
    assert _tables(pg) == before
    assert {"tag_cache", "channel_index", "indexed_videos", "transcript_tasks"} <= before


def test_upgrade_from_baseline_only(pg: db.Connection) -> None:
    db.init_schema(pg)
    # Simulate a DB that only ever ran the baseline: drop everything migrations add.
    pg.execute("DROP TABLE tag_cache, channel_index, indexed_videos, transcript_tasks")
    pg.execute("ALTER TABLE results DROP COLUMN warnings_json")
    pg.execute("DELETE FROM schema_version WHERE version > 1")
    pg.commit()
    assert _versions(pg) == [1]
    db.init_schema(pg)
    assert {1, 2, 3, 4, 5} <= set(_versions(pg))
    cols = {
        str(r["column_name"])
        for r in pg.execute(
            "SELECT column_name FROM information_schema.columns WHERE table_name='results'"
        ).fetchall()
    }
    assert "warnings_json" in cols
    assert {"tag_cache", "channel_index", "indexed_videos", "transcript_tasks"} <= _tables(pg)


def test_concurrent_init_schema(pg: db.Connection) -> None:
    errors: list[BaseException] = []

    def go() -> None:
        c = db.connect()
        try:
            db.init_schema(c)
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)
        finally:
            c.close()

    ts = [threading.Thread(target=go) for _ in range(4)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert errors == []
    assert 5 in _versions(pg)


def _queued(conn: db.Connection, jid: str, n: int) -> None:
    conn.execute(
        "INSERT INTO jobs (id, plan_id, status, started_at) VALUES (?, 'p', 'queued', ?)",
        (jid, datetime(2020, 1, 1, 0, 0, n, tzinfo=UTC)),
    )


def test_job_claim_exclusive_under_concurrency(pg_ready: db.Connection) -> None:
    for i in range(12):
        _queued(pg_ready, f"j{i}", i)
    pg_ready.commit()
    claimed: list[str] = []
    lock = threading.Lock()
    barrier = threading.Barrier(6)

    def grab(name: str) -> None:
        barrier.wait()
        while (c := jobs.claim_next(name)) is not None:
            with lock:
                claimed.append(c[0])

    ts = [threading.Thread(target=grab, args=(f"w{i}",)) for i in range(6)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert sorted(claimed) == sorted(f"j{i}" for i in range(12))
    row = pg_ready.execute("SELECT attempts, status FROM jobs WHERE id='j0'").fetchone()
    assert row is not None and row["attempts"] == 1 and row["status"] == "searching"


def test_job_stale_requeue_and_attempts_cap(pg_ready: db.Connection) -> None:
    _queued(pg_ready, "j", 0)
    pg_ready.commit()
    for attempt in range(1, jobs.MAX_ATTEMPTS + 1):
        assert jobs.claim_next("w") is not None
        pg_ready.execute(
            "UPDATE jobs SET heartbeat_at=? WHERE id='j'",
            (datetime.now(UTC) - timedelta(hours=1),),
        )
        pg_ready.commit()
        requeued, failed = jobs.requeue_stale(stale_after_s=60)
        if attempt < jobs.MAX_ATTEMPTS:
            assert (requeued, failed) == (1, 0)
        else:
            assert (requeued, failed) == (0, 1)
    row = pg_ready.execute("SELECT status, claimed_by FROM jobs WHERE id='j'").fetchone()
    assert row is not None and row["status"] == "failed" and row["claimed_by"] is None
    assert jobs.claim_next("w") is None


def test_heartbeat_and_release_claim(pg_ready: db.Connection) -> None:
    _queued(pg_ready, "j", 0)
    pg_ready.commit()
    assert jobs.claim_next("w") == ("j", "p")
    assert jobs.heartbeat("j", "w") is True
    assert jobs.heartbeat("j", "other") is False
    jobs.release_claim("j", "w")
    assert jobs.claim_next("w2") == ("j", "p")


def test_quota_reservation_no_overshoot_under_concurrency(
    pg_ready: db.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Concurrent POST /plans/{id}/run: advisory lock serializes check + reserve."""
    from main import app

    monkeypatch.setenv("DAILY_QUOTA_LIMIT", "1000")
    monkeypatch.setenv("MAX_CONCURRENT_RUNS_PER_USER", "50")
    monkeypatch.setenv("MAX_PLANS_PER_DAY", "50")
    get_settings.cache_clear()
    cfg = get_settings()
    # Each plan has 1 uncached topic -> reservation = 100 + 1 + ceil(per_topic/50).
    per = jobs.quota_reservation(1)
    n_plans = 12
    for i in range(n_plans):
        pg_ready.execute(
            "INSERT INTO plans (id, title, raw_input, level, language)"
            " VALUES (?, 't', 'r', 'deep', 'en')",
            (f"q{i}",),
        )
        pg_ready.execute(
            "INSERT INTO topics (id, plan_id, module, name, position, required_depth)"
            " VALUES ('t0', ?, 'm', 'n', 0, 2)",
            (f"q{i}",),
        )
    pg_ready.commit()
    ok = 0
    full = 0
    lock = threading.Lock()
    barrier = threading.Barrier(n_plans)

    def hit(i: int) -> None:
        nonlocal ok, full
        barrier.wait()
        r = client.post(f"/plans/q{i}/run")
        with lock:
            if r.status_code == 200:
                ok += 1
            elif r.status_code == 429:
                full += 1

    ts = [threading.Thread(target=hit, args=(i,)) for i in range(n_plans)]
    with TestClient(app) as client:
        for t in ts:
            t.start()
        for t in ts:
            t.join()
    expected_ok = min(n_plans, cfg.daily_quota_limit // per)
    assert ok + full == n_plans
    assert ok == expected_ok
    total = jobs.quota_used_today(pg_ready)
    assert total <= cfg.daily_quota_limit


def test_leader_advisory_lock_single_holder(pg: db.Connection) -> None:
    db.init_schema(pg)
    reminders.release_leader()
    assert reminders.is_leader() is True
    first = reminders._leader_conn
    assert first is not None
    # A second process (separate session) cannot take the lock.
    import psycopg

    other = psycopg.connect(get_settings().postgres_url, autocommit=True)
    try:
        row = other.execute(
            "SELECT pg_try_advisory_lock(%s)", (reminders.LEADER_LOCK_KEY,)
        ).fetchone()
        assert row is not None and row[0] is False
        reminders.release_leader()
        row = other.execute(
            "SELECT pg_try_advisory_lock(%s)", (reminders.LEADER_LOCK_KEY,)
        ).fetchone()
        assert row is not None and row[0] is True
    finally:
        other.close()
        reminders.release_leader()


def test_transcript_tasks_enqueue_idempotent_and_claim_exclusive(pg_ready: db.Connection) -> None:
    for _ in range(3):
        for i in range(10):
            transcript_queue.enqueue(f"v{i}", ["en", "hi"])
    n = pg_ready.execute("SELECT COUNT(*) AS n FROM transcript_tasks").fetchone()
    assert n is not None and n["n"] == 10
    claimed: list[str] = []
    lock = threading.Lock()
    barrier = threading.Barrier(5)

    def grab(name: str) -> None:
        barrier.wait()
        while (c := transcript_queue.claim_next(name)) is not None:
            assert c[1] == ["en", "hi"]
            with lock:
                claimed.append(c[0])

    ts = [threading.Thread(target=grab, args=(f"w{i}",)) for i in range(5)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert sorted(claimed) == sorted(f"v{i}" for i in range(10))
    transcript_queue.finish("v0", claimed_by_of(pg_ready, "v0"), error="boom")
    assert transcript_queue.poll("v0") == ("failed", None)
    pg_ready.execute(
        "UPDATE transcript_tasks SET claimed_at=? WHERE video_id='v1'",
        (datetime.now(UTC) - timedelta(hours=1),),
    )
    pg_ready.commit()
    assert transcript_queue.requeue_stale() == 1
    assert transcript_queue.claim_next("z") is not None


def claimed_by_of(conn: db.Connection, vid: str) -> str:
    row = conn.execute(
        "SELECT claimed_by FROM transcript_tasks WHERE video_id=?", (vid,)
    ).fetchone()
    assert row is not None
    return str(row["claimed_by"])


def test_transcript_store_load_roundtrip(pg_ready: db.Connection) -> None:
    from schemas import Transcript, TranscriptLine

    v = Video(
        id="v1",
        title="T",
        channel_id="c",
        channel_title="C",
        duration_s=600,
        views=10,
        likes=1,
        published_at="2024-01-02T03:04:05Z",
        description="",
    )
    jobs._store_videos(pg_ready, [v])
    tr = Transcript(
        video_id="v1",
        language="en",
        source="manual",
        lines=[TranscriptLine(start_s=0, duration_s=5, text="hi")],
    )
    transcript_queue.store(tr)
    transcript_queue.store(tr)  # upsert path
    loaded = transcript_queue.load("v1")
    assert loaded is not None and loaded.lines[0].text == "hi"


def test_search_cache_and_tag_cache_upserts(pg_ready: db.Connection) -> None:
    from pipeline import tag
    from schemas import Topic

    topic = Topic(topic_id="t0", module="m", name="Auth", position=0, required_depth=2)
    jobs._store_search(pg_ready, [topic], {"t0": ["a"]}, "en")
    jobs._store_search(pg_ready, [topic], {"t0": ["a", "b"]}, "en")  # ON CONFLICT update
    rows = pg_ready.execute("SELECT video_ids FROM search_cache").fetchall()
    assert len(rows) == 1 and rows[0]["video_ids"] == '["a", "b"]'
    hits, misses = jobs._cached_search(pg_ready, [topic], "en")
    assert hits == {"t0": ["a", "b"]} and misses == []

    pg_ready.execute(
        "INSERT INTO videos (id,title,channel_id,channel_title,duration_s,views,likes,"
        "description) VALUES ('v','t','c','c',600,1,1,'')"
    )
    pg_ready.execute(
        "INSERT INTO segments (id,video_id,start_s,end_s,text,source)"
        " VALUES ('s1','v',0,5,'x','manual')"
    )
    pg_ready.commit()
    e1 = tag.CacheEntry("s1", "th", "xh", 3, 0.9)
    e2 = tag.CacheEntry("s1", "th", "xh", None, 0.0)
    jobs._store_tag_cache(pg_ready, (e1,))
    jobs._store_tag_cache(pg_ready, (e2,))
    out = jobs._load_tag_cache(pg_ready, ["s1"])
    assert out == {("s1", "th", "xh"): None}


def test_channel_index_writes(pg_ready: db.Connection) -> None:
    v = Video(
        id="cv1",
        title="T",
        channel_id="ch1",
        channel_title="C",
        duration_s=600,
        views=10,
        likes=1,
        published_at="2024-01-02T03:04:05Z",
        description="d",
    )
    pg_ready.execute(
        "INSERT INTO channel_index (channel_id, handle, language, uploads_playlist_id)"
        " VALUES (?,?,?,?) ON CONFLICT (channel_id) DO NOTHING",
        ("ch1", "@h", "en", "UU1"),
    )
    channels._store(pg_ready, [v], "en")
    channels._store(pg_ready, [v], "en")  # idempotent
    n = pg_ready.execute("SELECT COUNT(*) AS n FROM indexed_videos").fetchone()
    assert n is not None and n["n"] == 1
    n2 = pg_ready.execute("SELECT COUNT(*) AS n FROM videos").fetchone()
    assert n2 is not None and n2["n"] == 1


def test_full_api_flow_on_postgres(pg: db.Connection, monkeypatch: pytest.MonkeyPatch) -> None:
    from main import app
    from tests.test_api import apply_mocks

    apply_mocks(monkeypatch)
    with TestClient(app) as c:
        r = c.post("/plans", json={"text": "2", "level": "interview", "language": "en"})
        assert r.status_code == 200, r.text
        pid = r.json()["plan_id"]
        r = c.post(f"/plans/{pid}/run")
        assert r.status_code == 200, r.text
        assert asyncio.run(worker.run_pending()) == 1
        job = c.get(f"/jobs/{r.json()['job_id']}").json()
        assert job["status"] == "done", job
        res = c.get(f"/plans/{pid}/result")
        assert res.status_code == 200, res.text
        assert res.json()["items"]
        # cached re-run
        r2 = c.post(f"/plans/{pid}/run")
        assert r2.status_code == 200, r2.text
        assert asyncio.run(worker.run_pending()) == 1


def test_migrations_6_and_7_on_postgres(pg: db.Connection) -> None:
    db.init_schema(pg)
    assert _versions(pg) == [1, 2, 3, 4, 5, 6, 7]
    cols = {
        str(r["column_name"])
        for r in pg.execute(
            "SELECT column_name FROM information_schema.columns WHERE table_name='item_progress'"
        ).fetchall()
    }
    assert {"cal_prev_ratio", "cal_prev_samples", "cal_after_ratio"} <= cols
    assert "maintenance_runs" in _tables(pg)
    # Upgrade from a v5 database.
    pg.execute("DROP TABLE maintenance_runs")
    for c in ("cal_prev_ratio", "cal_prev_samples", "cal_after_ratio"):
        pg.execute(f"ALTER TABLE item_progress DROP COLUMN IF EXISTS {c}")
    pg.execute("DELETE FROM schema_version WHERE version > 5")
    pg.commit()
    db.init_schema(pg)
    assert _versions(pg) == [1, 2, 3, 4, 5, 6, 7]
    assert "maintenance_runs" in _tables(pg)


def test_claim_daily_run_atomic_on_postgres(pg_ready: db.Connection) -> None:
    from datetime import date

    d1, d2 = date(2026, 1, 1), date(2026, 1, 2)
    wins: list[bool] = []
    lock = threading.Lock()
    barrier = threading.Barrier(8)

    def go() -> None:
        c = db.connect()
        try:
            barrier.wait()
            ok = channels.claim_daily_run(c, "x", d1)
            with lock:
                wins.append(ok)
        finally:
            c.close()

    ts = [threading.Thread(target=go) for _ in range(8)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert wins.count(True) == 1
    assert channels.claim_daily_run(pg_ready, "y", d1) is True
    assert channels.claim_daily_run(pg_ready, "x", date(2025, 12, 31)) is False
    assert channels.claim_daily_run(pg_ready, "x", d2) is True
