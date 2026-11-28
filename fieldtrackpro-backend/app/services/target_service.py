"""
Monthly targets vs achievement (release 3.5, phases 5-6) - ONE calculation for the Monthly Planning grid, the
FOS / team / company dashboard cards and charts, and the exports.

Who may do what
  ADMIN / SUPER_ADMIN     read and write every target
  ACCOUNTANT              read every target
  Team Leader             an EMPLOYEE with employees.is_team_leader: reads and writes the targets of the FOS who
                          report to them (employees.reports_to_employee_id), reads their own
  FOS (EMPLOYEE)          reads their own targets only; never writes

Achievement (never stored; recomputed from the Tally-synchronised data on every read)
  Sales       live Tally invoices of the outlet dated in the month (IST calendar month), in the active-brand scope
              (and of the target's brand when the target is brand-wise).
  Collection  money received from the outlet in the month, each rupee once: receipts posted in Tally + verified
              field collections not yet in Tally (payment_tally.collected_clause). Thousands of Tally receipts count,
              not only the few collections logged in the app.
    current   the part of those receipts that settles invoices dated IN the month
    old       the part that settles invoices dated BEFORE the month (old outstanding)
    unallocated  receipts Tally records without a bill reference (on account): counted in the total collection,
              never guessed into "current" or "old", and flagged.

Attribution rule (no double counting)
  * A target belongs to ONE FOS (its owner) for ONE outlet and month (unique index). The outlet's sales and
    collections of that month are credited to that owner only - not to every FOS assigned to the outlet, and not by
    the outlet's assignment at some other time.
  * Team / company totals add up target rows, so every outlet-month counts once.
  * Ambiguity is flagged, never silently resolved: the owner is not (or no longer) assigned to the outlet, the outlet
    is assigned to other FOS, receipts without bill reference.
"""
from __future__ import annotations

import uuid
from calendar import monthrange
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, Optional

from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.exceptions.custom import BaseAPIException
from app.models.brand import Brand
from app.models.customer import Customer
from app.models.employee import Employee
from app.models.employee_customer_assignment import EmployeeCustomerAssignment
from app.models.invoice import Invoice, InvoiceSource
from app.models.monthly_reporting_period import MonthlyPeriodStatus, MonthlyReportingPeriod
from app.models.monthly_goal import MonthlyGoal
from app.models.monthly_target import MonthlyTarget, MonthlyTargetAudit
from app.models.payment import Payment, PaymentBrandAllocation
from app.models.payment_invoice_allocation import PaymentInvoiceAllocation
from app.models.user import Role, User
from app.services import payment_tally
from app.services import planning_service as planning
from app.services.brand_scope import load_scope

ZERO = Decimal("0.00")

FLAG_OWNER_NOT_ASSIGNED = "OWNER_NOT_ASSIGNED_TO_OUTLET"
FLAG_SHARED_OUTLET = "OUTLET_ASSIGNED_TO_OTHER_FOS"
FLAG_UNALLOCATED = "RECEIPTS_WITHOUT_BILL_REFERENCE"


def _q(v) -> Decimal:
    return Decimal(v or 0).quantize(Decimal("0.01"))


def month_bounds(year: int, month: int) -> tuple[date, date]:
    if not (1 <= month <= 12) or year < 2000:
        raise BaseAPIException(status_code=422, detail="Invalid month", error_code="INVALID_MONTH")
    return date(year, month, 1), date(year, month, monthrange(year, month)[1])


def parse_month(value: str) -> tuple[int, int]:
    try:
        y, m = (int(x) for x in (value or "").split("-"))
        month_bounds(y, m)
        return y, m
    except (ValueError, BaseAPIException):
        raise BaseAPIException(status_code=422, detail="month must be YYYY-MM", error_code="INVALID_MONTH")


def pct(achieved: Decimal, target: Decimal) -> Optional[float]:
    return round(float(achieved) / float(target) * 100, 1) if target and target > 0 else None


# ---------------------------------------------------------------------------
# Permissions
# ---------------------------------------------------------------------------

@dataclass
class Actor:
    kind: str                      # ADMIN | ACCOUNTANT | TEAM_LEADER | FOS
    user: User
    employee_id: Optional[uuid.UUID] = None
    team: set = field(default_factory=set)   # employee ids the actor may plan for (team leaders)

    @property
    def can_write_any(self) -> bool:
        return self.kind == "ADMIN"

    def can_read(self, employee_id: uuid.UUID) -> bool:
        return self.kind in ("ADMIN", "ACCOUNTANT") or employee_id == self.employee_id or employee_id in self.team

    def can_write(self, employee_id: uuid.UUID) -> bool:
        """Assign an FOS's target (monthly / weekly goal): ADMIN, or the FOS's Team Leader."""
        return self.kind == "ADMIN" or (self.kind == "TEAM_LEADER" and employee_id in self.team)

    def can_plan_outlets(self, employee_id: uuid.UUID) -> bool:
        """Split an FOS's target into outlet targets: the FOS himself (ADMIN may revise). Team Leader: read-only."""
        return self.kind == "ADMIN" or (self.kind == "FOS" and employee_id == self.employee_id)

    def readable_ids(self) -> Optional[set]:
        """None = every employee."""
        if self.kind in ("ADMIN", "ACCOUNTANT"):
            return None
        return {self.employee_id, *self.team} - {None}


async def actor_for(session: AsyncSession, user: User) -> Actor:
    if user.role in (Role.ADMIN, Role.SUPER_ADMIN):
        return Actor("ADMIN", user)
    if user.role == Role.ACCOUNTANT:
        return Actor("ACCOUNTANT", user)
    emp = (await session.execute(select(Employee).where(Employee.user_id == user.id))).scalar_one_or_none()
    if emp is None:
        raise BaseAPIException(status_code=403, detail="No employee profile", error_code="FORBIDDEN")
    if emp.is_team_leader:
        team = {i for (i,) in (await session.execute(
            select(Employee.id).where(Employee.reports_to_employee_id == emp.id))).all()}
        return Actor("TEAM_LEADER", user, emp.id, team)
    return Actor("FOS", user, emp.id)


async def _locked(session: AsyncSession, year: int, month: int) -> bool:
    st = (await session.execute(select(MonthlyReportingPeriod.status).where(
        MonthlyReportingPeriod.period_year == year, MonthlyReportingPeriod.period_month == month))).scalar_one_or_none()
    return st == MonthlyPeriodStatus.FINALIZED


# ---------------------------------------------------------------------------
# Achievement
# ---------------------------------------------------------------------------

@dataclass
class _Ach:
    sales: Decimal = ZERO
    collection: Decimal = ZERO
    current: Decimal = ZERO
    old: Decimal = ZERO
    unallocated: Decimal = ZERO


async def _achievements(session: AsyncSession, targets: list, year: int, month: int,
                        daily: Optional[dict] = None, window: Optional[tuple[date, date]] = None) -> dict[uuid.UUID, _Ach]:
    """target id -> achievement. ``daily`` (optional) receives {day: [sales, collection]} for the charts.
    ``window`` (optional) narrows the dates counted (a week of the month); "old outstanding" still means bills dated
    before the MONTH start. ``targets`` may be MonthlyTarget rows or any object with id / customer_id / brand_id."""
    out = {t.id: _Ach() for t in targets}
    if not targets:
        return out
    start, end = month_bounds(year, month)
    w_start, w_end = window or (start, end)
    scope = await load_scope(session, False)
    brand_names = {b.id: b.name for b in (await session.execute(select(Brand))).scalars().all()}
    by_cust: dict[uuid.UUID, list[MonthlyTarget]] = defaultdict(list)
    for t in targets:
        by_cust[t.customer_id].append(t)
    cids = list(by_cust)

    def target_for(cid: uuid.UUID, brand_label: Optional[str]) -> Optional[MonthlyTarget]:
        """The ONE target an amount of this outlet + brand counts towards (brand-wise target first)."""
        rows = by_cust.get(cid, [])
        if brand_label:
            for t in rows:
                if t.brand_id and scope.key(brand_names.get(t.brand_id)) == scope.key(brand_label):
                    return t
        for t in rows:
            if t.brand_id is None:
                return t
        return None

    # --- sales: live Tally invoices of the month, active-brand scope
    for cid, brand, d, amt in (await session.execute(
        select(Invoice.customer_id, Invoice.brand, Invoice.invoice_date, func.coalesce(func.sum(Invoice.amount), ZERO))
        .where(Invoice.customer_id.in_(cids), Invoice.source == InvoiceSource.TALLY,
               Invoice.invoice_date >= w_start, Invoice.invoice_date <= w_end)
        .group_by(Invoice.customer_id, Invoice.brand, Invoice.invoice_date)
    )).all():
        if not scope.allows(brand):
            continue
        t = target_for(cid, brand)
        if t is None:
            continue
        out[t.id].sales += amt
        if daily is not None:
            daily.setdefault(d, [ZERO, ZERO])[0] += amt

    # --- collections: each rupee once (posted in Tally + verified field money awaiting Tally)
    pays = (await session.execute(
        select(Payment.id, Payment.customer_id, Payment.amount, Payment.payment_date, Payment.invoice_id)
        .where(Payment.customer_id.in_(cids), Payment.payment_date >= w_start, Payment.payment_date <= w_end,
               payment_tally.collected_clause())
    )).all()
    if not pays:
        return out
    pids = [p.id for p in pays]
    alloc_brand: dict[uuid.UUID, list[tuple[str, Decimal]]] = defaultdict(list)
    for pid, b, a in (await session.execute(select(PaymentBrandAllocation.payment_id, PaymentBrandAllocation.brand,
                                                   PaymentBrandAllocation.allocated_amount)
                                            .where(PaymentBrandAllocation.payment_id.in_(pids)))).all():
        alloc_brand[pid].append((b, a or ZERO))
    settles: dict[uuid.UUID, list[tuple[date, Decimal]]] = defaultdict(list)
    for pid, inv_date, a in (await session.execute(
        select(PaymentInvoiceAllocation.payment_id, Invoice.invoice_date, PaymentInvoiceAllocation.allocated_amount)
        .join(Invoice, Invoice.id == PaymentInvoiceAllocation.invoice_id)
        .where(PaymentInvoiceAllocation.payment_id.in_(pids))
    )).all():
        settles[pid].append((inv_date, a or ZERO))
    direct = {p.invoice_id for p in pays if p.invoice_id}
    direct_dates = dict((await session.execute(select(Invoice.id, Invoice.invoice_date)
                                               .where(Invoice.id.in_(list(direct))))).all()) if direct else {}

    for p in pays:
        amount = p.amount or ZERO
        parts = alloc_brand.get(p.id) or [(None, amount)]           # no brand allocation = unattributed, counted
        links = settles.get(p.id) or ([(direct_dates.get(p.invoice_id), amount)] if p.invoice_id else [])
        linked = sum((a for _, a in links), ZERO)
        old = sum((a for d, a in links if d is not None and d < start), ZERO)
        cur = linked - old
        for brand, share in parts:
            if not scope.allows(brand):
                continue
            t = target_for(p.customer_id, brand)
            if t is None:
                continue
            ratio = (share / amount) if amount else Decimal(1)
            a = out[t.id]
            a.collection += share
            a.old += old * ratio
            a.current += min(cur * ratio, share - old * ratio)
            a.unallocated += max(share - linked * ratio, ZERO)
            if daily is not None:
                daily.setdefault(p.payment_date, [ZERO, ZERO])[1] += share
    for a in out.values():
        a.sales, a.collection, a.current, a.old, a.unallocated = (
            _q(a.sales), _q(a.collection), _q(a.current), _q(a.old), _q(a.unallocated))
    return out


# ---------------------------------------------------------------------------
# Rows / listing
# ---------------------------------------------------------------------------

async def _assignments(session: AsyncSession, cids: list[uuid.UUID]) -> dict[uuid.UUID, set]:
    out: dict[uuid.UUID, set] = defaultdict(set)
    if cids:
        for cid, eid in (await session.execute(select(EmployeeCustomerAssignment.customer_id,
                                                      EmployeeCustomerAssignment.employee_id)
                                               .where(EmployeeCustomerAssignment.customer_id.in_(cids)))).all():
            out[cid].add(eid)
    return out


def _row(t: MonthlyTarget, a: _Ach, names: dict, cust: dict, brands: dict, assigned: dict, locked: bool) -> dict:
    total_ct = _q(t.current_collection_target) + _q(t.old_outstanding_collection_target)
    flags = []
    owners = assigned.get(t.customer_id, set())
    if t.employee_id not in owners:
        flags.append(FLAG_OWNER_NOT_ASSIGNED)
    if owners - {t.employee_id}:
        flags.append(FLAG_SHARED_OUTLET)
    if a.unallocated > 0:
        flags.append(FLAG_UNALLOCATED)
    c = cust.get(t.customer_id)
    return {
        "id": str(t.id), "period": f"{t.period_year}-{t.period_month:02d}", "locked": locked,
        "employee_id": str(t.employee_id), "employee_name": names.get(t.employee_id),
        "customer_id": str(t.customer_id), "outlet_name": c.name if c else None, "outlet_code": c.outlet_code if c else None,
        "brand": brands.get(t.brand_id) if t.brand_id else None,
        "sales_target": str(_q(t.sales_target)), "sales_achieved": str(a.sales),
        "sales_remaining": str(max(_q(t.sales_target) - a.sales, ZERO)), "sales_pct": pct(a.sales, _q(t.sales_target)),
        "current_collection_target": str(_q(t.current_collection_target)),
        "old_outstanding_collection_target": str(_q(t.old_outstanding_collection_target)),
        "total_collection_target": str(total_ct),
        "collection_achieved": str(a.collection), "current_collection_achieved": str(a.current),
        "old_outstanding_collection_achieved": str(a.old), "unallocated_collection": str(a.unallocated),
        "collection_remaining": str(max(total_ct - a.collection, ZERO)), "collection_pct": pct(a.collection, total_ct),
        "notes": t.notes, "flags": flags,
    }


async def _load(session: AsyncSession, actor: Actor, year: int, month: int,
                employee_id: Optional[uuid.UUID] = None) -> list[MonthlyTarget]:
    q = select(MonthlyTarget).where(MonthlyTarget.period_year == year, MonthlyTarget.period_month == month)
    allowed = actor.readable_ids()
    if employee_id:
        if not actor.can_read(employee_id):
            raise BaseAPIException(status_code=403, detail="Not allowed to read this FOS's targets", error_code="FORBIDDEN")
        q = q.where(MonthlyTarget.employee_id == employee_id)
    elif allowed is not None:
        q = q.where(MonthlyTarget.employee_id.in_(list(allowed) or [uuid.UUID(int=0)]))
    return list((await session.execute(q.order_by(MonthlyTarget.employee_id, MonthlyTarget.customer_id))).scalars().all())


def _totals(rows: list[dict]) -> dict:
    s = lambda k: sum((Decimal(r[k]) for r in rows), ZERO)  # noqa: E731
    st, sa, ct, ca = s("sales_target"), s("sales_achieved"), s("total_collection_target"), s("collection_achieved")
    return {
        "targets": len(rows), "outlets": len({r["customer_id"] for r in rows}), "fos": len({r["employee_id"] for r in rows}),
        "sales_target": str(st), "sales_achieved": str(sa), "sales_remaining": str(max(st - sa, ZERO)),
        "sales_pct": pct(sa, st),
        "current_collection_target": str(s("current_collection_target")),
        "old_outstanding_collection_target": str(s("old_outstanding_collection_target")),
        "collection_target": str(ct), "collection_achieved": str(ca), "collection_remaining": str(max(ct - ca, ZERO)),
        "collection_pct": pct(ca, ct),
        "current_collection_achieved": str(s("current_collection_achieved")),
        "old_outstanding_collection_achieved": str(s("old_outstanding_collection_achieved")),
        "unallocated_collection": str(s("unallocated_collection")),
        "flagged_rows": sum(1 for r in rows if r["flags"]),
    }


async def list_targets(session: AsyncSession, user: User, year: int, month: int,
                       employee_id: Optional[uuid.UUID] = None) -> dict[str, Any]:
    actor = await actor_for(session, user)
    targets = await _load(session, actor, year, month, employee_id)
    ach = await _achievements(session, targets, year, month)
    names = dict((await session.execute(select(Employee.id, Employee.full_name))).all())
    cust = {c.id: c for c in (await session.execute(
        select(Customer).where(Customer.id.in_([t.customer_id for t in targets] or [uuid.UUID(int=0)])))).scalars()}
    brands = dict((await session.execute(select(Brand.id, Brand.name))).all())
    assigned = await _assignments(session, list(cust))
    locked = await _locked(session, year, month)
    rows = [_row(t, ach[t.id], names, cust, brands, assigned, locked) for t in targets]
    return {"period": f"{year}-{month:02d}", "locked": locked, "can_edit": actor.kind in ("ADMIN", "FOS") and not locked
            and (actor.kind == "ADMIN" or not planning.is_past(year, month)),
            "viewer": actor.kind, "rows": rows, "totals": _totals(rows)}


async def summary(session: AsyncSession, user: User, year: int, month: int,
                  employee_id: Optional[uuid.UUID] = None) -> dict[str, Any]:
    """Month overview for the dashboard: totals, per-FOS rows and the cumulative daily series for the charts.
    FOS -> own figures; Team Leader -> own team; Admin / Accountant -> the whole company (or one FOS)."""
    actor = await actor_for(session, user)
    if actor.kind == "FOS":
        employee_id = actor.employee_id
    targets = await _load(session, actor, year, month, employee_id)
    daily: dict = {}
    ach = await _achievements(session, targets, year, month, daily)
    names = dict((await session.execute(select(Employee.id, Employee.full_name))).all())
    cust = {c.id: c for c in (await session.execute(
        select(Customer).where(Customer.id.in_([t.customer_id for t in targets] or [uuid.UUID(int=0)])))).scalars()}
    brands = dict((await session.execute(select(Brand.id, Brand.name))).all())
    assigned = await _assignments(session, list(cust))
    locked = await _locked(session, year, month)
    rows = [_row(t, ach[t.id], names, cust, brands, assigned, locked) for t in targets]
    per_fos: dict[str, list] = defaultdict(list)
    for r in rows:
        per_fos[r["employee_id"]].append(r)
    fos_rows = [{"employee_id": k, "employee_name": v[0]["employee_name"], **_totals(v)} for k, v in per_fos.items()]
    fos_rows.sort(key=lambda r: (-(r["sales_pct"] or 0), r["employee_name"] or ""))
    start, end = month_bounds(year, month)
    series, cs, cc, d = [], ZERO, ZERO, start
    from app.services.report_filters import ist_now
    last = min(end, ist_now().date())
    while d <= end:
        s_amt, c_amt = daily.get(d, [ZERO, ZERO])
        cs, cc = cs + s_amt, cc + c_amt
        series.append({"date": d.isoformat(), "sales": str(_q(cs)) if d <= last else None,
                       "collection": str(_q(cc)) if d <= last else None})
        d += timedelta(days=1)
    tot = _totals(rows)
    goals = (await list_goals(session, user, year, month, employee_id))["totals"]
    return {
        "goals": goals,
        "period": f"{year}-{month:02d}", "locked": locked, "viewer": actor.kind,
        "scope": "FOS" if employee_id else ("TEAM" if actor.kind == "TEAM_LEADER" else "COMPANY"),
        "employee_id": str(employee_id) if employee_id else None,
        "totals": tot, "fos": fos_rows, "daily": series,
        "rules": ("Sales = Tally invoices of the target outlets dated in the month (active brands). Collection = money "
                  "received in the month (Tally receipts + verified field collections not yet in Tally), each rupee once. "
                  "Current / old = the receipts' bill references (bills of this month / older bills); receipts without "
                  "a bill reference are 'unallocated'. Each outlet counts once, for the FOS who owns its target."),
    }


# ---------------------------------------------------------------------------
# Writes
# ---------------------------------------------------------------------------

def _snap(t: MonthlyTarget) -> dict:
    return {"employee_id": str(t.employee_id), "customer_id": str(t.customer_id),
            "brand_id": str(t.brand_id) if t.brand_id else None, "period": f"{t.period_year}-{t.period_month:02d}",
            "sales_target": str(_q(t.sales_target)), "current_collection_target": str(_q(t.current_collection_target)),
            "old_outstanding_collection_target": str(_q(t.old_outstanding_collection_target)), "notes": t.notes}


async def _validate(session: AsyncSession, actor: Actor, year: int, month: int, employee_id: uuid.UUID,
                    customer_id: uuid.UUID, brand: Optional[str], values: dict) -> Optional[uuid.UUID]:
    month_bounds(year, month)
    if not actor.can_plan_outlets(employee_id):
        raise BaseAPIException(status_code=403, error_code="FORBIDDEN",
                               detail="Outlet targets are planned by the FOS himself (an admin may revise them).")
    await planning.guard_period(session, actor, year, month)
    emp = (await session.execute(select(Employee, User.role).join(User, User.id == Employee.user_id)
                                 .where(Employee.id == employee_id))).first()
    if emp is None or emp[1] != Role.EMPLOYEE:
        raise BaseAPIException(status_code=422, detail="Targets are set for field staff (FOS) only.", error_code="NOT_FOS")
    if (await session.get(Customer, customer_id)) is None:
        raise BaseAPIException(status_code=422, detail="Outlet not found.", error_code="OUTLET_NOT_FOUND")
    for k, v in values.items():
        if v is not None and Decimal(str(v)) < 0:
            raise BaseAPIException(status_code=422, detail=f"{k} cannot be negative.", error_code="NEGATIVE_TARGET")
    if not brand:
        return None
    from app.services.brand_service import validate_brand_for_transaction
    return (await validate_brand_for_transaction(session, brand)).id


async def save_target(session: AsyncSession, user: User, *, year: int, month: int, employee_id: uuid.UUID,
                      customer_id: uuid.UUID, brand: Optional[str] = None, sales_target=0, current_collection_target=0,
                      old_outstanding_collection_target=0, notes: Optional[str] = None,
                      target_id: Optional[uuid.UUID] = None, check_cap: bool = True) -> MonthlyTarget:
    """Create (target_id None) or update one target. Re-assigning an outlet-month to another FOS is an update of the
    same row (it never creates a second target for the outlet)."""
    actor = await actor_for(session, user)
    vals = {"sales_target": sales_target, "current_collection_target": current_collection_target,
            "old_outstanding_collection_target": old_outstanding_collection_target}
    brand_id = await _validate(session, actor, year, month, employee_id, customer_id, brand, vals)
    if target_id:
        t = await session.get(MonthlyTarget, target_id)
        if t is None:
            raise BaseAPIException(status_code=404, detail="Target not found", error_code="NOT_FOUND")
        if not actor.can_plan_outlets(t.employee_id):
            raise BaseAPIException(status_code=403, detail="Not allowed", error_code="FORBIDDEN")
    else:
        t = (await session.execute(select(MonthlyTarget).where(
            MonthlyTarget.period_year == year, MonthlyTarget.period_month == month,
            MonthlyTarget.customer_id == customer_id,
            MonthlyTarget.brand_id.is_(None) if brand_id is None else MonthlyTarget.brand_id == brand_id,
        ))).scalar_one_or_none()
        if t is not None and not actor.can_plan_outlets(t.employee_id):
            raise BaseAPIException(status_code=409, detail="This outlet is already in another FOS's plan for the month "
                                   "(an outlet is counted for one FOS only).", error_code="TARGET_EXISTS")
    if check_cap:
        await planning.check_outlet_target(session, year, month, employee_id, {k: _q(v) for k, v in vals.items()},
                                           t.id if t is not None else None)
    before = _snap(t) if t is not None else None
    if t is None:
        t = MonthlyTarget(period_year=year, period_month=month, customer_id=customer_id, created_by=user.id)
        session.add(t)
    t.employee_id, t.brand_id = employee_id, brand_id
    t.sales_target = _q(sales_target)
    t.current_collection_target = _q(current_collection_target)
    t.old_outstanding_collection_target = _q(old_outstanding_collection_target)
    t.notes = (notes or "").strip() or None
    t.updated_by = user.id
    await session.flush()
    session.add(MonthlyTargetAudit(target_id=t.id, action="UPDATE" if before else "CREATE", actor_id=user.id,
                                   before=before, after=_snap(t)))
    await session.flush()
    return t


async def delete_target(session: AsyncSession, user: User, target_id: uuid.UUID) -> None:
    actor = await actor_for(session, user)
    t = await session.get(MonthlyTarget, target_id)
    if t is None:
        raise BaseAPIException(status_code=404, detail="Target not found", error_code="NOT_FOUND")
    if not actor.can_plan_outlets(t.employee_id):
        raise BaseAPIException(status_code=403, detail="Not allowed", error_code="FORBIDDEN")
    await planning.guard_period(session, actor, t.period_year, t.period_month)
    session.add(MonthlyTargetAudit(target_id=t.id, action="DELETE", actor_id=user.id, before=_snap(t)))
    await session.delete(t)
    await session.flush()


async def suggest_outlets(session: AsyncSession, user: User, employee_id: uuid.UUID, year: int, month: int) -> list[dict]:
    """The FOS's assigned outlets with last month's sales and the outlet's open (old) outstanding as planning hints."""
    actor = await actor_for(session, user)
    if not actor.can_read(employee_id):
        raise BaseAPIException(status_code=403, detail="Not allowed", error_code="FORBIDDEN")
    start, _ = month_bounds(year, month)
    prev_end = start - timedelta(days=1)
    prev_start = prev_end.replace(day=1)
    rows = (await session.execute(
        select(Customer.id, Customer.name, Customer.outlet_code)
        .join(EmployeeCustomerAssignment, EmployeeCustomerAssignment.customer_id == Customer.id)
        .where(EmployeeCustomerAssignment.employee_id == employee_id, Customer.merged_into_customer_id.is_(None))
        .order_by(Customer.name)
    )).all()
    cids = [r[0] for r in rows]
    scope = await load_scope(session, False)
    last = defaultdict(lambda: ZERO)
    if cids:
        for cid, brand, amt in (await session.execute(
            select(Invoice.customer_id, Invoice.brand, func.coalesce(func.sum(Invoice.amount), ZERO))
            .where(Invoice.customer_id.in_(cids), Invoice.source == InvoiceSource.TALLY,
                   Invoice.invoice_date >= prev_start, Invoice.invoice_date <= prev_end)
            .group_by(Invoice.customer_id, Invoice.brand))).all():
            if scope.allows(brand):
                last[cid] += amt
    return [{"customer_id": str(cid), "outlet_name": n, "outlet_code": code, "last_month_sales": str(_q(last[cid]))}
            for cid, n, code in rows]


# ---------------------------------------------------------------------------
# Monthly / weekly goals per FOS (top-down number the FOS plans towards)
# ---------------------------------------------------------------------------

GOAL_FIELDS = ("sales_goal", "current_collection_goal", "old_outstanding_collection_goal")


def weeks_of(year: int, month: int) -> list[tuple[int, date, date]]:
    """Calendar weeks of the month: 1-7, 8-14, 15-21, 22-28, 29-end (4 weeks in a 28-day February)."""
    start, end = month_bounds(year, month)
    out, n, d = [], 1, start
    while d <= end:
        e = min(d + timedelta(days=6), end)
        out.append((n, d, e))
        n, d = n + 1, e + timedelta(days=1)
    return out


async def _owned_outlets(session: AsyncSession, year: int, month: int, employee_ids: list[uuid.UUID]):
    """FOS -> outlets whose month counts towards that FOS's goal, plus FOS -> shared outlets NOT counted.

    Each outlet counts for ONE FOS only: the owner of its outlet target for the month; without a target, the single
    FOS assigned to it. An outlet assigned to several FOS and without a target is shared: credited to nobody and
    reported, so team / company totals never count it twice."""
    owner: dict[uuid.UUID, uuid.UUID] = {}
    for cid, eid in (await session.execute(select(MonthlyTarget.customer_id, MonthlyTarget.employee_id).where(
            MonthlyTarget.period_year == year, MonthlyTarget.period_month == month))).all():
        owner.setdefault(cid, eid)
    assigned: dict[uuid.UUID, set] = defaultdict(set)
    for cid, eid in (await session.execute(select(EmployeeCustomerAssignment.customer_id,
                                                  EmployeeCustomerAssignment.employee_id))).all():
        assigned[cid].add(eid)
    owned: dict[uuid.UUID, set] = {e: set() for e in employee_ids}
    shared: dict[uuid.UUID, int] = {e: 0 for e in employee_ids}
    wanted = set(employee_ids)
    for cid, eid in owner.items():
        if eid in wanted:
            owned[eid].add(cid)
    for cid, emps in assigned.items():
        if cid in owner:
            continue
        if len(emps) == 1:
            (eid,) = emps
            if eid in wanted:
                owned[eid].add(cid)
        else:
            for eid in emps & wanted:
                shared[eid] += 1
    return owned, shared


def _goal_block(goal: Optional[MonthlyGoal], a: _Ach) -> dict:
    g = {k: _q(getattr(goal, k)) if goal else ZERO for k in GOAL_FIELDS}
    coll_goal = g["current_collection_goal"] + g["old_outstanding_collection_goal"]
    return {
        "set": goal is not None,
        "sales_goal": str(g["sales_goal"]), "current_collection_goal": str(g["current_collection_goal"]),
        "old_outstanding_collection_goal": str(g["old_outstanding_collection_goal"]),
        "collection_goal": str(coll_goal),
        "sales_achieved": str(a.sales), "sales_remaining": str(max(g["sales_goal"] - a.sales, ZERO)),
        "sales_pct": pct(a.sales, g["sales_goal"]),
        "collection_achieved": str(a.collection), "current_collection_achieved": str(a.current),
        "old_outstanding_collection_achieved": str(a.old), "unallocated_collection": str(a.unallocated),
        "collection_remaining": str(max(coll_goal - a.collection, ZERO)), "collection_pct": pct(a.collection, coll_goal),
        "notes": goal.notes if goal else None,
    }


async def _goal_employees(session: AsyncSession, actor: Actor, employee_id: Optional[uuid.UUID]) -> list[tuple]:
    if employee_id:
        if not actor.can_read(employee_id):
            raise BaseAPIException(status_code=403, detail="Not allowed to read this FOS's goals", error_code="FORBIDDEN")
        q = select(Employee.id, Employee.full_name).where(Employee.id == employee_id)
    else:
        q = (select(Employee.id, Employee.full_name).join(User, User.id == Employee.user_id)
             .where(User.role == Role.EMPLOYEE, User.is_active.is_(True),
                    Employee.is_team_leader.is_(False)))     # a Team Leader holds a team target, not an FOS target
        allowed = actor.readable_ids()
        if allowed is not None:
            q = q.where(Employee.id.in_(list(allowed) or [uuid.UUID(int=0)]))
    return list((await session.execute(q.order_by(Employee.full_name))).all())


def _sum_ach(ach: dict, items: list) -> _Ach:
    t = _Ach()
    for p in items:
        a = ach.get(p.id) or _Ach()
        t.sales += a.sales
        t.collection += a.collection
        t.current += a.current
        t.old += a.old
        t.unallocated += a.unallocated
    return t


async def list_goals(session: AsyncSession, user: User, year: int, month: int,
                     employee_id: Optional[uuid.UUID] = None) -> dict[str, Any]:
    """Per FOS: the month goal and the weekly goals with achievement, what the outlet targets plan, and the gap."""
    from types import SimpleNamespace
    actor = await actor_for(session, user)
    if actor.kind == "FOS":
        employee_id = actor.employee_id
    emps = await _goal_employees(session, actor, employee_id)
    ids = [e for e, _ in emps]
    goals: dict[tuple, MonthlyGoal] = {}
    if ids:
        for g in (await session.execute(select(MonthlyGoal).where(
                MonthlyGoal.period_year == year, MonthlyGoal.period_month == month,
                MonthlyGoal.employee_id.in_(ids)))).scalars():
            goals[(g.employee_id, g.week)] = g
    owned, shared = await _owned_outlets(session, year, month, ids)
    by_emp: dict[uuid.UUID, list] = defaultdict(list)
    for eid, cids in owned.items():
        for cid in cids:
            by_emp[eid].append(SimpleNamespace(id=uuid.uuid5(eid, str(cid)), customer_id=cid, brand_id=None))
    allp = [p for items in by_emp.values() for p in items]
    month_ach = await _achievements(session, allp, year, month)
    week_list = weeks_of(year, month)
    week_ach = {n: await _achievements(session, allp, year, month, window=(ws, we)) for n, ws, we in week_list}
    planned: dict[uuid.UUID, dict] = defaultdict(lambda: {"sales": ZERO, "current": ZERO, "old": ZERO})
    for t in (await session.execute(select(MonthlyTarget).where(
            MonthlyTarget.period_year == year, MonthlyTarget.period_month == month,
            MonthlyTarget.employee_id.in_(ids or [uuid.UUID(int=0)])))).scalars():
        p = planned[t.employee_id]
        p["sales"] += _q(t.sales_target)
        p["current"] += _q(t.current_collection_target)
        p["old"] += _q(t.old_outstanding_collection_target)
    locked = await _locked(session, year, month)
    rows = []
    for eid, name in emps:
        mb = _goal_block(goals.get((eid, 0)), _sum_ach(month_ach, by_emp.get(eid, [])))
        pl = planned[eid]
        pl_coll = pl["current"] + pl["old"]
        rows.append({
            "employee_id": str(eid), "employee_name": name, "can_edit": actor.can_write(eid) and not locked,
            "month": mb,
            "weeks": [{"week": n, "start": ws.isoformat(), "end": we.isoformat(),
                       **_goal_block(goals.get((eid, n)), _sum_ach(week_ach[n], by_emp.get(eid, [])))}
                      for n, ws, we in week_list],
            "planned": {"sales": str(pl["sales"]), "current_collection": str(pl["current"]),
                        "old_outstanding_collection": str(pl["old"]), "collection": str(pl_coll),
                        "sales_gap": str(max(Decimal(mb["sales_goal"]) - pl["sales"], ZERO)),
                        "collection_gap": str(max(Decimal(mb["collection_goal"]) - pl_coll, ZERO))},
            "outlets_counted": len(owned.get(eid, ())), "shared_outlets_not_counted": shared.get(eid, 0),
        })

    def s(k: str) -> Decimal:
        return sum((Decimal(r["month"][k]) for r in rows if r["month"]["set"]), ZERO)

    sg, sa_, cg, ca = s("sales_goal"), s("sales_achieved"), s("collection_goal"), s("collection_achieved")
    return {
        "period": f"{year}-{month:02d}", "locked": locked, "viewer": actor.kind,
        "weeks": [{"week": n, "start": ws.isoformat(), "end": we.isoformat()} for n, ws, we in week_list],
        "rows": rows,
        "totals": {"fos_with_goal": sum(1 for r in rows if r["month"]["set"]),
                   "sales_goal": str(sg), "sales_achieved": str(sa_), "sales_pct": pct(sa_, sg),
                   "sales_remaining": str(max(sg - sa_, ZERO)),
                   "collection_goal": str(cg), "collection_achieved": str(ca), "collection_pct": pct(ca, cg),
                   "collection_remaining": str(max(cg - ca, ZERO))},
        "rules": ("A goal's achievement counts every outlet of the FOS: the outlets whose target he owns this month, "
                  "plus the outlets assigned only to him. An outlet shared by several FOS without a target is not "
                  "credited to anyone (shown as 'shared, not counted'), so team totals never count an outlet twice. "
                  "Weeks are days 1-7, 8-14, 15-21, 22-28 and 29 to month end."),
    }


async def save_goal(session: AsyncSession, user: User, *, year: int, month: int, employee_id: uuid.UUID, week: int = 0,
                    sales_goal=0, current_collection_goal=0, old_outstanding_collection_goal=0,
                    notes: Optional[str] = None, check_cap: bool = True) -> MonthlyGoal:
    """Create / update an FOS's target: the month (week 0) or a week. ADMIN, or the FOS's Team Leader.
    Capped by the Team Leader's assigned target (company target for an FOS without a Team Leader); weeks by the month."""
    actor = await actor_for(session, user)
    month_bounds(year, month)
    if week not in {0, *(n for n, _, _ in weeks_of(year, month))}:
        raise BaseAPIException(status_code=422, detail="Invalid week for this month", error_code="INVALID_WEEK")
    if not actor.can_write(employee_id):
        raise BaseAPIException(status_code=403, detail="Not allowed to set goals for this FOS.", error_code="FORBIDDEN")
    await planning.guard_period(session, actor, year, month)
    emp = (await session.execute(select(Employee, User.role).join(User, User.id == Employee.user_id)
                                 .where(Employee.id == employee_id))).first()
    if emp is None or emp[1] != Role.EMPLOYEE:
        raise BaseAPIException(status_code=422, detail="Goals are set for field staff (FOS) only.", error_code="NOT_FOS")
    if emp[0].is_team_leader:
        raise BaseAPIException(status_code=422, error_code="TEAM_LEADER_TARGET",
                               detail="A Team Leader's target is assigned as a team target, not as an FOS target.")
    for k, v in (("sales_goal", sales_goal), ("current_collection_goal", current_collection_goal),
                 ("old_outstanding_collection_goal", old_outstanding_collection_goal)):
        if Decimal(str(v or 0)) < 0:
            raise BaseAPIException(status_code=422, detail=f"{k} cannot be negative.", error_code="NEGATIVE_GOAL")
    if check_cap:
        await planning.check_fos_goal(session, actor, year, month, employee_id, week, {
            "sales_target": _q(sales_goal), "current_collection_target": _q(current_collection_goal),
            "old_outstanding_collection_target": _q(old_outstanding_collection_goal)})
    g = (await session.execute(select(MonthlyGoal).where(
        MonthlyGoal.period_year == year, MonthlyGoal.period_month == month,
        MonthlyGoal.employee_id == employee_id, MonthlyGoal.week == week))).scalar_one_or_none()
    before = None
    if g is None:
        g = MonthlyGoal(period_year=year, period_month=month, employee_id=employee_id, week=week, created_by=user.id)
        session.add(g)
    else:
        before = {k: str(_q(getattr(g, k))) for k in GOAL_FIELDS}
    g.sales_goal = _q(sales_goal)
    g.current_collection_goal = _q(current_collection_goal)
    g.old_outstanding_collection_goal = _q(old_outstanding_collection_goal)
    g.notes = (notes or "").strip() or None
    g.updated_by = user.id
    await session.flush()
    after = {"week": week, "employee_id": str(employee_id), "period": f"{year}-{month:02d}",
             **{k: str(_q(getattr(g, k))) for k in GOAL_FIELDS}}
    session.add(MonthlyTargetAudit(target_id=g.id, action="GOAL_UPDATE" if before else "GOAL_CREATE",
                                   actor_id=user.id, before=before, after=after))
    await session.flush()
    return g
