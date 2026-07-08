"""Celery tasks: poll_metadata, run_interval_anomalies, detect, dispatch_alerts, cleanup."""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from anomaly.core import models
from anomaly.core.db import session_scope
from anomaly.core.types import ResultStatus, Severity
from anomaly.detection.anomalies import base as anomaly_registry
from anomaly.detection.severity import is_alertable
from anomaly.scanner.celery_app import celery_app
from anomaly.scanner.engine import detect_for_config, get_connector, table_ref

log = logging.getLogger(__name__)

# Anomaly types whose on-change trigger is a *schema-signature* change rather
# than a LAST_ALTERED (data/DDL) change. They are enqueued from the schema
# snapshot path, so a row-level change doesn't spuriously re-run schema-drift
# detection (and vice-versa). Kept in one place; both enqueue paths reference it.
_SCHEMA_TRIGGERED = {"schema_drift"}


def _to_epoch(dt: datetime | None) -> float | None:
    return dt.timestamp() if dt else None


@celery_app.task(name="anomaly.scanner.tasks.poll_metadata")
def poll_metadata() -> dict:
    """Snapshot metadata for every enabled table; record metric_history and,
    on a LAST_ALTERED change, a change_event + enqueue on-change anomalies."""
    now = datetime.now(timezone.utc)
    polled = 0
    changes = 0
    schema_changes = 0
    with session_scope() as session:
        sources = session.execute(
            select(models.Source).where(models.Source.enabled.is_(True))
        ).scalars().all()

        for source in sources:
            run = models.ScanRun(source_id=source.id, status="running")
            session.add(run)
            session.flush()
            connector = get_connector(source)
            try:
                connector.connect()
                tables = [t for t in source.tables if t.enabled]
                for table in tables:
                    meta = connector.get_metadata(table_ref(table))
                    polled += 1
                    # metric history snapshots
                    for metric, value in (
                        ("row_count", meta.row_count),
                        ("size_bytes", meta.size_bytes),
                        ("last_altered_epoch", _to_epoch(meta.last_altered)),
                    ):
                        session.add(models.MetricHistory(
                            run_id=run.id, table_id=table.id, metric=metric,
                            observed_at=now,
                            value=float(value) if value is not None else None,
                        ))

                    if _detect_change(session, table, meta.last_altered, now):
                        changes += 1
                        # LAST_ALTERED change → on-change types EXCEPT the ones
                        # driven by schema signatures.
                        _enqueue_on_change(session, table, exclude=_SCHEMA_TRIGGERED)

                    # schema-signature snapshot + on-change trigger (metadata only)
                    if _detect_schema_change(session, table, connector,
                                             table_ref(table), now):
                        schema_changes += 1
                        _enqueue_on_change(session, table, only=_SCHEMA_TRIGGERED)

                run.status = "ok"
                run.tables_scanned = len(tables)
            except Exception as exc:  # noqa: BLE001
                run.status = "error"
                run.error = str(exc)[:1000]
                log.exception("poll_metadata failed for source %s", source.name)
            finally:
                run.finished_at = datetime.now(timezone.utc)
                connector.close()
    return {"polled": polled, "changes": changes, "schema_changes": schema_changes}


def _detect_change(session, table, new_last_altered, now) -> bool:
    """Compare LAST_ALTERED to the previous observation; record a change_event
    on a transition. Returns True if a change was recorded."""
    if new_last_altered is None:
        return False
    prev = session.execute(
        select(models.ChangeEvent.new_last_altered)
        .where(models.ChangeEvent.table_id == table.id)
        .order_by(models.ChangeEvent.detected_at.desc())
        .limit(1)
    ).scalar_one_or_none()

    if prev is not None and prev == new_last_altered:
        return False  # no change since last recorded

    delta = (new_last_altered - prev).total_seconds() if prev else None
    session.add(models.ChangeEvent(
        table_id=table.id, prev_last_altered=prev, new_last_altered=new_last_altered,
        detected_at=now, delta_seconds=delta,
    ))
    return True


def _detect_schema_change(session, table, connector, tref, now) -> bool:
    """Snapshot the table's column signature; record a new schema_snapshots row
    on the first observation or when the signature changed. Returns True if a
    snapshot was written (i.e. detection should run). No-op (returns False) for
    connectors that don't expose a signature."""
    signature = connector.get_schema_signature(tref)
    if signature is None:
        return False  # connector doesn't support schema signatures — unaffected
    prev = session.execute(
        select(models.SchemaSnapshot.columns)
        .where(models.SchemaSnapshot.table_id == table.id)
        .order_by(models.SchemaSnapshot.observed_at.desc())
        .limit(1)
    ).scalar_one_or_none()

    if prev is not None and prev == signature:
        return False  # no structural change since last snapshot

    session.add(models.SchemaSnapshot(
        table_id=table.id, observed_at=now, columns=signature,
    ))
    return True


def _enqueue_on_change(session, table, only=None, exclude=None) -> None:
    """Enqueue detection for the table's enabled on_change configs.

    ``only`` / ``exclude`` filter by anomaly_type so distinct triggers (a
    LAST_ALTERED change vs a schema-signature change) enqueue only the configs
    that respond to them — avoiding over-enqueuing unrelated on_change types."""
    for config in table.anomaly_configs:
        if not config.enabled:
            continue
        if only is not None and config.anomaly_type not in only:
            continue
        if exclude is not None and config.anomaly_type in exclude:
            continue
        at = anomaly_registry.get(config.anomaly_type)
        kind = (config.schedule or {}).get("kind") or (at.schedule_kind if at else None)
        if kind == "on_change":
            detect.delay(str(config.id))


@celery_app.task(name="anomaly.scanner.tasks.run_interval_anomalies")
def run_interval_anomalies() -> dict:
    """Enqueue detection for interval configs that are DUE.

    Each config carries its own next_run_at; we enqueue only those due now and
    immediately push next_run_at forward by the config's interval. This honors
    per-config cadence and doubles as dedup (the next beat tick won't re-enqueue
    a config that isn't due yet)."""
    now = datetime.now(timezone.utc)
    enqueued = 0
    with session_scope() as session:
        configs = session.execute(
            select(models.AnomalyConfig).where(models.AnomalyConfig.enabled.is_(True))
        ).scalars().all()
        for config in configs:
            at = anomaly_registry.get(config.anomaly_type)
            schedule = config.schedule
            if schedule is None:
                default = session.get(models.AnomalyTypeDefault, config.anomaly_type)
                schedule = default.schedule if default else None
            kind = (schedule or {}).get("kind") or (at.schedule_kind if at else None)
            if kind != "interval":
                continue
            if config.next_run_at is not None and config.next_run_at > now:
                continue  # not due yet
            interval = (schedule or {}).get("interval_seconds") or 300
            config.next_run_at = now + timedelta(seconds=interval)
            detect.delay(str(config.id))
            enqueued += 1
    return {"enqueued": enqueued}


@celery_app.task(name="anomaly.scanner.tasks.detect", bind=True,
                 autoretry_for=(Exception,), max_retries=3, retry_backoff=True,
                 retry_backoff_max=60)
def detect(self, config_id: str) -> dict:
    """Evaluate one anomaly config, persist the result, dispatch alert if due.

    Detection errors are recorded as error results by the engine (not raised);
    autoretry here covers transient infrastructure failures (DB/broker) only."""
    with session_scope() as session:
        config = session.get(models.AnomalyConfig, config_id)
        if config is None or not config.enabled:
            return {"skipped": True}
        result = detect_for_config(session, config)
        session.flush()
        result_id = str(result.id)
        status = result.status
        severity = result.severity
        effective_alerts = config.alert_severities
        if effective_alerts is None:
            at = anomaly_registry.get(config.anomaly_type)
            defaults = session.get(models.AnomalyTypeDefault, config.anomaly_type)
            effective_alerts = (defaults.alert_severities if defaults
                                else (at.alert_severities if at else None))

        should_alert = (
            status == ResultStatus.ANOMALY.value
            and is_alertable(Severity(severity), effective_alerts)
        )

    if should_alert:
        dispatch_alerts.delay(result_id)
    return {"result_id": result_id, "status": status, "severity": severity,
            "alerted": should_alert}


@celery_app.task(name="anomaly.scanner.tasks.dispatch_alerts")
def dispatch_alerts(result_id: str) -> dict:
    """Produce an alert to the Kafka topic for an anomalous result."""
    from anomaly.alerting.producer import produce_alert

    with session_scope() as session:
        # AnomalyResult has a composite PK (id, detected_at); look up by id.
        result = session.execute(
            select(models.AnomalyResult).where(models.AnomalyResult.id == result_id)
        ).scalars().first()
        if result is None:
            return {"skipped": True}
        record = produce_alert(session, result)
    return {"alert_id": str(record.id) if record else None}


@celery_app.task(name="anomaly.scanner.tasks.cleanup")
def cleanup() -> dict:
    """Enforce per-config retention on results + history."""
    now = datetime.now(timezone.utc)
    deleted = 0
    with session_scope() as session:
        # default retention when a config doesn't set one
        default_days = 30
        cutoff = now - timedelta(days=default_days)
        deleted += session.query(models.AnomalyResult).filter(
            models.AnomalyResult.detected_at < cutoff
        ).delete(synchronize_session=False)
        deleted += session.query(models.MetricHistory).filter(
            models.MetricHistory.observed_at < cutoff
        ).delete(synchronize_session=False)
    return {"deleted": deleted}
