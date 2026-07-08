"""Kafka/Redpanda alert producer + the external alert contract.

The alert message is self-contained: a downstream alert service needs no DB
lookup to act on it. Topic: ``anomaly.alerts`` (configurable). Key = table id,
so all alerts for a table land on one partition (ordered per table).
"""
from __future__ import annotations

import json
import logging
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from anomaly.core import models
from anomaly.core.config import get_settings

log = logging.getLogger(__name__)
_producer = None


def _iso(dt: datetime | None) -> str | None:
    return dt.isoformat() if dt else None


def build_alert_payload(result: models.AnomalyResult, table: Any, source: Any,
                        alert_id: uuid.UUID) -> dict:
    """Build the self-contained alert contract. ``table``/``source`` supply the
    human-readable identifiers (any object exposing the attributes)."""
    return {
        "alert_id": str(alert_id),
        "result_id": str(result.id),
        "run_id": str(result.run_id) if result.run_id else None,
        "source": getattr(source, "name", None),
        "table": {
            "database": getattr(table, "database", None),
            "schema": getattr(table, "schema", None),
            "name": getattr(table, "table_name", None),
        },
        "anomaly_type": result.anomaly_type,
        "severity": result.severity,
        "score": result.score,
        "metric": result.metric,
        "direction": result.direction,
        "observed": result.observed_value,
        "expected": result.expected_value,
        "expected_range": [result.expected_low, result.expected_high],
        "deviation_pct": result.deviation_pct,
        "window": {"start": _iso(result.window_start), "end": _iso(result.window_end)},
        "message": result.message,
        "owner_email": getattr(table, "owner_email", None),   # alert routing
        "grace_period_applied": bool((getattr(result, "details", None) or {})
                                     .get("grace_period_applied", False)),
        "detected_at": _iso(result.detected_at),
    }


def _get_producer():
    global _producer
    if _producer is None:
        from confluent_kafka import Producer

        s = get_settings()
        _producer = Producer({"bootstrap.servers": s.kafka_bootstrap_servers})
    return _producer


def produce_alert(session: Session, result: models.AnomalyResult) -> models.Alert | None:
    """Produce an alert for an anomalous result and record it in ``alerts``."""
    s = get_settings()
    table = session.get(models.MonitoredTable, result.table_id) if result.table_id else None
    source = None
    if table is not None:
        source = session.get(models.Source, table.source_id)

    alert_id = uuid.uuid4()
    payload = build_alert_payload(result, table, source, alert_id)

    alert = models.Alert(
        id=alert_id, anomaly_result_id=result.id, table_id=result.table_id,
        severity=result.severity, topic=s.kafka_alerts_topic, payload=payload,
        status="produced",
    )

    delivery: dict[str, Any] = {}

    def _on_delivery(err, msg):
        if err is not None:
            delivery["error"] = str(err)
        else:
            delivery["partition"] = msg.partition()
            delivery["offset"] = msg.offset()

    try:
        producer = _get_producer()
        producer.produce(
            s.kafka_alerts_topic,
            key=str(result.table_id) if result.table_id else None,
            value=json.dumps(payload).encode("utf-8"),
            on_delivery=_on_delivery,
        )
        producer.flush(10)
        if "error" in delivery:
            alert.status = "failed"
        else:
            alert.partition = delivery.get("partition")
            alert.offset = delivery.get("offset")
    except Exception as exc:  # noqa: BLE001
        alert.status = "failed"
        log.exception("failed to produce alert: %s", exc)

    session.add(alert)
    return alert
