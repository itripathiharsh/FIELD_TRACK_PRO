"""Target planning hierarchy: company and Team Leader targets (release 3.5).

Revision ID: g9h1i2e3r4a5
Revises: g8g1o2a3l4s5
Create Date: 2026-11-29 14:00:00.000000

Additive only: company_targets (one per month) and team_leader_targets (one per month and Team Leader).
Downgrade drops both.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "g9h1i2e3r4a5"
down_revision: Union[str, None] = "g8g1o2a3l4s5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _amounts() -> list:
    return [
        sa.Column("sales_target", sa.Numeric(14, 2), nullable=False, server_default="0"),
        sa.Column("current_collection_target", sa.Numeric(14, 2), nullable=False, server_default="0"),
        sa.Column("old_outstanding_collection_target", sa.Numeric(14, 2), nullable=False, server_default="0"),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("updated_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    ]


def upgrade() -> None:
    op.create_table(
        "company_targets",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("period_year", sa.Integer(), nullable=False),
        sa.Column("period_month", sa.Integer(), nullable=False),
        *_amounts(),
        sa.CheckConstraint("period_month BETWEEN 1 AND 12", name="ck_company_targets_month"),
        sa.CheckConstraint("sales_target >= 0 AND current_collection_target >= 0 AND old_outstanding_collection_target >= 0",
                           name="ck_company_targets_non_negative"),
    )
    op.create_index("uq_company_targets_month", "company_targets", ["period_year", "period_month"], unique=True)
    op.create_table(
        "team_leader_targets",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("period_year", sa.Integer(), nullable=False),
        sa.Column("period_month", sa.Integer(), nullable=False),
        sa.Column("team_leader_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("employees.id", ondelete="RESTRICT"),
                  nullable=False),
        *_amounts(),
        sa.CheckConstraint("period_month BETWEEN 1 AND 12", name="ck_team_leader_targets_month"),
        sa.CheckConstraint("sales_target >= 0 AND current_collection_target >= 0 AND old_outstanding_collection_target >= 0",
                           name="ck_team_leader_targets_non_negative"),
    )
    op.create_index("ix_team_leader_targets_team_leader_id", "team_leader_targets", ["team_leader_id"])
    op.create_index("uq_team_leader_targets_month", "team_leader_targets", ["period_year", "period_month", "team_leader_id"],
                    unique=True)


def downgrade() -> None:
    op.drop_index("uq_team_leader_targets_month", table_name="team_leader_targets")
    op.drop_index("ix_team_leader_targets_team_leader_id", table_name="team_leader_targets")
    op.drop_table("team_leader_targets")
    op.drop_index("uq_company_targets_month", table_name="company_targets")
    op.drop_table("company_targets")
