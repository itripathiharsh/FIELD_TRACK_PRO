"""
Release 3.5: the client works only with the ACTIVE brand master (USHA, Zebronics, VU, Singer, RR). With
``settings.show_discontinued_brands`` off (the default) other brands and outlets that belong only to them are shown
nowhere: not in outlet lists / search / map, not by id, not on visits, not in the history view. Records are kept.

Isolation: every assertion is scoped to a zone and brands created by the test.
"""
from __future__ import annotations

import uuid
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.config import settings
from app.core.security import create_access_token, hash_password
from app.database import AsyncSessionLocal
from app.exceptions.custom import BaseAPIException
from app.main import app
from app.models.brand import Brand
from app.models.customer import Customer
from app.models.customer_brand import CustomerBrand
from app.models.invoice import Invoice, InvoiceSource
from app.models.territory import Territory
from app.models.user import Role, User
from app.repositories.customer_repo import CustomerRepository
from app.services import brand_scope
from app.services.invoice_service import list_invoices_for_customer
from app.services.tally_sync_service import _get_system_user_id
from tests.conftest import requires_db

D = Decimal


@pytest_asyncio.fixture
async def world():
    """A zone with: an active-brand outlet, an outlet linked only to a discontinued brand, an unbranded outlet
    (created in FieldTrack, no brand link yet), and an outlet linked to both."""
    tag = uuid.uuid4().hex[:8]
    live, old = f"Live{tag}", f"Old{tag}"
    async with AsyncSessionLocal() as s:
        live_b = Brand(name=live, normalized_name=live.lower(), is_active=True)
        old_b = Brand(name=old, normalized_name=old.lower(), is_active=False)
        s.add_all([live_b, old_b])
        uid = await _get_system_user_id(s)
        zone = Territory(name=f"Hide Zone {tag}")
        s.add(zone)
        await s.flush()
        ids = {}
        for key, brands in (("active", [live_b]), ("old", [old_b]), ("none", []), ("mixed", [live_b, old_b])):
            c = Customer(name=f"Hide {key} {tag}", address="", contact_number="", created_by=uid,
                         territory_id=zone.id, tally_is_debtor=True)
            s.add(c)
            await s.flush()
            ids[key] = c.id
            for b in brands:
                s.add(CustomerBrand(customer_id=c.id, brand=b.name, brand_id=b.id))
        for i, (k, b) in enumerate((("mixed", live), ("mixed", old))):
            s.add(Invoice(customer_id=ids[k], invoice_number=f"H{tag}-{i}", invoice_date=date(2024, 1, 10),
                          amount=D("100.00"), brand=b, source=InvoiceSource.TALLY,
                          source_reference=f"HIDE-{tag}-{i}", created_by=uid))
        admin = User(email=f"admin_hide_{tag}@fieldtrack.test", password_hash=hash_password("Admin123!"),
                     role=Role.ADMIN, is_active=True)
        s.add(admin)
        await s.commit()
        yield {"zone": zone.id, "ids": ids, "old": old, "live": live, "admin": admin}


@requires_db
@pytest.mark.asyncio
async def test_default_is_hidden_and_history_switch_is_ignored(world):
    assert settings.show_discontinued_brands is False
    async with AsyncSessionLocal() as s:
        sc = await brand_scope.load_scope(s, True)          # the request asked for history...
        assert sc.include_inactive is False                  # ...but it is not honoured
        assert sc.hidden_names == []                         # discontinued names are never sent to a screen
        assert world["old"] not in sc.describe() and world["live"] in sc.describe()
        assert brand_scope.history_allowed(True) is False


@requires_db
@pytest.mark.asyncio
async def test_outlet_lists_and_lookups_hide_discontinued_only_outlets(world):
    ids = world["ids"]
    async with AsyncSessionLocal() as s:
        rows, total = await CustomerRepository(s).list_by_territory(territory_id=world["zone"], limit=100)
        assert {c.id for c in rows} == {ids["active"], ids["none"], ids["mixed"]} and total == 3
        rows, _ = await CustomerRepository(s).list_by_territory(territory_id=world["zone"], search=f"Hide old")
        assert ids["old"] not in {c.id for c in rows}
        assert await brand_scope.is_outlet_visible(s, ids["active"])
        assert await brand_scope.is_outlet_visible(s, ids["none"])
        assert not await brand_scope.is_outlet_visible(s, ids["old"])
        with pytest.raises(BaseAPIException) as e:
            await brand_scope.assert_outlet_in_brand_scope(s, ids["old"])
        assert e.value.status_code == 404
        # a discontinued brand's invoice never shows, even on an outlet that also has an active brand
        assert {i.brand for i in await list_invoices_for_customer(ids["mixed"], s)} == {world["live"]}


@requires_db
@pytest.mark.asyncio
async def test_api_answers_not_found_for_discontinued_only_outlet(world):
    h = {"Authorization": f"Bearer {create_access_token(subject=str(world['admin'].id), role=Role.ADMIN.value)}"}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        for path in ("", "/account", "/invoices"):
            assert (await c.get(f"/api/v1/customers/{world['ids']['old']}{path}", headers=h)).status_code == 404
        assert (await c.get(f"/api/v1/customers/{world['ids']['active']}", headers=h)).status_code == 200
        listed = (await c.get("/api/v1/customers", params={"territory_id": str(world["zone"]), "limit": 100},
                              headers=h)).json()
        names = {r["name"] for r in (listed["items"] if isinstance(listed, dict) else listed)}
        assert not any(" old " in n for n in names) and any(" active " in n for n in names)


@requires_db
@pytest.mark.asyncio
async def test_setting_brings_the_history_view_back(world, monkeypatch):
    monkeypatch.setattr(settings, "show_discontinued_brands", True)
    async with AsyncSessionLocal() as s:
        assert (await brand_scope.load_scope(s, True)).include_inactive is True
        assert await brand_scope.is_outlet_visible(s, world["ids"]["old"])
        rows, total = await CustomerRepository(s).list_by_territory(territory_id=world["zone"], limit=100)
        assert world["ids"]["old"] in {c.id for c in rows} and total == 4
