"""Per-user dashboard layout (release 3.5).

Revision ID: gA1d2a3s4h5b
Revises: g9h1i2e3r4a5
Create Date: 2026-11-29 16:00:00.000000

Additive only: dashboard_preferences (one row per user, JSONB layout). Downgrade drops it.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "gA1d2a3s4h5b"
down_revision: Union[str, None] = "g9h1i2e3r4a5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "dashboard_preferences",
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("layout", postgresql.JSONB(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("dashboard_preferences")
