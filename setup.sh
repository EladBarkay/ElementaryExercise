#!/usr/bin/env bash
# One-shot local bootstrap: bring up the full stack, migrate, and seed.
# Prioritizes easy local dev (see ROADMAP). Re-runnable.
set -euo pipefail

cd "$(dirname "$0")"

echo "==> Checking prerequisites"
if ! command -v docker >/dev/null 2>&1; then
  echo "ERROR: docker not found. Install Docker Desktop and retry." >&2
  exit 1
fi
if ! docker compose version >/dev/null 2>&1; then
  echo "ERROR: 'docker compose' plugin not found." >&2
  exit 1
fi

echo "==> Preparing .env"
if [ ! -f .env ]; then
  cp .env.example .env
  echo "    created .env from .env.example — fill in Snowflake creds + key path."
fi
mkdir -p secrets

if [ ! -s secrets/snowflake_key.p8 ] && ! grep -q '^SNOWFLAKE_PRIVATE_KEY_PATH=/' .env 2>/dev/null; then
  echo "    NOTE: drop your Snowflake private key at secrets/snowflake_key.p8"
  echo "          (or set SNOWFLAKE_PRIVATE_KEY_PATH in .env)."
fi

echo "==> Building images"
docker compose build

echo "==> Starting infrastructure (db, redis, redpanda)"
docker compose up -d timescaledb redis redpanda

echo "==> Waiting for TimescaleDB to be healthy"
for i in $(seq 1 30); do
  if docker compose ps timescaledb | grep -q "healthy"; then break; fi
  sleep 2
done

echo "==> Running migrations"
docker compose run --rm api alembic upgrade head

echo "==> Seeding source, 16 tables, and default anomaly configs"
docker compose run --rm api python -m anomaly.seed

echo "==> Starting application services"
docker compose up -d api worker beat consumer grafana

echo ""
echo "==> Stack is up."
echo "    API docs:  http://localhost:8000/docs"
echo "    Grafana:   http://localhost:3000  (admin/admin)"
echo "    Watch alerts:  docker compose logs -f consumer"
echo ""
echo "    First-run gate: verify Snowflake access with"
echo "        docker compose run --rm api python scripts/smoke_test_snowflake.py"
