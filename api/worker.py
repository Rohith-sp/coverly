"""Job worker: claims queued jobs from the DB and runs them (`python -m worker`).

Also used in-process by the API when `RUN_MODE=inline` (see `start_inline`).
"""

import asyncio
import logging
import os
import signal
import socket
import uuid

import httpx

import db
import jobs
import reminders
from config import get_settings

log = logging.getLogger(__name__)
POLL_INTERVAL_S = 2.0
JANITOR_INTERVAL_S = 30.0


def new_worker_id() -> str:
    return f"{socket.gethostname()}-{os.getpid()}-{uuid.uuid4().hex[:6]}"


async def _heartbeat_loop(job_id: str, worker_id: str, run_task: "asyncio.Task[None]") -> None:
    while True:
        await asyncio.sleep(jobs.HEARTBEAT_INTERVAL_S)
        try:
            alive = await asyncio.to_thread(jobs.heartbeat, job_id, worker_id)
        except Exception:  # noqa: BLE001  # a flaky DB call must not kill the job
            log.warning("job_id=%s heartbeat failed", job_id)
            continue
        if not alive:
            log.warning("job_id=%s claim lost; abandoning run", job_id)
            run_task.cancel()
            return


async def run_claimed(
    job_id: str, plan_id: str, worker_id: str, http: httpx.AsyncClient | None
) -> None:
    """Run one claimed job while heartbeating its claim."""
    run_task = asyncio.ensure_future(jobs.run_job(job_id, plan_id, http, worker_id=worker_id))
    beat = asyncio.create_task(_heartbeat_loop(job_id, worker_id, run_task))
    try:
        await run_task
    except asyncio.CancelledError:
        if not run_task.done():
            run_task.cancel()
        raise
    finally:
        beat.cancel()


async def run_pending(http: httpx.AsyncClient | None = None, worker_id: str | None = None) -> int:
    """Run queued jobs until the queue is empty (tests and one-shot use). Returns jobs run."""
    wid = worker_id or new_worker_id()
    n = 0
    while (claimed := await asyncio.to_thread(jobs.claim_next, wid)) is not None:
        await run_claimed(claimed[0], claimed[1], wid, http)
        n += 1
    return n


async def _slot(worker_id: str, http: httpx.AsyncClient | None, stop: asyncio.Event) -> None:
    while not stop.is_set():
        try:
            claimed = await asyncio.to_thread(jobs.claim_next, worker_id)
        except Exception:  # DB hiccup: back off and retry
            log.exception("claim failed")
            claimed = None
        if claimed is None:
            try:
                await asyncio.wait_for(stop.wait(), POLL_INTERVAL_S)
            except TimeoutError:
                pass
            continue
        await run_claimed(claimed[0], claimed[1], worker_id, http)


async def _janitor(stop: asyncio.Event) -> None:
    while not stop.is_set():
        try:
            requeued, failed = await asyncio.to_thread(jobs.requeue_stale)
            if requeued or failed:
                log.warning("stale claims requeued=%d failed=%d", requeued, failed)
        except Exception:
            log.exception("requeue_stale failed")
        try:
            await asyncio.wait_for(stop.wait(), JANITOR_INTERVAL_S)
        except TimeoutError:
            pass


def start_workers(
    http: httpx.AsyncClient | None, stop: asyncio.Event, concurrency: int
) -> list["asyncio.Task[None]"]:
    """Spawn `concurrency` claim slots plus the stale-claim janitor."""
    wid = new_worker_id()
    tasks = [asyncio.create_task(_slot(f"{wid}-{i}", http, stop)) for i in range(concurrency)]
    tasks.append(asyncio.create_task(_janitor(stop)))
    return tasks


async def _main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    cfg = get_settings()
    db.init_pool()
    conn = db.connect()
    try:
        db.init_schema(conn)
    finally:
        conn.close()
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)
    async with httpx.AsyncClient(timeout=jobs.HTTP_TIMEOUT) as http:
        tasks = start_workers(http, stop, cfg.worker_concurrency)
        loop_tasks: list[asyncio.Task[None]] = []
        if cfg.background_loop:
            loop_tasks.append(asyncio.create_task(reminders.loop(http)))
        log.info("worker started concurrency=%d", cfg.worker_concurrency)
        await stop.wait()
        log.info("worker stopping: draining in-flight jobs")
        for t in loop_tasks:
            t.cancel()
        _, pending = await asyncio.wait(tasks, timeout=SHUTDOWN_GRACE_S)
        for t in pending:
            t.cancel()  # run_job requeues its claim on cancel
        if pending:
            await asyncio.wait(pending, timeout=10.0)
    reminders.release_leader()
    db.close_pool()


SHUTDOWN_GRACE_S = 20.0


def main() -> None:
    asyncio.run(_main())


if __name__ == "__main__":
    main()
