"""
Release 3.5: what is still "Unattributed" after every brand rule is listed on the Outlet Mapping page (one row per
Tally ledger) with WHY - the sales ledger names no brand, two brands, no sales line, the sales line not received from
Tally yet (current year: automatic; older year: needs the client agent's history upload), a rule waiting for
re-attribution, receipts settling no branded invoice - and what to do about it.
"""
from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

import pytest

from app.database import AsyncSessionLocal
from app.models.customer import Customer
from app.models.invoice import Invoice, InvoiceSource
from app.models.payment import Payment, PaymentMethod, PaymentSource, PaymentStatus
from app.models.tally_debtor_ledger import TallyDebtorLedger
from app.services.brand_attribution import (
    WHY_AWAITING_HISTORY,
    WHY_AWAITING_SALES_LINE,
    WHY_GENERAL_SALES_LEDGER,
    WHY_NO_SALES_LINE,
    WHY_RULE_NOT_APPLIED,
    WHY_TWO_BRANDS,
    BrandContext,
    explain_invoice,
    ledger_reason,
    sale_ledger_names,
)
from app.services.brand_attribution import SRC_LEDGER_NAME, ledgers_without_brand
from app.services.outlet_link_service import queues, unattributed_sales
from app.services.tally_sync_service import _get_system_user_id
from tests.conftest import requires_db

FY = date(2026, 4, 1)


def _ctx() -> BrandContext:
    ctx = BrandContext()
    ctx.tokens = {"vu": "VU", "usha": "USHA", "zbr": "Zebronics", "rr": "RR"}
    return ctx


def _led(group="Sandeep Jha", override=None):
    return TallyDebtorLedger(name="Shop", tally_guid="g", parent_group=group, brand_override=override)


def _why(ctx, led, sale, d=date(2026, 6, 1)):
    return explain_invoice(ctx, led, sales_ledger=sale, voucher_type="Sales", company_guid=None, invoice_date=d,
                           current_fy_start=FY)


def test_each_reason_is_named_in_plain_words():
    ctx, led = _ctx(), _led()
    code, text = _why(ctx, led, "Sale; Output CGST 9%")
    assert code == WHY_GENERAL_SALES_LEDGER and '"Sale"' in text and "CGST" not in text
    code, text = _why(ctx, led, "Sales VU; Sales ZBR")
    assert code == WHY_TWO_BRANDS and "VU" in text and "Zebronics" in text
    assert _why(ctx, led, "")[0] == WHY_NO_SALES_LINE
    assert _why(ctx, led, None)[0] == WHY_AWAITING_SALES_LINE                       # current year: Tally re-sends
    code, text = _why(ctx, led, None, date(2025, 9, 1))
    assert code == WHY_AWAITING_HISTORY and "2025-26" in text                       # older year: needs history upload
    assert _why(ctx, led, "Sales VU")[0] == WHY_RULE_NOT_APPLIED                    # a rule decides it now
    assert _why(ctx, _led(override="USHA"), "Sale")[0] == WHY_RULE_NOT_APPLIED


def test_ledger_reason_and_sale_ledger_names():
    ctx = _ctx()
    assert '"Sandeep Jha" does not name a brand' in ledger_reason(ctx, _led())
    assert "more than one brand (USHA, VU)" in ledger_reason(ctx, _led(group="VU USHA Dealers"))
    assert ledger_reason(ctx, None) == "Not linked to a Tally ledger."
    assert sale_ledger_names("Sales GST Unnao; Output SGST 9%; Round Off") == ["Sales GST Unnao"]
    assert sale_ledger_names("Output IGST 18%") == ["Output IGST 18%"]   # nothing else: keep what there is


@requires_db
@pytest.mark.asyncio
async def test_outlet_mapping_lists_unattributed_sales_with_why():
    t = uuid.uuid4().hex[:8]
    async with AsyncSessionLocal() as s:
        uid = await _get_system_user_id(s)
        c = Customer(name=f"Unattr {t}", address="", contact_number="", created_by=uid)
        s.add(c)
        await s.flush()
        led = TallyDebtorLedger(customer_id=c.id, tally_guid=f"UA-{t}", name=f"Unattr {t} ledger",
                                parent_group=f"Person {t}", is_debtor=True)
        s.add(led)
        await s.flush()

        def inv(i, d, amount, sale, brand=None):
            s.add(Invoice(customer_id=c.id, tally_debtor_ledger_id=led.id, invoice_number=f"UA/{t}/{i}", invoice_date=d,
                          amount=amount, source=InvoiceSource.TALLY, source_reference=f"UA-{t}-{i}:0", brand=brand,
                          tally_voucher_type="Sales", tally_sales_ledger=sale, created_by=uid))
        inv(1, date(2026, 7, 1), 1000, "Sale; Output CGST 9%")
        inv(2, date(2026, 7, 2), 500, "Sale")
        inv(3, date(2025, 7, 1), 2000, None)
        inv(4, date(2026, 7, 3), 9999, "Sales VU", brand="VU")          # has a brand: not listed
        s.add(Payment(customer_id=c.id, tally_debtor_ledger_id=led.id, amount=700, payment_method=PaymentMethod.ONLINE,
                      payment_date=date(2026, 7, 5), status=PaymentStatus.VERIFIED, source=PaymentSource.TALLY,
                      source_reference=f"UAR-{t}:0", created_by=uid))
        await s.commit()

    async with AsyncSessionLocal() as s:
        rows = [r for r in await unattributed_sales(s) if r["id"] == str(led.id)]
        assert len(rows) == 1
        r = rows[0]
        assert (r["invoices"], Decimal(r["amount"]), r["receipts"], Decimal(r["receipt_amount"])) == (3, 3500, 1, 700)
        assert (r["first_date"], r["last_date"]) == ("2025-07-01", "2026-07-05")
        assert f'"Person {t}" does not name a brand' in r["ledger_reason"]
        why = {w["code"]: (w["count"], Decimal(w["amount"])) for w in r["reasons"]}
        assert why == {WHY_GENERAL_SALES_LEDGER: (2, 1500), WHY_AWAITING_HISTORY: (1, 2000),
                       "RECEIPT_NO_BRANDED_INVOICE": (1, 700)}
        assert r["sales_ledgers"] == ["Sale"] and r["action"] == "SET_BRAND" and r["outlet_name"] == f"Unattr {t}"
        q = await queues(s)
        assert any(x["id"] == str(led.id) for x in q["unattributed_sales"])


def test_brand_in_brackets_in_the_ledger_name():
    ctx = _ctx()
    assert ctx.brand_from_ledger_name("A to Z Grasthi Bhandar (RR)") == "RR"
    assert ctx.brand_from_ledger_name("Shop [ZBR]") == "Zebronics"
    assert ctx.brand_from_ledger_name("Usha Traders") is None              # a shop name is not a brand suffix
    assert ctx.brand_from_ledger_name("Mobile Wala (EUPD0775)") is None
    assert ctx.brand_from_ledger_name("Shop (RR) (VU)") is None            # two brands: decides nothing
    led = TallyDebtorLedger(name="A to Z Grasthi Bhandar (RR)", tally_guid="g", parent_group="Sundry Debtors")
    d = ctx.decide_for_ledger(led)
    assert (d.brand, d.source) == ("RR", SRC_LEDGER_NAME)
    led.parent_group = "Dharmendra (VU)"                                   # the group name comes first
    assert ctx.decide_for_ledger(led).brand == "VU"


@requires_db
@pytest.mark.asyncio
async def test_missing_brand_list_only_keeps_ledgers_no_rule_can_brand():
    t = uuid.uuid4().hex[:8]
    async with AsyncSessionLocal() as s:
        uid = await _get_system_user_id(s)
        c = Customer(name=f"MB {t}", address="", contact_number="", created_by=uid)
        s.add(c)
        await s.flush()
        mk = lambda key, name, group: TallyDebtorLedger(customer_id=c.id, tally_guid=f"MB-{t}-{key}", name=name,
                                                       parent_group=group, is_debtor=True)
        named = mk("n", f"A to Z {t} (RR)", "Sundry Debtors")             # brand in brackets in the name
        grouped = mk("g", f"Shop {t}", "Dharmendra (RR)")                  # brand in the Tally group
        by_sale = mk("s", f"Sold {t}", f"Person {t}")                      # every invoice has one brand
        unknown = mk("u", f"Unknown {t}", f"Person {t}")                   # nothing says the brand
        s.add_all([named, grouped, by_sale, unknown])
        await s.flush()
        s.add(Invoice(customer_id=c.id, tally_debtor_ledger_id=by_sale.id, invoice_number=f"MB/{t}/1",
                      invoice_date=date(2026, 7, 1), amount=10, source=InvoiceSource.TALLY,
                      source_reference=f"MB-{t}-1:0", brand="VU", created_by=uid))
        await s.commit()
        left = {l.id for l in await ledgers_without_brand(s, [named, grouped, by_sale, unknown])}
        assert left == {unknown.id}
        ids = {r["id"] for r in (await queues(s))["missing_brand"]}
        assert str(unknown.id) in ids and not {str(named.id), str(grouped.id), str(by_sale.id)} & ids
