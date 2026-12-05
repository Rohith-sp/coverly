"""Minute loop started in the app lifespan: due syncs, daily session rollover, push reminders.

Safe with several workers: syncs are claimed with an atomic UPDATE (`sessions.claim_due`) and
reminders with an INSERT into `push_log` (`push.tick`).
"""

import asyncio
import logging
from datetime import UTC, datetime

import httpx

import db
import push
import sessions
import sync

log = logging.getLogger(__name__)
INTERVAL_S = 60.0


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


async def loop(http: httpx.AsyncClient) -> None:
    while True:
        await asyncio.sleep(INTERVAL_S)
        try:
            await run_once(http)
        except asyncio.CancelledError:
            raise
        except Exception:  # one bad tick must not stop reminders
            log.exception("reminder loop tick failed")
