"""API wiring: routes register, OpenAPI builds, capability endpoint works.

Full CRUD is exercised against the live stack at runtime (needs Postgres);
here we validate the app assembles and the DB-free capability logic is correct.
"""
from __future__ import annotations

import pytest
from fastapi import HTTPException

from anomaly.api.main import app
from anomaly.api.routers.capabilities import capabilities_for_type


def test_openapi_builds_and_registers_routes():
    schema = app.openapi()
    paths = set(schema["paths"])
    assert "/health" in paths
    assert "/anomaly-configs" in paths
    assert "/results" in paths
    assert "/tables" in paths
    assert "/capabilities/{source_type}" in paths
    assert "/sources/{source_id}/capabilities" in paths


def test_capabilities_endpoint_snowflake():
    cap = capabilities_for_type("snowflake")
    assert cap.source_type == "snowflake"
    assert set(cap.supported_anomaly_types) == {"freshness", "volume", "schema_drift"}


def test_capabilities_unknown_source_type_404():
    with pytest.raises(HTTPException) as exc:
        capabilities_for_type("bogus_db")
    assert exc.value.status_code == 404
