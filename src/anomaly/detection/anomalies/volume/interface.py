"""Volume anomaly — capability contract + params.

Volume = row-count-over-time detection. For Snowflake this reads ROW_COUNT
from INFORMATION_SCHEMA metadata (no customer data queried); the signal is
built from the accumulated metric_history.
"""
from __future__ import annotations

from typing import Literal, Protocol, runtime_checkable

from pydantic import BaseModel, Field

from anomaly.core.types import DetectionSignal, HistoryView, TableRef


class VolumeBaseline(BaseModel):
    window: str = "P30D"           # ISO-8601 duration of the baseline window
    min_samples: int = Field(default=7, ge=2)


class VolumeParams(BaseModel):
    method: Literal["median_mad"] = "median_mad"
    baseline: VolumeBaseline = Field(default_factory=VolumeBaseline)
    direction: Literal["both", "drop", "spike"] = "both"
    seasonality: Literal["none"] = "none"
    detection_method: str = "metadata"              # connector-declared; only metadata implemented
    z_threshold: float = 3.5


@runtime_checkable
class SupportsVolume(Protocol):
    def collect_volume(
        self, table: TableRef, params: VolumeParams, history: HistoryView
    ) -> DetectionSignal: ...
