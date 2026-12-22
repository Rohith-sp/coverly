import asyncio
import logging
import uuid
from datetime import datetime
from typing import Annotated, cast

import httpx
from fastapi import APIRouter, Depends, HTTPException, Path, Request

import db
import jobs
import llm
import study
from auth import AuthUser, CurrentUser
from config import get_settings
from db import get_conn
from identity import client_key
from pipeline import parse
from schemas import (
    REQUIRED_DEPTH,
    Language,
    Level,
    ModuleOut,
    Ok,
    PlanCreate,
    PlanOut,
    PlanSummary,
    RunOut,
    TopicOut,
    TopicsUpdate,
)

log = logging.getLogger(__name__)
router = APIRouter()
Conn = Annotated[db.Connection, Depends(get_conn)]
PlanIdPath = Annotated[str, Path(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")]
MAX_TOPIC_ID_LEN = 64


def _plan_row(conn: db.Connection, plan_id: str, user: AuthUser | None) -> db.Row:
    row = conn.execute("SELECT * FROM plans WHERE id=?", (plan_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "Plan not found")
    if user is not None and row["user_id"] != user.user_id:
        raise HTTPException(403, "Not authorized for this plan")
    return row


def _modules(conn: db.Connection, plan_id: str) -> list[ModuleOut]:
    rows = conn.execute(
        "SELECT id, module, name FROM topics WHERE plan_id=? ORDER BY position", (plan_id,)
    )
    out: list[ModuleOut] = []
    for r in rows:
        mod_name = r["module"]
        if not out or out[-1].name != mod_name:
            out.append(ModuleOut(name=mod_name, topics=[]))
        out[-1].topics.append(TopicOut(topic_id=r["id"], name=r["name"]))
    return out


def _plan_out(conn: db.Connection, row: db.Row) -> PlanOut:
    minutes = row["budget_minutes"]
    return PlanOut(
        plan_id=row["id"],
        title=row["title"],
        level=cast(Level, row["level"]),
        language=cast(Language, row["language"]),
        budget_hours=None if minutes is None else minutes / 60,
        modules=_modules(conn, row["id"]),
    )


def _insert_plan(
    plan_id: str,
    user_id: str | None,
    title: str,
    body: PlanCreate,
    budget: int | None,
    modules: list[ModuleOut],
) -> None:
    depth = REQUIRED_DEPTH[body.level]
    topic_rows: list[tuple[str, str, str, str, int, int]] = []
    pos = 0
    for m in modules:
        for t in m.topics:
            topic_rows.append((t.topic_id, plan_id, m.name, t.name, pos, depth))
            pos += 1
    conn = db.connect()
    try:
        conn.execute(
            "INSERT INTO plans (id, user_id, title, raw_input, level, language, budget_minutes)"
            " VALUES (?,?,?,?,?,?,?)",
            (plan_id, user_id, title, body.text, body.level, body.language, budget),
        )
        conn.executemany(
            "INSERT INTO topics (id, plan_id, module, name, position, required_depth)"
            " VALUES (?,?,?,?,?,?)",
            topic_rows,
        )
        conn.commit()
    finally:
        conn.close()


@router.get("/plans")
def list_plans(conn: Conn, user: CurrentUser) -> list[PlanSummary]:
    base_select = (
        "SELECT p.id, p.title, p.level, p.language, p.budget_minutes, p.created_at,"
        " (r.plan_id IS NOT NULL) AS has_result, r.items_json"
        " FROM plans p"
        " LEFT JOIN results r ON r.plan_id = p.id"
    )
    if user is not None:
        rows = conn.execute(
            f"{base_select} WHERE p.user_id=? ORDER BY p.created_at DESC LIMIT 50",
            (user.user_id,),
        ).fetchall()
    else:
        rows = conn.execute(f"{base_select} ORDER BY p.created_at DESC LIMIT 50").fetchall()
    ukey = study.user_key(user)
    ratio = study.load_calibration(conn, ukey).ratio
    out: list[PlanSummary] = []
    for r in rows:
        summary = None
        if r["items_json"] is not None:
            items = study.load_items_json(r["items_json"])
            progress = study.load_progress(conn, ukey, r["id"])
            summary = study.summarize(items, progress, ratio)
        minutes = r["budget_minutes"]
        created_raw = r["created_at"]
        created_at = (
            created_raw.isoformat() if isinstance(created_raw, datetime) else str(created_raw)
        )
        out.append(
            PlanSummary(
                plan_id=r["id"],
                title=r["title"],
                level=cast(Level, r["level"]),
                language=cast(Language, r["language"]),
                budget_hours=None if minutes is None else minutes / 60,
                created_at=created_at,
                has_result=bool(r["has_result"]),
                progress=summary,
            )
        )
    return out


@router.post("/plans")
async def create_plan(body: PlanCreate, request: Request, user: CurrentUser) -> PlanOut:
    raw_http = getattr(request.app.state, "http", None)
    try:
        if isinstance(raw_http, httpx.AsyncClient) and not raw_http.is_closed:
            title, modules, _tokens = await parse.parse_plan(raw_http, body.text)
        else:
            async with httpx.AsyncClient(timeout=jobs.HTTP_TIMEOUT) as client:
                title, modules, _tokens = await parse.parse_plan(client, body.text)
    except parse.TooManyTopicsError as exc:
        raise HTTPException(422, str(exc)) from exc
    except (llm.LLMError, httpx.HTTPError) as exc:
        log.warning("plan parse failed error=%s", type(exc).__name__)
        raise HTTPException(502, "Plan parsing failed, try again") from exc
    plan_id = uuid.uuid4().hex
    user_id = None if user is None else user.user_id
    budget = None if body.budget_hours is None else max(1, round(body.budget_hours * 60))
    await asyncio.to_thread(_insert_plan, plan_id, user_id, title, body, budget, modules)
    return PlanOut(
        plan_id=plan_id,
        title=title,
        level=body.level,
        language=body.language,
        budget_hours=None if budget is None else budget / 60,
        modules=modules,
    )


@router.get("/plans/{plan_id}")
def get_plan(plan_id: PlanIdPath, conn: Conn, user: CurrentUser) -> PlanOut:
    return _plan_out(conn, _plan_row(conn, plan_id, user))


@router.put("/plans/{plan_id}/topics")
def update_topics(plan_id: PlanIdPath, body: TopicsUpdate, conn: Conn, user: CurrentUser) -> Ok:
    total = sum(len(m.topics) for m in body.modules)
    limit = get_settings().max_topics
    if total > limit:
        raise HTTPException(422, f"{total} topics; the limit is {limit}. Trim or split the plan.")
    db.acquire_job_lock(conn)
    plan = _plan_row(conn, plan_id, user)
    if jobs.has_active_job(conn, plan_id):
        raise HTTPException(409, "A run for this plan is in progress")
    depth = REQUIRED_DEPTH[cast(Level, plan["level"])]
    used: set[str] = set()
    new_rows: list[tuple[str, str, str, int, int]] = []
    pos = 0
    for m in body.modules:
        for t in m.topics:
            tid = t.topic_id or parse.topic_id(m.name, t.name)
            base, n = tid, 2
            while tid in used:
                suffix = f"-{n}"
                tid = f"{base[: MAX_TOPIC_ID_LEN - len(suffix)]}{suffix}"
                n += 1
            used.add(tid)
            new_rows.append((tid, m.name, t.name, pos, depth))
            pos += 1

    existing = conn.execute(
        "SELECT id, module, name, position, required_depth FROM topics"
        " WHERE plan_id=? ORDER BY position",
        (plan_id,),
    ).fetchall()
    old_rows = [
        (r["id"], r["module"], r["name"], int(r["position"]), int(r["required_depth"]))
        for r in existing
    ]
    old_meta = {r["id"]: (r["module"], r["name"]) for r in existing}
    new_meta = {tid: (mod, name) for tid, mod, name, _pos, _depth in new_rows}
    to_delete = [tid for tid, meta in old_meta.items() if new_meta.get(tid) != meta]
    for i in range(0, len(to_delete), 500):
        chunk = to_delete[i : i + 500]
        marks = ",".join("?" * len(chunk))
        conn.execute(
            f"DELETE FROM topics WHERE plan_id=? AND id IN ({marks})",  # noqa: S608
            (plan_id, *chunk),
        )
    conn.executemany(
        "INSERT INTO topics (id, plan_id, module, name, position, required_depth)"
        " VALUES (?,?,?,?,?,?)"
        " ON CONFLICT (plan_id, id) DO UPDATE SET"
        " module=excluded.module, name=excluded.name,"
        " position=excluded.position, required_depth=excluded.required_depth",
        [(tid, plan_id, mod, name, p, d) for tid, mod, name, p, d in new_rows],
    )
    if old_rows != new_rows:
        conn.execute("DELETE FROM results WHERE plan_id=?", (plan_id,))
    conn.commit()
    return Ok()


def _owner_key(request: Request, user: AuthUser | None) -> str:
    """Per-user limit key; same `user:<id>`/`ip:<addr>` format as the rate limiter."""
    if user is not None:
        return f"user:{user.user_id}"
    return client_key(request)


def _limit_error(
    code: str, message: str, retry_after_s: int, plan_id: str | None = None
) -> HTTPException:
    detail: dict[str, object] = {
        "code": code,
        "message": message,
        "retry_after_s": retry_after_s,
    }
    if plan_id is not None:
        detail["plan_id"] = plan_id
    return HTTPException(
        429,
        detail=detail,
        headers={"Retry-After": str(retry_after_s)},
    )


@router.post("/plans/{plan_id}/run")
def run_plan(
    plan_id: PlanIdPath,
    request: Request,
    conn: Conn,
    user: CurrentUser,
) -> RunOut:
    """Validate limits, reserve YouTube quota and enqueue a job; a worker runs it."""
    cfg = get_settings()
    db.acquire_job_lock(conn)  # serializes limit checks + reservation across requests
    plan = _plan_row(conn, plan_id, user)
    if jobs.has_active_job(conn, plan_id):
        raise HTTPException(409, "A run for this plan is already in progress")
    owner = _owner_key(request, user)
    midnight = jobs.seconds_until_utc_midnight()
    if jobs.active_runs_for_owner(conn, owner) >= cfg.max_concurrent_runs_per_user:
        raise _limit_error(
            "too_many_concurrent_runs",
            "Finish your current run before starting another",
            30,
            jobs.active_plan_for_owner(conn, owner),
        )
    if jobs.runs_today_for_owner(conn, owner) >= cfg.max_plans_per_day:
        raise _limit_error(
            "daily_plan_limit", f"Daily limit of {cfg.max_plans_per_day} runs reached", midnight
        )
    misses = jobs.uncached_topic_count(conn, plan_id, cast(Language, plan["language"]))
    reserve = jobs.quota_reservation(misses)
    used = jobs.quota_used_today(conn)
    if reserve > 0 and used + reserve > cfg.daily_quota_limit:
        raise _limit_error(
            "quota_full_today", "Free YouTube quota is used up for today; back tomorrow", midnight
        )
    job_id = uuid.uuid4().hex
    conn.execute(
        "INSERT INTO jobs (id, plan_id, status, quota_reserved, owner_key)"
        " VALUES (?, ?, 'queued', ?, ?)",
        (job_id, plan_id, reserve, owner),
    )
    conn.commit()
    return RunOut(job_id=job_id)
