"""
Monthly targets (release 3.5, phase 5): party / outlet-wise Sales, Current-collection and Old-outstanding-collection
targets for one month, owned by ONE field officer (FOS).

  * One row per (month, outlet[, brand]) - enforced by unique indexes - so an outlet's target can never be counted
    twice when FOS targets are added up into team / company totals.
  * Achievement is never stored: it is computed from the Tally-synchronised invoices and receipts every time it is
    read (services/target_service.py), so a late Tally correction updates it automatically.
  * Targets are created by an ADMIN or an authorised Team Leader (an EMPLOYEE with employees.is_team_leader, for the
    FOS reporting to them). A FOS reads their own targets only. A month closed in Monthly Snapshots (FINALIZED) locks
    its targets.
"""
from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Optional

from sqlalchemy import DateTime, ForeignKey, Integer, Numeric, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class MonthlyTarget(Base):
    __tablename__ = "monthly_targets"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    period_year: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    period_month: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    employee_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("employees.id", ondelete="RESTRICT"), nullable=False, index=True)
    customer_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("customers.id", ondelete="RESTRICT"), nullable=False, index=True)
    #: NULL = all active brands of the outlet (the default); a brand = a brand-wise target.
    brand_id: Mapped[Optional[uuid.UUID]] = mapped_column(ForeignKey("brands.id", ondelete="RESTRICT"), nullable=True)
    sales_target: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False, default=Decimal("0"))
    current_collection_target: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False, default=Decimal("0"))
    old_outstanding_collection_target: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False, default=Decimal("0"))
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_by: Mapped[Optional[uuid.UUID]] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    updated_by: Mapped[Optional[uuid.UUID]] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    @property
    def total_collection_target(self) -> Decimal:
        return (self.current_collection_target or Decimal("0")) + (self.old_outstanding_collection_target or Decimal("0"))


class MonthlyTargetAudit(Base):
    __tablename__ = "monthly_target_audit"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    target_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    action: Mapped[str] = mapped_column(String(20), nullable=False)   # CREATE | UPDATE | DELETE
    actor_id: Mapped[Optional[uuid.UUID]] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    before: Mapped[Optional[dict]] = mapped_column(JSONB, nullable=True)
    after: Mapped[Optional[dict]] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
