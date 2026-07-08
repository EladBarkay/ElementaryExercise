"""Core domain types — plain dataclasses/enums shared across layers.

Deliberately free of any DB or connector dependency so detection code stays
pure and unit-testable. Persistence shapes live in ``models.py``; these are
the in-memory contracts that flow between connectors, detection, and the
scanner.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Optional


class Severity(str, Enum):
    """Ordered least→most severe. ``normal`` means no alert-worthy anomaly."""
    NORMAL = "normal"
    WARNING = "warning"
    ERROR = "error"
    FATAL = "fatal"


class ResultStatus(str, Enum):
    OK = "ok"                          # evaluated, within normal range
    ANOMALY = "anomaly"                # evaluated, anomalous
    INSUFFICIENT_DATA = "insufficient_data"  # not enough history to decide
    UNSUPPORTED = "unsupported"        # connector lacks this anomaly's interface
    ERROR = "error"                    # evaluation raised


class Direction(str, Enum):
    DROP = "drop"
    SPIKE = "spike"
    STALE = "stale"
    GAP = "gap"
    NONE = "none"


@dataclass(frozen=True)
class TableRef:
    """Identifies a table within a source. ``table_id`` links back to config."""
    database: str
    schema: str
    table_name: str
    table_id: Optional[str] = None

    @property
    def fqn(self) -> str:
        return f"{self.database}.{self.schema}.{self.table_name}"


@dataclass
class TableMetadata:
    """Point-in-time metadata for a table. Source-specific fields go in ``extra``."""
    row_count: Optional[int] = None
    size_bytes: Optional[int] = None
    last_altered: Optional[datetime] = None
    last_ddl: Optional[datetime] = None
    created: Optional[datetime] = None
    table_type: Optional[str] = None
    retention_time: Optional[int] = None
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class MetricPoint:
    observed_at: datetime
    value: Optional[float]


@dataclass
class SchemaSnapshotPoint:
    """A point-in-time column signature for a table. ``columns`` is the
    normalized, ordered signature (list of ``{"name","type"}`` dicts) captured
    when the schema changed — see the ``schema_snapshots`` table."""
    observed_at: datetime
    columns: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class HistoryView:
    """Read-only view of a table's stored history, handed to a connector's
    capability method. Lets the connector compute a signal from history the
    scanner already collected — or ignore it and query its own source. Keeps
    the capability interfaces free of any DB dependency.
    """
    change_timestamps: list[datetime] = field(default_factory=list)
    latest_metadata: Optional["TableMetadata"] = None
    now: Optional[datetime] = None
    # Ordered oldest→newest column signatures; schema_drift compares the two
    # most recent to diff added/removed/type-changed columns.
    schema_snapshots: list[SchemaSnapshotPoint] = field(default_factory=list)
    _series: dict[str, list[MetricPoint]] = field(default_factory=dict)

    def series(self, metric: str) -> list[MetricPoint]:
        return self._series.get(metric, [])

    def values(self, metric: str) -> list[float]:
        return [p.value for p in self._series.get(metric, []) if p.value is not None]

    def add_series(self, metric: str, points: list[MetricPoint]) -> None:
        self._series[metric] = points


@dataclass
class DetectionSignal:
    """Normalized detector output — the boundary between per-DB measuring and
    the shared severity mapping.

    A connector's capability method (e.g. ``collect_volume``) returns one of
    these; ``severity.py`` maps ``score`` → a ``Severity`` using configured
    bands. Everything needed for an *indicative* result is captured here so the
    connector never touches persistence.
    """
    status: ResultStatus
    metric: str                                   # WHAT: row_count | staleness_seconds | ...
    score: Optional[float] = None                 # continuous significance (e.g. modified z-score)
    observed_value: Optional[float] = None        # ACTUAL
    expected_value: Optional[float] = None        # EXPECTED / baseline
    expected_low: Optional[float] = None
    expected_high: Optional[float] = None
    deviation: Optional[float] = None
    deviation_pct: Optional[float] = None
    direction: Direction = Direction.NONE
    window_start: Optional[datetime] = None       # WHERE (in time) analysis begins
    window_end: Optional[datetime] = None
    baseline: dict[str, Any] = field(default_factory=dict)  # reproducibility
    message: Optional[str] = None                 # human-readable summary line
    details: dict[str, Any] = field(default_factory=dict)   # type/connector extras
    error: Optional[str] = None
