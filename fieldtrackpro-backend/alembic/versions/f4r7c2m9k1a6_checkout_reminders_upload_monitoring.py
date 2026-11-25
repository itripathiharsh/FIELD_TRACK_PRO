"""Checkout reminders, checkout GPS audit, late outlet-photo uploads and system monitoring (release 3.4).

Revision ID: f4r7c2m9k1a6
Revises: e1k3m7p9q2a5
Create Date: 2026-11-25 20:00:00.000000

Additive only. No existing row is changed.
- visits: 4 nullable columns describing the check-out GPS (distance, accuracy, GPS status, source).
- geo_verification_logs: device_location and distance_from_customer_m become NULLABLE, so a check-out made
  without any GPS fix can still be audited (existing rows all have values; relaxing NOT NULL changes no data).
- outlet_proofs: upload_delay_s (seconds between capture and receipt) for photos uploaded late by the retry queue.
- new table visit_presence_confirmations (the employee's YES/NO answers to "Are you still at the outlet?").
- new table system_alerts (deduplicated monitoring incidents).
- notification_type_enum gains SYSTEM_ALERT.

Downgrade drops the new tables/columns. It does NOT restore NOT NULL on geo_verification_logs if rows without a
location exist (that would fail), and enum values cannot be removed in PostgreSQL (SYSTEM_ALERT stays, unused).
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "f4r7c2m9k1a6"
down_revision: Union[str, None] = "e1k3m7p9q2a5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # ALTER TYPE ... ADD VALUE must commit before it can be used.
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE notification_type_enum ADD VALUE IF NOT EXISTS 'SYSTEM_ALERT'")

    op.add_column("visits", sa.Column("check_out_distance_m", sa.Numeric(10, 2), nullable=True))
    op.add_column("visits", sa.Column("check_out_accuracy_m", sa.Numeric(8, 2), nullable=True))
    op.add_column("visits", sa.Column("check_out_gps_status", sa.String(24), nullable=True))
    op.add_column("visits", sa.Column("check_out_source", sa.String(24), nullable=True))

    op.alter_column("geo_verification_logs", "device_location", nullable=True)
    op.alter_column("geo_verification_logs", "distance_from_customer_m", nullable=True)

    op.add_column("outlet_proofs", sa.Column("upload_delay_s", sa.Integer(), nullable=True))

    op.create_table(
        "visit_presence_confirmations",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("visit_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("visits.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("response", sa.String(8), nullable=False),
        sa.Column("source", sa.String(16), nullable=True),
        sa.Column("reminder_seq", sa.Integer(), nullable=True),
        sa.Column("prompted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("responded_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("visit_status_at_receipt", sa.String(16), nullable=True),
        sa.Column("latitude", sa.Float(), nullable=True),
        sa.Column("longitude", sa.Float(), nullable=True),
        sa.Column("accuracy_m", sa.Float(), nullable=True),
        sa.Column("distance_from_outlet_m", sa.Float(), nullable=True),
        sa.Column("idempotency_key", sa.String(100), nullable=False),
        sa.UniqueConstraint("visit_id", "idempotency_key", name="uq_presence_visit_idem"),
    )
    op.create_index("ix_presence_visit_id", "visit_presence_confirmations", ["visit_id"])

    op.create_table(
        "system_alerts",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("alert_key", sa.String(120), nullable=False),
        sa.Column("category", sa.String(40), nullable=False),
        sa.Column("severity", sa.String(10), nullable=False),
        sa.Column("status", sa.String(12), nullable=False, server_default="OPEN"),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("action", sa.Text(), nullable=True),
        sa.Column("details", postgresql.JSONB(), nullable=True),
        sa.Column("occurrences", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("acknowledged_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("acknowledged_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("notified_severity", sa.String(10), nullable=True),
    )
    op.create_index("ix_system_alerts_status", "system_alerts", ["status"])
    # At most ONE unresolved incident per alert key: the dedup guarantee, enforced by the database.
    op.create_index(
        "uq_system_alerts_open_key",
        "system_alerts",
        ["alert_key"],
        unique=True,
        postgresql_where=sa.text("status <> 'RESOLVED'"),
    )


def downgrade() -> None:
    op.drop_index("uq_system_alerts_open_key", table_name="system_alerts")
    op.drop_index("ix_system_alerts_status", table_name="system_alerts")
    op.drop_table("system_alerts")
    op.drop_index("ix_presence_visit_id", table_name="visit_presence_confirmations")
    op.drop_table("visit_presence_confirmations")
    op.drop_column("outlet_proofs", "upload_delay_s")
    op.drop_column("visits", "check_out_source")
    op.drop_column("visits", "check_out_gps_status")
    op.drop_column("visits", "check_out_accuracy_m")
    op.drop_column("visits", "check_out_distance_m")
