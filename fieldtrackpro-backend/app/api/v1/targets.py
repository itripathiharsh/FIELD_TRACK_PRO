"""
Monthly targets vs achievement (release 3.5, phases 5-6).

Planning hierarchy (services/planning_service.py): Admin -> Team Leader -> FOS -> Outlet.
  company target          ADMIN                              PUT /targets/company
  Team Leader targets     ADMIN                              PUT /targets/team-leaders/{id}
  FOS targets (goals)     the FOS's Team Leader (or ADMIN)   POST /targets/goals
  outlet targets          the FOS himself (ADMIN may revise) POST /targets, /targets/bulk
  role-based view                                            GET /targets/plan
Read: every signed-in role (each sees only what services/target_service.Actor allows). The ACCOUNTANT never writes.
"""
from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Annotated, Optional

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps.auth import CurrentUser, require_role
from app.database import get_async_session
from app.models.user import Role
from app.services import planning_service as plan
from app.services import target_service as svc

router = APIRouter(prefix="/targets", tags=["targets"])
DbSession = Annotated[AsyncSession, Depends(get_async_session)]
AnyRole = Depends(require_role(Role.ADMIN, Role.EMPLOYEE, Role.ACCOUNTANT))
AdminOnly = Depends(require_role(Role.ADMIN))
# Writes: ADMIN, or an EMPLOYEE the service authorises as Team Leader. The read-only ACCOUNTANT never writes.
Writers = Depends(require_role(Role.ADMIN, Role.EMPLOYEE))


class TargetIn(BaseModel):
    month: str = Field(..., description="YYYY-MM")
    employee_id: uuid.UUID
    customer_id: uuid.UUID
    brand: Optional[str] = Field(default=None, description="Brand-wise target (active brand); omit = all active brands")
    sales_target: Decimal = Field(default=Decimal("0"), ge=0)
    current_collection_target: Decimal = Field(default=Decimal("0"), ge=0)
    old_outstanding_collection_target: Decimal = Field(default=Decimal("0"), ge=0)
    notes: Optional[str] = Field(default=None, max_length=1000)


class TargetBulkIn(BaseModel):
    targets: list[TargetIn] = Field(..., max_length=2000)


@router.get("", dependencies=[AnyRole])
async def list_targets(user: CurrentUser, session: DbSession, month: str = Query(..., description="YYYY-MM"),
                       employee_id: Optional[uuid.UUID] = Query(default=None)):
    """Outlet-wise targets of the month with live achievement, remaining and %, plus totals and flags."""
    y, m = svc.parse_month(month)
    return await svc.list_targets(session, user, y, m, employee_id)


@router.get("/summary", dependencies=[AnyRole])
async def target_summary(user: CurrentUser, session: DbSession, month: str = Query(..., description="YYYY-MM"),
                         employee_id: Optional[uuid.UUID] = Query(default=None)):
    """Dashboard overview: FOS = own; Team Leader = team; Admin / Accountant = company (or one FOS)."""
    y, m = svc.parse_month(month)
    return await svc.summary(session, user, y, m, employee_id)


class GoalIn(BaseModel):
    month: str = Field(..., description="YYYY-MM")
    employee_id: uuid.UUID
    # Targets are monthly only. Kept so an older client sending week 0 still works; any other week is refused.
    week: int = Field(default=0, description="Always 0 - targets are set for the whole month only")
    sales_goal: Decimal = Field(default=Decimal("0"), ge=0)
    current_collection_goal: Decimal = Field(default=Decimal("0"), ge=0)
    old_outstanding_collection_goal: Decimal = Field(default=Decimal("0"), ge=0)
    notes: Optional[str] = Field(default=None, max_length=1000)


class GoalBulkIn(BaseModel):
    goals: list[GoalIn] = Field(..., max_length=500)


@router.get("/goals", dependencies=[AnyRole])
async def list_goals(user: CurrentUser, session: DbSession, month: str = Query(..., description="YYYY-MM"),
                     employee_id: Optional[uuid.UUID] = Query(default=None)):
    """Monthly goals per FOS with achievement, outlet-target plan and the gap to plan (targets are monthly only).
    FOS = own; Team Leader = team; Admin / Accountant = every FOS (or one)."""
    y, m = svc.parse_month(month)
    return await svc.list_goals(session, user, y, m, employee_id)


@router.post("/goals", dependencies=[Writers])
async def save_goals(body: GoalBulkIn, user: CurrentUser, session: DbSession):
    """Saves the monthly goals of one or more FOS in one transaction. ADMIN, or the FOS's Team Leader."""
    saved, rows = [], []
    # Caps are checked once everything is written, so moving an amount from one FOS to another in the same save never
    # fails half-way.
    for g in body.goals:
        y, m = svc.parse_month(g.month)
        row = await svc.save_goal(session, user, year=y, month=m, employee_id=g.employee_id, week=g.week,
                                  sales_goal=g.sales_goal, current_collection_goal=g.current_collection_goal,
                                  old_outstanding_collection_goal=g.old_outstanding_collection_goal, notes=g.notes,
                                  check_cap=False)
        saved.append(str(row.id))
        rows.append(row)
    actor = await svc.actor_for(session, user)
    for row in rows:
        await plan.check_fos_goal(session, actor, row.period_year, row.period_month, row.employee_id, {
            "sales_target": row.sales_goal, "current_collection_target": row.current_collection_goal,
            "old_outstanding_collection_target": row.old_outstanding_collection_goal})
    await session.commit()
    return {"saved": len(saved), "ids": saved}


@router.get("/suggest-outlets", dependencies=[AnyRole])
async def suggest_outlets(user: CurrentUser, session: DbSession, employee_id: uuid.UUID,
                          month: str = Query(..., description="YYYY-MM")):
    y, m = svc.parse_month(month)
    return await svc.suggest_outlets(session, user, employee_id, y, m)


async def _save(session, user, body: TargetIn, target_id=None, check_cap: bool = True):
    y, m = svc.parse_month(body.month)
    return await svc.save_target(
        session, user, year=y, month=m, employee_id=body.employee_id, customer_id=body.customer_id, brand=body.brand,
        sales_target=body.sales_target, current_collection_target=body.current_collection_target,
        old_outstanding_collection_target=body.old_outstanding_collection_target, notes=body.notes, target_id=target_id,
        check_cap=check_cap)


@router.post("", status_code=status.HTTP_201_CREATED, dependencies=[Writers])
async def create_or_update_target(body: TargetIn, user: CurrentUser, session: DbSession):
    """Creates the outlet's target for the month, or updates it when one exists (one target per outlet-month)."""
    t = await _save(session, user, body)
    await session.commit()
    return {"id": str(t.id)}


@router.post("/bulk", dependencies=[Writers])
async def save_targets_bulk(body: TargetBulkIn, user: CurrentUser, session: DbSession):
    """Saves a planning grid in one transaction: all rows or none. The FOS's outlet total is checked against his
    assigned target once the whole grid is written."""
    ids, plans = [], set()
    for row in body.targets:
        t = await _save(session, user, row, check_cap=False)
        ids.append(str(t.id))
        plans.add((t.period_year, t.period_month, t.employee_id))
    zero = {f: Decimal("0") for f in plan.FIELDS}
    for y, m, eid in plans:
        await plan.check_outlet_target(session, y, m, eid, zero, None)
    await session.commit()
    return {"saved": len(ids), "ids": ids}


# ---------------------------------------------------------------------------
# Planning hierarchy: company and Team Leader targets, role-based view
# ---------------------------------------------------------------------------
class LevelTargetIn(BaseModel):
    month: str = Field(..., description="YYYY-MM")
    sales_target: Decimal = Field(default=Decimal("0"), ge=0)
    current_collection_target: Decimal = Field(default=Decimal("0"), ge=0)
    old_outstanding_collection_target: Decimal = Field(default=Decimal("0"), ge=0)
    notes: Optional[str] = Field(default=None, max_length=1000)


def _vals(body: LevelTargetIn) -> dict:
    return {"sales_target": body.sales_target, "current_collection_target": body.current_collection_target,
            "old_outstanding_collection_target": body.old_outstanding_collection_target}


@router.get("/plan", dependencies=[AnyRole])
async def get_plan(user: CurrentUser, session: DbSession, month: str = Query(..., description="YYYY-MM")):
    """Role-based planning view. ADMIN / ACCOUNTANT: company target, every Team Leader with his FOS, direct FOS.
    Team Leader: his assigned target, unallocated part and his FOS. FOS: his own target, actuals and still-to-plan."""
    y, m = svc.parse_month(month)
    return await plan.get_plan(session, user, y, m)


@router.put("/company", dependencies=[AdminOnly])
async def save_company_target(body: LevelTargetIn, user: CurrentUser, session: DbSession):
    """The admin's company target for the month (stored on its own; never a sum of lower levels)."""
    y, m = svc.parse_month(body.month)
    row = await plan.save_company_target(session, user, y, m, _vals(body), body.notes)
    await session.commit()
    return {"id": str(row.id)}


@router.put("/team-leaders/{team_leader_id}", dependencies=[AdminOnly])
async def save_team_leader_target(team_leader_id: uuid.UUID, body: LevelTargetIn, user: CurrentUser,
                                  session: DbSession):
    """The part of the company target the admin assigns to one Team Leader."""
    y, m = svc.parse_month(body.month)
    row = await plan.save_tl_target(session, user, y, m, team_leader_id, _vals(body), body.notes)
    await session.commit()
    return {"id": str(row.id)}


@router.put("/{target_id}", dependencies=[Writers])
async def update_target(target_id: uuid.UUID, body: TargetIn, user: CurrentUser, session: DbSession):
    t = await _save(session, user, body, target_id)
    await session.commit()
    return {"id": str(t.id)}


@router.delete("/{target_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Writers])
async def delete_target(target_id: uuid.UUID, user: CurrentUser, session: DbSession):
    await svc.delete_target(session, user, target_id)
    await session.commit()


# ---------------------------------------------------------------------------
# Team Leaders (admin)
# ---------------------------------------------------------------------------
class TeamLeaderIn(BaseModel):
    is_team_leader: Optional[bool] = None
    reports_to_employee_id: Optional[uuid.UUID] = None
    clear_reports_to: bool = False


@router.patch("/team/{employee_id}", dependencies=[AdminOnly])
async def set_team(employee_id: uuid.UUID, body: TeamLeaderIn, session: DbSession):
    """Authorise an EMPLOYEE as Team Leader and/or set whom a FOS reports to."""
    from app.exceptions.custom import BaseAPIException
    from app.models.employee import Employee
    emp = await session.get(Employee, employee_id)
    if emp is None:
        raise BaseAPIException(status_code=404, detail="Employee not found", error_code="NOT_FOUND")
    if body.is_team_leader is not None:
        emp.is_team_leader = body.is_team_leader
    if body.clear_reports_to:
        emp.reports_to_employee_id = None
    elif body.reports_to_employee_id is not None:
        if body.reports_to_employee_id == emp.id:
            raise BaseAPIException(status_code=422, detail="An employee cannot report to themself", error_code="INVALID")
        lead = await session.get(Employee, body.reports_to_employee_id)
        if lead is None or not lead.is_team_leader:
            raise BaseAPIException(status_code=422, detail="The manager must be an authorised Team Leader",
                                   error_code="NOT_TEAM_LEADER")
        emp.reports_to_employee_id = lead.id
    await session.commit()
    return {"employee_id": str(emp.id), "is_team_leader": emp.is_team_leader,
            "reports_to_employee_id": str(emp.reports_to_employee_id) if emp.reports_to_employee_id else None}


@router.get("/team", dependencies=[AnyRole])
async def get_team(user: CurrentUser, session: DbSession):
    """Admin / Accountant: every Team Leader with their FOS. Team Leader: their own team. FOS: themself."""
    from sqlalchemy import select
    from app.models.employee import Employee
    actor = await svc.actor_for(session, user)
    rows = (await session.execute(select(Employee.id, Employee.full_name, Employee.employee_code, Employee.is_team_leader,
                                         Employee.reports_to_employee_id))).all()
    allowed = actor.readable_ids()
    return [{"employee_id": str(i), "full_name": n, "employee_code": c, "is_team_leader": tl,
             "reports_to_employee_id": str(r) if r else None}
            for i, n, c, tl, r in rows if allowed is None or i in allowed]
