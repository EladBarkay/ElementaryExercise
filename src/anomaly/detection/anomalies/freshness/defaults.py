"""Freshness defaults + registration.

Demo profile tightens cadence and min_events so real history accrues and an
anomaly can fire within a live demo window; production widens them.
"""
from __future__ import annotations

from anomaly.detection.anomalies.base import AnomalyType, register
from anomaly.detection.anomalies.freshness.interface import (
    FreshnessParams,
    SupportsFreshness,
)

# staleness_hours is exposed as an absolute guard so "very stale" escalates
# regardless of the statistical score.
SEVERITY_BANDS = [
    {"level": "fatal", "min_score": 8.0, "or_abs": {"metric": "staleness_hours", "gte": 72}},
    {"level": "error", "min_score": 5.0},
    {"level": "warning", "min_score": 3.5},
]

FRESHNESS = register(
    AnomalyType(
        id="freshness",
        capability_method="collect_freshness",
        interface=SupportsFreshness,
        params_model=FreshnessParams,
        schedule_kind="on_change",
        demo_schedule={"kind": "on_change"},
        prod_schedule={"kind": "on_change"},
        # Demo declares an hourly SLA so real staleness registers even before a
        # cadence can be inferred from live change history (static demo dataset).
        demo_params={"method": "cadence_mad", "min_events": 3, "lookback": "P7D",
                     "expected_cadence_seconds": 3600, "z_threshold": 3.0},
        prod_params={"method": "cadence_mad", "min_events": 5, "lookback": "P30D",
                     "z_threshold": 3.5},
        severity_bands=SEVERITY_BANDS,
        alert_severities=["error", "fatal"],
        retention_days=30,
    )
)
