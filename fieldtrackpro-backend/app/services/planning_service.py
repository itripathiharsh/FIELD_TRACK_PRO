"""
Target planning hierarchy (release 3.5): Admin -> Team Leader -> FOS -> Outlet.

  Level 1  company target            set by the ADMIN; stored on its own (never computed from lower levels)
  Level 2  Team Leader targets       the ADMIN assigns part of the company target to each Team Leader
  Level 3  FOS targets (monthly_goals, week 0)   each Team Leader splits his target among his FOS
           (an FOS without a Team Leader is assigned directly by the ADMIN, from the company target)
  Level 4  outlet targets (monthly_targets)      the FOS splits his own target among his outlets - his job alone;
           "still to plan" = FOS target not yet allocated to outlets

Allocation flow, from the existing Team Leader configuration (checkbox + "Reports to"; nothing new):
  Case A  no active Team Leader      the admin sets the company target (and assigns FOS directly)
  Case B  exactly one Team Leader    the admin assigns the target straight to that Team Leader; no separate company
                                     step - that Team Leader target IS the company budget (not stored twice)
  Case C  several Team Leaders       the admin sets the company budget and splits it among the Team Leaders
FOS who report to someone who is not an active Team Leader are treated as assigned directly by the admin.

Caps (each of sales / current collection / old outstanding separately; a revision that would break them is refused):
  sum(Team Leader targets) + sum(direct FOS targets)  <= company target
  sum(FOS targets of a team)                          <= that Team Leader's target
  sum(outlet targets of an FOS)                       <= that FOS's target
  sum(weekly goals of an FOS)                         <= his month target
and no level can be lowered below what is already allocated beneath it.

Past months can be revised by an ADMIN only; a month closed in Monthly Snapshots is locked for everyone.
Every change is written to monthly_target_audit (who, when, before / after).
Actual sales / collections always come from Tally (target_service._achievements) and never from these numbers.
"""
from __future__ import annotations

import uuid
from collections import defaultdict
from decimal import Decimal
from typing import Any, Optional

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.exceptions.custom import BaseAPIException
from app.models.employee import Employee
from app.models.invoice import Invoice, InvoiceSource
from app.models.monthly_goal import MonthlyGoal
from app.models.monthly_target import MonthlyTarget, MonthlyTargetAudit
from app.models.payment import Payment
from app.models.planning_target import CompanyTarget, TeamLeaderTarget
from app.models.user import Role, User
from app.services import payment_tally

ZERO = Decimal("0.00")
FIELDS = ("sales_target", "current_collection_target", "old_outstanding_collection_target")
GOAL_OF = {"sales_target": "sales_goal", "current_collection_target": "current_collection_goal",
           "old_outstanding_collection_target": "old_outstanding_collection_goal"}
LABEL = {"sales_target": "sales", "current_collection_target": "current collection",
         "old_outstanding_collection_target": "old outstanding collection"}


def _q(v) -> Decimal:
    return Decimal(str(v or 0)).quantize(Decimal("0.01"))


def _money(v: Decimal) -> str:
    """Indian grouping: ₹1,50,00,000.00"""
    whole, frac = f"{_q(v):.2f}".split(".")
    neg = whole.startswith("-")
    whole = whole.lstrip("-")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        whole = ",".join(([head] if head else []) + groups + [tail])
    return f"{'-' if neg else ''}₹{whole}.{frac}"


def is_past(year: int, month: int) -> bool:
    from app.services.report_filters import ist_now
    t = ist_now().date()
    return (year, month) < (t.year, t.month)


async def guard_period(session: AsyncSession, actor, year: int, month: int) -> None:
    """Closed months are locked for everyone; past months can be revised by an ADMIN only."""
    from app.services.target_service import _locked
    if await _locked(session, year, month):
        raise BaseAPIException(status_code=409, detail="This month is closed (finalized): its targets are locked.",
                               error_code="PERIOD_LOCKED")
    if is_past(year, month) and actor.kind != "ADMIN":
        raise BaseAPIException(status_code=409, detail="A past month can only be revised by an admin.",
                               error_code="PAST_MONTH")


def _amounts(row, goal: bool = False) -> dict[str, Decimal]:
    if row is None:
        return {f: ZERO for f in FIELDS}
    return {f: _q(getattr(row, GOAL_OF[f] if goal else f)) for f in FIELDS}


def _cap(new: dict, used: dict, cap: dict, what: str, above: str) -> None:
    for f in FIELDS:
        if new[f] + used[f] > cap[f]:
            raise BaseAPIException(
                status_code=422, error_code="EXCEEDS_ASSIGNED_TARGET",
                detail=(f"{what} {LABEL[f]} target would exceed the {above}: {_money(cap[f])} assigned, "
                        f"{_money(used[f])} already allocated, {_money(max(cap[f] - used[f], ZERO))} left."))


def _floor(new: dict, allocated: dict, what: str, below: str) -> None:
    for f in FIELDS:
        if new[f] < allocated[f]:
            raise BaseAPIException(
                status_code=422, error_code="BELOW_ALLOCATED",
                detail=(f"{what} {LABEL[f]} target cannot be lower than what is already allocated to {below} "
                        f"({_money(allocated[f])}). Reduce those allocations first."))


async def _audit(session, row_id, action: str, user: User, before: Optional[dict], after: dict) -> None:
    session.add(MonthlyTargetAudit(target_id=row_id, action=action, actor_id=user.id, before=before, after=after))


def _snap(d: dict) -> dict:
    return {k: str(v) for k, v in d.items()}


# ---------------------------------------------------------------------------
# Reads used by the caps
# ---------------------------------------------------------------------------

async def company_target(session, year, month) -> Optional[CompanyTarget]:
    return (await session.execute(select(CompanyTarget).where(
        CompanyTarget.period_year == year, CompanyTarget.period_month == month))).scalar_one_or_none()


async def tl_target(session, year, month, tl_id) -> Optional[TeamLeaderTarget]:
    return (await session.execute(select(TeamLeaderTarget).where(
        TeamLeaderTarget.period_year == year, TeamLeaderTarget.period_month == month,
        TeamLeaderTarget.team_leader_id == tl_id))).scalar_one_or_none()


async def _sum_goals(session, year, month, employee_ids: list, exclude: Optional[uuid.UUID] = None) -> dict:
    out = {f: ZERO for f in FIELDS}
    if not employee_ids:
        return out
    q = select(MonthlyGoal).where(MonthlyGoal.period_year == year, MonthlyGoal.period_month == month,
                                  MonthlyGoal.week == 0, MonthlyGoal.employee_id.in_(employee_ids))
    for g in (await session.execute(q)).scalars():
        if exclude and g.employee_id == exclude:
            continue
        for f in FIELDS:
            out[f] += _q(getattr(g, GOAL_OF[f]))
    return out


async def _team(session, tl_id) -> list[uuid.UUID]:
    """The Team Leader's field officers whose login is active - the same people the planning view lists, so a cap
    never counts a target the Team Leader cannot see (a deactivated officer's saved target is kept, not counted)."""
    return [i for (i,) in (await session.execute(
        select(Employee.id).join(User, User.id == Employee.user_id).where(
            Employee.reports_to_employee_id == tl_id, User.is_active.is_(True)))).all()]


async def _direct_fos(session) -> list[uuid.UUID]:
    """Field officers with no active Team Leader above them (assigned directly by the admin from the company target):
    "Reports to" empty, or pointing at someone who is not an active Team Leader."""
    from app.models.user import User as U
    leads = set(await active_team_leader_ids(session))
    return [i for i, r in (await session.execute(
        select(Employee.id, Employee.reports_to_employee_id).join(U, U.id == Employee.user_id).where(
            U.role == Role.EMPLOYEE, U.is_active.is_(True), Employee.is_team_leader.is_(False)))).all()
            if r is None or r not in leads]


async def active_team_leader_ids(session) -> list[uuid.UUID]:
    """Employees ticked as Team Leader whose login is active (the existing configuration)."""
    return [i for (i,) in (await session.execute(
        select(Employee.id).join(User, User.id == Employee.user_id).where(
            Employee.is_team_leader.is_(True), User.is_active.is_(True)).order_by(Employee.full_name))).all()]


def flow_of(n_leads: int) -> str:
    return "COMPANY" if n_leads == 0 else ("SINGLE_TEAM_LEADER" if n_leads == 1 else "MULTIPLE_TEAM_LEADERS")


async def _sum_tl_targets(session, year, month, exclude_tl: Optional[uuid.UUID] = None) -> dict:
    out = {f: ZERO for f in FIELDS}
    for t in (await session.execute(select(TeamLeaderTarget).where(
            TeamLeaderTarget.period_year == year, TeamLeaderTarget.period_month == month))).scalars():
        if exclude_tl and t.team_leader_id == exclude_tl:
            continue
        for f in FIELDS:
            out[f] += _q(getattr(t, f))
    return out


async def outlet_allocated(session, year, month, employee_id, exclude_target: Optional[uuid.UUID] = None) -> dict:
    out = {f: ZERO for f in FIELDS}
    for t in (await session.execute(select(MonthlyTarget).where(
            MonthlyTarget.period_year == year, MonthlyTarget.period_month == month,
            MonthlyTarget.employee_id == employee_id))).scalars():
        if exclude_target and t.id == exclude_target:
            continue
        for f in FIELDS:
            out[f] += _q(getattr(t, f))
    return out


# ---------------------------------------------------------------------------
# Caps called by target_service for FOS targets, weekly goals and outlet targets
# ---------------------------------------------------------------------------

async def check_fos_goal(session, actor, year: int, month: int, employee_id: uuid.UUID, week: int, new: dict) -> None:
    """new = amounts keyed by FIELDS. Month goal: <= Team Leader target (or company for a direct FOS) and >= what the
    FOS already allocated to outlets. Weekly goals: their sum <= the month goal."""
    emp = await session.get(Employee, employee_id)
    if week:
        month_goal = (await session.execute(select(MonthlyGoal).where(
            MonthlyGoal.period_year == year, MonthlyGoal.period_month == month,
            MonthlyGoal.employee_id == employee_id, MonthlyGoal.week == 0))).scalar_one_or_none()
        if month_goal is None:
            raise BaseAPIException(status_code=422, error_code="MONTH_TARGET_FIRST",
                                   detail="Set the FOS's monthly target before splitting it into weeks.")
        used = {f: ZERO for f in FIELDS}
        for g in (await session.execute(select(MonthlyGoal).where(
                MonthlyGoal.period_year == year, MonthlyGoal.period_month == month,
                MonthlyGoal.employee_id == employee_id, MonthlyGoal.week > 0, MonthlyGoal.week != week))).scalars():
            for f in FIELDS:
                used[f] += _q(getattr(g, GOAL_OF[f]))
        _cap(new, used, _amounts(month_goal, goal=True), "Weekly", "monthly target")
        return
    _floor(new, await outlet_allocated(session, year, month, employee_id), "The FOS's", "his outlets")
    tl_id = emp.reports_to_employee_id if emp else None
    if tl_id and tl_id not in set(await active_team_leader_ids(session)):
        tl_id = None                        # reports to someone who is not an active Team Leader: admin assigns
    if tl_id:
        tl = await tl_target(session, year, month, tl_id)
        if tl is None:
            if actor.kind != "ADMIN":
                raise BaseAPIException(status_code=422, error_code="NO_TEAM_TARGET",
                                       detail="No target has been assigned to you (Team Leader) for this month yet.")
            return
        used = await _sum_goals(session, year, month, await _team(session, tl_id), exclude=employee_id)
        _cap(new, used, _amounts(tl), "Team", "Team Leader's assigned target")
    else:
        ct = await company_target(session, year, month)
        if ct is not None:
            used = await _sum_tl_targets(session, year, month)
            direct = await _sum_goals(session, year, month, await _direct_fos(session), exclude=employee_id)
            _cap(new, {f: used[f] + direct[f] for f in FIELDS}, _amounts(ct), "Company", "company target")


async def check_outlet_target(session, year: int, month: int, employee_id: uuid.UUID, new: dict,
                              exclude_target: Optional[uuid.UUID]) -> None:
    goal = (await session.execute(select(MonthlyGoal).where(
        MonthlyGoal.period_year == year, MonthlyGoal.period_month == month,
        MonthlyGoal.employee_id == employee_id, MonthlyGoal.week == 0))).scalar_one_or_none()
    if goal is None:
        raise BaseAPIException(status_code=422, error_code="NO_FOS_TARGET",
                               detail="No monthly target has been assigned to this FOS yet, so there is nothing to split into outlets.")
    used = await outlet_allocated(session, year, month, employee_id, exclude_target)
    _cap(new, used, _amounts(goal, goal=True), "Outlet", "FOS's assigned monthly target")


# ---------------------------------------------------------------------------
# Admin: company and Team Leader targets
# ---------------------------------------------------------------------------

async def save_company_target(session, user: User, year: int, month: int, values: dict, notes: Optional[str]) -> CompanyTarget:
    from app.services.target_service import actor_for, month_bounds
    actor = await actor_for(session, user)
    if actor.kind != "ADMIN":
        raise BaseAPIException(status_code=403, detail="Only an admin sets the company target.", error_code="FORBIDDEN")
    month_bounds(year, month)
    await guard_period(session, actor, year, month)
    new = {f: _q(values.get(f)) for f in FIELDS}
    tls = await _sum_tl_targets(session, year, month)
    direct = await _sum_goals(session, year, month, await _direct_fos(session))
    _floor(new, {f: tls[f] + direct[f] for f in FIELDS}, "The company", "Team Leaders and direct FOS")
    row = await company_target(session, year, month)
    before = _snap(_amounts(row)) if row else None
    if row is None:
        row = CompanyTarget(period_year=year, period_month=month, created_by=user.id)
        session.add(row)
    for f in FIELDS:
        setattr(row, f, new[f])
    row.notes = (notes or "").strip() or None
    row.updated_by = user.id
    await session.flush()
    await _audit(session, row.id, "COMPANY_UPDATE" if before else "COMPANY_CREATE", user, before,
                 {"period": f"{year}-{month:02d}", **_snap(new)})
    return row


async def save_tl_target(session, user: User, year: int, month: int, tl_id: uuid.UUID, values: dict,
                         notes: Optional[str]) -> TeamLeaderTarget:
    from app.services.target_service import actor_for, month_bounds
    actor = await actor_for(session, user)
    if actor.kind != "ADMIN":
        raise BaseAPIException(status_code=403, detail="Only an admin assigns Team Leader targets.", error_code="FORBIDDEN")
    month_bounds(year, month)
    await guard_period(session, actor, year, month)
    tl = await session.get(Employee, tl_id)
    if tl is None or not tl.is_team_leader:
        raise BaseAPIException(status_code=422, detail="That employee is not a Team Leader.", error_code="NOT_TEAM_LEADER")
    leads = await active_team_leader_ids(session)
    if tl_id not in leads:
        raise BaseAPIException(status_code=422, detail="That Team Leader's login is not active.", error_code="NOT_TEAM_LEADER")
    ct = await company_target(session, year, month)
    new = {f: _q(values.get(f)) for f in FIELDS}
    if ct is None:
        # Case B: the only Team Leader gets the target directly - it is the company budget, no separate step.
        if len(leads) != 1:
            raise BaseAPIException(status_code=422, error_code="COMPANY_TARGET_FIRST",
                                   detail="There are several Team Leaders: set the company target (the overall budget) "
                                          "for this month first, then split it among them.")
    else:
        others = await _sum_tl_targets(session, year, month, exclude_tl=tl_id)
        direct = await _sum_goals(session, year, month, await _direct_fos(session))
        _cap(new, {f: others[f] + direct[f] for f in FIELDS}, _amounts(ct), "Team Leader", "company target")
    _floor(new, await _sum_goals(session, year, month, await _team(session, tl_id)), "The Team Leader's", "his FOS")
    row = await tl_target(session, year, month, tl_id)
    before = _snap(_amounts(row)) if row else None
    if row is None:
        row = TeamLeaderTarget(period_year=year, period_month=month, team_leader_id=tl_id, created_by=user.id)
        session.add(row)
    for f in FIELDS:
        setattr(row, f, new[f])
    row.notes = (notes or "").strip() or None
    row.updated_by = user.id
    await session.flush()
    await _audit(session, row.id, "TL_TARGET_UPDATE" if before else "TL_TARGET_CREATE", user, before,
                 {"period": f"{year}-{month:02d}", "team_leader_id": str(tl_id), **_snap(new)})
    return row


# ---------------------------------------------------------------------------
# The hierarchy view (one call, role-aware)
# ---------------------------------------------------------------------------

def _pct(a: Decimal, t: Decimal) -> Optional[float]:
    return round(float(a) / float(t) * 100, 1) if t and t > 0 else None


def _level(target: dict, allocated: Optional[dict], actual_sales: Decimal, actual_coll: Decimal, is_set: bool) -> dict:
    coll_t = target["current_collection_target"] + target["old_outstanding_collection_target"]
    out = {
        "set": is_set,
        "sales_target": str(target["sales_target"]),
        "current_collection_target": str(target["current_collection_target"]),
        "old_outstanding_collection_target": str(target["old_outstanding_collection_target"]),
        "collection_target": str(coll_t),
        "sales_achieved": str(_q(actual_sales)), "collection_achieved": str(_q(actual_coll)),
        "sales_pct": _pct(actual_sales, target["sales_target"]), "collection_pct": _pct(actual_coll, coll_t),
        "sales_remaining": str(max(target["sales_target"] - _q(actual_sales), ZERO)),
        "collection_remaining": str(max(coll_t - _q(actual_coll), ZERO)),
    }
    if allocated is not None:
        out["allocated"] = {f: str(allocated[f]) for f in FIELDS}
        out["unallocated"] = {f: str(max(target[f] - allocated[f], ZERO)) for f in FIELDS}
    return out


async def company_actuals(session, year: int, month: int) -> tuple[Decimal, Decimal]:
    """Every outlet's Tally sales / money collected in the month (active brands), whether or not it has a target."""
    from types import SimpleNamespace
    from app.services.target_service import _achievements, month_bounds
    start, end = month_bounds(year, month)
    cids = {c for (c,) in (await session.execute(select(Invoice.customer_id).where(
        Invoice.source == InvoiceSource.TALLY, Invoice.invoice_date >= start, Invoice.invoice_date <= end).distinct())).all()}
    cids |= {c for (c,) in (await session.execute(select(Payment.customer_id).where(
        Payment.payment_date >= start, Payment.payment_date <= end, payment_tally.collected_clause()).distinct())).all()}
    pseudo = [SimpleNamespace(id=c, customer_id=c, brand_id=None) for c in cids]
    ach = await _achievements(session, pseudo, year, month)
    return sum((a.sales for a in ach.values()), ZERO), sum((a.collection for a in ach.values()), ZERO)


async def get_plan(session, user: User, year: int, month: int) -> dict[str, Any]:
    from app.services.target_service import actor_for, list_goals, month_bounds, _locked
    month_bounds(year, month)
    actor = await actor_for(session, user)
    goals = await list_goals(session, user, year, month)          # FOS rows the viewer may see (achievement, plan)
    names = dict((await session.execute(select(Employee.id, Employee.full_name))).all())
    leads = {e.id: e for e in (await session.execute(select(Employee).where(Employee.is_team_leader.is_(True)))).scalars()}
    reports = dict((await session.execute(select(Employee.id, Employee.reports_to_employee_id))).all())
    active_leads = await active_team_leader_ids(session)
    flow = flow_of(len(active_leads))
    issues: list[dict] = []               # saved records that need reconciliation (reported, never changed here)

    def fos_row(r: dict) -> dict:
        m, p = r["month"], r["planned"]
        over = [lbl for lbl, planned, goal in (
            ("sales", p["sales"], m["sales_goal"]), ("current collection", p["current_collection"], m["current_collection_goal"]),
            ("old outstanding", p["old_outstanding_collection"], m["old_outstanding_collection_goal"]))
            if Decimal(planned) > Decimal(goal)]
        flags = []
        if over:
            flags.append({"code": "OUTLETS_EXCEED_TARGET",
                          "message": f"Outlet targets exceed the FOS target ({', '.join(over)}) - saved before the caps."
                          if m["set"] else "Outlet targets exist but no FOS target is assigned."})
        return {"flags": flags,
            "employee_id": r["employee_id"], "employee_name": r["employee_name"],
            "can_assign": r["can_edit"],
            "target": {k: m[k] for k in ("set", "sales_goal", "current_collection_goal", "old_outstanding_collection_goal",
                                         "collection_goal")},
            "actual": {k: m[k] for k in ("sales_achieved", "collection_achieved", "current_collection_achieved",
                                         "old_outstanding_collection_achieved", "unallocated_collection")},
            "sales_pct": m["sales_pct"], "collection_pct": m["collection_pct"],
            "sales_remaining": m["sales_remaining"], "collection_remaining": m["collection_remaining"],
            "outlet_planning": {"planned_sales": r["planned"]["sales"], "planned_collection": r["planned"]["collection"],
                                "still_to_plan_sales": r["planned"]["sales_gap"],
                                "still_to_plan_collection": r["planned"]["collection_gap"],
                                # more planned than the target (saved before the caps) is not "complete"
                                "over_planned": bool(over),
                                "complete": m["set"] and not over and Decimal(r["planned"]["sales_gap"]) == 0
                                and Decimal(r["planned"]["collection_gap"]) == 0},
            "outlets_counted": r["outlets_counted"], "shared_outlets_not_counted": r["shared_outlets_not_counted"],
            "weeks": r["weeks"],
        }

    fos_rows = [fos_row(r) for r in goals["rows"] if uuid.UUID(r["employee_id"]) not in leads]
    by_tl: dict[Optional[uuid.UUID], list] = defaultdict(list)
    for r in fos_rows:
        mgr = reports.get(uuid.UUID(r["employee_id"]))
        by_tl[mgr if mgr in active_leads else None].append(r)      # not under an active Team Leader: admin assigns

    def sums(rows: list) -> tuple[dict, Decimal, Decimal]:
        alloc = {f: ZERO for f in FIELDS}
        s = c = ZERO
        for r in rows:
            if r["target"]["set"]:
                alloc["sales_target"] += Decimal(r["target"]["sales_goal"])
                alloc["current_collection_target"] += Decimal(r["target"]["current_collection_goal"])
                alloc["old_outstanding_collection_target"] += Decimal(r["target"]["old_outstanding_collection_goal"])
            s += Decimal(r["actual"]["sales_achieved"])
            c += Decimal(r["actual"]["collection_achieved"])
        return alloc, s, c

    teams = []
    visible_tls = list(active_leads) if actor.kind in ("ADMIN", "ACCOUNTANT") else (
        [actor.employee_id] if actor.kind == "TEAM_LEADER" else [])
    for tl_id in visible_tls:
        t = await tl_target(session, year, month, tl_id)
        rows = by_tl.get(tl_id, [])
        alloc, s, c = sums(rows)
        team_flags = []
        if t is None:
            for r in rows:
                if r["target"]["set"]:
                    r["flags"].append({"code": "TEAM_TARGET_MISSING", "message": (
                        f"FOS target saved while {names.get(tl_id)} has no Team Leader target for this month - "
                        "not part of any Team Leader allocation yet.")})
        else:
            over = [LABEL[f] for f in FIELDS if alloc[f] > _amounts(t)[f]]
            if over:
                team_flags.append({"code": "TEAM_OVER_ALLOCATED", "message": (
                    f"FOS targets exceed {names.get(tl_id)}'s Team Leader target ({', '.join(over)}).")})
        for r in rows:
            for fl in r["flags"]:
                issues.append({"level": "FOS", "employee_id": r["employee_id"], "name": r["employee_name"],
                               "team_leader": names.get(tl_id), **fl})
        for fl in team_flags:
            issues.append({"level": "TEAM_LEADER", "employee_id": str(tl_id), "name": names.get(tl_id), **fl})
        teams.append({"team_leader_id": str(tl_id), "team_leader_name": names.get(tl_id), "flags": team_flags,
                      **_level(_amounts(t), alloc, s, c, t is not None),
                      "fos": by_tl.get(tl_id, []),
                      "outlet_planning_complete": sum(1 for r in by_tl.get(tl_id, []) if r["outlet_planning"]["complete"]),
                      "fos_count": len(by_tl.get(tl_id, []))})
    teams.sort(key=lambda x: x["team_leader_name"] or "")

    out: dict[str, Any] = {"period": f"{year}-{month:02d}", "viewer": actor.kind, "locked": await _locked(session, year, month),
                           "past_month": is_past(year, month), "teams": teams, "flow": flow,
                           "team_leader_count": len(active_leads)}
    if actor.kind in ("ADMIN", "ACCOUNTANT"):
        ct = await company_target(session, year, month)
        tl_sum = await _sum_tl_targets(session, year, month)
        direct_rows = by_tl.get(None, [])
        for r in direct_rows:
            for fl in r["flags"]:
                issues.append({"level": "FOS", "employee_id": r["employee_id"], "name": r["employee_name"],
                               "team_leader": None, **fl})
        d_alloc, _, _ = sums(direct_rows)
        allocated = {f: tl_sum[f] + d_alloc[f] for f in FIELDS}
        cs, cc = await company_actuals(session, year, month)
        if ct is None and flow == "SINGLE_TEAM_LEADER":
            # Case B: no separate company target - the budget is what was assigned (shown, never stored twice).
            any_tl = bool(teams) and teams[0]["set"]
            out["company"] = _level(allocated, allocated, cs, cc, any_tl)
            out["company"]["source"] = "TEAM_LEADER"
        else:
            out["company"] = _level(_amounts(ct), allocated, cs, cc, ct is not None)
            out["company"]["source"] = "COMPANY"
            if ct is not None:
                over = [LABEL[f] for f in FIELDS if allocated[f] > _amounts(ct)[f]]
                if over:
                    issues.append({"level": "COMPANY", "employee_id": None, "name": "Company", "code": "COMPANY_OVER_ALLOCATED",
                                   "message": f"Team Leader and direct FOS targets exceed the company target ({', '.join(over)})."})
        out["company"]["can_edit"] = actor.kind == "ADMIN" and not out["locked"]
        out["direct_fos"] = direct_rows
        out["can_assign_team_leaders"] = actor.kind == "ADMIN" and not out["locked"]
    elif actor.kind == "FOS":
        out["me"] = fos_rows[0] if fos_rows else None
        out["can_plan_outlets"] = not out["locked"] and not out["past_month"]
    if actor.kind in ("ADMIN", "ACCOUNTANT", "TEAM_LEADER"):
        out["reconciliation"] = issues
    out["rules"] = {
        "COMPANY": "No Team Leader is configured: the admin sets the company target and assigns field officers directly.",
        "SINGLE_TEAM_LEADER": "One Team Leader is configured: the admin assigns the month's target straight to that Team Leader "
                              "(that is the company budget - not counted twice), who splits it among his field officers.",
        "MULTIPLE_TEAM_LEADERS": "Several Team Leaders are configured: the admin sets the company budget and splits it among them; "
                                 "together they cannot exceed it. Each Team Leader splits his own target among his field officers.",
    }[flow] + (" Each field officer splits his own target across his outlets ('still to plan' = not yet split). Actual sales "
               "and collections always come from Tally. Sales, current collection and old outstanding follow the same rules.")
    return out
