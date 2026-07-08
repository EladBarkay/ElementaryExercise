# Worker / beat / consumer image (shared). confluent-kafka needs no extra
# system libs on the manylinux wheel; snowflake-connector pulls its own.
FROM python:3.11-slim

COPY --from=ghcr.io/astral-sh/uv:0.11 /uv /usr/local/bin/uv

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    UV_SYSTEM_PYTHON=1 \
    UV_COMPILE_BYTECODE=1

WORKDIR /app

COPY pyproject.toml ./
RUN uv pip install --system -r pyproject.toml

COPY src/ ./src/
COPY alembic.ini ./
COPY migrations/ ./migrations/
COPY scripts/ ./scripts/
ENV PYTHONPATH=/app/src

# Command supplied by docker-compose (worker | beat | consumer).
CMD ["celery", "-A", "anomaly.scanner.celery_app", "worker", "--loglevel=INFO"]
