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
# KiWorks one-shot: serving-only image. The ml group (numpy/scipy/sklearn/
# shap/xgboost) is training-only — serving reads precomputed ML scores from
# DuckLake and imports no ml library at runtime (verified by a local no-ml
# boot test: /health/ready + overview 685 + FPT/HPG profiles all 200).
# Dropping it cuts cold `uv sync` from ~8m50s to ~1m33s and the image by ~1.2 GB.
# (Note: the env-67 account actually has 60 build minutes, not 20 — the
# ml-drop is still kept: it makes the API build fast and the image small.)
# The Dagster daemon image (phase 2)
# must re-add `--group ml` if it ever runs ML retraining from this image.
RUN uv sync --frozen --no-install-project --group platform --no-dev \
    && chown -R finintel:finintel /app

# Pre-install DuckDB extensions into the runtime user's extension dir.
# LOAD httpfs/ducklake/postgres FAILS in a fresh container (no extension files
# on disk, and LOAD does not download them) — the API then boots degraded
# (boot guard ContractViolationError, snapshot 422). Installing at build time
# (builder has internet) makes the LOADs work offline at runtime. (KiWorks
# env 67, 2026-12-02: proven by a fresh-HOME LOAD test + an in-KiWorks
# diagnostic pod, which read 685 issuers from S3 once httpfs was available.)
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

# KiWorks: listen on $PORT (default 8080) instead of hardcoded 8000.
CMD ["sh", "-c", "exec uv run --no-sync granian --interface asgi --host 0.0.0.0 --port ${PORT:-8000} --workers ${FININTEL_WORKERS:-1} finintel.serving.api:app"]
