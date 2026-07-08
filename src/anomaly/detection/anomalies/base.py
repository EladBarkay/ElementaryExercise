"""AnomalyType registry — the generic handle the scanner and API resolve
against, so neither hardcodes freshness/volume.

Each anomaly type declares:
  * ``capability_method`` — the method name a connector implements to support it
  * ``interface``         — a runtime_checkable Protocol used for the support check
                            (support == the connector satisfies this interface)
  * ``params_model``      — Pydantic model validating that type's ``params`` jsonb
  * default schedule/params/severity-bands/alerting/retention, in both a demo
    and a production flavor (see ROADMAP "POC delivery profile")
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel


@dataclass(frozen=True)
class AnomalyType:
    id: str
    capability_method: str
    interface: type
    params_model: type[BaseModel]
    schedule_kind: str                      # interval | on_change
    demo_schedule: dict
    prod_schedule: dict
    demo_params: dict
    prod_params: dict
    severity_bands: list[dict]
    alert_severities: list[str] = field(default_factory=lambda: ["error", "fatal"])
    retention_days: int = 30

    def default_row(self, demo: bool) -> dict:
        """Payload for an ``anomaly_type_defaults`` row under the active profile."""
        return {
            "anomaly_type": self.id,
            "enabled": True,
            "schedule": self.demo_schedule if demo else self.prod_schedule,
            "params": self.demo_params if demo else self.prod_params,
            "severity_bands": self.severity_bands,
            "alert_severities": self.alert_severities,
            "retention_days": self.retention_days,
        }


_REGISTRY: dict[str, AnomalyType] = {}


def register(anomaly_type: AnomalyType) -> AnomalyType:
    _REGISTRY[anomaly_type.id] = anomaly_type
    return anomaly_type


def get(anomaly_type_id: str) -> AnomalyType | None:
    _ensure_loaded()
    return _REGISTRY.get(anomaly_type_id)


def all_types() -> list[AnomalyType]:
    _ensure_loaded()
    return list(_REGISTRY.values())


def supports(connector: Any, anomaly_type_id: str) -> bool:
    """True iff ``connector`` implements the anomaly's capability interface.

    Support == implementation. No generic fallback: a connector that lacks the
    interface does not support the anomaly.
    """
    at = get(anomaly_type_id)
    if at is None:
        return False
    return isinstance(connector, at.interface)


_loaded = False


def _ensure_loaded() -> None:
    """Import the built-in anomaly modules so they self-register (idempotent)."""
    global _loaded
    if _loaded:
        return
    _loaded = True
    # side-effect imports: each module calls register()
    from anomaly.detection.anomalies.freshness import defaults as _f  # noqa: F401
    from anomaly.detection.anomalies.schema_drift import defaults as _s  # noqa: F401
    from anomaly.detection.anomalies.volume import defaults as _v  # noqa: F401
