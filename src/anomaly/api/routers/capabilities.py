"""Capability introspection by source type (no live connection needed)."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException

from anomaly.connectors.registry import get_connector_class, supported_anomaly_types
from anomaly.core.schemas import CapabilityRead

router = APIRouter(prefix="/capabilities", tags=["capabilities"])


@router.get("/{source_type}", response_model=CapabilityRead)
def capabilities_for_type(source_type: str) -> CapabilityRead:
    cls = get_connector_class(source_type)
    if cls is None:
        raise HTTPException(404, f"no connector for source type {source_type!r}")
    return CapabilityRead(
        source_type=source_type,
        supported_anomaly_types=supported_anomaly_types(cls()),
    )
