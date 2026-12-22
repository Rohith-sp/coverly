import logging
import sqlite3

import psycopg
from fastapi import APIRouter
from fastapi.responses import JSONResponse

import db
import jobs
from schemas import HealthOut

log = logging.getLogger(__name__)
router = APIRouter()


@router.get("/health/live")
async def health_live() -> dict[str, bool]:
    """Fast liveness probe without hitting the database."""
    return {"ok": True}


@router.get("/health", response_model=HealthOut)
def health() -> HealthOut | JSONResponse:
    """Readiness probe verifying DB connectivity and reporting today's quota usage."""
    conn: db.Connection | None = None
    try:
        conn = db.connect()
        quota = jobs.quota_used_today(conn)
        return HealthOut(ok=True, quota_used_today=quota)
    except (sqlite3.Error, psycopg.Error, OSError) as exc:
        log.warning("health check failed error=%s", type(exc).__name__)
        return JSONResponse({"ok": False, "detail": "database unavailable"}, status_code=503)
    finally:
        if conn is not None:
            conn.close()


@router.get("/health/ready")
def health_ready() -> JSONResponse:
    """Readiness probe: 200 when `SELECT 1` succeeds on the DB, else 503."""
    conn: db.Connection | None = None
    try:
        conn = db.connect()
        conn.execute("SELECT 1").fetchone()
        return JSONResponse({"ok": True})
    except (sqlite3.Error, psycopg.Error, OSError) as exc:
        log.warning("readiness check failed error=%s", type(exc).__name__)
        return JSONResponse({"ok": False, "detail": "database unavailable"}, status_code=503)
    finally:
        if conn is not None:
            conn.close()
