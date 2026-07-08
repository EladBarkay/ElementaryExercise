# From POC to production

What this POC deliberately defers, and what going to production would require.

## Security & access
- **API auth/RBAC.** The local API is unauthenticated. Production needs authn (OIDC/mTLS) and
  role-based authorization on config mutations.
- **Secret management.** The Snowflake key is a mounted file for local dev. Production should use a
  secret manager (Vault / AWS Secrets Manager / cloud KMS) with rotation, and per-source scoped
  credentials.
- **Least privilege.** Keep the read-only monitoring role; audit exactly which `ACCOUNT_USAGE` views
  it can read and pin grants.

## Correctness & detection quality
- **Seasonality & trend** in the volume baseline (weekly patterns, growth) to cut false positives.
- **Freshness fidelity** from real load events (`COPY_HISTORY`/`LOAD_HISTORY`) rather than
  `LAST_ALTERED`, which also fires on DDL.
- **Backfill** baselines from `ACCOUNT_USAGE` history so detection is useful on day one instead of
  after a warm-up window.
- **Per-config scheduling state** (next-run timestamps / RedBeat) instead of enqueuing all interval
  configs each tick.

## Scale & reliability
- **Horizontal workers** with queue partitioning by source/table; today it's a single worker pool.
- **Backpressure & rate limits** against the warehouse (batch metadata reads, cache
  `INFORMATION_SCHEMA` scans) to control cost on accounts with thousands of tables.
- **Idempotency & exactly-once-ish alerting.** Alerts are at-least-once; downstream should dedupe on
  `alert_id`. Add an outbox pattern if alert loss is unacceptable.
- **Retention & compression.** Use TimescaleDB continuous aggregates + native compression for
  metric/result history at scale; retention is currently a simple periodic delete.
- **Observability.** Structured logs exist; add metrics (scan latency, evaluations/sec, queue depth)
  and tracing, plus dead-letter handling for failed detects/alerts.

## Delivery
- **CI/CD.** Lint + type-check + tests on PR; build/push images; run migrations as a gated deploy
  step. Integration tests over an ephemeral Postgres (testcontainers).
- **Config migrations & multi-tenancy.** Namespacing sources/tables per customer, and safe evolution
  of `params`/`severity_bands` schemas.
- **Multiple connectors.** BigQuery/Postgres connectors, each implementing whichever capability
  interfaces they can — the architecture already supports this; it's additive.
