"""
Release 3.5: a brand change that REPLACES a brand a record already carries, read only from the customer's ledger /
group / name, waits for an Admin / Super Admin (brand_attribution_reviews). Modelled on invoice SGRG/26-27/1328
(stored VU; ledger "Harshit Enterprises (ZBR)" in group "JITENDRA SIR (Zbr)", agent ledger brand Zebronics).
"""
from __future__ import annotations

import uuid

import pytest
import pytest_asyncio
from sqlalchemy import func, select

from app.core.security import create_access_token, hash_password
from app.database import AsyncSessionLocal
from app.models.brand import Brand
from app.models.brand_attribution import BrandAttributionAudit, BrandAttributionReview
from app.models.invoice import Invoice
from app.models.user import Role, User
from app.services.brand_attribution import ReviewState, reattribute
from tests.conftest import requires_db
from tests.test_release_3_5_brand_attribution import _led, _post, _sale, env  # noqa: F401  (env is a fixture)


def test_classify_holds_only_ledger_level_brand_to_brand_changes():
    st = ReviewState()
    rid = uuid.uuid4()
    assert st.classify("INVOICE", rid, None, "Zebronics", "TALLY_LEDGER") == "APPLY"       # filling Unattributed
    assert st.classify("INVOICE", rid, "USHA", "RR", "VOUCHER_TYPE") == "APPLY"            # stated on the voucher
    assert st.classify("INVOICE", rid, "VU", "Zebronics", "SALES_LEDGER") == "APPLY"       # the sale's own ledger
    for rule in ("TALLY_LEDGER", "GROUP_NAME", "LEDGER_NAME", "SETTLED_INVOICES"):
        assert st.classify("INVOICE", rid, "VU", "Zebronics", rule) == "HOLD", rule
    st.confirmed[("INVOICE", rid)] = "Zebronics"                                            # confirmed = frozen
    assert st.classify("INVOICE", rid, "Zebronics", "VU", "SALES_LEDGER") == "HOLD"
    other = uuid.uuid4()
    st.rejected.add(("INVOICE", other, "vu", "zebronics"))
    assert st.classify("INVOICE", other, "VU", "Zebronics", "TALLY_LEDGER") == "KEEP"


@pytest_asyncio.fixture
async def zenv(env):  # noqa: F811
    async with AsyncSessionLocal() as s:
        for key, name in (("vu", "VU"), ("zebronics", "Zebronics")):
            b = (await s.execute(select(Brand).where(Brand.normalized_name == key))).scalar_one_or_none()
            if b is None:
                s.add(Brand(name=name, normalized_name=key, is_active=True))
            else:
                b.is_active = True
        sup = User(email=f"super_35r_{env['tag']}@fieldtrack.test", password_hash=hash_password("Super123!"),
                   role=Role.SUPER_ADMIN, is_active=True)
        emp = User(email=f"emp_35r_{env['tag']}@fieldtrack.test", password_hash=hash_password("Emp12345!"),
                   role=Role.EMPLOYEE, is_active=True)
        s.add_all([sup, emp])
        await s.commit()
        env["super_h"] = {"Authorization": f"Bearer {create_access_token(subject=str(sup.id), role=Role.SUPER_ADMIN.value)}"}
        env["emp_h"] = {"Authorization": f"Bearer {create_access_token(subject=str(emp.id), role=Role.EMPLOYEE.value)}"}
    yield env


async def _vu_invoice(e, n, ref):
    """A Zebronics-ledger invoice synced, then stored as VU (as on production before re-attribution)."""
    await _post(e, "ledgers", {"ledgers": [_led(e, n, "JITENDRA SIR (Zbr)", brand="Zebronics")]})
    await _post(e, "vouchers", {"vouchers": [_sale(e, ref, "Sales", n, 30389)]})
    async with AsyncSessionLocal() as s:
        inv = (await s.execute(select(Invoice).where(Invoice.source_reference == f"{ref}-{e['tag']}"))).scalar_one()
        inv.brand, inv.brand_id = "VU", None
        await s.commit()
        return inv.id, inv.tally_debtor_ledger_id


async def _inv(iid):
    async with AsyncSessionLocal() as s:
        return await s.get(Invoice, iid)


async def _reviews(iid, status=None):
    async with AsyncSessionLocal() as s:
        q = select(BrandAttributionReview).where(BrandAttributionReview.record_id == iid)
        if status:
            q = q.where(BrandAttributionReview.status == status)
        return (await s.execute(q)).scalars().all()


async def _resync(e, ref, n, alter, counter=None):
    v = _sale(e, ref, "Sales", n, 30389)
    v["alter_id"] = alter
    if counter is not None:
        v["counter_lines"] = counter
    await _post(e, "vouchers", {"vouchers": [v]})


@requires_db
@pytest.mark.asyncio
async def test_run_and_sync_hold_the_vu_to_zebronics_change_until_rejected(zenv):
    e = zenv
    iid, lid = await _vu_invoice(e, 41, "ZR1")
    async with AsyncSessionLocal() as s:
        dry = await reattribute(s, apply=False, ledger_ids=[lid])
        assert (dry["invoices"], dry["review_invoices"]) == (0, 1)
        held = dry["review"][0]
        assert (held["from"], held["to"], held["rule"], held["number"]) == ("VU", "Zebronics", "TALLY_LEDGER", f"ZR1/{e['tag']}")
        for _ in range(2):  # applying twice keeps ONE open question and never changes the invoice
            run = await reattribute(s, apply=True, actor_id=e["admin_id"], ledger_ids=[lid])
            await s.commit()
            assert run["applied"] is False and run["review_invoices"] == 1
    assert (await _inv(iid)).brand == "VU"
    assert len(await _reviews(iid, "PENDING")) == 1

    await _resync(e, "ZR1", 41, 2)  # the Tally agent re-sends the voucher: the sync must not relabel it either
    assert (await _inv(iid)).brand == "VU"
    assert len(await _reviews(iid, "PENDING")) == 1

    r = await e["c"].get("/api/v1/brands/attribution/reviews?status=PENDING", headers=e["admin_h"])
    assert r.status_code == 200, r.text
    item = next(x for x in r.json() if x["record_id"] == str(iid))
    assert (item["current_brand"], item["proposed_brand"], item["ledger_group"], item["brand_now"]) == (
        "VU", "Zebronics", "JITENDRA SIR (Zbr)", "VU")

    url = f"/api/v1/brands/attribution/reviews/{item['id']}/decision"
    assert (await e["c"].post(url, json={"decision": "CONFIRM"})).status_code in (401, 403)
    assert (await e["c"].post(url, json={"decision": "CONFIRM"}, headers=e["emp_h"])).status_code == 403
    r = await e["c"].post(url, json={"decision": "REJECT"}, headers=e["admin_h"])
    assert r.status_code == 422 and r.json()["error"]["code"] == "NOTE_REQUIRED"

    r = await e["c"].post(url, json={"decision": "REJECT", "note": "Booked as VU on purpose"}, headers=e["admin_h"])
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "REJECTED"
    assert (await _inv(iid)).brand == "VU"
    assert (await e["c"].post(url, json={"decision": "CONFIRM"}, headers=e["admin_h"])).status_code == 409

    rev = (await _reviews(iid))[0]
    assert rev.status == "REJECTED" and rev.decided_by == e["admin_id"] and rev.decided_at
    assert rev.decision_note == "Booked as VU on purpose"
    async with AsyncSessionLocal() as s:  # a rejected proposal is not made again, by a run or by the sync
        dry = await reattribute(s, apply=False, ledger_ids=[lid])
        assert (dry["review_invoices"], dry["rejected_kept"]) == (0, 1)
    await _resync(e, "ZR1", 41, 3)
    assert (await _inv(iid)).brand == "VU" and len(await _reviews(iid, "PENDING")) == 0


@requires_db
@pytest.mark.asyncio
async def test_super_admin_confirms_it_audited_frozen_and_revertible(zenv):
    e = zenv
    iid, lid = await _vu_invoice(e, 42, "ZR2")
    async with AsyncSessionLocal() as s:
        await reattribute(s, apply=True, actor_id=e["admin_id"], ledger_ids=[lid])
        await s.commit()
    rid = (await _reviews(iid, "PENDING"))[0].id
    r = await e["c"].post(f"/api/v1/brands/attribution/reviews/{rid}/decision",
                          json={"decision": "CONFIRM", "note": "Harshit is a Zebronics outlet"}, headers=e["super_h"])
    assert r.status_code == 200, r.text
    run_id = r.json()["audit_run_id"]
    assert r.json()["status"] == "CONFIRMED" and run_id
    inv = await _inv(iid)
    assert inv.brand == "Zebronics" and str(inv.amount) == "30389.00"
    async with AsyncSessionLocal() as s:
        a = (await s.execute(select(BrandAttributionAudit).where(
            BrandAttributionAudit.run_id == uuid.UUID(run_id), BrandAttributionAudit.row_id == iid))).scalar_one()
        assert (a.old_brand, a.new_brand, a.rule) == ("VU", "Zebronics", "TALLY_LEDGER")

    # Later, Tally re-sends it booked to "Sales VU": the confirmed brand is frozen, the new proposal is asked.
    await _resync(e, "ZR2", 42, 2, counter=[{"ledger_name": "Sales VU", "ledger_class": "OTHER", "amount": "30389"}])
    assert (await _inv(iid)).brand == "Zebronics"
    pend = await _reviews(iid, "PENDING")
    assert len(pend) == 1 and (pend[0].current_brand, pend[0].proposed_brand, pend[0].origin) == (
        "Zebronics", "VU", "SYNC")

    r = await e["c"].post(f"/api/v1/brands/attribution/runs/{run_id}/revert", headers=e["admin_h"])
    assert r.status_code == 200 and r.json()["reverted"] >= 1
    assert (await _inv(iid)).brand == "VU"
    assert {x.status for x in await _reviews(iid)} == {"REVERTED", "PENDING"}


@requires_db
@pytest.mark.asyncio
async def test_confirm_refuses_when_the_invoice_changed_since(zenv):
    e = zenv
    iid, lid = await _vu_invoice(e, 43, "ZR3")
    async with AsyncSessionLocal() as s:
        await reattribute(s, apply=True, actor_id=e["admin_id"], ledger_ids=[lid])
        inv = await s.get(Invoice, iid)
        inv.brand = "USHA"
        await s.commit()
    rid = (await _reviews(iid, "PENDING"))[0].id
    r = await e["c"].post(f"/api/v1/brands/attribution/reviews/{rid}/decision", json={"decision": "CONFIRM"},
                          headers=e["admin_h"])
    assert r.status_code == 409 and r.json()["error"]["code"] == "REVIEW_STALE"
    rev = (await _reviews(iid, "PENDING"))[0]
    assert rev.current_brand == "USHA" and rev.decided_by is None
    assert (await _inv(iid)).brand == "USHA"
    async with AsyncSessionLocal() as s:
        n = (await s.execute(select(func.count()).select_from(BrandAttributionAudit).where(
            BrandAttributionAudit.row_id == iid))).scalar()
        assert n == 0
