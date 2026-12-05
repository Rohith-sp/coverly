"""Progress, calibration, schedule and today endpoints (per user, per plan)."""

from datetime import UTC, date, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request

import db
import study
import sync
from auth import AuthUser, CurrentUser
from db import get_conn
from schemas import (
    ITEM_KEY_PATTERN,
    Calibration,
    Ok,
    ProgressSaved,
    ProgressUpdate,
    ResultItem,
    ScheduleOut,
    SchedulePace,
    TodayEntry,
    TodayOut,
    WeekStat,
)

router = APIRouter()
Conn = Annotated[db.Connection, Depends(get_conn)]
PlanIdPath = Annotated[str, Path(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")]
ItemKeyPath = Annotated[str, Path(min_length=5, max_length=82, pattern=ITEM_KEY_PATTERN)]
TodayQuery = Annotated[
    date | None, Query(description="The caller's local date (YYYY-MM-DD); defaults to UTC today")
]
TzQuery = Annotated[
    int, Query(ge=-840, le=840, description="Caller's UTC offset in minutes east of UTC")
]


def _today(today: date | None) -> date:
    utc_today = datetime.now(UTC).date()
    if today is None:
        return utc_today
    if abs((today - utc_today).days) > 1:
        raise HTTPException(422, "today must be within one day of the current UTC date")
    return today


def _owned_plan(conn: db.Connection, plan_id: str, user: AuthUser | None) -> db.Row:
    row = conn.execute("SELECT id, user_id, title FROM plans WHERE id=?", (plan_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "Plan not found")
    if user is not None and row["user_id"] != user.user_id:
        raise HTTPException(403, "Not authorized for this plan")
    return row


def _items(conn: db.Connection, plan_id: str) -> list[ResultItem]:
    items = study.load_items(conn, plan_id)
    if items is None:
        raise HTTPException(404, "No result yet")
    return items


@router.put("/plans/{plan_id}/progress/{item_key}")
def put_progress(
    plan_id: PlanIdPath,
    item_key: ItemKeyPath,
    body: ProgressUpdate,
    request: Request,
    conn: Conn,
    user: CurrentUser,
) -> ProgressSaved:
    _owned_plan(conn, plan_id, user)
    items = _items(conn, plan_id)
    item = next((i for i in items if study.item_key(i) == item_key), None)
    if item is None:
        raise HTTPException(404, "Item is not in this plan's current result")
    ukey = study.user_key(user)
    saved, cal = study.save_progress(conn, ukey, plan_id, item, body, datetime.now(UTC))
    progress = study.load_progress(conn, ukey, plan_id)
    sync.request_sync(request.app, ukey)
    return ProgressSaved(
        progress=saved,
        summary=study.summarize(items, progress, cal.ratio),
        calibration=cal,
    )


@router.get("/me/calibration")
def get_calibration(conn: Conn, user: CurrentUser) -> Calibration:
    return study.load_calibration(conn, study.user_key(user))


@router.delete("/me/calibration")
def reset_calibration(conn: Conn, user: CurrentUser) -> Calibration:
    return study.reset_calibration(conn, study.user_key(user))


def _schedule(
    conn: db.Connection, plan_id: str, ukey: str, today: date, tz_offset: int
) -> ScheduleOut:
    stored = study.load_pace(conn, ukey, plan_id)
    if stored is None:
        return study.empty_schedule(today)
    items = _items(conn, plan_id)
    progress = study.load_progress(conn, ukey, plan_id)
    ratio = study.load_calibration(conn, ukey).ratio
    return study.compute_schedule(items, progress, stored, ratio, today, tz_offset)


@router.get("/plans/{plan_id}/schedule")
def get_schedule(
    plan_id: PlanIdPath,
    conn: Conn,
    user: CurrentUser,
    today: TodayQuery = None,
    tz_offset: TzQuery = 0,
) -> ScheduleOut:
    _owned_plan(conn, plan_id, user)
    return _schedule(conn, plan_id, study.user_key(user), _today(today), tz_offset)


@router.put("/plans/{plan_id}/schedule")
def put_schedule(
    plan_id: PlanIdPath,
    body: SchedulePace,
    request: Request,
    conn: Conn,
    user: CurrentUser,
    today: TodayQuery = None,
    tz_offset: TzQuery = 0,
) -> ScheduleOut:
    _owned_plan(conn, plan_id, user)
    _items(conn, plan_id)
    day = _today(today)
    ukey = study.user_key(user)
    study.save_pace(conn, ukey, plan_id, body, day)
    sync.request_sync(request.app, ukey)
    return _schedule(conn, plan_id, ukey, day, tz_offset)


@router.delete("/plans/{plan_id}/schedule")
def delete_schedule(plan_id: PlanIdPath, request: Request, conn: Conn, user: CurrentUser) -> Ok:
    _owned_plan(conn, plan_id, user)
    conn.execute(
        "DELETE FROM plan_schedules WHERE user_key=? AND plan_id=?",
        (study.user_key(user), plan_id),
    )
    conn.commit()
    sync.request_sync(request.app, study.user_key(user))
    return Ok()


@router.get("/today")
def get_today(
    conn: Conn,
    user: CurrentUser,
    today: TodayQuery = None,
    tz_offset: TzQuery = 0,
) -> TodayOut:
    day = _today(today)
    ukey = study.user_key(user)
    sql = (
        "SELECT s.plan_id, p.title FROM plan_schedules s JOIN plans p ON p.id = s.plan_id"
        " JOIN results r ON r.plan_id = s.plan_id"
        " WHERE s.user_key=?"
    )
    params: tuple[str, ...] = (ukey,)
    if user is not None:
        sql += " AND p.user_id=?"
        params = (ukey, user.user_id)
    rows = conn.execute(sql + " ORDER BY p.created_at", params).fetchall()
    ratio = study.load_calibration(conn, ukey).ratio
    entries: list[TodayEntry] = []
    target = 0
    for r in rows:
        stored = study.load_pace(conn, ukey, r["plan_id"])
        items = study.load_items(conn, r["plan_id"])
        if stored is None or items is None:
            continue
        progress = study.load_progress(conn, ukey, r["plan_id"])
        out = study.compute_schedule(items, progress, stored, ratio, day, tz_offset)
        target += out.weekly_minutes
        for d in out.days:
            if d.date == day.isoformat():
                entries.extend(
                    TodayEntry(plan_id=r["plan_id"], plan_title=r["title"], part=p) for p in d.parts
                )
    week_start = day - timedelta(days=day.weekday())
    since = datetime.combine(week_start - timedelta(days=1), datetime.min.time(), tzinfo=UTC)
    done_rows = conn.execute(
        "SELECT minutes_spent, done_at FROM item_progress"
        " WHERE user_key=? AND status <> 'skipped' AND done_at >= ?",
        (ukey, db.utc_param(conn, since)),
    ).fetchall()
    done_minutes = 0
    for r in done_rows:
        done = study.as_utc(r["done_at"])
        if done is not None and week_start <= study.local_date(done, tz_offset) <= day:
            done_minutes += int(r["minutes_spent"] or 0)
    return TodayOut(
        date=day.isoformat(),
        entries=entries,
        week=WeekStat(
            week_start=week_start.isoformat(), target_minutes=target, done_minutes=done_minutes
        ),
    )
