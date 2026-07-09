"""Snowflake metadata connector. Reads ONLY metadata (ACCOUNT_USAGE.QUERY_HISTORY),
never the client's table rows.

DB-specific seam: get_update_events / get_volume_series. A future warehouse just
needs another class with the same two methods; the detector doesn't change.
"""
import re
from dataclasses import dataclass
from datetime import datetime

import snowflake.connector

from .config import SnowflakeConfig

# Write ops that count as a table "update".
_WRITE_TYPES = ("INSERT", "MERGE", "CREATE_TABLE_AS_SELECT", "COPY", "DELETE", "TRUNCATE_TABLE")

# Extract the write TARGET from the SQL, so we count only queries that WROTE the
# table (not ones that merely read it in a SELECT). ACCESS_HISTORY.OBJECTS_MODIFIED
# is unpopulated for this role, so we parse the statement instead.
_TARGET_RE = re.compile(
    r"\b(?:"
    r"INSERT\s+(?:INTO|OVERWRITE(?:\s+INTO)?|ALL\s+INTO)|"
    r"MERGE\s+INTO|"
    r"CREATE\s+(?:OR\s+REPLACE\s+)?(?:TRANSIENT\s+|TEMPORARY\s+|TEMP\s+)?TABLE(?:\s+IF\s+NOT\s+EXISTS)?|"
    r"TRUNCATE(?:\s+TABLE)?|"
    r"DELETE\s+FROM|"
    r"COPY\s+INTO"
    r")\s+([A-Za-z0-9_.\"]+)",
    re.IGNORECASE,
)


def _bare_name(ident: str) -> str:
    """Last dotted part, unquoted, upper. `DEMO_DB.SCH."Foo"` -> `FOO`."""
    return ident.split(".")[-1].strip('"').upper()


def writes_target(query_text: str, table: str) -> bool:
    """True if this statement writes `table` as its target."""
    t = table.upper()
    return any(_bare_name(m.group(1)) == t for m in _TARGET_RE.finditer(query_text))


@dataclass
class WriteEvent:
    ts: datetime
    rows_inserted: int


class SnowflakeConnector:
    def __init__(self, cfg: SnowflakeConfig):
        self.cfg = cfg
        self._con = None

    def __enter__(self):
        self._con = snowflake.connector.connect(
            account=self.cfg.account, user=self.cfg.user, role=self.cfg.role,
            warehouse=self.cfg.warehouse, database=self.cfg.database,
            schema=self.cfg.schema, private_key_file=self.cfg.private_key_file,
        )
        return self

    def __exit__(self, *exc):
        if self._con:
            self._con.close()

    def _fetch_write_events(self, table: str, lookback_days: int) -> list[WriteEvent]:
        """Candidate write events for `table` from QUERY_HISTORY, target-confirmed.

        Server-side: narrow by write type + time + name substring (cheap). Client-side:
        confirm the table is the write target (drops read-only matches).
        """
        sql = f"""
            SELECT START_TIME, ROWS_INSERTED, QUERY_TEXT
            FROM SNOWFLAKE.ACCOUNT_USAGE.QUERY_HISTORY
            WHERE START_TIME > DATEADD('day', -{int(lookback_days)}, CURRENT_TIMESTAMP())
              AND QUERY_TYPE IN ({','.join("'%s'" % t for t in _WRITE_TYPES)})
              AND EXECUTION_STATUS = 'SUCCESS'
              AND UPPER(QUERY_TEXT) LIKE '%{table.upper()}%'
            ORDER BY START_TIME
        """
        cur = self._con.cursor()
        try:
            cur.execute(sql)
            rows = cur.fetchall()
        finally:
            cur.close()
        return [WriteEvent(ts, int(ri or 0)) for ts, ri, qt in rows if writes_target(qt, table)]

    def get_update_events(self, table: str, lookback_days: int) -> list[datetime]:
        """Timestamps at which `table` was written. (freshness dimension)"""
        return [e.ts for e in self._fetch_write_events(table, lookback_days)]

    def get_volume_series(self, table: str, lookback_days: int) -> list[tuple[datetime, int]]:
        """(timestamp, rows_inserted) per write event. (volume dimension, cycle 2)"""
        return [(e.ts, e.rows_inserted) for e in self._fetch_write_events(table, lookback_days)]
