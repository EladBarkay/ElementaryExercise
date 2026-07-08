"""Volume defaults + registration.

Demo profile shrinks the baseline window + min_samples so a real drop/spike
clears the bar within a short, tightly-polled demo; production widens them.
Volume runs on an interval so history accrues even without table changes —
this is the guaranteed on-camera anomaly (see ROADMAP "POC delivery profile").
"""
from __future__ import annotations

from anomaly.detection.anomalies.base import AnomalyType, register
from anomaly.detection.anomalies.volume.interface import SupportsVolume, VolumeParams

SEVERITY_BANDS = [
    {"level": "fatal", "min_score": 8.0},
    {"level": "error", "min_score": 5.0},
    {"level": "warning", "min_score": 3.5},
]

VOLUME = register(
    AnomalyType(
        id="volume",
        capability_method="collect_volume",
        interface=SupportsVolume,
        params_model=VolumeParams,
        schedule_kind="interval",
        demo_schedule={"kind": "interval", "interval_seconds": 20},
        prod_schedule={"kind": "interval", "interval_seconds": 3600},
        demo_params={"method": "median_mad",
                     "baseline": {"window": "PT30M", "min_samples": 4},
                     "direction": "both", "z_threshold": 3.0},
        prod_params={"method": "median_mad",
                     "baseline": {"window": "P30D", "min_samples": 7},
                     "direction": "both", "z_threshold": 3.5},
        severity_bands=SEVERITY_BANDS,
        alert_severities=["error", "fatal"],
        retention_days=30,
    )
)
