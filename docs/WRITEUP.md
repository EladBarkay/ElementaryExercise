# Write-up

## Approach

I read the exercise as three layered briefs: the core `CANDIDATE_EXERCISE.md` (detect freshness +
volume anomalies, indicative output, env-var config, minimal per-table setup), and two expansions in
`guideline note.txt` (a multi-service system: API → DB → scanner → Grafana → Kafka alerts, security-
first via metadata, clone-and-run locally) and `extra notes.txt` (each anomaly has a **DB-specific
implementation**, and a **future custom-anomaly** seam to design but not build).

I started by turning that into a reviewed design (`ROADMAP.md`) before writing code, then built in
ordered increments, each committed and tested. The guiding constraint was **a running POC as fast as
possible** without cutting the architecture that makes the design interesting.

The central idea is a clean split:

- **Measuring is per-database.** Each anomaly type declares a capability interface
  (`SupportsFreshness`, `SupportsVolume`). A connector implements only the interfaces it can support,
  and is free to choose *how* it measures (here: Snowflake `INFORMATION_SCHEMA` metadata, no customer
  data). Support **is** implementation — `isinstance(connector, interface)` — so an unsupported
  combination is a first-class state, not a runtime surprise: the API rejects it (`400`) and the
  scanner records `status=unsupported`.
- **Classifying is shared.** A connector returns a normalized `DetectionSignal` (a significance score
  + expected/observed + direction). A single, config-driven severity mapper turns the score into
  `normal/warning/error/fatal`, and config decides which severities alert. This keeps behavior
  consistent across databases and gives the "which severities alert" rule one home.

Freshness is the deeper detector (change-cadence from `LAST_ALTERED` transitions, robust z-score of
current staleness against the typical inter-change gap); volume is the second (robust median/MAD
baseline over row-count history, drop/spike with an expected range). Both reuse pure, unit-tested
statistics.

## Key decisions

- **Metadata-first for security.** Everything the built-ins need comes from `INFORMATION_SCHEMA`
  (`ROW_COUNT`, `BYTES`, `LAST_ALTERED`). Querying real rows is an explicit, per-table opt-in
  (`requires_data_access`) reserved for future advanced anomalies.
- **Robust statistics (median/MAD).** Table metrics are spiky with small samples; mean/stddev would
  be dominated by the very outliers we want to flag. Significance is stored as a magnitude with sign
  carried by `direction`, so positive-threshold severity bands classify drops and spikes uniformly.
- **Single TimescaleDB for config + results.** The brief allows separate stores; one hypertable-backed
  Postgres keeps local dev simple while remaining logically separable. Every evaluation is stored
  (bounded by schedules + retention) so dashboards can chart expected-vs-actual over time.
- **Config-light, extensible schema.** Per-type `params`/`severity_bands` are JSONB validated by
  Pydantic; defaults live in `anomaly_type_defaults` and are deep-merged under each config, so a new
  anomaly type adds no columns and a table needs zero config to get sensible detection.
- **Demo profile.** Detectors are statistical over history that only accrues after the scanner runs.
  A demo profile tightens poll interval and baseline windows so real anomalies fire within minutes of
  `docker compose up` — no synthetic seeding. Volume is the guaranteed on-camera anomaly (accrues on
  an interval); freshness needs several real changes and is best-effort in a short window.
- **Custom anomalies: designed, not built.** `SupportsCustomQuery` + a `custom` params shape are
  documented as a stub. The registry, capability check, JSONB params, and signal→severity pipeline
  already accommodate it with no redesign — but it is not registered or implemented.

## What I'd change or improve with more time

- **Scheduling fidelity.** `run_interval_anomalies` currently enqueues all due interval configs each
  beat tick rather than tracking per-config next-run timestamps. Fine for a POC; production wants
  per-config schedule state (or Celery's `RedBeat`).
- **Higher-fidelity freshness.** `LAST_ALTERED` also fires on DDL. `ACCOUNT_USAGE.COPY_HISTORY` /
  `LOAD_HISTORY` would give true load events; `discover_metadata` probes access but I'd wire it in
  once `MONITORING_RO` grants are confirmed.
- **Seasonality / trend.** Volume baseline is currently flat median/MAD. Real tables have weekly
  seasonality; a seasonal baseline or STL decomposition would cut false positives.
- **Backfill.** Cold-start could be shortened by backfilling history from `ACCOUNT_USAGE.
  TABLE_STORAGE_METRICS` instead of waiting for live polls.
- **Tests against a real DB.** Detection/severity/registry/API-wiring are unit-tested; I'd add
  integration tests over a throwaway Postgres (testcontainers) for the ORM, migrations, and CRUD.

## Example run

Run live against the customer Snowflake account (17 monitored tables). The dataset is a **static
snapshot** — every metric had a single distinct value across polls — so volume correctly reported
`ok` (observed == expected, 0σ) and no false positives were raised. Freshness, given an hourly SLA
(`expected_cadence_seconds: 3600`) and real `LAST_ALTERED` timestamps ~27h old, surfaced **17 fatal
freshness anomalies** — computed entirely from real metadata, no fabricated rows:

```
anomaly_type | status            | severity | count
freshness    | anomaly           | fatal    |    17
freshness    | insufficient_data | normal   |    17   (runs before the SLA was declared)
volume       | ok                | normal   |   731
volume       | insufficient_data | normal   |    85

# indicative message (anomaly_results.message):
STG_WEBSITE_SESSIONS last changed 27.2h ago (typical cadence ~1.0h; 27.2σ)
  severity: fatal   status: anomaly   metric: staleness_seconds   direction: stale
```

All 17 were produced to the `anomaly.alerts` Kafka topic and logged by the demo consumer:

```
[alert-consumer] ALERT [FATAL] DEMO_DB.MIKA_JAFFLE_SHOP_ONLINE.RAW_ORDERS_TRAINING —
  RAW_ORDERS_TRAINING last changed 27.2h ago (typical cadence ~1.0h; 27.2σ)
```

The alert body is the self-contained JSON contract in `ROADMAP.md → Kafka alert message`. Reproduce:

```bash
curl "localhost:8000/results?status=anomaly" | jq
docker compose logs consumer | grep ALERT
```

**Note on the static dataset.** Because the demo tables don't change, no anomaly deviates naturally.
Rather than fabricate data, freshness uses a **declared cadence (SLA)** — a real feature: many
monitoring setups know a table's expected refresh interval up front. Against a live, changing table
the detector infers the cadence from observed change history instead (the `insufficient_data` path,
which is what those 17 rows show before the SLA was declared).

## Worker design alignment

A follow-up design doc (`anomaly-detection-worker-design.md`) was pressure-tested against this
already-running system with a 5-advisor LLM-council review, then selectively adopted:

- **Adopted:** per-config `next_run_at` scheduling (each config runs on its own cadence, not every
  config every beat tick) + a light `detect` retry; `owner_email` alert routing; a freshness
  `grace_period`; `detection_method` as a connector-declared enum (`metadata` implemented, other
  methods declared as seams) validated at the API; a `config_source` (auto|user) provenance flag.
- **Deferred (with rationale):** persisted write-back of inferred cadence/baseline — recomputing from
  history each run keeps every scan truthful and avoids cache-invalidation/stale false-negatives;
  `confidence` scoring (no consumer or calibration data yet); cascading `depends_on_detector_id`
  (unneeded on a single worker); and the `tables`/`anomaly_detectors` rename (high migration risk on a
  live DB for zero user gain). `supported_detectors` remains derived from the capability interfaces —
  one source of truth, not a parallel list.

## Credentials

No credentials are committed. `.gitignore` covers `.env`, `*.pem`, `*.p8`, `*.key`, and `secrets/*`
(keeping only `secrets/.gitkeep`). The Snowflake private key is read from a path at runtime and never
inlined. Verify before submission with:

```bash
git ls-files | grep -Ei '\.env$|\.pem$|\.p8$|\.key$|secret' || echo "clean"
```
