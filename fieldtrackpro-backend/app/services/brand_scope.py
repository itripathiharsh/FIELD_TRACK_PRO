"""
Active-brand scope: the ONE rule deciding which brands current operational reports show (release 3.5, phase 2).

The admin-curated brand master (`brands.is_active`, Settings > Brand Management) is the only source of truth. Today the
active SGRG brands are USHA, Zebronics, RR, VU and Singer; Oppo, Philips (and Samsung, Havells, Finolex, Anchor) are
inactive.

Scope ``active`` (the default for every operational report, dashboard card, filter list and export)
    * money is counted only when its brand is an ACTIVE master brand, or when it has no brand at all
      ("Unattributed" - unknown is not discontinued, e.g. the person-named Tally groups awaiting the client);
    * an inactive brand never appears as a row, a card, a filter option or inside a total.
Scope ``all`` (``include_inactive_brands=true``: the explicit "Include discontinued brands (history)" switch)
    * everything, exactly as before 3.5. Historical Oppo / Philips records are never deleted or altered; they are
      only left out of the active views.

How it is applied without a second set of queries: :func:`effective_brand_filter` turns the scope into the brand
filter the reports already understand ("USHA,Zebronics,RR,VU,Singer,Unattributed", intersected with any brand the
user selected). Every report keeps its single query path; the scope is just one more brand filter.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.brand import Brand
from app.services.brand_service import BRAND_ALIASES, normalize_brand_name, resolve_canonical_brand_name
from app.services.report_filters import UNATTRIBUTED_BRAND, as_list

def history_allowed(include_inactive: Any) -> bool:
    """Whether the "include discontinued brands" history view may be honoured at all.

    Off unless ``settings.show_discontinued_brands`` is set: the client works only with the active brand master, so by
    default the request flag is ignored and every caller gets the active scope."""
    from app.config import settings

    return bool(include_inactive) and bool(settings.show_discontinued_brands)


def discontinued_outlet_ids():
    """SELECT of customer ids whose every brand link is a discontinued (inactive) master brand.

    Such an outlet (an Oppo- or Philips-only dealer) is shown nowhere while ``settings.show_discontinued_brands`` is
    off. An outlet with no brand link at all (created in FieldTrack, awaiting Tally) is NOT discontinued, and an outlet
    with any active brand stays."""
    from sqlalchemy import func

    from app.models.customer_brand import CustomerBrand

    return (select(CustomerBrand.customer_id)
            .join(Brand, Brand.id == CustomerBrand.brand_id)
            .group_by(CustomerBrand.customer_id)
            .having(func.bool_and(Brand.is_active.is_(False))))


def visible_outlet_clause(customer_id_col=None):
    """SQL condition keeping only outlets of the active brand scope (``true`` when the history view is enabled)."""
    from sqlalchemy import true

    from app.config import settings

    if settings.show_discontinued_brands:
        return true()
    if customer_id_col is None:
        from app.models.customer import Customer
        customer_id_col = Customer.id
    return customer_id_col.not_in(discontinued_outlet_ids())


async def is_outlet_visible(session: AsyncSession, customer_id: Any) -> bool:
    from app.config import settings
    from app.models.customer_brand import CustomerBrand

    if settings.show_discontinued_brands or customer_id is None:
        return True
    hit = (await session.execute(
        discontinued_outlet_ids().where(CustomerBrand.customer_id == customer_id))).first()
    return hit is None


async def assert_outlet_in_brand_scope(session: AsyncSession, customer_id: Any) -> None:
    """Refuse work (a visit, a planned visit) on an outlet that is shown nowhere (discontinued brands only)."""
    if not await is_outlet_visible(session, customer_id):
        from app.exceptions.custom import BaseAPIException

        raise BaseAPIException(status_code=404, detail=f"Customer with id '{customer_id}' not found.",
                               error_code="CUSTOMER_NOT_FOUND")


#: A brand filter value that matches no record (the user selected only inactive brands in the active scope).
NO_BRAND_MATCH = "__no_active_brand__"
UNBRANDED_KEYS = {"", "unbranded", "general", normalize_brand_name(UNATTRIBUTED_BRAND)}


@dataclass(frozen=True)
class BrandScope:
    include_inactive: bool
    active: tuple[str, ...]                 # display names of active brands
    inactive: tuple[str, ...]               # display names hidden in the active scope
    active_keys: frozenset[str] = field(default_factory=frozenset)   # canonical keys of active brands

    def key(self, label: Optional[str]) -> str:
        n = normalize_brand_name(label or "")
        if n in UNBRANDED_KEYS:
            return ""
        return BRAND_ALIASES.get(n, normalize_brand_name(resolve_canonical_brand_name(label or "")))

    def allows(self, label: Optional[str]) -> bool:
        """Python-side check for one brand label (a report row, an outlet's brand row, an allocation)."""
        if self.include_inactive:
            return True
        k = self.key(label)
        return k == "" or k in self.active_keys

    @property
    def hidden_names(self) -> list[str]:
        """Discontinued brand names a screen may mention ("hidden: Oppo"). Empty while the history view is disabled:
        the client then never sees those names anywhere."""
        if self.include_inactive or not history_allowed(True):
            return []
        return list(self.inactive)

    def describe(self) -> str:
        if self.include_inactive:
            return "All brands, including discontinued"
        if not history_allowed(True):
            # The client works only with the active brands: never name the discontinued ones on screen.
            return "Brands: " + ", ".join(self.active) if self.active else "Active brands only"
        hidden = ", ".join(self.inactive) if self.inactive else "none"
        return f"Active brands only (discontinued hidden: {hidden})"


async def load_scope(session: AsyncSession, include_inactive: bool = False) -> BrandScope:
    rows = (await session.execute(select(Brand.name, Brand.normalized_name, Brand.is_active)
                                  .order_by(Brand.name))).all()
    active = tuple(n for n, _, a in rows if a)
    inactive = tuple(n for n, _, a in rows if not a)
    keys = frozenset(BRAND_ALIASES.get(k, k) for _, k, a in rows if a)
    return BrandScope(include_inactive=history_allowed(include_inactive), active=active, inactive=inactive,
                      active_keys=keys)


def scoped_filter(scope: BrandScope, brand: Any) -> Optional[str]:
    """Pure form of :func:`effective_brand_filter` (no database)."""
    selected = as_list(brand)
    if scope.include_inactive:
        return ",".join(selected) if selected else None
    allowed = list(scope.active) + [UNATTRIBUTED_BRAND]
    if not selected:
        return ",".join(allowed)
    kept = [b for b in selected if b.lower() == UNATTRIBUTED_BRAND.lower() or scope.allows(b)]
    return ",".join(kept) if kept else NO_BRAND_MATCH


async def effective_brand_filter(session: AsyncSession, brand: Any, include_inactive: bool = False) -> Optional[str]:
    """The brand filter a report must apply for the requested scope (see module doc). Idempotent."""
    return scoped_filter(await load_scope(session, include_inactive), brand)


def is_scope_filter(scope: BrandScope, brand: Optional[str]) -> bool:
    """True when ``brand`` is exactly the implicit active-scope filter (the user selected no brand)."""
    return not scope.include_inactive and brand == scoped_filter(scope, None)


def visible_brand_rows(scope: BrandScope, rows: Iterable[Any], attr: str = "brand") -> list:
    return [r for r in rows if scope.allows(getattr(r, attr))]


async def month_flows(session: AsyncSession, include_inactive: bool = False) -> dict[tuple[int, int], tuple]:
    """(year, month) -> (sales, collection) of live Tally invoices / collected money, in the brand scope.

    Used by Monthly Snapshots to show the active-brand figures next to the stored month-close totals (the stored
    totals of a FINALIZED month are an accounting record and are never rewritten). Collection uses the receipt's brand
    allocation; a receipt without any allocation is unattributed and always counted."""
    from decimal import Decimal

    from sqlalchemy import exists, func, literal

    from app.models.invoice import Invoice, InvoiceSource
    from app.models.payment import Payment, PaymentBrandAllocation
    from app.services import payment_tally
    from app.services.report_service import _brand_clause

    zero = Decimal("0.00")
    include_inactive = history_allowed(include_inactive)
    flt = await effective_brand_filter(session, None, include_inactive)
    y_inv, m_inv = func.extract("year", Invoice.invoice_date), func.extract("month", Invoice.invoice_date)
    inv_q = (select(y_inv, m_inv, func.coalesce(func.sum(Invoice.amount), zero))
             .where(Invoice.source == InvoiceSource.TALLY, Invoice.invoice_date.is_not(None)).group_by(y_inv, m_inv))
    clause = _brand_clause(Invoice.brand, flt)
    if clause is not None:
        inv_q = inv_q.where(clause)
    out: dict[tuple[int, int], list] = {}
    for y, m, amt in (await session.execute(inv_q)).all():
        out.setdefault((int(y), int(m)), [zero, zero])[0] += amt

    y_p, m_p = func.extract("year", Payment.payment_date), func.extract("month", Payment.payment_date)
    base = Payment.payment_date.is_not(None), payment_tally.collected_clause()
    if include_inactive:
        queries = [select(y_p, m_p, func.coalesce(func.sum(Payment.amount), zero)).where(*base)]
    else:
        scope = await load_scope(session, False)
        from app.services.report_service import _brand_aliases
        aliases = _brand_aliases(list(scope.active)) or [NO_BRAND_MATCH]
        no_alloc = ~exists(select(literal(1)).where(PaymentBrandAllocation.payment_id == Payment.id).correlate(Payment))
        queries = [
            select(y_p, m_p, func.coalesce(func.sum(PaymentBrandAllocation.allocated_amount), zero))
            .join(PaymentBrandAllocation, PaymentBrandAllocation.payment_id == Payment.id)
            .where(*base, func.lower(PaymentBrandAllocation.brand).in_(aliases)),
            select(y_p, m_p, func.coalesce(func.sum(Payment.amount), zero)).where(*base, no_alloc),
        ]
    for q in queries:
        for y, m, amt in (await session.execute(q.group_by(y_p, m_p))).all():
            out.setdefault((int(y), int(m)), [zero, zero])[1] += amt
    return {k: (v[0], v[1]) for k, v in out.items()}
