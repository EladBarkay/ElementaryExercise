"""SQLAlchemy ORM models — config tables + results/history tables.

Design goals (see ROADMAP "Data models"):
  * source-agnostic  — source-specific detail lives in ``jsonb`` columns
  * config-light     — only overrides stored; defaults merged at scan time
  * type-extensible  — per-type ``params``/``severity_bands`` are jsonb, so a
                       new anomaly type adds no columns
  * indicative       — where/what/expected-vs-actual/significance are first-class

Hypertables (metric_history, anomaly_results) use a composite PK that includes
the time column, as TimescaleDB requires the partition column in every unique
index. The migration converts them with ``create_hypertable``.
"""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    ARRAY,
    Boolean,
    DateTime,
    Double,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


def _uuid_pk() -> Mapped[uuid.UUID]:
    return mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


# ---------------------------------------------------------------------------
# A. Configuration models
# ---------------------------------------------------------------------------
class Source(Base, TimestampMixin):
    """A connection target. ``type`` selects the Connector; the connector's
    implemented capability interfaces define the source's supported anomalies."""
    __tablename__ = "sources"

    id: Mapped[uuid.UUID] = _uuid_pk()
    name: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    type: Mapped[str] = mapped_column(Text, nullable=False)  # snowflake | bigquery | ...
    config: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default=text("'{}'"))
    secret_ref: Mapped[str | None] = mapped_column(Text)  # env var / path — never the secret
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))

    tables: Mapped[list["MonitoredTable"]] = relationship(
        back_populates="source", cascade="all, delete-orphan"
    )


class MonitoredTable(Base, TimestampMixin):
    __tablename__ = "monitored_tables"
    __table_args__ = (
        UniqueConstraint("source_id", "database", "schema", "table_name",
                         name="uq_monitored_table"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    source_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("sources.id", ondelete="CASCADE"), nullable=False, index=True
    )
    database: Mapped[str] = mapped_column(Text, nullable=False)
    schema: Mapped[str] = mapped_column(Text, nullable=False)
    table_name: Mapped[str] = mapped_column(Text, nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    labels: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default=text("'{}'"))
    owner_email: Mapped[str | None] = mapped_column(Text)  # for alert routing

    source: Mapped["Source"] = relationship(back_populates="tables")
    anomaly_configs: Mapped[list["AnomalyConfig"]] = relationship(
        back_populates="table", cascade="all, delete-orphan"
    )


class AnomalyConfig(Base, TimestampMixin):
    """One row per (table, anomaly instance). Multiple of the same type allowed
    via ``name``. Validated at create/update: (anomaly_type × source.type) must
    be supported by the connector, else 400."""
    __tablename__ = "anomaly_configs"
    __table_args__ = (
        UniqueConstraint("table_id", "name", name="uq_anomaly_config_name"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    table_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("monitored_tables.id", ondelete="CASCADE"), nullable=False, index=True
    )
    anomaly_type: Mapped[str] = mapped_column(Text, nullable=False)  # freshness | volume | ...
    name: Mapped[str] = mapped_column(Text, nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    schedule: Mapped[dict | None] = mapped_column(JSONB)          # {kind:"interval",...}|{kind:"on_change"}
    params: Mapped[dict | None] = mapped_column(JSONB)            # type-specific; nulls fall back to defaults
    severity_bands: Mapped[list | None] = mapped_column(JSONB)    # ordered score→level rules
    alert_severities: Mapped[list[str] | None] = mapped_column(ARRAY(Text))  # levels pushed to Kafka
    requires_data_access: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    retention_days: Mapped[int | None] = mapped_column(Integer)
    # Per-config scheduling: when the next interval run is due (set by the
    # scanner after each enqueue). NULL = due now / never run.
    next_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    # Which measurement approach the connector should use (connector-declared).
    detection_method: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'metadata'"))
    # Provenance of the effective config: 'auto' (inferred at run time) vs
    # 'user' (explicit overrides supplied). No inferred values are persisted.
    config_source: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'auto'"))

    table: Mapped["MonitoredTable"] = relationship(back_populates="anomaly_configs")


class AnomalyTypeDefault(Base, TimestampMixin):
    """Global per-type defaults merged beneath every config. Seeded from the
    anomaly types' declared defaults; editable via API."""
    __tablename__ = "anomaly_type_defaults"

    anomaly_type: Mapped[str] = mapped_column(Text, primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    schedule: Mapped[dict | None] = mapped_column(JSONB)
    params: Mapped[dict | None] = mapped_column(JSONB)
    severity_bands: Mapped[list | None] = mapped_column(JSONB)
    alert_severities: Mapped[list[str] | None] = mapped_column(ARRAY(Text))
    retention_days: Mapped[int | None] = mapped_column(Integer)


# ---------------------------------------------------------------------------
# B. Result / record model — hypertable on detected_at
# ---------------------------------------------------------------------------
class AnomalyResult(Base):
    """One row per evaluation (we store every evaluation). The record the user
    reads. Composite PK includes the hypertable time column."""
    __tablename__ = "anomaly_results"

    # Composite PK: both columns are real PK columns so the DDL emits
    # PRIMARY KEY (id, detected_at) — TimescaleDB requires the partition column
    # (detected_at) in every unique index, and id keeps rows addressable.
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    detected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), primary_key=True, nullable=False
    )

    run_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), index=True)
    table_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), index=True)
    anomaly_config_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), index=True)
    anomaly_type: Mapped[str] = mapped_column(Text, nullable=False)

    window_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    window_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(Text, nullable=False)   # ok|anomaly|insufficient_data|unsupported|error
    severity: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'normal'"))
    score: Mapped[float | None] = mapped_column(Double)
    metric: Mapped[str | None] = mapped_column(Text)            # WHAT
    observed_value: Mapped[float | None] = mapped_column(Double)   # ACTUAL
    expected_value: Mapped[float | None] = mapped_column(Double)   # EXPECTED
    expected_low: Mapped[float | None] = mapped_column(Double)
    expected_high: Mapped[float | None] = mapped_column(Double)
    deviation: Mapped[float | None] = mapped_column(Double)
    deviation_pct: Mapped[float | None] = mapped_column(Double)
    direction: Mapped[str | None] = mapped_column(Text)
    baseline: Mapped[dict | None] = mapped_column(JSONB)        # reproducibility
    message: Mapped[str | None] = mapped_column(Text)
    details: Mapped[dict | None] = mapped_column(JSONB)
    error: Mapped[str | None] = mapped_column(Text)


# ---------------------------------------------------------------------------
# C. Supporting / history models
# ---------------------------------------------------------------------------
class ScanRun(Base):
    __tablename__ = "scan_runs"

    id: Mapped[uuid.UUID] = _uuid_pk()
    source_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), index=True)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'running'"))
    tables_scanned: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    evaluations: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    anomalies: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    error: Mapped[str | None] = mapped_column(Text)


class MetricHistory(Base):
    """Raw metric snapshots — the history detection reads. Hypertable on
    observed_at."""
    __tablename__ = "metric_history"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    observed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), primary_key=True, nullable=False
    )

    run_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    table_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    metric: Mapped[str] = mapped_column(Text, nullable=False)   # row_count|size_bytes|last_altered_epoch
    value: Mapped[float | None] = mapped_column(Double)


class SchemaSnapshot(Base):
    """Point-in-time column signature — the history schema_drift reads. A new
    row is written only when the signature *changes* (see poll_metadata), so
    volume is tiny; this is a plain table, NOT a hypertable."""
    __tablename__ = "schema_snapshots"

    id: Mapped[uuid.UUID] = _uuid_pk()
    observed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
    table_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    # normalized, ordered signature: [{"name": ..., "type": ...}, ...]
    columns: Mapped[list] = mapped_column(JSONB, nullable=False)


class ChangeEvent(Base):
    __tablename__ = "change_events"

    id: Mapped[uuid.UUID] = _uuid_pk()
    table_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    prev_last_altered: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    new_last_altered: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    detected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False, index=True
    )
    delta_seconds: Mapped[float | None] = mapped_column(Double)


class Alert(Base):
    __tablename__ = "alerts"

    id: Mapped[uuid.UUID] = _uuid_pk()
    anomaly_result_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), index=True)
    table_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), index=True)
    severity: Mapped[str] = mapped_column(Text, nullable=False)
    topic: Mapped[str | None] = mapped_column(Text)
    partition: Mapped[int | None] = mapped_column(Integer)
    offset: Mapped[int | None] = mapped_column("offset", Integer)
    payload: Mapped[dict | None] = mapped_column(JSONB)
    produced_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'produced'"))
