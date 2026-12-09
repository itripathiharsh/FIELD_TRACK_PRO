"""Tally companies + company isolation (release 3.5, phase 3).

Revision ID: g6c1o2m3p4a5
Revises: g5b1r2a3t4t5
Create Date: 2026-11-28 21:00:00.000000

- new table tally_companies (SGRG Services = primary; SGRG Technologies is registered later by an admin with its
  brand restriction RR and its cut-over date - nothing about it is assumed here).
- nullable, indexed company_guid on invoices, payments, tally_ledger_adjustments, tally_debtor_ledgers,
  tally_open_bills and tally_snapshot_runs.
- seed: the primary company is taken from the EXISTING TALLY DATA - the company GUID every synced Tally row starts
  with - never from sync_agents.tally_company_guid, which pre-3.5 servers overwrite with whatever company is open in
  Tally on every heartbeat (on 9 Dec 2026 it showed SGRG Technologies while every row was SGRG Services). Only a
  database without any Tally data falls back to the agent's company (nothing to protect there).
- safety: refuses (the whole upgrade rolls back) if the Tally rows belong to more than one company, if the seeded
  company differs from TALLY_PRIMARY_COMPANY_GUID when that is set, or if any Tally row is left without a company.
- backfill: a Tally GUID starts with its company's GUID ("19a03e17-...-0000abcd"), so company_guid is set from that
  prefix for every registered company; open bills / snapshot runs take their ledger's / agent's company.
  Only the NEW column is written; no amount, date, brand or identity changes.

Downgrade drops the table and the columns (the backfilled values are derivable again from the GUIDs).
"""
import os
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


GUID_PREFIX_RX = r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}-"
TALLY_GUID_ROWS = """
    SELECT COALESCE(tally_voucher_guid, split_part(source_reference, '::', 1)) AS g FROM invoices
     WHERE source::text LIKE 'TALLY%'
    UNION ALL
    SELECT COALESCE(tally_voucher_guid, split_part(source_reference, '::', 1)) FROM payments
     WHERE source::text LIKE 'TALLY%'
    UNION ALL SELECT tally_guid FROM tally_debtor_ledgers
    UNION ALL SELECT tally_voucher_guid FROM tally_ledger_adjustments
"""


def _fail(msg: str) -> None:
    raise RuntimeError("Release 3.5 company seeding refused - NOTHING was migrated (the upgrade rolls back): " + msg)


def _seed_primary(conn):
    """Inserts the primary company and returns its GUID (None = a database without Tally data and without agents)."""
    expected = (os.environ.get("TALLY_PRIMARY_COMPANY_GUID") or "").strip() or None
    rows = conn.execute(sa.text(
        f"SELECT left(g, 36) AS guid, count(*) AS n FROM ({TALLY_GUID_ROWS}) x WHERE g IS NOT NULL "
        f"GROUP BY 1 ORDER BY 2 DESC")).all()
    malformed = conn.execute(sa.text(
        f"SELECT count(*) FROM ({TALLY_GUID_ROWS}) x WHERE g IS NULL OR g !~* :rx"), {"rx": GUID_PREFIX_RX}).scalar()
    if rows:
        if malformed:
            _fail(f"{malformed} Tally row(s) have no '<company guid>-' prefix; inspect them first.")
        if len(rows) > 1:
            _fail("the existing Tally rows belong to more than one company "
                  + ", ".join(f"{r.guid} ({r.n} rows)" for r in rows) + ". Register the companies by hand.")
        guid = rows[0].guid
        name = conn.execute(sa.text(
            "SELECT tally_company_name FROM sync_agents WHERE tally_company_guid = :g "
            "AND COALESCE(tally_company_name, '') <> '' "
            "ORDER BY is_active DESC, last_heartbeat_at DESC NULLS LAST LIMIT 1"), {"g": guid}).scalar()
        note = f"Seeded from the existing Tally data ({rows[0].n} rows, release 3.5)"
    else:
        row = conn.execute(sa.text(
            "SELECT tally_company_guid, tally_company_name FROM sync_agents "
            "WHERE COALESCE(tally_company_guid, '') <> '' "
            "ORDER BY is_active DESC, last_heartbeat_at DESC NULLS LAST LIMIT 1")).first()
        if row is None:
            if expected:
                _fail(f"TALLY_PRIMARY_COMPANY_GUID={expected} is set but there is no Tally data and no agent.")
            print("release 3.5 company seed: no Tally data and no agent - no company registered")
            return None
        guid, name = row.tally_company_guid.strip(), row.tally_company_name
        note = "Seeded from the registered sync agent - the database held no Tally data (release 3.5)"
    if expected and guid != expected:
        _fail(f"the data belongs to company {guid}, but TALLY_PRIMARY_COMPANY_GUID={expected}.")
    conn.execute(sa.text(
        "INSERT INTO tally_companies (guid, name, short_name, is_primary, note) "
        "VALUES (:g, :n, 'SGRG Services', TRUE, :note)"), {"g": guid, "n": (name or guid)[:255], "note": note})
    print(f"release 3.5 company seed: primary company {guid} ({name or 'name unknown'}) - {note}")
    return guid


def _check_all_tagged(conn, primary: str) -> None:
    left = {}
    for table, cond in (("invoices", "source::text LIKE 'TALLY%'"), ("payments", "source::text LIKE 'TALLY%'"),
                        ("tally_debtor_ledgers", "TRUE"), ("tally_ledger_adjustments", "TRUE"),
                        ("tally_open_bills", "TRUE"), ("tally_snapshot_runs", "TRUE")):
        n = conn.execute(sa.text(f"SELECT count(*) FROM {table} WHERE company_guid IS NULL AND {cond}")).scalar()
        if n:
            left[table] = n
    if left:
        _fail(f"Tally rows left without a company after the backfill: {left}.")
    other = conn.execute(sa.text(
        "SELECT count(*) FROM invoices WHERE company_guid IS NOT NULL AND company_guid <> :g"), {"g": primary}).scalar()
    if other:
        _fail(f"{other} invoice(s) tagged with another company than {primary}.")
    print(f"release 3.5 company backfill: every Tally row belongs to {primary}")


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

    primary = _seed_primary(op.get_bind())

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
    if primary:
        # Every pre-3.5 snapshot run belongs to the one company all pre-3.5 Tally data belongs to (checked above);
        # the agent's reported company is NOT used (it can name a company that was merely open in Tally).
        op.execute(sa.text("UPDATE tally_snapshot_runs SET company_guid = :g WHERE company_guid IS NULL")
                   .bindparams(g=primary))
        _check_all_tagged(op.get_bind(), primary)


def downgrade() -> None:
    for t in TABLES:
        op.drop_index(f"ix_{t}_company_guid", table_name=t)
        op.drop_column(t, "company_guid")
    op.drop_index("uq_tally_companies_one_primary", table_name="tally_companies")
    op.drop_table("tally_companies")
