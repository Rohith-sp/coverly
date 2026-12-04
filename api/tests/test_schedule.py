from datetime import date, timedelta

import pytest

from pipeline.schedule import (
    MAX_DAILY_MINUTES,
    MIN_PART_MINUTES,
    Pace,
    SchedItem,
    build_schedule,
    clamp_ratio,
    realistic_minutes,
    split_parts,
    update_ratio,
)

MON = date(2026, 12, 7)  # a Monday
WEEKDAYS = frozenset({0, 1, 2, 3, 4})


def _hours(hours: float, days: frozenset[int] = WEEKDAYS, session: int = 45) -> Pace:
    return Pace(mode="hours", study_days=days, session_minutes=session, hours_per_week=hours)


def _date(target: date, days: frozenset[int] = WEEKDAYS, session: int = 45) -> Pace:
    return Pace(mode="date", study_days=days, session_minutes=session, target_date=target)


def _flat(items: list[SchedItem], pace: Pace, start: date = MON, used: int = 0) -> list[str]:
    out = build_schedule(items, pace, start, used)
    return [p.key for d in out.days for p in d.parts]


def test_ratio_ema_and_clamp() -> None:
    assert update_ratio(1.4, 30, 20) == pytest.approx(1.4 + 0.3 * (1.5 - 1.4))
    assert update_ratio(1.4, 1, 60) == 1.0
    assert update_ratio(2.4, 600, 60) == 2.5
    assert update_ratio(1.7, 0, 10) == 1.7
    assert clamp_ratio(9) == 2.5
    assert realistic_minutes(10, 1.4) == 14
    assert realistic_minutes(0, 1.4) == 0


def test_split_parts_respects_session_and_minimum() -> None:
    assert split_parts(40, 45) == [40]
    assert split_parts(100, 45) == [34, 33, 33]
    assert split_parts(21, 20) == [11, 10]
    assert all(p >= MIN_PART_MINUTES for m in range(20, 400) for p in split_parts(m, 20))


def test_hours_mode_keeps_order_daily_cap_and_study_days() -> None:
    items = [SchedItem(f"k{i}", m) for i, m in enumerate([30, 25, 40, 5, 60])]
    pace = _hours(5)  # 300 min / 5 days = 60 per day
    out = build_schedule(items, pace, MON)
    assert out.feasible and out.daily_minutes == 60
    assert all(sum(p.minutes for p in d.parts) <= 60 for d in out.days)
    assert all(d.day.weekday() < 5 for d in out.days)
    keys = [p.key for d in out.days for p in d.parts]
    assert sorted(set(keys), key=keys.index) == ["k0", "k1", "k2", "k3", "k4"]
    total = {k: 0 for k in keys}
    for d in out.days:
        for p in d.parts:
            total[p.key] += p.minutes
    assert total == {"k0": 30, "k1": 25, "k2": 40, "k3": 5, "k4": 60}


def test_parts_never_below_ten_minutes_unless_item_shorter() -> None:
    items = [SchedItem("a", 7), SchedItem("b", 55), SchedItem("c", 13), SchedItem("d", 90)]
    out = build_schedule(items, _hours(2, session=60), MON)  # 24 min per day
    for d in out.days:
        assert sum(p.minutes for p in d.parts) <= out.daily_minutes
        for p in d.parts:
            if p.key != "a":
                assert p.minutes >= MIN_PART_MINUTES
    d_parts = [p for d in out.days for p in d.parts if p.key == "d"]
    assert [p.index for p in d_parts] == list(range(1, len(d_parts) + 1))
    assert all(p.count == len(d_parts) for p in d_parts)
    assert next(p.offset for p in d_parts) == 0


def test_skips_non_study_days_and_uses_used_today() -> None:
    sat = MON + timedelta(days=5)
    out = build_schedule([SchedItem("a", 30)], _hours(5), sat)
    assert out.days[0].day == MON + timedelta(days=7)
    out = build_schedule([SchedItem("a", 30)], _hours(5), MON, used_on_start=50)
    assert [(d.day, d.parts[0].minutes) for d in out.days] == [(MON, 10), (MON + timedelta(1), 20)]
    out = build_schedule([SchedItem("a", 30)], _hours(5), MON, used_on_start=55)
    assert out.days[0].day == MON + timedelta(days=1)


def test_date_mode_fits_target_with_smallest_allowance() -> None:
    items = [SchedItem(f"k{i}", 30) for i in range(10)]  # 300 min
    target = MON + timedelta(days=4)  # 5 study days
    out = build_schedule(items, _date(target), MON)
    assert out.feasible and out.warning is None
    assert out.finish_date is not None and out.finish_date <= target
    assert out.daily_minutes == 60


def test_date_mode_infeasible_reports_earliest_finish() -> None:
    items = [SchedItem(f"k{i}", 120) for i in range(10)]  # 1200 min
    target = MON + timedelta(days=1)
    out = build_schedule(items, _date(target), MON)
    assert not out.feasible and out.warning is not None
    assert out.daily_minutes == MAX_DAILY_MINUTES
    assert out.finish_date == MON + timedelta(days=4)
    assert out.finish_date.isoformat() in out.warning
    assert sum(p.minutes for d in out.days for p in d.parts) == 1200  # nothing dropped


def test_date_mode_past_target_is_infeasible() -> None:
    out = build_schedule([SchedItem("a", 30)], _date(MON - timedelta(days=3)), MON)
    assert not out.feasible and out.finish_date == MON


def test_empty_and_deterministic() -> None:
    assert build_schedule([], _hours(5), MON).days == ()
    assert build_schedule([], _date(MON), MON).finish_date is None
    items = [SchedItem(f"k{i}", 17 + i * 7) for i in range(12)]
    assert _flat(items, _hours(3)) == _flat(items, _hours(3))


def test_requires_study_day() -> None:
    with pytest.raises(ValueError, match="study day"):
        build_schedule([SchedItem("a", 5)], _hours(5, days=frozenset()), MON)
