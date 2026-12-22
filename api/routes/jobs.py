from datetime import UTC, datetime, timedelta
from typing import Annotated, cast

from fastapi import APIRouter, Depends, HTTPException, Path

import db
import jobs
from auth import CurrentUser
from db import get_conn
from schemas import JobOut, JobStatus

router = APIRouter()
JobIdPath = Annotated[str, Path(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")]


def _as_utc(value: object) -> datetime | None:
    if isinstance(value, datetime):
        return value.astimezone(UTC) if value.tzinfo else value.replace(tzinfo=UTC)
    if isinstance(value, str):
        parsed = datetime.fromisoformat(value)
        return parsed.astimezone(UTC) if parsed.tzinfo else parsed.replace(tzinfo=UTC)
    return None


@router.get("/jobs/{job_id}")
def get_job(
    job_id: JobIdPath,
    conn: Annotated[db.Connection, Depends(get_conn)],
    user: CurrentUser,
) -> JobOut:
    r = conn.execute(
        "SELECT j.*, p.user_id FROM jobs j JOIN plans p ON p.id = j.plan_id WHERE j.id=?",
        (job_id,),
    ).fetchone()
    if r is None:
        raise HTTPException(404, "Job not found")
    if user is not None and r["user_id"] != user.user_id:
        raise HTTPException(403, "Not authorized for this job")
    seen = [_as_utc(r["updated_at"]), _as_utc(r["heartbeat_at"]), _as_utc(r["started_at"])]
    last_seen = max((t for t in seen if t is not None), default=None)
    cutoff_dt = datetime.now(UTC) - timedelta(minutes=jobs.STALE_JOB_MINUTES)
    if (
        r["status"] not in ("done", "failed", "queued")
        and last_seen is not None
        and last_seen < cutoff_dt
    ):
        cutoff = db.utc_cutoff(conn, minutes=jobs.STALE_JOB_MINUTES)
        conn.execute(
            "UPDATE jobs SET status=?, message=?, updated_at=CURRENT_TIMESTAMP,"
            " finished_at=CURRENT_TIMESTAMP"
            " WHERE id=? AND status NOT IN ('done', 'failed')"
            " AND status <> 'queued' AND COALESCE(updated_at, started_at) < ?"
            " AND COALESCE(heartbeat_at, started_at) < ?",
            ("failed", jobs.STALE_MESSAGE, job_id, cutoff, cutoff),
        )
        conn.commit()
        refreshed = conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
        if refreshed is not None:
            r = refreshed
    return JobOut(
        job_id=r["id"],
        plan_id=r["plan_id"],
        status=cast(JobStatus, r["status"]),
        progress=r["progress"],
        message=r["message"],
        quota_units=r["quota_units"],
        llm_tokens=r["llm_tokens"],
    )
