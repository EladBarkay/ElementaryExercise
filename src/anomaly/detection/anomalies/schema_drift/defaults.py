"""Schema-drift defaults + registration.

Schema drift is *categorical*, not statistical: severity comes from the count
and kind of structural changes, not a z-score. Removed / type-changed columns
are treated as breaking (they can break downstream readers), so the bands lean
on an ``or_abs`` guard over ``breaking_changes`` in addition to the weighted
change ``score`` (added=1, removed/type-changed=4 each — see the connector).

Runs on_change: the scanner snapshots the column signature on every poll and
enqueues detection only when the signature actually changes, so this fires at
the moment a table's structure drifts (no polling window to accrue).
"""
from __future__ import annotations

from anomaly.detection.anomalies.base import AnomalyType, register
from anomaly.detection.anomalies.schema_drift.interface import (
    SchemaDriftParams,
    SupportsSchemaDrift,
)

# breaking_changes is exposed as an absolute guard so any removal/type-change
# escalates regardless of the weighted score (one dropped column = error).
SEVERITY_BANDS = [
    {"level": "fatal", "min_score": 8.0, "or_abs": {"metric": "breaking_changes", "gte": 2}},
    {"level": "error", "min_score": 4.0, "or_abs": {"metric": "breaking_changes", "gte": 1}},
    {"level": "warning", "min_score": 1.0},
]

SCHEMA_DRIFT = register(
    AnomalyType(
        id="schema_drift",
        capability_method="collect_schema_drift",
        interface=SupportsSchemaDrift,
        params_model=SchemaDriftParams,
        schedule_kind="on_change",
        demo_schedule={"kind": "on_change"},
        prod_schedule={"kind": "on_change"},
        demo_params={"detection_method": "metadata", "count_added": True,
                     "count_removed": True, "count_type_changed": True, "min_score": 1.0},
        prod_params={"detection_method": "metadata", "count_added": True,
                     "count_removed": True, "count_type_changed": True, "min_score": 1.0},
        severity_bands=SEVERITY_BANDS,
        alert_severities=["error", "fatal"],
        retention_days=90,
    )
)
