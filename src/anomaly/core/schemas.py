"""Pydantic API schemas (request/response). Separate from ORM models.

``schema`` is exposed under its natural name via an alias (the field is called
``db_schema`` internally to avoid shadowing BaseModel internals).
"""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field

_ORM = ConfigDict(from_attributes=True, populate_by_name=True)


# --- sources ---------------------------------------------------------------
class SourceCreate(BaseModel):
    name: str
    type: str
    config: dict[str, Any] = Field(default_factory=dict)
    secret_ref: Optional[str] = None
    enabled: bool = True


class SourceRead(BaseModel):
    model_config = _ORM
    id: uuid.UUID
    name: str
    type: str
    config: dict[str, Any]
    enabled: bool
    created_at: datetime
    updated_at: datetime


# --- monitored tables ------------------------------------------------------
class MonitoredTableCreate(BaseModel):
    model_config = ConfigDict(populate_by_name=True)
    source_id: uuid.UUID
    database: str
    db_schema: str = Field(alias="schema")
    table_name: str
    enabled: bool = True
    labels: dict[str, Any] = Field(default_factory=dict)
    owner_email: Optional[str] = None


class MonitoredTableRead(BaseModel):
    model_config = _ORM
    id: uuid.UUID
    source_id: uuid.UUID
    database: str
    db_schema: str = Field(alias="schema", serialization_alias="schema")
    table_name: str
    enabled: bool
    labels: dict[str, Any]
    owner_email: Optional[str] = None


# --- anomaly configs -------------------------------------------------------
class AnomalyConfigCreate(BaseModel):
    table_id: uuid.UUID
    anomaly_type: str
    name: Optional[str] = None                     # defaults to anomaly_type
    enabled: bool = True
    detection_method: Optional[str] = None         # connector-declared; defaults to 'metadata'
    schedule: Optional[dict[str, Any]] = None
    params: Optional[dict[str, Any]] = None
    severity_bands: Optional[list[dict[str, Any]]] = None
    alert_severities: Optional[list[str]] = None
    requires_data_access: bool = False
    retention_days: Optional[int] = None


class AnomalyConfigUpdate(BaseModel):
    enabled: Optional[bool] = None
    schedule: Optional[dict[str, Any]] = None
    params: Optional[dict[str, Any]] = None
    severity_bands: Optional[list[dict[str, Any]]] = None
    alert_severities: Optional[list[str]] = None
    retention_days: Optional[int] = None


class AnomalyConfigRead(BaseModel):
    model_config = _ORM
    id: uuid.UUID
    table_id: uuid.UUID
    anomaly_type: str
    name: str
    enabled: bool
    detection_method: str
    config_source: str
    schedule: Optional[dict[str, Any]]
    params: Optional[dict[str, Any]]
    severity_bands: Optional[list[dict[str, Any]]]
    alert_severities: Optional[list[str]]
    requires_data_access: bool
    retention_days: Optional[int]


# --- results ---------------------------------------------------------------
class AnomalyResultRead(BaseModel):
    model_config = _ORM
    id: uuid.UUID
    table_id: Optional[uuid.UUID]
    anomaly_config_id: Optional[uuid.UUID]
    anomaly_type: str
    detected_at: datetime
    window_start: Optional[datetime]
    window_end: Optional[datetime]
    status: str
    severity: str
    score: Optional[float]
    metric: Optional[str]
    observed_value: Optional[float]
    expected_value: Optional[float]
    expected_low: Optional[float]
    expected_high: Optional[float]
    deviation: Optional[float]
    deviation_pct: Optional[float]
    direction: Optional[str]
    message: Optional[str]
    details: Optional[dict[str, Any]]


# --- capabilities ----------------------------------------------------------
class CapabilityRead(BaseModel):
    source_type: str
    supported_anomaly_types: list[str]
