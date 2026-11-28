"""
Release 3.5 phases 5-6: monthly targets vs achievement - permissions, the client's example, achievement from Tally
data (current vs old outstanding), no double counting, flags, lock, dashboard summary.

The month used (Feb 2024) is before the live financial year, so no reporting period is created by the test data.
"""
from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select

from app.core.security import create_access_token, hash_password
from app.database import AsyncSessionLocal
from app.main import app
from app.models.brand import Brand
from app.models.customer import Customer
from app.models.employee import Employee
from app.models.employee_customer_assignment import EmployeeCustomerAssignment
from app.models.invoice import Invoice, InvoiceSource
from app.models.monthly_reporting_period import MonthlyPeriodStatus, MonthlyReportingPeriod
from app.models.monthly_goal import MonthlyGoal
from app.models.monthly_target import MonthlyTarget
from app.models.payment import Payment, PaymentBrandAllocation, PaymentMethod, PaymentSource, PaymentStatus
from app.models.payment_invoice_allocation import PaymentInvoiceAllocation
from app.models.planning_target import CompanyTarget, TeamLeaderTarget
from app.models.user import Role, User
from app.services.tally_sync_service import _get_system_user_id
from tests.conftest import requires_db

D = Decimal
MONTH = "2024-02"


def tok(user):
    return {"Authorization": f"Bearer {create_access_token(subject=str(user.id), role=user.role.value)}"}


@pytest_asyncio.fixture
async def w():
    tag = uuid.uuid4().hex[:8]
    async with AsyncSessionLocal() as s:
        for key, name, active in (("usha", "USHA", True), (f"gone{tag}", f"Gone{tag}", False)):
            if not (await s.execute(select(Brand).where(Brand.normalized_name == key))).scalar_one_or_none():
                s.add(Brand(name=name, normalized_name=key, is_active=active))
        uid = await _get_system_user_id(s)
        mk = lambda r, n: User(email=f"{n}_35t_{tag}@fieldtrack.test", password_hash=hash_password("x"), role=r, is_active=True)
        admin, acct, u_tl, u1, u2, u3 = (mk(Role.ADMIN, "adm"), mk(Role.ACCOUNTANT, "acc"), mk(Role.EMPLOYEE, "tl"),
                                         mk(Role.EMPLOYEE, "f1"), mk(Role.EMPLOYEE, "f2"), mk(Role.EMPLOYEE, "f3"))
        s.add_all([admin, acct, u_tl, u1, u2, u3])
        await s.flush()
        tl = Employee(user_id=u_tl.id, full_name=f"Lead {tag}", employee_code=f"TL{tag}", is_team_leader=True)
        s.add(tl)
        await s.flush()
        f1 = Employee(user_id=u1.id, full_name=f"FOS One {tag}", employee_code=f"T1{tag}", reports_to_employee_id=tl.id)
        f2 = Employee(user_id=u2.id, full_name=f"FOS Two {tag}", employee_code=f"T2{tag}", reports_to_employee_id=tl.id)
        f3 = Employee(user_id=u3.id, full_name=f"FOS Three {tag}", employee_code=f"T3{tag}")    # not in the team
        s.add_all([f1, f2, f3])
        A = Customer(name=f"Party A {tag}", address="", contact_number="", created_by=uid)
        B = Customer(name=f"Party B {tag}", address="", contact_number="", created_by=uid)
        s.add_all([A, B])
        await s.flush()
        s.add_all([EmployeeCustomerAssignment(employee_id=f1.id, customer_id=A.id, created_by=uid),
                   EmployeeCustomerAssignment(employee_id=f2.id, customer_id=B.id, created_by=uid),
                   EmployeeCustomerAssignment(employee_id=f1.id, customer_id=B.id, created_by=uid)])     # B shared by two FOS

        def inv(c, n, d, amt, brand="USHA"):
            i = Invoice(customer_id=c.id, invoice_number=f"{n}-{tag}", invoice_date=d, amount=D(amt), brand=brand,
                        source=InvoiceSource.TALLY, source_reference=f"T35-{n}-{tag}", created_by=uid)
            s.add(i)
            return i
        old_inv = inv(A, "OLD", date(2023, 12, 10), "300000")          # old outstanding
        feb1 = inv(A, "F1", date(2024, 2, 5), "250000")
        inv(A, "F2", date(2024, 2, 20), "150000")
        inv(A, "GONE", date(2024, 2, 21), "99999", brand=f"Gone{tag}")   # discontinued brand: not achievement
        inv(B, "B1", date(2024, 2, 10), "40000")
        inv(A, "MAR", date(2024, 3, 1), "77777")                        # next month: not achievement
        await s.flush()

        def pay(c, n, d, amt, source=PaymentSource.TALLY):
            p = Payment(customer_id=c.id, amount=D(amt), payment_date=d, payment_method=PaymentMethod.CASH,
                        status=PaymentStatus.VERIFIED, source=source, source_reference=f"T35P-{n}-{tag}", created_by=uid)
            s.add(p)
            return p
        r1 = pay(A, "R1", date(2024, 2, 12), "200000")     # settles the old bill
        r2 = pay(A, "R2", date(2024, 2, 25), "100000")     # settles this month's bill
        pay(A, "R3", date(2024, 2, 26), "50000")           # on account (no bill reference)
        pay(A, "RJAN", date(2024, 1, 30), "1000")          # last month: not achievement
        await s.flush()
        s.add_all([PaymentInvoiceAllocation(payment_id=r1.id, invoice_id=old_inv.id, allocated_amount=D("200000")),
                   PaymentInvoiceAllocation(payment_id=r2.id, invoice_id=feb1.id, allocated_amount=D("100000"))])
        await s.commit()
        ctx = {"tag": tag, "admin": admin, "acct": acct, "u_tl": u_tl, "u1": u1, "u2": u2, "u3": u3,
               "tl": tl.id, "f1": f1.id, "f2": f2.id, "f3": f3.id, "A": A.id, "B": B.id}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        ctx["c"] = c
        yield ctx
    async with AsyncSessionLocal() as s:
        await s.execute(delete(MonthlyTarget).where(MonthlyTarget.customer_id.in_([ctx["A"], ctx["B"]])))
        await s.execute(delete(MonthlyGoal).where(MonthlyGoal.employee_id.in_([ctx["f1"], ctx["f2"], ctx["f3"]])))
        await s.execute(delete(TeamLeaderTarget).where(TeamLeaderTarget.team_leader_id == ctx["tl"]))
        await s.execute(delete(CompanyTarget).where(CompanyTarget.period_year == 2024, CompanyTarget.period_month == 2))
        await s.commit()


@pytest.fixture
def present(monkeypatch):
    """Treat the test month as the current month (FOS / Team Leader may only change the current or future months)."""
    from app.services import planning_service
    monkeypatch.setattr(planning_service, "is_past", lambda y, m: False)


async def give_goals(w, *emps, sales="1000000", cur="1000000", old="500000"):
    """The admin assigns each FOS a monthly target (what his outlet targets are capped by)."""
    r = await w["c"].post("/api/v1/targets/goals", headers=tok(w["admin"]), json={"goals": [
        {"month": MONTH, "employee_id": str(w[e]), "week": 0, "sales_goal": sales, "current_collection_goal": cur,
         "old_outstanding_collection_goal": old} for e in emps]})
    assert r.status_code == 200, r.text


def body(w, emp, cust, sales="0", cur="0", old="0", **kw):
    return {"month": MONTH, "employee_id": str(w[emp]), "customer_id": str(w[cust]), "sales_target": sales,
            "current_collection_target": cur, "old_outstanding_collection_target": old, **kw}


@requires_db
@pytest.mark.asyncio
async def test_permissions_admin_team_leader_fos_accountant(w, present):
    c = w["c"]
    await give_goals(w, "f1", "f2")
    # Outlet targets are the FOS's own job: he splits HIS target, never another FOS's
    assert (await c.post("/api/v1/targets", json=body(w, "f1", "A", "500000", "500000", "200000"),
                         headers=tok(w["u1"]))).status_code == 201
    assert (await c.post("/api/v1/targets", json=body(w, "f2", "B", "1"), headers=tok(w["u1"]))).status_code == 403
    # Team Leader: read-only on outlet targets, even for his own team
    assert (await c.post("/api/v1/targets", json=body(w, "f1", "A", "1"), headers=tok(w["u_tl"]))).status_code == 403
    assert (await c.post("/api/v1/targets", json=body(w, "f3", "B", "1"), headers=tok(w["u_tl"]))).status_code == 403
    # Admin may revise anyone's
    assert (await c.post("/api/v1/targets", json=body(w, "f2", "B", "50000", "30000"), headers=tok(w["admin"]))).status_code == 201
    # Reading: FOS only own; Team Leader the team; Accountant everything
    mine = (await c.get("/api/v1/targets", params={"month": MONTH}, headers=tok(w["u1"]))).json()
    assert {r["employee_id"] for r in mine["rows"]} == {str(w["f1"])} and mine["can_edit"] is True
    assert (await c.get("/api/v1/targets", params={"month": MONTH, "employee_id": str(w["f2"])},
                        headers=tok(w["u1"]))).status_code == 403
    team = (await c.get("/api/v1/targets", params={"month": MONTH}, headers=tok(w["u_tl"]))).json()
    assert {r["employee_id"] for r in team["rows"]} >= {str(w["f1"]), str(w["f2"])} and team["can_edit"] is False
    acct = (await c.get("/api/v1/targets", params={"month": MONTH, "employee_id": str(w["f2"])}, headers=tok(w["acct"]))).json()
    assert len(acct["rows"]) == 1
    assert (await c.post("/api/v1/targets", json=body(w, "f2", "B", "1"), headers=tok(w["acct"]))).status_code == 403


@requires_db
@pytest.mark.asyncio
async def test_client_example_and_achievement_from_tally_data(w):
    c = w["c"]
    await give_goals(w, "f1")
    r = await c.post("/api/v1/targets", json=body(w, "f1", "A", "500000", "500000", "200000"), headers=tok(w["admin"]))
    assert r.status_code == 201, r.text
    row = (await c.get("/api/v1/targets", params={"month": MONTH, "employee_id": str(w["f1"])},
                       headers=tok(w["admin"]))).json()["rows"][0]
    assert row["total_collection_target"] == "700000.00"                     # 5,00,000 + 2,00,000
    assert row["sales_achieved"] == "400000.00"                              # Feb USHA invoices; discontinued / March excluded
    assert row["sales_remaining"] == "100000.00" and row["sales_pct"] == 80.0
    assert row["collection_achieved"] == "350000.00"                         # Feb receipts only
    assert row["old_outstanding_collection_achieved"] == "200000.00"         # settled the Dec-2023 bill
    assert row["current_collection_achieved"] == "100000.00"                 # settled a Feb bill
    assert row["unallocated_collection"] == "50000.00" and "RECEIPTS_WITHOUT_BILL_REFERENCE" in row["flags"]
    assert row["collection_remaining"] == "350000.00" and row["collection_pct"] == 50.0


@requires_db
@pytest.mark.asyncio
async def test_one_target_per_outlet_month_and_totals_never_double_count(w):
    c, h = w["c"], tok(w["admin"])
    await give_goals(w, "f1", "f2")
    await c.post("/api/v1/targets", json=body(w, "f2", "B", "50000"), headers=h)
    # the same outlet-month planned again (for another FOS) updates the ONE target, it never adds a second one
    await c.post("/api/v1/targets", json=body(w, "f1", "B", "60000"), headers=h)
    await c.post("/api/v1/targets", json=body(w, "f1", "A", "500000"), headers=h)
    res = (await c.get("/api/v1/targets", params={"month": MONTH}, headers=tok(w["u_tl"]))).json()
    rows = [r for r in res["rows"] if r["customer_id"] in (str(w["A"]), str(w["B"]))]
    assert len(rows) == 2
    b = next(r for r in rows if r["customer_id"] == str(w["B"]))
    assert b["employee_id"] == str(w["f1"]) and b["sales_target"] == "60000.00"
    assert "OUTLET_ASSIGNED_TO_OTHER_FOS" in b["flags"]                     # B is also assigned to FOS Two: flagged
    summ = (await c.get("/api/v1/targets/summary", params={"month": MONTH}, headers=tok(w["u_tl"]))).json()
    assert summ["scope"] == "TEAM"
    assert D(summ["totals"]["sales_target"]) == D("560000") and D(summ["totals"]["sales_achieved"]) == D("440000")
    assert sum(D(f["sales_target"]) for f in summ["fos"]) == D(summ["totals"]["sales_target"])
    fos = (await c.get("/api/v1/targets/summary", params={"month": MONTH}, headers=tok(w["u1"]))).json()
    assert fos["scope"] == "FOS" and fos["totals"]["sales_target"] == "560000.00"
    daily = fos["daily"]
    assert len(daily) == 29 and daily[-1]["sales"] == "440000.00"           # cumulative to month end (leap year)


@requires_db
@pytest.mark.asyncio
async def test_finalized_month_locks_targets(w):
    c, h = w["c"], tok(w["admin"])
    async with AsyncSessionLocal() as s:
        p = (await s.execute(select(MonthlyReportingPeriod).where(MonthlyReportingPeriod.period_year == 2024,
                                                                  MonthlyReportingPeriod.period_month == 3))).scalar_one_or_none()
        created = p is None
        if created:
            p = MonthlyReportingPeriod(period_year=2024, period_month=3, period_name="March 2024",
                                       status=MonthlyPeriodStatus.FINALIZED)
            s.add(p)
        prev, p.status = p.status, MonthlyPeriodStatus.FINALIZED
        await s.commit()
    try:
        r = await c.post("/api/v1/targets", json={**body(w, "f1", "A", "1"), "month": "2024-03"}, headers=h)
        assert r.status_code == 409 and "locked" in r.text.lower()
    finally:
        async with AsyncSessionLocal() as s:
            if created:
                await s.execute(delete(MonthlyReportingPeriod).where(MonthlyReportingPeriod.period_year == 2024,
                                                                     MonthlyReportingPeriod.period_month == 3))
            else:
                (await s.execute(select(MonthlyReportingPeriod).where(MonthlyReportingPeriod.period_year == 2024,
                                                                      MonthlyReportingPeriod.period_month == 3))).scalar_one().status = prev
            await s.commit()


@requires_db
@pytest.mark.asyncio
async def test_validation_negative_and_non_fos(w):
    c, h = w["c"], tok(w["admin"])
    assert (await c.post("/api/v1/targets", json=body(w, "f1", "A", "-5"), headers=h)).status_code == 422
    r = await c.post("/api/v1/targets", json={**body(w, "f1", "A", "5"), "employee_id": str(uuid.uuid4())}, headers=h)
    assert r.status_code == 422
