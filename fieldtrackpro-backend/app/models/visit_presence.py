"""Answers to the in-app checkout reminder "Are you still at the outlet?" (release 3.4).

One row per answer. The phone sends each answer with an idempotency key generated when the prompt was answered,
so an answer replayed by the offline queue is stored once (unique visit_id + idempotency_key).
"""
from __future__ import annotations

import enum
import uuid
from datetime import datetime
from typing import Optional

from sqlalchemy import DateTime, Float, ForeignKey, Integer, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class PresenceResponse(str, enum.Enum):
    YES = "YES"  # still at the outlet: keep the visit open, remind again later
    NO = "NO"    # left the outlet: the app starts the check-out flow


class VisitPresenceConfirmation(Base):
    __tablename__ = "visit_presence_confirmations"
    __table_args__ = (UniqueConstraint("visit_id", "idempotency_key", name="uq_presence_visit_idem"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    visit_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("visits.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    response: Mapped[str] = mapped_column(String(8))
    # NOTIFICATION (tapped the phone notification) | APP_OPEN (prompt shown when the app was opened/resumed)
    source: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    reminder_seq: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    prompted_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    responded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    visit_status_at_receipt: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    latitude: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    longitude: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    accuracy_m: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    distance_from_outlet_m: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    idempotency_key: Mapped[str] = mapped_column(String(100))
