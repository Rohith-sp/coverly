from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from pipeline.schedule import (
    Day,
    Part,
    StudyWindow,
    in_quiet_hours,
    merge_intervals,
    place_sessions,
)

D1 = date(2026, 12, 7)  # Monday
D2 = D1 + timedelta(days=1)
W = StudyWindow()  # 18:00-22:00


def _p(key: str, minutes: int) -> Part:
    return Part(key=key, minutes=minutes, offset=0, index=1, count=1)


def _at(day: date, h: int, m: int = 0, tz: ZoneInfo | None = None) -> datetime:
    return datetime(day.year, day.month, day.day, h, m, tzinfo=tz or UTC)


def test_parts_fill_window_in_order() -> None:
    slots, unplaced = place_sessions([Day(D1, (_p("a", 30), _p("b", 45)))], W, UTC)
    assert unplaced == []
    assert [(s.key, s.start, s.end) for s in slots] == [
        ("a", _at(D1, 18), _at(D1, 18, 30)),
        ("b", _at(D1, 18, 30), _at(D1, 19, 15)),
    ]


def test_busy_intervals_are_skipped_and_small_gaps_used() -> None:
    busy = [(_at(D1, 18, 10), _at(D1, 19)), (_at(D1, 19, 30), _at(D1, 20))]
    slots, _ = place_sessions(
        [Day(D1, (_p("small", 10), _p("big", 30), _p("next", 30)))], W, UTC, busy
    )
    assert [(s.key, s.start) for s in slots] == [
        ("small", _at(D1, 18)),
        ("big", _at(D1, 19)),
        ("next", _at(D1, 20)),
    ]


def test_overflow_carries_to_next_study_day_before_its_own_parts() -> None:
    busy = [(_at(D1, 18), _at(D1, 21, 30))]
    slots, unplaced = place_sessions(
        [Day(D1, (_p("a", 20), _p("b", 40))), Day(D2, (_p("c", 30),))],
        W,
        UTC,
        busy,
        frozenset(range(7)),
    )
    assert unplaced == []
    assert [(s.key, s.day, s.start) for s in slots] == [
        ("a", D1, _at(D1, 21, 30)),
        ("b", D2, _at(D2, 18)),
        ("c", D2, _at(D2, 18, 40)),
    ]


def test_carry_skips_non_study_days() -> None:
    busy = [(_at(D1, 18), _at(D1, 22))]
    slots, _ = place_sessions(
        [Day(D1, (_p("a", 20),))], W, UTC, busy, frozenset({D1.weekday(), (D1.weekday() + 3) % 7})
    )
    assert slots[0].day == D1 + timedelta(days=3)


def test_not_before_and_unplaced_after_carry_limit() -> None:
    slots, _ = place_sessions([Day(D1, (_p("a", 20),))], W, UTC, not_before=_at(D1, 19, 5))
    assert slots[0].start == _at(D1, 19, 5)
    always_busy = [(_at(D1, 0), _at(D1 + timedelta(days=30), 0))]
    slots, unplaced = place_sessions(
        [Day(D1, (_p("a", 20),))], W, UTC, always_busy, frozenset(range(7)), max_carry_days=3
    )
    assert slots == [] and unplaced == ["a"]


def test_window_crossing_midnight_and_oversize_part() -> None:
    night = StudyWindow(22 * 60, 60)  # 22:00-01:00
    slots, _ = place_sessions([Day(D1, (_p("a", 150), _p("b", 20)))], night, UTC)
    assert slots[0].start == _at(D1, 22) and slots[0].end == _at(D2, 0, 30)
    assert slots[1].start == _at(D2, 0, 30)
    oversize, _ = place_sessions([Day(D1, (_p("long", 300),))], W, UTC)
    assert oversize[0].start == _at(D1, 18) and oversize[0].end == _at(D1, 23)


def test_local_time_zone_window() -> None:
    tz = ZoneInfo("Asia/Kolkata")
    slots, _ = place_sessions([Day(D1, (_p("a", 30),))], W, tz)
    assert slots[0].start == _at(D1, 18, tz=tz)
    assert slots[0].start.astimezone(UTC) == _at(D1, 12, 30)


def test_merge_intervals_and_quiet_hours() -> None:
    a, b, c = _at(D1, 9), _at(D1, 10), _at(D1, 11)
    assert merge_intervals([(b, c), (a, b), (c, c)]) == [(a, c)]
    assert in_quiet_hours(23 * 60 + 30, 23 * 60, 8 * 60)
    assert in_quiet_hours(7 * 60, 23 * 60, 8 * 60)
    assert not in_quiet_hours(8 * 60, 23 * 60, 8 * 60)
    assert in_quiet_hours(13 * 60, 12 * 60, 14 * 60)
    assert not in_quiet_hours(13 * 60, 0, 0)
