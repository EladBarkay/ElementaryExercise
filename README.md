# Table Anomaly Detection

Detects **freshness** (refresh-cadence) and **volume** (row-count) anomalies across a customer's
Snowflake tables and surfaces them as **indicative** results — *where*, *what*, *expected vs actual*,
and *how significant* — with minimal per-table configuration.

Metadata-first (no customer data queried by default), source-agnostic, and runnable end-to-end
locally with one command. See [`ROADMAP.md`](ROADMAP.md) for the full design and decisions.

## Architecture

```
client ──► FastAPI (config + read results, capability-validated)
                 │
                 ▼
          TimescaleDB  ◄── Grafana (provisioned dashboards)
             ▲   ▲
   Celery ───┘   └─── history
   worker+beat:
     poll_metadata (Snowflake INFORMATION_SCHEMA) → metric_history + change_events
     detect → anomaly_results → alert
                 │
                 ▼
          Redpanda (topic: anomaly.alerts) ──► demo consumer (logs)
```

- **Connectors** implement per-anomaly **capability interfaces** (`SupportsFreshness`,
  `SupportsVolume`). A connector supports an anomaly **iff** it implements the interface — otherwise
  the combination is **unsupported** (no generic fallback). New databases add a connector; new
  anomaly types add an interface.
- **Detection** splits *measuring* (per-DB, in the connector) from *classifying* (shared, config-
  driven severity bands) so behavior is consistent across databases.

## Quickstart

Prerequisites: **Docker Desktop** (with the `docker compose` plugin).

```bash
# 1. bootstrap the whole stack, migrate, and seed
./setup.sh

# 2. fill in credentials (setup.sh creates .env on first run)
#    - Snowflake account/user/role/warehouse are pre-filled from the brief
#    - drop your key-pair private key at secrets/snowflake_key.p8
#      (or point SNOWFLAKE_PRIVATE_KEY_PATH elsewhere in .env)

# 3. verify Snowflake access (fail-fast gate)
docker compose run --rm api python scripts/smoke_test_snowflake.py

# 4. re-run setup (or restart services) once creds are in place
./setup.sh
```

Then:

- **API docs:** http://localhost:8000/docs
- **Grafana:** http://localhost:3000 (admin/admin) → *Anomaly Detection — Overview*
- **Watch alerts:** `docker compose logs -f consumer`

The stack ships with a **demo profile** (tight poll interval, short baseline windows) so real history
accrues and anomalies fire within minutes. Widen these for production — see the *POC delivery profile*
in `ROADMAP.md`.

## Configuration

All connection settings come from the environment (`.env`; see `.env.example`). Nothing is hardcoded;
the Snowflake private key is read from a path and never inlined or committed.

Per-table anomaly behavior is stored in the DB and editable via the API:

```bash
# what a source supports
curl localhost:8000/capabilities/snowflake

# list monitored tables / configs / results
curl localhost:8000/tables
curl "localhost:8000/results?status=anomaly&severity=fatal"
```

Effective config = per-type defaults (`anomaly_type_defaults`) with a config row's overrides layered
on top. Creating a config for an unsupported `(anomaly_type × source)` is rejected with `400`.

## Development

```bash
uv sync --extra dev        # install deps (Python 3.11+)
uv run pytest              # run the unit suite (pure detection, registry, effective config, API wiring)
```

Pure detection (`stats`, `severity`) and the connectors' capability methods are unit-tested against
synthetic history — no Snowflake or DB required.

## Layout

```
src/anomaly/
  core/          config, models, schemas, db, domain types
  connectors/    Connector ABC + registry + SnowflakeConnector
  detection/     pure stats + severity; anomalies/<type>/{interface,defaults}
  scanner/       Celery app + tasks + engine
  alerting/      Kafka producer + demo consumer
  api/           FastAPI app + routers
  seed.py        source + 17 tables + default configs
scripts/         smoke_test_snowflake.py (fail-fast access gate)
migrations/      Alembic (schema + TimescaleDB hypertables)
grafana/         provisioned datasource + dashboards
```

## Security

- Metadata-only by default; data queries gated behind explicit per-table opt-in
  (`requires_data_access`).
- Read-only Snowflake role; private key read from a path via env, never committed (`.gitignore`
  covers `.env`, `*.pem`, `*.p8`, `secrets/`).
- No auth on the local API — documented as the first production hardening item.
