"""
Release 3.5 phase 2: one active-brand scope across Dashboard, Financial & BI (every view), Outstanding & Ageing,
Collections Workbench, Monthly Snapshots, brand filter options and the Excel exports.

Isolation: every assertion is scoped to a zone created by the test, so other tests' data never counts.
"""
from __future__ import annotations

import io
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
from app.models.invoice import Invoice, InvoiceSource
from app.models.payment import Payment, PaymentBrandAllocation, PaymentMethod, PaymentSource, PaymentStatus
from app.models.territory import Territory
from app.models.user import Role, User
from app.services import dashboard_service
from app.services.brand_scope import BrandScope, NO_BRAND_MATCH, scoped_filter
from app.services.collections_service import get_collections_overview
from app.services.report_service import ReportService as RS
from app.services.tally_sync_service import _get_system_user_id
from tests.conftest import requires_db


@pytest.fixture(autouse=True)
def _history_view_enabled(monkeypatch):
    """These tests cover the discontinued-brands history view, which is OFF by default (release 3.5 hides other
    brands everywhere; see tests/test_release_3_5_hide_discontinued.py). Enable it here."""
    from app.config import settings
    monkeypatch.setattr(settings, "show_discontinued_brands", True)

D = Decimal
M = "2024-01"


def test_scoped_filter_pure():
    sc = BrandScope(include_inactive=False, active=("RR", "USHA"), inactive=("Oppo",), active_keys=frozenset({"rr", "usha"}))
    assert scoped_filter(sc, None) == "RR,USHA,Unattributed"
    assert scoped_filter(sc, "USHA,Oppo") == "USHA"
    assert scoped_filter(sc, "Oppo") == NO_BRAND_MATCH
    assert scoped_filter(sc, "Unattributed") == "Unattributed"
    assert sc.allows("usha") and sc.allows("Unbranded") and sc.allows(None) and not sc.allows("Oppo")
    full = BrandScope(include_inactive=True, active=("RR",), inactive=("Oppo",), active_keys=frozenset({"rr"}))
    assert scoped_filter(full, None) is None and scoped_filter(full, "Oppo") == "Oppo" and full.allows("Oppo")


@pytest_asyncio.fixture
async def world():
    """A zone with: an active-brand outlet (USHA), a discontinued-only outlet (an inactive test brand), and a mixed
    outlet with an unbranded invoice. Receipts follow the same brands."""
    tag = uuid.uuid4().hex[:8]
    old_brand = f"OldBrand{tag}"
    async with AsyncSessionLocal() as s:
        if not (await s.execute(select(Brand).where(Brand.normalized_name == "usha"))).scalar_one_or_none():
            s.add(Brand(name="USHA", normalized_name="usha", is_active=True))
        else:
            (await s.execute(select(Brand).where(Brand.normalized_name == "usha"))).scalar_one().is_active = True
        s.add(Brand(name=old_brand, normalized_name=old_brand.lower(), is_active=False))
        uid = await _get_system_user_id(s)
        zone = Territory(name=f"Scope Zone {tag}")
        s.add(zone)
        await s.flush()
        outlets = {}
        for key in ("active", "old", "mixed"):
            c = Customer(name=f"Scope {key} {tag}", address="", contact_number="", created_by=uid,
                         territory_id=zone.id, tally_is_debtor=True)
            s.add(c)
            await s.flush()
            outlets[key] = c.id
        # A month of its own (other tests' outlet snapshots in the shared DB would switch the source).
        today = date(2024, 1, 15)
        inv = [("active", "USHA", "1000.00"), ("old", old_brand, "5000.00"), ("mixed", None, "300.00"),
               ("mixed", old_brand, "700.00")]
        for i, (k, b, amt) in enumerate(inv):
            s.add(Invoice(customer_id=outlets[k], invoice_number=f"S{tag}-{i}", invoice_date=today, amount=D(amt),
                          brand=b, source=InvoiceSource.TALLY, source_reference=f"SCOPE-{tag}-{i}", created_by=uid))
        for i, (k, b, amt) in enumerate([("active", "USHA", "400.00"), ("old", old_brand, "2000.00")]):
            p = Payment(customer_id=outlets[k], amount=D(amt), payment_date=today, payment_method=PaymentMethod.CASH,
                        status=PaymentStatus.VERIFIED, source=PaymentSource.TALLY, source_reference=f"SCOPE-P-{tag}-{i}",
                        created_by=uid)
            s.add(p)
            await s.flush()
            s.add(PaymentBrandAllocation(payment_id=p.id, brand=b, allocated_amount=D(amt)))
        admin = User(email=f"admin_35s_{tag}@fieldtrack.test", password_hash=hash_password("Admin123!"),
                     role=Role.ADMIN, is_active=True)
        s.add(admin)
        await s.commit()
        yield {"zone": zone.id, "old": old_brand, "outlets": outlets, "admin": admin, "tag": tag}


@requires_db
@pytest.mark.asyncio
async def test_bi_dashboard_outstanding_share_one_scope(world):
    z, old = world["zone"], world["old"]
    async with AsyncSessionLocal() as s:
        act = await RS.get_business_bi_dashboard(s, zone_id=z, month=M)
        assert {r.brand for r in act.brand_summaries} == {"USHA", "Unattributed"}
        assert act.total_sales == D("1300.00") and act.total_collection == D("400.00")
        for view in (act.zone_summaries, act.area_summaries, act.fos_summaries, act.raw_outlet_rows):
            assert old not in {r.brand for r in view}
        assert old in act.hidden_brands and act.brand_scope == "active"

        full = await RS.get_business_bi_dashboard(s, zone_id=z, month=M, include_inactive_brands=True)
        assert {r.brand for r in full.brand_summaries} == {"USHA", "Unattributed", old}
        assert full.total_sales == D("7000.00") and full.total_collection == D("2400.00")

        dash = await dashboard_service.get_dashboard_summary(world["admin"], s, zone_id=z, month=M)
        assert [r.brand for r in dash.brand_breakdown] == [r.brand for r in act.brand_summaries]
        assert dash.kpis.total_sales == act.total_sales and dash.kpis.total_market_outstanding == act.total_market_outstanding
        assert dash.applied_brands == [] and old in dash.hidden_brands

        rows = await RS.get_outstanding_ageing_report(s, zone_id=z, month=M)
        assert old not in {r.brand for r in rows}
        summ = await RS.get_outstanding_summary(s, zone_id=z, month=M)
        assert summ.market_outstanding == act.total_market_outstanding

        # Selecting only a discontinued brand in the active scope shows nothing (never a silent "all").
        none = await RS.get_business_bi_dashboard(s, zone_id=z, month=M, brand=old)
        assert none.brand_summaries == [] and none.total_sales == D("0.00")
        hist = await RS.get_business_bi_dashboard(s, zone_id=z, month=M, brand=old, include_inactive_brands=True)
        assert [r.brand for r in hist.brand_summaries] == [old]


@requires_db
@pytest.mark.asyncio
async def test_collections_workbench_hides_discontinued_only_outlets(world):
    async with AsyncSessionLocal() as s:
        act = await get_collections_overview(s, territory_id=world["zone"], limit=None)
        ids = {r.customer_id for r in act.outlets}
        assert world["outlets"]["old"] not in ids
        assert {world["outlets"]["active"], world["outlets"]["mixed"]} <= ids
        full = await get_collections_overview(s, territory_id=world["zone"], limit=None, include_inactive_brands=True)
        assert world["outlets"]["old"] in {r.customer_id for r in full.outlets}
        assert act.totals.total_invoiced < full.totals.total_invoiced


@requires_db
@pytest.mark.asyncio
async def test_api_filter_options_exports_and_periods_follow_the_scope(world):
    from openpyxl import load_workbook
    h = {"Authorization": f"Bearer {create_access_token(subject=str(world['admin'].id), role=Role.ADMIN.value)}"}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        opts = (await c.get("/api/v1/brands/filter-options", headers=h)).json()
        assert world["old"] not in {o["name"] for o in opts}
        opts = (await c.get("/api/v1/brands/filter-options", params={"include_inactive_brands": "true"}, headers=h)).json()
        assert world["old"] in {o["name"] for o in opts}

        for scope, expect_old in (("false", False), ("true", True)):
            r = await c.get("/api/v1/reports/business-summary/export",
                            params={"zone_id": str(world["zone"]), "month": M, "format": "xlsx", "include_inactive_brands": scope},
                            headers=h)
            assert r.status_code == 200, r.text
            wb = load_workbook(io.BytesIO(r.content))
            text = " ".join(str(v) for ws in wb.worksheets for row in ws.iter_rows(values_only=True) for v in row if v)
            assert (world["old"] in text.replace("discontinued hidden", "")) == expect_old or not expect_old
            assert "Brand scope" in text
            if not expect_old:
                # the hidden brand is named only in the scope note, never as a data row
                for ws in wb.worksheets:
                    for row in ws.iter_rows(values_only=True):
                        if row and row[0] == world["old"]:
                            raise AssertionError("discontinued brand exported as a row")

        per = await c.get("/api/v1/reports/monthly-periods", headers=h)
        assert per.status_code == 200 and all(p["brand_scope"] == "active" for p in per.json())
