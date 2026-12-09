"""
READ-ONLY pre-migration inspector: which Alembic revision is this database on, and what would `alembic upgrade head` do?

Run it against a database BEFORE migrating it (production included). It never writes: the whole session is a
READ ONLY transaction, it issues SELECTs only, and it refuses to run if the connection is not read-only.

    # URL comes from the environment (never from the command line, never printed):
    CHECK_DATABASE_URL='<sqlalchemy/psycopg2 url of the database to inspect>'  python scripts/preflight_db_revision.py
    # (falls back to MIGRATION_DATABASE_URL, then DATABASE_URL, from the app settings / .env)

It reports:
  * the revision(s) stored in `alembic_version` and whether this repository knows them;
  * the pending migrations, in order, up to the repository head;
  * whether the demo-data purge migration `k4l5m6n7o8p9` has ALREADY run (applied) or is still PENDING, and if pending,
    a preview (row counts only) of what its predicates match in this database;
  * a schema fingerprint (milestone tables present/absent) to catch a stamped-but-not-really-migrated database;
  * row counts of the key business tables (so you know what is at stake).
Exit codes: 0 = ok / informational, 1 = problem found (unknown revision, schema mismatch, pending purge that matches rows),
2 = could not inspect.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

PURGE_REVISION = "k4l5m6n7o8p9"

#: revision -> a table (or table.column) that exists once that revision has been applied. Used only as a cross-check.
MILESTONES: list[tuple[str, str]] = [
    ("z5a6b7c8d9e0", "tally_audit_logs"),
    ("a6b7c8d9e0f1", "requirement_items"),
    ("b7c8d9e0f1a2", "payment_invoice_allocations"),
    ("e0f1a2b3c4d5", "refresh_tokens.rotated_at"),
    ("f1a2b3c4d5e6", "customer_prospects"),
    ("a7b8c9d0e1f2", "outlet_proofs"),
    ("b9c0d1e2f3a4", "security_audit_logs"),
    ("d1e2f3a4b5c6", "payments.tally_receipt_payment_id"),
    ("e2f3a4b5c6d7", "customers.tally_guid"),
    ("i2c3d4e5f6a7", "payments.tally_bill_allocations"),
    ("r3c0n1d2x3y4", "tally_voucher_index"),
    ("s1c0p3d1st5r", "tally_scope_groups"),
]

KEY_TABLES = ["users", "employees", "customers", "invoices", "payments", "visits", "territories", "areas"]


def load_chain():
    """(ordered list of revisions oldest->head, {rev: down_revision}) from alembic/versions, no DB needed."""
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    backend = Path(__file__).resolve().parent.parent
    cfg = Config(str(backend / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend / "alembic"))
    script = ScriptDirectory.from_config(cfg)
    heads = script.get_heads()
    if len(heads) != 1:
        raise SystemExit(f"repository has {len(heads)} Alembic heads {heads}; resolve before migrating")
    order = [r.revision for r in script.walk_revisions(base="base", head=heads[0])][::-1]
    return order, {r: script.get_revision(r).down_revision for r in order}


def pending_after(order: list[str], current: str | None) -> list[str]:
    if current is None:
        return list(order)
    if current not in order:
        raise ValueError(current)
    return order[order.index(current) + 1:]


def classify_purge(order: list[str], current: str | None) -> str:
    """'applied' if the purge revision is at or below `current`, else 'pending' ('n/a' if the repo lacks it)."""
    if PURGE_REVISION not in order:
        return "n/a"
    if current is None or current not in order:
        return "pending"
    return "applied" if order.index(current) >= order.index(PURGE_REVISION) else "pending"


def _masked(url: str) -> str:
    """host:port/db (user ...) with the password never shown. Plain string handling, not urlparse: a password containing
    '#', '?' or '/' would make urlparse mis-split (or raise) and must not be able to crash - or leak through - this report."""
    tail = url.split("://", 1)[-1]
    user = tail.split(":", 1)[0] if "@" in tail else "?"
    hostdb = tail.rsplit("@", 1)[-1].split("?", 1)[0]
    host, _, db = hostdb.partition("/")
    return f"{host if ':' in host else host + ':5432'}/{db} (user {user})"


COMPANY_ROWS = """
    SELECT COALESCE(tally_voucher_guid, split_part(source_reference, '::', 1)) AS g FROM invoices WHERE source::text LIKE 'TALLY%'
    UNION ALL SELECT COALESCE(tally_voucher_guid, split_part(source_reference, '::', 1)) FROM payments WHERE source::text LIKE 'TALLY%'
    UNION ALL SELECT tally_guid FROM tally_debtor_ledgers
    UNION ALL SELECT tally_voucher_guid FROM tally_ledger_adjustments
"""
GUID_PREFIX_RX = r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}-"
TAGGED_TABLES = (("invoices", "source::text LIKE 'TALLY%'"), ("payments", "source::text LIKE 'TALLY%'"),
                 ("tally_debtor_ledgers", "TRUE"), ("tally_ledger_adjustments", "TRUE"), ("tally_open_bills", "TRUE"))


def company_check(conn, text, has_table, has_column) -> int:
    """Release 3.5: which Tally company the data belongs to, and what each agent reports / is bound to. Read-only.
    Returns the number of problems (the deploy stops on any). Runs before AND after the migration."""
    problems = 0
    expected = (os.environ.get("TALLY_PRIMARY_COMPANY_GUID") or "").strip() or None
    if not all(has_table(t) for t in ("invoices", "payments", "tally_debtor_ledgers", "tally_ledger_adjustments",
                                      "sync_agents")):
        print("\nTally companies: (Tally tables absent - skipped)")
        return 0
    print("\nTally companies (release 3.5):")
    rows = conn.execute(text(f"SELECT left(g, 36) AS guid, count(*) AS n FROM ({COMPANY_ROWS}) x "
                             f"WHERE g IS NOT NULL GROUP BY 1 ORDER BY 2 DESC")).all()
    bad = conn.execute(text(f"SELECT count(*) FROM ({COMPANY_ROWS}) x WHERE g IS NULL OR g !~* :rx"),
                       {"rx": GUID_PREFIX_RX}).scalar()
    for r in rows:
        print(f"   data company {r.guid}: {r.n} Tally rows")
    data_company = rows[0].guid if len(rows) == 1 else None
    if bad:
        print(f"   PROBLEM: {bad} Tally row(s) without a '<company guid>-' prefix")
        problems += 1
    if len(rows) > 1:
        print("   PROBLEM: Tally rows of more than one company - the 3.5 migration refuses to seed")
        problems += 1
    if expected:
        ok = (not rows) or data_company == expected
        print(f"   TALLY_PRIMARY_COMPANY_GUID={expected}: {'matches the data' if ok else 'DOES NOT MATCH the data'}")
        problems += 0 if ok else 1
    elif rows:
        print("   note: set TALLY_PRIMARY_COMPANY_GUID=<data company> so the migration verifies it too")
    bound_col = has_column("sync_agents", "bound_company_guid")
    cols = ("name, is_active, tally_status, tally_company_guid, tally_company_name, "
            + ("bound_company_guid" if bound_col else "NULL AS bound_company_guid"))
    registered = set()
    if has_table("tally_companies"):
        registered = {r[0] for r in conn.execute(text("SELECT guid FROM tally_companies"))}
    for a in conn.execute(text(f"SELECT {cols} FROM sync_agents ORDER BY is_active DESC, last_heartbeat_at DESC NULLS LAST")):
        note = ""
        if not bound_col and data_company and a.tally_company_guid and a.tally_company_guid != data_company:
            note = f"  <- reports another company than the data; release 3.5 binds it to {data_company}"
        print(f"   agent {a.name[:40]!r} active={a.is_active} status={a.tally_status} "
              f"reported={a.tally_company_guid} ({a.tally_company_name}) bound={a.bound_company_guid}{note}")
        if bound_col and a.is_active and a.bound_company_guid and a.bound_company_guid not in registered:
            print("      PROBLEM: bound to a company that is not registered")
            problems += 1
    if has_table("tally_companies"):
        comps = conn.execute(text("SELECT guid, name, is_primary FROM tally_companies ORDER BY is_primary DESC, name")).all()
        for c in comps:
            print(f"   registered {c.guid} {c.name!r} primary={c.is_primary}")
        primary = next((c.guid for c in comps if c.is_primary), None)
        if data_company and primary != data_company:
            print(f"   PROBLEM: primary company {primary} is not the data company {data_company}")
            problems += 1
        if has_column("invoices", "company_guid"):
            untagged = 0
            for t, cond in TAGGED_TABLES:
                n = conn.execute(text(f"SELECT count(*) FROM {t} WHERE company_guid IS NULL AND {cond}")).scalar()
                if n:
                    print(f"   PROBLEM: {t}: {n} Tally rows without a company")
                    untagged += 1
            problems += untagged
            if not untagged:
                print("   every Tally row has its company")
    return problems


def main() -> int:
    from sqlalchemy import create_engine, text
    from sqlalchemy.exc import SQLAlchemyError

    raw = os.environ.get("CHECK_DATABASE_URL")
    if not raw:
        from app.config import settings

        raw = settings.migration_database_url or settings.database_url
    url = raw.replace("postgresql+asyncpg://", "postgresql://")

    order, _ = load_chain()
    head = order[-1]
    print(f"Repository: {len(order)} migrations, head = {head}")
    print(f"Database  : {_masked(url)}")

    try:
        engine = create_engine(url, connect_args={"connect_timeout": 10, "options": "-c default_transaction_read_only=on -c statement_timeout=30000"})
        conn = engine.connect()
    except SQLAlchemyError as exc:
        print(f"CANNOT CONNECT: {type(exc).__name__}")
        return 2

    problems = 0
    with conn:
        conn.execute(text("SET TRANSACTION READ ONLY"))
        if conn.execute(text("SHOW transaction_read_only")).scalar() != "on":
            print("REFUSING: session is not read-only")
            return 2

        def has_table(name: str) -> bool:
            return bool(conn.execute(text("SELECT to_regclass(:t) IS NOT NULL"), {"t": f"public.{name}"}).scalar())

        def has_column(table: str, col: str) -> bool:
            return bool(conn.execute(text("SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name=:t AND column_name=:c"),
                                     {"t": table, "c": col}).first())

        if not has_table("alembic_version"):
            print("alembic_version: MISSING - this database has never been migrated by Alembic (empty or hand-built).")
            tables = conn.execute(text(
                "SELECT count(*) FROM information_schema.tables WHERE table_schema='public' AND table_type='BASE TABLE' "
                "AND table_name NOT IN ('spatial_ref_sys')")).scalar()   # spatial_ref_sys belongs to the PostGIS extension
            print(f"public tables present: {tables}")
            current = None
            if tables:
                print("PROBLEM: tables exist but no alembic_version - do NOT run `alembic upgrade head` blindly.")
                problems += 1
        else:
            versions = [r[0] for r in conn.execute(text("SELECT version_num FROM alembic_version"))]
            print(f"alembic_version: {versions}")
            if len(versions) != 1:
                print("PROBLEM: expected exactly one stored revision")
                problems += 1
            current = versions[0] if versions else None
            if current and current not in order:
                print(f"PROBLEM: revision {current} is not in this repository - the database is ahead of / unrelated to this code.")
                print("         Do NOT migrate. Deploy the code that contains that revision, or investigate.")
                return 1

        pend = pending_after(order, current)
        print(f"\nStored revision : {current or '(none)'}")
        print(f"Pending to head : {len(pend)}" + ("" if not pend else "  ->  " + " -> ".join(pend)))
        purge = classify_purge(order, current)
        print(f"Demo-data purge ({PURGE_REVISION}): {purge.upper()}")

        # schema fingerprint cross-check
        print("\nSchema fingerprint (revision claims vs. what actually exists):")
        for rev, what in MILESTONES:
            if rev not in order:
                continue
            exists = has_column(*what.split(".")) if "." in what else has_table(what)
            should = current is not None and current in order and order.index(current) >= order.index(rev)
            flag = "ok" if exists == should else "MISMATCH"
            if flag == "MISMATCH":
                problems += 1
            print(f"   {rev}  {what:34s} exists={exists!s:5s} expected={should!s:5s} {flag}")

        # row counts
        print("\nRow counts (what is at stake):")
        for t in KEY_TABLES:
            if has_table(t):
                print(f"   {t:14s} {conn.execute(text(f'SELECT count(*) FROM {t}')).scalar()}")

        # preview of the purge, only when it has NOT run yet
        if purge == "pending":
            print("\nPREVIEW of what the pending purge migration would delete here (counts only; nothing is deleted):")
            probes = {
                "payments with demo id (77777777-*)": "SELECT count(*) FROM payments WHERE id::text LIKE '77777777-%'",
                "invoices with demo id (66666666-*)": "SELECT count(*) FROM invoices WHERE id::text LIKE '66666666-%'",
                "visits with demo id (44444444-*)": "SELECT count(*) FROM visits WHERE id::text LIKE '44444444-%'",
                "customers with demo id (33333333-*)": "SELECT count(*) FROM customers WHERE id::text LIKE '33333333-%'",
                "employees whose code is NOT between 11001 and 11030": "SELECT count(*) FROM employees WHERE employee_code NOT BETWEEN '11001' AND '11030'",
                "users: non-sgrgservices, non-admin, no employee profile": (
                    "SELECT count(*) FROM users WHERE email NOT LIKE '%@sgrgservices.com' AND email != 'admin@fieldtrack.test' "
                    "AND role::text != 'ADMIN' AND id NOT IN (SELECT user_id FROM employees WHERE user_id IS NOT NULL)"),
                "territories (demo ids / names)": "SELECT count(*) FROM territories WHERE id::text LIKE '11111111-%'",
            }
            matched = 0
            for label, sql in probes.items():
                table = sql.split("FROM ")[1].split()[0]
                if not has_table(table):
                    print(f"   {label:62s} (table absent)")
                    continue
                n = conn.execute(text(sql)).scalar()
                matched += int(n or 0)
                print(f"   {label:62s} {n}")
            if matched:
                print("\n   >>> The purge WOULD delete rows here. If any are real data, do not run it: stamp past it deliberately or fix the data first.")
                problems += 1
            else:
                print("\n   (matches nothing - safe to run on this database)")

        problems += company_check(conn, text, has_table, has_column)

    print("\nRESULT:", "OK to proceed (review the lists above)" if not problems else f"{problems} problem(s) - resolve before migrating")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
