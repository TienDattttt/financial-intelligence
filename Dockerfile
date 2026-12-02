# syntax=docker/dockerfile:1
FROM python:3.11-slim-bookworm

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
# Serving-only image: the ml group (numpy/scipy/sklearn/shap/xgboost) is
# training-only — serving reads precomputed ML scores from DuckLake and imports
# no ml library at runtime. Dropping it cuts cold `uv sync` from ~8m50s to ~1m33s
# and shrinks the image by ~1.2 GB. Any Dagster training image should re-add
# `--group ml` when running ML retraining.
RUN uv sync --frozen --no-install-project --group platform --no-dev \
    && chown -R finintel:finintel /app

# Pre-install DuckDB extensions into the runtime user's extension dir.
# LOAD httpfs/ducklake/postgres fails in a fresh container without local
# extension files (LOAD does not download them). Installing at build time makes
# offline runtime LOADs reliable across VPS and container deployments.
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

USER finintel

# Listen on $PORT (default 8000) with configurable Granian worker count.
CMD ["sh", "-c", "exec uv run --no-sync granian --interface asgi --host 0.0.0.0 --port ${PORT:-8000} --workers ${FININTEL_WORKERS:-1} finintel.serving.api:app"]
