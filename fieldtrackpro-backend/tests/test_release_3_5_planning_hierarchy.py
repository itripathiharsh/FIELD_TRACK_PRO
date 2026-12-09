"""
Release 3.5: target planning hierarchy  Admin (Harsh) -> Team Leader (Vikas) -> FOS (Rahul) -> outlets.

  * Harsh sets the company target and assigns Rs 1 Cr to Vikas (capped by the company target)
  * Vikas splits it among his 5 FOS (capped by his target; he cannot touch outlets)
  * Rahul gets Rs 25 L and splits it across his 3 outlets himself -> his "still to plan" becomes 0
  * achievement comes from Tally only and never from the allocation; a shared outlet is never counted twice
  * permissions per role, past months, several months, revisions and the audit trail

Month used: Aug 2023 (before the live financial year). FOS / Team Leader writes need the "current month" so those
tests patch planning_service.is_past; the past-month test uses the real calendar.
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
from app.models.customer import Customer
from app.models.employee import Employee
from app.models.employee_customer_assignment import EmployeeCustomerAssignment
from app.models.invoice import Invoice, InvoiceSource
from app.models.monthly_goal import MonthlyGoal
from app.models.monthly_target import MonthlyTarget, MonthlyTargetAudit
from app.models.payment import Payment, PaymentMethod, PaymentSource, PaymentStatus
from app.models.planning_target import CompanyTarget, TeamLeaderTarget
from app.models.user import Role, User
from app.services.tally_sync_service import _get_system_user_id
from tests.conftest import requires_db

D = Decimal
MONTH, NEXT = "2023-08", "2023-09"
L, CR = 100_000, 10_000_000          # 1 lakh, 1 crore


def code(r):
    return r.json()["error"]["code"]


def tok(user):
    return {"Authorization": f"Bearer {create_access_token(subject=str(user.id), role=user.role.value)}"}


@pytest_asyncio.fixture
async def h():
    tag = uuid.uuid4().hex[:8]
    async with AsyncSessionLocal() as s:
        uid = await _get_system_user_id(s)
        mk = lambda r, n: User(email=f"{n}_35h_{tag}@fieldtrack.test", password_hash=hash_password("x"), role=r, is_active=True)
        users = {k: mk(r, k) for k, r in (("harsh", Role.ADMIN), ("acct", Role.ACCOUNTANT), ("vikas", Role.EMPLOYEE),
                                          ("tl2", Role.EMPLOYEE), ("rahul", Role.EMPLOYEE), ("f2", Role.EMPLOYEE),
                                          ("f3", Role.EMPLOYEE), ("f4", Role.EMPLOYEE), ("f5", Role.EMPLOYEE),
                                          ("priya", Role.EMPLOYEE))}
        s.add_all(users.values())
        await s.flush()
        vikas = Employee(user_id=users["vikas"].id, full_name=f"Vikas {tag}", employee_code=f"HV{tag}", is_team_leader=True)
        tl2 = Employee(user_id=users["tl2"].id, full_name=f"Lead Two {tag}", employee_code=f"HL{tag}", is_team_leader=True)
        s.add_all([vikas, tl2])
        await s.flush()
        emps = {"vikas": vikas, "tl2": tl2}
        for k in ("rahul", "f2", "f3", "f4", "f5"):
            emps[k] = Employee(user_id=users[k].id, full_name=f"{k.title()} {tag}", employee_code=f"H{k[:2]}{tag}",
                               reports_to_employee_id=vikas.id)
        emps["priya"] = Employee(user_id=users["priya"].id, full_name=f"Priya {tag}", employee_code=f"HP{tag}",
                                 reports_to_employee_id=tl2.id)
        s.add_all([emps[k] for k in ("rahul", "f2", "f3", "f4", "f5", "priya")])
        outlets = {k: Customer(name=f"Outlet {k} {tag}", address="", contact_number="", created_by=uid)
                   for k in ("O1", "O2", "O3", "S")}
        s.add_all(outlets.values())
        await s.flush()
        for k in ("O1", "O2", "O3", "S"):
            s.add(EmployeeCustomerAssignment(employee_id=emps["rahul"].id, customer_id=outlets[k].id, created_by=uid))
        s.add(EmployeeCustomerAssignment(employee_id=emps["priya"].id, customer_id=outlets["S"].id, created_by=uid))   # S shared
        for n, k, d, amt in (("I1", "O1", date(2023, 8, 4), 3 * L), ("I2", "S", date(2023, 8, 9), 1 * L),
                             ("I3", "O2", date(2023, 9, 2), 2 * L)):
            s.add(Invoice(customer_id=outlets[k].id, invoice_number=f"{n}-{tag}", invoice_date=d, amount=D(amt),
                          brand=None, source=InvoiceSource.TALLY, source_reference=f"T35H-{n}-{tag}", created_by=uid))
        s.add(Payment(customer_id=outlets["O1"].id, amount=D(L), payment_date=date(2023, 8, 20),
                      payment_method=PaymentMethod.CASH, status=PaymentStatus.VERIFIED, source=PaymentSource.TALLY,
                      source_reference=f"T35HP-{tag}", created_by=uid))
        await s.commit()
        ctx = {"tag": tag, **{f"u_{k}": v for k, v in users.items()}, **{k: e.id for k, e in emps.items()},
               **{k: o.id for k, o in outlets.items()}}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        ctx["c"] = c
        yield ctx
    async with AsyncSessionLocal() as s:
        eids = [ctx[k] for k in ("rahul", "f2", "f3", "f4", "f5", "priya")]
        await s.execute(delete(MonthlyTarget).where(MonthlyTarget.employee_id.in_(eids)))
        await s.execute(delete(MonthlyGoal).where(MonthlyGoal.employee_id.in_(eids)))
        await s.execute(delete(TeamLeaderTarget).where(TeamLeaderTarget.team_leader_id.in_([ctx["vikas"], ctx["tl2"]])))
        await s.execute(delete(CompanyTarget).where(CompanyTarget.period_year == 2023, CompanyTarget.period_month.in_([8, 9])))
        await s.commit()


def set_leads(monkeypatch, ids):
    """Which employees count as the configured, active Team Leaders (the shared test DB holds other tests' leaders)."""
    from app.services import planning_service

    async def _leads(session):
        return list(ids)
    monkeypatch.setattr(planning_service, "active_team_leader_ids", _leads)


@pytest.fixture(autouse=True)
def two_leads(h, monkeypatch):
    """Default world: Case C - two Team Leaders (Vikas, Lead Two)."""
    set_leads(monkeypatch, [h["vikas"], h["tl2"]])


@pytest.fixture
def present(monkeypatch):
    from app.services import planning_service
    monkeypatch.setattr(planning_service, "is_past", lambda y, m: False)


def lvl(sales, cur=0, old=0, month=MONTH):
    return {"month": month, "sales_target": str(sales), "current_collection_target": str(cur),
            "old_outstanding_collection_target": str(old)}


def goal(h, emp, sales, cur=0, old=0, week=0, month=MONTH):
    return {"month": month, "employee_id": str(h[emp]), "week": week, "sales_goal": str(sales),
            "current_collection_goal": str(cur), "old_outstanding_collection_goal": str(old)}


def outlet(h, emp, cust, sales, cur=0, old=0, month=MONTH):
    return {"month": month, "employee_id": str(h[emp]), "customer_id": str(h[cust]), "sales_target": str(sales),
            "current_collection_target": str(cur), "old_outstanding_collection_target": str(old)}


async def plan(h, who, month=MONTH):
    r = await h["c"].get("/api/v1/targets/plan", params={"month": month}, headers=tok(h[f"u_{who}"]))
    assert r.status_code == 200, r.text
    return r.json()


async def setup_vikas_team(h):
    """Harsh: company 1.5 Cr; Vikas 1 Cr. Vikas: Rahul 25 L + four FOS (20+20+20+15 L) = 1 Cr exactly."""
    c = h["c"]
    assert (await c.put("/api/v1/targets/company", json=lvl(15 * CR // 10, 50 * L, 30 * L), headers=tok(h["u_harsh"]))).status_code == 200
    r = await c.put(f"/api/v1/targets/team-leaders/{h['vikas']}", json=lvl(CR, 40 * L, 20 * L), headers=tok(h["u_harsh"]))
    assert r.status_code == 200, r.text
    r = await c.post("/api/v1/targets/goals", headers=tok(h["u_vikas"]), json={"goals": [
        goal(h, "rahul", 25 * L, 10 * L, 5 * L),
        goal(h, "f2", 20 * L, 750_000, 375_000), goal(h, "f3", 20 * L, 750_000, 375_000),
        goal(h, "f4", 20 * L, 750_000, 375_000), goal(h, "f5", 15 * L, 750_000, 375_000)]})
    assert r.status_code == 200, r.text


@requires_db
@pytest.mark.asyncio
async def test_harsh_vikas_rahul_end_to_end(h, present):
    c = h["c"]
    await setup_vikas_team(h)

    # Vikas's whole target is allocated; he sees only his team, never the company
    pv = await plan(h, "vikas")
    assert "company" not in pv and [t["team_leader_id"] for t in pv["teams"]] == [str(h["vikas"])]
    team = pv["teams"][0]
    assert team["sales_target"] == f"{CR}.00" and team["fos_count"] == 5
    assert all(D(v) == 0 for v in team["unallocated"].values()), team["unallocated"]
    assert {f["employee_id"] for f in team["fos"]} == {str(h[k]) for k in ("rahul", "f2", "f3", "f4", "f5")}

    # Rahul: Rs 25 L to plan, nothing planned yet
    me = (await plan(h, "rahul"))["me"]
    assert me["target"]["sales_goal"] == f"{25 * L}.00"
    assert me["outlet_planning"]["still_to_plan_sales"] == f"{25 * L}.00"
    assert me["outlet_planning"]["still_to_plan_collection"] == f"{15 * L}.00"

    # Rahul splits his own target across his 3 outlets
    r = await c.post("/api/v1/targets/bulk", headers=tok(h["u_rahul"]), json={"targets": [
        outlet(h, "rahul", "O1", 10 * L, 4 * L, 2 * L), outlet(h, "rahul", "O2", 8 * L, 3 * L, 2 * L),
        outlet(h, "rahul", "O3", 7 * L, 3 * L, 1 * L)]})
    assert r.status_code == 200, r.text
    pr = await plan(h, "rahul")
    me = pr["me"]
    assert me["outlet_planning"]["still_to_plan_sales"] == "0.00"
    assert me["outlet_planning"]["still_to_plan_collection"] == "0.00" and me["outlet_planning"]["complete"] is True
    assert pr["teams"] == [] and "company" not in pr and pr["can_plan_outlets"] is True

    # Achievement comes from Tally: O1 has a Rs 3 L Aug invoice and a Rs 1 L receipt
    assert me["actual"]["sales_achieved"] == f"{3 * L}.00" and me["actual"]["collection_achieved"] == f"{L}.00"
    assert me["sales_pct"] == 12.0
    team = (await plan(h, "vikas"))["teams"][0]
    assert D(team["sales_achieved"]) == 3 * L and team["outlet_planning_complete"] == 1
    ph = await plan(h, "harsh")
    assert D(ph["company"]["sales_target"]) == 15 * CR // 10                           # the admin's own number
    assert D(ph["company"]["allocated"]["sales_target"]) == CR                         # Vikas only so far
    assert D(ph["company"]["unallocated"]["sales_target"]) == 5 * CR // 10
    assert D(ph["company"]["sales_achieved"]) >= 4 * L                                 # every outlet's Tally sales
    vt = next(t for t in ph["teams"] if t["team_leader_id"] == str(h["vikas"]))
    rahul_admin = next(f for f in vt["fos"] if f["employee_id"] == str(h["rahul"]))
    assert rahul_admin["outlet_planning"]["still_to_plan_sales"] == "0.00"            # monitoring only for admin / TL

    # Actuals never move with the allocation
    r = await c.post("/api/v1/targets", headers=tok(h["u_rahul"]), json=outlet(h, "rahul", "O1", 5 * L, 4 * L, 2 * L))
    assert r.status_code == 201, r.text
    me = (await plan(h, "rahul"))["me"]
    assert me["actual"]["sales_achieved"] == f"{3 * L}.00" and me["outlet_planning"]["still_to_plan_sales"] == f"{5 * L}.00"


@requires_db
@pytest.mark.asyncio
async def test_caps_at_every_level(h, present):
    c = h["c"]
    adm, vk, rh = tok(h["u_harsh"]), tok(h["u_vikas"]), tok(h["u_rahul"])
    # no Team Leader target without a company target
    assert (await c.put(f"/api/v1/targets/team-leaders/{h['vikas']}", json=lvl(CR), headers=adm)).status_code == 422
    await setup_vikas_team(h)
    # 1. Team Leaders together cannot exceed the company target (1.5 Cr - 1 Cr = 50 L left)
    r = await c.put(f"/api/v1/targets/team-leaders/{h['tl2']}", json=lvl(60 * L), headers=adm)
    assert r.status_code == 422 and code(r) == "EXCEEDS_ASSIGNED_TARGET"
    assert (await c.put(f"/api/v1/targets/team-leaders/{h['tl2']}", json=lvl(50 * L), headers=adm)).status_code == 200
    # the company target cannot be cut below what is already handed out
    r = await c.put("/api/v1/targets/company", json=lvl(CR, 50 * L, 30 * L), headers=adm)
    assert r.status_code == 422 and code(r) == "BELOW_ALLOCATED"
    # 2. Vikas cannot hand out more than his 1 Cr (fully allocated: +1 rupee fails)
    r = await c.post("/api/v1/targets/goals", headers=vk, json={"goals": [goal(h, "f5", 15 * L + 1, 750_000, 375_000)]})
    assert r.status_code == 422 and code(r) == "EXCEEDS_ASSIGNED_TARGET"
    # ... but can move money between his FOS in one save
    r = await c.post("/api/v1/targets/goals", headers=vk, json={"goals": [
        goal(h, "f5", 16 * L, 750_000, 375_000), goal(h, "f4", 19 * L, 750_000, 375_000)]})
    assert r.status_code == 200, r.text
    # Vikas's target cannot be cut below what he allocated
    r = await c.put(f"/api/v1/targets/team-leaders/{h['vikas']}", json=lvl(50 * L, 40 * L, 20 * L), headers=adm)
    assert r.status_code == 422 and code(r) == "BELOW_ALLOCATED"
    # targets are monthly only: a weekly target is refused
    r = await c.post("/api/v1/targets/goals", headers=vk, json={"goals": [goal(h, "rahul", 15 * L, week=1)]})
    assert r.status_code == 422 and code(r) == "MONTHLY_TARGETS_ONLY"
    # 3. Rahul's outlets cannot exceed his 25 L, separately for sales / current / old collection
    r = await c.post("/api/v1/targets", headers=rh, json=outlet(h, "rahul", "O1", 25 * L + 1))
    assert r.status_code == 422 and code(r) == "EXCEEDS_ASSIGNED_TARGET"
    r = await c.post("/api/v1/targets", headers=rh, json=outlet(h, "rahul", "O1", 10 * L, 0, 5 * L + 1))
    assert r.status_code == 422 and "old outstanding" in r.json()["error"]["message"]
    assert (await c.post("/api/v1/targets", headers=rh, json=outlet(h, "rahul", "O1", 20 * L, 10 * L, 5 * L))).status_code == 201
    # ... and Vikas cannot cut Rahul below what Rahul planned
    r = await c.post("/api/v1/targets/goals", headers=vk, json={"goals": [goal(h, "rahul", 15 * L, 10 * L, 5 * L)]})
    assert r.status_code == 422 and code(r) == "BELOW_ALLOCATED"
    # 4. Priya (another team, no team target yet) gets nothing from her Team Leader until the admin assigns one
    async with AsyncSessionLocal() as s:
        await s.execute(delete(TeamLeaderTarget).where(TeamLeaderTarget.team_leader_id == h["tl2"]))
        await s.commit()
    r = await c.post("/api/v1/targets/goals", headers=tok(h["u_tl2"]), json={"goals": [goal(h, "priya", L)]})
    assert r.status_code == 422 and code(r) == "NO_TEAM_TARGET"
    # 5. an FOS with no target has nothing to split
    r = await c.post("/api/v1/targets", headers=tok(h["u_priya"]), json=outlet(h, "priya", "O2", 1))
    assert r.status_code == 422 and code(r) == "NO_FOS_TARGET"


@requires_db
@pytest.mark.asyncio
async def test_permissions_per_role(h, present):
    c = h["c"]
    await setup_vikas_team(h)
    for who in ("vikas", "rahul", "acct"):                       # only the admin sets company / Team Leader targets
        assert (await c.put("/api/v1/targets/company", json=lvl(1), headers=tok(h[f"u_{who}"]))).status_code == 403
        assert (await c.put(f"/api/v1/targets/team-leaders/{h['vikas']}", json=lvl(1),
                            headers=tok(h[f"u_{who}"]))).status_code == 403
    # FOS targets: the Team Leader for his own team only; never the FOS or the accountant
    assert (await c.post("/api/v1/targets/goals", headers=tok(h["u_vikas"]), json={"goals": [goal(h, "priya", 1)]})).status_code == 403
    assert (await c.post("/api/v1/targets/goals", headers=tok(h["u_rahul"]), json={"goals": [goal(h, "rahul", 1)]})).status_code == 403
    assert (await c.post("/api/v1/targets/goals", headers=tok(h["u_acct"]), json={"goals": [goal(h, "rahul", 1)]})).status_code == 403
    # Outlet targets: the FOS himself only (Team Leader read-only; another FOS no)
    assert (await c.post("/api/v1/targets", headers=tok(h["u_vikas"]), json=outlet(h, "rahul", "O1", 1))).status_code == 403
    assert (await c.post("/api/v1/targets", headers=tok(h["u_f2"]), json=outlet(h, "rahul", "O1", 1))).status_code == 403
    assert (await c.post("/api/v1/targets", headers=tok(h["u_rahul"]), json=outlet(h, "rahul", "O1", 1))).status_code == 201
    # Views: Team Leader sees only his team; the other Team Leader sees none of Vikas's FOS; FOS only himself
    p2 = await plan(h, "tl2")
    assert [t["team_leader_id"] for t in p2["teams"]] == [str(h["tl2"])]
    assert all(f["employee_id"] == str(h["priya"]) for f in p2["teams"][0]["fos"])
    pf = await plan(h, "f2")
    assert pf["me"]["employee_id"] == str(h["f2"]) and pf["teams"] == []
    pa = await plan(h, "acct")                                    # the accountant reads the company view, edits nothing
    assert "company" in pa and pa["company"]["can_edit"] is False and pa["can_assign_team_leaders"] is False


@requires_db
@pytest.mark.asyncio
async def test_shared_outlet_counted_once(h, present):
    c = h["c"]
    await setup_vikas_team(h)
    adm = tok(h["u_harsh"])
    assert (await c.put(f"/api/v1/targets/team-leaders/{h['tl2']}", json=lvl(10 * L), headers=adm)).status_code == 200
    assert (await c.post("/api/v1/targets/goals", headers=tok(h["u_tl2"]), json={"goals": [goal(h, "priya", 5 * L)]})).status_code == 200
    # S is assigned to Rahul AND Priya and has no outlet target: credited to nobody
    pa = await plan(h, "harsh")
    rows = {f["employee_id"]: f for t in pa["teams"] for f in t["fos"]}
    assert rows[str(h["rahul"])]["shared_outlets_not_counted"] == 1 and rows[str(h["priya"])]["shared_outlets_not_counted"] == 1
    assert D(rows[str(h["rahul"])]["actual"]["sales_achieved"]) == 3 * L
    # Rahul plans S: now it counts for him (once) and Priya cannot plan it as well
    assert (await c.post("/api/v1/targets", headers=tok(h["u_rahul"]), json=outlet(h, "rahul", "S", L))).status_code == 201
    r = await c.post("/api/v1/targets", headers=tok(h["u_priya"]), json=outlet(h, "priya", "S", L))
    assert r.status_code == 409 and code(r) == "TARGET_EXISTS"
    pa = await plan(h, "harsh")
    rows = {f["employee_id"]: f for t in pa["teams"] for f in t["fos"]}
    assert D(rows[str(h["rahul"])]["actual"]["sales_achieved"]) == 4 * L
    assert D(rows[str(h["priya"])]["actual"]["sales_achieved"]) == 0
    team_sum = sum(D(t["sales_achieved"]) for t in pa["teams"] if t["team_leader_id"] in (str(h["vikas"]), str(h["tl2"])))
    assert team_sum == 4 * L                                       # 3 L (O1) + 1 L (S), never 5 L


@requires_db
@pytest.mark.asyncio
async def test_past_month_months_revisions_and_audit(h):
    """No calendar patch: Aug 2023 is a past month."""
    c, adm = h["c"], tok(h["u_harsh"])
    # the admin may still revise a past month (authorised)
    assert (await c.put("/api/v1/targets/company", json=lvl(2 * CR), headers=adm)).status_code == 200
    assert (await c.put("/api/v1/targets/company", json=lvl(3 * CR), headers=adm)).status_code == 200      # revision
    assert (await c.put(f"/api/v1/targets/team-leaders/{h['vikas']}", json=lvl(CR), headers=adm)).status_code == 200
    # ... the Team Leader and the FOS cannot
    r = await c.post("/api/v1/targets/goals", headers=tok(h["u_vikas"]), json={"goals": [goal(h, "rahul", L)]})
    assert r.status_code == 409 and code(r) == "PAST_MONTH"
    assert (await c.post("/api/v1/targets/goals", headers=adm, json={"goals": [goal(h, "rahul", 25 * L)]})).status_code == 200
    r = await c.post("/api/v1/targets", headers=tok(h["u_rahul"]), json=outlet(h, "rahul", "O1", L))
    assert r.status_code == 409 and code(r) == "PAST_MONTH"
    assert (await plan(h, "rahul"))["can_plan_outlets"] is False
    # months are independent: September has its own company target and nothing from August
    assert (await c.put("/api/v1/targets/company", json=lvl(CR, month=NEXT), headers=adm)).status_code == 200
    aug, sep = await plan(h, "harsh"), await plan(h, "harsh", NEXT)
    assert D(aug["company"]["sales_target"]) == 3 * CR and D(sep["company"]["sales_target"]) == CR
    assert D(sep["company"]["allocated"]["sales_target"]) == 0
    sep_vikas = next(t for t in sep["teams"] if t["team_leader_id"] == str(h["vikas"]))
    assert sep_vikas["set"] is False
    # every change is audited: create + update of the company target, with before / after
    async with AsyncSessionLocal() as s:
        ct = (await s.execute(select(CompanyTarget).where(CompanyTarget.period_year == 2023,
                                                          CompanyTarget.period_month == 8))).scalar_one()
        acts = (await s.execute(select(MonthlyTargetAudit).where(MonthlyTargetAudit.target_id == ct.id)
                                .order_by(MonthlyTargetAudit.id))).scalars().all()
        assert [a.action for a in acts] == ["COMPANY_CREATE", "COMPANY_UPDATE"]
        assert acts[1].before["sales_target"] == f"{2 * CR}.00" and acts[1].after["sales_target"] == f"{3 * CR}.00"
        assert acts[1].actor_id == h["u_harsh"].id
        tl = (await s.execute(select(TeamLeaderTarget).where(TeamLeaderTarget.team_leader_id == h["vikas"]))).scalar_one()
        assert (await s.execute(select(MonthlyTargetAudit.action).where(MonthlyTargetAudit.target_id == tl.id))).scalar_one() == "TL_TARGET_CREATE"


# ---------------------------------------------------------------------------
# The three Team Leader cases and existing records
# ---------------------------------------------------------------------------

@requires_db
@pytest.mark.asyncio
async def test_case_a_no_team_leader_admin_manages_company_target(h, present, monkeypatch):
    set_leads(monkeypatch, [])
    c, adm = h["c"], tok(h["u_harsh"])
    p = await plan(h, "harsh")
    assert p["flow"] == "COMPANY" and p["teams"] == []
    assert (await c.put("/api/v1/targets/company", json=lvl(CR, 40 * L, 20 * L), headers=adm)).status_code == 200
    # Vikas is not a configured Team Leader in this world: no Team Leader target can be assigned to him
    r = await c.put(f"/api/v1/targets/team-leaders/{h['vikas']}", json=lvl(L), headers=adm)
    assert r.status_code == 422 and code(r) == "NOT_TEAM_LEADER"
    # the admin assigns FOS directly, capped by the company target
    assert (await c.post("/api/v1/targets/goals", headers=adm, json={"goals": [goal(h, "rahul", 25 * L, 10 * L, 5 * L)]})).status_code == 200
    r = await c.post("/api/v1/targets/goals", headers=adm, json={"goals": [goal(h, "f2", 75 * L + 1)]})
    assert r.status_code == 422 and code(r) == "EXCEEDS_ASSIGNED_TARGET"
    p = await plan(h, "harsh")
    co = p["company"]
    assert co["source"] == "COMPANY" and D(co["sales_target"]) == CR and D(co["allocated"]["sales_target"]) == 25 * L
    assert D(co["unallocated"]["sales_target"]) == 75 * L and D(co["sales_achieved"]) >= 4 * L      # actuals from Tally
    assert str(h["rahul"]) in {f["employee_id"] for f in p["direct_fos"]}


@requires_db
@pytest.mark.asyncio
async def test_case_b_one_team_leader_gets_the_target_directly(h, present, monkeypatch):
    set_leads(monkeypatch, [h["vikas"]])
    c, adm = h["c"], tok(h["u_harsh"])
    # no company step: the target goes straight to the only Team Leader
    r = await c.put(f"/api/v1/targets/team-leaders/{h['vikas']}", json=lvl(CR, 40 * L, 20 * L), headers=adm)
    assert r.status_code == 200, r.text
    async with AsyncSessionLocal() as s:                     # stored once: no duplicate company row
        assert (await s.execute(select(CompanyTarget).where(CompanyTarget.period_year == 2023,
                                                            CompanyTarget.period_month == 8))).scalar_one_or_none() is None
    p = await plan(h, "harsh")
    assert p["flow"] == "SINGLE_TEAM_LEADER" and [t["team_leader_id"] for t in p["teams"]] == [str(h["vikas"])]
    co = p["company"]
    assert co["source"] == "TEAM_LEADER" and D(co["sales_target"]) == CR       # the budget = Vikas's target, not 2 Cr
    assert D(co["allocated"]["sales_target"]) == CR and D(co["unallocated"]["sales_target"]) == 0
    # Lead Two is not a configured Team Leader here; Priya (reports to her) is assigned by the admin
    assert code(await c.put(f"/api/v1/targets/team-leaders/{h['tl2']}", json=lvl(L), headers=adm)) == "NOT_TEAM_LEADER"
    assert str(h["priya"]) in {f["employee_id"] for f in p["direct_fos"]}
    # Vikas splits it among his FOS, capped by what he received
    vk = tok(h["u_vikas"])
    assert (await c.post("/api/v1/targets/goals", headers=vk, json={"goals": [goal(h, "rahul", 25 * L, 10 * L, 5 * L)]})).status_code == 200
    r = await c.post("/api/v1/targets/goals", headers=vk, json={"goals": [goal(h, "f2", 75 * L + 1)]})
    assert r.status_code == 422 and code(r) == "EXCEEDS_ASSIGNED_TARGET"
    team = (await plan(h, "vikas"))["teams"][0]
    assert D(team["unallocated"]["sales_target"]) == 75 * L and D(team["unallocated"]["current_collection_target"]) == 30 * L
    assert D(team["unallocated"]["old_outstanding_collection_target"]) == 15 * L


@requires_db
@pytest.mark.asyncio
async def test_case_c_several_team_leaders_need_the_company_budget(h, present):
    c, adm = h["c"], tok(h["u_harsh"])
    r = await c.put(f"/api/v1/targets/team-leaders/{h['vikas']}", json=lvl(CR), headers=adm)
    assert r.status_code == 422 and code(r) == "COMPANY_TARGET_FIRST"
    await setup_vikas_team(h)                                  # company 1.5 Cr, Vikas 1 Cr
    assert (await c.put(f"/api/v1/targets/team-leaders/{h['tl2']}", json=lvl(50 * L, 10 * L, 10 * L), headers=adm)).status_code == 200
    p = await plan(h, "harsh")
    assert p["flow"] == "MULTIPLE_TEAM_LEADERS" and p["company"]["source"] == "COMPANY"
    co = p["company"]
    # allocations reconcile per field: Team Leader targets add up to the company allocation, nothing counted twice
    for f in ("sales_target", "current_collection_target", "old_outstanding_collection_target"):
        assert D(co["allocated"][f]) == sum(D(t[f]) for t in p["teams"])
        assert D(co["allocated"][f]) + D(co["unallocated"][f]) == D(co[f])
    assert D(co["unallocated"]["sales_target"]) == 0 and D(co["unallocated"]["current_collection_target"]) == 0
    # each team's FOS sum = its allocated, and a FOS appears under exactly one team
    seen = [f["employee_id"] for t in p["teams"] for f in t["fos"]]
    assert len(seen) == len(set(seen))
    vt = next(t for t in p["teams"] if t["team_leader_id"] == str(h["vikas"]))
    assert D(vt["allocated"]["sales_target"]) == sum(D(f["target"]["sales_goal"]) for f in vt["fos"]) == CR
    # Lead Two cannot touch Vikas's FOS
    r = await c.post("/api/v1/targets/goals", headers=tok(h["u_tl2"]), json={"goals": [goal(h, "rahul", 1)]})
    assert r.status_code == 403


@requires_db
@pytest.mark.asyncio
async def test_existing_saved_targets_are_kept_and_reported(h, present):
    """A FOS target saved before any Team Leader allocation, and outlet targets above it (as in the local data):
    shown and reported for reconciliation, never changed."""
    async with AsyncSessionLocal() as s:
        s.add(MonthlyGoal(period_year=2023, period_month=8, employee_id=h["rahul"], week=0, sales_goal=D(20 * L),
                          current_collection_goal=D(12 * L), old_outstanding_collection_goal=D(5 * L)))
        s.add(MonthlyTarget(period_year=2023, period_month=8, employee_id=h["rahul"], customer_id=h["O1"],
                            sales_target=D(25 * L), current_collection_target=D(125 * L // 10),
                            old_outstanding_collection_target=D(5 * L)))
        await s.commit()
    p = await plan(h, "harsh")
    vt = next(t for t in p["teams"] if t["team_leader_id"] == str(h["vikas"]))
    rahul = next(f for f in vt["fos"] if f["employee_id"] == str(h["rahul"]))
    assert rahul["target"]["sales_goal"] == f"{20 * L}.00"                     # shown as saved
    assert {fl["code"] for fl in rahul["flags"]} == {"TEAM_TARGET_MISSING", "OUTLETS_EXCEED_TARGET"}
    assert rahul["outlet_planning"]["over_planned"] is True and rahul["outlet_planning"]["complete"] is False
    assert {(i["name"], i["code"]) for i in p["reconciliation"]} >= {
        (rahul["employee_name"], "TEAM_TARGET_MISSING"), (rahul["employee_name"], "OUTLETS_EXCEED_TARGET")}
    assert vt["set"] is False                                    # no Team Leader target was invented
    tlp = await plan(h, "vikas")
    assert any(i["code"] == "TEAM_TARGET_MISSING" for i in tlp["reconciliation"])
    async with AsyncSessionLocal() as s:                         # nothing was reset, overwritten or reassigned
        g = (await s.execute(select(MonthlyGoal).where(MonthlyGoal.employee_id == h["rahul"]))).scalar_one()
        t = (await s.execute(select(MonthlyTarget).where(MonthlyTarget.employee_id == h["rahul"]))).scalar_one()
        assert (g.sales_goal, g.current_collection_goal, g.old_outstanding_collection_goal) == (D(20 * L), D(12 * L), D(5 * L))
        assert (t.sales_target, t.customer_id) == (D(25 * L), h["O1"])
        assert (await s.execute(select(TeamLeaderTarget).where(
            TeamLeaderTarget.team_leader_id == h["vikas"]))).scalar_one_or_none() is None


@requires_db
@pytest.mark.asyncio
async def test_deactivated_officer_target_is_kept_but_not_counted(h, present):
    """The planning view lists active officers only, so the caps do the same: the Team Leader can hand a deactivated
    officer's share to someone else, and that officer's saved target is never changed."""
    from sqlalchemy import update
    c, vk = h["c"], tok(h["u_vikas"])
    await setup_vikas_team(h)                                     # 1 Cr fully allocated: f5 holds 15 L
    r = await c.post("/api/v1/targets/goals", headers=vk, json={"goals": [goal(h, "f2", 35 * L, 750_000, 375_000)]})
    assert r.status_code == 422                                   # still counted while f5 is active
    async with AsyncSessionLocal() as s:
        await s.execute(update(User).where(User.id == h["u_f5"].id).values(is_active=False))
        await s.commit()
    try:
        team = (await plan(h, "vikas"))["teams"][0]
        assert D(team["unallocated"]["sales_target"]) == 15 * L and team["fos_count"] == 4
        r = await c.post("/api/v1/targets/goals", headers=vk, json={"goals": [goal(h, "f2", 35 * L, 750_000, 375_000)]})
        assert r.status_code == 200, r.text
        async with AsyncSessionLocal() as s:
            g = (await s.execute(select(MonthlyGoal).where(MonthlyGoal.employee_id == h["f5"], MonthlyGoal.week == 0))).scalar_one()
            assert g.sales_goal == D(15 * L)                      # kept as saved
    finally:
        async with AsyncSessionLocal() as s:
            await s.execute(update(User).where(User.id == h["u_f5"].id).values(is_active=True))
            await s.commit()
