# API service image. uv for fast, reproducible installs.
FROM python:3.11-slim

# uv (static binary) from the official image.
COPY --from=ghcr.io/astral-sh/uv:0.11 /uv /usr/local/bin/uv

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    UV_SYSTEM_PYTHON=1 \
    UV_COMPILE_BYTECODE=1

WORKDIR /app

# Install deps first (layer cache) then source.
COPY pyproject.toml ./
RUN uv pip install --system -r pyproject.toml

COPY src/ ./src/
COPY alembic.ini ./
COPY migrations/ ./migrations/
COPY scripts/ ./scripts/
ENV PYTHONPATH=/app/src

EXPOSE 8000
CMD ["uvicorn", "anomaly.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
