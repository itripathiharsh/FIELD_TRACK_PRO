"""Agent -> company binding that pre-3.5 servers cannot overwrite (release 3.5).

Revision ID: gC1b2o3u4n5d
Revises: gB1s2a3l4e5s
Create Date: 2026-12-10 03:00:00.000000

sync_agents.tally_company_guid is "the company the agent last reported"; the 3.4 server overwrites it on every
heartbeat with whatever company is open in Tally. On 9 Dec 2026 the SGRG Services agent therefore showed
SGRG Technologies (status WRONG_COMPANY: the agent itself refused to sync it). Using that column as the 3.5 binding
would lock the Services agent out (409 COMPANY_MISMATCH) - and the 3.4 server keeps running for a minute or more
between "migrate" and "switch" during the deploy, so it could rewrite it even after a correct migration.

New column sync_agents.bound_company_guid, written only by 3.5 code:
  * an agent whose reported company is a registered company -> bound to it;
  * an agent that reported an UNREGISTERED company (no Tally data of it exists - the migration before this one
    refuses data of two companies) -> bound to the primary company, the only company it ever synced;
  * an agent that never reported a company stays unbound (binds on its first healthy heartbeat / first batch).
Downgrade drops the column (3.4 never reads it).
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "gC1b2o3u4n5d"
down_revision: Union[str, None] = "gB1s2a3l4e5s"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("sync_agents", sa.Column("bound_company_guid", sa.String(64), nullable=True))
    conn = op.get_bind()
    conn.execute(sa.text("""
        UPDATE sync_agents a SET bound_company_guid = c.guid FROM tally_companies c
        WHERE a.bound_company_guid IS NULL AND a.tally_company_guid = c.guid
    """))
    conn.execute(sa.text("""
        UPDATE sync_agents a SET bound_company_guid = c.guid FROM tally_companies c
        WHERE a.bound_company_guid IS NULL AND c.is_primary
          AND COALESCE(a.tally_company_guid, '') <> ''
    """))
    for r in conn.execute(sa.text(
            "SELECT name, tally_company_guid, bound_company_guid FROM sync_agents ORDER BY is_active DESC, name")):
        print(f"release 3.5 agent binding: {r.name!r} reported={r.tally_company_guid} -> bound={r.bound_company_guid}")


def downgrade() -> None:
    op.drop_column("sync_agents", "bound_company_guid")
