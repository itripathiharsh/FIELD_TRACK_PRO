"""
Statistics & Analytics page (release 3.5): the figures behind the business charts, for the months the user picks.

Every figure uses the same rules as the dashboard, Financial & BI and Monthly Snapshots - no second definition:
  * Sales       = Tally invoices dated in the month (brand_scope.month_flows / report_service._brand_clause)
  * Collected   = money received in the month: Tally receipts + verified field collections not yet in Tally
                  (payment_tally.collected_clause), each rupee once; in the active-brand scope via the receipt's brand
                  allocation, a receipt without any allocation counts as Unattributed (always included)
  * Brand scope = active brands + Unattributed by default; discontinued brands only with include_inactive_brands
  * Owed by age = report_service.get_outstanding_summary (the Outstanding report's own totals, as of today)
Zone = the outlet's territory. Read-only: nothing here writes.
"""
from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import date
from decimal import Decimal
from typing import Any, Optional

from sqlalchemy import exists, func, literal, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.exceptions.custom import BaseAPIException
from app.models.customer import Customer
from app.models.invoice import Invoice, InvoiceSource
from app.models.payment import Payment, PaymentBrandAllocation
from app.models.territory import Territory
from app.services import payment_tally
from app.services.brand_scope import history_allowed, NO_BRAND_MATCH, effective_brand_filter, load_scope
from app.services.report_filters import UNATTRIBUTED_BRAND, ist_now

ZERO = Decimal("0.00")
MAX_MONTHS = 24


def _q(v) -> Decimal:
    return Decimal(str(v or 0)).quantize(Decimal("0.01"))


def _month_key(d: date) -> str:
    return f"{d.year}-{d.month:02d}"


def parse_months(value: Optional[str]) -> list[str]:
    """'2026-09,2026-10' -> sorted unique list; default = the last 6 months up to the current one (IST)."""
    if not value:
        t = ist_now().date()
        y, m, out = t.year, t.month, []
        for _ in range(6):
            out.append(f"{y}-{m:02d}")
            y, m = (y, m - 1) if m > 1 else (y - 1, 12)
        return sorted(out)
    out = set()
    for part in value.split(","):
        part = part.strip()
        if not part:
            continue
        try:
            y, m = part.split("-")
            y, m = int(y), int(m)
            assert 2000 <= y <= 2100 and 1 <= m <= 12
        except Exception:
            raise BaseAPIException(status_code=422, detail=f"Invalid month '{part}' (use YYYY-MM).",
                                   error_code="INVALID_MONTH")
        out.add(f"{y}-{m:02d}")
    if not out:
        raise BaseAPIException(status_code=422, detail="Pick at least one month.", error_code="INVALID_MONTH")
    if len(out) > MAX_MONTHS:
        raise BaseAPIException(status_code=422, detail=f"Pick at most {MAX_MONTHS} months.", error_code="TOO_MANY_MONTHS")
    return sorted(out)


def _bounds(months: list[str]) -> tuple[date, date]:
    y, m = map(int, months[0].split("-"))
    start = date(y, m, 1)
    y, m = map(int, months[-1].split("-"))
    end = date(y + (m == 12), m % 12 + 1, 1)
    return start, end          # end exclusive


def _rate(a: Decimal, b: Decimal) -> Optional[float]:
    return round(float(a) / float(b) * 100, 1) if b and b > 0 else None


async def get_analytics(session: AsyncSession, months: list[str], brand: Optional[str] = None,
                        zone_id: Optional[uuid.UUID] = None, area_id: Optional[uuid.UUID] = None,
                        include_inactive_brands: bool = False) -> dict[str, Any]:
    from app.services.report_service import ReportService, _brand_aliases, _brand_clause, _brand_label

    wanted = set(months)
    start, end = _bounds(months)
    include_inactive_brands = history_allowed(include_inactive_brands)
    scope = await load_scope(session, include_inactive_brands)
    flt = await effective_brand_filter(session, brand, include_inactive_brands)

    # Outlets in the chosen zone / area (None = all outlets).
    cust_filter = []
    if zone_id:
        cust_filter.append(Customer.territory_id == zone_id)
    if area_id:
        cust_filter.append(Customer.area_id == area_id)

    month_col = func.to_char(Invoice.invoice_date, "YYYY-MM")
    inv_q = (select(month_col, Invoice.customer_id, Invoice.brand, func.count(Invoice.id),
                    func.coalesce(func.sum(Invoice.amount), ZERO))
             .where(Invoice.source == InvoiceSource.TALLY, Invoice.invoice_date >= start, Invoice.invoice_date < end)
             .group_by(month_col, Invoice.customer_id, Invoice.brand))
    clause = _brand_clause(Invoice.brand, flt)
    if clause is not None:
        inv_q = inv_q.where(clause)
    if cust_filter:
        inv_q = inv_q.join(Customer, Customer.id == Invoice.customer_id).where(*cust_filter)

    sales_m: dict[str, Decimal] = defaultdict(lambda: ZERO)
    invoices_m: dict[str, int] = defaultdict(int)
    buyers_m: dict[str, set] = defaultdict(set)
    brand_m: dict[str, dict[str, Decimal]] = defaultdict(lambda: defaultdict(lambda: ZERO))
    sales_c: dict[uuid.UUID, Decimal] = defaultdict(lambda: ZERO)
    for mk, cid, raw_brand, n, amt in (await session.execute(inv_q)).all():
        if mk not in wanted:
            continue
        amt = _q(amt)
        sales_m[mk] += amt
        invoices_m[mk] += int(n)
        if amt > 0:
            buyers_m[mk].add(cid)
        brand_m[_brand_label(raw_brand)][mk] += amt
        sales_c[cid] += amt

    # Collections: same rule as brand_scope.month_flows, plus zone / area and an optional brand.
    pmonth = func.to_char(Payment.payment_date, "YYYY-MM")
    base = [Payment.payment_date >= start, Payment.payment_date < end, payment_tally.collected_clause()]
    selected_brand = bool(brand)
    queries = []
    if include_inactive_brands and not selected_brand:
        queries.append(select(pmonth, Payment.customer_id, func.coalesce(func.sum(Payment.amount), ZERO)).where(*base))
    else:
        aliases = _brand_aliases(flt if flt != NO_BRAND_MATCH else None) or [NO_BRAND_MATCH]
        if flt == NO_BRAND_MATCH:
            aliases = [NO_BRAND_MATCH]
        no_alloc = ~exists(select(literal(1)).where(PaymentBrandAllocation.payment_id == Payment.id).correlate(Payment))
        queries.append(
            select(pmonth, Payment.customer_id, func.coalesce(func.sum(PaymentBrandAllocation.allocated_amount), ZERO))
            .join(PaymentBrandAllocation, PaymentBrandAllocation.payment_id == Payment.id)
            .where(*base, func.lower(PaymentBrandAllocation.brand).in_(aliases)))
        wants_unattributed = (not selected_brand) or any(
            b.strip().lower() == UNATTRIBUTED_BRAND.lower() for b in str(brand).split(","))
        if wants_unattributed:
            queries.append(select(pmonth, Payment.customer_id, func.coalesce(func.sum(Payment.amount), ZERO))
                           .where(*base, no_alloc))
    coll_m: dict[str, Decimal] = defaultdict(lambda: ZERO)
    coll_c: dict[uuid.UUID, Decimal] = defaultdict(lambda: ZERO)
    for q in queries:
        q = q.group_by(pmonth, Payment.customer_id)
        if cust_filter:
            q = q.join(Customer, Customer.id == Payment.customer_id).where(*cust_filter)
        for mk, cid, amt in (await session.execute(q)).all():
            if mk not in wanted:
                continue
            coll_m[mk] += _q(amt)
            coll_c[cid] += _q(amt)

    monthly = []
    for mk in months:
        s, c, buyers = sales_m[mk], coll_m[mk], len(buyers_m[mk])
        monthly.append({"month": mk, "sales": str(s), "collection": str(c), "collection_rate": _rate(c, s),
                        "active_outlets": buyers, "invoices": invoices_m[mk],
                        "avg_sale_per_outlet": str(_q(s / buyers)) if buyers else "0.00"})

    total_sales = sum(sales_m.values(), ZERO)
    total_coll = sum(coll_m.values(), ZERO)
    brands = sorted(
        ({"brand": b, "total": str(sum(v.values(), ZERO)), "share": _rate(sum(v.values(), ZERO), total_sales),
          "by_month": {mk: str(v.get(mk, ZERO)) for mk in months}} for b, v in brand_m.items()),
        key=lambda r: -Decimal(r["total"]))

    # Zones (outlet territory)
    cids = set(sales_c) | set(coll_c)
    zone_of: dict[uuid.UUID, Optional[uuid.UUID]] = {}
    names: dict[uuid.UUID, tuple] = {}
    if cids:
        for cid, name, code, tid in (await session.execute(
                select(Customer.id, Customer.name, Customer.outlet_code, Customer.territory_id)
                .where(Customer.id.in_(list(cids))))).all():
            zone_of[cid], names[cid] = tid, (name, code)
    zone_names = dict((await session.execute(select(Territory.id, Territory.name))).all())
    zs: dict[Optional[uuid.UUID], list] = defaultdict(lambda: [ZERO, ZERO, set()])
    for cid, amt in sales_c.items():
        z = zs[zone_of.get(cid)]
        z[0] += amt
        if amt > 0:
            z[2].add(cid)
    for cid, amt in coll_c.items():
        zs[zone_of.get(cid)][1] += amt
    zones = sorted(({"zone_id": str(k) if k else None, "zone": zone_names.get(k, "No zone") if k else "No zone",
                     "sales": str(v[0]), "collection": str(v[1]), "collection_rate": _rate(v[1], v[0]),
                     "outlets": len(v[2])} for k, v in zs.items()),
                   key=lambda r: -Decimal(r["sales"]))

    # Top outlets and how concentrated sales are
    ranked = sorted(((cid, amt) for cid, amt in sales_c.items() if amt > 0), key=lambda kv: -kv[1])
    top, cum = [], ZERO
    for cid, amt in ranked[:10]:
        cum += amt
        name, code = names.get(cid, ("(unknown outlet)", None))
        top.append({"customer_id": str(cid), "name": name, "outlet_code": code, "sales": str(amt),
                    "share": _rate(amt, total_sales), "cumulative_share": _rate(cum, total_sales)})

    # Money owed by age, as of today (the Outstanding report's own totals for the same brand / zone / area filter)
    os_sum = await ReportService.get_outstanding_summary(
        session, brand=brand, zone_id=zone_id, area_id=area_id, include_inactive_brands=include_inactive_brands)
    ageing = {
        "as_of": os_sum.as_of_date.isoformat() if os_sum.as_of_date else None,
        "total": str(_q(os_sum.market_outstanding)),
        "buckets": [
            {"label": "Under 15 days", "amount": str(_q(os_sum.bucket_lt_15))},
            {"label": "15-30 days", "amount": str(_q(os_sum.bucket_15_30))},
            {"label": "30-60 days", "amount": str(_q(os_sum.bucket_30_45 + os_sum.bucket_45_60))},
            {"label": "60-90 days", "amount": str(_q(os_sum.bucket_60_75 + os_sum.bucket_75_90))},
            {"label": "Over 90 days", "amount": str(_q(os_sum.bucket_gt_90))},
        ],
    }

    # Months that have any Tally invoice (for the month picker), newest first
    avail = [mk for (mk,) in (await session.execute(
        select(month_col).where(Invoice.source == InvoiceSource.TALLY, Invoice.invoice_date.is_not(None))
        .group_by(month_col).order_by(month_col.desc()).limit(36))).all()]

    return {
        "months": months, "available_months": avail, "brand_scope": scope.describe(),
        "totals": {"sales": str(total_sales), "collection": str(total_coll), "collection_rate": _rate(total_coll, total_sales),
                   "outlets_with_sales": len(ranked)},
        "monthly": monthly, "brands": brands, "zones": zones,
        "top_outlets": top, "top10_share": top[-1]["cumulative_share"] if top else None,
        "ageing": ageing,
        "rules": ("Sales = Tally invoices dated in the month. Collected = money received in the month (Tally receipts "
                  "and verified field collections not yet in Tally), each rupee once. Collection rate = collected ÷ "
                  "sales of the same month. Same brand rules as the dashboard. Money owed is as of today."),
    }


# ---------------------------------------------------------------------------------------------------------------
# Field team: each FOS this month vs last month, and the day-by-day running total (this month vs last month)
# ---------------------------------------------------------------------------------------------------------------

async def _daily_flows(session: AsyncSession, start: date, end: date, include_inactive_brands: bool):
    """{(date, customer_id): sales} and {(date, customer_id): collected} in the brand scope, start <= d < end."""
    from app.services.report_service import _brand_aliases, _brand_clause
    include_inactive_brands = history_allowed(include_inactive_brands)
    flt = await effective_brand_filter(session, None, include_inactive_brands)
    inv_q = (select(Invoice.invoice_date, Invoice.customer_id, func.coalesce(func.sum(Invoice.amount), ZERO))
             .where(Invoice.source == InvoiceSource.TALLY, Invoice.invoice_date >= start, Invoice.invoice_date < end)
             .group_by(Invoice.invoice_date, Invoice.customer_id))
    clause = _brand_clause(Invoice.brand, flt)
    if clause is not None:
        inv_q = inv_q.where(clause)
    sales = {(d, c): _q(a) for d, c, a in (await session.execute(inv_q)).all()}
    base = [Payment.payment_date >= start, Payment.payment_date < end, payment_tally.collected_clause()]
    if include_inactive_brands:
        queries = [select(Payment.payment_date, Payment.customer_id, func.coalesce(func.sum(Payment.amount), ZERO)).where(*base)]
    else:
        scope = await load_scope(session, False)
        aliases = _brand_aliases(list(scope.active)) or [NO_BRAND_MATCH]
        no_alloc = ~exists(select(literal(1)).where(PaymentBrandAllocation.payment_id == Payment.id).correlate(Payment))
        queries = [
            select(Payment.payment_date, Payment.customer_id,
                   func.coalesce(func.sum(PaymentBrandAllocation.allocated_amount), ZERO))
            .join(PaymentBrandAllocation, PaymentBrandAllocation.payment_id == Payment.id)
            .where(*base, func.lower(PaymentBrandAllocation.brand).in_(aliases)),
            select(Payment.payment_date, Payment.customer_id, func.coalesce(func.sum(Payment.amount), ZERO)).where(*base, no_alloc),
        ]
    coll: dict = defaultdict(lambda: ZERO)
    for q in queries:
        for d, c, a in (await session.execute(q.group_by(Payment.payment_date, Payment.customer_id))).all():
            coll[(d, c)] += _q(a)
    return sales, coll


async def get_fos_comparison(session: AsyncSession, month: Optional[str], employee_id: Optional[uuid.UUID] = None,
                             include_inactive_brands: bool = False) -> dict[str, Any]:
    from calendar import monthrange

    from app.models.employee import Employee
    from app.models.user import Role, User
    from app.services.target_service import _owned_outlets

    mk = parse_months(month)[-1] if month else _month_key(ist_now().date())
    y, m = map(int, mk.split("-"))
    py, pm = (y, m - 1) if m > 1 else (y - 1, 12)
    pk = f"{py}-{pm:02d}"
    cur_start, prev_start = date(y, m, 1), date(py, pm, 1)
    end = date(y + (m == 12), m % 12 + 1, 1)
    sales, coll = await _daily_flows(session, prev_start, end, include_inactive_brands)

    emps = (await session.execute(
        select(Employee.id, Employee.full_name, Employee.reports_to_employee_id, Employee.is_team_leader)
        .join(User, User.id == Employee.user_id)
        .where(User.role == Role.EMPLOYEE, User.is_active.is_(True)).order_by(Employee.full_name))).all()
    ids = [e[0] for e in emps]
    names = dict((await session.execute(select(Employee.id, Employee.full_name))).all())
    owned_cur, _ = await _owned_outlets(session, y, m, ids)
    owned_prev, _ = await _owned_outlets(session, py, pm, ids)

    def tot(book: dict, cids: set, lo: date, hi: date) -> Decimal:
        return sum((v for (d, c), v in book.items() if c in cids and lo <= d < hi), ZERO)

    def change(a: Decimal, b: Decimal) -> Optional[float]:
        return round(float((a - b) / b * 100), 1) if b > 0 else None

    rows = []
    for eid, name, mgr, is_tl in emps:
        cur_c, prev_c = owned_cur.get(eid, set()), owned_prev.get(eid, set())
        if not cur_c and not prev_c:
            continue
        sc, sp = tot(sales, cur_c, cur_start, end), tot(sales, prev_c, prev_start, cur_start)
        cc, cp = tot(coll, cur_c, cur_start, end), tot(coll, prev_c, prev_start, cur_start)
        rows.append({"employee_id": str(eid), "name": name, "team_leader": names.get(mgr) if mgr else None,
                     "is_team_leader": bool(is_tl), "outlets": len(cur_c),
                     "sales_current": str(sc), "sales_previous": str(sp), "sales_change_pct": change(sc, sp),
                     "collection_current": str(cc), "collection_previous": str(cp), "collection_change_pct": change(cc, cp)})
    rows.sort(key=lambda r: (-Decimal(r["sales_current"]), -Decimal(r["sales_previous"]), r["name"] or ""))

    # Day-by-day running total: one FOS (his outlets of each month) or the whole company (every outlet)
    if employee_id:
        label = names.get(employee_id) or "Field officer"
        cur_set, prev_set = owned_cur.get(employee_id, set()), owned_prev.get(employee_id, set())

        def chosen(c, cur):
            return c in (cur_set if cur else prev_set)
    else:
        label = "Whole company"

        def chosen(c, cur):
            return True
    by_day = {k: defaultdict(lambda: ZERO) for k in ("cs", "ps", "cc", "pc")}
    for book, kc, kp in ((sales, "cs", "ps"), (coll, "cc", "pc")):
        for (d, c), v in book.items():
            if d >= cur_start and chosen(c, True):
                by_day[kc][d.day] += v
            elif d < cur_start and chosen(c, False):
                by_day[kp][d.day] += v
    days_cur, days_prev = monthrange(y, m)[1], monthrange(py, pm)[1]
    today = ist_now().date()
    if (y, m) < (today.year, today.month):
        last_day = days_cur
    elif (y, m) == (today.year, today.month):
        last_day = today.day
    else:
        last_day = 0
    points, run = [], {k: ZERO for k in ("cs", "ps", "cc", "pc")}
    for day in range(1, max(days_cur, days_prev) + 1):
        for k in run:
            run[k] += by_day[k][day]
        cur_ok, prev_ok = day <= min(last_day, days_cur), day <= days_prev
        points.append({
            "day": day,
            "sales_current": str(run["cs"]) if cur_ok else None,
            "sales_previous": str(run["ps"]) if prev_ok else None,
            "collection_current": str(run["cc"]) if cur_ok else None,
            "collection_previous": str(run["pc"]) if prev_ok else None,
        })
    # Like for like: this month to date vs last month up to the same day
    upto = min(last_day, days_prev)
    same_day = {"day": upto,
                "sales_current": str(sum((by_day["cs"][d] for d in range(1, upto + 1)), ZERO)),
                "sales_previous": str(sum((by_day["ps"][d] for d in range(1, upto + 1)), ZERO)),
                "collection_current": str(sum((by_day["cc"][d] for d in range(1, upto + 1)), ZERO)),
                "collection_previous": str(sum((by_day["pc"][d] for d in range(1, upto + 1)), ZERO))}
    credited = set().union(*owned_cur.values()) if owned_cur else set()
    not_credited = sum((v for (d, c), v in sales.items() if d >= cur_start and c not in credited), ZERO)
    return {
        "month": mk, "previous_month": pk, "days_in_month": days_cur, "last_day_with_data": last_day,
        "fos": rows, "daily": {"employee_id": str(employee_id) if employee_id else None, "label": label, "points": points},
        "same_day": same_day, "sales_not_credited_to_fos": str(not_credited),
        "rules": ("A field officer is credited with his outlets of that month: the outlets whose target he owns, plus "
                  "the outlets assigned only to him. Outlets shared by several officers without a target, and outlets "
                  "with no officer, are not credited to anyone. Same brand rules as the dashboard."),
    }
