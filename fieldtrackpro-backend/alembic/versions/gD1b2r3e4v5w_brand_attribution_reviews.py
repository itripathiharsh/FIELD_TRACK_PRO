"""Brand changes that wait for an admin's confirmation (release 3.5).

Revision ID: gD1b2r3e4v5w
Revises: gC1b2o3u4n5d
Create Date: 2026-12-10 19:00:00.000000

A brand change that would REPLACE a brand a record already carries, decided only from the customer's ledger / group /
name (e.g. invoice SGRG/26-27/1328: VU -> Zebronics from the ledger "Harshit Enterprises (ZBR)"), is no longer applied
by the re-attribution run or the Tally sync. It is stored here and an Admin / Super Admin confirms or rejects it in
Settings > Brands; the decision (who, when, note) stays on the row. New table only; no existing row is changed.
Downgrade drops the table (3.4 never reads it).
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "gD1b2r3e4v5w"
down_revision: Union[str, None] = "gC1b2o3u4n5d"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "brand_attribution_reviews",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("row_kind", sa.String(24), nullable=False),
        sa.Column("record_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("current_brand", sa.String(100), nullable=True),
        sa.Column("proposed_brand", sa.String(100), nullable=False),
        sa.Column("rule", sa.String(40), nullable=False),
        sa.Column("amount", sa.Numeric(14, 2), nullable=True),
        sa.Column("origin", sa.String(16), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="PENDING"),
        sa.Column("decision_note", sa.String(500), nullable=True),
        sa.Column("decided_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"),
                  nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("audit_run_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_brand_attribution_reviews_record_id", "brand_attribution_reviews", ["record_id"])
    op.create_index("uq_brand_review_pending", "brand_attribution_reviews", ["row_kind", "record_id"], unique=True,
                    postgresql_where=sa.text("status = 'PENDING'"))


def downgrade() -> None:
    op.drop_index("uq_brand_review_pending", table_name="brand_attribution_reviews")
    op.drop_index("ix_brand_attribution_reviews_record_id", table_name="brand_attribution_reviews")
    op.drop_table("brand_attribution_reviews")
