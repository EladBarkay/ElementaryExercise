# Table Anomaly Detection — Design (POC)

Detect anomalies on monitored Snowflake tables across two dimensions — **freshness**
(update cadence) and **volume** (rows) — with minimal per-table config. Output is
*indicative*: where, what, expected-vs-actual, how significant.

## Core principle: metadata-only

We never query the client's table **rows**. All signal comes from Snowflake
**metadata** (`SNOWFLAKE.ACCOUNT_USAGE`). Rationale: zero client-data access, zero
warehouse compute on their data, observability that earns trust by design.

Tradeoff (stated honestly): ACCOUNT_USAGE has up to ~3h latency and depends on the
warehouse's write history being visible. The *metadata query* is DB-specific; the
detection math is not — so the source sits behind two swappable functions.

## Data source (verified via connection spike)

`ACCOUNT_USAGE.QUERY_HISTORY` — one view yields both dimensions:

- **Freshness** ← `START_TIME` of write events per table.
- **Volume** ← `ROWS_INSERTED` per write event per table.

Write events = `QUERY_TYPE ∈ {INSERT, MERGE, CREATE_TABLE_AS_SELECT, COPY, DELETE,
TRUNCATE_TABLE}` attributed to a table by extracting the **write target** from
`QUERY_TEXT` (ACCESS_HISTORY.OBJECTS_MODIFIED is unpopulated for this role, so we
parse the target rather than substring-match).

Spike confirmed 30 days of daily write history (e.g. AGG_SESSIONS: daily CTAS+INSERT+
MERGE, ~16–21k rows/day). Views have no write events → reported `NOT_APPLICABLE`.

## Architecture (3 seams)

1. **Connector** (DB-specific) — `get_update_events(table) -> [datetime]`,
   `get_volume_series(table) -> [(date, rows)]`. Snowflake impl over QUERY_HISTORY.
   Two named functions, not an interface: the seam is visible, no ceremony.
2. **Detector** (DB-agnostic) — operates only on the normalized series.
3. **Report** — indicative record per finding.

## Freshness detection (cycle 1)

Config-free, learned per table from its own history (the 30d lookback *is* the
learning data — no separate grace period needed).

- `expected_gap` = median of inter-event gaps.
- `elapsed` = now − last_event.
- `score` = `max(0, (elapsed / expected_gap − 1)) * 100` — **percent overdue**.
  Directly interpretable and aligned to the severity scale.
- **Severity ENUM** (by score): `OK` < 20 ≤ `WARN` < 50 ≤ `ERROR`.
  (20% overdue = WARN, 50% overdue = ERROR.)
- Guard: fewer than `MIN_EVENTS` (default 3) → `INSUFFICIENT_HISTORY`, no score
  (avoids alerting on tables we haven't learned yet, and MAD/median degeneracy).

Percent-overdue vs the median is the POC choice. Production would normalize by
observed cadence jitter (MAD / hazard model) and account for business-calendar gaps
(weekends/holidays) — the #1 real-world false-positive source. Out of scope for POC.

## Volume detection (cycle 2)

Robust z-score (median + MAD) on daily `ROWS_INSERTED`; guard `MAD=0` / small-N →
`INSUFFICIENT_HISTORY`. Not built in cycle 1.

## Report record

`event_id` (uuid, this finding) · `config_id` (identifies the run config, e.g.
`freshness:v1:lookback=30d:k=...`) · `run_at` · `anomaly_type` · `table` ·
`expected` · `actual` · `score` (with scale + threshold shown) · `severity`.

Output: console table + JSON. Every non-OK finding shows the learned baseline
(so a user can sanity-check what "expected" was learned from).

## Config

All connection details from **env vars** (never hardcoded): `SNOWFLAKE_ACCOUNT`,
`SNOWFLAKE_USER`, `SNOWFLAKE_ROLE`, `SNOWFLAKE_WAREHOUSE`, `SNOWFLAKE_DATABASE`,
`SNOWFLAKE_SCHEMA`, `SNOWFLAKE_PRIVATE_KEY_PATH`. Monitored table list + detector
params (lookback, thresholds, MIN_EVENTS) are the only tunables.

## Build order

- **Cycle 1** — freshness end-to-end, all monitored tables. ← this branch
- **Cycle 2** — volume dimension.
- **Cycle 3** — README, example run, write-up, edge cases.
