"""worker design alignment — additive fields

Revision ID: 0002
Revises: 0001
Create Date: 2026-07-08

Additive-only (safe on the live DB): per-config scheduling + provenance +
detection-method columns, and table owner_email for alert routing. No data
migration, no reshape.

Idempotent by design: migration 0001 builds the schema from the current ORM
metadata via create_all(), so on a fresh DB it already contains these columns.
The IF NOT EXISTS guards make 0002 a no-op on a fresh DB while still upgrading a
DB that ran an older 0001. (The proper fix is to stop using create_all() in
0001 and freeze explicit DDL per revision — noted for production.)
"""
from typing import Sequence, Union

from alembic import op

revision: str = "0002"
down_revision: Union[str, None] = "0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("ALTER TABLE anomaly_configs ADD COLUMN IF NOT EXISTS next_run_at timestamptz")
    op.execute("CREATE INDEX IF NOT EXISTS ix_anomaly_configs_next_run_at "
               "ON anomaly_configs (next_run_at)")
    op.execute("ALTER TABLE anomaly_configs ADD COLUMN IF NOT EXISTS "
               "detection_method text NOT NULL DEFAULT 'metadata'")
    op.execute("ALTER TABLE anomaly_configs ADD COLUMN IF NOT EXISTS "
               "config_source text NOT NULL DEFAULT 'auto'")
    op.execute("ALTER TABLE monitored_tables ADD COLUMN IF NOT EXISTS owner_email text")


def downgrade() -> None:
    op.execute("ALTER TABLE monitored_tables DROP COLUMN IF EXISTS owner_email")
    op.execute("ALTER TABLE anomaly_configs DROP COLUMN IF EXISTS config_source")
    op.execute("ALTER TABLE anomaly_configs DROP COLUMN IF EXISTS detection_method")
    op.execute("DROP INDEX IF EXISTS ix_anomaly_configs_next_run_at")
    op.execute("ALTER TABLE anomaly_configs DROP COLUMN IF EXISTS next_run_at")
