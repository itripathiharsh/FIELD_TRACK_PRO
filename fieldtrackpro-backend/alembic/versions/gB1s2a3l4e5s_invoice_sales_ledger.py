"""Invoice sales ledger (release 3.5): the brand Tally states on the sale itself.

Revision ID: gB1s2a3l4e5s
Revises: gA1d2a3s4h5b
Create Date: 2026-12-05 10:00:00.000000

Additive only, no existing row changes:
- invoices.tally_sales_ledger: the names of the voucher's non-party, non-bank ledger lines ("Sales VU",
  "USHA SALES", "Output CGST 9%" ...). The accountant books every sale to a brand sales ledger, so this is where Tally
  states the brand when the customer's group is a person's name. NULL = the voucher was stored before this column
  existed (FieldTrack asks the agent to re-send it through reconciliation); '' = processed, no such line.

Downgrade drops the column.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "gB1s2a3l4e5s"
down_revision: Union[str, None] = "gA1d2a3s4h5b"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("invoices", sa.Column("tally_sales_ledger", sa.String(500), nullable=True))


def downgrade() -> None:
    op.drop_column("invoices", "tally_sales_ledger")
