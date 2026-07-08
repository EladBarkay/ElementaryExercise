"""Scanner engine — orchestration reused by the Celery tasks.

Kept separate from ``tasks.py`` so the detection flow (resolve config → check
capability → build history → collect signal → map severity → persist) is plain
Python that can be driven from a task, the API, or a test.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from anomaly.connectors.base import Connector
from anomaly.connectors.registry import build_connector
from anomaly.core import models
from anomaly.core.types import (
    HistoryView,
    MetricPoint,
    ResultStatus,
    SchemaSnapshotPoint,
    Severity,
    TableMetadata,
    TableRef,
)
from anomaly.detection.anomalies import base as anomaly_registry
from anomaly.detection.effective import resolve_effective
from anomaly.detection.severity import map_severity


def get_connector(source: models.Source) -> Connector:
    return build_connector(source.type, source.config or {})


def table_ref(table: models.MonitoredTable) -> TableRef:
    return TableRef(table.database, table.schema, table.table_name, table_id=str(table.id))


def build_history_view(session: Session, table: models.MonitoredTable,
                       now: datetime | None = None) -> HistoryView:
    """Assemble a HistoryView from stored change_events + metric_history."""
    now = now or datetime.now(timezone.utc)

    changes = session.execute(
        select(models.ChangeEvent.new_last_altered)
        .where(models.ChangeEvent.table_id == table.id)
        .where(models.ChangeEvent.new_last_altered.is_not(None))
        .order_by(models.ChangeEvent.new_last_altered)
    ).scalars().all()

    view = HistoryView(now=now, change_timestamps=list(changes))

    for metric in ("row_count", "size_bytes"):
        rows = session.execute(
            select(models.MetricHistory.observed_at, models.MetricHistory.value)
            .where(models.MetricHistory.table_id == table.id)
            .where(models.MetricHistory.metric == metric)
            .order_by(models.MetricHistory.observed_at)
        ).all()
        view.add_series(metric, [MetricPoint(observed_at=ts, value=v) for ts, v in rows])

    # schema signatures (oldest→newest) — schema_drift diffs the two most recent
    snaps = session.execute(
        select(models.SchemaSnapshot.observed_at, models.SchemaSnapshot.columns)
        .where(models.SchemaSnapshot.table_id == table.id)
        .order_by(models.SchemaSnapshot.observed_at)
    ).all()
    view.schema_snapshots = [
        SchemaSnapshotPoint(observed_at=ts, columns=cols or []) for ts, cols in snaps
    ]

    # latest metadata snapshot (best-effort) for connectors that want it
    latest_rc = view.series("row_count")
    if latest_rc:
        view.latest_metadata = TableMetadata(row_count=int(latest_rc[-1].value)
                                             if latest_rc[-1].value is not None else None)
    return view


def _defaults_row(session: Session, anomaly_type: str) -> dict[str, Any]:
    row = session.get(models.AnomalyTypeDefault, anomaly_type)
    if row is None:
        return {}
    return {
        "enabled": row.enabled, "schedule": row.schedule, "params": row.params,
        "severity_bands": row.severity_bands, "alert_severities": row.alert_severities,
        "retention_days": row.retention_days,
    }


def _config_row(config: models.AnomalyConfig) -> dict[str, Any]:
    return {
        "enabled": config.enabled, "schedule": config.schedule, "params": config.params,
        "severity_bands": config.severity_bands, "alert_severities": config.alert_severities,
        "retention_days": config.retention_days,
    }


def detect_for_config(session: Session, config: models.AnomalyConfig,
                      run_id: Any | None = None,
                      now: datetime | None = None) -> models.AnomalyResult:
    """Run one anomaly config and persist an AnomalyResult. Always writes a row
    (ok / anomaly / insufficient_data / unsupported / error) — we store every
    evaluation."""
    now = now or datetime.now(timezone.utc)
    table = config.table
    source = table.source
    at = anomaly_registry.get(config.anomaly_type)

    result = models.AnomalyResult(
        run_id=run_id, table_id=table.id, anomaly_config_id=config.id,
        anomaly_type=config.anomaly_type, detected_at=now, status=ResultStatus.OK.value,
        severity=Severity.NORMAL.value,
    )

    if at is None:
        result.status = ResultStatus.ERROR.value
        result.error = f"unknown anomaly type {config.anomaly_type!r}"
        session.add(result)
        return result

    connector = get_connector(source)

    # capability check — unsupported when the connector lacks the interface
    if not isinstance(connector, at.interface):
        result.status = ResultStatus.UNSUPPORTED.value
        result.message = (f"{source.type} does not support {config.anomaly_type} "
                          f"(no {at.capability_method})")
        session.add(result)
        return result

    try:
        effective = resolve_effective(_defaults_row(session, config.anomaly_type),
                                      _config_row(config))
        # the connector-declared detection_method (a column) seeds the params
        # so it flows through the unchanged collect_*(table, params, history) API
        params_dict = dict(effective.get("params") or {})
        params_dict.setdefault("detection_method", config.detection_method or "metadata")
        params = at.params_model(**params_dict)
        history = build_history_view(session, table, now=now)
        method = getattr(connector, at.capability_method)
        signal = method(table_ref(table), params, history)

        metrics = dict(signal.details or {})
        if signal.metric is not None and signal.observed_value is not None:
            metrics[signal.metric] = signal.observed_value
        severity = map_severity(signal.score, effective.get("severity_bands"), metrics)

        # copy signal → result row
        result.status = signal.status.value
        result.severity = severity.value if signal.status is ResultStatus.ANOMALY else Severity.NORMAL.value
        result.score = signal.score
        result.metric = signal.metric
        result.observed_value = signal.observed_value
        result.expected_value = signal.expected_value
        result.expected_low = signal.expected_low
        result.expected_high = signal.expected_high
        result.deviation = signal.deviation
        result.deviation_pct = signal.deviation_pct
        result.direction = signal.direction.value
        result.window_start = signal.window_start
        result.window_end = signal.window_end
        result.baseline = signal.baseline
        result.message = signal.message
        result.details = signal.details
    except Exception as exc:  # noqa: BLE001 — record failures as error results
        result.status = ResultStatus.ERROR.value
        result.error = str(exc)[:1000]

    session.add(result)
    return result
