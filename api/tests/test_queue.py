"""DB-backed job queue: claim, heartbeat/requeue, per-user limits, quota reservation."""

import asyncio
import threading
import time
from pathlib import Path

import jwt
import pytest
from fastapi.testclient import TestClient

import db
import jobs
import worker
from config import get_settings
from pipeline import parse
from schemas import ModuleOut, TopicOut

_SECRET = "test-secret-key-at-least-32-bytes!"  # noqa: S105


def _hdr(sub: str) -> dict[str, str]:
    payload = {
        "sub": sub,
        "aud": "authenticated",
        "exp": int(time.time()) + 3600,
        "email": f"{sub}@example.com",
    }
    return {"Authorization": f"Bearer {jwt.encode(payload, _SECRET, algorithm='HS256')}"}


@pytest.fixture(autouse=True)
def _fake_parse(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GROQ_API_KEY_1", "k")
    monkeypatch.setenv("YOUTUBE_API_KEY", "yt")
    get_settings.cache_clear()

    async def fake_parse(_c: object, _t: str) -> tuple[str, list[ModuleOut], int]:
        return "P", [ModuleOut(name="M", topics=[TopicOut(topic_id="t1", name="T1")])], 1

    monkeypatch.setattr(parse, "parse_plan", fake_parse)


@pytest.fixture
def auth_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SUPABASE_JWT_SECRET", _SECRET)
    get_settings.cache_clear()


def _mk_plan(client: TestClient, headers: dict[str, str] | None = None) -> str:
    r = client.post(
        "/plans", json={"text": "x", "level": "interview", "language": "en"}, headers=headers
    )
    assert r.status_code == 200, r.text
    return str(r.json()["plan_id"])


def _queued(
    conn: db.Connection, jid: str, plan_id: str, started: str = "2020-01-01 00:00:00"
) -> None:
    conn.execute(
        "INSERT INTO jobs (id, plan_id, status, started_at, updated_at) VALUES (?,?,'queued',?,?)",
        (jid, plan_id, started, started),
    )
    conn.commit()


def test_claim_is_exclusive(db_path: Path, conn: db.Connection) -> None:
    conn.execute(
        "INSERT INTO plans (id, title, raw_input, level, language) VALUES ('p','t','r','deep','en')"
    )
    for i in range(5):
        _queued(conn, f"j{i}", "p", f"2020-01-01 00:00:0{i}")
    claimed: list[str] = []
    lock = threading.Lock()

    def grab(name: str) -> None:
        while (c := jobs.claim_next(name)) is not None:
            with lock:
                claimed.append(c[0])

    ts = [threading.Thread(target=grab, args=(f"w{i}",)) for i in range(4)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert sorted(claimed) == [f"j{i}" for i in range(5)]  # each exactly once
    row = conn.execute("SELECT claimed_by, attempts, status FROM jobs WHERE id='j0'").fetchone()
    assert row is not None and row["claimed_by"] and row["attempts"] == 1
    assert row["status"] == "searching"


def test_claim_oldest_first_and_skips_claimed(db_path: Path, conn: db.Connection) -> None:
    conn.execute(
        "INSERT INTO plans (id, title, raw_input, level, language) VALUES ('p','t','r','deep','en')"
    )
    _queued(conn, "new", "p", "2021-01-01 00:00:00")
    _queued(conn, "old", "p", "2020-01-01 00:00:00")
    first = jobs.claim_next("a")
    second = jobs.claim_next("b")
    assert first is not None and first[0] == "old"
    assert second is not None and second[0] == "new"
    assert jobs.claim_next("c") is None


def test_stale_claim_requeued_then_failed(db_path: Path, conn: db.Connection) -> None:
    conn.execute(
        "INSERT INTO plans (id, title, raw_input, level, language) VALUES ('p','t','r','deep','en')"
    )
    _queued(conn, "j", "p")
    assert jobs.claim_next("w1") is not None
    assert jobs.heartbeat("j", "w1") is True
    assert jobs.heartbeat("j", "other") is False
    assert jobs.requeue_stale() == (0, 0)  # fresh heartbeat
    old = db.utc_cutoff(conn, minutes=10)
    conn.execute("UPDATE jobs SET heartbeat_at=? WHERE id='j'", (old,))
    conn.commit()
    assert jobs.requeue_stale() == (1, 0)
    row = conn.execute("SELECT status, claimed_by FROM jobs WHERE id='j'").fetchone()
    assert row is not None and row["status"] == "queued" and row["claimed_by"] is None
    for _ in range(2):  # attempts 2 and 3
        assert jobs.claim_next("w2") is not None
        conn.execute("UPDATE jobs SET heartbeat_at=? WHERE id='j'", (old,))
        conn.commit()
        jobs.requeue_stale()
    row = conn.execute("SELECT status, message, attempts FROM jobs WHERE id='j'").fetchone()
    assert row is not None and row["status"] == "failed" and row["attempts"] == 3
    assert "attempts" in row["message"]


def test_release_claim_requeues(db_path: Path, conn: db.Connection) -> None:
    conn.execute(
        "INSERT INTO plans (id, title, raw_input, level, language) VALUES ('p','t','r','deep','en')"
    )
    _queued(conn, "j", "p")
    assert jobs.claim_next("w1") is not None
    jobs.release_claim("j", "w1")
    again = jobs.claim_next("w2")
    assert again is not None and again[0] == "j"


def test_per_user_concurrent_and_daily_limits(
    client: TestClient, conn: db.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    pid = _mk_plan(client)
    other = _mk_plan(client)
    assert client.post(f"/plans/{pid}/run").status_code == 200
    r = client.post(f"/plans/{other}/run")
    assert r.status_code == 429
    assert r.json()["detail"]["code"] == "too_many_concurrent_runs"
    assert r.json()["detail"]["plan_id"] == pid
    assert int(r.headers["Retry-After"]) > 0
    conn.execute("UPDATE jobs SET status='done'")
    conn.commit()
    monkeypatch.setenv("MAX_PLANS_PER_DAY", "1")
    get_settings.cache_clear()
    r = client.post(f"/plans/{other}/run")
    assert r.status_code == 429 and r.json()["detail"]["code"] == "daily_plan_limit"


def test_global_lock_removed_two_users_run(client: TestClient, auth_env: None) -> None:
    ha, hb = _hdr("user-a"), _hdr("user-b")
    pa, pb = _mk_plan(client, ha), _mk_plan(client, hb)
    assert client.post(f"/plans/{pa}/run", headers=ha).status_code == 200
    assert client.post(f"/plans/{pb}/run", headers=hb).status_code == 200  # was 429 before
    # same user still capped at one concurrent run
    pa2 = _mk_plan(client, ha)
    r = client.post(f"/plans/{pa2}/run", headers=ha)
    assert r.status_code == 429 and r.json()["detail"]["code"] == "too_many_concurrent_runs"


def test_quota_reserved_then_reconciled(client: TestClient, conn: db.Connection) -> None:
    pid = _mk_plan(client)
    r = client.post(f"/plans/{pid}/run")
    assert r.status_code == 200
    reserved = jobs.quota_reservation(1)
    assert reserved >= 100
    assert jobs.quota_used_today(conn) == reserved  # counted before the job even starts
    row = conn.execute("SELECT quota_reserved FROM jobs").fetchone()
    assert row is not None and row["quota_reserved"] == reserved
    # worker reports lower actual usage and finishes: reservation replaced by actuals
    conn.execute("UPDATE jobs SET status='done', quota_units=?, quota_reserved=0", (reserved - 50,))
    conn.commit()
    assert jobs.quota_used_today(conn) == reserved - 50


def test_quota_full_rejects_with_code(
    client: TestClient, conn: db.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    pid = _mk_plan(client)
    monkeypatch.setenv("DAILY_QUOTA_LIMIT", str(jobs.quota_reservation(1) - 1))
    get_settings.cache_clear()
    r = client.post(f"/plans/{pid}/run")
    assert r.status_code == 429 and r.json()["detail"]["code"] == "quota_full_today"
    assert conn.execute("SELECT COUNT(*) AS n FROM jobs").fetchone() == {"n": 0}


def test_reservation_counts_inflight_actuals_over_reserved(conn: db.Connection) -> None:
    conn.execute(
        "INSERT INTO plans (id, title, raw_input, level, language) VALUES ('p','t','r','deep','en')"
    )
    conn.execute(
        "INSERT INTO jobs (id, plan_id, status, quota_units, quota_reserved)"
        " VALUES ('a','p','searching',300,200), ('b','p','queued',0,150)"
    )
    conn.commit()
    assert jobs.quota_used_today(conn) == 450


def test_leader_always_true_on_sqlite(db_path: Path) -> None:
    import reminders

    assert reminders.is_leader() is True


def test_worker_runs_queued_job_to_failure_gracefully(
    client: TestClient, conn: db.Connection
) -> None:
    pid = _mk_plan(client)
    jid = client.post(f"/plans/{pid}/run").json()["job_id"]
    assert asyncio.run(worker.run_pending()) == 1
    row = conn.execute("SELECT status, claimed_by FROM jobs WHERE id=?", (jid,)).fetchone()
    assert row is not None and row["status"] in ("done", "failed") and row["claimed_by"]


def test_transcript_warnings_one_message_per_cause() -> None:
    from jobs import transcript_warnings

    assert transcript_warnings(0, 0, 0) == []
    both = transcript_warnings(3, 1, 2)
    assert len(both) == 1 and "blocked by YouTube" in both[0] and "timed out" in both[0]
    assert len(transcript_warnings(3, 0, 0)) == 1
    assert len(transcript_warnings(0, 4, 0)) == 1
    assert len(transcript_warnings(0, 4, 2)) == 1
