"""
Release 3.5: Tally states the brand of a sale on the sale itself - the accountant books every invoice to a brand sales
ledger ("Sales VU", "USHA SALES", "Sales ZBR", "Oppo Sales"). FieldTrack now stores those ledger lines
(invoices.tally_sales_ledger) and decides the brand from them when the customer's group is a person's name; a receipt
the rules cannot attribute takes the one brand of the invoices it settles; invoices stored before this are asked again
through reconciliation (answered "stale", capped per window).
"""
from __future__ import annotations

import uuid
from datetime import date
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from app.config import settings
from app.database import AsyncSessionLocal
from app.models.brand import Brand
from app.models.invoice import Invoice, InvoiceSource
from app.models.payment import Payment, PaymentBrandAllocation
from app.models.tally_voucher_index import STATE_ACTIVE, TallyVoucherIndex
from app.services.brand_attribution import (
    SRC_OVERRIDE,
    SRC_SALES_LEDGER,
    SRC_VOUCHER_TYPE,
    BrandContext,
    _one_brand,
    sales_ledger_text,
)
from app.services.tally_sync_service import _get_system_user_id
from tests.conftest import requires_db
from tests.test_tally_v2_sync import _post, _snapshot, _vch, env  # noqa: F401  (env is a fixture)


def _ctx() -> BrandContext:
    ctx = BrandContext()
    ctx.tokens = {"vu": "VU", "usha": "USHA", "zebronics": "Zebronics", "zbr": "Zebronics", "oppo": "Oppo",
                  "philips": "Philips", "rr": "RR", "singer": "Singer"}
    ctx.voucher_rules = {"rr sales": "RR"}
    ctx.ledger_parents = {"rate difference (vu)": "VU Sales", "sales a/c 18%": "ZBR Sales"}
    return ctx


def _line(name, cls="OTHER"):
    return SimpleNamespace(ledger_name=name, ledger_class=cls)


def test_sales_ledger_text_keeps_the_sale_side_only():
    lines = [_line("Sales VU"), _line("Output CGST 9%"), _line("HDFC", "BANK"), _line("Cash", "CASH"),
             _line("Sales VU"), _line("  ")]
    assert sales_ledger_text(lines) == "Sales VU; Output CGST 9%"
    assert sales_ledger_text([]) == "" and sales_ledger_text([_line("HDFC", "BANK")]) == ""
    assert len(sales_ledger_text([_line("x" * 300), _line("y" * 300)])) == 300  # never cut a name in half


def test_brand_from_the_sale_ledgers_and_their_groups():
    ctx = _ctx()
    assert ctx.brand_from_sales_ledger("Sales VU; Output CGST 9%; Round Off") == "VU"
    assert ctx.brand_from_sales_ledger("USHA SALES") == "USHA"
    assert ctx.brand_from_sales_ledger("Sales ZBR") == "Zebronics"
    assert ctx.brand_from_sales_ledger("Rate Difference (VU)") == "VU"                 # named in the ledger
    assert ctx.brand_from_sales_ledger("Sales A/c 18%; Output IGST") == "Zebronics"    # named by its Tally group
    assert ctx.brand_from_sales_ledger("Sale; Sales GST Unnao; Output CGST") is None   # general ledgers: no brand
    assert ctx.brand_from_sales_ledger("Sales VU; Rate Difference (Oppo)") is None     # two brands: decides nothing
    assert ctx.brand_from_sales_ledger(None) is None and ctx.brand_from_sales_ledger("") is None


def test_precedence_voucher_type_then_sale_ledger_then_ledger_level():
    ctx = _ctx()
    d = ctx.decide(voucher_type="RR Sales", sales_ledger="Sales VU")
    assert (d.brand, d.source) == ("RR", SRC_VOUCHER_TYPE)
    d = ctx.decide(voucher_type="Sales", sales_ledger="Sales VU", override="USHA", tally_brand="Oppo",
                   parent_group="Sandeep Jha")
    assert (d.brand, d.source) == ("VU", SRC_SALES_LEDGER)       # the sale itself beats ledger-level guesses
    d = ctx.decide(voucher_type="Sales", sales_ledger="Sale", override="USHA")
    assert (d.brand, d.source) == ("USHA", SRC_OVERRIDE)          # no brand on the sale: the old order applies


def test_one_brand_of_settled_invoices():
    assert _one_brand(["VU", "vu"]) == "VU"
    assert _one_brand(["VU", "USHA"]) is None
    assert _one_brand(["VU", None]) is None


async def _brand_active(name: str):
    async with AsyncSessionLocal() as s:
        b = (await s.execute(select(Brand).where(Brand.normalized_name == name.lower()))).scalar_one_or_none()
        if b is None:
            s.add(Brand(name=name, normalized_name=name.lower(), is_active=True))
        else:
            b.is_active = True
        await s.commit()


@requires_db
@pytest.mark.asyncio
async def test_sync_reads_the_brand_sales_ledger_and_receipts_follow_their_invoices(env):
    await _brand_active("VU")
    t = env["tag"]
    person = f"Person Group {t}"
    debtor = {"guid": f"PG-{t}", "name": f"Shop {t}", "is_debtor": True, "parent": person,
              "opening_balance": "0", "closing_balance": "0"}
    await _snapshot(env, [debtor, {"guid": f"SL-{t}", "name": "Sales VU", "is_debtor": False, "parent": "VU Sales"}])
    bill = f"SGRG/SL/{t}"
    res = await _post(env, "vouchers", {"vouchers": [
        _vch(env, "SLI", "Sales", "Sales",
             [{"ledger_name": debtor["name"], "ledger_guid": debtor["guid"], "amount": "-11800",
               "bill_allocations": [{"name": bill, "bill_type": "New Ref", "amount": "-11800"}]}],
             number=bill, counter=[{"ledger_name": "Sales VU", "ledger_class": "OTHER", "amount": "10000"},
                                   {"ledger_name": "Output CGST 9%", "ledger_class": "OTHER", "amount": "1800"}]),
        _vch(env, "SLR", "BANK RECEIPT", "Receipt",
             [{"ledger_name": debtor["name"], "ledger_guid": debtor["guid"], "amount": "11800",
               "bill_allocations": [{"name": bill, "bill_type": "Agst Ref", "amount": "11800"}]}],
             number=f"R-{t}", d="2026-11-14",
             counter=[{"ledger_name": "HDFC", "ledger_class": "BANK", "amount": "-11800"}]),
    ]})
    assert res["failed_count"] == 0, res
    async with AsyncSessionLocal() as s:
        inv = (await s.execute(select(Invoice).where(Invoice.source_reference.like(f"SLI-{t}%")))).scalar_one()
        assert inv.brand == "VU" and inv.tally_sales_ledger == "Sales VU; Output CGST 9%"
        pay = (await s.execute(select(Payment).where(Payment.source_reference.like(f"SLR-{t}%")))).scalar_one()
        alloc = (await s.execute(select(PaymentBrandAllocation).where(
            PaymentBrandAllocation.payment_id == pay.id))).scalars().all()
        from app.models.payment_invoice_allocation import PaymentInvoiceAllocation
        links = (await s.execute(select(PaymentInvoiceAllocation).where(
            PaymentInvoiceAllocation.payment_id == pay.id))).scalars().all()
        assert [a.brand for a in alloc] == ["VU"] and [l.invoice_id for l in links] == [inv.id]


@requires_db
@pytest.mark.asyncio
async def test_a_receipt_stored_before_its_invoice_had_a_brand_gets_it_when_the_invoice_does(env):
    """The refresh re-sends an old invoice with its brand sales ledger AFTER its receipt was stored: the receipt
    follows at once (it does not wait for a manual re-attribution)."""
    await _brand_active("VU")
    t = env["tag"]
    debtor = {"guid": f"PL-{t}", "name": f"Late Shop {t}", "is_debtor": True, "parent": f"Late Person {t}",
              "opening_balance": "0", "closing_balance": "0"}
    await _snapshot(env, [debtor])
    bill = f"SGRG/LATE/{t}"
    line = {"ledger_name": debtor["name"], "ledger_guid": debtor["guid"], "amount": "-5900",
            "bill_allocations": [{"name": bill, "bill_type": "New Ref", "amount": "-5900"}]}
    res = await _post(env, "vouchers", {"vouchers": [
        _vch(env, "LTI", "Sales", "Sales", [line], number=bill,
             counter=[{"ledger_name": "Sale", "ledger_class": "OTHER", "amount": "5900"}]),   # a general sales ledger
        _vch(env, "LTR", "BANK RECEIPT", "Receipt",
             [{"ledger_name": debtor["name"], "ledger_guid": debtor["guid"], "amount": "5900",
               "bill_allocations": [{"name": bill, "bill_type": "Agst Ref", "amount": "5900"}]}],
             number=f"LR-{t}", d="2026-11-14", counter=[{"ledger_name": "HDFC", "ledger_class": "BANK", "amount": "-5900"}]),
    ]})
    assert res["failed_count"] == 0, res

    async def receipt_brands():
        async with AsyncSessionLocal() as s:
            pay = (await s.execute(select(Payment).where(Payment.source_reference.like(f"LTR-{t}%")))).scalar_one()
            return [a.brand for a in (await s.execute(select(PaymentBrandAllocation).where(
                PaymentBrandAllocation.payment_id == pay.id))).scalars().all()]

    assert await receipt_brands() == []                                  # nothing names a brand yet
    res = await _post(env, "vouchers", {"vouchers": [
        _vch(env, "LTI", "Sales", "Sales", [line], number=bill, alter_id=11,
             counter=[{"ledger_name": "Sales VU", "ledger_class": "OTHER", "amount": "5900"}]),
    ]})
    assert res["failed_count"] == 0, res
    assert await receipt_brands() == ["VU"]                              # follows its invoice at once


@requires_db
@pytest.mark.asyncio
async def test_reconcile_asks_again_for_invoices_without_their_sales_ledger(env, monkeypatch):
    t = env["tag"]
    guids = [f"OLD-{t}-{i}" for i in range(3)]
    async with AsyncSessionLocal() as s:
        uid = await _get_system_user_id(s)
        from app.models.customer import Customer
        c = Customer(name=f"Refresh {t}", address="", contact_number="", created_by=uid)
        s.add(c)
        await s.flush()
        for i, g in enumerate(guids):
            s.add(Invoice(customer_id=c.id, invoice_number=f"OLD/{t}/{i}", invoice_date=date(2025, 6, 1), amount=100, source=InvoiceSource.TALLY,
                          source_reference=f"{g}:0", tally_voucher_guid=g, created_by=uid,
                          tally_sales_ledger=None if i < 2 else "Sales VU"))
            # held by FieldTrack in Tally's current version: reconciliation alone would never ask for it again
            s.add(TallyVoucherIndex(guid=g, alter_id=0, voucher_date=date(2025, 6, 1), state=STATE_ACTIVE))
        await s.commit()
    body = {"window_from": "2025-04-01", "window_to": "2026-03-31",
            "entries": [{"guid": g, "alter_id": 0} for g in guids]}
    r = await _post(env, "reconcile", body)
    assert set(guids[:2]) <= set(r["stale"]) and guids[2] not in r["stale"] and r["refresh"] == 2

    monkeypatch.setattr(settings, "tally_sales_ledger_refresh_per_window", 1)
    r = await _post(env, "reconcile", body)
    assert r["refresh"] == 1                                         # capped per window
    monkeypatch.setattr(settings, "tally_sales_ledger_refresh_enabled", False)
    r = await _post(env, "reconcile", body)
    assert r["refresh"] == 0 and not set(guids) & set(r["stale"])
