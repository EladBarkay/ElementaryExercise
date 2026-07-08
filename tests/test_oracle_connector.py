"""Oracle connector — registration, capability gating, and freshness scoring.

No live Oracle (and no ``oracledb`` wheel) is required: the connector's driver
import is lazy, ``collect_freshness`` reads only the HistoryView, and metadata
parsing is exercised through a fake cursor. These tests pin the headline
behavior — Oracle supports *freshness only*, so it is gated out of volume.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from anomaly.connectors.oracle import OracleConnector
from anomaly.connectors.registry import (
    get_connector_class,
    source_type_supports,
    supported_anomaly_types,
)
from anomaly.core.types import HistoryView, ResultStatus, TableRef
from anomaly.detection.anomalies.freshness.interface import FreshnessParams

NOW = datetime(2026, 7, 8, 12, 0, 0, tzinfo=timezone.utc)
TABLE = TableRef("ORCLDB", "SALES", "RAW_ORDERS")


# -- registration ------------------------------------------------------------
def test_oracle_registered():
    assert get_connector_class("oracle") is OracleConnector
    assert OracleConnector().source_type == "oracle"


# -- capability gating (the headline behavior) -------------------------------
def test_oracle_supports_freshness_only():
    assert source_type_supports("oracle", "freshness") is True
    # volume is gated out because collect_volume is not implemented
    assert source_type_supports("oracle", "volume") is False


def test_oracle_capability_introspection_excludes_volume():
    caps = set(supported_anomaly_types(OracleConnector()))
    assert "freshness" in caps
    assert "volume" not in caps


def test_oracle_volume_config_rejected_at_capability_layer():
    # An anomaly_config for (oracle, volume) must be rejectable without any DB:
    # the capability check alone is enough to refuse it.
    assert source_type_supports("oracle", "volume") is False
    assert source_type_supports("oracle", "freshness") is True


# -- freshness scoring (mirrors tests/test_snowflake_detection.py) -----------
def _freshness_history(gaps_seconds, stale_seconds):
    """Change timestamps with the given gaps, last change ``stale_seconds`` ago."""
    last = NOW - timedelta(seconds=stale_seconds)
    ts = [last]
    for g in reversed(gaps_seconds):
        ts.append(ts[-1] - timedelta(seconds=g))
    return HistoryView(now=NOW, change_timestamps=list(reversed(ts)))


def test_freshness_stale_flagged():
    conn = OracleConnector()
    hist = _freshness_history([300, 300, 310, 290, 300], stale_seconds=10800)
    sig = conn.collect_freshness(
        TABLE, FreshnessParams(min_events=3, lookback="P1D", z_threshold=3.0), hist
    )
    assert sig.status is ResultStatus.ANOMALY
    assert sig.details["staleness_hours"] >= 2.9
    assert sig.details["approach"].startswith("metadata:ALL_TAB_MODIFICATIONS")


def test_freshness_on_cadence_is_ok():
    conn = OracleConnector()
    hist = _freshness_history([300, 300, 310, 290, 300], stale_seconds=300)
    sig = conn.collect_freshness(
        TABLE, FreshnessParams(min_events=3, lookback="P1D", z_threshold=3.0), hist
    )
    assert sig.status is ResultStatus.OK


def test_freshness_insufficient_data():
    conn = OracleConnector()
    hist = _freshness_history([300], stale_seconds=300)
    sig = conn.collect_freshness(
        TABLE, FreshnessParams(min_events=5, lookback="P1D"), hist
    )
    assert sig.status is ResultStatus.INSUFFICIENT_DATA


def test_freshness_non_metadata_method_raises():
    conn = OracleConnector()
    hist = _freshness_history([300, 300, 300], stale_seconds=300)
    try:
        conn.collect_freshness(
            TABLE, FreshnessParams(detection_method="table_scan"), hist
        )
    except NotImplementedError as exc:
        assert "table_scan" in str(exc)
    else:  # pragma: no cover - guard must fire
        raise AssertionError("expected NotImplementedError for non-metadata method")


# -- metadata parsing (fake cursor, no driver/connection) --------------------
class _FakeCursor:
    def __init__(self, row):
        self._row = row

    def execute(self, *args, **kwargs):
        return self

    def fetchone(self):
        return self._row


def test_get_metadata_maps_fields(monkeypatch):
    modified = datetime(2026, 7, 8, 11, 0, 0, tzinfo=timezone.utc)
    ddl = datetime(2026, 1, 1, 0, 0, 0, tzinfo=timezone.utc)
    created = datetime(2025, 12, 1, 0, 0, 0, tzinfo=timezone.utc)
    row = (12345, modified, ddl, created, "TABLE")

    conn = OracleConnector()
    monkeypatch.setattr(conn, "_cursor", lambda: _FakeCursor(row))
    md = conn.get_metadata(TABLE)

    assert md.row_count == 12345
    assert md.last_altered == modified  # prefers ALL_TAB_MODIFICATIONS.TIMESTAMP
    assert md.last_ddl == ddl
    assert md.created == created
    assert md.table_type == "TABLE"


def test_get_metadata_falls_back_to_last_ddl(monkeypatch):
    # No modifications row yet -> last_altered falls back to LAST_DDL_TIME.
    ddl = datetime(2026, 1, 1, 0, 0, 0, tzinfo=timezone.utc)
    row = (None, None, ddl, None, "TABLE")

    conn = OracleConnector()
    monkeypatch.setattr(conn, "_cursor", lambda: _FakeCursor(row))
    md = conn.get_metadata(TABLE)

    assert md.last_altered == ddl
    assert md.row_count is None


def test_get_metadata_missing_table(monkeypatch):
    conn = OracleConnector()
    monkeypatch.setattr(conn, "_cursor", lambda: _FakeCursor(None))
    md = conn.get_metadata(TABLE)
    assert md.extra == {"missing": True}
