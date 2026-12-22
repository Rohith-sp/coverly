import json
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path
from pydantic import TypeAdapter

import db
import study
from auth import CurrentUser
from db import get_conn
from schemas import Coverage, ResultItem, ResultOut, UncoveredTopic

router = APIRouter()
PlanIdPath = Annotated[str, Path(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")]
_ITEMS = TypeAdapter(list[ResultItem])
_UNCOVERED = TypeAdapter(list[UncoveredTopic])


@router.get("/plans/{plan_id}/result")
def get_result(
    plan_id: PlanIdPath,
    conn: Annotated[db.Connection, Depends(get_conn)],
    user: CurrentUser,
) -> ResultOut:
    r = conn.execute(
        "SELECT p.id AS plan_exists, p.user_id, r.items_json, r.uncovered_json, r.total_minutes,"
        " r.warnings_json,"
        " (SELECT COUNT(*) FROM topics t WHERE t.plan_id = p.id) AS total_topics"
        " FROM plans p"
        " LEFT JOIN results r ON r.plan_id = p.id"
        " WHERE p.id = ?",
        (plan_id,),
    ).fetchone()
    if r is None:
        raise HTTPException(404, "Plan not found")
    if user is not None and r["user_id"] != user.user_id:
        raise HTTPException(403, "Not authorized for this plan")
    if r["items_json"] is None:
        raise HTTPException(404, "No result yet")
    total = int(r["total_topics"])
    uncovered = _UNCOVERED.validate_python(json.loads(r["uncovered_json"]))
    items = _ITEMS.validate_python(json.loads(r["items_json"]))
    ukey = study.user_key(user)
    progress = study.load_progress(conn, ukey, plan_id)
    current = {study.item_key(i) for i in items}
    progress = {k: v for k, v in progress.items() if k in current}  # orphans are ignored
    cal = study.load_calibration(conn, ukey)
    return ResultOut(
        items=items,
        uncovered=uncovered,
        total_minutes=r["total_minutes"],
        coverage=Coverage(covered=total - len(uncovered), total=total),
        progress=list(progress.values()),
        summary=study.summarize(items, progress, cal.ratio),
        calibration=cal,
        warnings=json.loads(r["warnings_json"]) if r["warnings_json"] else [],
    )
