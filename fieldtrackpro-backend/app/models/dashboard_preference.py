"""
Per-user dashboard layout (release 3.5): which KPI cards and sections a user shows, and in which order.

One row per user (never shared). ``layout`` is {"version": 1, "kpis": [{"id", "visible"}], "sections": [...]}; the
web app owns the widget registry, so unknown ids are ignored there and new widgets appear with their default.
Deleting the row = back to the default layout. Only the user's own row is ever read or written.
"""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class DashboardPreference(Base):
    __tablename__ = "dashboard_preferences"

    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    layout: Mapped[dict] = mapped_column(JSONB, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(),
                                                 nullable=False)
