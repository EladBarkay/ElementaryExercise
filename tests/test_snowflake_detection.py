"""Snowflake detectors exercised on synthetic history (no live connection).

collect_freshness / collect_volume read only the HistoryView, so they are fully
unit-testable without Snowflake.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from anomaly.connectors.snowflake import SnowflakeConnector
from anomaly.core.types import (
    Direction,
    HistoryView,
    MetricPoint,
    ResultStatus,
    TableMetadata,
    TableRef,
)
from anomaly.detection.anomalies.freshness.interface import FreshnessParams
from anomaly.detection.anomalies.volume.interface import VolumeParams

NOW = datetime(2026, 7, 8, 12, 0, 0, tzinfo=timezone.utc)
TABLE = TableRef("DEMO_DB", "MIKA_JAFFLE_SHOP_ONLINE", "RAW_ORDERS_TRAINING")


def _volume_history(values, step_min=10):
    pts = [
        MetricPoint(observed_at=NOW - timedelta(minutes=step_min * (len(values) - i)),
                    value=float(v))
        for i, v in enumerate(values)
    ]
    h = HistoryView(now=NOW, latest_metadata=TableMetadata(row_count=int(values[-1])))
    h.add_series("row_count", pts)
    return h


def test_volume_drop_flagged():
    conn = SnowflakeConnector()
    values = [1000, 1010, 990, 1005, 995, 1000, 1002, 240]  # sharp drop at the end
    sig = conn.collect_volume(TABLE, VolumeParams(z_threshold=3.0), _volume_history(values))
    assert sig.status is ResultStatus.ANOMALY
    assert sig.direction is Direction.DROP
    assert sig.observed_value == 240
    assert sig.score >= 3.0
    assert sig.deviation_pct < 0
    assert "RAW_ORDERS_TRAINING" in sig.message


def test_volume_stable_is_ok():
    conn = SnowflakeConnector()
    values = [1000, 1010, 990, 1005, 995, 1000, 1002, 1001]
    sig = conn.collect_volume(TABLE, VolumeParams(z_threshold=3.0), _volume_history(values))
    assert sig.status is ResultStatus.OK
    assert sig.direction is Direction.NONE


def test_volume_insufficient_data():
    conn = SnowflakeConnector()
    sig = conn.collect_volume(TABLE, VolumeParams(), _volume_history([1000, 1010]))
    assert sig.status is ResultStatus.INSUFFICIENT_DATA


def test_volume_direction_filter_ignores_spike_when_drop_only():
    conn = SnowflakeConnector()
    values = [1000, 1010, 990, 1005, 995, 1000, 1002, 5000]  # big spike
    sig = conn.collect_volume(TABLE, VolumeParams(direction="drop", z_threshold=3.0),
                              _volume_history(values))
    # a spike must not be flagged when only drops are configured
    assert sig.status is ResultStatus.OK


def _freshness_history(gaps_seconds, stale_seconds):
    """Build change timestamps with the given gaps, last change `stale_seconds` ago."""
    last = NOW - timedelta(seconds=stale_seconds)
    ts = [last]
    for g in reversed(gaps_seconds):
        ts.append(ts[-1] - timedelta(seconds=g))
    return HistoryView(now=NOW, change_timestamps=list(reversed(ts)))


def test_freshness_stale_flagged():
    conn = SnowflakeConnector()
    # regular ~300s cadence, but now 3 hours (10800s) stale
    hist = _freshness_history([300, 300, 310, 290, 300], stale_seconds=10800)
    sig = conn.collect_freshness(TABLE, FreshnessParams(min_events=3, lookback="P1D",
                                                        z_threshold=3.0), hist)
    assert sig.status is ResultStatus.ANOMALY
    assert sig.direction is Direction.STALE
    assert sig.details["staleness_hours"] >= 2.9


def test_freshness_on_cadence_is_ok():
    conn = SnowflakeConnector()
    hist = _freshness_history([300, 300, 310, 290, 300], stale_seconds=300)
    sig = conn.collect_freshness(TABLE, FreshnessParams(min_events=3, lookback="P1D",
                                                        z_threshold=3.0), hist)
    assert sig.status is ResultStatus.OK


def test_freshness_declared_cadence_flags_stale_with_one_change():
    # Only ONE observed change (can't infer cadence), but a declared hourly SLA
    # plus real 27h staleness => a severe freshness anomaly.
    conn = SnowflakeConnector()
    hist = _freshness_history([], stale_seconds=27 * 3600)  # single change, 27h ago
    sig = conn.collect_freshness(
        TABLE, FreshnessParams(expected_cadence_seconds=3600, lookback="P7D",
                               z_threshold=3.0), hist)
    assert sig.status is ResultStatus.ANOMALY
    assert sig.direction is Direction.STALE
    assert sig.score >= 20  # ~27 cadences overdue
    assert sig.details["staleness_hours"] >= 26


def test_freshness_declared_cadence_ok_when_fresh():
    conn = SnowflakeConnector()
    hist = _freshness_history([], stale_seconds=600)  # 10 min, within hourly SLA
    sig = conn.collect_freshness(
        TABLE, FreshnessParams(expected_cadence_seconds=3600, lookback="P7D"), hist)
    assert sig.status is ResultStatus.OK


def test_freshness_insufficient_data():
    conn = SnowflakeConnector()
    hist = _freshness_history([300], stale_seconds=300)
    sig = conn.collect_freshness(TABLE, FreshnessParams(min_events=5, lookback="P1D"), hist)
    assert sig.status is ResultStatus.INSUFFICIENT_DATA
