"""
Release 3.5 phase 3: two Tally companies (SGRG Services + SGRG Technologies) isolated end to end.

Each test builds its own pair of companies (unique GUIDs) with one agent each, exactly as the client VM will run:
one agent instance per company. Tally GUIDs start with the company GUID, as in real Tally exports.
"""
from __future__ import annotations

import uuid
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, func, select

from app.core.security import create_access_token, hash_password
from app.database import AsyncSessionLocal
from app.main import app
from app.models.brand import Brand
from app.models.invoice import Invoice, InvoiceSource
from app.models.tally_company import TallyCompany
from app.models.tally_debtor_ledger import TallyDebtorLedger
from app.models.tally_ledger import TallyOpenBill
from app.models.user import Role, User
from tests.conftest import requires_db

CUTOVER = "2026-11-07"


@pytest_asyncio.fixture
async def two():
    tag = uuid.uuid4().hex[:8]
    ga = f"{tag}a0-0000-4000-8000-00000000000a"
    gb = f"{tag}b0-0000-4000-8000-00000000000b"
    async with AsyncSessionLocal() as s:
        for key, name in (("rr", "RR"), ("usha", "USHA"), ("singer", "Singer")):
            b = (await s.execute(select(Brand).where(Brand.normalized_name == key))).scalar_one_or_none()
            if b is None:
                s.add(Brand(name=name, normalized_name=key, is_active=True))
        await s.flush()
        # the "Singer Sales" voucher-type rule the 3.5 migration seeds where the brands exist (production has it; a
        # brand-new test database has no brands at migration time, so it is created here)
        from app.models.brand_attribution import TallyBrandRule
        if (await s.execute(select(TallyBrandRule).where(TallyBrandRule.match_type == "VOUCHER_TYPE",
                                                         TallyBrandRule.pattern == "singer sales"))).first() is None:
            singer = (await s.execute(select(Brand).where(Brand.normalized_name == "singer"))).scalar_one()
            s.add(TallyBrandRule(match_type="VOUCHER_TYPE", pattern="singer sales", brand_id=singer.id,
                                 is_active=True, note="test: as seeded by migration g5b1"))
        admin = User(email=f"admin_35c_{tag}@fieldtrack.test", password_hash=hash_password("Admin123!"),
                     role=Role.ADMIN, is_active=True)
        s.add(admin)
        await s.commit()
        admin_id = admin.id
    h = {"Authorization": f"Bearer {create_access_token(subject=str(admin_id), role=Role.ADMIN.value)}"}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        # SGRG Technologies is registered by the admin BEFORE its agent connects: brand RR, cut-over date.
        r = await c.post("/api/v1/integrations/tally/companies", headers=h, json={
            "guid": gb, "name": f"SGRG TECHNOLOGIES {tag}", "short_name": "SGRG Technologies",
            "brand": "RR", "cutover_date": CUTOVER})
        assert r.status_code == 201, r.text
        agents = {}
        for key, guid, name in (("a", ga, f"SGRG SERVICES {tag}"), ("b", gb, f"SGRG TECHNOLOGIES {tag}")):
            reg = await c.post("/api/v1/integrations/tally/agents", json={"name": f"MC{key}{tag}", "organization_id": "o"},
                               headers=h)
            assert reg.status_code == 201, reg.text
            ah = {"X-Agent-Id": reg.json()["agent"]["id"], "X-Agent-Key": reg.json()["api_key"]}
            hb = await c.post("/api/v1/integrations/tally/heartbeat", headers=ah, json={
                "agent_version": "3.1.0", "tally_status": "ONLINE", "company_name": name, "company_guid": guid})
            assert hb.status_code == 200, hb.text
            agents[key] = ah
        yield {"c": c, "h": h, "tag": tag, "ga": ga, "gb": gb, "a": agents["a"], "b": agents["b"]}
    async with AsyncSessionLocal() as s:  # keep the shared test database single-company for other tests
        await s.execute(delete(TallyCompany).where(TallyCompany.guid.in_([ga, gb])))
        await s.commit()


async def post(e, agent, kind, body, status=200):
    body = {"batch_id": str(uuid.uuid4()), **body}
    r = await e["c"].post(f"/api/v1/integrations/tally/sync/{kind}", json=body, headers=e[agent])
    assert r.status_code == status, r.text
    return r.json()


def led(e, co, n, parent="Sundry Debtors", **kw):
    g = e["ga"] if co == "a" else e["gb"]
    return {"guid": f"{g}-L{n}", "name": kw.pop("name", f"MC Shop {e['tag']} {co}{n}"), "is_debtor": True,
            "parent": parent, "opening_balance": "0", "closing_balance": "0", **kw}


def sale(e, co, n, ledger_n, amount, d="2026-11-20", vtype="Sales"):
    g = e["ga"] if co == "a" else e["gb"]
    lg = led(e, co, ledger_n)
    return {"guid": f"{g}-V{n}", "alter_id": 1, "date": d, "voucher_type": vtype, "voucher_parent": "Sales",
            "voucher_number": f"{co}/{e['tag']}/{n}",
            "debtor_lines": [{"ledger_name": lg["name"], "ledger_guid": lg["guid"], "amount": f"-{amount}"}],
            "counter_lines": []}


async def seed(e):
    snap = {"is_final_chunk": True, "period_start": "2026-04-01", "as_of": datetime.now(timezone.utc).isoformat()}
    await post(e, "a", "ledgers", {"company_guid": e["ga"], "snapshot_id": f"LA-{uuid.uuid4().hex}", **snap,
                                   "ledgers": [led(e, "a", 1, "Raunak Usha", brand="USHA"), led(e, "a", 2)]})
    await post(e, "b", "ledgers", {"company_guid": e["gb"], "snapshot_id": f"LB-{uuid.uuid4().hex}", **snap,
                                   "ledgers": [led(e, "b", 1, "Raunak Usha", brand="USHA")]})
    await post(e, "a", "vouchers", {"company_guid": e["ga"], "vouchers": [sale(e, "a", 1, 1, 1000), sale(e, "a", 2, 2, 2000)]})
    await post(e, "b", "vouchers", {"company_guid": e["gb"], "vouchers": [sale(e, "b", 1, 1, 500)]})


async def inv(ref):
    async with AsyncSessionLocal() as s:
        return (await s.execute(select(Invoice).where(Invoice.source_reference == ref))).scalar_one_or_none()


@requires_db
@pytest.mark.asyncio
async def test_rows_carry_company_and_a_batch_for_another_company_is_refused(two):
    e = two
    await seed(e)
    a1, b1 = await inv(f"{e['ga']}-V1"), await inv(f"{e['gb']}-V1")
    assert a1.company_guid == e["ga"] and b1.company_guid == e["gb"]
    # Agent A is bound to SGRG Services: a batch for SGRG Technologies is refused, and a heartbeat never re-binds it.
    await post(e, "a", "vouchers", {"company_guid": e["gb"], "vouchers": []}, status=409)
    hb = await e["c"].post("/api/v1/integrations/tally/heartbeat", headers=e["a"], json={
        "agent_version": "3.1.0", "tally_status": "ONLINE", "company_guid": e["gb"]})
    assert hb.status_code == 200
    await post(e, "a", "vouchers", {"company_guid": e["gb"], "vouchers": []}, status=409)


@requires_db
@pytest.mark.asyncio
async def test_manifest_of_one_company_never_retires_the_other(two):
    e = two
    await seed(e)
    # Services' manifest lists only V1 (V2 was deleted in Services' Tally). Technologies' V1 is not in it.
    res = await post(e, "a", "manifest", {"company_guid": e["ga"], "snapshot_id": f"M-{uuid.uuid4().hex}",
                                          "window_from": "2026-11-01", "window_to": "2026-11-30",
                                          "is_final_chunk": True, "guids": [f"{e['ga']}-V1"]})
    assert (await inv(f"{e['ga']}-V2")).source == InvoiceSource.TALLY_RETIRED      # positive control
    assert (await inv(f"{e['ga']}-V1")).source == InvoiceSource.TALLY
    assert (await inv(f"{e['gb']}-V1")).source == InvoiceSource.TALLY              # other company untouched
    rec = await e["c"].post("/api/v1/integrations/tally/sync/reconcile", headers=e["a"], json={
        "batch_id": str(uuid.uuid4()), "company_guid": e["ga"], "window_from": "2026-11-01", "window_to": "2026-11-30",
        "entries": [{"guid": f"{e['ga']}-V1", "alter_id": 1}]})
    assert rec.status_code == 200 and f"{e['gb']}-V1" not in rec.json()["extra"]


@requires_db
@pytest.mark.asyncio
async def test_ledger_and_bills_snapshots_stay_inside_their_company(two):
    e = two
    await seed(e)
    snap = {"is_final_chunk": True, "period_start": "2026-04-01", "as_of": datetime.now(timezone.utc).isoformat()}
    res = await post(e, "b", "ledgers", {"company_guid": e["gb"], "snapshot_id": f"LB2-{uuid.uuid4().hex}", **snap,
                                         "ledgers": [led(e, "b", 1, "Raunak Usha", brand="USHA")]})
    async with AsyncSessionLocal() as s:
        a_leds = (await s.execute(select(TallyDebtorLedger.is_debtor).where(
            TallyDebtorLedger.tally_guid.in_([f"{e['ga']}-L1", f"{e['ga']}-L2"])))).scalars().all()
    assert a_leds == [True, True], "Technologies' ledger snapshot must not mark Services' ledgers as gone"

    bill = lambda co, n: {"ledger_name": led(e, co, n)["name"], "ledger_guid": led(e, co, n)["guid"],
                          "bill_name": f"{co}/{e['tag']}/{n}", "bill_date": "2026-11-20", "pending_amount": "-100"}
    await post(e, "a", "bills", {"company_guid": e["ga"], "snapshot_id": f"BA-{uuid.uuid4().hex}", "as_of_date": "2026-11-28",
                                 "is_final_chunk": True, "bills": [bill("a", 1)]})
    await post(e, "b", "bills", {"company_guid": e["gb"], "snapshot_id": f"BB-{uuid.uuid4().hex}", "as_of_date": "2026-11-28",
                                 "is_final_chunk": True, "bills": [bill("b", 1)]})
    async with AsyncSessionLocal() as s:
        n = (await s.execute(select(func.count()).select_from(TallyOpenBill).where(
            TallyOpenBill.bill_name.in_([f"a/{e['tag']}/1", f"b/{e['tag']}/1"]),
            TallyOpenBill.as_of_date == date(2026, 11, 28)))).scalar()
    assert n == 2, "the second company's bills snapshot must not delete the first company's open bills"


@requires_db
@pytest.mark.asyncio
async def test_technologies_contributes_only_rr_from_the_cutover(two):
    e = two
    await seed(e)
    b1 = await inv(f"{e['gb']}-V1")
    assert b1.brand == "RR", "every SGRG Technologies record is RR, whatever the ledger group says"
    await post(e, "b", "vouchers", {"company_guid": e["gb"], "vouchers": [
        sale(e, "b", 2, 1, 700, d="2026-11-05"),                         # before the cut-over
        sale(e, "b", 3, 1, 800, vtype="Singer Sales"),                   # Tally says Singer: not RR
    ]})
    assert await inv(f"{e['gb']}-V2") is None
    assert await inv(f"{e['gb']}-V3") is None
    a1 = await inv(f"{e['ga']}-V1")
    assert a1.brand == "USHA", "SGRG Services keeps its own brands"
    summ = (await e["c"].get("/api/v1/integrations/tally/companies/brand-summary", headers=e["h"])).json()
    rr = [x for x in summ["invoices"] if x["company_guid"] == e["gb"]]
    assert rr == [{"company": "SGRG Technologies", "company_guid": e["gb"], "brand": "RR", "count": 1, "amount": "500.00"}]


@requires_db
@pytest.mark.asyncio
async def test_same_dealer_is_one_outlet_and_intercompany_ledger_is_excluded(two):
    e = two
    code = f"SGRGUS9{e['tag'][:5]}".upper()
    await post(e, "a", "ledgers", {"company_guid": e["ga"], "ledgers": [
        led(e, "a", 7, aliases=[code], outlet_code=code),
        led(e, "a", 8, name=f"SGRG TECHNOLOGIES {e['tag']}"),            # stock-transfer account in Services' Tally
    ]})
    await post(e, "b", "ledgers", {"company_guid": e["gb"], "ledgers": [
        led(e, "b", 7, name=f"Different spelling {e['tag']}", aliases=[code], outlet_code=code)]})
    async with AsyncSessionLocal() as s:
        rows = {g: (cid, scope) for g, cid, scope in (await s.execute(select(
            TallyDebtorLedger.tally_guid, TallyDebtorLedger.customer_id, TallyDebtorLedger.business_scope).where(
            TallyDebtorLedger.tally_guid.in_([f"{e['ga']}-L7", f"{e['gb']}-L7", f"{e['ga']}-L8"])))).all()}
    assert rows[f"{e['ga']}-L7"][0] == rows[f"{e['gb']}-L7"][0], "same dealer code = the same outlet"
    assert rows[f"{e['ga']}-L8"][1] == "EXCLUDED", "an account named after another SGRG company is inter-company"
