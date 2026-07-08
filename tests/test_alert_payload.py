"""The Kafka alert contract is self-contained and stable."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from types import SimpleNamespace

from anomaly.alerting.producer import build_alert_payload

NOW = datetime(2026, 7, 8, 12, 5, 0, tzinfo=timezone.utc)


def _result():
    return SimpleNamespace(
        id=uuid.uuid4(), run_id=uuid.uuid4(), anomaly_type="volume",
        severity="fatal", score=6.1, metric="row_count", direction="drop",
        observed_value=240.0, expected_value=1200.0, expected_low=1050.0,
        expected_high=1350.0, deviation_pct=-80.0,
        window_start=NOW, window_end=NOW, message="RAW_ORDERS dropped", detected_at=NOW,
        table_id=uuid.uuid4(),
    )


def test_payload_is_self_contained():
    table = SimpleNamespace(database="DEMO_DB", schema="MIKA_JAFFLE_SHOP_ONLINE",
                            table_name="RAW_ORDERS_TRAINING")
    source = SimpleNamespace(name="prod-snowflake")
    payload = build_alert_payload(_result(), table, source, uuid.uuid4())

    assert payload["source"] == "prod-snowflake"
    assert payload["table"] == {"database": "DEMO_DB",
                                "schema": "MIKA_JAFFLE_SHOP_ONLINE",
                                "name": "RAW_ORDERS_TRAINING"}
    assert payload["anomaly_type"] == "volume"
    assert payload["severity"] == "fatal"
    assert payload["expected_range"] == [1050.0, 1350.0]
    assert payload["window"]["start"] == NOW.isoformat()
    assert payload["detected_at"] == NOW.isoformat()
    # everything a downstream service needs, no DB handle required
    assert set(payload) >= {"alert_id", "result_id", "severity", "message",
                            "observed", "expected", "deviation_pct"}
