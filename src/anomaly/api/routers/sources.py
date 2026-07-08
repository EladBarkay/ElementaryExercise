"""Sources CRUD + per-source capabilities."""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from anomaly.connectors.registry import get_connector_class, supported_anomaly_types
from anomaly.core import models
from anomaly.core.db import get_db
from anomaly.core.schemas import CapabilityRead, SourceCreate, SourceRead

router = APIRouter(prefix="/sources", tags=["sources"])


@router.post("", response_model=SourceRead, status_code=201)
def create_source(body: SourceCreate, db: Session = Depends(get_db)) -> models.Source:
    if get_connector_class(body.type) is None:
        raise HTTPException(400, f"no connector for source type {body.type!r}")
    source = models.Source(**body.model_dump())
    db.add(source)
    db.commit()
    db.refresh(source)
    return source


@router.get("", response_model=list[SourceRead])
def list_sources(db: Session = Depends(get_db)) -> list[models.Source]:
    return db.execute(select(models.Source)).scalars().all()


@router.get("/{source_id}/capabilities", response_model=CapabilityRead)
def source_capabilities(source_id: uuid.UUID, db: Session = Depends(get_db)) -> CapabilityRead:
    source = db.get(models.Source, source_id)
    if source is None:
        raise HTTPException(404, "source not found")
    cls = get_connector_class(source.type)
    if cls is None:
        raise HTTPException(400, f"no connector for source type {source.type!r}")
    connector = cls(config=source.config or {})
    return CapabilityRead(
        source_type=source.type,
        supported_anomaly_types=supported_anomaly_types(connector),
    )
