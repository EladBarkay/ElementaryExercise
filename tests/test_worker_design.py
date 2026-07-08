"""Worker-design-alignment features: grace period, detection_method guard,
alert payload routing fields. All pure (no DB / no Snowflake connection)."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from anomaly.alerting.producer import build_alert_payload
from anomaly.connectors.snowflake import SnowflakeConnector
from anomaly.core.types import Direction, HistoryView, ResultStatus, TableRef
from anomaly.detection.anomalies.freshness.interface import FreshnessParams
from anomaly.detection.anomalies.volume.interface import VolumeParams

NOW = datetime(2026, 7, 8, 12, 0, 0, tzinfo=timezone.utc)
TABLE = TableRef("DEMO_DB", "MIKA_JAFFLE_SHOP_ONLINE", "RAW_ORDERS_TRAINING")


def _one_change(stale_seconds: float) -> HistoryView:
    return HistoryView(now=NOW, change_timestamps=[NOW - timedelta(seconds=stale_seconds)])


def test_grace_period_suppresses_marginal_staleness():
    conn = SnowflakeConnector()
    # cadence 3600s, stale 5400s (1.5x → would flag at z_threshold 1.0)...
    stale = _one_change(5400)
    base = dict(expected_cadence_seconds=3600, lookback="P7D", z_threshold=1.0)

    without_grace = conn.collect_freshness(TABLE, FreshnessParams(**base), stale)
    assert without_grace.status is ResultStatus.ANOMALY
    assert without_grace.direction is Direction.STALE

    # ...but within a 3600s grace window (cadence+grace = 7200 > 5400) → OK
    with_grace = conn.collect_freshness(
        TABLE, FreshnessParams(grace_period_seconds=3600, **base), stale)
    assert with_grace.status is ResultStatus.OK
    assert with_grace.details["grace_period_applied"] is True


def test_grace_not_applied_when_within_cadence():
    conn = SnowflakeConnector()
    sig = conn.collect_freshness(
        TABLE, FreshnessParams(expected_cadence_seconds=3600, grace_period_seconds=1800,
                               lookback="P7D", z_threshold=1.0),
        _one_change(600))
    assert sig.status is ResultStatus.OK
    assert sig.details["grace_period_applied"] is False


def test_detection_method_guard_freshness():
    conn = SnowflakeConnector()
    with pytest.raises(NotImplementedError):
        conn.collect_freshness(TABLE, FreshnessParams(detection_method="table_scan"),
                               _one_change(100))


def test_detection_method_guard_volume():
    conn = SnowflakeConnector()
    with pytest.raises(NotImplementedError):
        conn.collect_volume(TABLE, VolumeParams(detection_method="query_history"),
                            HistoryView(now=NOW))


def test_connector_supported_methods_default():
    conn = SnowflakeConnector()
    assert conn.supported_methods("freshness") == {"metadata"}
    assert conn.supported_methods("volume") == {"metadata"}


def test_alert_payload_carries_owner_email_and_grace_flag():
    result = SimpleNamespace(
        id=uuid.uuid4(), run_id=None, anomaly_type="freshness", severity="fatal",
        score=27.0, metric="staleness_seconds", direction="stale",
        observed_value=97200.0, expected_value=3600.0, expected_low=0.0,
        expected_high=3600.0, deviation_pct=2600.0, window_start=NOW, window_end=NOW,
        message="stale", detected_at=NOW, table_id=uuid.uuid4(),
        details={"grace_period_applied": False, "staleness_hours": 27.0},
    )
    table = SimpleNamespace(database="DEMO_DB", schema="MIKA_JAFFLE_SHOP_ONLINE",
                            table_name="RAW_ORDERS_TRAINING",
                            owner_email="data-team@co.com")
    source = SimpleNamespace(name="prod-snowflake")
    payload = build_alert_payload(result, table, source, uuid.uuid4())
    assert payload["owner_email"] == "data-team@co.com"
    assert payload["grace_period_applied"] is False
