"""initial schema + TimescaleDB extension & hypertables

Revision ID: 0001
Revises:
Create Date: 2026-07-08

The initial schema is created straight from the ORM metadata (single greenfield
migration — no drift to hand-transcribe), then the extensions are ensured and
the two time-series tables are converted to hypertables.
"""
from typing import Sequence, Union

from alembic import op

from anomaly.core.models import Base

revision: str = "0001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()

    # gen_random_uuid() is core in pg13+, but ensure pgcrypto for older images.
    op.execute("CREATE EXTENSION IF NOT EXISTS pgcrypto")
    op.execute("CREATE EXTENSION IF NOT EXISTS timescaledb")

    # All tables from the ORM models.
    Base.metadata.create_all(bind=bind)

    # Convert time-series tables to hypertables (idempotent via if_not_exists).
    op.execute(
        "SELECT create_hypertable('metric_history', 'observed_at', "
        "if_not_exists => TRUE, migrate_data => TRUE)"
    )
    op.execute(
        "SELECT create_hypertable('anomaly_results', 'detected_at', "
        "if_not_exists => TRUE, migrate_data => TRUE)"
    )


def downgrade() -> None:
    Base.metadata.drop_all(bind=op.get_bind())
