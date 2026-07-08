# Anomaly Detection Worker — Design Doc

## 1. Overview

A scheduled Python worker that connects to client databases (starting with Snowflake), checks tables for **freshness** and **volume** anomalies, and emits results to a Kafka topic. The design is built to be:

- **Dynamic** — infers table behavior (cadence, baseline volume) automatically where possible.
- **Configurable** — users can override any inferred behavior explicitly.
- **Extensible** — new anomaly types and new database connectors can be added without touching the core orchestration logic.

---

## 2. Data Model

### 2.1 `tables`

One row per monitored table.

| Column | Type | Description |
|---|---|---|
| `table_id` | int | PK |
| `table_name` | string | |
| `schema_name` | string | |
| `connector_type` | string | e.g. `snowflake`, `oracle`, `edge_connector` |
| `connector_config_json` | json | connection details (warehouse, database, endpoint, auth) |
| `owner_email` | string | for alert routing |
| `enabled` | bool | |

```json
{
  "table_id": 1,
  "table_name": "events",
  "schema_name": "raw",
  "connector_type": "snowflake",
  "connector_config_json": {"warehouse": "compute_wh", "database": "raw"},
  "owner_email": "data-team@co.com",
  "enabled": true
}
```

### 2.2 `anomaly_detectors`

Many-to-many: a table can have multiple detector instances, one per anomaly type. This is what makes the system extensible — adding a new anomaly type is just a new `detector_type` and a new detector class, no schema change.

| Column | Type | Description |
|---|---|---|
| `detector_id` | int | PK |
| `table_id` | int | FK → `tables` |
| `detector_type` | string | `freshness`, `volume`, (future: `schema_drift`, `null_ratio`, ...) |
| `check_interval_minutes` | int / null | `null` = auto-detected |
| `is_auto_detected` | bool | whether interval/baseline was inferred vs. user-set |
| `detection_method` | string | e.g. `table_scan`, `query_history`, `metadata` (connector-dependent) |
| `config_json` | json | thresholds, baseline method, grace period, etc. |
| `depends_on_detector_id` | int / null | cascading — skip this detector if the referenced one is currently failing |
| `enabled` | bool | |

```json
{
  "detector_id": 1,
  "table_id": 1,
  "detector_type": "freshness",
  "check_interval_minutes": null,
  "is_auto_detected": true,
  "detection_method": "query_history",
  "config_json": {"threshold_hours": 2, "grace_period_hours": 0.5},
  "depends_on_detector_id": null,
  "enabled": true
}
```

```json
{
  "detector_id": 2,
  "table_id": 1,
  "detector_type": "volume",
  "check_interval_minutes": null,
  "is_auto_detected": true,
  "detection_method": "table_storage_metrics",
  "config_json": {"baseline_days": 7, "lower_bound_pct": 80, "upper_bound_pct": 120},
  "depends_on_detector_id": 1,
  "enabled": true
}
```

Detector 2 depends on detector 1: if freshness is currently broken (table unreachable / critically stale), skip the volume check for that run rather than firing a false volume anomaly.

### 2.3 Anomaly output (emitted to Kafka)

| Field | Description |
|---|---|
| `anomaly_id` | unique id |
| `detector_id`, `table_id`, `table_name` | source |
| `anomaly_type` | `freshness`, `volume`, etc. |
| `severity` | `warning`, `critical` |
| `confidence` | 0–1, how sure the detector is this is real (lower during grace periods, sparse history, etc.) |
| `baseline_value`, `observed_value`, `deviation_pct` | the numbers behind the decision |
| `grace_period_applied` | bool |
| `timestamp` | when the check ran |
| `metadata_json` | detection-method-specific detail (e.g. which query/column was used) |

```json
{
  "anomaly_id": "A001",
  "detector_id": 1,
  "table_id": 1,
  "table_name": "events",
  "anomaly_type": "freshness",
  "severity": "critical",
  "confidence": 0.95,
  "baseline_value": "2 hours",
  "observed_value": "3.5 hours",
  "deviation_pct": 75,
  "grace_period_applied": false,
  "timestamp": "2026-07-08T14:30:00Z",
  "metadata_json": {"last_row_timestamp": "2026-07-08T11:00:00Z", "expected_by": "2026-07-08T12:30:00Z"}
}
```

---

## 3. Connector Abstraction

Each database type implements a common interface, and **declares which detector types it supports** — since not every connector can implement every anomaly type.

```python
class BaseConnector:
    supported_detectors = []  # override per connector

    def get_last_timestamp(self, table_name, method): ...
    def get_row_count_since(self, table_name, since, method): ...

class SnowflakeConnector(BaseConnector):
    supported_detectors = ["freshness", "volume", "schema_drift", "null_ratio"]

class OracleConnector(BaseConnector):
    supported_detectors = ["freshness", "volume"]

class EdgeConnector(BaseConnector):
    supported_detectors = ["freshness"]
```

**Worker loop:** when loading detectors for a table, skip any `detector_type` not in that table's connector's `supported_detectors`, and log a config-validation warning (so users see misconfigurations rather than silent failures).

### 3.1 Detection method per connector (cost/security/precision trade-off)

For Snowflake specifically, freshness/volume can be checked **without scanning the table**:

| Method | How | Cost | Precision |
|---|---|---|---|
| `table_scan` | `SELECT MAX(updated_at) FROM events` | Highest (uses compute) | Exact |
| `query_history` | `SNOWFLAKE.ACCOUNT_USAGE.QUERY_HISTORY` filtered to DML on the table | Free | Good, but limited retention (7–365 days depending on edition) |
| `metadata` | `INFORMATION_SCHEMA.TABLES.LAST_ALTERED`, `TABLE_STORAGE_METRICS` | Free, near-instant | Coarse — reflects any mutation, not just inserts |

`detection_method` is set per-detector in config, so cost-sensitive tables can use `metadata`, while critical tables use `table_scan`.

---

## 4. Auto-Detection Logic (the "dynamic" half)

On first run (or periodic re-evaluation), if `check_interval_minutes` / baseline is `null`:

**Freshness:**
1. Pull last N days of timestamps (via whichever `detection_method` applies).
2. Compute inter-arrival distribution (median, percentiles).
3. Infer cadence — e.g., streaming (~every few minutes) vs. daily batch.
4. Write the inferred interval + threshold back to `config_json`, set `is_auto_detected: true`.

**Volume:**
1. Pull rolling daily/hourly volumes over the last 1–4 weeks.
2. Detect whether it's a stable batch size or continuous stream.
3. Set baseline (moving average or percentile) and bounds accordingly.

**Override:** a user sets `check_interval_minutes` and/or `config_json` explicitly and flips `is_auto_detected` to `false` — the worker then respects that permanently until the user clears it.

---

## 5. Cascading / Dependent Anomalies

Before running a detector, check `depends_on_detector_id`. If the referenced detector's most recent result is `critical` (e.g., table unreachable or wildly stale), skip this detector for the current run rather than evaluating on top of broken data. This avoids noisy, misleading volume/quality anomalies on a table that's already flagged as dead.

---

## 6. Worker Run Loop (pseudocode)

```
for table in active_tables:
    connector = get_connector(table.connector_type, table.connector_config_json)
    detectors = get_enabled_detectors(table.table_id)

    for detector in detectors:
        if detector.detector_type not in connector.supported_detectors:
            log_config_warning(detector, "unsupported by connector")
            continue

        if detector.depends_on_detector_id:
            upstream_result = get_last_result(detector.depends_on_detector_id)
            if upstream_result.severity == "critical":
                skip(detector)
                continue

        if is_due(detector):  # based on check_interval_minutes
            result = run_detector(detector, connector)
            if result.is_anomalous:
                emit_to_kafka(result)
            update_state(detector, result)

        if detector.is_auto_detected and needs_reevaluation(detector):
            recalculate_baseline_and_interval(detector, connector)
```

---

## 7. Open Questions

- Where does baseline history live — a Snowflake table maintained by the worker, or recomputed on the fly each run?
- Downstream Kafka consumers: alerting service, anomaly archive table, or both?
- Confidence scoring formula — worth formalizing per detector type once you have real data to tune against.
