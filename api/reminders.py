"""Minute loop started in the app lifespan: due syncs, daily session rollover, push reminders.

Only the leader runs a tick: on Postgres one process holds a session advisory lock, on SQLite
(single process) every caller is the leader. Syncs are claimed with an atomic UPDATE
(`sessions.claim_due`) and reminders with an INSERT into `push_log` (`push.tick`) as a backstop.
"""

import asyncio
import logging
from datetime import UTC, datetime
from typing import Any

import httpx
import psycopg

import db
import push
import sessions
import sync
from config import get_settings
from pipeline import channels

log = logging.getLogger(__name__)
INTERVAL_S = 60.0
LEADER_LOCK_KEY = 726383
_refresh_tasks: set["asyncio.Task[bool]"] = set()
_leader_conn: psycopg.Connection[Any] | None = None


def is_leader() -> bool:
    """True if this process may run singleton loops (Postgres advisory lock; SQLite: always)."""
    global _leader_conn
    cfg = get_settings()
    if not cfg.is_postgres:
        return True
    try:
        if _leader_conn is not None and not _leader_conn.closed:
            _leader_conn.execute("SELECT 1")  # still connected, so the lock is still held
            return True
    except psycopg.Error:
        release_leader()
    try:
        conn: psycopg.Connection[Any] = psycopg.connect(
            cfg.postgres_url, autocommit=True, prepare_threshold=None, connect_timeout=10
        )
        row = conn.execute("SELECT pg_try_advisory_lock(%s)", (LEADER_LOCK_KEY,)).fetchone()
    except psycopg.Error:
        log.warning("leader lock check failed")
        return False
    if row is not None and row[0] is True:
        _leader_conn = conn
        return True
    conn.close()
    return False


def release_leader() -> None:
    """Drop the leader lock (closing the session releases it)."""
    global _leader_conn
    if _leader_conn is not None:
        try:
            _leader_conn.close()
        except psycopg.Error:
            pass
        _leader_conn = None


async def run_once(http: httpx.AsyncClient, now: datetime | None = None) -> None:
    now = now or datetime.now(UTC)
    conn = db.connect()
    try:
        sessions.mark_stale_days(conn, now)
        sync.mark_hourly(conn, now)
        due = sessions.due_users(conn, now)
    finally:
        conn.close()
    for ukey in due:
        await sync.run_if_due(http, ukey)
    await push.tick(now)
    if not _refresh_tasks:  # long job: run beside the loop, never two at once
        task = asyncio.create_task(channels.maybe_daily_refresh(http, now))
        _refresh_tasks.add(task)
        task.add_done_callback(_refresh_tasks.discard)


async def loop(http: httpx.AsyncClient) -> None:
    while True:
        await asyncio.sleep(INTERVAL_S)
        try:
            if not await asyncio.to_thread(is_leader):
                continue
            await run_once(http)
        except asyncio.CancelledError:
            raise
        except Exception:  # one bad tick must not stop reminders
            log.exception("reminder loop tick failed")
