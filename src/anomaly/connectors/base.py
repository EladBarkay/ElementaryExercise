"""Connector ABC — the per-database adapter boundary.

A Connector handles connection + metadata access for one database type, and
*additionally* implements the anomaly capability interfaces it can support
(SupportsFreshness, SupportsVolume, ...). It is deliberately source-agnostic:
nothing above this layer knows it is talking to Snowflake.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from anomaly.core.types import TableMetadata, TableRef


class Connector(ABC):
    """Base contract every database connector satisfies."""

    #: registry key — subclasses set this (e.g. "snowflake")
    source_type: str = ""

    def __init__(self, config: dict[str, Any] | None = None):
        self.config = config or {}

    # -- connection lifecycle -------------------------------------------------
    @abstractmethod
    def connect(self) -> None: ...

    @abstractmethod
    def close(self) -> None: ...

    def __enter__(self) -> "Connector":
        self.connect()
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # -- metadata access ------------------------------------------------------
    @abstractmethod
    def list_tables(self, database: str, schema: str) -> list[str]: ...

    @abstractmethod
    def get_metadata(self, table: TableRef) -> TableMetadata: ...

    def discover_metadata(self, table: TableRef) -> dict[str, Any]:
        """Optional: report what extra metadata this source exposes (and what
        access failed). Default: nothing discovered."""
        return {}

    def get_schema_signature(self, table: TableRef) -> list[dict[str, Any]] | None:
        """Optional: return the table's column signature as a normalized, ordered
        list of ``{"name","type"}`` dicts (metadata-only, no customer data).

        Used by the scanner to snapshot schema and drive schema_drift detection.
        Default ``None`` — connectors that don't expose column metadata are left
        unaffected (no snapshots recorded, schema_drift stays INSUFFICIENT_DATA).
        """
        return None

    # -- detection methods ----------------------------------------------------
    def supported_methods(self, anomaly_type: str) -> set[str]:
        """Measurement methods this connector can use for an anomaly type
        (cost/precision trade-off; see the design doc). Default: metadata only.
        Overridden per connector as richer methods are implemented."""
        return {"metadata"}
