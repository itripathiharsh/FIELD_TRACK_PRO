"""
Release 3.5: Statistics & Analytics - figures behind the charts, for the months the user picks.
Months used: Mar / Apr 2022 (no other test data there). Brand rules: active brands + Unattributed by default.
"""
from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.core.security import create_access_token, hash_password
from app.database import AsyncSessionLocal
from app.main import app
from app.models.brand import Brand
from app.models.customer import Customer
from app.models.employee import Employee
from app.models.employee_customer_assignment import EmployeeCustomerAssignment
from app.models.invoice import Invoice, InvoiceSource
from app.models.payment import Payment, PaymentBrandAllocation, PaymentMethod, PaymentSource, PaymentStatus
from app.models.territory import Territory
from app.models.user import Role, User
from app.services import analytics_service
from app.services.tally_sync_service import _get_system_user_id
from tests.conftest import requires_db


@pytest.fixture(autouse=True)
def _history_view_enabled(monkeypatch):
    """These tests cover the discontinued-brands history view, which is OFF by default (release 3.5 hides other
    brands everywhere; see tests/test_release_3_5_hide_discontinued.py). Enable it here."""
    from app.config import settings
    monkeypatch.setattr(settings, "show_discontinued_brands", True)

D = Decimal


def tok(u):
    return {"Authorization": f"Bearer {create_access_token(subject=str(u.id), role=u.role.value)}"}


def test_parse_months():
    assert analytics_service.parse_months("2022-04,2022-03,2022-04") == ["2022-03", "2022-04"]
    assert len(analytics_service.parse_months(None)) == 6
    with pytest.raises(Exception):
        analytics_service.parse_months("2022-13")


@pytest_asyncio.fixture
async def world():
    tag = uuid.uuid4().hex[:8]
    async with AsyncSessionLocal() as s:
        for key, name, active in (("usha", "USHA", True), (f"old{tag}", f"Old{tag}", False)):
            if not (await s.execute(select(Brand).where(Brand.normalized_name == key))).scalar_one_or_none():
                s.add(Brand(name=name, normalized_name=key, is_active=active))
        admin = User(email=f"an_adm_{tag}@fieldtrack.test", password_hash=hash_password("x"), role=Role.ADMIN, is_active=True)
        acct = User(email=f"an_acc_{tag}@fieldtrack.test", password_hash=hash_password("x"), role=Role.ACCOUNTANT, is_active=True)
        emp = User(email=f"an_emp_{tag}@fieldtrack.test", password_hash=hash_password("x"), role=Role.EMPLOYEE, is_active=True)
        zone = Territory(name=f"Zone {tag}")
        s.add_all([admin, acct, emp, zone])
        await s.flush()
        uid = await _get_system_user_id(s)
        big = Customer(name=f"Big {tag}", address="", contact_number="", created_by=uid, territory_id=zone.id)
        small = Customer(name=f"Small {tag}", address="", contact_number="", created_by=uid)
        s.add_all([big, small])
        await s.flush()
        fos = Employee(user_id=emp.id, full_name=f"Field {tag}", employee_code=f"AN{tag}")
        s.add(fos)
        await s.flush()
        s.add(EmployeeCustomerAssignment(employee_id=fos.id, customer_id=big.id, created_by=uid))   # Big is his alone

        def inv(c, n, d, amt, brand="USHA"):
            s.add(Invoice(customer_id=c.id, invoice_number=f"{n}-{tag}", invoice_date=d, amount=D(amt), brand=brand,
                          source=InvoiceSource.TALLY, source_reference=f"AN-{n}-{tag}", created_by=uid))
        inv(big, "M1", date(2022, 3, 5), "800000")
        inv(small, "M2", date(2022, 3, 9), "200000", brand=None)              # Unattributed: counted
        inv(big, "M3", date(2022, 3, 20), "50000", brand=f"Old{tag}")          # discontinued: hidden by default
        inv(big, "A1", date(2022, 4, 2), "300000")
        await s.flush()
        p = Payment(customer_id=big.id, amount=D("600000"), payment_date=date(2022, 3, 25), payment_method=PaymentMethod.CASH,
                    status=PaymentStatus.VERIFIED, source=PaymentSource.TALLY, source_reference=f"ANP1-{tag}", created_by=uid)
        q = Payment(customer_id=small.id, amount=D("100000"), payment_date=date(2022, 4, 3), payment_method=PaymentMethod.CASH,
                    status=PaymentStatus.VERIFIED, source=PaymentSource.TALLY, source_reference=f"ANP2-{tag}", created_by=uid)
        s.add_all([p, q])
        await s.flush()
        s.add(PaymentBrandAllocation(payment_id=p.id, brand="USHA", allocated_amount=D("600000")))
        await s.commit()
        ctx = {"tag": tag, "admin": admin, "acct": acct, "emp": emp, "zone": zone.id, "big": big.id, "small": small.id,
               "fos": fos.id}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        ctx["c"] = c
        yield ctx


async def get(w, who="admin", **params):
    r = await w["c"].get("/api/v1/reports/analytics", params={"months": "2022-03,2022-04", **params}, headers=tok(w[who]))
    assert r.status_code == 200, r.text
    return r.json()


def by_month(d):
    return {m["month"]: m for m in d["monthly"]}


@requires_db
@pytest.mark.asyncio
async def test_monthly_sales_collections_rate_and_outlets(world):
    d = await get(world)
    m = by_month(d)
    # March: 8 L USHA + 2 L Unattributed (the discontinued 50k is left out), 6 L collected
    assert D(m["2022-03"]["sales"]) >= D("1000000") and D(m["2022-03"]["collection"]) >= D("600000")
    z = await get(world, zone_id=str(world["zone"]))                  # only the Big outlet's zone: exact figures
    mz = by_month(z)
    assert mz["2022-03"]["sales"] == "800000.00" and mz["2022-03"]["collection"] == "600000.00"
    assert mz["2022-03"]["collection_rate"] == 75.0 and mz["2022-03"]["active_outlets"] == 1
    assert mz["2022-04"]["sales"] == "300000.00" and mz["2022-04"]["collection"] == "0.00"
    assert z["top_outlets"][0]["customer_id"] == str(world["big"]) and z["top10_share"] == 100.0
    assert [x["zone"] for x in z["zones"]] == [f"Zone {world['tag']}"]


@requires_db
@pytest.mark.asyncio
async def test_brand_mix_scope_and_comparison(world):
    z = await get(world)
    brands = {b["brand"]: b for b in z["brands"]}
    assert f"Old{world['tag']}" not in brands                                   # discontinued hidden by default
    hist = {b["brand"]: b for b in (await get(world, include_inactive_brands="true"))["brands"]}
    assert D(hist[f"Old{world['tag']}"]["by_month"]["2022-03"]) == D("50000")  # shown in the history view
    # one brand selected: only its sales and only the collections allocated to it
    u = await get(world, brand="USHA", zone_id=str(world["zone"]))
    mu = by_month(u)
    assert mu["2022-03"]["sales"] == "800000.00" and mu["2022-03"]["collection"] == "600000.00"
    assert [b["brand"] for b in u["brands"]] == ["USHA"] and u["brands"][0]["by_month"]["2022-04"] == "300000.00"


@requires_db
@pytest.mark.asyncio
async def test_permissions_and_shape(world):
    assert (await world["c"].get("/api/v1/reports/analytics", headers=tok(world["emp"]))).status_code == 403
    d = await get(world, who="acct")
    assert d["months"] == ["2022-03", "2022-04"]
    assert [b["label"] for b in d["ageing"]["buckets"]] == ["Under 15 days", "15-30 days", "30-60 days", "60-90 days", "Over 90 days"]
    r = await world["c"].get("/api/v1/reports/analytics", params={"months": "bad"}, headers=tok(world["admin"]))
    assert r.status_code == 422


@requires_db
@pytest.mark.asyncio
async def test_fos_this_month_vs_last_month_and_daily_running_total(world):
    c, h = world["c"], tok(world["admin"])
    r = await c.get("/api/v1/reports/analytics/fos", params={"month": "2022-04"}, headers=h)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["month"] == "2022-04" and d["previous_month"] == "2022-03"
    me = next(f for f in d["fos"] if f["employee_id"] == str(world["fos"]))
    # his outlet (Big): April 3 L vs March 8 L (the discontinued brand's 50k is left out); collected 0 vs 6 L
    assert me["sales_current"] == "300000.00" and me["sales_previous"] == "800000.00" and me["sales_change_pct"] == -62.5
    assert me["collection_current"] == "0.00" and me["collection_previous"] == "600000.00" and me["outlets"] == 1
    one = (await c.get("/api/v1/reports/analytics/fos", params={"month": "2022-04", "employee_id": str(world["fos"])}, headers=h)).json()
    pts = {p["day"]: p for p in one["daily"]["points"]}
    assert one["daily"]["label"] == f"Field {world['tag']}"
    assert pts[1]["sales_current"] == "0.00" and pts[2]["sales_current"] == "300000.00"       # invoice on 2 April
    assert pts[4]["sales_previous"] == "0.00" and pts[5]["sales_previous"] == "800000.00"     # invoice on 5 March
    assert pts[31]["sales_current"] is None and pts[31]["sales_previous"] == "800000.00"      # April has 30 days
    assert one["same_day"]["day"] == 30 and one["same_day"]["sales_previous"] == "800000.00"
    assert (await c.get("/api/v1/reports/analytics/fos", headers=tok(world["emp"]))).status_code == 403
