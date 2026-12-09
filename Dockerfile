# syntax=docker/dockerfile:1
FROM python:3.11-slim-bookworm AS base

COPY --from=ghcr.io/astral-sh/uv:0.9.30 /uv /uvx /bin/

RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl gnupg \
    && install -d /usr/share/keyrings \
    && curl -fsSL https://www.postgresql.org/media/keys/ACCC4CF8.asc \
       | gpg --dearmor -o /usr/share/keyrings/postgresql.gpg \
    && echo "deb [signed-by=/usr/share/keyrings/postgresql.gpg] http://apt.postgresql.org/pub/repos/apt bookworm-pgdg main" \
       > /etc/apt/sources.list.d/pgdg.list \
    && apt-get update \
    && apt-get install -y --no-install-recommends postgresql-client-16 \
    && apt-get purge -y --auto-remove gnupg curl \
    && rm -rf /var/lib/apt/lists/*

RUN groupadd --gid 10001 finintel \
    && useradd --uid 10001 --gid finintel --create-home --shell /bin/bash finintel

WORKDIR /app

COPY pyproject.toml uv.lock ./
# Base runtime syncs only --group platform so serving/alert-dispatcher images
# stay slim (~1.2 GB smaller without training-only numpy/scipy/sklearn/lightgbm/shap).
RUN uv sync --frozen --no-install-project --group platform --no-dev \
    && chown -R finintel:finintel /app

# Pre-install DuckDB extensions into the runtime user's extension dir so
# offline runtime LOADs succeed reliably across VPS and container deployments.
USER finintel
RUN /app/.venv/bin/python -c "import duckdb; [duckdb.install_extension(e) for e in ('httpfs', 'ducklake', 'postgres', 'postgres_scanner')]"
USER root

COPY --chown=finintel:finintel config ./config
COPY --chown=finintel:finintel src ./src
COPY --chown=finintel:finintel scripts ./scripts

RUN mkdir -p /app/dagster_home /app/data/metadata/dagster \
    && cp /app/config/dagster.postgres.yaml /app/dagster_home/dagster.yaml \
    && chown -R finintel:finintel /app/dagster_home /app/data

ENV PYTHONPATH=/app/src \
    DAGSTER_HOME=/app/dagster_home \
    PYTHONUNBUFFERED=1 \
    UV_NO_SYNC=1

# Dagster orchestration & ML training stage (used by dagster-daemon & dagster-webserver).
FROM base AS dagster
USER root
RUN uv sync --frozen --no-install-project --group platform --group ml --no-dev \
    && chown -R finintel:finintel /app/.venv
USER finintel

# Slim serving/alert-dispatcher stage (MUST remain final stage so default builds stay slim).
FROM base AS serving
USER finintel

# Listen on $PORT (default 8000) with configurable Granian worker count.
CMD ["sh", "-c", "exec uv run --no-sync granian --interface asgi --host 0.0.0.0 --port ${PORT:-8000} --workers ${FININTEL_WORKERS:-1} finintel.serving.api:app"]
