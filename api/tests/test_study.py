import json
from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

import db
from config import get_settings
from schemas import ResultItem, TopicRef
from tests.test_auth import _HS_SECRET, _auth_header, _hs_token

TODAY = datetime.now(UTC).date()


def _item(vid: str, start: int, end: int) -> ResultItem:
    return ResultItem(
        video_id=vid,
        title=f"Video {vid}",
        channel="Chan",
        thumbnail=f"https://i.ytimg.com/vi/{vid}/mqdefault.jpg",
        start_s=start,
        end_s=end,
        url=f"https://www.youtube.com/watch?v={vid}&t={start}s",
        topics=[TopicRef(topic_id="t1", name="T1", depth=1)],
        reason="r",
    )


ITEMS = [_item("vidA", 0, 600), _item("vidB", 60, 3060), _item("vidC", 0, 1200)]
KEYS = ["vidA_0_600", "vidB_60_3060", "vidC_0_1200"]


def _seed(conn: db.Connection, items: list[ResultItem], user_id: str | None = None) -> str:
    count = len(conn.execute("SELECT id FROM plans").fetchall())
    pid = f"plan{count}"
    conn.execute(
        "INSERT INTO plans (id, user_id, title, raw_input, level, language) VALUES (?,?,?,?,?,?)",
        (pid, user_id, "Plan", "x", "beginner", "en"),
    )
    _set_result(conn, pid, items)
    return pid


def _set_result(conn: db.Connection, pid: str, items: list[ResultItem]) -> None:
    conn.execute(
        "INSERT INTO results (plan_id, items_json, uncovered_json, total_minutes) VALUES (?,?,?,?)"
        " ON CONFLICT (plan_id) DO UPDATE SET items_json=excluded.items_json",
        (pid, json.dumps([i.model_dump() for i in items]), "[]", 10),
    )
    conn.commit()


def _put(client: TestClient, pid: str, key: str, **body: object) -> dict[str, object]:
    r = client.put(f"/plans/{pid}/progress/{key}", json=body)
    assert r.status_code == 200, r.text
    out: dict[str, object] = r.json()
    return out


def test_progress_done_skip_undo_and_summary(client: TestClient, conn: db.Connection) -> None:
    pid = _seed(conn, ITEMS)
    res = client.get(f"/plans/{pid}/result").json()
    assert res["progress"] == [] and res["calibration"]["ratio"] == 1.4
    assert res["summary"]["planned_minutes"] == 80 and res["summary"]["remaining_minutes"] == 80
    assert res["summary"]["realistic_total_minutes"] == 112

    saved = _put(client, pid, KEYS[0], status="done")
    assert saved["progress"]["minutes_spent"] == 10  # type: ignore[index]
    assert saved["calibration"] == {"ratio": 1.4, "samples": 0}  # one-tap Done: no calibration
    _put(client, pid, KEYS[1], status="skipped", note="already know this")
    res = client.get(f"/plans/{pid}/result").json()
    s = res["summary"]
    assert (s["items_done"], s["items_skipped"], s["remaining_minutes"]) == (1, 1, 20)
    by_key = {p["item_key"]: p for p in res["progress"]}
    assert by_key[KEYS[1]]["note"] == "already know this"

    undo = _put(client, pid, KEYS[1], status="todo")
    assert undo["progress"]["note"] == "already know this"  # type: ignore[index]
    assert undo["summary"]["remaining_minutes"] == 70  # type: ignore[index]
    part = _put(client, pid, KEYS[2], status="todo", position_s=600, note="")
    assert part["progress"]["position_s"] == 600 and part["progress"]["note"] is None  # type: ignore[index]
    assert part["summary"]["remaining_minutes"] == 60  # type: ignore[index]


def test_calibration_ema_once_per_done_and_reset(client: TestClient, conn: db.Connection) -> None:
    pid = _seed(conn, ITEMS)
    saved = _put(client, pid, KEYS[0], status="done", minutes_spent=20)  # sample 2.0
    assert saved["calibration"] == {"ratio": pytest.approx(1.58), "samples": 1}
    again = _put(client, pid, KEYS[0], status="done", minutes_spent=30)
    assert again["calibration"]["samples"] == 1  # type: ignore[index]
    noted = _put(client, pid, KEYS[0], status="done", note="tricky")
    assert noted["progress"]["minutes_spent"] == 30  # type: ignore[index]
    assert client.get("/me/calibration").json()["ratio"] == pytest.approx(1.58)
    plans = client.get("/plans").json()
    assert plans[0]["progress"]["items_done"] == 1
    assert client.delete("/me/calibration").json() == {"ratio": 1.4, "samples": 0}


def test_undo_done_reverts_calibration_unless_superseded(
    client: TestClient, conn: db.Connection
) -> None:
    pid = _seed(conn, ITEMS)
    _put(client, pid, KEYS[0], status="done", minutes_spent=20)
    undo = _put(client, pid, KEYS[0], status="todo")
    assert undo["calibration"] == {"ratio": 1.4, "samples": 0}
    # Re-Done then a later Done on another item: undoing the first leaves calibration alone.
    _put(client, pid, KEYS[0], status="done", minutes_spent=20)
    later = _put(client, pid, KEYS[2], status="done", minutes_spent=30)
    after_two = later["calibration"]
    assert after_two["samples"] == 2  # type: ignore[index]
    undo2 = _put(client, pid, KEYS[0], status="todo")
    assert undo2["calibration"] == after_two
    # Undoing the latest Done (no later change) reverts it; a one-tap Done never touches it.
    _put(client, pid, KEYS[1], status="done")
    assert _put(client, pid, KEYS[1], status="todo")["calibration"] == after_two


def test_progress_validation_and_orphans(client: TestClient, conn: db.Connection) -> None:
    pid = _seed(conn, ITEMS)
    assert (
        client.put(f"/plans/{pid}/progress/vidZ_0_10", json={"status": "done"}).status_code == 404
    )
    assert client.put(f"/plans/{pid}/progress/bad key", json={"status": "done"}).status_code in (
        404,
        422,
    )
    bad = client.put(f"/plans/{pid}/progress/{KEYS[0]}", json={"status": "later"})
    assert bad.status_code == 422
    assert client.put("/plans/nope/progress/vidA_0_600", json={"status": "done"}).status_code == 404
    _put(client, pid, KEYS[0], status="done")
    _put(client, pid, KEYS[1], status="done")
    # Re-run keeps vidA's range but changes vidB's: vidB progress is orphaned and ignored.
    _set_result(conn, pid, [ITEMS[0], _item("vidB", 60, 2000)])
    res = client.get(f"/plans/{pid}/result").json()
    assert [p["item_key"] for p in res["progress"]] == [KEYS[0]]
    assert res["summary"]["items_done"] == 1


def test_schedule_hours_pace_and_recompute(client: TestClient, conn: db.Connection) -> None:
    pid = _seed(conn, ITEMS)
    empty = client.get(f"/plans/{pid}/schedule").json()
    assert empty["pace"] is None and empty["days"] == []
    pace = {"mode": "hours", "hours_per_week": 7, "study_days": [0, 1, 2, 3, 4, 5, 6]}
    out = client.put(f"/plans/{pid}/schedule", params={"today": TODAY.isoformat()}, json=pace)
    assert out.status_code == 200, out.text
    sched = out.json()
    assert sched["daily_minutes"] == 60 and sched["feasible"]
    assert sched["days"][0]["date"] == TODAY.isoformat()
    parts = [p for d in sched["days"] for p in d["parts"]]
    assert next(p["item_key"] for p in parts) == KEYS[0]
    assert sum(p["minutes"] for p in parts) == 14 + 70 + 28  # ratio 1.4
    assert all(d["minutes"] <= 60 for d in sched["days"])
    b_parts = [p for p in parts if p["item_key"] == KEYS[1]]
    assert b_parts[0]["start_s"] == 60 and b_parts[-1]["end_s"] == 3060
    assert b_parts[0]["url"].endswith("&t=60s")

    _put(client, pid, KEYS[0], status="done")  # 10 min logged today
    after = client.get(f"/plans/{pid}/schedule", params={"today": TODAY.isoformat()}).json()
    first = after["days"][0]
    assert first["date"] == TODAY.isoformat() and first["minutes"] <= 50
    assert KEYS[0] not in {p["item_key"] for d in after["days"] for p in d["parts"]}


def test_schedule_date_pace_infeasible_and_validation(
    client: TestClient, conn: db.Connection
) -> None:
    pid = _seed(conn, ITEMS)
    target = TODAY + timedelta(days=1)
    pace = {"mode": "date", "target_date": target.isoformat(), "study_days": [TODAY.weekday()]}
    sched = client.put(
        f"/plans/{pid}/schedule", params={"today": TODAY.isoformat()}, json=pace
    ).json()
    # 112 realistic minutes fit in one study day under the 4 h cap
    assert sched["feasible"] and sched["finish_date"] == TODAY.isoformat()
    long_items = [_item(f"v{i}", 0, 7200) for i in range(4)]  # 4 x 120 min video
    pid2 = _seed(conn, long_items)
    sched = client.put(
        f"/plans/{pid2}/schedule", params={"today": TODAY.isoformat()}, json=pace
    ).json()
    assert not sched["feasible"] and sched["warning"]
    assert sched["finish_date"] > target.isoformat()
    bad = [
        {"mode": "date"},
        {"mode": "hours"},
        {"mode": "hours", "hours_per_week": 1, "study_days": [0, 1, 2, 3, 4]},
        {"mode": "hours", "hours_per_week": 5, "study_days": []},
        {"mode": "hours", "hours_per_week": 5, "study_days": [7]},
        {"mode": "hours", "hours_per_week": 5, "session_minutes": 5},
    ]
    for body in bad:
        assert client.put(f"/plans/{pid}/schedule", json=body).status_code == 422, body
    far = (TODAY + timedelta(days=5)).isoformat()
    assert client.get(f"/plans/{pid}/schedule", params={"today": far}).status_code == 422
    assert client.delete(f"/plans/{pid}/schedule").json() == {"ok": True}
    assert client.get(f"/plans/{pid}/schedule").json()["pace"] is None


def test_overdue_flagged_from_anchor(client: TestClient, conn: db.Connection) -> None:
    pid = _seed(conn, ITEMS)
    pace = {"mode": "hours", "hours_per_week": 7, "study_days": [0, 1, 2, 3, 4, 5, 6]}
    client.put(f"/plans/{pid}/schedule", json=pace)
    anchor = (TODAY - timedelta(days=10)).isoformat()
    conn.execute("UPDATE plan_schedules SET anchor_date=? WHERE plan_id=?", (anchor, pid))
    conn.commit()
    sched = client.get(f"/plans/{pid}/schedule", params={"today": TODAY.isoformat()}).json()
    assert sched["overdue_count"] == 3
    assert all(p["overdue"] for d in sched["days"] for p in d["parts"])


def test_today_across_plans_and_week(client: TestClient, conn: db.Connection) -> None:
    pid1 = _seed(conn, ITEMS)
    pid2 = _seed(conn, [_item("vidD", 0, 900)])
    _seed(conn, [_item("vidE", 0, 900)])  # no pace: not on Today
    pace = {"mode": "hours", "hours_per_week": 7, "study_days": [0, 1, 2, 3, 4, 5, 6]}
    for pid in (pid1, pid2):
        client.put(f"/plans/{pid}/schedule", params={"today": TODAY.isoformat()}, json=pace)
    _put(client, pid1, KEYS[0], status="done", minutes_spent=12)
    out = client.get("/today", params={"today": TODAY.isoformat(), "tz_offset": 0}).json()
    assert out["date"] == TODAY.isoformat()
    assert {e["plan_id"] for e in out["entries"]} == {pid1, pid2}
    assert out["week"]["target_minutes"] == 2 * 420
    assert out["week"]["done_minutes"] == 12
    assert date.fromisoformat(out["week"]["week_start"]).weekday() == 0


def test_progress_is_per_user(
    client: TestClient, conn: db.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SUPABASE_JWT_SECRET", _HS_SECRET)
    get_settings.cache_clear()
    a, b = _auth_header(_hs_token("user-a")), _auth_header(_hs_token("user-b"))
    pid = _seed(conn, ITEMS, user_id="user-a")
    r = client.put(f"/plans/{pid}/progress/{KEYS[0]}", json={"status": "done"}, headers=a)
    assert r.status_code == 200
    assert (
        client.put(
            f"/plans/{pid}/progress/{KEYS[0]}", json={"status": "done"}, headers=b
        ).status_code
        == 403
    )
    assert client.get(f"/plans/{pid}/schedule", headers=b).status_code == 403
    assert client.get("/today", headers=b).json()["entries"] == []
    assert client.get("/me/calibration", headers=b).json()["samples"] == 0
    assert (
        client.put(f"/plans/{pid}/progress/{KEYS[0]}", json={"status": "done"}).status_code == 401
    )


def test_partial_part_logs_minutes_then_done_totals(
    client: TestClient, conn: db.Connection
) -> None:
    pid = _seed(conn, ITEMS)
    part = _put(client, pid, KEYS[1], status="todo", position_s=1500, minutes_spent=35)
    assert part["progress"]["minutes_spent"] == 35  # type: ignore[index]
    assert part["progress"]["done_at"] is not None  # type: ignore[index]
    out = client.get("/today", params={"today": TODAY.isoformat()}).json()
    assert out["week"]["done_minutes"] == 35
    done = _put(client, pid, KEYS[1], status="done")
    assert done["progress"]["minutes_spent"] == 35 + 25  # type: ignore[index]
    undo = _put(client, pid, KEYS[1], status="todo")
    assert undo["progress"]["minutes_spent"] is None and undo["progress"]["done_at"] is None  # type: ignore[index]
