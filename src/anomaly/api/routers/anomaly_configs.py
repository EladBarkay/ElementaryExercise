"""Anomaly config CRUD. Validates (anomaly_type × source.type) against the
connector's capabilities — unsupported combinations are rejected with 400."""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from anomaly.connectors.registry import build_connector, source_type_supports
from anomaly.core import models
from anomaly.core.db import get_db
from anomaly.core.schemas import (
    AnomalyConfigCreate,
    AnomalyConfigRead,
    AnomalyConfigUpdate,
)
from anomaly.detection.anomalies import base as anomaly_registry

router = APIRouter(prefix="/anomaly-configs", tags=["anomaly-configs"])


@router.post("", response_model=AnomalyConfigRead, status_code=201)
def create_config(body: AnomalyConfigCreate, db: Session = Depends(get_db)) -> models.AnomalyConfig:
    table = db.get(models.MonitoredTable, body.table_id)
    if table is None:
        raise HTTPException(404, "table not found")
    source = db.get(models.Source, table.source_id)

    at = anomaly_registry.get(body.anomaly_type)
    if at is None:
        raise HTTPException(400, f"unknown anomaly type {body.anomaly_type!r}")

    # capability gate: connector must implement this anomaly's interface
    if not source_type_supports(source.type, body.anomaly_type):
        raise HTTPException(
            400,
            f"{source.type} does not support anomaly type {body.anomaly_type!r} "
            f"(connector lacks {at.capability_method})",
        )

    # detection_method gate: the connector must support the requested method
    method = body.detection_method or "metadata"
    supported_methods = build_connector(source.type, source.config or {}).supported_methods(
        body.anomaly_type
    )
    if method not in supported_methods:
        raise HTTPException(
            400,
            f"{source.type} does not support detection_method {method!r} for "
            f"{body.anomaly_type!r} (supported: {sorted(supported_methods)})",
        )

    # validate any provided params against the type's model
    if body.params is not None:
        try:
            at.params_model(**body.params)
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(422, f"invalid params: {exc}") from exc

    # provenance: explicit overrides => user-configured, else auto (inferred at run time)
    config_source = "user" if (body.params or body.schedule) else "auto"

    config = models.AnomalyConfig(
        table_id=body.table_id, anomaly_type=body.anomaly_type,
        name=body.name or body.anomaly_type, enabled=body.enabled,
        detection_method=method, config_source=config_source,
        schedule=body.schedule, params=body.params, severity_bands=body.severity_bands,
        alert_severities=body.alert_severities,
        requires_data_access=body.requires_data_access, retention_days=body.retention_days,
    )
    db.add(config)
    db.commit()
    db.refresh(config)
    return config


@router.get("", response_model=list[AnomalyConfigRead])
def list_configs(table_id: uuid.UUID | None = None,
                 db: Session = Depends(get_db)) -> list[models.AnomalyConfig]:
    stmt = select(models.AnomalyConfig)
    if table_id is not None:
        stmt = stmt.where(models.AnomalyConfig.table_id == table_id)
    return db.execute(stmt).scalars().all()


@router.patch("/{config_id}", response_model=AnomalyConfigRead)
def update_config(config_id: uuid.UUID, body: AnomalyConfigUpdate,
                  db: Session = Depends(get_db)) -> models.AnomalyConfig:
    config = db.get(models.AnomalyConfig, config_id)
    if config is None:
        raise HTTPException(404, "config not found")
    at = anomaly_registry.get(config.anomaly_type)
    updates = body.model_dump(exclude_unset=True)
    if "params" in updates and updates["params"] is not None and at is not None:
        try:
            at.params_model(**updates["params"])
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(422, f"invalid params: {exc}") from exc
    for key, value in updates.items():
        setattr(config, key, value)
    db.commit()
    db.refresh(config)
    return config


@router.delete("/{config_id}", status_code=204)
def delete_config(config_id: uuid.UUID, db: Session = Depends(get_db)) -> None:
    config = db.get(models.AnomalyConfig, config_id)
    if config is None:
        raise HTTPException(404, "config not found")
    db.delete(config)
    db.commit()
