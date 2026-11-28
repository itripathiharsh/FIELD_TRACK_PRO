"""
Release 3.5: monthly / weekly goals per FOS - who may set them, achievement for the month and each week, planned vs
goal, and no double counting of shared outlets. Reuses the targets test world (Feb 2024, before the live year).
"""
from __future__ import annotations

from decimal import Decimal

import pytest
from sqlalchemy import delete

from app.database import AsyncSessionLocal
from app.models.monthly_goal import MonthlyGoal
from app.services.target_service import weeks_of
from tests.conftest import requires_db
from tests.test_release_3_5_targets import MONTH, body, present, tok, w  # noqa: F401  (fixture reuse)

D = Decimal


def goal(wd, emp, week=0, sales="0", cur="0", old="0"):
    return {"month": MONTH, "employee_id": str(wd[emp]), "week": week, "sales_goal": sales,
            "current_collection_goal": cur, "old_outstanding_collection_goal": old}


def test_weeks_cover_the_month_exactly():
    assert [(n, s.day, e.day) for n, s, e in weeks_of(2024, 2)] == [(1, 1, 7), (2, 8, 14), (3, 15, 21), (4, 22, 28), (5, 29, 29)]
    assert len(weeks_of(2026, 2)) == 4 and weeks_of(2026, 11)[-1][1:] == weeks_of(2026, 11)[-1][1:]


async def _cleanup(wd):
    async with AsyncSessionLocal() as s:
        await s.execute(delete(MonthlyGoal).where(MonthlyGoal.employee_id.in_([wd["f1"], wd["f2"], wd["f3"]])))
        await s.commit()


@requires_db
@pytest.mark.asyncio
async def test_who_may_set_goals(w, present):
    c = w["c"]
    try:
        # the Team Leader can only hand out what the admin assigned to him
        assert (await c.post("/api/v1/targets/goals", json={"goals": [goal(w, "f1", sales="1")]},
                             headers=tok(w["u_tl"]))).status_code == 422          # no team target yet
        lvl = {"month": MONTH, "sales_target": "1000000", "current_collection_target": "0",
               "old_outstanding_collection_target": "0"}
        assert (await c.put("/api/v1/targets/company", json=lvl, headers=tok(w["admin"]))).status_code == 200
        assert (await c.put(f"/api/v1/targets/team-leaders/{w['tl']}", json={**lvl, "sales_target": "900000"},
                            headers=tok(w["admin"]))).status_code == 200
        assert (await c.post("/api/v1/targets/goals", json={"goals": [goal(w, "f1", sales="1")]},
                             headers=tok(w["u1"]))).status_code == 403            # FOS never
        assert (await c.post("/api/v1/targets/goals", json={"goals": [goal(w, "f3", sales="1")]},
                             headers=tok(w["u_tl"]))).status_code == 403          # TL: not outside the team
        assert (await c.post("/api/v1/targets/goals", json={"goals": [goal(w, "f1", sales="900000")]},
                             headers=tok(w["u_tl"]))).status_code == 200          # TL: own team
        assert (await c.post("/api/v1/targets/goals", json={"goals": [goal(w, "f3", sales="5")]},
                             headers=tok(w["admin"]))).status_code == 200         # admin: anyone
        assert (await c.post("/api/v1/targets/goals", json={"goals": [goal(w, "f1", sales="5")]},
                             headers=tok(w["acct"]))).status_code == 403          # accountant reads only
        mine = (await c.get("/api/v1/targets/goals", params={"month": MONTH}, headers=tok(w["u1"]))).json()
        assert [r["employee_id"] for r in mine["rows"]] == [str(w["f1"])] and mine["rows"][0]["can_edit"] is False
        assert mine["rows"][0]["month"]["sales_goal"] == "900000.00"
    finally:
        await _cleanup(w)


@requires_db
@pytest.mark.asyncio
async def test_goal_achievement_month_weeks_plan_gap_and_shared_outlets(w):
    c, h = w["c"], tok(w["admin"])
    try:
        # FOS One owns Party A (assigned only to him). Party B is assigned to FOS One AND FOS Two: shared.
        r = await c.post("/api/v1/targets/goals", headers=h, json={"goals": [
            goal(w, "f1", 0, "800000", "300000", "200000"),
            goal(w, "f1", 1, "100000"), goal(w, "f1", 3, "300000"),
        ]})
        assert r.status_code == 200, r.text
        res = (await c.get("/api/v1/targets/goals", params={"month": MONTH, "employee_id": str(w["f1"])}, headers=h)).json()
        row = res["rows"][0]
        m = row["month"]
        assert m["collection_goal"] == "500000.00"                         # current + old
        assert m["sales_achieved"] == "400000.00"                          # Party A, Feb, active brand only
        assert m["sales_pct"] == 50.0 and m["sales_remaining"] == "400000.00"
        assert m["collection_achieved"] == "350000.00"
        assert m["old_outstanding_collection_achieved"] == "200000.00" and m["current_collection_achieved"] == "100000.00"
        assert row["shared_outlets_not_counted"] == 1, "Party B is shared and has no target: credited to nobody"
        weeks = {x["week"]: x for x in row["weeks"]}
        assert weeks[1]["sales_achieved"] == "250000.00" and weeks[1]["sales_goal"] == "100000.00"   # 5 Feb
        assert weeks[3]["sales_achieved"] == "150000.00" and weeks[3]["sales_goal"] == "300000.00"   # 20 Feb
        assert weeks[2]["set"] is False
        assert sum(D(x["sales_achieved"]) for x in row["weeks"]) == D(m["sales_achieved"]), "weeks add up to the month"
        # No outlet targets yet: the whole goal is still to be planned.
        assert row["planned"]["sales"] == "0.00" and row["planned"]["sales_gap"] == "800000.00"
        # A target on Party B for FOS One makes B his: now counted (once) and planned.
        await c.post("/api/v1/targets", json=body(w, "f1", "B", "300000"), headers=h)
        row = (await c.get("/api/v1/targets/goals", params={"month": MONTH, "employee_id": str(w["f1"])},
                           headers=h)).json()["rows"][0]
        assert row["shared_outlets_not_counted"] == 0 and row["month"]["sales_achieved"] == "440000.00"
        assert row["planned"]["sales"] == "300000.00" and row["planned"]["sales_gap"] == "500000.00"
        two = (await c.get("/api/v1/targets/goals", params={"month": MONTH, "employee_id": str(w["f2"])},
                           headers=h)).json()["rows"][0]
        assert two["month"]["sales_achieved"] == "0.00", "B now counts for FOS One only - never twice"
        summ = (await c.get("/api/v1/targets/summary", params={"month": MONTH, "employee_id": str(w["f1"])},
                            headers=h)).json()
        assert summ["goals"]["sales_goal"] == "800000.00" and summ["goals"]["sales_achieved"] == "440000.00"
    finally:
        await _cleanup(w)
