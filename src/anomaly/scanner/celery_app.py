"""Celery app + beat schedule.

Beat drives two cadences plus cleanup:
  * poll_metadata        — snapshot metadata, detect LAST_ALTERED changes
  * run_interval_anomalies — enqueue interval-scheduled anomaly configs
On-change anomalies are enqueued by poll_metadata when a change is detected.

Intervals follow the active profile: tight in demo so history accrues and
anomalies fire within the demo window (see ROADMAP "POC delivery profile").
"""
from __future__ import annotations

from celery import Celery

from anomaly.core.config import get_settings

settings = get_settings()

celery_app = Celery(
    "anomaly",
    broker=settings.redis_url,
    backend=settings.redis_url,
    include=["anomaly.scanner.tasks"],
)

_poll = 20.0 if settings.anomaly_demo_profile else 300.0
_interval = 20.0 if settings.anomaly_demo_profile else 300.0

celery_app.conf.update(
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    timezone="UTC",
    beat_schedule={
        "poll-metadata": {
            "task": "anomaly.scanner.tasks.poll_metadata",
            "schedule": _poll,
        },
        "run-interval-anomalies": {
            "task": "anomaly.scanner.tasks.run_interval_anomalies",
            "schedule": _interval,
        },
        "cleanup-retention": {
            "task": "anomaly.scanner.tasks.cleanup",
            "schedule": 3600.0,
        },
    },
)
