"""Read anomaly results + metric history."""
from __future__ import annotations

import uuid
from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from anomaly.core import models
from anomaly.core.db import get_db
from anomaly.core.schemas import AnomalyResultRead

router = APIRouter(prefix="/results", tags=["results"])


@router.get("", response_model=list[AnomalyResultRead])
def list_results(
    table_id: Optional[uuid.UUID] = None,
    status: Optional[str] = None,
    severity: Optional[str] = None,
    anomaly_type: Optional[str] = None,
    limit: int = Query(default=100, le=1000),
    db: Session = Depends(get_db),
) -> list[models.AnomalyResult]:
    stmt = select(models.AnomalyResult).order_by(models.AnomalyResult.detected_at.desc())
    if table_id is not None:
        stmt = stmt.where(models.AnomalyResult.table_id == table_id)
    if status is not None:
        stmt = stmt.where(models.AnomalyResult.status == status)
    if severity is not None:
        stmt = stmt.where(models.AnomalyResult.severity == severity)
    if anomaly_type is not None:
        stmt = stmt.where(models.AnomalyResult.anomaly_type == anomaly_type)
    return db.execute(stmt.limit(limit)).scalars().all()
