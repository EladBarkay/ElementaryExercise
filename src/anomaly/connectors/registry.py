"""source.type → Connector class, plus capability introspection helpers."""
from __future__ import annotations

from typing import Any

from anomaly.connectors.base import Connector
from anomaly.detection.anomalies import base as anomaly_registry

_CONNECTORS: dict[str, type[Connector]] = {}


def register_connector(cls: type[Connector]) -> type[Connector]:
    if not cls.source_type:
        raise ValueError(f"{cls.__name__} must set source_type")
    _CONNECTORS[cls.source_type] = cls
    return cls


def get_connector_class(source_type: str) -> type[Connector] | None:
    _ensure_loaded()
    return _CONNECTORS.get(source_type)


def build_connector(source_type: str, config: dict[str, Any] | None = None) -> Connector:
    cls = get_connector_class(source_type)
    if cls is None:
        raise ValueError(f"no connector registered for source type {source_type!r}")
    return cls(config=config)


def supported_anomaly_types(connector: Connector) -> list[str]:
    """Anomaly type ids this connector supports (implements the interface for)."""
    return [
        at.id
        for at in anomaly_registry.all_types()
        if isinstance(connector, at.interface)
    ]


def source_type_supports(source_type: str, anomaly_type_id: str) -> bool:
    """Capability check without a live connection — instantiate the class
    (no connect()) and test the interface. Used by API validation."""
    cls = get_connector_class(source_type)
    at = anomaly_registry.get(anomaly_type_id)
    if cls is None or at is None:
        return False
    # Interface support is a property of the class, not the connection.
    return issubclass(cls, at.interface)


_loaded = False


def _ensure_loaded() -> None:
    global _loaded
    if _loaded:
        return
    _loaded = True
    from anomaly.connectors import snowflake as _sf  # noqa: F401  (self-registers)
    from anomaly.connectors import oracle as _ora  # noqa: F401  (self-registers)
