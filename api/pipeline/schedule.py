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
from dataclasses import dataclass
from datetime import date, timedelta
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
