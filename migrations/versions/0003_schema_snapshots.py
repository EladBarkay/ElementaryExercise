"""schema_snapshots — schema-drift history

Revision ID: 0003
Revises: 0002
Create Date: 2026-07-08

Additive-only (safe on the live DB): a new plain table holding a table's column
signature at each observed change. Not a hypertable — a row is written only
when the signature changes, so volume is tiny.

Idempotent by design: migration 0001 builds the schema from the current ORM
metadata via create_all(), so on a fresh DB the table already exists and the
IF NOT EXISTS guards make 0003 a no-op there while upgrading a DB that ran an
older 0001.
"""
from typing import Sequence, Union

from alembic import op

revision: str = "0003"
down_revision: Union[str, None] = "0002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS schema_snapshots (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            observed_at timestamptz NOT NULL,
            table_id uuid NOT NULL,
            columns jsonb NOT NULL
        )
        """
    )
    op.execute("CREATE INDEX IF NOT EXISTS ix_schema_snapshots_table_id "
               "ON schema_snapshots (table_id)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_schema_snapshots_observed_at "
               "ON schema_snapshots (observed_at)")


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_schema_snapshots_observed_at")
    op.execute("DROP INDEX IF EXISTS ix_schema_snapshots_table_id")
    op.execute("DROP TABLE IF EXISTS schema_snapshots")
