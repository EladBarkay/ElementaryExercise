"""OracleConnector — metadata-first, freshness-only (for now).

Implements SupportsFreshness but deliberately NOT SupportsVolume, to exercise
the capability-gating mechanism: because ``collect_volume`` is absent,
``isinstance(OracleConnector(), SupportsVolume)`` is False, so the registry
reports Oracle as supporting freshness only and the API rejects a (oracle,
volume) config at the capability layer.

Metadata comes from the Oracle data-dictionary views (ALL_TABLES,
ALL_TAB_MODIFICATIONS, ALL_OBJECTS) — no customer row data is ever queried.
The freshness signal is computed by the shared cadence-MAD helper from the
history the scanner already accumulated; the DB-specific concern here is only
*how metadata is read*.
"""
from __future__ import annotations

from typing import Any

from anomaly.connectors.base import Connector
from anomaly.connectors.registry import register_connector
from anomaly.core.config import get_settings
from anomaly.core.types import (
    DetectionSignal,
    HistoryView,
    TableMetadata,
    TableRef,
)
from anomaly.detection.anomalies.freshness.interface import FreshnessParams
from anomaly.detection.anomalies.freshness.logic import freshness_signal_from_changes


def _require_metadata(method: str) -> None:
    """Only the metadata method is implemented today. table_scan/query_history
    are declared design seams (see the design doc) — fail loudly if requested."""
    if method != "metadata":
        raise NotImplementedError(
            f"detection_method {method!r} not implemented (only 'metadata')"
        )


@register_connector
class OracleConnector(Connector):
    source_type = "oracle"

    def __init__(self, config: dict[str, Any] | None = None):
        super().__init__(config)
        self._conn = None

    # -- connection -----------------------------------------------------------
    def connect(self) -> None:
        if self._conn is not None:
            return
        # Lazy import: the wheel need not be installed for capability/registry/
        # logic tests to run. Thin mode (the default) needs no Oracle client.
        import oracledb

        s = get_settings()
        cfg = self.config
        connect_kwargs: dict[str, Any] = {
            "user": cfg.get("user", s.oracle_user),
            "password": cfg.get("password", s.oracle_password),
            "dsn": cfg.get("dsn", s.oracle_dsn),
        }
        # Wallet / mTLS (e.g. Autonomous DB): config_dir holds tnsnames.ora +
        # wallet; wallet_location/wallet_password unlock the client credentials.
        config_dir = cfg.get("config_dir", s.oracle_config_dir)
        if config_dir:
            connect_kwargs["config_dir"] = config_dir
        wallet_location = cfg.get("wallet_location", s.oracle_wallet_location)
        if wallet_location:
            connect_kwargs["wallet_location"] = wallet_location
        wallet_password = cfg.get("wallet_password", s.oracle_wallet_password)
        if wallet_password:
            connect_kwargs["wallet_password"] = wallet_password

        self._conn = oracledb.connect(**connect_kwargs)

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    def _cursor(self):
        if self._conn is None:
            self.connect()
        return self._conn.cursor()

    # -- metadata access ------------------------------------------------------
    def list_tables(self, database: str, schema: str) -> list[str]:
        # Oracle has no cross-"database" catalog like Snowflake; the schema is
        # the owner. ``database`` is accepted for signature parity and ignored.
        cur = self._cursor()
        cur.execute(
            "SELECT TABLE_NAME FROM ALL_TABLES WHERE OWNER = :owner ORDER BY TABLE_NAME",
            {"owner": schema},
        )
        return [r[0] for r in cur.fetchall()]

    def get_metadata(self, table: TableRef) -> TableMetadata:
        cur = self._cursor()
        # last_altered: ALL_TAB_MODIFICATIONS.TIMESTAMP is the last time DML was
        # recorded by Oracle's modification monitoring — the closest analog to
        # Snowflake's LAST_ALTERED. It is populated for monitored tables and
        # flushed periodically, so we fall back to ALL_OBJECTS.LAST_DDL_TIME
        # (structural change time) when no modifications row exists yet.
        # row_count comes from ALL_TABLES.NUM_ROWS, which is optimizer statistics
        # (approximate, refreshed by ANALYZE/DBMS_STATS) — not a live COUNT(*),
        # keeping this strictly metadata-only.
        cur.execute(
            """
            SELECT t.NUM_ROWS,
                   m.TIMESTAMP   AS LAST_MODIFIED,
                   o.LAST_DDL_TIME,
                   o.CREATED,
                   o.OBJECT_TYPE
            FROM ALL_TABLES t
            JOIN ALL_OBJECTS o
              ON o.OWNER = t.OWNER
             AND o.OBJECT_NAME = t.TABLE_NAME
             AND o.OBJECT_TYPE = 'TABLE'
            LEFT JOIN ALL_TAB_MODIFICATIONS m
              ON m.TABLE_OWNER = t.OWNER
             AND m.TABLE_NAME = t.TABLE_NAME
            WHERE t.OWNER = :owner AND t.TABLE_NAME = :table_name
            """,
            {"owner": table.schema, "table_name": table.table_name},
        )
        row = cur.fetchone()
        if row is None:
            return TableMetadata(extra={"missing": True})
        num_rows, last_modified, last_ddl, created, object_type = row
        # Prefer the DML-modification time; fall back to last DDL time when the
        # table isn't (yet) covered by modification monitoring.
        last_altered = last_modified or last_ddl
        return TableMetadata(
            row_count=num_rows,
            last_altered=last_altered,
            last_ddl=last_ddl,
            created=created,
            table_type=object_type,
        )

    # -- capability: freshness ------------------------------------------------
    def collect_freshness(
        self, table: TableRef, params: FreshnessParams, history: HistoryView
    ) -> DetectionSignal:
        _require_metadata(params.detection_method)
        # Scoring is source-independent (cadence-MAD over accumulated change
        # timestamps); only the metadata source differs per connector.
        return freshness_signal_from_changes(
            table, params, history,
            approach="metadata:ALL_TAB_MODIFICATIONS transitions",
        )

    # NOTE: collect_volume is intentionally NOT implemented — Oracle does not yet
    # support the volume anomaly, so it is gated out at the capability layer.

    def supported_methods(self, anomaly_type: str) -> set[str]:
        # Metadata-only today (matches the base default); stated explicitly so
        # the supported measurement method is obvious at the connector.
        return {"metadata"}
