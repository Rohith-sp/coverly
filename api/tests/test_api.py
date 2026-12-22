import asyncio
import sqlite3
from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient

import db
import jobs
import llm
import worker
from pipeline import parse, search, tag, transcripts
from schemas import (
    ModuleOut,
    Segment,
    Tag,
    TopicOut,
    Transcript,
    TranscriptLine,
    Video,
)

SEARCH_CALLS: list[list[str]] = []


def _video(vid: str) -> Video:
    return Video(
        id=vid,
        title=f"Title {vid}",
        channel_id="c",
        channel_title="Chan",
        duration_s=600,
        views=1000,
        likes=50,
        published_at=None,
        description="",
    )


@pytest.fixture(autouse=True)
def mocks(monkeypatch: pytest.MonkeyPatch, db_path: Path) -> None:
    apply_mocks(monkeypatch)


def apply_mocks(monkeypatch: pytest.MonkeyPatch) -> None:
    """Stub YouTube/Groq-facing pipeline stages (shared with the Postgres integration test)."""
    monkeypatch.setenv("GROQ_API_KEY_1", "k")
    monkeypatch.setenv("YOUTUBE_API_KEY", "yt")
    from config import get_settings

    get_settings.cache_clear()
    SEARCH_CALLS.clear()

    async def fake_parse(_c: object, text: str) -> tuple[str, list[ModuleOut], int]:
        n = int(text) if text.isdigit() else 2
        if n > 40:
            raise parse.TooManyTopicsError(n, 40)
        topics = [TopicOut(topic_id=f"t{i}", name=f"Topic {i}") for i in range(n)]
        return "My plan", [ModuleOut(name="Authentication", topics=topics)], 5

    async def fake_search(
        _c: object, _k: str, topics: list[object], _l: str, _m: int
    ) -> search.SearchOutcome:
        SEARCH_CALLS.append([getattr(t, "topic_id") for t in topics])  # noqa: B009
        ids = {getattr(t, "topic_id"): ["v1"] for t in topics}  # noqa: B009
        return search.SearchOutcome(ids, 100 * len(topics), False)

    async def fake_videos(_c: object, _k: str, ids: list[str]) -> search.VideosOutcome:
        return search.VideosOutcome([_video(i) for i in ids], 1, False)

    async def fake_tr(vid: str, _l: list[str], _s: object = None) -> Transcript:
        lines = [TranscriptLine(start_s=0, duration_s=5, text="authentication basics.")]
        return Transcript(video_id=vid, language="en", source="manual", lines=lines)

    async def fake_tag(
        _c: object,
        topics: list[object],
        segs: list[Segment],
        _s: object = None,
        **_kw: object,
    ) -> tag.TagOutcome:
        tags = [
            Tag(segment_id=segs[0].id, topic_id=getattr(t, "topic_id"), depth=3, confidence=0.9)  # noqa: B009
            for t in topics
        ]
        return tag.TagOutcome(tags, 42, 0)

    monkeypatch.setattr(parse, "parse_plan", fake_parse)
    monkeypatch.setattr(search, "search_topics", fake_search)
    monkeypatch.setattr(search, "fetch_videos", fake_videos)
    monkeypatch.setattr(transcripts, "fetch_transcript", fake_tr)
    monkeypatch.setattr(tag, "tag_segments", fake_tag)


def _plan(client: TestClient, text: str = "2", **kw: object) -> str:
    body = {"text": text, "level": "interview", "language": "en", **kw}
    r = client.post("/plans", json=body)
    assert r.status_code == 200, r.text
    return str(r.json()["plan_id"])


def _run(client: TestClient, plan_id: str) -> dict[str, object]:
    r = client.post(f"/plans/{plan_id}/run")
    assert r.status_code == 200, r.text
    assert asyncio.run(worker.run_pending()) == 1
    job: dict[str, object] = client.get(f"/jobs/{r.json()['job_id']}").json()
    return job


def test_create_and_edit_plan(client: TestClient, conn: db.Connection) -> None:
    pid = _plan(client, budget_hours=2)
    plan = client.get(f"/plans/{pid}").json()
    assert plan["budget_hours"] == 2 and len(plan["modules"][0]["topics"]) == 2
    body = {
        "modules": [
            {"name": "A", "topics": [{"topic_id": "t1", "name": "Kept"}, {"name": "New"}]},
            {"name": "B", "topics": [{"name": "New"}]},
        ]
    }
    assert client.put(f"/plans/{pid}/topics", json=body).status_code == 200
    rows = conn.execute(
        "SELECT id, position, required_depth FROM topics WHERE plan_id=? ORDER BY position", (pid,)
    ).fetchall()
    assert [r["position"] for r in rows] == [0, 1, 2]
    assert rows[0]["id"] == "t1" and rows[0]["required_depth"] == 2
    assert len({r["id"] for r in rows}) == 3


def test_topic_cap_422(client: TestClient) -> None:
    assert (
        client.post("/plans", json={"text": "41", "level": "deep", "language": "en"}).status_code
        == 422
    )
    pid = _plan(client)
    too_many = {"modules": [{"name": "A", "topics": [{"name": f"n{i}"} for i in range(41)]}]}
    assert client.put(f"/plans/{pid}/topics", json=too_many).status_code == 422


def test_parse_llm_error_502(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    async def boom(*_a: object) -> tuple[str, list[ModuleOut], int]:
        raise llm.LLMRequestError("down")

    monkeypatch.setattr(parse, "parse_plan", boom)
    r = client.post("/plans", json={"text": "x", "level": "deep", "language": "en"})
    assert r.status_code == 502


def test_run_end_to_end_and_cached_rerun(client: TestClient) -> None:
    pid = _plan(client, "3")
    job = _run(client, pid)
    assert job["status"] == "done" and job["progress"] == 100
    assert job["quota_units"] == 301 and job["llm_tokens"] == 42
    res = client.get(f"/plans/{pid}/result").json()
    assert res["coverage"] == {"covered": 3, "total": 3} and res["uncovered"] == []
    item = res["items"][0]
    assert item["url"] == "https://www.youtube.com/watch?v=v1&t=0s"
    assert item["thumbnail"] == "https://i.ytimg.com/vi/v1/mqdefault.jpg"
    assert [t["name"] for t in item["topics"]] == ["Topic 0", "Topic 1", "Topic 2"]
    assert item["reason"].startswith("Covers Topic 0, Topic 1 and Topic 2 at interview depth in ")
    rerun = _run(client, pid)
    assert rerun["status"] == "done" and rerun["quota_units"] == 0
    assert len(SEARCH_CALLS) == 1


def test_stage_error_gives_partial_result(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def boom(*_a: object, **_kw: object) -> tag.TagOutcome:
        raise llm.LLMRequestError("groq down")

    monkeypatch.setattr(tag, "tag_segments", boom)
    pid = _plan(client)
    job = _run(client, pid)
    assert job["status"] == "done" and "tagging failed" in str(job["message"])
    res = client.get(f"/plans/{pid}/result").json()
    assert res["items"] == [] and len(res["uncovered"]) == 2


def test_missing_groq_key_message(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from config import get_settings

    monkeypatch.setenv("GROQ_API_KEY_1", "")
    monkeypatch.setenv("GROQ_API_KEY_2", "")
    get_settings.cache_clear()
    job = _run(client, _plan(client))
    assert job["status"] == "done" and "GROQ_API_KEY" in str(job["message"])


def test_bug_sets_failed(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    def bug(*_a: object) -> None:
        raise RuntimeError("bug")

    monkeypatch.setattr(tag, "select_segments", bug)
    job = _run(client, _plan(client))
    assert job["status"] == "failed"


def test_unknown_ids_404(client: TestClient) -> None:
    assert client.get("/plans/nope").status_code == 404
    assert client.post("/plans/nope/run").status_code == 404
    assert (
        client.put(
            "/plans/nope/topics", json={"modules": [{"name": "A", "topics": [{"name": "x"}]}]}
        ).status_code
        == 404
    )
    assert client.get("/jobs/nope").status_code == 404
    assert client.get("/plans/nope/result").status_code == 404


def test_no_result_yet_404_and_duplicate_run_409(client: TestClient, conn: db.Connection) -> None:
    pid = _plan(client)
    assert client.get(f"/plans/{pid}/result").status_code == 404
    conn.execute("INSERT INTO jobs (id, plan_id, status) VALUES ('j', ?, 'tagging')", (pid,))
    conn.commit()
    assert client.post(f"/plans/{pid}/run").status_code == 409


def test_failed_transcript_not_served_from_cache(conn: db.Connection) -> None:
    import jobs

    jobs._store_videos(conn, [_video("v1"), _video("v2")])
    jobs._store_transcript(conn, Transcript(video_id="v1", language=None, source="none", lines=[]))
    line = TranscriptLine(start_s=0, duration_s=1, text="hi")
    jobs._store_transcript(
        conn, Transcript(video_id="v2", language="en", source="auto", lines=[line])
    )
    assert set(jobs._load_transcripts(conn, ["v1", "v2"])) == {"v2"}


def test_sync_route_uses_shared_conn(client: TestClient) -> None:
    assert client.get("/health").status_code == 200


def _job(conn: db.Connection, pid: str, status: str, age_minutes: int = 0) -> None:
    ts = db.utc_cutoff(conn, minutes=age_minutes)
    conn.execute(
        "INSERT INTO jobs (id, plan_id, status, started_at, updated_at) VALUES (?, ?, ?, ?, ?)",
        (f"j-{pid}-{status}-{age_minutes}", pid, status, ts, ts),
    )
    conn.commit()


def test_edit_topics_409_while_job_active(client: TestClient, conn: db.Connection) -> None:
    pid = _plan(client)
    _job(conn, pid, "tagging")
    body = {"modules": [{"name": "A", "topics": [{"name": "x"}]}]}
    assert client.put(f"/plans/{pid}/topics", json=body).status_code == 409


def test_stale_job_reported_failed(client: TestClient, conn: db.Connection) -> None:
    pid = _plan(client)
    _job(conn, pid, "tagging", 45)
    r = client.get(f"/jobs/j-{pid}-tagging-45").json()
    assert r["status"] == "failed" and r["message"] == "Job interrupted (server restarted?)"
    row = conn.execute("SELECT status FROM jobs").fetchone()
    assert row is not None and row["status"] == "failed"


def test_other_plans_tags_survive_run(client: TestClient, conn: db.Connection) -> None:
    a, b = _plan(client), _plan(client)
    assert _run(client, a)["status"] == "done"
    row_before = conn.execute(
        "SELECT COUNT(*) AS cnt FROM segment_tags WHERE plan_id=?", (a,)
    ).fetchone()
    assert row_before is not None
    before = int(row_before["cnt"])
    assert before > 0
    assert _run(client, b)["status"] == "done"
    row_after = conn.execute(
        "SELECT COUNT(*) AS cnt FROM segment_tags WHERE plan_id=?", (a,)
    ).fetchone()
    assert row_after is not None and int(row_after["cnt"]) == before


def test_daily_quota_reservation_rejects(
    client: TestClient, conn: db.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    a, b = _plan(client), _plan(client)
    conn.execute(
        "INSERT INTO jobs (id, plan_id, status, quota_units) VALUES ('old', ?, 'done', 9900)", (a,)
    )
    conn.commit()
    r = client.post(f"/plans/{b}/run")  # 9900 + reservation for 2 topics > 10000
    assert r.status_code == 429 and r.json()["detail"]["code"] == "quota_full_today"
    assert int(r.headers["Retry-After"]) > 0
    monkeypatch.setenv("DAILY_QUOTA_LIMIT", "20000")
    from config import get_settings

    get_settings.cache_clear()
    assert client.post(f"/plans/{b}/run").status_code == 200


def test_tiny_budget_rounds_up(client: TestClient) -> None:
    pid = _plan(client, budget_hours=0.001)
    assert client.get(f"/plans/{pid}").json()["budget_hours"] == 1 / 60


def test_parse_502_is_generic(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    async def boom(*_a: object) -> tuple[str, list[ModuleOut], int]:
        raise llm.LLMRequestError("secret-body http://x")

    monkeypatch.setattr(parse, "parse_plan", boom)
    r = client.post("/plans", json={"text": "x", "level": "deep", "language": "en"})
    assert r.status_code == 502 and r.json()["detail"] == "Plan parsing failed, try again"


def test_edit_validation_and_body_limit(client: TestClient) -> None:
    pid = _plan(client)
    for mod in (
        {"name": "A\nB", "topics": [{"name": "x"}]},
        {"name": "A", "topics": [{"name": "x\x00"}]},
        {"name": "A", "topics": [{"name": "x", "topic_id": "Bad_ID"}]},
        {"name": "A", "topics": [{"name": "x" * 201}]},
    ):
        assert client.put(f"/plans/{pid}/topics", json={"modules": [mod]}).status_code == 422
    big = {"text": "x" * 120_000, "level": "deep", "language": "en"}
    assert client.post("/plans", json=big).status_code == 413


def test_health_live_and_503_on_db_outage(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    live = client.get("/health/live")
    assert live.status_code == 200 and live.json() == {"ok": True}

    def boom(*_a: object, **_kw: object) -> db.Connection:
        raise psycopg.OperationalError("pool exhausted")

    monkeypatch.setattr(db, "connect", boom)
    assert client.get("/health/live").json() == {"ok": True}
    r = client.get("/health")
    assert r.status_code == 503
    assert r.json() == {"ok": False, "detail": "database unavailable"}


def test_stale_job_does_not_overwrite_done_and_heartbeat_keeps_alive(
    client: TestClient, conn: db.Connection
) -> None:
    pid = _plan(client)
    _job(conn, pid, "done", 45)
    r_done = client.get(f"/jobs/j-{pid}-done-45")
    assert r_done.status_code == 200 and r_done.json()["status"] == "done"
    row_done = conn.execute("SELECT status FROM jobs WHERE id=?", (f"j-{pid}-done-45",)).fetchone()
    assert row_done is not None and row_done["status"] == "done"

    old_start = db.utc_cutoff(conn, minutes=45)
    recent_hb = db.utc_cutoff(conn, minutes=1)
    conn.execute(
        "INSERT INTO jobs (id, plan_id, status, started_at, updated_at) VALUES (?, ?, ?, ?, ?)",
        ("j-alive", pid, "fetching", old_start, recent_hb),
    )
    conn.commit()
    r_alive = client.get("/jobs/j-alive")
    assert r_alive.status_code == 200 and r_alive.json()["status"] == "fetching"
    assert client.post(f"/plans/{pid}/run").status_code == 409


def test_same_named_modules_preserved_in_get_plan(client: TestClient) -> None:
    pid = _plan(client)
    body = {
        "modules": [
            {"name": "Intro", "topics": [{"name": "Alpha"}]},
            {"name": "Core", "topics": [{"name": "Beta"}]},
            {"name": "Intro", "topics": [{"name": "Gamma"}]},
        ]
    }
    assert client.put(f"/plans/{pid}/topics", json=body).status_code == 200
    plan = client.get(f"/plans/{pid}").json()
    assert [m["name"] for m in plan["modules"]] == ["Intro", "Core", "Intro"]
    assert [[t["name"] for t in m["topics"]] for m in plan["modules"]] == [
        ["Alpha"],
        ["Beta"],
        ["Gamma"],
    ]


def test_cached_rerun_not_blocked_by_daily_quota(client: TestClient, conn: db.Connection) -> None:
    pid_cached = _plan(client, "2")
    assert _run(client, pid_cached)["status"] == "done"
    conn.execute(
        "INSERT INTO jobs (id, plan_id, status, quota_units) VALUES ('q-full', ?, 'done', 10000)",
        (pid_cached,),
    )
    conn.commit()
    assert client.post(f"/plans/{pid_cached}/run").status_code == 200

    pid_uncached = _plan(client, "3")
    assert client.post(f"/plans/{pid_uncached}/run").status_code == 429


def test_run_job_marks_failed_on_midrun_db_error(
    client: TestClient, conn: db.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    pid = _plan(client)

    def db_boom(*_a: object) -> None:
        raise sqlite3.OperationalError("disk full")

    monkeypatch.setattr(jobs, "_store_segments", db_boom)
    job = _run(client, pid)
    assert job["status"] == "failed" and "OperationalError" in str(job["message"])
    row = conn.execute("SELECT finished_at FROM jobs WHERE id=?", (job["job_id"],)).fetchone()
    assert row is not None and row["finished_at"] is not None
    r_res = client.get(f"/plans/{pid}/result")
    assert r_res.status_code == 404 and r_res.json()["detail"] == "No result yet"


def test_run_job_marks_failed_on_cancelled(
    client: TestClient, conn: db.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    pid = _plan(client)
    conn.execute("INSERT INTO jobs (id, plan_id, status) VALUES ('j-cancel', ?, 'queued')", (pid,))
    conn.commit()

    async def slow_search(*_a: object) -> search.SearchOutcome:
        await asyncio.sleep(10)
        return search.SearchOutcome({}, 0, False)

    monkeypatch.setattr(search, "search_topics", slow_search)

    async def cancel_run() -> None:
        tasks_set: set[asyncio.Task[None]] = set()
        t = asyncio.create_task(jobs.run_job("j-cancel", pid, None, tasks_set))
        await asyncio.sleep(0.05)
        assert t in tasks_set
        t.cancel()
        with pytest.raises(asyncio.CancelledError):
            await t
        assert t not in tasks_set

    asyncio.run(cancel_run())
    crow = conn.execute(
        "SELECT status, message, finished_at FROM jobs WHERE id='j-cancel'"
    ).fetchone()
    assert crow is not None
    assert crow["status"] == "failed"
    assert crow["message"] == "Job interrupted (server shutting down)"
    assert crow["finished_at"] is not None


def test_topic_id_64_char_collision_truncation(client: TestClient, conn: db.Connection) -> None:
    pid = _plan(client)
    long_id = "a" * 64
    body = {
        "modules": [
            {
                "name": "M",
                "topics": [
                    {"topic_id": long_id, "name": "One"},
                    {"topic_id": long_id, "name": "Two"},
                ],
            }
        ]
    }
    assert client.put(f"/plans/{pid}/topics", json=body).status_code == 200
    rows = conn.execute(
        "SELECT id FROM topics WHERE plan_id=? ORDER BY position", (pid,)
    ).fetchall()
    ids = [str(r["id"]) for r in rows]
    assert len(ids) == 2 and len(set(ids)) == 2
    assert all(1 <= len(i) <= 64 for i in ids)
    assert ids == [long_id, ("a" * 62) + "-2"]


def test_result_distinguishes_missing_plan_and_path_validation(client: TestClient) -> None:
    assert client.get("/plans/nope/result").json()["detail"] == "Plan not found"
    pid = _plan(client)
    assert client.get(f"/plans/{pid}/result").json()["detail"] == "No result yet"
    for bad in ("bad!id", "a" * 65):
        assert client.get(f"/plans/{bad}").status_code == 422
        assert client.get(f"/plans/{bad}/result").status_code == 422
        assert client.post(f"/plans/{bad}/run").status_code == 422
        assert client.get(f"/jobs/{bad}").status_code == 422


def test_fetch_transcripts_preranks_and_falls_back(
    conn: db.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    v1 = _video("v1").model_copy(update={"views": 1000, "likes": 100})
    v2 = _video("v2").model_copy(update={"views": 1000, "likes": 10})
    v3 = _video("v3").model_copy(update={"views": 1000, "likes": 1})
    jobs._store_videos(conn, [v1, v2, v3])
    fetched_ids: list[str] = []

    async def fake_tr(vid: str, _l: list[str], _s: object = None) -> Transcript:
        fetched_ids.append(vid)
        if vid == "v1":
            return Transcript(video_id=vid, language=None, source="none", lines=[])
        return Transcript(
            video_id=vid,
            language="en",
            source="manual",
            lines=[TranscriptLine(start_s=0, duration_s=5, text="ok")],
        )

    monkeypatch.setattr(transcripts, "fetch_transcript", fake_tr)
    conn.execute(
        "INSERT INTO plans (id, title, raw_input, level, language) VALUES ('p','T','r','deep','en')"
    )
    conn.execute("INSERT INTO jobs (id, plan_id, status) VALUES ('j','p','fetching')")
    conn.commit()
    run = jobs._Run("j")
    trs = asyncio.run(
        jobs._fetch_transcripts(
            run, {"t0": ["v1", "v2", "v3"]}, {"v1": v1, "v2": v2, "v3": v3}, "en", 1
        )
    )
    assert fetched_ids == ["v1", "v2"]
    assert trs["v2"].source == "manual"


def test_store_segments_cleans_stale_without_cascading_unchanged_tags(
    client: TestClient, conn: db.Connection
) -> None:
    pid = _plan(client, "1")
    jobs._store_videos(conn, [_video("v1")])
    seg0 = Segment(id="v1_00", video_id="v1", start_s=0, end_s=60, text="a", source="window")
    seg1 = Segment(id="v1_01", video_id="v1", start_s=60, end_s=120, text="b", source="window")
    jobs._store_segments(conn, [seg0, seg1])
    jobs._store_tags(conn, pid, [Tag(segment_id="v1_00", topic_id="t0", depth=2, confidence=0.9)])
    jobs._store_segments(conn, [seg0.model_copy(update={"text": "updated"})])
    remaining_segs = conn.execute("SELECT id, text FROM segments WHERE video_id='v1'").fetchall()
    assert remaining_segs == [{"id": "v1_00", "text": "updated"}]
    remaining_tags = conn.execute(
        "SELECT segment_id FROM segment_tags WHERE plan_id=?", (pid,)
    ).fetchall()
    assert remaining_tags == [{"segment_id": "v1_00"}]


_REAL_SEARCH_TOPICS = search.search_topics
_REAL_FETCH_VIDEOS = search.fetch_videos


def test_missing_youtube_key_gives_partial_result_not_failure(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Regression: an empty YOUTUBE_API_KEY raised ValueError and failed the whole job."""
    from config import get_settings

    monkeypatch.setenv("YOUTUBE_API_KEY", "")
    get_settings.cache_clear()
    monkeypatch.setattr(search, "search_topics", _REAL_SEARCH_TOPICS)
    monkeypatch.setattr(search, "fetch_videos", _REAL_FETCH_VIDEOS)
    job = _run(client, _plan(client))
    assert job["status"] == "done", job
    assert "YOUTUBE_API_KEY" in str(job["message"])


def test_progress_never_moves_backwards(monkeypatch: pytest.MonkeyPatch) -> None:
    """Regression: transcript top-ups grow the stage total, which made progress drop."""
    written: list[int] = []

    def fake_write(_j: str, _s: str, progress: int, *_a: object) -> None:
        written.append(progress)

    monkeypatch.setattr(jobs, "_db_update_job", fake_write)
    run = jobs._Run("j")

    async def go() -> None:
        await run.update("fetching", 45, "Transcripts 10/10")
        await run.update("fetching", 41, "Transcripts 11/15")
        await run.update("fetching", 44, "Transcripts 14/15")

    asyncio.run(go())
    assert written == [45, 45, 45]


def test_transcript_fallback_does_not_wait_for_slow_fetches(
    conn: db.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A missing transcript schedules the topic's next video at once (no round barrier)."""
    vids = {v: _video(v) for v in ("a", "b", "c")}
    jobs._store_videos(conn, list(vids.values()))
    conn.execute(
        "INSERT INTO plans (id, title, raw_input, level, language) VALUES ('p','T','r','deep','en')"
    )
    conn.execute("INSERT INTO jobs (id, plan_id, status) VALUES ('j','p','fetching')")
    conn.commit()

    async def go() -> dict[str, Transcript]:
        b_started = asyncio.Event()

        async def fake_tr(vid: str, _l: list[str], _s: object = None) -> Transcript:
            if vid == "a":
                return Transcript(video_id=vid, language=None, source="none", lines=[])
            if vid == "b":
                b_started.set()
            else:  # "c" (other topic) only finishes once the fallback "b" has started
                await b_started.wait()
            line = TranscriptLine(start_s=0, duration_s=5, text="ok")
            return Transcript(video_id=vid, language="en", source="manual", lines=[line])

        monkeypatch.setattr(transcripts, "fetch_transcript", fake_tr)
        return await asyncio.wait_for(
            jobs._fetch_transcripts(jobs._Run("j"), {"t0": ["a", "b"], "t1": ["c"]}, vids, "en", 1),
            timeout=5,
        )

    trs = asyncio.run(go())
    assert trs["b"].source == "manual" and trs["c"].source == "manual"


def test_second_pass_tags_next_videos_for_uncovered_topics(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from config import get_settings

    monkeypatch.setenv("TAG_VIDEOS_PER_TOPIC", "1")
    get_settings.cache_clear()
    calls: list[set[str]] = []

    async def two_ids(
        _c: object, _k: str, topics: list[object], _l: str, _m: int
    ) -> search.SearchOutcome:
        ids = {getattr(t, "topic_id"): ["v1", "v2"] for t in topics}  # noqa: B009
        return search.SearchOutcome(ids, 100 * len(topics), False)

    async def only_v2(
        _c: object, topics: list[object], segs: list[Segment], _s: object = None, **_kw: object
    ) -> tag.TagOutcome:
        calls.append({s.video_id for s in segs})
        tags = [
            Tag(segment_id=s.id, topic_id=getattr(t, "topic_id"), depth=2, confidence=0.9)  # noqa: B009
            for s in segs
            if s.video_id == "v2"
            for t in topics
        ]
        return tag.TagOutcome(tags, 1, 0)

    monkeypatch.setattr(search, "search_topics", two_ids)
    monkeypatch.setattr(tag, "tag_segments", only_v2)
    pid = _plan(client)
    assert _run(client, pid)["status"] == "done"
    assert calls == [{"v1"}, {"v2"}]  # one extra pass, next-ranked video only
    res = client.get(f"/plans/{pid}/result").json()
    assert res["coverage"] == {"covered": 2, "total": 2}


def test_title_match_last_resort_reason(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def no_tags(*_a: object, **_kw: object) -> tag.TagOutcome:
        return tag.TagOutcome([], 0, 0)

    async def titled(_c: object, _k: str, ids: list[str]) -> search.VideosOutcome:
        vids = [_video(i).model_copy(update={"title": "Topic 0 full course"}) for i in ids]
        return search.VideosOutcome(vids, 1, False)

    monkeypatch.setattr(tag, "tag_segments", no_tags)
    monkeypatch.setattr(search, "fetch_videos", titled)
    pid = _plan(client)
    assert _run(client, pid)["status"] == "done"
    res = client.get(f"/plans/{pid}/result").json()
    # "Topic 1" needs the word "1" in the title too, so only Topic 0 matches.
    assert [u["topic_id"] for u in res["uncovered"]] == ["t1"]
    assert "matched by title; not verified from transcript" in res["items"][0]["reason"]


def test_reason_mentions_best_available_depth() -> None:
    from schemas import PlannedRange, TopicRef

    r = PlannedRange(
        video_id="v1",
        start_s=0,
        end_s=600,
        topics=[TopicRef(topic_id="t0", name="JWT", depth=1)],
    )
    items = jobs.build_items([r], {"v1": _video("v1")}, "deep", {"t0": 3})
    assert items[0].reason == (
        "Covers JWT at deep depth in 10 min; best available: covers JWT at intro depth"
    )


def test_blocked_transcripts_tracked_and_not_cached(
    conn: db.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    v1 = _video("v1")
    jobs._store_videos(conn, [v1])

    async def fake_tr(vid: str, _l: list[str], _s: object = None) -> Transcript:
        return Transcript(video_id=vid, language=None, source="none", lines=[], blocked=True)

    monkeypatch.setattr(transcripts, "fetch_transcript", fake_tr)
    run = jobs._Run("j")
    asyncio.run(jobs._fetch_transcripts(run, {"t0": ["v1"]}, {"v1": v1}, "en", 1))
    assert run.blocked == {"v1"}
    assert conn.execute("SELECT COUNT(*) AS n FROM transcripts").fetchone() == {"n": 0}


def test_result_warnings_roundtrip(client: TestClient, conn: db.Connection) -> None:
    pid = _plan(client, "1")
    conn.execute(
        "INSERT INTO results (plan_id, items_json, uncovered_json, total_minutes, warnings_json)"
        " VALUES (?, '[]', '[]', 0, ?)",
        (pid, '["2 transcripts were blocked by YouTube from the server IP; coverage is reduced."]'),
    )
    conn.commit()
    body = client.get(f"/plans/{pid}/result").json()
    assert body["warnings"] == [
        "2 transcripts were blocked by YouTube from the server IP; coverage is reduced."
    ]
