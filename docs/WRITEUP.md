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

> Replace this with the actual output once the stack is run against Snowflake. The message format the
> system produces (from `anomaly_results.message`) reads:

```
RAW_ORDERS_TRAINING volume drop to 240 rows (expected ~1200, normal 1050-1350; -80%; 6.1σ)
  severity: fatal   status: anomaly   metric: row_count   direction: drop
  window: 2026-07-08T00:00Z .. 2026-07-08T12:00Z
```

and the alert emitted to `anomaly.alerts` is the self-contained JSON contract in
`ROADMAP.md → Kafka alert message`. Capture via:

```bash
curl "localhost:8000/results?status=anomaly" | jq
docker compose logs consumer | grep ALERT
```

## Credentials

No credentials are committed. `.gitignore` covers `.env`, `*.pem`, `*.p8`, `*.key`, and `secrets/*`
(keeping only `secrets/.gitkeep`). The Snowflake private key is read from a path at runtime and never
inlined. Verify before submission with:

```bash
git ls-files | grep -Ei '\.env$|\.pem$|\.p8$|\.key$|secret' || echo "clean"
```
