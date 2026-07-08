# Roadmap — Table Anomaly Detection System

> Design document for review. Nothing here is implemented yet — this is the plan to review/modify
> before any code is written.

## Context

This is a greenfield take-home for Elementary (data reliability). The `CANDIDATE_EXERCISE.md`
brief asks for a system that detects **freshness** (refresh cadence) and **volume** (row count)
anomalies across 17 Snowflake tables in `DEMO_DB.MIKA_JAFFLE_SHOP_ONLINE`, with human-readable,
*indicative* output (where / what / expected-vs-actual / significance), minimal per-table config,
and env-var connection settings.

`guideline note.txt` expands this from a script into a **multi-service system**:
1. **Security-first:** prefer **metadata** (`INFORMATION_SCHEMA`, etc.) over querying customer data.
   Data queries are allowed only as an **opt-in, per-table** capability for advanced anomalies.
2. **Source-agnostic:** we may connect to non-Snowflake databases later — no Snowflake hard-wiring.
3. **Full workflow:** Management API → config/results DB → scanner (interval + on-table-change) →
   Grafana dashboards → alerts pushed to a Kafka topic. Clone-and-run locally via a setup script +
   docker compose; local dev prioritized over production deployment.

`extra notes.txt` adds two more:
4. **DB-specific anomaly implementations:** each anomaly type is defined by its own **capability
   interface**; each database **connector implements the interfaces it can support**, free to use that
   DB's best approach (metadata vs data; server-side vs local) to prioritize **security / speed / cost**.
   If a connector doesn't implement an anomaly's interface, that anomaly is **unsupported** for that DB
   (no generic fallback).
5. **Future custom anomalies:** users will define their own anomaly queries + parsing beside the
   built-ins — the code is designed with that seam (a custom-query capability interface), but it is
   **NOT implemented now**.

Outcome: a locally-runnable system that continuously polls table metadata, detects freshness/volume
anomalies statistically, stores results, visualizes them in Grafana, and emits severity-filtered alerts
to a message topic — extensible to new databases and new anomaly types.

## Requirements coverage

Every requirement from `CANDIDATE_EXERCISE.md`, `guideline note.txt`, and `extra notes.txt`, mapped to
where this roadmap addresses it.

| Requirement | Where addressed |
|---|---|
| Avoid querying user data; use metadata (size, last-update, …) | Locked decisions (metadata-first); `Connector`; Security notes |
| **Investigate what other metadata is available** | *Metadata discovery*; `TableMetadata.extra`; Phase 2 catalog note |
| Management API: add / remove tables | `api/` routers; `monitored_tables` CRUD; Phase 6 |
| Per-table: which anomalies + how each is configured | `anomaly_configs` (`params`); Phase 6 |
| Default anomalies + default config when unset | `anomaly_type_defaults` + effective-config merge |
| DB stores scanning configs (what/how, retention) | `sources` / `monitored_tables` / `anomaly_configs`, `retention_days` |
| DB stores results for later viewing | `anomaly_results`; Grafana |
| Results DB "needn't be the same DB" | Single TimescaleDB by choice; config vs results logically separable |
| Scanner runs detection over every anomaly | Scanner tasks; Phase 5 |
| Interval-scheduled anomalies (every X seconds) | `schedule.kind=interval` + Celery beat |
| On-table-change anomalies + "how often a table changes" anomaly | `schedule.kind=on_change` + `change_events`; **freshness** anomaly = change-cadence detector |
| Save results in the DB | `detect` task writes `anomaly_results`; Phase 5 |
| Grafana analytical dashboards | Phase 8 (provisioned) |
| Per-anomaly severity: normal / warning / error / fatal | `severity_bands` |
| Config declares which severities get alerted | `alert_severities` |
| Push alertable anomalies to a Kafka topic (design topic/service) | Phase 7; topic `anomaly.alerts`; alert contract |
| Topic later wired to any alert service | demo consumer; Out-of-scope/future |
| Clone & run locally: setup script + docker compose for every tech | `setup.sh`; `docker-compose.yml`; Phase 9 |
| Prioritize easy local dev over production | Context; Locked decisions; Out-of-scope |
| **Each anomaly type has a DB-specific implementation** (`extra notes.txt`) | *Anomaly ↔ connector capability model*; per-anomaly `SupportsX` interfaces; `connectors/` |
| **Unsupported when a connector lacks the interface** (no fallback) | Capability check in API validation + scanner; `status=unsupported` |
| **Future user-defined custom anomaly queries & parsing (design only)** | `SupportsCustomQuery` stub interface; Out-of-scope/future |

## Locked decisions

| Area | Decision |
|---|---|
| Language / tooling | **Python + uv** |
| DB access | **Metadata-first**; data queries opt-in per-table (advanced anomalies) |
| Portability | **`Connector` per database** (connection + metadata access) that **implements the per-anomaly capability interfaces it supports**; Snowflake first |
| Anomaly ↔ DB | Each anomaly type = **its own capability interface**; a connector supports an anomaly **iff it implements that interface**; otherwise **unsupported** (no generic fallback) |
| Extensibility | Built-in anomalies (freshness, volume) now; **user-defined custom anomaly (query + parsing)** is a designed interface seam, **not implemented** |
| Breadth | **Full skeleton wired end-to-end**, freshness deep, volume as 2nd anomaly |
| Demo data | **Live only** — real tables will exhibit anomalies |
| Config + results store | **Single TimescaleDB** (config tables + metric-history/results hypertables) |
| Management API | **FastAPI** (OpenAPI docs, Pydantic) |
| Scheduling | **Celery + beat + Redis** |
| Detection | Per-DB capability interface produces a normalized **signal**; **shared** severity-band mapping (score + optional absolute guards) → normal/warning/error/fatal; config lists which severities alert |
| Change triggers | **Poll `LAST_ALTERED`-equivalent** via beat → change event → enqueue on-change anomalies; freshness analyzes change cadence; interval anomalies run on their own schedule |
| Messaging | **Redpanda** (Kafka-API) + a **demo consumer** that logs alerts |
| Onboarding | `docker compose up` + `setup.sh` bring up the full stack **pre-seeded** (17 tables + default configs) |

**Confirmed supporting decisions:** no API auth for local dev (documented as first prod hardening);
retention enforced by a periodic Celery cleanup task; Grafana datasource + dashboards provisioned as
code; schema via **SQLAlchemy + Alembic** (a migration also creates the TimescaleDB extension +
hypertables); Kafka client = **confluent-kafka**; env/secrets via **pydantic-settings** + `.env`
(private key read from a path, never inlined); **store every evaluation** in `anomaly_results` (bounded
by scan schedules + retention); severity uses **statistical score bands with optional absolute guards**.

## POC delivery profile (locked via plan review)

Goal is a **running POC as fast as possible** while keeping the design's differentiators. Decisions
below constrain *how* the phases above are built, without cutting the architecture.

| Area | Decision |
|---|---|
| Scope | **Full stack stays** (API + Timescale + Celery + Redpanda + consumer + Grafana). Core loop must run live: Snowflake → detect → store → alert → Grafana. Redpanda + Grafana are the visible proof — kept. |
| Scheduling fallback | Celery **beat** is the target; if it costs a day at Phase 5, degrade to a **simple polling loop** in the worker. Decide at Phase 5, not before. |
| Snowflake access | **Confirmed** — connection + `INFORMATION_SCHEMA.TABLES` (`ROW_COUNT`, `LAST_ALTERED`) read with the shipping creds. |
| Fail-fast gate | **Before any scaffolding**, commit a throwaway script that runs the confirmed metadata query — proves access, fails fast if a grant surprises us. |
| Demo data | **No synthetic seeding.** History is built for real by the scanner during the demo window (tight poll interval). Real tables, real anomalies. |
| Demo-tuned defaults | `anomaly_type_defaults` ship a **demo profile**: interval ~10–30s, `min_samples` ~4–5, lookback minutes-scale — so real anomalies clear the significance bar within the demo window. **Production would widen these**; documented in the write-up. |
| Guaranteed on-camera anomaly | **Volume** is the anomaly we demo live (fires from `metric_history` accumulated over minutes). **Freshness cadence** needs several observed changes and may sit at `insufficient_data` in a short window — treated as best-effort for the live demo. |
| Abstraction discipline | Capability-interface model (the `extra notes.txt` differentiator) is kept but built **thin**: 2 interfaces (`SupportsFreshness`/`SupportsVolume`), 1 connector, no speculative generality beyond the documented `SupportsCustomQuery` stub. |

## Worker design alignment (`anomaly-detection-worker-design.md`)

A later worker design doc was reconciled against this (already-built) system via an LLM-council review.
**Adopted** (mapped onto the existing architecture): per-config `next_run_at` scheduling (the scanner
now honors each config's cadence instead of re-enqueuing all every tick) + light `detect` retry;
`owner_email` on tables → alert routing field; `grace_period_seconds` on freshness; `detection_method`
as a **connector-declared** enum (`supported_methods`; only `metadata` implemented, `table_scan`/
`query_history` are declared seams) validated at the API; a `config_source` (`auto`|`user`) provenance
flag.

**Deferred by design** (recorded rationale): persisting inferred cadence/baseline back into config
(`is_auto_detected` write-back) — the council flagged it as reintroducing cache-invalidation/stale
false-negatives, whereas recomputing from history each run keeps every scan truthful; `confidence`
scoring (no consumer/calibration yet); `depends_on_detector_id` cascading (YAGNI on a single worker);
and the `tables`/`anomaly_detectors` rename (net-zero user value, high migration risk). `supported_
detectors` stays derived from the capability interfaces (single source of truth), not a parallel list.

## Architecture

```
                       ┌──────────────┐
   client / user ────► │  FastAPI     │  add/remove tables, configure anomalies+severities (defaults applied)
                       │  Management  │  validates (anomaly_type × source) against connector capabilities
                       │  API         │
                       └──────┬───────┘
                              │ read/write config
                              ▼
        ┌──────────────────────────────────────────────┐
        │              TimescaleDB                        │
        │  config: sources, monitored_tables,             │
        │          anomaly_configs, anomaly_type_defaults  │
        │  results: metric_history*, change_events,       │  (* = hypertables)
        │           anomaly_results*, alerts, scan_runs    │
        └───▲───────────────▲────────────────▲───────────┘
            │ write          │ read history   │ read
   ┌────────┴───────┐   ┌────┴─────────┐  ┌───┴────────┐
   │ Celery worker  │   │ Celery beat  │  │  Grafana   │  dashboards (provisioned)
   │  + beat tasks  │◄──┤ schedules:   │  └────────────┘
   │  - poll meta   │   │  interval &  │
   │  - detect      │   │  change-poll │
   │  - alert       │   └──────────────┘
   └───┬────────────┘
       │ Connector (per DB) implements capability interfaces: SupportsFreshness, SupportsVolume, …
       │   SnowflakeConnector → INFORMATION_SCHEMA (metadata); opt-in data query when configured
       │ produce alert (severity-filtered)
       ▼
  ┌──────────┐     ┌──────────────────┐
  │ Redpanda │ ──► │ demo consumer    │ logs alerts (topic: anomaly.alerts)
  │ (Kafka)  │     │ (future: alert svc)│
  └──────────┘     └──────────────────┘
```

## Repo structure

```
ElementryExercise/
  ROADMAP.md
  README.md
  pyproject.toml             # uv project; shared deps
  .env.example               # all connection/config vars; NO secrets
  setup.sh                   # one-shot local bootstrap
  docker-compose.yml
  docker/                    # Dockerfiles per service (api, worker, consumer)
  alembic.ini                # Alembic config
  migrations/                # Alembic migrations (schema + TimescaleDB extension/hypertables)
  db/init/                   # bootstrap SQL for the timescaledb extension (pre-migration)
  grafana/provisioning/      # datasource + dashboards as code
  src/anomaly/
    core/
      config.py              # pydantic-settings env loading + key-pair path
      models.py              # SQLAlchemy models (config + results)
      schemas.py             # Pydantic API schemas
      db.py                  # engine/session
      types.py               # dataclasses: TableMetadata, DetectionSignal, AnomalyResult, Severity
    connectors/
      base.py                # Connector ABC: connect / list_tables / get_metadata / discover_metadata
      registry.py            # source.type -> Connector class; capability introspection helpers
      snowflake.py           # SnowflakeConnector(Connector, SupportsFreshness, SupportsVolume)
    detection/
      stats.py               # PURE shared helpers: median/MAD, modified z-score, gap analysis
      severity.py            # signal -> severity via configured bands + absolute guards (shared)
      anomalies/
        base.py              # AnomalyType registry: id, defaults, schedule_kind, capability-iface ref
        freshness/
          interface.py       # SupportsFreshness protocol (the DB-specific contract)
          defaults.py        # default params + severity bands
        volume/
          interface.py       # SupportsVolume protocol
          defaults.py
        custom/              # FUTURE seam — designed, NOT implemented
          interface.py       # SupportsCustomQuery protocol (documented stub)
    scanner/
      celery_app.py          # Celery + beat config
      tasks.py               # poll_metadata, detect, dispatch_alerts, cleanup
    alerting/
      producer.py            # confluent-kafka producer → anomaly.alerts
      consumer.py            # demo consumer (logs)
    api/
      main.py                # FastAPI app
      routers/               # tables, anomaly_configs, results, capabilities, health
    seed.py                  # register 17 tables + default anomaly configs
  tests/                     # pytest; detection stats/severity + evaluators are pure and unit-tested
```

## Anomaly ↔ connector capability model (DB-specific implementations)

The core design from `extra notes.txt`, built on **interface segregation** + **dependency inversion**:

- **Each anomaly type declares its own capability interface** (a `typing.Protocol` / ABC) — the contract
  a database must satisfy to support that anomaly. The interface method is where the **DB-specific
  approach** lives (choose metadata vs data, server-side aggregation vs local compute — tuned per DB for
  **security / speed / cost**). It returns a normalized `DetectionSignal`, not a raw dump.
  ```python
  class SupportsFreshness(Protocol):
      def collect_freshness(self, table: TableRef, params: FreshnessParams) -> DetectionSignal: ...
  class SupportsVolume(Protocol):
      def collect_volume(self, table: TableRef, params: VolumeParams) -> DetectionSignal: ...
  # FUTURE (design only): class SupportsCustomQuery(Protocol):
  #     def run_custom(self, table, query_spec, parse_spec) -> DetectionSignal: ...
  ```
- **Each connector implements only the interfaces it can support.**
  ```python
  class SnowflakeConnector(Connector, SupportsFreshness, SupportsVolume): ...
  # A future BigQueryConnector might implement a different subset.
  ```
- **Support = implementation.** A connector supports anomaly X **iff** it implements X's interface
  (`isinstance(connector, SupportsFreshness)`). If it doesn't → **unsupported**, no generic fallback:
  - **API** rejects creating an `anomaly_config` whose `(anomaly_type × source.type)` is unsupported.
  - **Scanner** defensively skips any unsupported config and records `status=unsupported`.
  - `GET /sources/{id}/capabilities` (and per source-type) lists supported anomaly types.
- **What stays shared (DRY, not a base class dictating the algorithm):** `stats.py` pure helpers,
  `severity.py` band mapping, `DetectionSignal`/`AnomalyResult` shapes, and result persistence/alerting.
  Connectors are free to compute the signal however suits the DB; they may reuse the helpers or not.
- **Why signal-then-shared-severity:** the DB-specific part owns *measuring* (the hard, per-DB concern);
  severity bands are config-driven and DB-agnostic, so mapping them centrally keeps behavior consistent
  across databases and honors "config declares which severities alert."
- **Custom-anomaly seam (future, not built):** a `SupportsCustomQuery` interface + a `custom` anomaly
  type whose `params` carry a user query + parsing spec; connectors would implement safe execution +
  parsing. The registry, capability check, `params`-as-jsonb, and signal/severity pipeline already
  accommodate it with no redesign.

## Data models (detailed)

Design goals: **source-agnostic** (source-specific detail in `jsonb`), **config-light** (defaults per
anomaly type; only overrides stored), **anomaly-type-extensible** (per-type `params`/`severity_bands`
are typed `jsonb` validated by Pydantic discriminated unions — new types add no columns), and
**indicative results** (where/what/expected-vs-actual/significance are first-class).

### Layered overview

```
Source (a connection; type → Connector)      e.g. the Snowflake account
  └─ MonitoredTable (a table to scan)         e.g. DEMO_DB.MIKA_JAFFLE_SHOP_ONLINE.RAW_ORDERS_TRAINING
       └─ AnomalyConfig (type + how)          validated against the connector's capabilities
            └─ AnomalyResult (one evaluation) produced each run; the record the user sees
                 └─ Alert (if severity ∈ alert_severities)  emitted to Kafka
AnomalyTypeDefault (global per-type defaults) ── merged under every AnomalyConfig
ScanRun / ChangeEvent / MetricSnapshot        ── observability + the raw history detection reads
```

### A. Configuration models

**`sources`** — a connection target. `type` selects the `Connector`; the connector's implemented
interfaces define that source's **supported anomaly types**.
```
id            uuid pk
name          text unique            -- "prod-snowflake"
type          text                   -- snowflake | bigquery | postgres | ...  (maps to a Connector)
config        jsonb                  -- non-secret conn params (account, warehouse, role, db, schema)
secret_ref    text                   -- env var / path pointing at the credential; never the secret itself
enabled       bool
created_at / updated_at
```

**`monitored_tables`**
```
id            uuid pk
source_id     uuid fk -> sources
database      text
schema        text
table_name    text
enabled       bool default true
labels        jsonb default '{}'     -- free-form tags for grouping/filtering in Grafana
created_at / updated_at
unique(source_id, database, schema, table_name)
```

**`anomaly_configs`** — one row per (table, anomaly instance); multiple of the same type allowed via `name`.
```
id                uuid pk
table_id          uuid fk -> monitored_tables
anomaly_type      text                     -- freshness | volume | (future) custom | ...
name              text                     -- defaults to anomaly_type; unique per table
enabled           bool default true
schedule          jsonb                    -- {kind:"interval", interval_seconds:300} | {kind:"on_change"}
params            jsonb                    -- type-specific detection params; nulls fall back to defaults
severity_bands    jsonb                    -- ordered score→level rules (+ optional absolute guards)
alert_severities  text[]                   -- which levels get pushed to Kafka, e.g. {error,fatal}
requires_data_access bool default false    -- opt-in gate for data-based anomalies (queries real rows)
retention_days    int
created_at / updated_at
unique(table_id, name)
-- validated at create/update: (anomaly_type × source.type) must be supported by the connector; else 400
```

**`anomaly_type_defaults`** — global defaults merged beneath each config. Seeded from the anomaly types'
declared defaults; editable via API.
```
anomaly_type text pk, enabled bool, schedule jsonb, params jsonb,
severity_bands jsonb, alert_severities text[], retention_days int
```
**Effective config** = deep-merge `anomaly_type_defaults[type]` ← `anomaly_configs.*` (row overrides win,
per-key). Resolved in code at scan time; only overrides are stored.

**`params` (validated per type via Pydantic discriminated union on `anomaly_type`):**
- freshness: `{method:"cadence_mad", min_events:5, lookback:"P30D", expected_cadence_seconds:null}`
- volume: `{method:"median_mad", baseline:{window:"P30D", min_samples:7}, direction:"both", seasonality:"none"}`
- custom (FUTURE, not implemented): `{query:"…", parse:{value_path:"…"}, ...}`

The values above are the **production-shaped** examples. The seeded **demo profile** (see *POC delivery
profile*) ships tighter numbers — e.g. volume `min_samples:4`, lookback minutes-scale — so anomalies
fire within a live demo built on real, freshly-polled history. Write-up notes the prod-vs-demo split.

**`severity_bands`** — ordered rules; most-severe first match wins; below all → `normal`. Keys off the
detector's normalized `score`, with optional absolute guards for interpretability:
```json
[
  {"level":"fatal",   "min_score":8.0, "or_abs":{"metric":"staleness_hours","gte":72}},
  {"level":"error",   "min_score":5.0},
  {"level":"warning", "min_score":3.5}
]
```

### B. Result / record model — `anomaly_results` (hypertable on `detected_at`)

One row per evaluation (we store **every** evaluation so dashboards can chart expected-vs-actual and
severity trends; bounded by scan schedules + `retention_days`). This is the record the user reads.
```
id                 uuid pk
run_id             uuid fk -> scan_runs
table_id           uuid fk -> monitored_tables
anomaly_config_id  uuid fk -> anomaly_configs
anomaly_type       text
detected_at        timestamptz                 -- hypertable time key
window_start       timestamptz                 -- WHERE (in time) the analyzed period begins
window_end         timestamptz                 -- ...and ends
status             text                        -- ok | anomaly | insufficient_data | unsupported | error
severity           text                        -- normal | warning | error | fatal
score              double precision             -- continuous significance (e.g. modified z-score)
metric             text                        -- WHAT: row_count | staleness_seconds | ...
observed_value     double precision             -- ACTUAL
expected_value     double precision             -- baseline / EXPECTED
expected_low       double precision             -- expected normal range
expected_high      double precision
deviation          double precision
deviation_pct      double precision
direction          text                        -- drop | spike | stale | gap | none
baseline           jsonb                        -- reproducibility: {method, window, n_samples, median, mad, seasonality}
message            text                        -- human-readable summary line
details            jsonb                        -- type-specific extras: connector approach, column/grain, gap list, data_access_used
error              text                         -- populated when status = error
```
Satisfies "indicative": **where** = `table_id`+`window_*`(+details); **what** = `metric`+`direction`;
**expected vs actual** = `expected_*` vs `observed_value`; **significance** = `score`+`severity`+`deviation_pct`.
Example `message`: `"RAW_ORDERS_TRAINING volume dropped to 240 rows (expected ~1,200, normal
1,050–1,350; −80%, 6.1σ) — severity: fatal"`.

### C. Supporting / history models

**`scan_runs`** — `id, source_id, started_at, finished_at, status, tables_scanned, evaluations, anomalies, error`.
**`metric_snapshots`/`metric_history`** (hypertable on `observed_at`) — `id, run_id, table_id, metric,
value, observed_at`; metrics captured each poll: `row_count`, `size_bytes`, `last_altered_epoch`.
**`change_events`** — `id, table_id, prev_last_altered, new_last_altered, detected_at, delta_seconds`.
**`alerts`** — `id, anomaly_result_id, table_id, severity, topic, partition, offset, payload jsonb,
produced_at, status(produced|failed)`.

### D. Kafka alert message (external contract on topic `anomaly.alerts`)

Self-contained so a downstream alert service needs no DB lookup. Key = `table_id`.
```json
{
  "alert_id": "uuid", "result_id": "uuid", "run_id": "uuid",
  "source": "prod-snowflake",
  "table": {"database":"DEMO_DB","schema":"MIKA_JAFFLE_SHOP_ONLINE","name":"RAW_ORDERS_TRAINING"},
  "anomaly_type": "volume", "severity": "fatal", "score": 6.1,
  "metric": "row_count", "direction": "drop",
  "observed": 240, "expected": 1200, "expected_range": [1050, 1350],
  "deviation_pct": -80.0,
  "window": {"start": "2026-07-08T00:00:00Z", "end": "2026-07-08T12:00:00Z"},
  "message": "RAW_ORDERS_TRAINING volume dropped to 240 rows (expected ~1,200 …) — fatal",
  "detected_at": "2026-07-08T12:05:00Z"
}
```

## Core abstractions

- **`Connector`** (`connectors/base.py`): per-database adapter. Base: `connect()`, `list_tables()`,
  `get_metadata(table) -> TableMetadata`, `discover_metadata(table)`. Additionally **implements the
  anomaly capability interfaces it supports**. `TableMetadata{row_count, size_bytes, last_altered,
  last_ddl, created, table_type, retention_time, extra: jsonb}` — `extra` holds source-specific fields.
  `connectors/registry.py` maps `source.type → Connector` and introspects capabilities.
- **Anomaly capability interfaces** (`detection/anomalies/<type>/interface.py`): `SupportsFreshness`,
  `SupportsVolume`, (future) `SupportsCustomQuery`. Implemented by connectors; return `DetectionSignal`.
- **`AnomalyType` registry** (`detection/anomalies/base.py`): id, `schedule_kind`, default params/bands,
  and a reference to its capability interface — so the scanner and API resolve/validate generically.
- **Shared, pure** (`stats.py`, `severity.py`): stats helpers + score→severity band mapping; no DB
  dependency → unit-testable with synthetic signals.

## Metadata discovery (per "check what other metadata we can find")

Available metadata **defines which anomalies are even possible**, so an early discovery step feeds the
anomaly catalog (Phase 2 output: a short note on what each field unlocks + access findings):
- `INFORMATION_SCHEMA.TABLES` → `ROW_COUNT` (volume), `BYTES` (storage-growth), `LAST_ALTERED`
  (freshness/change-cadence), `LAST_DDL`/`CREATED`, `RETENTION_TIME`, `TABLE_TYPE`.
- `INFORMATION_SCHEMA.COLUMNS` → schema shape (schema-drift anomaly, future).
- `INFORMATION_SCHEMA.LOAD_HISTORY` / `ACCOUNT_USAGE.COPY_HISTORY` → real load events (higher-fidelity
  freshness) — **test access under `MONITORING_RO`; likely restricted**, note the outcome.
- `ACCOUNT_USAGE.TABLE_STORAGE_METRICS` → historical bytes/rows — access likely restricted + latency.

MVP consumes `ROW_COUNT` + `LAST_ALTERED` (+ `BYTES`); the rest are captured in the note and wired
opportunistically if accessible.

## Detection specs

- **Freshness (deep):** `SnowflakeConnector.collect_freshness` builds the signal from `change_events`
  (from `LAST_ALTERED` transitions) + latest metadata. Expected cadence = median inter-change gap;
  anomaly when staleness (`now − last change`) exceeds cadence by a robust margin (modified z-score on
  gaps, ~3.5). Small-sample floor → `insufficient_data`. Caveat: `LAST_ALTERED` also fires on DDL.
- **Volume:** `collect_volume` builds the signal from `metric_history[row_count]`; robust baseline
  (median + MAD); spikes/drops with expected range and % change.
- **Shared severity:** `severity.py` maps the signal's `score` (+ absolute guards) → severity via the
  effective `severity_bands`; `alert_severities` decides what is produced to Redpanda.
- **Custom / data-based:** interface + opt-in `requires_data_access` plumbing only (stub); the documented
  extension seam for user-defined and data-value anomalies.

## Implementation phases (ordered, each an increment)

0. **Fail-fast access gate (before scaffolding):** throwaway script runs the confirmed
   `INFORMATION_SCHEMA.TABLES` query with the shipping creds; prove `ROW_COUNT`/`LAST_ALTERED` read
   before investing in the stack.
0b. **Scaffold:** uv project, repo layout, docker-compose skeleton, `.env.example`, `.gitignore` covers
   `.env`/`*.pem`/key files.
1. **Core + storage:** SQLAlchemy models, **Alembic migrations** (schema + TimescaleDB extension &
   hypertables), pydantic-settings config, key-pair loading (cryptography), `core/types.py` dataclasses.
2. **Connector layer + Snowflake:** `Connector` ABC + registry; `SnowflakeConnector` (key-pair/JWT,
   role+warehouse explicit) implementing metadata access. Run **Metadata discovery** → catalog note
   (what each field unlocks + which `ACCOUNT_USAGE`/`COPY_HISTORY` sources work under `MONITORING_RO`).
3. **Detection core (pure) + tests:** `stats.py`, `severity.py`; pytest with synthetic signals.
4. **Anomaly capability interfaces + Snowflake implementations:** `SupportsFreshness`/`SupportsVolume`
   + `AnomalyType` registry + defaults; implement both on `SnowflakeConnector`; `SupportsCustomQuery`
   documented stub. Capability introspection wired.
5. **Scanner (Celery worker + beat):** `poll_metadata` (writes `metric_history`, detects change →
   `change_events` → enqueue on-change anomalies), interval scheduling, `detect` (resolves connector,
   checks capability, collects signal, maps severity, writes `anomaly_results`), `cleanup` for retention.
6. **Management API (FastAPI):** CRUD `monitored_tables`, CRUD `anomaly_configs` (defaults applied +
   **capability validation**), read `anomaly_results`/history, `GET .../capabilities`, health; `/docs`.
7. **Alerting:** severity-filtered `dispatch_alerts` → confluent-kafka producer → `anomaly.alerts`;
   demo consumer logs received alerts.
8. **Grafana:** provisioned TimescaleDB datasource + dashboards (freshness cadence, volume trend,
   anomalies by severity, coverage/unsupported summary).
9. **Onboarding:** `setup.sh` (check docker, `.env` from example, build, `compose up`, wait-for-health,
   migrate + `seed.py`, print URLs) + README.
10. **Submission docs:** write-up (approach, decisions, improvements), MVP→production notes, AI-usage note;
    confirm no credentials committed.

## Local dev / running

- `./setup.sh` → fill Snowflake creds + private-key path in `.env` → full stack up, seeded.
- Services: TimescaleDB, Redis, Redpanda, api, worker, beat, alert-consumer, grafana.
- API docs: `http://localhost:8000/docs`; Grafana: `http://localhost:3000`.

## Security notes

- Metadata-only by default; data queries gated behind explicit per-table opt-in (`requires_data_access`).
- Read-only DB role; private key read from a path via env, never committed; `.gitignore` enforces.
- No auth on the local API — documented as a first production hardening item.

## Verification (post-implementation, end-to-end)

1. `pytest` — pure detection/severity/evaluator unit tests pass (synthetic anomalies, bands correct).
2. `./setup.sh` then `docker compose ps` — all services healthy.
3. `GET /sources/{id}/capabilities` lists freshness+volume for Snowflake; creating an unsupported
   `(anomaly_type × source)` config is rejected with 400.
4. Hit `POST/GET` on `/tables` and `/anomaly-configs` via `/docs`; confirm defaults applied.
5. Observe `metric_history` populate over cycles; confirm a `change_event` when `LAST_ALTERED` moves.
6. Confirm `anomaly_results` rows with severity/score/expected-vs-actual for freshness + volume.
7. Grafana dashboards render; demo consumer logs a severity-filtered alert on `anomaly.alerts`.

## Out of scope / future (for the write-up)

Production auth/RBAC on the API, secret manager, **additional DB connectors** (BigQuery/Postgres, each
implementing whichever capability interfaces it can), **user-defined custom anomaly queries + parsing**
(`SupportsCustomQuery` — interface designed, not implemented), real alert-service integration off the
Kafka topic, backfilling history from `ACCOUNT_USAGE`, data-value anomalies (enum drift, percentiles,
null-rate), horizontal worker scaling, and CI.
