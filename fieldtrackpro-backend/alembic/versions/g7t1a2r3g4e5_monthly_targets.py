"""Monthly targets + Team Leaders (release 3.5, phases 5-6).

Revision ID: g7t1a2r3g4e5
Revises: g6c1o2m3p4a5
Create Date: 2026-11-28 22:00:00.000000

Additive only, no existing row changes:
- employees.is_team_leader (default false) and employees.reports_to_employee_id (nullable, self FK): a Team Leader
  is an EMPLOYEE authorised by an admin to plan targets for the FOS reporting to them (no new application role;
  SUPER_ADMIN / ADMIN / EMPLOYEE / ACCOUNTANT stay as they are).
- monthly_targets: party / outlet-wise sales, current-collection and old-outstanding-collection targets per month,
  owned by one FOS. Unique per (month, outlet) - or (month, outlet, brand) for brand-wise targets - so an outlet's
  target is never counted twice.
- monthly_target_audit: every create / update / delete (before / after).

Downgrade drops the two tables and the two columns.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "g7t1a2r3g4e5"
down_revision: Union[str, None] = "g6c1o2m3p4a5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("employees", sa.Column("is_team_leader", sa.Boolean(), nullable=False, server_default="false"))
    op.add_column("employees", sa.Column("reports_to_employee_id", postgresql.UUID(as_uuid=True),
                                         sa.ForeignKey("employees.id", ondelete="SET NULL"), nullable=True))
    op.create_index("ix_employees_reports_to_employee_id", "employees", ["reports_to_employee_id"])

    op.create_table(
        "monthly_targets",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("period_year", sa.Integer(), nullable=False),
        sa.Column("period_month", sa.Integer(), nullable=False),
        sa.Column("employee_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("employees.id", ondelete="RESTRICT"),
                  nullable=False),
        sa.Column("customer_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("customers.id", ondelete="RESTRICT"),
                  nullable=False),
        sa.Column("brand_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("brands.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("sales_target", sa.Numeric(14, 2), nullable=False, server_default="0"),
        sa.Column("current_collection_target", sa.Numeric(14, 2), nullable=False, server_default="0"),
        sa.Column("old_outstanding_collection_target", sa.Numeric(14, 2), nullable=False, server_default="0"),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("updated_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("period_month BETWEEN 1 AND 12", name="ck_monthly_targets_month"),
        sa.CheckConstraint("sales_target >= 0 AND current_collection_target >= 0 AND old_outstanding_collection_target >= 0",
                           name="ck_monthly_targets_non_negative"),
    )
    op.create_index("ix_monthly_targets_period", "monthly_targets", ["period_year", "period_month"])
    op.create_index("ix_monthly_targets_employee_id", "monthly_targets", ["employee_id"])
    op.create_index("ix_monthly_targets_customer_id", "monthly_targets", ["customer_id"])
    op.create_index("uq_monthly_targets_outlet", "monthly_targets", ["period_year", "period_month", "customer_id"],
                    unique=True, postgresql_where=sa.text("brand_id IS NULL"))
    op.create_index("uq_monthly_targets_outlet_brand", "monthly_targets",
                    ["period_year", "period_month", "customer_id", "brand_id"],
                    unique=True, postgresql_where=sa.text("brand_id IS NOT NULL"))

    op.create_table(
        "monthly_target_audit",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("target_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("action", sa.String(20), nullable=False),
        sa.Column("actor_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("before", postgresql.JSONB(), nullable=True),
        sa.Column("after", postgresql.JSONB(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_monthly_target_audit_target_id", "monthly_target_audit", ["target_id"])


def downgrade() -> None:
    op.drop_index("ix_monthly_target_audit_target_id", table_name="monthly_target_audit")
    op.drop_table("monthly_target_audit")
    for ix in ("uq_monthly_targets_outlet_brand", "uq_monthly_targets_outlet", "ix_monthly_targets_customer_id",
               "ix_monthly_targets_employee_id", "ix_monthly_targets_period"):
        op.drop_index(ix, table_name="monthly_targets")
    op.drop_table("monthly_targets")
    op.drop_index("ix_employees_reports_to_employee_id", table_name="employees")
    op.drop_column("employees", "reports_to_employee_id")
    op.drop_column("employees", "is_team_leader")
