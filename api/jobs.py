"""Job runner: search -> fetch -> tag -> optimize -> save result (PRD §6, PLAN §3).

All DB writes for a run happen here via short-lived connections. Stage logic lives in `pipeline/*`.
"""

import asyncio
import json
import logging
import sqlite3
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import cast

import httpx
import psycopg
from pydantic import TypeAdapter

import db
from config import Settings, get_settings
from llm import LLMError
from pipeline import channels, cover, score, search, segment, tag, transcripts
from schemas import (
    Coverage,
    Language,
    Level,
    PlannedRange,
    ResultItem,
    ResultOut,
    Segment,
    Tag,
    Topic,
    TopicRef,
    Transcript,
    TranscriptLine,
    Video,
)

log = logging.getLogger(__name__)

HTTP_TIMEOUT = httpx.Timeout(20.0, connect=5.0)
SEARCH_TTL_DAYS = 7
STALE_JOB_MINUTES = 30  # a job idle longer than this is treated as dead (process crashed)
STALE_MESSAGE = "Job interrupted (server restarted?)"
SEARCH_QUOTA_UNITS = 100  # one search.list per topic
HEARTBEAT_INTERVAL_S = 15.0
HEARTBEAT_STALE_S = 120
MAX_ATTEMPTS = 3
_TRANSCRIPT_BATCH_SIZE = 25
_PROGRESS_THROTTLE_S = 1.5
_PROGRESS_THROTTLE_PCT = 5
_LINES = TypeAdapter(list[TranscriptLine])
_IDS = TypeAdapter(list[str])
_VIDEO_COLS = (
    "id, title, channel_id, channel_title, duration_s, views, likes, published_at,"
    " description, has_transcript"
)


def _with_conn[T](fn: Callable[[db.Connection], T]) -> T:
    conn = db.connect()
    try:
        return fn(conn)
    finally:
        conn.close()


def has_active_job(conn: db.Connection, plan_id: str) -> bool:
    """True if an unfinished job exists for the plan (queued jobs never go stale)."""
    cutoff = db.utc_cutoff(conn, minutes=STALE_JOB_MINUTES)
    row = conn.execute(
        "SELECT 1 FROM jobs WHERE status NOT IN ('done','failed')"
        " AND (status = 'queued' OR heartbeat_at >= ? OR updated_at >= ?)"
        " AND plan_id = ?",
        (cutoff, cutoff, plan_id),
    ).fetchone()
    return row is not None


def active_runs_for_owner(conn: db.Connection, owner_key: str) -> int:
    """Unfinished (queued or running, non-stale) jobs owned by `owner_key`."""
    cutoff = db.utc_cutoff(conn, minutes=STALE_JOB_MINUTES)
    row = conn.execute(
        "SELECT COUNT(*) AS n FROM jobs WHERE owner_key = ? AND status NOT IN ('done','failed')"
        " AND (status = 'queued' OR heartbeat_at >= ? OR updated_at >= ?)",
        (owner_key, cutoff, cutoff),
    ).fetchone()
    return 0 if row is None else int(row["n"])


def active_plan_for_owner(conn: db.Connection, owner_key: str) -> str | None:
    """Plan id of the owner's most recent unfinished job (same filter as active_runs_for_owner)."""
    cutoff = db.utc_cutoff(conn, minutes=STALE_JOB_MINUTES)
    row = conn.execute(
        "SELECT plan_id FROM jobs WHERE owner_key = ? AND status NOT IN ('done','failed')"
        " AND (status = 'queued' OR heartbeat_at >= ? OR updated_at >= ?)"
        " ORDER BY started_at DESC LIMIT 1",
        (owner_key, cutoff, cutoff),
    ).fetchone()
    return None if row is None else str(row["plan_id"])


def runs_today_for_owner(conn: db.Connection, owner_key: str) -> int:
    """Jobs enqueued today (UTC) by `owner_key`."""
    row = conn.execute(
        "SELECT COUNT(*) AS n FROM jobs WHERE owner_key = ? AND started_at >= ?",
        (owner_key, db.utc_today_start(conn)),
    ).fetchone()
    return 0 if row is None else int(row["n"])


def quota_used_today(conn: db.Connection) -> int:
    """YouTube units today (UTC): actuals if finished, else max(actual, reserved)."""
    row = conn.execute(
        "SELECT COALESCE(SUM(CASE WHEN status IN ('done','failed') THEN quota_units"
        " WHEN quota_reserved > quota_units THEN quota_reserved ELSE quota_units END), 0) AS total"
        " FROM jobs WHERE started_at >= ?",
        (db.utc_today_start(conn),),
    ).fetchone()
    return 0 if row is None else int(row["total"])


def quota_reservation(misses: int) -> int:
    """Units to reserve for a run: one search per uncached topic plus a metadata estimate."""
    if misses <= 0:
        return 0
    per_topic = get_settings().search_results_per_topic
    return misses * SEARCH_QUOTA_UNITS + -(-misses * per_topic // 50) + 1


def seconds_until_utc_midnight() -> int:
    now = datetime.now(UTC)
    nxt = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return max(1, int((nxt - now).total_seconds()))


def claim_next(worker_id: str) -> tuple[str, str] | None:
    """Atomically claim the oldest queued job; returns `(job_id, plan_id)` or None."""
    conn = db.connect()
    try:
        sql = (
            "UPDATE jobs SET claimed_by=?, heartbeat_at=CURRENT_TIMESTAMP,"
            " updated_at=CURRENT_TIMESTAMP, attempts=attempts+1, status='searching',"
            " message='Starting'"
            " WHERE id = (SELECT id FROM jobs WHERE status='queued' AND claimed_by IS NULL"
            " ORDER BY started_at, id LIMIT 1{lock}) AND status='queued'"
            " RETURNING id, plan_id"
        )
        if conn.is_postgres:
            row = conn.execute(sql.format(lock=" FOR UPDATE SKIP LOCKED"), (worker_id,)).fetchone()
        else:
            conn.execute("BEGIN IMMEDIATE")  # single writer: nobody else can claim meanwhile
            row = conn.execute(sql.format(lock=""), (worker_id,)).fetchone()
        conn.commit()
        return None if row is None else (str(row["id"]), str(row["plan_id"]))
    finally:
        conn.close()


def heartbeat(job_id: str, worker_id: str) -> bool:
    """Refresh the claim; False when the job is no longer claimed by `worker_id`."""

    def _op(conn: db.Connection) -> bool:
        cur = conn.execute(
            "UPDATE jobs SET heartbeat_at=CURRENT_TIMESTAMP WHERE id=? AND claimed_by=?"
            " AND status NOT IN ('done','failed')",
            (job_id, worker_id),
        )
        conn.commit()
        return cur.rowcount > 0

    return _with_conn(_op)


def release_claim(job_id: str, worker_id: str) -> None:
    """Put a claimed job back in the queue (graceful shutdown)."""

    def _op(conn: db.Connection) -> None:
        conn.execute(
            "UPDATE jobs SET status='queued', claimed_by=NULL, heartbeat_at=NULL, progress=0,"
            " message='Requeued', updated_at=CURRENT_TIMESTAMP"
            " WHERE id=? AND claimed_by=? AND status NOT IN ('done','failed')",
            (job_id, worker_id),
        )
        conn.commit()

    _with_conn(_op)


def requeue_stale(
    stale_after_s: int = HEARTBEAT_STALE_S, max_attempts: int = MAX_ATTEMPTS
) -> tuple[int, int]:
    """Requeue stale-heartbeat claims, fail those out of attempts. Returns (requeued, failed)."""

    def _op(conn: db.Connection) -> tuple[int, int]:
        cutoff = db.utc_param(conn, datetime.now(UTC) - timedelta(seconds=stale_after_s))
        where = (  # constant fragment, no user input
            " WHERE claimed_by IS NOT NULL AND status NOT IN ('queued','done','failed')"
            " AND heartbeat_at < ?"
        )
        failed = conn.execute(
            "UPDATE jobs SET status='failed', message=?, finished_at=CURRENT_TIMESTAMP,"  # noqa: S608
            " updated_at=CURRENT_TIMESTAMP, quota_reserved=0, claimed_by=NULL"
            + where
            + " AND attempts >= ?",
            (f"Worker lost after {max_attempts} attempts", cutoff, max_attempts),
        ).rowcount
        requeued = conn.execute(
            "UPDATE jobs SET status='queued', claimed_by=NULL, heartbeat_at=NULL, progress=0,"  # noqa: S608
            " message='Requeued after worker loss', updated_at=CURRENT_TIMESTAMP"
            + where
            + " AND attempts < ?",
            (cutoff, max_attempts),
        ).rowcount
        conn.commit()
        return requeued, failed

    return _with_conn(_op)


def uncached_topic_count(conn: db.Connection, plan_id: str, language: Language) -> int:
    """Count plan topics that will miss `search_cache` for `language`."""
    topics = _load_topics(conn, plan_id)
    _, misses = _cached_search(conn, topics, language)
    return len(misses)


def _db_update_job(
    job_id: str,
    status: str,
    progress: int,
    message: str,
    quota: int,
    tokens: int,
) -> None:
    def _op(conn: db.Connection) -> None:
        conn.execute(
            "UPDATE jobs SET status=?, progress=?, message=?, quota_units=?, llm_tokens=?,"
            " updated_at=CURRENT_TIMESTAMP WHERE id=?",
            (status, progress, message, quota, tokens, job_id),
        )
        conn.commit()

    _with_conn(_op)


def _mark_job_failed(job_id: str, progress: int, message: str, quota: int, tokens: int) -> None:
    def _op(conn: db.Connection) -> None:
        conn.execute(
            "UPDATE jobs SET status='failed', progress=?, message=?, quota_units=?, llm_tokens=?,"
            " quota_reserved=0, updated_at=CURRENT_TIMESTAMP, finished_at=CURRENT_TIMESTAMP"
            " WHERE id=?",
            (progress, message, quota, tokens, job_id),
        )
        conn.commit()

    try:
        _with_conn(_op)
    except (sqlite3.Error, psycopg.Error, OSError) as exc:
        log.warning("job_id=%s failed to persist failure status error=%s", job_id, _err(exc))


class _Run:
    """Mutable job state; updates are persisted via short-lived connections."""

    def __init__(self, job_id: str) -> None:
        self.job_id = job_id
        self.quota = 0
        self.tokens = 0
        self.blocked: set[str] = set()  # video ids whose transcript YouTube blocked this job
        self.remote_ok = 0  # transcripts supplied by the home worker
        self.remote_timeouts = 0  # waits for the home worker that timed out
        self.progress = 0
        self.message = ""
        self._t0 = time.monotonic()
        self._last_write_t = 0.0
        self._last_write_pct = -1
        self._lock = asyncio.Lock()

    async def update(
        self, status: str, progress: int | None = None, message: str | None = None
    ) -> None:
        # Monotonic: stage totals can grow mid-stage (e.g. transcript top-ups), and a progress
        # bar that moves backwards looks like a bug to the user.
        self.progress = self.progress if progress is None else max(self.progress, progress)
        self.message = self.message if message is None else message
        self._last_write_t = time.monotonic()
        self._last_write_pct = self.progress
        async with self._lock:
            await asyncio.to_thread(
                _db_update_job,
                self.job_id,
                status,
                self.progress,
                self.message,
                self.quota,
                self.tokens,
            )

    async def update_throttled(self, status: str, progress: int, message: str) -> None:
        now = time.monotonic()
        if (
            self._last_write_pct < 0
            or now - self._last_write_t >= _PROGRESS_THROTTLE_S
            or abs(progress - self._last_write_pct) >= _PROGRESS_THROTTLE_PCT
        ):
            await self.update(status, progress, message)

    def stage_done(self, stage: str) -> None:
        now = time.monotonic()
        log.info(
            "job_id=%s stage=%s ms=%d quota_units=%d tokens=%d",
            self.job_id,
            stage,
            (now - self._t0) * 1000,
            self.quota,
            self.tokens,
        )
        self._t0 = now


def _err(exc: Exception) -> str:
    """Log-safe error summary: type and HTTP status only (str(exc) can hold URLs/keys)."""
    status = exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else None
    return type(exc).__name__ if status is None else f"{type(exc).__name__} {status}"


def _load_topics(conn: db.Connection, plan_id: str) -> list[Topic]:
    rows = conn.execute(
        "SELECT id, module, name, position, required_depth FROM topics"
        " WHERE plan_id=? ORDER BY position",
        (plan_id,),
    ).fetchall()
    return [
        Topic.model_validate(
            {
                "topic_id": r["id"],
                "module": r["module"],
                "name": r["name"],
                "position": r["position"],
                "required_depth": r["required_depth"],
            }
        )
        for r in rows
    ]


def _row_video(r: db.Row) -> Video:
    pub = r["published_at"]
    published_at = pub.isoformat() if isinstance(pub, datetime) else pub
    return Video.model_validate(
        {**r, "published_at": published_at, "has_transcript": bool(r["has_transcript"])}
    )


def _load_videos(conn: db.Connection, ids: list[str]) -> dict[str, Video]:
    out: dict[str, Video] = {}
    unique = list(dict.fromkeys(ids))
    for i in range(0, len(unique), 500):
        chunk = unique[i : i + 500]
        marks = ",".join("?" * len(chunk))
        rows = conn.execute(f"SELECT {_VIDEO_COLS} FROM videos WHERE id IN ({marks})", chunk)  # noqa: S608
        out.update({r["id"]: _row_video(r) for r in rows})
    return out


def _cached_search(
    conn: db.Connection, topics: list[Topic], language: Language
) -> tuple[dict[str, list[str]], list[Topic]]:
    """Split topics into (cached ids by topic, topics still to search)."""
    if not topics:
        return {}, []
    queries_by_tid = {t.topic_id: search.cache_key(t, language) for t in topics}
    unique_queries = list(dict.fromkeys(queries_by_tid.values()))
    cutoff = db.utc_cutoff(conn, days=SEARCH_TTL_DAYS)
    cached: dict[str, list[str]] = {}
    for i in range(0, len(unique_queries), 500):
        chunk = unique_queries[i : i + 500]
        marks = ",".join("?" * len(chunk))
        rows = conn.execute(
            f"SELECT query, video_ids FROM search_cache"  # noqa: S608
            f" WHERE language=? AND cached_at >= ? AND query IN ({marks})",
            (language, cutoff, *chunk),
        ).fetchall()
        for row in rows:
            cached[row["query"]] = _IDS.validate_json(row["video_ids"])
    hits: dict[str, list[str]] = {}
    misses: list[Topic] = []
    for t in topics:
        q = queries_by_tid[t.topic_id]
        if q in cached:
            hits[t.topic_id] = cached[q]
        else:
            misses.append(t)
    return hits, misses


def _store_search(
    conn: db.Connection, topics: list[Topic], ids: dict[str, list[str]], language: Language
) -> None:
    by_query = {
        search.cache_key(t, language): json.dumps(ids[t.topic_id])
        for t in topics
        if t.topic_id in ids
    }
    if not by_query:
        return
    conn.executemany(
        "INSERT INTO search_cache (query, language, video_ids, cached_at)"
        " VALUES (?, ?, ?, CURRENT_TIMESTAMP)"
        " ON CONFLICT (query, language) DO UPDATE SET"
        " video_ids=excluded.video_ids, cached_at=CURRENT_TIMESTAMP",
        [(q, language, payload) for q, payload in by_query.items()],
    )
    conn.commit()


_TAG_CACHE_RESULT = TypeAdapter(tuple[int, float] | None)


def _load_tag_cache(conn: db.Connection, segment_ids: list[str]) -> tag.TagCache:
    """Shared tag_cache rows for these segments (any topic; the tagger filters by hash)."""
    out: dict[tuple[str, str, str], tuple[int, float] | None] = {}
    for i in range(0, len(segment_ids), 500):
        chunk = segment_ids[i : i + 500]
        marks = ",".join("?" * len(chunk))
        rows = conn.execute(
            f"SELECT segment_id, topic_hash, text_hash, result_json FROM tag_cache"  # noqa: S608
            f" WHERE segment_id IN ({marks})",
            chunk,
        ).fetchall()
        for r in rows:
            try:
                out[(r["segment_id"], r["topic_hash"], r["text_hash"])] = (
                    _TAG_CACHE_RESULT.validate_json(r["result_json"])
                )
            except ValueError:
                continue  # corrupt row: treat as a miss
    return out


def _store_tag_cache(conn: db.Connection, entries: tuple[tag.CacheEntry, ...]) -> None:
    if not entries:
        return
    conn.executemany(
        "INSERT INTO tag_cache (segment_id, topic_hash, text_hash, result_json)"
        " VALUES (?, ?, ?, ?)"
        " ON CONFLICT (segment_id, topic_hash, text_hash) DO UPDATE SET"
        " result_json=excluded.result_json, created_at=CURRENT_TIMESTAMP",
        [
            (
                e.segment_id,
                e.topic_hash,
                e.text_hash,
                json.dumps(None if e.depth is None else [e.depth, e.confidence]),
            )
            for e in entries
        ],
    )
    conn.commit()


def _store_videos(conn: db.Connection, videos: list[Video]) -> None:
    if not videos:
        return
    conn.executemany(
        f"INSERT INTO videos ({_VIDEO_COLS}) VALUES (?,?,?,?,?,?,?,?,?,?)"  # noqa: S608
        " ON CONFLICT (id) DO NOTHING",
        [
            (
                v.id,
                v.title,
                v.channel_id,
                v.channel_title,
                v.duration_s,
                v.views,
                v.likes,
                v.published_at or None,
                v.description,
                int(v.has_transcript),
            )
            for v in videos
        ],
    )
    conn.commit()


def _load_transcripts(conn: db.Connection, ids: list[str]) -> dict[str, Transcript]:
    out: dict[str, Transcript] = {}
    unique = list(dict.fromkeys(ids))
    for i in range(0, len(unique), 500):
        chunk = unique[i : i + 500]
        marks = ",".join("?" * len(chunk))
        rows = conn.execute(
            f"SELECT video_id, language, source, text_json FROM transcripts"  # noqa: S608
            f" WHERE video_id IN ({marks}) AND source != 'none'",  # failed fetches are retried
            chunk,
        ).fetchall()
        for r in rows:
            vid = r["video_id"]
            out[vid] = Transcript.model_validate(
                {
                    "video_id": vid,
                    "language": r["language"],
                    "source": r["source"],
                    "lines": _LINES.validate_json(r["text_json"]),
                }
            )
    return out


def _store_transcripts(conn: db.Connection, trs: list[Transcript]) -> None:
    if not trs:
        return
    conn.executemany(
        "INSERT INTO transcripts (video_id, language, source, text_json, fetched_at)"
        " VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP)"
        " ON CONFLICT (video_id) DO UPDATE SET"
        " language=excluded.language, source=excluded.source,"
        " text_json=excluded.text_json, fetched_at=CURRENT_TIMESTAMP",
        [(tr.video_id, tr.language, tr.source, _LINES.dump_json(tr.lines).decode()) for tr in trs],
    )
    with_tr = [tr.video_id for tr in trs if tr.source != "none"]
    without_tr = [tr.video_id for tr in trs if tr.source == "none"]
    for val, group in ((1, with_tr), (0, without_tr)):
        for i in range(0, len(group), 500):
            chunk = group[i : i + 500]
            marks = ",".join("?" * len(chunk))
            conn.execute(
                f"UPDATE videos SET has_transcript=? WHERE id IN ({marks})",  # noqa: S608
                (val, *chunk),
            )
    conn.commit()


def _store_transcript(conn: db.Connection, tr: Transcript) -> None:
    _store_transcripts(conn, [tr])


def _store_segments(conn: db.Connection, segments: list[Segment]) -> None:
    if not segments:
        return
    conn.executemany(
        "INSERT INTO segments (id, video_id, start_s, end_s, text, source) VALUES (?,?,?,?,?,?)"
        " ON CONFLICT(id) DO UPDATE SET video_id=excluded.video_id, start_s=excluded.start_s,"
        " end_s=excluded.end_s, text=excluded.text, source=excluded.source",
        [(s.id, s.video_id, s.start_s, s.end_s, s.text, s.source) for s in segments],
    )
    vids = list(dict.fromkeys(s.video_id for s in segments))
    keep_ids = {s.id for s in segments}
    stale_ids: list[str] = []
    for i in range(0, len(vids), 500):
        chunk = vids[i : i + 500]
        marks = ",".join("?" * len(chunk))
        rows = conn.execute(
            f"SELECT id FROM segments WHERE video_id IN ({marks})",  # noqa: S608
            chunk,
        ).fetchall()
        stale_ids.extend(r["id"] for r in rows if r["id"] not in keep_ids)
    for i in range(0, len(stale_ids), 500):
        chunk = stale_ids[i : i + 500]
        marks = ",".join("?" * len(chunk))
        conn.execute(f"DELETE FROM segments WHERE id IN ({marks})", chunk)  # noqa: S608
    conn.commit()


def _store_tags(conn: db.Connection, plan_id: str, tags: list[Tag]) -> None:
    conn.execute("DELETE FROM segment_tags WHERE plan_id=?", (plan_id,))
    if tags:
        conn.executemany(
            "INSERT INTO segment_tags (segment_id, plan_id, topic_id, depth, confidence)"
            " VALUES (?,?,?,?,?)"
            " ON CONFLICT (segment_id, plan_id, topic_id) DO UPDATE SET"
            " depth=excluded.depth, confidence=excluded.confidence",
            [(t.segment_id, plan_id, t.topic_id, t.depth, t.confidence) for t in tags],
        )
    conn.commit()


_DEPTH_WORDS: dict[int, str] = {1: "intro", 2: "explained", 3: "in-depth"}


def _join(names: list[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + f" and {names[-1]}"


def _reason(
    names: list[str],
    level: Level,
    minutes: int,
    shallow: list[tuple[str, int]] | None = None,
    by_title: bool = False,
) -> str:
    """Templated reason. `shallow` lists (topic name, depth) covered below the required depth."""
    if by_title:
        return (
            f"Covers {_join(names)} in {minutes} min; "
            "matched by title; not verified from transcript"
        )
    text = f"Covers {_join(names)} at {level} depth in {minutes} min"
    if shallow:
        parts = [f"{name} at {_DEPTH_WORDS.get(d, str(d))} depth" for name, d in shallow]
        text += f"; best available: covers {_join(parts)}"
    return text


def build_items(
    ranges: list[PlannedRange],
    videos: dict[str, Video],
    level: Level,
    required: dict[str, int] | None = None,
    unverified: set[tuple[str, str]] | None = None,
) -> list[ResultItem]:
    """`required` maps topic_id to required depth; topics covered below it are called out.

    `unverified` holds (video_id, topic_id) pairs matched only by title/description.
    """
    required = required or {}
    unverified = unverified or set()
    items: list[ResultItem] = []
    for r in ranges:
        v = videos[r.video_id]
        minutes = max(1, round((r.end_s - r.start_s) / 60))
        items.append(
            ResultItem(
                video_id=v.id,
                title=v.title,
                channel=v.channel_title,
                thumbnail=f"https://i.ytimg.com/vi/{v.id}/mqdefault.jpg",
                start_s=r.start_s,
                end_s=r.end_s,
                url=f"https://www.youtube.com/watch?v={v.id}&t={r.start_s}s",
                topics=[
                    TopicRef(topic_id=t.topic_id, name=t.name, depth=t.depth) for t in r.topics
                ],
                reason=_reason(
                    [t.name for t in r.topics],
                    level,
                    minutes,
                    [(t.name, t.depth) for t in r.topics if t.depth < required.get(t.topic_id, 0)],
                    any((r.video_id, t.topic_id) in unverified for t in r.topics),
                ),
            )
        )
    return items


def _next_transcript_candidates(
    ids_by_topic: dict[str, list[str]],
    videos: dict[str, Video],
    have: dict[str, Transcript],
    attempted: set[str],
    meta_quality: dict[str, float],
    per_topic: int,
    in_flight: frozenset[str] = frozenset(),
) -> list[str]:
    """Select next-best unfetched video ids for topics lacking `per_topic` valid transcripts.

    `in_flight` fetches count as valid until they return, so a topic is only topped up after
    one of its fetches actually comes back without a transcript.
    """
    picked: list[str] = []
    seen: set[str] = set()
    for ids in ids_by_topic.values():
        available = [vid for vid in ids if vid in videos]
        valid = sum(
            1
            for vid in available
            if vid in in_flight or (vid in have and have[vid].source != "none")
        )
        shortfall = per_topic - valid
        if shortfall <= 0:
            continue
        ranked = sorted(available, key=lambda v: -meta_quality.get(v, 0.0))
        remaining = [vid for vid in ranked if vid not in have and vid not in attempted]
        for vid in remaining[:shortfall]:
            if vid not in seen:
                seen.add(vid)
                picked.append(vid)
    return picked


async def _fetch_transcripts(
    run: _Run,
    ids_by_topic: dict[str, list[str]],
    videos: dict[str, Video],
    language: Language,
    per_topic: int,
    status: str = "fetching",
) -> dict[str, Transcript]:
    """Fetch transcripts until every topic has `per_topic` valid ones or runs out of videos.

    Streaming, no round barrier: a fetch that returns no transcript immediately schedules the
    topic's next-best video while the other fetches keep running.
    """
    all_vids = list(videos.keys())
    have = await asyncio.to_thread(_with_conn, lambda c: _load_transcripts(c, all_vids))
    meta_videos = [v.model_copy(update={"has_transcript": v.id in have}) for v in videos.values()]
    meta_quality = score.quality_scores(meta_videos)
    langs = transcripts.languages_for(language)
    sem = asyncio.Semaphore(transcripts.CONCURRENCY)
    remote0 = transcripts.remote_stats()
    attempted: set[str] = set(have.keys())
    in_flight: dict[asyncio.Task[Transcript], str] = {}
    pending: list[Transcript] = []
    done = 0
    total = 0

    def top_up() -> None:
        nonlocal total
        todo = _next_transcript_candidates(
            ids_by_topic,
            videos,
            have,
            attempted,
            meta_quality,
            per_topic,
            frozenset(in_flight.values()),
        )
        for vid in todo:
            attempted.add(vid)
            total += 1
            in_flight[asyncio.ensure_future(transcripts.fetch_transcript(vid, langs, sem))] = vid

    async def flush() -> None:
        batch = pending[:]
        pending.clear()
        await asyncio.to_thread(_with_conn, lambda c: _store_transcripts(c, batch))

    try:
        top_up()
        while in_flight:
            finished, _ = await asyncio.wait(in_flight, return_when=asyncio.FIRST_COMPLETED)
            for task in finished:
                vid = in_flight.pop(task)
                try:
                    tr = task.result()
                except Exception as exc:  # noqa: BLE001  # one video never fails the job
                    log.warning(
                        "job_id=%s stage=transcript video_id=%s error=%s",
                        run.job_id,
                        vid,
                        _err(exc),
                    )
                    tr = Transcript(video_id=vid, language=None, source="none", lines=[])
                have[vid] = tr
                if tr.blocked:
                    run.blocked.add(vid)  # blocked != "no transcript": do not cache as such
                else:
                    pending.append(tr)
                done += 1
            top_up()
            if len(pending) >= _TRANSCRIPT_BATCH_SIZE:
                await flush()
            pct = 30 + min(15, 15 * done // max(total, 1))
            await run.update_throttled(status, pct, f"Transcripts {done}/{total}")
        if pending:
            await flush()
    finally:
        for task in in_flight:
            task.cancel()
        remote1 = transcripts.remote_stats()
        run.remote_ok += remote1[0] - remote0[0]
        run.remote_timeouts += remote1[1] - remote0[1]
    return have


async def _stage_search(
    run: _Run,
    client: httpx.AsyncClient,
    topics: list[Topic],
    language: Language,
    cfg: Settings,
    notes: list[str],
) -> dict[str, list[str]]:
    await run.update("searching", 5, f"Searching {len(topics)} topics")
    ids_by_topic, misses = await asyncio.to_thread(
        _with_conn, lambda c: _cached_search(c, topics, language)
    )
    if misses and cfg.channel_index_enabled:
        local = await asyncio.to_thread(
            _with_conn,
            lambda c: channels.local_search(
                c,
                misses,
                language,
                min_hits=cfg.channel_index_min_hits,
                min_score=cfg.channel_index_min_score,
                max_results=cfg.search_results_per_topic,
            ),
        )
        ids_by_topic.update(local.ids_by_topic)
        misses = [t for t in misses if t.topic_id not in local.ids_by_topic]
        log.info(
            "job_id=%s stage=search local=%d searched=%d quota_saved=%d",
            run.job_id,
            len(local.ids_by_topic),
            local.searched,
            local.units_saved,
        )
    if misses:
        try:
            out = await search.search_topics(
                client, cfg.youtube_api_key, misses, language, cfg.search_results_per_topic
            )
        except ValueError:  # YOUTUBE_API_KEY missing: cached topics still produce a result
            log.warning("job_id=%s stage=search error=no YOUTUBE_API_KEY", run.job_id)
            notes.append("no YOUTUBE_API_KEY configured, search skipped")
        except (httpx.HTTPError, search.QuotaExceededError) as exc:
            log.warning("job_id=%s stage=search error=%s", run.job_id, _err(exc))
            notes.append("search failed")
        else:
            run.quota += out.quota_units
            ids_by_topic.update(out.video_ids)
            await asyncio.to_thread(
                _with_conn, lambda c: _store_search(c, misses, out.video_ids, language)
            )
            if out.quota_exceeded:
                notes.append("YouTube quota exceeded")
    await run.update("searching", 20, "Search done")
    run.stage_done("search")
    return ids_by_topic


async def _stage_fetch(
    run: _Run,
    client: httpx.AsyncClient,
    ids_by_topic: dict[str, list[str]],
    language: Language,
    cfg: Settings,
    notes: list[str],
) -> tuple[dict[str, list[str]], dict[str, Video], dict[str, Transcript]]:
    all_ids = list(dict.fromkeys(v for ids in ids_by_topic.values() for v in ids))
    await run.update("fetching", 22, f"Fetching {len(all_ids)} videos")
    videos = await asyncio.to_thread(_with_conn, lambda c: _load_videos(c, all_ids))
    missing = [v for v in all_ids if v not in videos]
    if missing:
        try:
            vout = await search.fetch_videos(client, cfg.youtube_api_key, missing)
        except ValueError:  # YOUTUBE_API_KEY missing
            log.warning("job_id=%s stage=metadata error=no YOUTUBE_API_KEY", run.job_id)
            notes.append("video metadata skipped")
        except (httpx.HTTPError, search.QuotaExceededError) as exc:
            log.warning("job_id=%s stage=metadata error=%s", run.job_id, _err(exc))
            notes.append("video metadata failed")
        else:
            run.quota += vout.quota_units
            await asyncio.to_thread(_with_conn, lambda c: _store_videos(c, vout.videos))
            videos.update({v.id: v for v in vout.videos})
            if vout.quota_exceeded:
                notes.append("YouTube quota exceeded")
    ids_by_topic = search.filter_candidates(ids_by_topic, videos, cfg.min_video_views)
    await run.update("fetching", 30, f"{len(videos)} videos")
    trs = await _fetch_transcripts(run, ids_by_topic, videos, language, cfg.tag_videos_per_topic)
    videos = {
        k: v.model_copy(update={"has_transcript": k in trs and trs[k].source != "none"})
        for k, v in videos.items()
    }
    run.stage_done("fetch")
    return ids_by_topic, videos, trs


async def _stage_tag(
    run: _Run,
    client: httpx.AsyncClient,
    plan_id: str,
    topics: list[Topic],
    chosen: list[Segment],
    cfg: Settings,
    notes: list[str],
    pct: tuple[int, int] = (45, 85),
) -> list[Tag]:
    """Tag `chosen` against `topics`; tags are stored by the caller once all passes ran."""
    lo, hi = pct
    await run.update("tagging", lo, f"Tagging {len(chosen)} segments")
    tags: list[Tag] = []
    base_tokens = run.tokens
    if not cfg.groq_api_keys:
        notes.append("no GROQ_API_KEY configured, tagging skipped")
    elif chosen:

        async def on_batch(done: int, total: int, used: int) -> None:
            run.tokens += used  # live count; the throttled write below persists it
            # Per-batch progress doubles as the job heartbeat: a rate-limited tagging stage can
            # run for many minutes, and a silent job is reported stale (failed) by GET /jobs.
            await run.update_throttled(
                "tagging", lo + (hi - lo) * done // max(total, 1), f"Tagged {done}/{total} batches"
            )

        cache: tag.TagCache | None = None
        if cfg.tag_cache_enabled:
            seg_ids = [s.id for s in chosen]
            cache = await asyncio.to_thread(_with_conn, lambda c: _load_tag_cache(c, seg_ids))
        try:
            tout = await tag.tag_segments(
                client, topics, chosen, cfg, on_batch=on_batch, cache=cache
            )
        except (httpx.HTTPError, LLMError) as exc:
            log.warning("job_id=%s stage=tag error=%s", run.job_id, _err(exc))
            notes.append("tagging failed")
        else:
            tags = tout.tags
            run.tokens = max(run.tokens, base_tokens + tout.tokens)  # per-batch adds already in
            if cache is not None:
                log.info("job_id=%s stage=tag cache_hits=%d", run.job_id, tout.cache_hits)
                await asyncio.to_thread(_with_conn, lambda c: _store_tag_cache(c, tout.new_entries))
            if tout.failed_batches:
                notes.append(f"{tout.failed_batches} tag batches failed")
    run.stage_done("tag")
    return tags


async def _stage_optimize(
    run: _Run,
    plan: db.Row,
    topics: list[Topic],
    segments: list[Segment],
    tags: list[Tag],
    quality: dict[str, float],
    videos: dict[str, Video],
    cfg: Settings,
    fallback_tags: list[Tag] | None = None,
) -> ResultOut:
    level = cast(Level, plan["level"])
    fallback_tags = fallback_tags or []
    seg_video = {s.id: s.video_id for s in segments}
    await run.update("optimizing", 85, "Choosing the smallest set of videos")
    res = await asyncio.to_thread(  # CPU-bound: keep the event loop free for API requests
        cover.cover,
        topics,
        segments,
        tags,
        quality,
        level,
        plan["budget_minutes"],
        cfg.tag_confidence_min,
        cfg.min_topic_minutes,
        fallback_tags,
    )
    total = round(sum(r.end_s - r.start_s for r in res.ranges) / 60)
    run.stage_done("optimize")
    return ResultOut(
        items=build_items(
            res.ranges,
            videos,
            level,
            {t.topic_id: t.required_depth for t in topics},
            {(seg_video.get(t.segment_id, ""), t.topic_id) for t in fallback_tags},
        ),
        uncovered=res.uncovered,
        total_minutes=total,
        coverage=Coverage(covered=len(topics) - len(res.uncovered), total=len(topics)),
    )


def _build_segments(
    videos: dict[str, Video], trs: dict[str, Transcript], window_s: int
) -> list[Segment]:
    segments: list[Segment] = []
    for vid, tr in trs.items():
        v = videos.get(vid)
        if v is not None:
            segments.extend(segment.build_segments(v, tr, window_s))
    return segments


def transcript_warnings(blocked: int, remote_ok: int, remote_timeouts: int) -> list[str]:
    """One user-facing message per cause. Blocked-by-YouTube and home-worker timeouts usually
    share a cause (the server IP is blocked and the home worker was offline or slow), so they
    are merged instead of reported twice."""
    if blocked and remote_timeouts:
        return [
            f"{blocked} transcripts were blocked by YouTube from the server IP and "
            f"{remote_timeouts} timed out waiting for the home transcript worker"
            f"{f' ({remote_ok} arrived)' if remote_ok else ''}; coverage is reduced."
        ]
    out: list[str] = []
    if remote_timeouts:
        out.append(
            f"{remote_timeouts} transcripts timed out waiting for the home transcript "
            f"worker ({remote_ok} arrived); coverage is reduced."
        )
    elif remote_ok:
        out.append(f"{remote_ok} transcripts were fetched by the home transcript worker.")
    if blocked:
        out.append(
            f"{blocked} transcripts were blocked by YouTube from the server IP; "
            "coverage is reduced."
        )
    return out


async def _pipeline(
    run: _Run, client: httpx.AsyncClient, plan: db.Row, topics: list[Topic], cfg: Settings
) -> ResultOut:
    plan_id: str = plan["id"]
    language = cast(Language, plan["language"])
    notes: list[str] = []
    ids_by_topic = await _stage_search(run, client, topics, language, cfg, notes)
    ids_by_topic, videos, trs = await _stage_fetch(run, client, ids_by_topic, language, cfg, notes)
    segments = await asyncio.to_thread(_build_segments, videos, trs, cfg.segment_window_seconds)
    await asyncio.to_thread(_with_conn, lambda c: _store_segments(c, segments))
    quality = score.quality_scores(list(videos.values()))
    per_topic = cfg.tag_videos_per_topic
    chosen = await asyncio.to_thread(
        tag.select_segments, topics, ids_by_topic, quality, segments, per_topic
    )
    tags = await _stage_tag(run, client, plan_id, topics, chosen, cfg, notes, (45, 75))

    # Second pass (max one): next-ranked videos for topics the first pass left uncovered.
    level = cast(Level, plan["level"])
    first = await asyncio.to_thread(
        cover.cover,
        topics,
        segments,
        tags,
        quality,
        level,
        plan["budget_minutes"],
        cfg.tag_confidence_min,
        cfg.min_topic_minutes,
    )
    retry_ids = {u.topic_id for u in first.uncovered if u.reason != "over budget"}
    retry = [t for t in topics if t.topic_id in retry_ids]
    if retry and cfg.groq_api_keys:
        sub_ids = {t.topic_id: ids_by_topic.get(t.topic_id, []) for t in retry}
        tagged_videos = frozenset(tag.top_videos(sub_ids, quality, per_topic))
        trs.update(
            await _fetch_transcripts(run, sub_ids, videos, language, 2 * per_topic, "tagging")
        )
        videos = {
            k: v.model_copy(update={"has_transcript": k in trs and trs[k].source != "none"})
            for k, v in videos.items()
        }
        known = {s.video_id for s in segments}
        new_segments = await asyncio.to_thread(
            _build_segments,
            {k: v for k, v in videos.items() if k not in known},
            trs,
            cfg.segment_window_seconds,
        )
        await asyncio.to_thread(_with_conn, lambda c: _store_segments(c, new_segments))
        segments = segments + new_segments
        quality = score.quality_scores(list(videos.values()))
        chosen2 = tag.select_segments(
            retry, sub_ids, quality, segments, per_topic, exclude_videos=tagged_videos
        )
        if chosen2:
            tags = tags + await _stage_tag(
                run, client, plan_id, retry, chosen2, cfg, notes, (75, 84)
            )
    await asyncio.to_thread(_with_conn, lambda c: _store_tags(c, plan_id, tags))

    # Last resort: title/description matches for topics with no confident tag (not stored).
    confident = {t.topic_id for t in tags if t.confidence >= cfg.tag_confidence_min}
    ranked_ids = {
        tid: sorted(ids, key=lambda v: -quality.get(v, 0.0)) for tid, ids in ids_by_topic.items()
    }
    title_segs, title_tags = tag.title_matches(topics, ranked_ids, videos, confident)
    result = await _stage_optimize(
        run, plan, topics, segments + title_segs, tags, quality, videos, cfg, title_tags
    )
    run.message = ("Done. " + "; ".join(notes)) if notes else "Done"
    if run.remote_ok or run.remote_timeouts:
        log.info(
            "job_id=%s stage=transcript remote_ok=%d remote_timeouts=%d",
            run.job_id,
            run.remote_ok,
            run.remote_timeouts,
        )
    for warning in transcript_warnings(len(run.blocked), run.remote_ok, run.remote_timeouts):
        if run.blocked:
            log.warning("job_id=%s stage=transcript warning=%s", run.job_id, warning)
        result = result.model_copy(update={"warnings": [*result.warnings, warning]})
    return result


def _db_load_job_inputs(job_id: str, plan_id: str) -> tuple[db.Row, list[Topic]]:
    def _op(conn: db.Connection) -> tuple[db.Row, list[Topic]]:
        plan = conn.execute("SELECT * FROM plans WHERE id=?", (plan_id,)).fetchone()
        if plan is None:
            raise RuntimeError(f"Plan {plan_id} not found")
        topics = _load_topics(conn, plan_id)
        conn.execute(
            "UPDATE jobs SET status='searching', progress=0, message='Starting',"
            " updated_at=CURRENT_TIMESTAMP WHERE id=?",
            (job_id,),
        )
        conn.commit()
        return plan, topics

    return _with_conn(_op)


def _db_save_result_and_finish(
    job_id: str,
    plan_id: str,
    result: ResultOut,
    message: str,
    quota: int,
    tokens: int,
) -> None:
    def _op(conn: db.Connection) -> None:
        conn.execute(
            "INSERT INTO results (plan_id, items_json, uncovered_json, total_minutes,"
            " warnings_json, created_at)"
            " VALUES (?,?,?,?,?,CURRENT_TIMESTAMP)"
            " ON CONFLICT (plan_id) DO UPDATE SET"
            " items_json=excluded.items_json, uncovered_json=excluded.uncovered_json,"
            " total_minutes=excluded.total_minutes, warnings_json=excluded.warnings_json,"
            " created_at=CURRENT_TIMESTAMP",
            (
                plan_id,
                json.dumps([i.model_dump() for i in result.items]),
                json.dumps([u.model_dump() for u in result.uncovered]),
                result.total_minutes,
                json.dumps(result.warnings),
            ),
        )
        conn.execute(
            "UPDATE jobs SET status='done', progress=100, message=?, quota_units=?, llm_tokens=?,"
            " quota_reserved=0, updated_at=CURRENT_TIMESTAMP, finished_at=CURRENT_TIMESTAMP"
            " WHERE id=?",
            (message, quota, tokens, job_id),
        )
        conn.commit()

    _with_conn(_op)


async def run_job(
    job_id: str,
    plan_id: str,
    http_client: httpx.AsyncClient | None = None,
    tasks_set: set[asyncio.Task[None]] | None = None,
    *,
    worker_id: str | None = None,
) -> None:
    """Run one claimed job. Only a bug marks it `failed`; with `worker_id`, cancel requeues."""
    task = asyncio.current_task()
    if tasks_set is not None and task is not None:
        tasks_set.add(cast(asyncio.Task[None], task))
    run = _Run(job_id)
    try:
        plan, topics = await asyncio.to_thread(_db_load_job_inputs, job_id, plan_id)
        run.progress, run.message = 0, "Starting"
        cfg = get_settings()
        if http_client is not None and not http_client.is_closed:
            result = await _pipeline(run, http_client, plan, topics, cfg)
        else:
            async with httpx.AsyncClient(timeout=HTTP_TIMEOUT) as owned_client:
                result = await _pipeline(run, owned_client, plan, topics, cfg)
        await asyncio.to_thread(
            _db_save_result_and_finish,
            job_id,
            plan_id,
            result,
            run.message,
            run.quota,
            run.tokens,
        )
    except asyncio.CancelledError:
        log.warning("job_id=%s cancelled", job_id)
        if worker_id is not None:
            await asyncio.shield(asyncio.to_thread(release_claim, job_id, worker_id))
            raise
        await asyncio.shield(
            asyncio.to_thread(
                _mark_job_failed,
                job_id,
                run.progress,
                "Job interrupted (server shutting down)",
                run.quota,
                run.tokens,
            )
        )
        raise
    except Exception as exc:  # noqa: BLE001  # background boundary: must mark job failed safely
        log.error("job_id=%s run crashed error=%s", job_id, _err(exc))
        await asyncio.to_thread(
            _mark_job_failed,
            job_id,
            run.progress,
            f"Internal error: {type(exc).__name__}",
            run.quota,
            run.tokens,
        )
    finally:
        if tasks_set is not None and task is not None:
            tasks_set.discard(cast(asyncio.Task[None], task))
