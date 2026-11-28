"""Tally companies + company isolation (release 3.5, phase 3).

Revision ID: g6c1o2m3p4a5
Revises: g5b1r2a3t4t5
Create Date: 2026-11-28 21:00:00.000000

- new table tally_companies (SGRG Services = primary; SGRG Technologies is registered later by an admin with its
  brand restriction RR and its cut-over date - nothing about it is assumed here).
- nullable, indexed company_guid on invoices, payments, tally_ledger_adjustments, tally_debtor_ledgers,
  tally_open_bills and tally_snapshot_runs.
- seed: the company every registered sync agent already reads (sync_agents.tally_company_guid) is inserted as the
  primary company.
- backfill: a Tally GUID starts with its company's GUID ("19a03e17-...-0000abcd"), so company_guid is set from that
  prefix for every registered company; open bills / snapshot runs take their ledger's / agent's company.
  Only the NEW column is written; no amount, date, brand or identity changes.

Downgrade drops the table and the columns (the backfilled values are derivable again from the GUIDs).
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "g6c1o2m3p4a5"
down_revision: Union[str, None] = "g5b1r2a3t4t5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLES = ("invoices", "payments", "tally_ledger_adjustments", "tally_debtor_ledgers", "tally_open_bills",
          "tally_snapshot_runs")


def upgrade() -> None:
    op.create_table(
        "tally_companies",
        sa.Column("guid", sa.String(64), primary_key=True),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("short_name", sa.String(60), nullable=True),
        sa.Column("is_primary", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default="true"),
        sa.Column("brand_restriction_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("brands.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("cutover_date", sa.Date(), nullable=True),
        sa.Column("note", sa.String(300), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    # At most one primary company.
    op.create_index("uq_tally_companies_one_primary", "tally_companies", ["is_primary"], unique=True,
                    postgresql_where=sa.text("is_primary"))

    for t in TABLES:
        op.add_column(t, sa.Column("company_guid", sa.String(64), nullable=True))
        op.create_index(f"ix_{t}_company_guid", t, ["company_guid"])

    # Seed: the company the registered agents already read (prefer an active agent, then the newest).
    op.execute(sa.text("""
        INSERT INTO tally_companies (guid, name, short_name, is_primary, note)
        SELECT a.tally_company_guid, COALESCE(a.tally_company_name, a.tally_company_guid),
               'SGRG Services', TRUE, 'Seeded from the registered sync agent (release 3.5)'
        FROM sync_agents a
        WHERE a.tally_company_guid IS NOT NULL AND a.tally_company_guid <> ''
        ORDER BY a.is_active DESC, a.last_heartbeat_at DESC NULLS LAST
        LIMIT 1
    """))

    # Backfill company_guid from the GUID prefix (exact "<company guid>-" prefix only).
    op.execute(sa.text("""
        UPDATE invoices i SET company_guid = c.guid FROM tally_companies c
        WHERE i.company_guid IS NULL
          AND COALESCE(i.tally_voucher_guid, split_part(i.source_reference, '::', 1)) LIKE c.guid || '-%'
    """))
    op.execute(sa.text("""
        UPDATE payments p SET company_guid = c.guid FROM tally_companies c
        WHERE p.company_guid IS NULL
          AND COALESCE(p.tally_voucher_guid, split_part(p.source_reference, '::', 1)) LIKE c.guid || '-%'
    """))
    op.execute(sa.text("""
        UPDATE tally_ledger_adjustments a SET company_guid = c.guid FROM tally_companies c
        WHERE a.company_guid IS NULL AND a.tally_voucher_guid LIKE c.guid || '-%'
    """))
    op.execute(sa.text("""
        UPDATE tally_debtor_ledgers l SET company_guid = c.guid FROM tally_companies c
        WHERE l.company_guid IS NULL AND l.tally_guid LIKE c.guid || '-%'
    """))
    op.execute(sa.text("""
        UPDATE tally_open_bills b SET company_guid = l.company_guid FROM tally_debtor_ledgers l
        WHERE b.company_guid IS NULL AND b.tally_debtor_ledger_id = l.id
    """))
    op.execute(sa.text("""
        UPDATE tally_snapshot_runs r SET company_guid = a.tally_company_guid FROM sync_agents a
        WHERE r.company_guid IS NULL AND r.agent_id = a.id
    """))


def downgrade() -> None:
    for t in TABLES:
        op.drop_index(f"ix_{t}_company_guid", table_name=t)
        op.drop_column(t, "company_guid")
    op.drop_index("uq_tally_companies_one_primary", table_name="tally_companies")
    op.drop_table("tally_companies")
