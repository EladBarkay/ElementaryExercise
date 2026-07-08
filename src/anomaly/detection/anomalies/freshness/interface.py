"""Freshness anomaly — capability contract + params.

Freshness = refresh-cadence detection. The interface method is where the
DB-specific approach lives; for Snowflake it reads change events derived from
LAST_ALTERED transitions (metadata-only, no customer data queried).
"""
from __future__ import annotations

from typing import Literal, Optional, Protocol, runtime_checkable

from pydantic import BaseModel, Field

from anomaly.core.types import DetectionSignal, HistoryView, TableRef


class FreshnessParams(BaseModel):
    method: Literal["cadence_mad"] = "cadence_mad"
    min_events: int = Field(default=5, ge=2)
    lookback: str = "P30D"                          # ISO-8601 duration
    expected_cadence_seconds: Optional[float] = None  # override inferred cadence
    grace_period_seconds: float = 0.0               # tolerance past cadence before flagging stale
    detection_method: str = "metadata"              # connector-declared; only metadata implemented
    z_threshold: float = 3.5


@runtime_checkable
class SupportsFreshness(Protocol):
    def collect_freshness(
        self, table: TableRef, params: FreshnessParams, history: HistoryView
    ) -> DetectionSignal: ...
