"""worker design alignment — additive fields

Revision ID: 0002
Revises: 0001
Create Date: 2026-07-08

Additive-only (safe on the live DB): per-config scheduling + provenance +
detection-method columns, and table owner_email for alert routing. No data
migration, no reshape.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: Union[str, None] = "0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "anomaly_configs",
        sa.Column("next_run_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "ix_anomaly_configs_next_run_at", "anomaly_configs", ["next_run_at"]
    )
    op.add_column(
        "anomaly_configs",
        sa.Column("detection_method", sa.Text(), nullable=False,
                  server_default="metadata"),
    )
    op.add_column(
        "anomaly_configs",
        sa.Column("config_source", sa.Text(), nullable=False, server_default="auto"),
    )
    op.add_column(
        "monitored_tables", sa.Column("owner_email", sa.Text(), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("monitored_tables", "owner_email")
    op.drop_column("anomaly_configs", "config_source")
    op.drop_column("anomaly_configs", "detection_method")
    op.drop_index("ix_anomaly_configs_next_run_at", table_name="anomaly_configs")
    op.drop_column("anomaly_configs", "next_run_at")
