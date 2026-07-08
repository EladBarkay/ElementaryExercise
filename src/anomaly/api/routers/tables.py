"""Monitored tables CRUD."""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from anomaly.core import models
from anomaly.core.db import get_db
from anomaly.core.schemas import MonitoredTableCreate, MonitoredTableRead

router = APIRouter(prefix="/tables", tags=["tables"])


@router.post("", response_model=MonitoredTableRead, status_code=201)
def create_table(body: MonitoredTableCreate, db: Session = Depends(get_db)) -> models.MonitoredTable:
    if db.get(models.Source, body.source_id) is None:
        raise HTTPException(404, "source not found")
    table = models.MonitoredTable(
        source_id=body.source_id, database=body.database, schema=body.db_schema,
        table_name=body.table_name, enabled=body.enabled, labels=body.labels,
        owner_email=body.owner_email,
    )
    db.add(table)
    db.commit()
    db.refresh(table)
    return table


@router.get("", response_model=list[MonitoredTableRead])
def list_tables(db: Session = Depends(get_db)) -> list[models.MonitoredTable]:
    return db.execute(select(models.MonitoredTable)).scalars().all()


@router.get("/{table_id}", response_model=MonitoredTableRead)
def get_table(table_id: uuid.UUID, db: Session = Depends(get_db)) -> models.MonitoredTable:
    table = db.get(models.MonitoredTable, table_id)
    if table is None:
        raise HTTPException(404, "table not found")
    return table


@router.delete("/{table_id}", status_code=204)
def delete_table(table_id: uuid.UUID, db: Session = Depends(get_db)) -> None:
    table = db.get(models.MonitoredTable, table_id)
    if table is None:
        raise HTTPException(404, "table not found")
    db.delete(table)
    db.commit()
