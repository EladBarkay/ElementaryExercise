"""FastAPI management API — configure what to monitor and read results.

No auth for local dev (documented as the first production hardening item).
OpenAPI docs at /docs.
"""
from __future__ import annotations

from fastapi import FastAPI

from anomaly.api.routers import (
    anomaly_configs,
    capabilities,
    health,
    results,
    sources,
    tables,
)

app = FastAPI(
    title="Table Anomaly Detection API",
    version="0.1.0",
    description="Metadata-first freshness/volume anomaly detection over Snowflake.",
)

app.include_router(health.router)
app.include_router(sources.router)
app.include_router(tables.router)
app.include_router(anomaly_configs.router)
app.include_router(results.router)
app.include_router(capabilities.router)
