"""FUTURE — user-defined custom anomaly (query + parsing).

DESIGN ONLY. NOT implemented and NOT registered. Documented here to prove the
seam: a connector that could safely run user queries would implement
``SupportsCustomQuery``; the anomaly ``params`` would carry the query + a parse
spec. The registry, capability check, params-as-jsonb, and signal/severity
pipeline already accommodate this with no redesign.

See ROADMAP "Custom-anomaly seam" and extra notes.txt.
"""
from __future__ import annotations

from typing import Protocol, runtime_checkable

from pydantic import BaseModel

from anomaly.core.types import DetectionSignal, HistoryView, TableRef


class CustomQueryParams(BaseModel):
    query: str
    parse: dict          # e.g. {"value_path": "...", "metric": "..."}


@runtime_checkable
class SupportsCustomQuery(Protocol):
    def run_custom(
        self, table: TableRef, params: CustomQueryParams, history: HistoryView
    ) -> DetectionSignal: ...
