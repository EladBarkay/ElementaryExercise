"""Liveness/readiness."""
from __future__ import annotations

from fastapi import APIRouter
from sqlalchemy import text

from anomaly.core.db import get_engine

router = APIRouter(tags=["health"])


@router.get("/health")
def health() -> dict:
    db_ok = True
    try:
        with get_engine().connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception:  # noqa: BLE001
        db_ok = False
    return {"status": "ok" if db_ok else "degraded", "db": db_ok}
