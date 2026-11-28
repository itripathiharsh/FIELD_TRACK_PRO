"""Brand attribution rules + re-attribution audit (release 3.5, phase 1).

Revision ID: g5b1r2a3t4t5
Revises: f4r7c2m9k1a6
Create Date: 2026-11-28 20:00:00.000000

Additive only: two new tables, no existing row is changed by this migration.
- tally_brand_rules: VOUCHER_TYPE / LEDGER_GROUP -> brand. Seeded with the two rules Tally itself states:
    "rr sales"     -> RR      (active)
    "singer sales" -> Singer  (active)
  and two Oppo voucher-type rules seeded INACTIVE (6 invoices on Philips/VU/Zebronics ledgers use the "Oppo"
  voucher type; whether those are Oppo sales needs the accountant, so nothing changes until an admin activates them).
  A seed is skipped when the brand does not exist (no brand is created here).
- brand_attribution_audit: one row per brand change made by a re-attribution run (reversible).

Downgrade drops both tables. Brand labels already changed by a re-attribution run are NOT reverted by a downgrade:
revert the runs first (POST /brands/attribution/runs/{run_id}/revert), then downgrade.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "g5b1r2a3t4t5"
down_revision: Union[str, None] = "f4r7c2m9k1a6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

SEEDS = [
    ("VOUCHER_TYPE", "rr sales", "rr", True, "Tally voucher type 'RR Sales'"),
    ("VOUCHER_TYPE", "singer sales", "singer", True, "Tally voucher type 'Singer Sales'"),
    ("VOUCHER_TYPE", "oppo", "oppo", False, "Needs accountant confirmation before activation"),
    ("VOUCHER_TYPE", "oppo unnao", "oppo", False, "Needs accountant confirmation before activation"),
]


def upgrade() -> None:
    op.create_table(
        "tally_brand_rules",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("match_type", sa.String(20), nullable=False),
        sa.Column("pattern", sa.String(150), nullable=False),
        sa.Column("brand_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("brands.id", ondelete="RESTRICT"),
                  nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default="true"),
        sa.Column("note", sa.String(300), nullable=True),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"),
                  nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("match_type IN ('VOUCHER_TYPE','LEDGER_GROUP')", name="ck_tally_brand_rules_type"),
    )
    op.create_index("uq_tally_brand_rules_type_pattern", "tally_brand_rules", ["match_type", "pattern"], unique=True)

    op.create_table(
        "brand_attribution_audit",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("run_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("row_kind", sa.String(24), nullable=False),
        sa.Column("row_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("parent_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("old_brand", sa.String(100), nullable=True),
        sa.Column("new_brand", sa.String(100), nullable=True),
        sa.Column("old_brand_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("new_brand_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("created_row", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("rule", sa.String(40), nullable=False),
        sa.Column("actor_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"),
                  nullable=True),
        sa.Column("reverted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_brand_attribution_audit_run_id", "brand_attribution_audit", ["run_id"])
    op.create_index("ix_brand_attribution_audit_row_id", "brand_attribution_audit", ["row_id"])

    for match_type, pattern, brand_key, active, note in SEEDS:
        op.execute(sa.text(
            "INSERT INTO tally_brand_rules (id, match_type, pattern, brand_id, is_active, note) "
            "SELECT gen_random_uuid(), :t, :p, b.id, :a, :n FROM brands b WHERE b.normalized_name = :k "
            "ON CONFLICT DO NOTHING"
        ).bindparams(t=match_type, p=pattern, k=brand_key, a=active, n=note))


def downgrade() -> None:
    op.drop_index("ix_brand_attribution_audit_row_id", table_name="brand_attribution_audit")
    op.drop_index("ix_brand_attribution_audit_run_id", table_name="brand_attribution_audit")
    op.drop_table("brand_attribution_audit")
    op.drop_index("uq_tally_brand_rules_type_pattern", table_name="tally_brand_rules")
    op.drop_table("tally_brand_rules")
