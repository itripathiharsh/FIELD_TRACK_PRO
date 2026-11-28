"""
Release 3.5 phase 1: RR / Singer brand attribution, one rule for sync and history, reversible re-attribution.
"""
from __future__ import annotations

import uuid
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select

from app.core.security import create_access_token, hash_password
from app.database import AsyncSessionLocal
from app.main import app
from app.models.brand import Brand
from app.models.brand_attribution import BrandAttributionAudit, TallyBrandRule
from app.models.customer_brand import CustomerBrand
from app.models.invoice import Invoice
from app.models.payment import Payment, PaymentBrandAllocation
from app.models.tally_debtor_ledger import TallyDebtorLedger
from app.models.user import Role, User
from app.services.brand_attribution import (
    SRC_COMPANY, SRC_GROUP_NAME, SRC_LEDGER_GROUP, SRC_NONE, SRC_OVERRIDE, SRC_TALLY_LEDGER, SRC_VOUCHER_TYPE,
    BrandContext, norm, reattribute, revert_run,
)
from tests.conftest import requires_db

D = Decimal


# ---------------------------------------------------------------------------
# Pure precedence (no database)
# ---------------------------------------------------------------------------

def _ctx() -> BrandContext:
    c = BrandContext()
    c.voucher_rules = {"rr sales": "RR", "singer sales": "Singer"}
    c.group_rules = {"sandeep jha confirmed": "VU"}
    c.company_brand = {"TECH-GUID": "RR"}
    c.tokens = {"rr": "RR", "singer": "Singer", "usha": "USHA", "vu": "VU", "zebronics": "Zebronics",
                "zebronic": "Zebronics", "zbr": "Zebronics", "oppo": "Oppo", "philips": "Philips"}
    return c


def test_norm_collapses_case_and_spaces():
    assert norm("  RR   Sales ") == "rr sales"
    assert norm("Sales  Unnao") == "sales unnao"


def test_voucher_type_beats_the_ledger_brand_rr_sales_on_a_usha_ledger():
    d = _ctx().decide(voucher_type="RR Sales", tally_brand="USHA", parent_group="Raunak Usha")
    assert (d.brand, d.source) == ("RR", SRC_VOUCHER_TYPE)
    d = _ctx().decide(voucher_type="Singer  Sales", parent_group="Sundry Debtors Singer")
    assert (d.brand, d.source) == ("Singer", SRC_VOUCHER_TYPE)


def test_precedence_company_override_group_rule_tally_group_name_none():
    c = _ctx()
    assert c.decide(company_guid="TECH-GUID", voucher_type="Singer Sales").source == SRC_COMPANY
    assert c.decide(voucher_type="Sales", override="VU", tally_brand="USHA").brand == "VU"
    assert c.decide(voucher_type="Sales", override="VU").source == SRC_OVERRIDE
    assert c.decide(parent_group="Sandeep  Jha CONFIRMED", tally_brand="USHA").source == SRC_LEDGER_GROUP
    assert c.decide(parent_group="Some Group", tally_brand="Philips").source == SRC_TALLY_LEDGER
    d = c.decide(parent_group="Dharmendra (RR)")
    assert (d.brand, d.source) == ("RR", SRC_GROUP_NAME)
    assert c.decide(parent_group="Yogesh Shrivastav Singer").brand == "Singer"
    assert c.decide(parent_group="ZEBRONIC(SANDEEP)").brand == "Zebronics"


def test_person_named_and_ambiguous_groups_stay_unattributed():
    c = _ctx()
    for grp in ("Sandeep Jha", "Sunil Kumar 2.0", "Sundry Debtors", "Harrier Traders", None):
        d = c.decide(voucher_type="Sales", parent_group=grp)
        assert (d.brand, d.source) == (None, SRC_NONE), grp
    assert c.decide(parent_group="RR Usha Combined").brand is None  # names two brands: ambiguous
    assert c.decide(tally_brand="General").brand is None


# ---------------------------------------------------------------------------
# Against the database, through the agent API
# ---------------------------------------------------------------------------

@pytest_asyncio.fixture
async def env():
    tag = uuid.uuid4().hex[:8]
    async with AsyncSessionLocal() as s:
        for key, name in (("rr", "RR"), ("singer", "Singer"), ("usha", "USHA")):
            if not (await s.execute(select(Brand).where(Brand.normalized_name == key))).scalar_one_or_none():
                s.add(Brand(name=name, normalized_name=key, is_active=True))
        await s.flush()
        for pattern, key in (("rr sales", "rr"), ("singer sales", "singer")):
            bid = (await s.execute(select(Brand.id).where(Brand.normalized_name == key))).scalar_one()
            rule = (await s.execute(select(TallyBrandRule).where(TallyBrandRule.match_type == "VOUCHER_TYPE",
                                                                 TallyBrandRule.pattern == pattern))).scalar_one_or_none()
            if rule is None:
                s.add(TallyBrandRule(match_type="VOUCHER_TYPE", pattern=pattern, brand_id=bid, is_active=True))
            else:
                rule.is_active, rule.brand_id = True, bid
        admin = User(email=f"admin_35b_{tag}@fieldtrack.test", password_hash=hash_password("Admin123!"),
                     role=Role.ADMIN, is_active=True)
        s.add(admin)
        await s.commit()
        admin_id = admin.id
    admin_h = {"Authorization": f"Bearer {create_access_token(subject=str(admin_id), role=Role.ADMIN.value)}"}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        reg = await c.post("/api/v1/integrations/tally/agents", json={"name": f"B35{tag}", "organization_id": "o"},
                           headers=admin_h)
        assert reg.status_code == 201, reg.text
        agent_h = {"X-Agent-Id": reg.json()["agent"]["id"], "X-Agent-Key": reg.json()["api_key"]}
        yield {"c": c, "tag": tag, "agent_h": agent_h, "admin_h": admin_h, "admin_id": admin_id}


async def _post(e, kind, body):
    body = {"batch_id": str(uuid.uuid4()), **body}
    r = await e["c"].post(f"/api/v1/integrations/tally/sync/{kind}", json=body, headers=e["agent_h"])
    assert r.status_code == 200, r.text
    assert r.json().get("failed_count", 0) == 0, r.json()
    return r.json()


def _led(e, n, parent, brand=None):
    return {"guid": f"B35-{e['tag']}-{n}", "name": f"B35 Shop {e['tag']} {n}", "is_debtor": True,
            "parent": parent, "brand": brand, "opening_balance": "0", "closing_balance": "0"}


def _sale(e, guid, vtype, n, amount, brand=None):
    return {"guid": f"{guid}-{e['tag']}", "alter_id": 1, "date": "2026-11-20", "voucher_type": vtype,
            "voucher_parent": "Sales", "voucher_number": f"{guid}/{e['tag']}",
            "debtor_lines": [{"ledger_name": f"B35 Shop {e['tag']} {n}", "ledger_guid": f"B35-{e['tag']}-{n}",
                              "amount": f"-{amount}", "brand": brand}], "counter_lines": []}


def _receipt(e, guid, n, amount, brand=None):
    return {"guid": f"{guid}-{e['tag']}", "alter_id": 1, "date": "2026-11-21", "voucher_type": "BANK RECEIPT",
            "voucher_parent": "Receipt", "voucher_number": f"{guid}/{e['tag']}",
            "debtor_lines": [{"ledger_name": f"B35 Shop {e['tag']} {n}", "ledger_guid": f"B35-{e['tag']}-{n}",
                              "amount": f"{amount}", "brand": brand}], "counter_lines": []}


async def _brand_of(model, ref):
    async with AsyncSessionLocal() as s:
        return (await s.execute(select(model.brand).where(model.source_reference == ref))).scalar_one()


async def _alloc(ref):
    async with AsyncSessionLocal() as s:
        pid = (await s.execute(select(Payment.id).where(Payment.source_reference == ref))).scalar_one()
        return [b for (b,) in (await s.execute(select(PaymentBrandAllocation.brand)
                                               .where(PaymentBrandAllocation.payment_id == pid))).all()]


@requires_db
@pytest.mark.asyncio
async def test_new_rr_singer_invoices_wrong_usha_and_unmatched_are_attributed_at_sync(env):
    t = env["tag"]
    await _post(env, "ledgers", {"snapshot_id": f"L-{uuid.uuid4().hex}", "is_final_chunk": True,
                                 "period_start": "2026-04-01", "as_of": datetime.now(timezone.utc).isoformat(),
                                 "ledgers": [_led(env, 1, "Dharmendra (RR)"), _led(env, 2, "Yogesh Shrivastav Singer"),
                                             _led(env, 3, "Raunak Usha", brand="USHA"), _led(env, 4, "Sandeep Jha")]})
    await _post(env, "vouchers", {"vouchers": [
        _sale(env, "RR1", "RR Sales", 1, 10000),
        _sale(env, "SG1", "Singer Sales", 2, 5000),
        _sale(env, "US1", "RR Sales", 3, 3000, brand="USHA"),   # agent said USHA, Tally says RR Sales
        _sale(env, "US2", "Sales", 3, 2000, brand="USHA"),      # a plain sale on the USHA ledger stays USHA
        _sale(env, "SJ1", "Sales", 4, 7000),                    # person-named group: no brand
        _receipt(env, "RC1", 1, 4000),                          # receipt on an RR group ledger
        _receipt(env, "RC2", 4, 1000),                          # receipt on the person-named ledger
    ]})
    assert await _brand_of(Invoice, f"RR1-{t}") == "RR"
    assert await _brand_of(Invoice, f"SG1-{t}") == "Singer"
    assert await _brand_of(Invoice, f"US1-{t}") == "RR"
    assert await _brand_of(Invoice, f"US2-{t}") == "USHA"
    assert await _brand_of(Invoice, f"SJ1-{t}") is None
    assert await _alloc(f"RC1-{t}") == ["RR"]
    assert await _alloc(f"RC2-{t}") == []
    async with AsyncSessionLocal() as s:  # the outlet <-> brand link follows the same rule
        cid = (await s.execute(select(TallyDebtorLedger.customer_id).where(
            TallyDebtorLedger.tally_guid == f"B35-{t}-1"))).scalar_one()
        links = {b for (b,) in (await s.execute(select(CustomerBrand.brand).where(CustomerBrand.customer_id == cid))).all()}
        assert links == {"RR"}


@requires_db
@pytest.mark.asyncio
async def test_existing_rows_reattributed_dry_run_apply_revert_amounts_untouched(env):
    t = env["tag"]
    await _post(env, "ledgers", {"ledgers": [_led(env, 5, "Sahil  (RR)"), _led(env, 6, "Sandeep Jha")]})
    await _post(env, "vouchers", {"vouchers": [_sale(env, "H1", "RR Sales", 5, 1111), _sale(env, "H2", "Sales", 6, 2222),
                                              _receipt(env, "H3", 5, 500)]})
    async with AsyncSessionLocal() as s:  # simulate history synced before 3.5: wrong / missing brands
        led_ids = [i for (i,) in (await s.execute(select(TallyDebtorLedger.id).where(
            TallyDebtorLedger.tally_guid.in_([f"B35-{t}-5", f"B35-{t}-6"])))).all()]
        inv = (await s.execute(select(Invoice).where(Invoice.source_reference == f"H1-{t}"))).scalar_one()
        inv.brand, inv.brand_id = "USHA", None
        pid = (await s.execute(select(Payment.id).where(Payment.source_reference == f"H3-{t}"))).scalar_one()
        await s.execute(PaymentBrandAllocation.__table__.delete().where(PaymentBrandAllocation.payment_id == pid))
        await s.commit()
        amounts_before = (await s.execute(select(func.sum(Invoice.amount)).where(
            Invoice.tally_debtor_ledger_id.in_(led_ids)))).scalar()

        dry = await reattribute(s, apply=False, ledger_ids=led_ids)
        assert (dry["invoices"], dry["receipts"], dry["applied"]) == (1, 1, False)
        assert await _brand_of(Invoice, f"H1-{t}") == "USHA"  # dry run writes nothing

        run = await reattribute(s, apply=True, actor_id=env["admin_id"], ledger_ids=led_ids)
        await s.commit()
        assert run["applied"] and run["run_id"]
    assert await _brand_of(Invoice, f"H1-{t}") == "RR"
    assert await _brand_of(Invoice, f"H2-{t}") is None          # Sandeep Jha: never guessed
    assert await _alloc(f"H3-{t}") == ["RR"]
    async with AsyncSessionLocal() as s:
        assert (await reattribute(s, ledger_ids=led_ids))["invoices"] == 0   # idempotent
        n_audit = (await s.execute(select(func.count()).select_from(BrandAttributionAudit).where(
            BrandAttributionAudit.run_id == uuid.UUID(run["run_id"])))).scalar()
        assert n_audit >= 2
        rv = await revert_run(s, uuid.UUID(run["run_id"]))
        await s.commit()
        assert rv["conflicts"] == 0
        amounts_after = (await s.execute(select(func.sum(Invoice.amount)).where(
            Invoice.tally_debtor_ledger_id.in_(led_ids)))).scalar()
    assert await _brand_of(Invoice, f"H1-{t}") == "USHA" and await _alloc(f"H3-{t}") == []
    assert amounts_before == amounts_after


@requires_db
@pytest.mark.asyncio
async def test_admin_override_relabels_existing_invoices_immediately(env):
    t = env["tag"]
    await _post(env, "ledgers", {"ledgers": [_led(env, 7, "Sandeep Jha")]})
    await _post(env, "vouchers", {"vouchers": [_sale(env, "OV1", "Sales", 7, 900)]})
    assert await _brand_of(Invoice, f"OV1-{t}") is None
    async with AsyncSessionLocal() as s:
        lid = (await s.execute(select(TallyDebtorLedger.id).where(TallyDebtorLedger.tally_guid == f"B35-{t}-7"))).scalar_one()
    r = await env["c"].post("/api/v1/outlet-mapping/brand", json={"ledger_id": str(lid), "brand": "USHA"},
                            headers=env["admin_h"])
    assert r.status_code == 200, r.text
    assert await _brand_of(Invoice, f"OV1-{t}") == "USHA"
    # A voucher-type rule still wins over the override for an explicit RR Sales voucher.
    await _post(env, "vouchers", {"vouchers": [_sale(env, "OV2", "RR Sales", 7, 100)]})
    assert await _brand_of(Invoice, f"OV2-{t}") == "RR"


@requires_db
@pytest.mark.asyncio
async def test_rules_api_and_preview_are_admin_only(env):
    r = await env["c"].get("/api/v1/brands/attribution/rules", headers=env["admin_h"])
    assert r.status_code == 200, r.text
    assert {x["pattern"] for x in r.json() if x["is_active"]} >= {"rr sales", "singer sales"}
    r = await env["c"].post("/api/v1/brands/attribution/preview", headers=env["admin_h"])
    assert r.status_code == 200 and r.json()["applied"] is False
    r = await env["c"].get("/api/v1/brands/attribution/unattributed", headers=env["admin_h"])
    assert r.status_code == 200
    r = await env["c"].post("/api/v1/brands/attribution/preview")
    assert r.status_code in (401, 403)
