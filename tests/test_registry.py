"""Capability model: support == implementing the interface, no fallback."""
from __future__ import annotations

from anomaly.connectors.registry import (
    build_connector,
    source_type_supports,
    supported_anomaly_types,
)
from anomaly.detection.anomalies import base as anomaly_registry


def test_builtin_anomaly_types_registered():
    ids = {at.id for at in anomaly_registry.all_types()}
    assert {"freshness", "volume", "schema_drift"} <= ids
    # custom is design-only and must NOT be registered
    assert "custom" not in ids


def test_snowflake_supports_freshness_and_volume():
    assert source_type_supports("snowflake", "freshness") is True
    assert source_type_supports("snowflake", "volume") is True


def test_snowflake_supports_schema_drift():
    assert source_type_supports("snowflake", "schema_drift") is True


def test_schema_drift_registry_wiring():
    from anomaly.detection.anomalies.schema_drift.interface import (
        SchemaDriftParams,
        SupportsSchemaDrift,
    )

    at = anomaly_registry.get("schema_drift")
    assert at is not None
    assert at.capability_method == "collect_schema_drift"
    assert at.interface is SupportsSchemaDrift
    assert at.params_model is SchemaDriftParams
    assert at.schedule_kind == "on_change"
    assert at.demo_schedule == {"kind": "on_change"}


def test_unsupported_returns_false_no_fallback():
    assert source_type_supports("snowflake", "custom") is False
    assert source_type_supports("snowflake", "nonexistent") is False
    assert source_type_supports("bogus_db", "freshness") is False


def test_connector_capability_introspection():
    conn = build_connector("snowflake")
    caps = set(supported_anomaly_types(conn))
    assert caps == {"freshness", "volume", "schema_drift"}


def test_anomaly_type_default_row_demo_vs_prod():
    volume = anomaly_registry.get("volume")
    demo = volume.default_row(demo=True)
    prod = volume.default_row(demo=False)
    assert demo["schedule"]["interval_seconds"] < prod["schedule"]["interval_seconds"]
    assert demo["params"]["baseline"]["min_samples"] < prod["params"]["baseline"]["min_samples"]
