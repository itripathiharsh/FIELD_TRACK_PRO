"""Monthly / weekly goals per field officer (release 3.5).

Revision ID: g8g1o2a3l4s5
Revises: g7t1a2r3g4e5
Create Date: 2026-11-29 10:00:00.000000

Additive only: new table monthly_goals (week 0 = whole month, 1..5 = week of the month), unique per
(month, FOS, week). Downgrade drops it.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "g8g1o2a3l4s5"
down_revision: Union[str, None] = "g7t1a2r3g4e5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "monthly_goals",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("period_year", sa.Integer(), nullable=False),
        sa.Column("period_month", sa.Integer(), nullable=False),
        sa.Column("week", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("employee_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("employees.id", ondelete="RESTRICT"),
                  nullable=False),
        sa.Column("sales_goal", sa.Numeric(14, 2), nullable=False, server_default="0"),
        sa.Column("current_collection_goal", sa.Numeric(14, 2), nullable=False, server_default="0"),
        sa.Column("old_outstanding_collection_goal", sa.Numeric(14, 2), nullable=False, server_default="0"),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("updated_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("period_month BETWEEN 1 AND 12", name="ck_monthly_goals_month"),
        sa.CheckConstraint("week BETWEEN 0 AND 5", name="ck_monthly_goals_week"),
        sa.CheckConstraint("sales_goal >= 0 AND current_collection_goal >= 0 AND old_outstanding_collection_goal >= 0",
                           name="ck_monthly_goals_non_negative"),
    )
    op.create_index("ix_monthly_goals_employee_id", "monthly_goals", ["employee_id"])
    op.create_index("uq_monthly_goals_fos_week", "monthly_goals", ["period_year", "period_month", "employee_id", "week"],
                    unique=True)


def downgrade() -> None:
    op.drop_index("uq_monthly_goals_fos_week", table_name="monthly_goals")
    op.drop_index("ix_monthly_goals_employee_id", table_name="monthly_goals")
    op.drop_table("monthly_goals")
