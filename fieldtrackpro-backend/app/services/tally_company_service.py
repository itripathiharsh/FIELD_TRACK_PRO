"""
Tally company isolation (release 3.5, phase 3) - the ONE place deciding which company a Tally batch / row belongs to.

Rules
  * An agent is bound to ONE company, kept in sync_agents.bound_company_guid (see :func:`agent_company`). A batch for
    another company is refused (409 COMPANY_MISMATCH); a heartbeat never re-binds it. A second company needs its own
    agent registration (one agent instance per company on the client VM).
  * Every row synced from Tally carries company_guid. Rows written before 3.5 are recognised by their GUID prefix
    (a Tally GUID starts with its company's GUID), see :func:`owned_by`.
  * Deletion manifests, reconcile "extras", ledger snapshots and bills snapshots only ever look at the rows of the
    batch's own company, so one company's snapshot can never retire or replace another company's records.
  * A brand-restricted company (SGRG Technologies -> RR) contributes only that brand, from its cut-over date:
    see :func:`voucher_exclusion`.
  * A debtor ledger named after another registered company is an inter-company account (stock transfer between SGRG
    companies) and is EXCLUDED from the Distribution business, so a transfer never counts as a sale.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from typing import Optional

from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.exceptions.custom import BaseAPIException
from app.models.brand import Brand
from app.models.tally_company import TallyCompany

R_BEFORE_CUTOVER = "BEFORE_COMPANY_CUTOVER"
R_OUTSIDE_COMPANY_BRAND = "OUTSIDE_COMPANY_BRAND"


def _norm_name(name: Optional[str]) -> str:
    s = re.sub(r"[^a-z0-9 ]+", " ", (name or "").lower())
    s = re.sub(r"\b(pvt|private|ltd|limited|opc|the)\b", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def owned_by(company_column, guid_expr, company_guid: str):
    """SQL: the row belongs to ``company_guid`` (stored column, or - for rows written before 3.5 - its GUID prefix)."""
    return or_(company_column == company_guid,
               and_(company_column.is_(None), guid_expr.like(company_guid + "-%")))


async def ensure_company(session: AsyncSession, guid: Optional[str], name: Optional[str]) -> Optional[TallyCompany]:
    """Registers a company the first time an agent reports it (the first one becomes primary). Restrictions (brand,
    cut-over) are only ever set by an admin."""
    if not guid:
        return None
    c = await session.get(TallyCompany, guid)
    if c is None:
        has_primary = (await session.execute(select(TallyCompany.guid).where(TallyCompany.is_primary))).first()
        c = TallyCompany(guid=guid, name=(name or guid)[:255], is_primary=not has_primary,
                         note="Registered when its agent first reported it")
        session.add(c)
        await session.flush()
    return c


# Heartbeat statuses in which the agent itself refuses to sync (agent 2.2+/3.x): the company it reports then is NOT
# the company it is configured for, so it must never bind the agent.
REFUSING_STATUSES = frozenset({"WRONG_COMPANY", "MULTIPLE_COMPANIES", "NO_COMPANY_GUID", "NO_COMPANY",
                               "NO_COMPANY_LOADED"})


def agent_company(agent) -> Optional[str]:
    """The company ``agent`` is bound to (None = not bound yet). Only ``bound_company_guid`` counts:
    ``tally_company_guid`` is merely what the agent last reported, and pre-3.5 servers overwrite it on every heartbeat
    (that is how a Services agent came to show SGRG Technologies while Technologies was open in Tally)."""
    if agent is None:
        return None
    return (getattr(agent, "bound_company_guid", None) or "").strip() or None


async def bind_batch_company(session: AsyncSession, agent, batch_company: Optional[str]) -> Optional[str]:
    """The company of a batch from ``agent``. Refuses a batch for another company than the agent is bound to; an
    unbound agent is bound to the company of its first batch."""
    bound = agent_company(agent)
    sent = (batch_company or "").strip() or None
    if bound and sent and bound != sent:
        raise BaseAPIException(
            status_code=409, error_code="COMPANY_MISMATCH",
            detail=(f"This agent is bound to Tally company {bound}; a batch for {sent} is refused. "
                    "Register a separate agent for the other company."),
        )
    company = sent or bound
    if company:
        # the reported name only names the company the agent reported (it may have reported another one last)
        reported = (agent.tally_company_guid or "").strip()
        await ensure_company(session, company, agent.tally_company_name if reported == company else None)
        if not bound:
            agent.bound_company_guid = company
    return company


async def company_count(session: AsyncSession) -> int:
    return (await session.execute(select(func.count()).select_from(TallyCompany))).scalar() or 0


@dataclass
class CompanyContext:
    company: Optional[TallyCompany] = None
    restricted_brand: Optional[str] = None
    other_company_names: set = field(default_factory=set)

    @classmethod
    async def load(cls, session: AsyncSession, company_guid: Optional[str]) -> "CompanyContext":
        ctx = cls()
        rows = (await session.execute(select(TallyCompany))).scalars().all()
        for c in rows:
            if c.guid == company_guid:
                ctx.company = c
            else:
                for n in (c.name, c.short_name):
                    if _norm_name(n):
                        ctx.other_company_names.add(_norm_name(n))
        if ctx.company is not None and ctx.company.brand_restriction_id:
            b = await session.get(Brand, ctx.company.brand_restriction_id)
            ctx.restricted_brand = b.name if b else None
        return ctx

    def voucher_exclusion(self, voucher_date: Optional[date], voucher_type_brand: Optional[str]) -> Optional[str]:
        """Exclusion reason for a voucher of a brand-restricted company, else None.
        * dated before the company's cut-over -> BEFORE_COMPANY_CUTOVER
        * Tally's voucher type names a DIFFERENT brand (e.g. "Singer Sales" in the RR company) -> OUTSIDE_COMPANY_BRAND
        """
        c = self.company
        if c is None:
            return None
        if c.cutover_date and voucher_date and voucher_date < c.cutover_date:
            return R_BEFORE_CUTOVER
        if self.restricted_brand and voucher_type_brand and voucher_type_brand.lower() != self.restricted_brand.lower():
            return R_OUTSIDE_COMPANY_BRAND
        return None

    def is_intercompany_ledger(self, ledger_name: Optional[str]) -> bool:
        n = _norm_name(ledger_name)
        return bool(n) and any(n == o or (len(o) > 6 and o in n) for o in self.other_company_names)


async def latest_bill_runs(session: AsyncSession):
    """The latest COMPLETE Bills Receivable snapshot of EACH company (one company's newer snapshot must not hide the
    other company's open bills)."""
    from app.models.tally_ledger import TallySnapshotRun

    rows = (await session.execute(
        select(TallySnapshotRun).where(TallySnapshotRun.kind == "BILLS", TallySnapshotRun.status == "COMPLETE")
        .order_by(TallySnapshotRun.as_of_date.desc().nullslast(), TallySnapshotRun.completed_at.desc())
    )).scalars().all()
    seen: dict = {}
    for r in rows:
        seen.setdefault(r.company_guid, r)
    return list(seen.values())


def company_summary_rows(rows) -> list[dict]:
    return [{"guid": c.guid, "name": c.name, "short_name": c.short_name, "is_primary": c.is_primary,
             "is_active": c.is_active, "cutover_date": c.cutover_date.isoformat() if c.cutover_date else None,
             "note": c.note} for c in rows]
