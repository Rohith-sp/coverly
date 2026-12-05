"""Study scheduler and time calibration. Pure functions: no I/O, DB or clock reads.

Rules:
- Items are scheduled in the order given (syllabus order) onto study days starting at `start`.
- An item longer than the preferred session length is first cut into `ceil(m / session)` near
  equal parts. Packing may cut a part again at a day boundary, but never leaves a piece shorter
  than `MIN_PART_MINUTES` (an item already shorter than that is never cut).
- A day never takes more than its allowance. `used_on_start` minutes already studied on
  `start` are taken off that day's allowance.
- Hours mode: allowance = weekly minutes / study days per week.
- Date mode: the smallest allowance (>= the even split of the work over the study days left)
  that finishes by the target date. If even `MAX_DAILY_MINUTES` cannot, the schedule is built at
  that cap and reports the earliest feasible finish date plus a warning. Nothing is dropped.
"""

import math
from collections import deque
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, tzinfo
from typing import Literal

MIN_PART_MINUTES = 10
MIN_DAILY_MINUTES = 2 * MIN_PART_MINUTES  # guarantees every piece fits on a fresh day
MAX_DAILY_MINUTES = 240  # date mode never asks for more than 4 h on a study day
MAX_HORIZON_DAYS = 5 * 366

DEFAULT_RATIO = 1.4
MIN_RATIO = 1.0
MAX_RATIO = 2.5
RATIO_ALPHA = 0.3  # weight of the newest sample in the moving average

PaceMode = Literal["date", "hours"]


@dataclass(frozen=True)
class SchedItem:
    key: str
    minutes: int  # realistic minutes still to study


@dataclass(frozen=True)
class Pace:
    mode: PaceMode
    study_days: frozenset[int]  # 0 = Monday ... 6 = Sunday
    session_minutes: int
    target_date: date | None = None
    hours_per_week: float | None = None


@dataclass(frozen=True)
class Part:
    key: str
    minutes: int
    offset: int  # realistic minutes of this item placed before this part
    index: int  # 1-based
    count: int


@dataclass(frozen=True)
class Day:
    day: date
    parts: tuple[Part, ...]


@dataclass(frozen=True)
class Schedule:
    days: tuple[Day, ...]
    daily_minutes: int
    finish_date: date | None
    feasible: bool
    warning: str | None


def update_ratio(ratio: float, actual_minutes: float, video_minutes: float) -> float:
    """Exponential moving average of actual / video minutes, clamped to [1.0, 2.5]."""
    if video_minutes <= 0 or actual_minutes <= 0:
        return clamp_ratio(ratio)
    sample = actual_minutes / video_minutes
    return clamp_ratio(ratio + RATIO_ALPHA * (sample - ratio))


def clamp_ratio(ratio: float) -> float:
    return round(min(MAX_RATIO, max(MIN_RATIO, ratio)), 4)


def realistic_minutes(video_minutes: float, ratio: float) -> int:
    """Realistic study minutes for `video_minutes` of video (at least 1 when there is any)."""
    if video_minutes <= 0:
        return 0
    return max(1, math.ceil(video_minutes * ratio - 1e-9))


def split_parts(minutes: int, session_minutes: int) -> list[int]:
    """Near-equal parts no longer than the session (sessions >= 20 keep parts >= 10 min)."""
    if minutes <= session_minutes or minutes < 2 * MIN_PART_MINUTES:
        return [minutes]
    count = min(math.ceil(minutes / session_minutes), minutes // MIN_PART_MINUTES)
    base, extra = divmod(minutes, count)
    return [base + (1 if i < extra else 0) for i in range(count)]


def _pack(
    items: list[SchedItem],
    pace: Pace,
    start: date,
    allowance: int,
    used_on_start: int,
) -> list[tuple[date, list[tuple[str, int, int]]]]:
    queue: deque[tuple[str, int, int]] = deque()
    for it in items:
        offset = 0
        for m in split_parts(it.minutes, pace.session_minutes):
            queue.append((it.key, m, offset))
            offset += m
    out: list[tuple[date, list[tuple[str, int, int]]]] = []
    day = start
    for _ in range(MAX_HORIZON_DAYS):
        if not queue:
            break
        if day.weekday() in pace.study_days:
            cap = allowance - (used_on_start if day == start else 0)
            pieces: list[tuple[str, int, int]] = []
            while queue and cap > 0:
                key, m, off = queue[0]
                if m <= cap:
                    pieces.append((key, m, off))
                    cap -= m
                    queue.popleft()
                    continue
                part = min(cap, m - MIN_PART_MINUTES)
                if part >= MIN_PART_MINUTES:
                    pieces.append((key, part, off))
                    queue[0] = (key, m - part, off + part)
                break
            if pieces:
                out.append((day, pieces))
        day += timedelta(days=1)
    return out


def _finish(packed: list[tuple[date, list[tuple[str, int, int]]]]) -> date | None:
    return packed[-1][0] if packed else None


def _study_days_between(pace: Pace, start: date, end: date) -> int:
    if end < start:
        return 0
    n = (end - start).days + 1
    full, rest = divmod(n, 7)
    count = full * len(pace.study_days)
    for i in range(rest):
        if (start + timedelta(days=full * 7 + i)).weekday() in pace.study_days:
            count += 1
    return count


def _to_days(packed: list[tuple[date, list[tuple[str, int, int]]]]) -> tuple[Day, ...]:
    totals: dict[str, int] = {}
    for _day, pieces in packed:
        for key, _m, _off in pieces:
            totals[key] = totals.get(key, 0) + 1
    seen: dict[str, int] = {}
    days: list[Day] = []
    for day, pieces in packed:
        parts: list[Part] = []
        for key, m, off in pieces:
            seen[key] = seen.get(key, 0) + 1
            parts.append(Part(key=key, minutes=m, offset=off, index=seen[key], count=totals[key]))
        days.append(Day(day=day, parts=tuple(parts)))
    return tuple(days)


def weekly_minutes(pace: Pace) -> int:
    """Weekly study minutes in hours mode (0 in date mode, where it depends on the work left)."""
    if pace.mode == "hours" and pace.hours_per_week is not None:
        return round(pace.hours_per_week * 60)
    return 0


def build_schedule(
    items: list[SchedItem],
    pace: Pace,
    start: date,
    used_on_start: int = 0,
) -> Schedule:
    """Assign `items` (in order) to dated study days from `start`. See the module docstring."""
    if not pace.study_days:
        raise ValueError("pace needs at least one study day")
    work = [it for it in items if it.minutes > 0]
    used = max(0, used_on_start)
    if pace.mode == "hours":
        allowance = max(MIN_DAILY_MINUTES, weekly_minutes(pace) // len(pace.study_days))
        packed = _pack(work, pace, start, allowance, used)
        return Schedule(_to_days(packed), allowance, _finish(packed), True, None)

    target = pace.target_date
    if target is None:
        raise ValueError("date mode needs a target date")
    total = sum(it.minutes for it in work)
    if total == 0:
        return Schedule((), 0, None, True, None)
    n_days = _study_days_between(pace, start, target)
    first = MIN_DAILY_MINUTES
    if n_days > 0:
        first = max(first, math.ceil((total + used) / n_days))
    for allowance in range(min(first, MAX_DAILY_MINUTES), MAX_DAILY_MINUTES + 1):
        packed = _pack(work, pace, start, allowance, used)
        end = _finish(packed)
        if end is not None and end <= target:
            return Schedule(_to_days(packed), allowance, end, True, None)
    packed = _pack(work, pace, start, MAX_DAILY_MINUTES, used)
    end = _finish(packed)
    warning = (
        f"{target.isoformat()} is too soon for the time left, even at "
        f"{MAX_DAILY_MINUTES // 60} h per study day. Earliest finish: "
        f"{end.isoformat() if end else 'unknown'}."
    )
    return Schedule(_to_days(packed), MAX_DAILY_MINUTES, end, False, warning)


# --- Clock placement: study window + busy intervals (calendar free/busy) ---------------------

DEFAULT_WINDOW_START = 18 * 60  # 18:00 local
DEFAULT_WINDOW_END = 22 * 60  # 22:00 local
MAX_CARRY_DAYS = 14

Interval = tuple[datetime, datetime]


@dataclass(frozen=True)
class StudyWindow:
    """Preferred local study window in minutes after midnight. `end <= start` crosses midnight."""

    start_minute: int = DEFAULT_WINDOW_START
    end_minute: int = DEFAULT_WINDOW_END

    @property
    def length(self) -> int:
        span = self.end_minute - self.start_minute
        return span if span > 0 else span + 24 * 60


@dataclass(frozen=True)
class Slot:
    key: str
    day: date  # local day the part was placed on
    start: datetime  # aware
    end: datetime


def window_bounds(day: date, window: StudyWindow, tz: tzinfo) -> Interval:
    """Aware start/end of `window` on local `day` (wall-clock arithmetic in `tz`)."""
    midnight = datetime.combine(day, time(0), tzinfo=tz)
    start = midnight + timedelta(minutes=window.start_minute)
    return start, start + timedelta(minutes=window.length)


def merge_intervals(busy: Sequence[Interval]) -> list[Interval]:
    """Sort and merge overlapping or touching busy intervals; drop empty ones."""
    out: list[Interval] = []
    for start, end in sorted((s, e) for s, e in busy if e > s):
        if out and start <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], end))
        else:
            out.append((start, end))
    return out


def first_fit(
    earliest: datetime, latest: datetime, duration: timedelta, busy: Sequence[Interval]
) -> datetime | None:
    """Earliest start in [earliest, latest] whose `duration` overlaps no merged busy interval."""
    t = earliest
    for b_start, b_end in busy:
        if b_end <= t:
            continue
        if t > latest:
            return None
        if b_start >= t + duration:
            return t
        t = max(t, b_end)
    return t if t <= latest else None


def _next_day(day: date, study_days: frozenset[int]) -> date:
    for i in range(1, 8):
        nxt = day + timedelta(days=i)
        if not study_days or nxt.weekday() in study_days:
            return nxt
    return day + timedelta(days=1)


def place_sessions(
    days: Sequence[Day],
    window: StudyWindow,
    tz: tzinfo,
    busy: Sequence[Interval] = (),
    study_days: frozenset[int] = frozenset(),
    not_before: datetime | None = None,
    max_carry_days: int = MAX_CARRY_DAYS,
) -> tuple[list[Slot], list[str]]:
    """Give every scheduled part a clock time inside the study window, skipping busy intervals.

    Parts keep their order and are never split. A part that does not fit in what is left of
    its day's free window moves, with every part after it, to the start of the next study day
    (before that day's own parts). A part longer than the whole window may start anywhere in
    the window and run past its end. Parts still unplaced `max_carry_days` after the last
    scheduled day are returned as unplaced keys. Nothing starts before `not_before`.
    """
    merged = merge_intervals(busy)
    by_day: dict[date, list[Part]] = {}
    for d in days:
        by_day.setdefault(d.day, []).extend(d.parts)
    if not by_day:
        return [], []
    dates = sorted(by_day)
    limit = dates[-1] + timedelta(days=max_carry_days)
    slots: list[Slot] = []
    carry: list[Part] = []
    day: date | None = dates[0]
    while day is not None:
        if day > limit:
            break
        todo = carry + by_day.get(day, [])
        carry = []
        w_start, w_end = window_bounds(day, window, tz)
        cursor = w_start if not_before is None else max(w_start, not_before)
        for i, part in enumerate(todo):
            dur = timedelta(minutes=part.minutes)
            if part.minutes <= window.length:
                latest = w_end - dur
            else:
                latest = w_end - timedelta(minutes=1)
            start = first_fit(cursor, latest, dur, merged)
            if start is None:
                carry = todo[i:]
                break
            slots.append(Slot(key=part.key, day=day, start=start, end=start + dur))
            cursor = start + dur
        later = [d for d in dates if d > day]
        candidates = later[:1]
        if carry:
            candidates.append(_next_day(day, study_days))
        day = min(candidates) if candidates else None
    return slots, [p.key for p in carry]


def in_quiet_hours(minute_of_day: int, quiet_start: int, quiet_end: int) -> bool:
    """True when `minute_of_day` falls in the quiet window (`start == end` disables it)."""
    if quiet_start == quiet_end:
        return False
    if quiet_start < quiet_end:
        return quiet_start <= minute_of_day < quiet_end
    return minute_of_day >= quiet_start or minute_of_day < quiet_end
