"""Demo alert consumer — logs alerts off the topic.

Stand-in for a real alert service (PagerDuty/Slack/etc). Proves the topic
contract end-to-end: subscribe, decode, log a human-readable line. Run with
``python -m anomaly.alerting.consumer``.
"""
from __future__ import annotations

import json
import logging
import signal
import sys

from anomaly.core.config import get_settings

logging.basicConfig(
    level=logging.INFO, format="%(asctime)s [alert-consumer] %(message)s"
)
log = logging.getLogger("alert-consumer")

_running = True


def _stop(*_: object) -> None:
    global _running
    _running = False


def main() -> int:
    from confluent_kafka import Consumer

    s = get_settings()
    consumer = Consumer({
        "bootstrap.servers": s.kafka_bootstrap_servers,
        "group.id": "demo-alert-consumer",
        "auto.offset.reset": "earliest",
    })
    consumer.subscribe([s.kafka_alerts_topic])
    log.info("subscribed to %s @ %s", s.kafka_alerts_topic, s.kafka_bootstrap_servers)

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)

    try:
        while _running:
            msg = consumer.poll(1.0)
            if msg is None:
                continue
            if msg.error():
                log.warning("consume error: %s", msg.error())
                continue
            try:
                alert = json.loads(msg.value())
                t = alert.get("table", {})
                log.info(
                    "ALERT [%s] %s.%s.%s — %s",
                    alert.get("severity", "?").upper(),
                    t.get("database"), t.get("schema"), t.get("name"),
                    alert.get("message"),
                )
            except Exception as exc:  # noqa: BLE001
                log.warning("bad alert payload: %s", exc)
    finally:
        consumer.close()
        log.info("consumer stopped")
    return 0


if __name__ == "__main__":
    sys.exit(main())
