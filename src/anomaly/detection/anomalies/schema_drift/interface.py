"""Schema-drift anomaly — capability contract + params.

Schema drift = structural change to a table: columns added, removed, or
type-changed. It is metadata-only — for Snowflake the signature comes from
INFORMATION_SCHEMA.COLUMNS (COLUMN_NAME, DATA_TYPE); customer row data is never
queried. The signal is built by diffing the two most recent column signatures
the scanner already snapshotted into ``schema_snapshots``.
"""
from __future__ import annotations

from typing import Protocol, runtime_checkable

from pydantic import BaseModel

from anomaly.core.types import DetectionSignal, HistoryView, TableRef


class SchemaDriftParams(BaseModel):
    detection_method: str = "metadata"      # connector-declared; only metadata implemented
    # Which kinds of structural change count toward an anomaly. Turn off a kind
    # (e.g. additive-only rollouts) to stop it firing without silencing others.
    count_added: bool = True
    count_removed: bool = True
    count_type_changed: bool = True
    # Removed + type-changed columns are treated as *breaking* (they can break
    # downstream readers); an anomaly fires when the weighted change score
    # clears this, or a breaking change is present (see severity or_abs guard).
    min_score: float = 1.0


@runtime_checkable
class SupportsSchemaDrift(Protocol):
    def collect_schema_drift(
        self, table: TableRef, params: SchemaDriftParams, history: HistoryView
    ) -> DetectionSignal: ...
