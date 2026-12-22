"""Progress, calibration and schedule assembly for a plan's result items.

DB access lives here; the scheduling and calibration rules are pure (`pipeline/schedule.py`).
Item identity is `{video_id}_{start_s}_{end_s}`, so progress survives re-runs that keep the same
range and progress for ranges no longer in the result is ignored.
"""

import json
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import cast

from pydantic import TypeAdapter

import db
from auth import AuthUser
from pipeline import schedule as sched
from schemas import (
    Calibration,
    ItemProgress,
    PaceMode,
    ProgressStatus,
    ProgressSummary,
    ProgressUpdate,
    ResultItem,
    ScheduleDay,
    ScheduleOut,
    SchedulePace,
    SchedulePart,
)

_ITEMS = TypeAdapter(list[ResultItem])


def user_key(user: AuthUser | None) -> str:
    """Owner key for per-user rows; '' in single-user mode (auth disabled)."""
    return "" if user is None else user.user_id


def item_key(item: ResultItem) -> str:
    return f"{item.video_id}_{item.start_s}_{item.end_s}"


def range_seconds(item: ResultItem) -> int:
    return max(0, item.end_s - item.start_s)


def range_minutes(item: ResultItem) -> int:
    """Default minutes for a one-tap Done: the range length, at least 1."""
    return max(1, round(range_seconds(item) / 60))


def as_utc(value: object) -> datetime | None:
    if isinstance(value, datetime):
        return value.astimezone(UTC) if value.tzinfo else value.replace(tzinfo=UTC)
    if isinstance(value, str) and value:
        parsed = datetime.fromisoformat(value)
        return parsed.astimezone(UTC) if parsed.tzinfo else parsed.replace(tzinfo=UTC)
    return None


def local_date(value: datetime, tz_offset_min: int) -> date:
    return (value + timedelta(minutes=tz_offset_min)).date()


def load_items(conn: db.Connection, plan_id: str) -> list[ResultItem] | None:
    row = conn.execute("SELECT items_json FROM results WHERE plan_id=?", (plan_id,)).fetchone()
    if row is None:
        return None
    return load_items_json(row["items_json"])


def load_items_json(raw: str) -> list[ResultItem]:
    return _ITEMS.validate_python(json.loads(raw))


def _progress_from_row(r: db.Row) -> ItemProgress:
    done = as_utc(r["done_at"])
    return ItemProgress(
        item_key=r["item_key"],
        status=cast(ProgressStatus, r["status"]),
        minutes_spent=r["minutes_spent"],
        note=r["note"],
        position_s=r["position_s"],
        done_at=None if done is None else done.isoformat(),
    )


def load_progress(conn: db.Connection, ukey: str, plan_id: str) -> dict[str, ItemProgress]:
    rows = conn.execute(
        "SELECT item_key, status, minutes_spent, note, position_s, done_at FROM item_progress"
        " WHERE user_key=? AND plan_id=?",
        (ukey, plan_id),
    ).fetchall()
    return {r["item_key"]: _progress_from_row(r) for r in rows}


def load_calibration(conn: db.Connection, ukey: str) -> Calibration:
    row = conn.execute(
        "SELECT ratio, samples FROM user_calibration WHERE user_key=?", (ukey,)
    ).fetchone()
    if row is None:
        return Calibration(ratio=sched.DEFAULT_RATIO, samples=0)
    return Calibration(ratio=sched.clamp_ratio(float(row["ratio"])), samples=int(row["samples"]))


def _write_calibration(conn: db.Connection, ukey: str, cal: Calibration) -> None:
    conn.execute(
        "INSERT INTO user_calibration (user_key, ratio, samples, updated_at) VALUES (?,?,?,?)"
        " ON CONFLICT (user_key) DO UPDATE SET ratio=excluded.ratio, samples=excluded.samples,"
        " updated_at=excluded.updated_at",
        (ukey, cal.ratio, cal.samples, db.utc_param(conn, datetime.now(UTC))),
    )


def reset_calibration(conn: db.Connection, ukey: str) -> Calibration:
    cal = Calibration(ratio=sched.DEFAULT_RATIO, samples=0)
    _write_calibration(conn, ukey, cal)
    conn.commit()
    return cal


def save_progress(
    conn: db.Connection,
    ukey: str,
    plan_id: str,
    item: ResultItem,
    body: ProgressUpdate,
    now: datetime,
) -> tuple[ItemProgress, Calibration]:
    """Upsert one item's progress. A Done with explicit minutes updates the calibration once."""
    key = item_key(item)
    prior = load_progress(conn, ukey, plan_id).get(key)
    note = prior.note if prior is not None else None
    if body.note is not None:
        note = body.note or None
    position = prior.position_s if prior is not None else None
    # Partly watched (todo) rows keep the minutes logged so far and when they were logged.
    partial = prior is not None and prior.status == "todo"
    minutes = prior.minutes_spent if partial and prior is not None else None
    done_at = as_utc(prior.done_at) if partial and prior is not None else None
    if body.status == "done":
        was_done = prior is not None and prior.status == "done"
        done_at = as_utc(prior.done_at) if was_done and prior is not None else now
        if body.minutes_spent is not None:
            minutes = body.minutes_spent  # explicit minutes are the item's total
        elif was_done and prior is not None:
            minutes = prior.minutes_spent  # e.g. only the note changed
        else:
            rest = max(0, range_seconds(item) - (position or 0))
            minutes = max(1, (minutes or 0) + round(rest / 60))
        position = None
    elif body.status == "todo":
        if body.position_s is not None:
            position = min(body.position_s, range_seconds(item)) or None
        if body.minutes_spent is not None:
            minutes = (minutes or 0) + body.minutes_spent
            done_at = now
    else:
        minutes, done_at, position = None, None, None
    cal = load_calibration(conn, ukey)
    snap = conn.execute(
        "SELECT cal_prev_ratio, cal_prev_samples, cal_after_ratio FROM item_progress"
        " WHERE user_key=? AND plan_id=? AND item_key=?",
        (ukey, plan_id, key),
    ).fetchone()
    # Snapshot columns: (prev_ratio, prev_samples, after_ratio) of the EMA step this row applied.
    prev_ratio = prev_samples = after_ratio = None
    if snap is not None and snap["cal_prev_samples"] is not None:
        prev_ratio = float(snap["cal_prev_ratio"])
        prev_samples = int(snap["cal_prev_samples"])
        after_ratio = float(snap["cal_after_ratio"])
    if body.status == "done" and prior is not None and prior.status == "done":
        pass  # still Done: keep the snapshot
    elif body.status == "done":
        if body.minutes_spent is not None:
            prev_ratio, prev_samples = cal.ratio, cal.samples
            cal = Calibration(
                ratio=sched.update_ratio(cal.ratio, body.minutes_spent, range_seconds(item) / 60),
                samples=cal.samples + 1,
            )
            after_ratio = cal.ratio
            _write_calibration(conn, ukey, cal)
        else:
            prev_ratio = prev_samples = after_ratio = None
    else:
        # Leaving Done (or never Done): revert this item's EMA step, but only if no later Done
        # (or reset) changed the calibration since. Otherwise leave it: a clean revert is then
        # impossible without replaying history, and one EMA sample moves the ratio little.
        was_done = prior is not None and prior.status == "done"
        if (
            was_done
            and prev_ratio is not None
            and prev_samples is not None
            and cal.samples == prev_samples + 1
            and cal.ratio == after_ratio
        ):
            cal = Calibration(ratio=prev_ratio, samples=prev_samples)
            _write_calibration(conn, ukey, cal)
        prev_ratio = prev_samples = after_ratio = None
    conn.execute(
        "INSERT INTO item_progress (user_key, plan_id, item_key, status, minutes_spent, note,"
        " position_s, done_at, updated_at, cal_prev_ratio, cal_prev_samples, cal_after_ratio)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?,?)"
        " ON CONFLICT (user_key, plan_id, item_key) DO UPDATE SET status=excluded.status,"
        " minutes_spent=excluded.minutes_spent, note=excluded.note,"
        " position_s=excluded.position_s, done_at=excluded.done_at,"
        " updated_at=excluded.updated_at, cal_prev_ratio=excluded.cal_prev_ratio,"
        " cal_prev_samples=excluded.cal_prev_samples,"
        " cal_after_ratio=excluded.cal_after_ratio",
        (
            ukey,
            plan_id,
            key,
            body.status,
            minutes,
            note,
            position,
            None if done_at is None else db.utc_param(conn, done_at),
            db.utc_param(conn, now),
            prev_ratio,
            prev_samples,
            after_ratio,
        ),
    )
    conn.commit()
    saved = ItemProgress(
        item_key=key,
        status=body.status,
        minutes_spent=minutes,
        note=note,
        position_s=position,
        done_at=None if done_at is None else done_at.astimezone(UTC).isoformat(),
    )
    return saved, cal


def _status(progress: dict[str, ItemProgress], key: str) -> ProgressStatus:
    p = progress.get(key)
    return "todo" if p is None else p.status


def remaining_seconds(item: ResultItem, prog: ItemProgress | None) -> int:
    if prog is not None and prog.status != "todo":
        return 0
    pos = 0 if prog is None or prog.position_s is None else prog.position_s
    return max(0, range_seconds(item) - pos)


def summarize(
    items: list[ResultItem], progress: dict[str, ItemProgress], ratio: float
) -> ProgressSummary:
    planned_s = sum(range_seconds(i) for i in items)
    remaining_s = sum(remaining_seconds(i, progress.get(item_key(i))) for i in items)
    return ProgressSummary(
        items_total=len(items),
        items_done=sum(1 for i in items if _status(progress, item_key(i)) == "done"),
        items_skipped=sum(1 for i in items if _status(progress, item_key(i)) == "skipped"),
        planned_minutes=round(planned_s / 60),
        remaining_minutes=round(remaining_s / 60),
        realistic_total_minutes=sched.realistic_minutes(planned_s / 60, ratio),
        realistic_remaining_minutes=sched.realistic_minutes(remaining_s / 60, ratio),
    )


def minutes_done_on(progress: dict[str, ItemProgress], day: date, tz_offset_min: int) -> int:
    total = 0
    for p in progress.values():
        done = as_utc(p.done_at)
        if p.status != "skipped" and done is not None and local_date(done, tz_offset_min) == day:
            total += p.minutes_spent or 0
    return total


@dataclass(frozen=True)
class StoredPace:
    pace: SchedulePace
    anchor: date


def load_pace(conn: db.Connection, ukey: str, plan_id: str) -> StoredPace | None:
    r = conn.execute(
        "SELECT mode, target_date, hours_per_week, study_days, session_minutes, anchor_date"
        " FROM plan_schedules WHERE user_key=? AND plan_id=?",
        (ukey, plan_id),
    ).fetchone()
    if r is None:
        return None
    return _stored_from_row(r)


def _stored_from_row(r: db.Row) -> StoredPace:
    days = [int(d) for d in str(r["study_days"]).split(",") if d.strip()]
    pace = SchedulePace(
        mode=cast(PaceMode, r["mode"]),
        target_date=date.fromisoformat(r["target_date"]) if r["target_date"] else None,
        hours_per_week=None
        if r["hours_per_week"] is None
        else round(float(r["hours_per_week"]), 2),
        study_days=days,
        session_minutes=int(r["session_minutes"]),
    )
    return StoredPace(pace=pace, anchor=date.fromisoformat(str(r["anchor_date"])))


def save_pace(
    conn: db.Connection, ukey: str, plan_id: str, pace: SchedulePace, anchor: date
) -> None:
    conn.execute(
        "INSERT INTO plan_schedules (user_key, plan_id, mode, target_date, hours_per_week,"
        " study_days, session_minutes, anchor_date, updated_at) VALUES (?,?,?,?,?,?,?,?,?)"
        " ON CONFLICT (user_key, plan_id) DO UPDATE SET mode=excluded.mode,"
        " target_date=excluded.target_date, hours_per_week=excluded.hours_per_week,"
        " study_days=excluded.study_days, session_minutes=excluded.session_minutes,"
        " anchor_date=excluded.anchor_date, updated_at=excluded.updated_at",
        (
            ukey,
            plan_id,
            pace.mode,
            None if pace.target_date is None else pace.target_date.isoformat(),
            pace.hours_per_week,
            ",".join(str(d) for d in pace.study_days),
            pace.session_minutes,
            anchor.isoformat(),
            db.utc_param(conn, datetime.now(UTC)),
        ),
    )
    conn.commit()


def _pure_pace(pace: SchedulePace) -> sched.Pace:
    return sched.Pace(
        mode=pace.mode,
        study_days=frozenset(pace.study_days),
        session_minutes=pace.session_minutes,
        target_date=pace.target_date,
        hours_per_week=pace.hours_per_week,
    )


def empty_schedule(today: date) -> ScheduleOut:
    return ScheduleOut(
        pace=None,
        today=today.isoformat(),
        days=[],
        daily_minutes=0,
        weekly_minutes=0,
        finish_date=None,
        feasible=True,
        warning=None,
        overdue_count=0,
    )


def compute_schedule(
    items: list[ResultItem],
    progress: dict[str, ItemProgress],
    stored: StoredPace,
    ratio: float,
    today: date,
    tz_offset_min: int,
) -> ScheduleOut:
    """Schedule todo items from `today`; flag items the pace (from its anchor) put before today."""
    pace = _pure_pace(stored.pace)
    by_key = {item_key(i): (idx, i) for idx, i in enumerate(items)}
    todo = [i for i in items if _status(progress, item_key(i)) == "todo"]
    remaining = {
        item_key(i): (
            remaining_seconds(i, progress.get(item_key(i))),
            sched.realistic_minutes(remaining_seconds(i, progress.get(item_key(i))) / 60, ratio),
        )
        for i in todo
    }
    used_today = minutes_done_on(progress, today, tz_offset_min)
    plan = sched.build_schedule(
        [sched.SchedItem(k, m) for k, (_s, m) in remaining.items()], pace, today, used_today
    )

    overdue: set[str] = set()
    if stored.anchor < today:
        baseline_items = [
            sched.SchedItem(item_key(i), sched.realistic_minutes(range_seconds(i) / 60, ratio))
            for i in items
            if _status(progress, item_key(i)) != "skipped"
        ]
        due: dict[str, date] = {}
        for d in sched.build_schedule(baseline_items, pace, stored.anchor).days:
            for p in d.parts:
                due[p.key] = d.day
        overdue = {k for k in remaining if k in due and due[k] < today}

    days: list[ScheduleDay] = []
    for d in plan.days:
        parts: list[SchedulePart] = []
        for p in d.parts:
            idx, it = by_key[p.key]
            rem_s, total_m = remaining[p.key]
            base = it.end_s - rem_s
            start_s = base + round(rem_s * p.offset / total_m)
            end_s = base + round(rem_s * (p.offset + p.minutes) / total_m)
            parts.append(
                SchedulePart(
                    item_key=p.key,
                    item_index=idx,
                    range_start_s=it.start_s,
                    range_end_s=it.end_s,
                    title=it.title,
                    channel=it.channel,
                    url=f"https://www.youtube.com/watch?v={it.video_id}&t={start_s}s",
                    start_s=start_s,
                    end_s=end_s,
                    minutes=p.minutes,
                    part=p.index,
                    parts=p.count,
                    overdue=p.key in overdue,
                )
            )
        days.append(
            ScheduleDay(date=d.day.isoformat(), minutes=sum(p.minutes for p in parts), parts=parts)
        )
    weekly = sched.weekly_minutes(pace) if pace.mode == "hours" else 0
    if pace.mode == "date" and plan.days:
        weekly = plan.daily_minutes * len(pace.study_days)
    return ScheduleOut(
        pace=stored.pace,
        today=today.isoformat(),
        days=days,
        daily_minutes=plan.daily_minutes,
        weekly_minutes=weekly,
        finish_date=None if plan.finish_date is None else plan.finish_date.isoformat(),
        feasible=plan.feasible,
        warning=plan.warning,
        overdue_count=len(overdue),
    )
