"""
Brand attribution rules and the audit trail of brand re-attribution (release 3.5).

* ``tally_brand_rules``: admin-maintained rules that name a brand from Tally facts the agent already sends:
    VOUCHER_TYPE  - the Tally voucher type ("RR Sales" -> RR, "Singer Sales" -> Singer)
    LEDGER_GROUP  - the debtor ledger's parent group, exact (case/space-insensitive) match, for groups the client
                    confirms (e.g. a person-named group). Never seeded: only an admin creates these.
  Only ACTIVE rules are applied. A rule never changes an amount, a date or an identity - only the brand label.

* ``brand_attribution_audit``: one row per brand change made by a re-attribution run (old -> new, the rule that
  decided it, who ran it). A run is reversed from these rows; nothing else is needed to undo it.
"""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Optional

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base

RULE_VOUCHER_TYPE = "VOUCHER_TYPE"
RULE_LEDGER_GROUP = "LEDGER_GROUP"
RULE_TYPES = (RULE_VOUCHER_TYPE, RULE_LEDGER_GROUP)

AUDIT_INVOICE = "INVOICE"
AUDIT_PAYMENT_ALLOCATION = "PAYMENT_ALLOCATION"
AUDIT_CUSTOMER_BRAND = "CUSTOMER_BRAND"


class TallyBrandRule(Base):
    __tablename__ = "tally_brand_rules"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    match_type: Mapped[str] = mapped_column(String(20), nullable=False)
    #: Stored normalised (lower case, single spaces) so matching is exact on the normalised form.
    pattern: Mapped[str] = mapped_column(String(150), nullable=False)
    brand_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")
    note: Mapped[Optional[str]] = mapped_column(String(300), nullable=True)
    created_by: Mapped[Optional[uuid.UUID]] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class BrandAttributionAudit(Base):
    __tablename__ = "brand_attribution_audit"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), index=True, nullable=False)
    row_kind: Mapped[str] = mapped_column(String(24), nullable=False)
    row_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    #: Payment allocations: the payment the allocation belongs to (an allocation row may be created by the run).
    parent_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), nullable=True)
    old_brand: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    new_brand: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    old_brand_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), nullable=True)
    new_brand_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), nullable=True)
    #: True when the run CREATED the row (a receipt that had no brand allocation, a new outlet-brand link).
    created_row: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    rule: Mapped[str] = mapped_column(String(40), nullable=False)
    actor_id: Mapped[Optional[uuid.UUID]] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    reverted_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
