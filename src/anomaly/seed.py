"""Seed the system: one Snowflake source, the 16 monitored tables, per-type
defaults (demo or prod profile), and a freshness + volume config per table.

Idempotent — safe to re-run. Invoked by setup.sh after migrations.
"""
from __future__ import annotations

import logging

from sqlalchemy import select

from anomaly.core import models
from anomaly.core.config import get_settings
from anomaly.core.db import session_scope
from anomaly.detection.anomalies import base as anomaly_registry

logging.basicConfig(level=logging.INFO, format="%(message)s")
log = logging.getLogger("seed")

TABLES = [
    "AGG_SESSIONS", "ATTRIBUTION_TOUCHES", "CPA_AND_ROAS", "MARKETING_ADS",
    "RAW_CUSTOMERS_TRAINING", "RAW_CUSTOMERS_VALIDATION",
    "RAW_ORDERS_TRAINING", "RAW_ORDERS_VALIDATION",
    "RAW_PAYMENTS_TRAINING", "RAW_PAYMENTS_VALIDATION",
    "RAW_SIGNUPS_TRAINING", "RAW_SIGNUPS_VALIDATION",
    "STG_APP_SESSIONS", "STG_FACEBOOK_ADS", "STG_GOOGLE_ADS",
    "STG_INSTAGRAM_ADS", "STG_WEBSITE_SESSIONS",
]

# Which anomaly types to attach to every table by default.
DEFAULT_ANOMALIES = ["freshness", "volume", "schema_drift"]


def seed() -> None:
    s = get_settings()
    demo = s.anomaly_demo_profile

    with session_scope() as session:
        # 1. per-type defaults (demo/prod profile)
        for at in anomaly_registry.all_types():
            row = session.get(models.AnomalyTypeDefault, at.id)
            payload = at.default_row(demo=demo)
            if row is None:
                session.add(models.AnomalyTypeDefault(**payload))
            else:
                for k, v in payload.items():
                    setattr(row, k, v)
        log.info("seeded %d anomaly-type defaults (%s profile)",
                 len(anomaly_registry.all_types()), "demo" if demo else "prod")

        # 2. source
        source = session.execute(
            select(models.Source).where(models.Source.name == "prod-snowflake")
        ).scalar_one_or_none()
        if source is None:
            source = models.Source(
                name="prod-snowflake",
                type="snowflake",
                config={
                    "account": s.snowflake_account,
                    "warehouse": s.snowflake_warehouse,
                    "role": s.snowflake_role,
                    "database": s.snowflake_database,
                    "schema": s.snowflake_schema,
                },
                secret_ref=s.snowflake_private_key_path,
                enabled=True,
            )
            session.add(source)
            session.flush()
            log.info("created source prod-snowflake")

        # 3. tables + configs
        created_tables = created_configs = 0
        for name in TABLES:
            table = session.execute(
                select(models.MonitoredTable).where(
                    models.MonitoredTable.source_id == source.id,
                    models.MonitoredTable.database == s.snowflake_database,
                    models.MonitoredTable.schema == s.snowflake_schema,
                    models.MonitoredTable.table_name == name,
                )
            ).scalar_one_or_none()
            if table is None:
                table = models.MonitoredTable(
                    source_id=source.id, database=s.snowflake_database,
                    schema=s.snowflake_schema, table_name=name,
                )
                session.add(table)
                session.flush()
                created_tables += 1

            existing = {c.name for c in table.anomaly_configs}
            for anomaly_type in DEFAULT_ANOMALIES:
                if anomaly_type in existing:
                    continue
                # store no overrides — effective config comes from the defaults
                session.add(models.AnomalyConfig(
                    table_id=table.id, anomaly_type=anomaly_type, name=anomaly_type,
                ))
                created_configs += 1

        log.info("seeded %d tables (+%d new), %d new anomaly configs",
                 len(TABLES), created_tables, created_configs)


if __name__ == "__main__":
    seed()
