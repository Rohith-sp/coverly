"""Transcript task queue shared with the home transcript worker (`transcript_tasks` table).

Cloud jobs enqueue videos YouTube blocks them from fetching; a worker on a residential
connection claims tasks, fetches, and writes the shared `transcripts` cache.
"""

import logging
from datetime import UTC, datetime, timedelta

from pydantic import TypeAdapter

import db
from config import get_settings
from schemas import Transcript, TranscriptLine

log = logging.getLogger(__name__)
_LINES = TypeAdapter(list[TranscriptLine])


def enqueue(video_id: str, languages: list[str]) -> None:
    """Idempotent enqueue; re-queues a failed task once its backoff has passed."""
    cfg = get_settings()
    conn = db.connect()
    try:
        conn.execute(
            "INSERT INTO transcript_tasks (video_id, languages, status) VALUES (?, ?, 'queued')"
            " ON CONFLICT (video_id) DO NOTHING",
            (video_id, ",".join(languages)),
        )
        cutoff = db.utc_param(
            conn, datetime.now(UTC) - timedelta(seconds=cfg.transcript_retry_backoff_s)
        )
        conn.execute(
            "UPDATE transcript_tasks SET status='queued', claimed_by=NULL, error=NULL,"
            " updated_at=CURRENT_TIMESTAMP"
            " WHERE video_id=? AND status='failed' AND updated_at <= ? AND attempts < ?",
            (video_id, cutoff, cfg.transcript_max_attempts),
        )
        conn.commit()
    finally:
        conn.close()


def claim_next(worker_id: str) -> tuple[str, list[str]] | None:
    """Atomically claim the oldest queued task; returns `(video_id, languages)` or None."""
    conn = db.connect()
    try:
        sql = (
            "UPDATE transcript_tasks SET status='claimed', claimed_by=?,"
            " claimed_at=CURRENT_TIMESTAMP, updated_at=CURRENT_TIMESTAMP, attempts=attempts+1"
            " WHERE video_id = (SELECT video_id FROM transcript_tasks WHERE status='queued'"
            " ORDER BY created_at, video_id LIMIT 1{lock}) AND status='queued'"
            " RETURNING video_id, languages"
        )
        if conn.is_postgres:
            row = conn.execute(sql.format(lock=" FOR UPDATE SKIP LOCKED"), (worker_id,)).fetchone()
        else:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(sql.format(lock=""), (worker_id,)).fetchone()
        conn.commit()
        if row is None:
            return None
        return str(row["video_id"]), str(row["languages"]).split(",")
    finally:
        conn.close()


def finish(video_id: str, worker_id: str, error: str | None = None) -> None:
    """Mark a claimed task done, or failed (retried after backoff) when `error` is set."""
    conn = db.connect()
    try:
        conn.execute(
            "UPDATE transcript_tasks SET status=?, error=?, updated_at=CURRENT_TIMESTAMP"
            " WHERE video_id=? AND claimed_by=? AND status='claimed'",
            ("failed" if error else "done", error, video_id, worker_id),
        )
        conn.commit()
    finally:
        conn.close()


def touch(worker_prefix: str) -> None:
    """Heartbeat: refresh `claimed_at` for every task claimed by this worker's slots."""
    conn = db.connect()
    try:
        conn.execute(
            "UPDATE transcript_tasks SET claimed_at=CURRENT_TIMESTAMP"
            " WHERE status='claimed' AND claimed_by LIKE ?",
            (worker_prefix + "%",),
        )
        conn.commit()
    finally:
        conn.close()


def requeue_stale() -> int:
    """Requeue claims whose heartbeat went silent. Returns number requeued."""
    cfg = get_settings()
    conn = db.connect()
    try:
        cutoff = db.utc_param(
            conn, datetime.now(UTC) - timedelta(seconds=cfg.transcript_claim_stale_s)
        )
        n = conn.execute(
            "UPDATE transcript_tasks SET status='queued', claimed_by=NULL,"
            " updated_at=CURRENT_TIMESTAMP WHERE status='claimed' AND claimed_at < ?",
            (cutoff,),
        ).rowcount
        conn.commit()
        return n
    finally:
        conn.close()


def poll(video_id: str) -> tuple[str, str | None]:
    """Return `(task_status, transcript_source)`; source is None when no cache row exists."""
    conn = db.connect()
    try:
        t = conn.execute(
            "SELECT status FROM transcript_tasks WHERE video_id=?", (video_id,)
        ).fetchone()
        r = conn.execute("SELECT source FROM transcripts WHERE video_id=?", (video_id,)).fetchone()
        return (
            str(t["status"]) if t else "missing",
            str(r["source"]) if r else None,
        )
    finally:
        conn.close()


def load(video_id: str) -> Transcript | None:
    """Read a usable (source != 'none') transcript from the shared cache."""
    conn = db.connect()
    try:
        r = conn.execute(
            "SELECT language, source, text_json FROM transcripts"
            " WHERE video_id=? AND source != 'none'",
            (video_id,),
        ).fetchone()
    finally:
        conn.close()
    if r is None:
        return None
    return Transcript.model_validate(
        {
            "video_id": video_id,
            "language": r["language"],
            "source": r["source"],
            "lines": _LINES.validate_json(r["text_json"]),
        }
    )


def store(tr: Transcript) -> None:
    """Write a fetched transcript to the shared cache (also flags `videos.has_transcript`)."""
    conn = db.connect()
    try:
        conn.execute(
            "INSERT INTO transcripts (video_id, language, source, text_json, fetched_at)"
            " VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP)"
            " ON CONFLICT (video_id) DO UPDATE SET"
            " language=excluded.language, source=excluded.source,"
            " text_json=excluded.text_json, fetched_at=CURRENT_TIMESTAMP",
            (tr.video_id, tr.language, tr.source, _LINES.dump_json(tr.lines).decode()),
        )
        conn.execute(
            "UPDATE videos SET has_transcript=? WHERE id=?",
            (1 if tr.source != "none" else 0, tr.video_id),
        )
        conn.commit()
    finally:
        conn.close()
