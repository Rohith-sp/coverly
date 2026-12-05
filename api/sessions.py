"""Clock-timed study sessions: the shared source for calendar events and push reminders.

A session is one scheduled part (`pipeline/schedule.py`) placed at a local clock time inside the
user's study window, skipping calendar busy intervals. Sessions are materialized per user in
`study_sessions` for the next `HORIZON_DAYS` days. Their key (`plan_id:item_key:part/parts`)
is stable across reschedules, so a moved part updates its calendar event instead of adding one.
"""

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import db
import study
from pipeline import schedule as sched
from schemas import SessionOut, UserPrefs

HORIZON_DAYS = 14
REMIND_BEFORE = timedelta(minutes=15)
KEEP_PAST = timedelta(days=30)
DEBOUNCE = timedelta(seconds=5)


@dataclass(frozen=True)
class Session:
    key: str
    plan_id: str
    item_key: str
    plan_title: str
    title: str
    url: str
    topics: tuple[str, ...]
    part: int
    parts: int
    start_at: datetime
    end_at: datetime


def load_prefs(conn: db.Connection, ukey: str) -> UserPrefs:
    r = conn.execute(
        "SELECT timezone, window_start, window_end, quiet_start, quiet_end, max_push_per_day"
        " FROM user_prefs WHERE user_key=?",
        (ukey,),
    ).fetchone()
    if r is None:
        return UserPrefs()
    try:
        return UserPrefs.model_validate(dict(r))
    except ValueError:
        return UserPrefs()


def save_prefs(conn: db.Connection, ukey: str, prefs: UserPrefs, now: datetime) -> None:
    conn.execute(
        "INSERT INTO user_prefs (user_key, timezone, window_start, window_end, quiet_start,"
        " quiet_end, max_push_per_day, sync_due_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)"
        " ON CONFLICT (user_key) DO UPDATE SET timezone=excluded.timezone,"
        " window_start=excluded.window_start, window_end=excluded.window_end,"
        " quiet_start=excluded.quiet_start, quiet_end=excluded.quiet_end,"
        " max_push_per_day=excluded.max_push_per_day, sync_due_at=excluded.sync_due_at,"
        " updated_at=excluded.updated_at",
        (
            ukey,
            prefs.timezone,
            prefs.window_start,
            prefs.window_end,
            prefs.quiet_start,
            prefs.quiet_end,
            prefs.max_push_per_day,
            db.utc_param(conn, now + DEBOUNCE),
            db.utc_param(conn, now),
        ),
    )
    conn.commit()


def mark_due(conn: db.Connection, ukey: str, now: datetime, delay: timedelta = DEBOUNCE) -> None:
    """Debounced sync request: (re)set the user's due time to `now + delay`."""
    due = db.utc_param(conn, now + delay)
    conn.execute(
        "INSERT INTO user_prefs (user_key, sync_due_at, updated_at) VALUES (?,?,?)"
        " ON CONFLICT (user_key) DO UPDATE SET sync_due_at=excluded.sync_due_at",
        (ukey, due, db.utc_param(conn, now)),
    )
    conn.commit()


def claim_due(conn: db.Connection, ukey: str, now: datetime) -> bool:
    """Atomically take a due sync for `ukey` (safe across workers: only one UPDATE wins)."""
    cur = conn.execute(
        "UPDATE user_prefs SET sync_due_at=NULL"
        " WHERE user_key=? AND sync_due_at IS NOT NULL AND sync_due_at <= ?",
        (ukey, db.utc_param(conn, now)),
    )
    conn.commit()
    return cur.rowcount == 1


def due_users(conn: db.Connection, now: datetime) -> list[str]:
    rows = conn.execute(
        "SELECT user_key FROM user_prefs WHERE sync_due_at IS NOT NULL AND sync_due_at <= ?",
        (db.utc_param(conn, now),),
    ).fetchall()
    return [str(r["user_key"]) for r in rows]


def mark_stale_days(conn: db.Connection, now: datetime) -> None:
    """Queue a refresh for users whose sessions were built on an earlier local day."""
    rows = conn.execute(
        "SELECT user_key, timezone, sessions_day FROM user_prefs WHERE sync_due_at IS NULL"
    ).fetchall()
    for r in rows:
        try:
            today = now.astimezone(ZoneInfo(str(r["timezone"]))).date().isoformat()
        except (ValueError, KeyError):
            today = now.date().isoformat()
        if r["sessions_day"] is not None and r["sessions_day"] != today:
            mark_due(conn, str(r["user_key"]), now, timedelta(0))


def session_key(plan_id: str, item_key: str, part: int, parts: int) -> str:
    return f"{plan_id}:{item_key}:{part}/{parts}"


def desired_sessions(
    conn: db.Connection,
    ukey: str,
    prefs: UserPrefs,
    now: datetime,
    busy: list[sched.Interval],
) -> list[Session]:
    """Place every scheduled part of the user's paced plans in the next `HORIZON_DAYS` days."""
    tz = ZoneInfo(prefs.timezone)
    local_now = now.astimezone(tz)
    today = local_now.date()
    offset = local_now.utcoffset()
    tz_offset = 0 if offset is None else int(offset.total_seconds() // 60)
    sql = (
        "SELECT s.plan_id, p.title FROM plan_schedules s JOIN plans p ON p.id = s.plan_id"
        " JOIN results r ON r.plan_id = s.plan_id WHERE s.user_key=?"
    )
    params: tuple[str, ...] = (ukey,)
    if ukey:
        sql += " AND p.user_id=?"
        params = (ukey, ukey)
    rows = conn.execute(sql + " ORDER BY p.created_at", params).fetchall()
    ratio = study.load_calibration(conn, ukey).ratio
    horizon = today + timedelta(days=HORIZON_DAYS)
    by_day: dict[date, list[sched.Part]] = {}
    info: dict[str, tuple[str, str, str, str, str, tuple[str, ...], int, int]] = {}
    study_days: set[int] = set()
    for r in rows:
        plan_id = str(r["plan_id"])
        stored = study.load_pace(conn, ukey, plan_id)
        items = study.load_items(conn, plan_id)
        if stored is None or items is None:
            continue
        study_days.update(stored.pace.study_days)
        progress = study.load_progress(conn, ukey, plan_id)
        out = study.compute_schedule(items, progress, stored, ratio, today, tz_offset)
        for d in out.days:
            day = date.fromisoformat(d.date)
            if day >= horizon:
                break
            for p in d.parts:
                key = session_key(plan_id, p.item_key, p.part, p.parts)
                topics = tuple(t.name for t in items[p.item_index].topics)
                info[key] = (
                    plan_id,
                    p.item_key,
                    str(r["title"]),
                    p.title,
                    p.url,
                    topics,
                    p.part,
                    p.parts,
                )
                by_day.setdefault(day, []).append(
                    sched.Part(key=key, minutes=p.minutes, offset=0, index=p.part, count=p.parts)
                )
    days = [sched.Day(day=d, parts=tuple(ps)) for d, ps in sorted(by_day.items())]
    slots, _unplaced = sched.place_sessions(
        days,
        sched.StudyWindow(prefs.window_start, prefs.window_end),
        tz,
        busy,
        frozenset(study_days),
        not_before=now,
    )
    out_sessions: list[Session] = []
    for s in slots:
        plan_id, item_key, plan_title, title, url, topics, part, parts = info[s.key]
        out_sessions.append(
            Session(
                key=s.key,
                plan_id=plan_id,
                item_key=item_key,
                plan_title=plan_title,
                title=title,
                url=url,
                topics=topics,
                part=part,
                parts=parts,
                start_at=s.start.astimezone(UTC),
                end_at=s.end.astimezone(UTC),
            )
        )
    return out_sessions


def store_sessions(
    conn: db.Connection, ukey: str, desired: list[Session], now: datetime, tz_name: str
) -> None:
    """Upsert desired sessions; deactivate future ones no longer wanted (their calendar events
    are deleted by the next calendar sync); drop rows older than `KEEP_PAST`."""
    existing = {
        str(r["session_key"]): r
        for r in conn.execute(
            "SELECT session_key, start_at, end_at, remind_at, google_event_id FROM study_sessions"
            " WHERE user_key=?",
            (ukey,),
        ).fetchall()
    }
    wanted = {s.key for s in desired}
    rows: list[tuple[object, ...]] = []
    for s in desired:
        prior = existing.get(s.key)
        remind = s.start_at - REMIND_BEFORE
        if prior is not None and study.as_utc(prior["start_at"]) == s.start_at:
            kept = study.as_utc(prior["remind_at"])
            remind = kept if kept is not None else remind  # keeps a snooze
        rows.append(
            (
                ukey,
                s.key,
                s.plan_id,
                s.item_key,
                s.plan_title,
                s.title,
                s.url,
                json.dumps(list(s.topics)),
                s.part,
                s.parts,
                db.utc_param(conn, s.start_at),
                db.utc_param(conn, s.end_at),
                db.utc_param(conn, remind),
                db.utc_param(conn, now),
            )
        )
    conn.executemany(
        "INSERT INTO study_sessions (user_key, session_key, plan_id, item_key, plan_title, title,"
        " url, topics, part, parts, start_at, end_at, remind_at, active, updated_at)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,1,?)"
        " ON CONFLICT (user_key, session_key) DO UPDATE SET plan_title=excluded.plan_title,"
        " title=excluded.title, url=excluded.url, topics=excluded.topics,"
        " start_at=excluded.start_at, end_at=excluded.end_at, remind_at=excluded.remind_at,"
        " active=1, updated_at=excluded.updated_at",
        rows,
    )
    for key, r in existing.items():
        if key in wanted:
            continue
        end = study.as_utc(r["end_at"])
        if end is not None and end < now:
            continue  # past sessions stay as history
        if r["google_event_id"]:
            conn.execute(
                "UPDATE study_sessions SET active=0 WHERE user_key=? AND session_key=?",
                (ukey, key),
            )
        else:
            conn.execute(
                "DELETE FROM study_sessions WHERE user_key=? AND session_key=?", (ukey, key)
            )
    conn.execute(
        "DELETE FROM study_sessions WHERE user_key=? AND end_at < ? AND"
        " (active=1 OR google_event_id IS NULL)",
        (ukey, db.utc_param(conn, now - KEEP_PAST)),
    )
    conn.execute(
        "UPDATE user_prefs SET sessions_day=? WHERE user_key=?",
        (now.astimezone(ZoneInfo(tz_name)).date().isoformat(), ukey),
    )
    conn.commit()


def upcoming(conn: db.Connection, ukey: str, now: datetime, limit: int = 5) -> list[SessionOut]:
    rows = conn.execute(
        "SELECT session_key, plan_id, plan_title, title, url, start_at, end_at FROM study_sessions"
        " WHERE user_key=? AND active=1 AND end_at >= ? ORDER BY start_at LIMIT ?",
        (ukey, db.utc_param(conn, now), limit),
    ).fetchall()
    out: list[SessionOut] = []
    for r in rows:
        start, end = study.as_utc(r["start_at"]), study.as_utc(r["end_at"])
        if start is None or end is None:
            continue
        out.append(
            SessionOut(
                session_key=r["session_key"],
                plan_id=r["plan_id"],
                plan_title=r["plan_title"],
                title=r["title"],
                url=r["url"],
                start_at=start.isoformat(),
                end_at=end.isoformat(),
            )
        )
    return out


def event_body(row: db.Row, tz_name: str) -> dict[str, object]:
    """Google Calendar event JSON for one stored session row."""
    start, end = study.as_utc(row["start_at"]), study.as_utc(row["end_at"])
    assert start is not None and end is not None
    topics = [str(t) for t in json.loads(str(row["topics"]) or "[]")]
    lines = [f"Watch: {row['url']}"]
    if topics:
        lines.append("Topics: " + ", ".join(topics))
    if int(row["parts"]) > 1:
        lines.append(f"Part {row['part']} of {row['parts']}")
    lines.append(f"Plan: {row['plan_title']}")
    return {
        "summary": f"Study: {row['plan_title']} — {row['title']}",
        "description": "\n".join(lines),
        "start": {"dateTime": start.isoformat(), "timeZone": tz_name},
        "end": {"dateTime": end.isoformat(), "timeZone": tz_name},
        "source": {"title": "Coverly", "url": str(row["url"])},
        "extendedProperties": {"private": {"coverly_session": str(row["session_key"])}},
    }


def event_hash(body: dict[str, object]) -> str:
    return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()[:32]
