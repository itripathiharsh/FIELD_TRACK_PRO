"""
Brand attribution: the ONE place that decides which brand a Tally invoice / receipt belongs to (release 3.5).

Used by
  * the Tally voucher sync (tally_v2_sync._sync_one_voucher) for every new or changed voucher,
  * the historical re-attribution run (:func:`reattribute`, dry-run first, audited, reversible),
  * the admin brand override (outlet_link_service.set_brand re-attributes that ledger's rows at once),
so new syncs and historical records always follow the same rule.

Precedence (first match wins). Only the brand LABEL is decided here; amounts, dates and identities are never touched.
  1. COMPANY        the Tally company is restricted to one brand (SGRG Technologies -> RR, see tally_companies)
  2. VOUCHER_TYPE   an active tally_brand_rules row for the voucher type ("RR Sales" -> RR, "Singer Sales" -> Singer).
                    Tally states the brand on the transaction itself, so it beats any ledger-level guess.
  2b. SALES_LEDGER  the brand sales ledger the sale was booked to ("Sales VU", "USHA SALES", "Oppo Sales"), read from
                    the voucher's own ledger lines (invoices.tally_sales_ledger) and that ledger's group. Exactly ONE
                    brand among those lines decides; a sale booked to two brands' ledgers decides nothing here.
  3. OVERRIDE       the admin's brand for the ledger (tally_debtor_ledgers.brand_override)
  4. LEDGER_GROUP   an active tally_brand_rules row for the ledger's parent group (only ever created by an admin
                    after the client confirms a group, e.g. a person-named group)
  5. TALLY_LEDGER   the brand the Tally agent derived for the ledger (outlet code / group / name patterns)
  6. GROUP_NAME     the ledger's parent group names exactly ONE known brand as a word ("Dharmendra (RR)",
                    "Yogesh Shrivastav Singer"). Fills the gap left by agents that do not know a brand yet.
                    A group naming two different brands is ambiguous and decides nothing.
  6b. LEDGER_NAME   the ledger's own name carries exactly ONE brand in brackets, the accountant's suffix for a brand
                    ledger ("A to Z Grasthi Bhandar (RR)", "Shop [ZBR]"). Only bracketed words count, so a shop
                    called "Usha Traders" is never read as USHA.
  Receipts only: SETTLED_INVOICES - when the rules above decide nothing for a receipt, the brand of the invoices it
                    settles (Tally's bill-wise allocation), when they all carry the same one brand.
  7. (none)         Unattributed. Person-named groups such as "Sandeep Jha" stay here until the client confirms them.

A run never removes a brand: when the rules decide nothing, the stored brand is kept.
"""
from __future__ import annotations

import re
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Iterable, Optional

from sqlalchemy import String, and_, cast, delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.brand import Brand
from app.models.brand_attribution import (
    AUDIT_CUSTOMER_BRAND,
    AUDIT_INVOICE,
    AUDIT_PAYMENT_ALLOCATION,
    RULE_LEDGER_GROUP,
    RULE_VOUCHER_TYPE,
    BrandAttributionAudit,
    TallyBrandRule,
)
from app.models.customer_brand import CustomerBrand
from app.models.invoice import Invoice, InvoiceSource
from app.models.payment import Payment, PaymentBrandAllocation, PaymentSource
from app.models.tally_debtor_ledger import TallyDebtorLedger
from app.services.brand_service import BRAND_ALIASES, ensure_brand, normalize_brand_name, resolve_canonical_brand_name

ZERO = Decimal("0.00")

SRC_COMPANY = "COMPANY"
SRC_VOUCHER_TYPE = "VOUCHER_TYPE"
SRC_SALES_LEDGER = "SALES_LEDGER"
SRC_OVERRIDE = "OVERRIDE"
SRC_LEDGER_GROUP = "LEDGER_GROUP"
SRC_TALLY_LEDGER = "TALLY_LEDGER"
SRC_GROUP_NAME = "GROUP_NAME"
SRC_LEDGER_NAME = "LEDGER_NAME"
SRC_SETTLED = "SETTLED_INVOICES"
SRC_NONE = "UNATTRIBUTED"

SALES_LEDGER_SEP = "; "
#: Counter-ledger classes that are money movements, never the thing sold.
_MONEY_CLASSES = {"CASH", "BANK"}


def sales_ledger_text(counter_lines: Iterable[Any]) -> str:
    """invoices.tally_sales_ledger for a voucher: its non-party, non-cash/bank ledger names in Tally order (sales,
    rate difference, taxes, round-off), de-duplicated, at most 500 characters. '' = none (processed, nothing to read)."""
    names: list[str] = []
    for line in counter_lines or []:
        cls = (getattr(line, "ledger_class", None) or "OTHER").upper()
        name = (getattr(line, "ledger_name", None) or "").strip()
        if name and cls not in _MONEY_CLASSES and name not in names:
            names.append(name)
    out = ""
    for n in names:
        nxt = n if not out else out + SALES_LEDGER_SEP + n
        if len(nxt) > 500:
            break
        out = nxt
    return out


#: Extra word forms seen in the client's Tally group names ("ZEBRONIC(SANDEEP)").
_EXTRA_TOKENS = {"zebronic": "zebronics"}
#: Two-letter forms that are too ambiguous to read from a free-text group name ("PH" = Philips only in "Sundry
#: Debtors- PH." which the agent already handles). RR and VU are real brand names and stay.
_AMBIGUOUS_TOKENS = {"ph"}
_WORD = re.compile(r"[a-z0-9]+")
_BRACKETED = re.compile(r"[(\[]([^)\]]*)[)\]]")


def norm(text: Optional[str]) -> str:
    """'  RR   Sales ' -> 'rr sales' (rules are stored and matched in this form)."""
    return re.sub(r"\s+", " ", (text or "").strip()).lower()


@dataclass
class Decision:
    brand: Optional[str]
    source: str


@dataclass
class BrandContext:
    """Rules + brand master loaded once per sync batch / run."""

    voucher_rules: dict[str, str] = field(default_factory=dict)   # normalised voucher type -> brand display
    group_rules: dict[str, str] = field(default_factory=dict)     # normalised parent group -> brand display
    company_brand: dict[str, str] = field(default_factory=dict)   # company GUID -> brand display (restricted)
    tokens: dict[str, str] = field(default_factory=dict)          # word -> brand display (for GROUP_NAME)
    brands: dict[str, Brand] = field(default_factory=dict)        # normalized_name -> Brand
    ledger_parents: dict[str, str] = field(default_factory=dict)  # normalised non-party ledger name -> its group

    @classmethod
    async def load(cls, session: AsyncSession) -> "BrandContext":
        ctx = cls()
        for b in (await session.execute(select(Brand))).scalars().all():
            ctx.brands[b.normalized_name] = b
        rows = (await session.execute(
            select(TallyBrandRule.match_type, TallyBrandRule.pattern, Brand.name)
            .join(Brand, Brand.id == TallyBrandRule.brand_id)
            .where(TallyBrandRule.is_active.is_(True))
        )).all()
        for mtype, pattern, bname in rows:
            (ctx.voucher_rules if mtype == RULE_VOUCHER_TYPE else ctx.group_rules)[norm(pattern)] = bname
        ctx.company_brand = await _company_brand_map(session)
        for name, parent in (await session.execute(
                select(TallyDebtorLedger.name, TallyDebtorLedger.parent_group)
                .where(TallyDebtorLedger.is_debtor.is_(False), TallyDebtorLedger.parent_group.is_not(None)))).all():
            ctx.ledger_parents[norm(name)] = parent
        known = set(ctx.brands) | set(BRAND_ALIASES.values())
        for word, key in list(BRAND_ALIASES.items()) + [(k, k) for k in known] + list(_EXTRA_TOKENS.items()):
            if word in _AMBIGUOUS_TOKENS:
                continue
            ctx.tokens[word] = ctx.display(key)
        return ctx

    def display(self, name_or_key: str) -> str:
        key = BRAND_ALIASES.get(normalize_brand_name(name_or_key), normalize_brand_name(name_or_key))
        b = self.brands.get(key)
        return b.name if b else resolve_canonical_brand_name(name_or_key)

    def sales_ledger_brands(self, sales_ledger: Optional[str]) -> set[str]:
        """Every brand named by the sale's own ledgers, each read with its Tally group."""
        found: set[str] = set()
        for name in (sales_ledger or "").split(SALES_LEDGER_SEP):
            n = norm(name)
            if not n:
                continue
            words = _WORD.findall(n) + _WORD.findall(norm(self.ledger_parents.get(n)))
            found |= {self.tokens[w] for w in words if w in self.tokens}
        return found

    def brand_from_sales_ledger(self, sales_ledger: Optional[str]) -> Optional[str]:
        """The ONE brand named by the sale's own ledgers ("Sales VU; Output CGST 9%" -> VU), each read with its Tally
        group ("Rate Difference (VU)" under "VU Sales"). None when no line names a brand or two brands are named."""
        found = self.sales_ledger_brands(sales_ledger)
        return found.pop() if len(found) == 1 else None

    def group_brands(self, parent_group: Optional[str]) -> set[str]:
        return {self.tokens[w] for w in _WORD.findall(norm(parent_group)) if w in self.tokens}

    def brand_from_group(self, parent_group: Optional[str]) -> Optional[str]:
        found = self.group_brands(parent_group)
        return found.pop() if len(found) == 1 else None

    def brand_from_ledger_name(self, ledger_name: Optional[str]) -> Optional[str]:
        """The ONE brand written in brackets in the ledger's name ("A to Z Grasthi Bhandar (RR)" -> RR)."""
        found = {self.tokens[w] for part in _BRACKETED.findall(norm(ledger_name)) for w in _WORD.findall(part)
                 if w in self.tokens}
        return found.pop() if len(found) == 1 else None

    def decide(
        self,
        *,
        voucher_type: Optional[str] = None,
        override: Optional[str] = None,
        parent_group: Optional[str] = None,
        tally_brand: Optional[str] = None,
        company_guid: Optional[str] = None,
        sales_ledger: Optional[str] = None,
        ledger_name: Optional[str] = None,
    ) -> Decision:
        if company_guid and company_guid in self.company_brand:
            return Decision(self.company_brand[company_guid], SRC_COMPANY)
        vt = norm(voucher_type)
        if vt and vt in self.voucher_rules:
            return Decision(self.voucher_rules[vt], SRC_VOUCHER_TYPE)
        from_sale = self.brand_from_sales_ledger(sales_ledger)
        if from_sale:
            return Decision(from_sale, SRC_SALES_LEDGER)
        if (override or "").strip():
            return Decision(self.display(override), SRC_OVERRIDE)
        grp = norm(parent_group)
        if grp and grp in self.group_rules:
            return Decision(self.group_rules[grp], SRC_LEDGER_GROUP)
        if (tally_brand or "").strip() and tally_brand.strip().lower() != "general":
            return Decision(self.display(tally_brand), SRC_TALLY_LEDGER)
        inferred = self.brand_from_group(parent_group)
        if inferred:
            return Decision(inferred, SRC_GROUP_NAME)
        named = self.brand_from_ledger_name(ledger_name)
        if named:
            return Decision(named, SRC_LEDGER_NAME)
        return Decision(None, SRC_NONE)

    def decide_for_ledger(self, led: Optional[TallyDebtorLedger], *, voucher_type=None, line_brand=None,
                          company_guid=None, sales_ledger=None) -> Decision:
        return self.decide(
            voucher_type=voucher_type,
            sales_ledger=sales_ledger,
            override=led.brand_override if led is not None else None,
            parent_group=led.parent_group if led is not None else None,
            tally_brand=line_brand or (led.brand_tally if led is not None else None),
            company_guid=company_guid or (getattr(led, "company_guid", None) if led is not None else None),
            ledger_name=led.name if led is not None else None,
        )


async def ledgers_without_brand(session: AsyncSession, ledgers: list[TallyDebtorLedger],
                                ctx: Optional["BrandContext"] = None) -> list[TallyDebtorLedger]:
    """
    The ledgers whose brand nobody knows - judged by the SAME rules as the invoices (company, ledger group rule,
    the agent's brand, the brand in the group name or in brackets in the ledger name, the admin override) and by the
    ledger's own live invoices: a ledger whose invoices all carry one brand (from their brand sales ledger) has it.
    """
    if not ledgers:
        return []
    ctx = ctx or await BrandContext.load(session)
    open_ = [l for l in ledgers if not ctx.decide_for_ledger(l).brand]
    if not open_:
        return []
    ids = [l.id for l in open_]
    one_brand: set = set()
    for i in range(0, len(ids), 5000):
        rows = (await session.execute(
            select(Invoice.tally_debtor_ledger_id)
            .where(Invoice.tally_debtor_ledger_id.in_(ids[i:i + 5000]), Invoice.source == InvoiceSource.TALLY,
                   Invoice.tally_retired_at.is_(None))
            .group_by(Invoice.tally_debtor_ledger_id)
            .having(func.bool_and(func.coalesce(func.trim(Invoice.brand), "") != ""),
                    func.count(func.distinct(func.lower(func.trim(Invoice.brand)))) == 1)
        )).scalars().all()
        one_brand |= set(rows)
    return [l for l in open_ if l.id not in one_brand]


# ---------------------------------------------------------------------------
# Why a record is still Unattributed (Outlet Mapping > Unattributed sales)
# ---------------------------------------------------------------------------

WHY_RULE_NOT_APPLIED = "RULE_NOT_APPLIED"        # a rule decides it now; the stored label is older
WHY_AWAITING_SALES_LINE = "AWAITING_SALES_LINE"  # current year: Tally re-sends it with its sales line on its own
WHY_AWAITING_HISTORY = "AWAITING_HISTORY"        # older year: re-sent only when the client agent uploads history
WHY_NO_SALES_LINE = "NO_SALES_LINE"              # Tally's voucher has no sales ledger line at all
WHY_GENERAL_SALES_LEDGER = "GENERAL_SALES_LEDGER"  # booked to a sales ledger that names no brand ("Sale")
WHY_TWO_BRANDS = "TWO_BRANDS_ON_SALE"            # booked to sales ledgers of two brands
WHY_RECEIPT = "RECEIPT_NO_BRANDED_INVOICE"       # a receipt settling no invoice of one brand

# Tax / adjustment lines of a sale: they never name a brand and are not "the" sales ledger the accountant chose.
_TAX_LINE = re.compile(r"^(output|input)\b|\b(c|s|i|u)?gst\b.*%|round(ing)?[ -]?off|\bcess\b|\btcs\b|\btds\b")


def fy_label(d) -> str:
    start = d.year if d.month >= 4 else d.year - 1
    return f"{start}-{str(start + 1)[-2:]}"


def sale_ledger_names(sales_ledger: Optional[str]) -> list[str]:
    """The sales ledgers of a sale without its tax / round-off lines ("Sale; Output CGST 9%" -> ["Sale"])."""
    names = [n.strip() for n in (sales_ledger or "").split(SALES_LEDGER_SEP) if n.strip()]
    return [n for n in names if not _TAX_LINE.search(norm(n))] or names


def ledger_reason(ctx: "BrandContext", led: Optional[TallyDebtorLedger]) -> str:
    """Why the customer's own Tally ledger gives no brand (the reason every sale must carry it instead)."""
    if led is None:
        return "Not linked to a Tally ledger."
    grp = (led.parent_group or "").strip()
    two = sorted(ctx.group_brands(grp))
    if len(two) > 1:
        return f'Its Tally group "{grp}" names more than one brand ({", ".join(two)}), and no brand is set for the ledger.'
    if grp:
        return f'Its Tally group "{grp}" does not name a brand, and no brand is set for the ledger.'
    return "The ledger has no Tally group and no brand is set for it."


def explain_invoice(ctx: "BrandContext", led: Optional[TallyDebtorLedger], *, sales_ledger: Optional[str],
                    voucher_type: Optional[str], company_guid: Optional[str], invoice_date, current_fy_start) -> tuple[str, str]:
    """(code, plain-English reason) for ONE unattributed invoice."""
    d = ctx.decide_for_ledger(led, voucher_type=voucher_type, company_guid=company_guid, sales_ledger=sales_ledger)
    if d.brand:
        return WHY_RULE_NOT_APPLIED, f"A rule now gives {d.brand}; it is applied at the next brand re-attribution."
    if sales_ledger is None:
        if invoice_date is not None and invoice_date < current_fy_start:
            return (WHY_AWAITING_HISTORY,
                    f"FY {fy_label(invoice_date)} invoice: its sales ledger has not been received from Tally. Older years "
                    "are sent again only when the Tally agent on the client PC is set to upload that year's history.")
        return (WHY_AWAITING_SALES_LINE,
                "Its sales ledger has not been received from Tally yet; the Tally agent sends it again on its own "
                "(within a day of this update going live).")
    if not sales_ledger.strip():
        return WHY_NO_SALES_LINE, "The invoice has no sales ledger line in Tally."
    brands = sorted(ctx.sales_ledger_brands(sales_ledger))
    if len(brands) > 1:
        return WHY_TWO_BRANDS, f"The sale is booked to sales ledgers of two brands ({', '.join(brands)})."
    names = ", ".join(f'"{n}"' for n in sale_ledger_names(sales_ledger))
    return WHY_GENERAL_SALES_LEDGER, f"Booked in Tally to {names}, a sales ledger that does not name a brand."


async def _company_brand_map(session: AsyncSession) -> dict[str, str]:
    """Company GUID -> brand for brand-restricted Tally companies (phase 3). Empty until companies are registered."""
    try:
        from app.models.tally_company import TallyCompany
    except ImportError:  # pragma: no cover - phase 3 model not present
        return {}
    rows = (await session.execute(
        select(TallyCompany.guid, Brand.name).join(Brand, Brand.id == TallyCompany.brand_restriction_id)
        .where(TallyCompany.brand_restriction_id.is_not(None))
    )).all()
    return {g: n for g, n in rows}


def _one_brand(brands: Iterable[Optional[str]]) -> Optional[str]:
    """The single brand shared by every settled invoice; None when any is unbranded or two brands are involved."""
    seen: dict[str, str] = {}
    for b in brands:
        if not (b or "").strip():
            return None
        seen.setdefault(normalize_brand_name(resolve_canonical_brand_name(b)), b)
    return next(iter(seen.values())) if len(seen) == 1 else None


async def settled_invoice_brand(session: AsyncSession, payment_id: uuid.UUID) -> Optional[str]:
    """Brand of the invoices this receipt settles (bill-wise), when they all share one brand."""
    from app.models.payment_invoice_allocation import PaymentInvoiceAllocation

    rows = (await session.execute(
        select(Invoice.brand).join(PaymentInvoiceAllocation, PaymentInvoiceAllocation.invoice_id == Invoice.id)
        .where(PaymentInvoiceAllocation.payment_id == payment_id))).scalars().all()
    return _one_brand(rows) if rows else None


def _same(a: Optional[str], b: Optional[str]) -> bool:
    return normalize_brand_name(resolve_canonical_brand_name(a or "")) == normalize_brand_name(
        resolve_canonical_brand_name(b or ""))


# ---------------------------------------------------------------------------
# Historical re-attribution (dry-run / apply / revert)
# ---------------------------------------------------------------------------

@dataclass
class _Change:
    kind: str
    row_id: uuid.UUID
    customer_id: uuid.UUID
    old: Optional[str]
    new: str
    rule: str
    amount: Decimal
    parent_id: Optional[uuid.UUID] = None
    create: bool = False
    voucher_type: Optional[str] = None
    ledger_group: Optional[str] = None
    number: Optional[str] = None


async def _plan(session: AsyncSession, ctx: BrandContext, ledger_ids: Optional[Iterable[uuid.UUID]] = None) -> list[_Change]:
    led_ids = list(ledger_ids) if ledger_ids is not None else None
    changes: list[_Change] = []

    inv_q = (
        select(Invoice.id, Invoice.customer_id, Invoice.brand, Invoice.tally_voucher_type, Invoice.amount,
               Invoice.invoice_number, Invoice.tally_sales_ledger, TallyDebtorLedger)
        .outerjoin(TallyDebtorLedger, TallyDebtorLedger.id == Invoice.tally_debtor_ledger_id)
        .where(Invoice.source == InvoiceSource.TALLY)
    )
    if led_ids is not None:
        inv_q = inv_q.where(Invoice.tally_debtor_ledger_id.in_(led_ids or [uuid.UUID(int=0)]))
    for iid, cid, brand, vtype, amount, number, sales_ledger, led in (await session.execute(inv_q)).all():
        d = ctx.decide_for_ledger(led, voucher_type=vtype, company_guid=getattr(led, "company_guid", None),
                                  sales_ledger=sales_ledger)
        if d.brand and not _same(d.brand, brand):
            changes.append(_Change(AUDIT_INVOICE, iid, cid, brand, d.brand, d.source, amount or ZERO,
                                   voucher_type=vtype, ledger_group=led.parent_group if led else None, number=number))

    alloc_count = (
        select(PaymentBrandAllocation.payment_id, func.count().label("n"),
               func.min(PaymentBrandAllocation.brand).label("brand"),
               func.min(cast(PaymentBrandAllocation.id, String)).label("aid"))
        .group_by(PaymentBrandAllocation.payment_id).subquery()
    )
    pay_q = (
        select(Payment.id, Payment.customer_id, Payment.amount, Payment.tally_voucher_type,
               alloc_count.c.n, alloc_count.c.brand, alloc_count.c.aid, TallyDebtorLedger)
        .outerjoin(alloc_count, alloc_count.c.payment_id == Payment.id)
        .outerjoin(TallyDebtorLedger, TallyDebtorLedger.id == Payment.tally_debtor_ledger_id)
        .where(Payment.source == PaymentSource.TALLY)
    )
    if led_ids is not None:
        pay_q = pay_q.where(Payment.tally_debtor_ledger_id.in_(led_ids or [uuid.UUID(int=0)]))
    # Receipts the rules cannot attribute take the one brand of the invoices they settle (bill-wise).
    from app.models.payment_invoice_allocation import PaymentInvoiceAllocation
    settled: dict[uuid.UUID, list] = defaultdict(list)
    settled_q = (select(PaymentInvoiceAllocation.payment_id, Invoice.brand)
                 .join(Invoice, Invoice.id == PaymentInvoiceAllocation.invoice_id))
    if led_ids is not None:  # one ledger's re-attribution reads only that ledger's receipts
        settled_q = settled_q.join(Payment, Payment.id == PaymentInvoiceAllocation.payment_id).where(
            Payment.tally_debtor_ledger_id.in_(led_ids or [uuid.UUID(int=0)]))
    for pid_, b_ in (await session.execute(settled_q)).all():
        settled[pid_].append(b_)
    for pid, cid, amount, vtype, n, cur, aid, led in (await session.execute(pay_q)).all():
        if n and n > 1:
            continue  # a split allocation was set deliberately: never re-labelled automatically
        d = ctx.decide_for_ledger(led, voucher_type=vtype, company_guid=getattr(led, "company_guid", None))
        if not d.brand and not (n and (cur or "").strip()) and settled.get(pid):
            b = _one_brand(settled[pid])
            if b:
                d = Decision(ctx.display(b), SRC_SETTLED)
        if not d.brand or (n and _same(d.brand, cur)):
            continue
        changes.append(_Change(
            AUDIT_PAYMENT_ALLOCATION, uuid.UUID(aid) if aid else uuid.uuid4(), cid, cur if n else None, d.brand,
            d.source, amount or ZERO, parent_id=pid, create=not n, voucher_type=vtype,
            ledger_group=led.parent_group if led else None,
        ))
    return changes


def _summary(changes: list[_Change], run_id: Optional[uuid.UUID], applied: bool) -> dict[str, Any]:
    groups: dict[tuple, dict] = defaultdict(lambda: {"rows": 0, "amount": ZERO})
    for c in changes:
        g = groups[(c.kind, c.old or "Unattributed", c.new, c.rule)]
        g["rows"] += 1
        g["amount"] += c.amount
    by_change = [
        {"kind": k[0], "from": k[1], "to": k[2], "rule": k[3], "rows": v["rows"], "amount": str(v["amount"])}
        for k, v in sorted(groups.items(), key=lambda kv: (-kv[1]["rows"], kv[0]))
    ]
    sample = [
        {"kind": c.kind, "id": str(c.parent_id or c.row_id), "number": c.number, "voucher_type": c.voucher_type,
         "ledger_group": c.ledger_group, "from": c.old or "Unattributed", "to": c.new, "rule": c.rule,
         "amount": str(c.amount)}
        for c in changes[:200]
    ]
    return {
        "run_id": str(run_id) if run_id else None,
        "applied": applied,
        "invoices": sum(1 for c in changes if c.kind == AUDIT_INVOICE),
        "receipts": sum(1 for c in changes if c.kind == AUDIT_PAYMENT_ALLOCATION),
        "by_change": by_change,
        "sample": sample,
    }


async def reattribute(
    session: AsyncSession,
    *,
    apply: bool = False,
    actor_id: Optional[uuid.UUID] = None,
    ledger_ids: Optional[Iterable[uuid.UUID]] = None,
    ctx: Optional[BrandContext] = None,
) -> dict[str, Any]:
    """Re-label live Tally invoices / receipt allocations with the current rules.

    ``apply=False`` (default) only reports what would change. ``apply=True`` writes the brand columns and one audit row
    per change in the caller's transaction (the caller commits). Amounts are never touched; a row the rules cannot
    attribute keeps its stored brand."""
    ctx = ctx or await BrandContext.load(session)
    changes = await _plan(session, ctx, ledger_ids)
    if not apply or not changes:
        return _summary(changes, None, False)

    run_id = uuid.uuid4()
    brand_ids: dict[str, Optional[uuid.UUID]] = {}

    async def _bid(name: str) -> Optional[uuid.UUID]:
        if name not in brand_ids:
            b = await ensure_brand(session, name)
            brand_ids[name] = b.id if b else None
        return brand_ids[name]

    audits: list[BrandAttributionAudit] = []
    new_links: set[tuple[uuid.UUID, str]] = set()
    for c in changes:
        nid = await _bid(c.new)
        if c.kind == AUDIT_INVOICE:
            old_id = (await session.execute(select(Invoice.brand_id).where(Invoice.id == c.row_id))).scalar()
            await session.execute(update(Invoice).where(Invoice.id == c.row_id).values(brand=c.new, brand_id=nid))
            audits.append(BrandAttributionAudit(run_id=run_id, row_kind=c.kind, row_id=c.row_id, old_brand=c.old,
                                                new_brand=c.new, old_brand_id=old_id, new_brand_id=nid,
                                                rule=c.rule, actor_id=actor_id))
        elif c.create:
            alloc = PaymentBrandAllocation(id=c.row_id, payment_id=c.parent_id, brand=c.new, brand_id=nid,
                                           allocated_amount=c.amount)
            session.add(alloc)
            audits.append(BrandAttributionAudit(run_id=run_id, row_kind=c.kind, row_id=c.row_id, parent_id=c.parent_id,
                                                old_brand=None, new_brand=c.new, new_brand_id=nid, created_row=True,
                                                rule=c.rule, actor_id=actor_id))
        else:
            old_id = (await session.execute(
                select(PaymentBrandAllocation.brand_id).where(PaymentBrandAllocation.id == c.row_id))).scalar()
            await session.execute(update(PaymentBrandAllocation).where(PaymentBrandAllocation.id == c.row_id)
                                  .values(brand=c.new, brand_id=nid))
            audits.append(BrandAttributionAudit(run_id=run_id, row_kind=c.kind, row_id=c.row_id, parent_id=c.parent_id,
                                                old_brand=c.old, new_brand=c.new, old_brand_id=old_id, new_brand_id=nid,
                                                rule=c.rule, actor_id=actor_id))
        new_links.add((c.customer_id, c.new))

    # Outlet <-> brand links (brand filters and outlet counts use customer_brands).
    for cid, bname in sorted(new_links, key=lambda x: (str(x[0]), x[1])):
        exists_ = (await session.execute(select(CustomerBrand.id).where(
            CustomerBrand.customer_id == cid, func.lower(CustomerBrand.brand) == bname.lower()))).first()
        if exists_:
            continue
        link = CustomerBrand(id=uuid.uuid4(), customer_id=cid, brand=bname, brand_id=await _bid(bname), is_active=True)
        session.add(link)
        audits.append(BrandAttributionAudit(run_id=run_id, row_kind=AUDIT_CUSTOMER_BRAND, row_id=link.id,
                                            parent_id=cid, new_brand=bname, new_brand_id=link.brand_id,
                                            created_row=True, rule="LINK", actor_id=actor_id))
    session.add_all(audits)
    await session.flush()
    return _summary(changes, run_id, True)


async def revert_run(session: AsyncSession, run_id: uuid.UUID) -> dict[str, Any]:
    """Undo one applied run from its audit rows. A row changed again after the run (its brand is no longer the run's
    new brand) is left alone and reported as a conflict."""
    rows = (await session.execute(
        select(BrandAttributionAudit).where(BrandAttributionAudit.run_id == run_id,
                                            BrandAttributionAudit.reverted_at.is_(None))
        .order_by(BrandAttributionAudit.id.desc())
    )).scalars().all()
    reverted = conflicts = 0
    now = func.now()
    for a in rows:
        if a.row_kind == AUDIT_INVOICE:
            res = await session.execute(update(Invoice).where(Invoice.id == a.row_id, Invoice.brand == a.new_brand)
                                        .values(brand=a.old_brand, brand_id=a.old_brand_id))
        elif a.row_kind == AUDIT_PAYMENT_ALLOCATION and a.created_row:
            res = await session.execute(delete(PaymentBrandAllocation).where(
                PaymentBrandAllocation.id == a.row_id, PaymentBrandAllocation.brand == a.new_brand))
        elif a.row_kind == AUDIT_PAYMENT_ALLOCATION:
            res = await session.execute(update(PaymentBrandAllocation).where(
                PaymentBrandAllocation.id == a.row_id, PaymentBrandAllocation.brand == a.new_brand)
                .values(brand=a.old_brand, brand_id=a.old_brand_id))
        else:  # CUSTOMER_BRAND link created by the run
            res = await session.execute(delete(CustomerBrand).where(CustomerBrand.id == a.row_id))
        if res.rowcount:
            reverted += 1
        else:
            conflicts += 1
        a.reverted_at = now
    await session.flush()
    return {"run_id": str(run_id), "reverted": reverted, "conflicts": conflicts}


async def list_runs(session: AsyncSession) -> list[dict[str, Any]]:
    rows = (await session.execute(
        select(BrandAttributionAudit.run_id, func.min(BrandAttributionAudit.created_at),
               func.count(), func.count(BrandAttributionAudit.reverted_at),
               func.min(cast(BrandAttributionAudit.actor_id, String)))
        .group_by(BrandAttributionAudit.run_id).order_by(func.min(BrandAttributionAudit.created_at).desc())
    )).all()
    return [{"run_id": str(r), "created_at": c.isoformat() if c else None, "changes": n, "reverted": rv,
             "actor_id": actor} for r, c, n, rv, actor in rows]


async def unattributed_groups(session: AsyncSession) -> list[dict[str, Any]]:
    """Tally groups whose live invoices still have no brand (for client confirmation; nothing is assigned)."""
    rows = (await session.execute(
        select(TallyDebtorLedger.parent_group, func.count(Invoice.id), func.coalesce(func.sum(Invoice.amount), ZERO))
        .select_from(Invoice)
        .outerjoin(TallyDebtorLedger, TallyDebtorLedger.id == Invoice.tally_debtor_ledger_id)
        .where(Invoice.source == InvoiceSource.TALLY,
               and_(func.coalesce(func.trim(Invoice.brand), "") == ""))
        .group_by(TallyDebtorLedger.parent_group)
        .order_by(func.sum(Invoice.amount).desc())
    )).all()
    return [{"ledger_group": g, "invoices": n, "amount": str(a)} for g, n, a in rows]
