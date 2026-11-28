"""
Tally companies FieldTrack reads (release 3.5, phase 3).

SGRG Services (OPC) Pvt Ltd is the PRIMARY company (every brand). SGRG Technologies holds RR from the agreed cut-over
date: it is registered with ``brand_restriction_id`` = RR and ``cutover_date``, so
  * every record from it is RR (brand attribution rule 1, services/brand_attribution.py),
  * a voucher dated before the cut-over, or one Tally itself labels as another brand (e.g. a "Singer Sales" voucher
    type), is excluded (retired, never deleted) instead of being counted as RR,
  * its manifest / reconcile / ledger and bills snapshots only ever touch its own rows (company isolation).

A Tally GUID starts with its company's GUID, so every row also carries ``company_guid`` (backfilled from that prefix).
"""
from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Optional

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class TallyCompany(Base):
    __tablename__ = "tally_companies"

    guid: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    short_name: Mapped[Optional[str]] = mapped_column(String(60), nullable=True)
    is_primary: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")
    #: Only this brand is taken from the company (SGRG Technologies -> RR). NULL = every brand (SGRG Services).
    brand_restriction_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        ForeignKey("brands.id", ondelete="RESTRICT"), nullable=True
    )
    #: First day the company's records count (SGRG Technologies: the agreed "7th"). NULL = no limit.
    cutover_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    note: Mapped[Optional[str]] = mapped_column(String(300), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
