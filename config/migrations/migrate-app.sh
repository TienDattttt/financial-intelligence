#!/bin/sh
set -eu

# The original Postgres volume may predate the application database.
psql --no-psqlrc --set=ON_ERROR_STOP=1 --dbname=postgres <<'SQL'
SELECT 'CREATE DATABASE finintel_app'
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'finintel_app')\gexec
SQL

# Provision least-privilege agent-worker role only when password is supplied
# and the migrating role holds rolcreaterole or rolsuper (B-13).
if [ -n "${FININTEL_AGENT_PG_PASSWORD:-}" ]; then
    psql --no-psqlrc --set=ON_ERROR_STOP=1 --dbname=finintel_app \
        --set=agent_pg_password="$FININTEL_AGENT_PG_PASSWORD" <<'SQL'
SELECT format(
    'CREATE ROLE finintel_agent_worker LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD %L',
    :'agent_pg_password'
)
WHERE NOT EXISTS (
    SELECT 1 FROM pg_roles WHERE rolname = 'finintel_agent_worker'
)
  AND EXISTS (
    SELECT 1 FROM pg_roles
    WHERE rolname = current_user AND (rolsuper OR rolcreaterole)
)\gexec

SELECT format(
    'ALTER ROLE finintel_agent_worker WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD %L',
    :'agent_pg_password'
)
WHERE EXISTS (
    SELECT 1 FROM pg_roles WHERE rolname = 'finintel_agent_worker'
)
  AND EXISTS (
    SELECT 1 FROM pg_roles
    WHERE rolname = current_user AND (rolsuper OR rolcreaterole)
)\gexec
SQL
fi

# Provision least-privilege read-only DuckLake catalog role for agent-worker
# when FININTEL_DUCKLAKE_RO_PASSWORD is supplied and ducklake_catalog exists.
if [ -n "${FININTEL_DUCKLAKE_RO_PASSWORD:-}" ]; then
    HAS_DUCKLAKE_DB="$(psql --no-psqlrc -tAc "SELECT 1 FROM pg_database WHERE datname = 'ducklake_catalog'" --dbname=postgres || true)"
    if [ "$HAS_DUCKLAKE_DB" = "1" ]; then
        psql --no-psqlrc --set=ON_ERROR_STOP=1 --dbname=ducklake_catalog \
            --set=ducklake_ro_password="$FININTEL_DUCKLAKE_RO_PASSWORD" <<'SQL'
SELECT format(
    'CREATE ROLE finintel_ducklake_ro LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD %L',
    :'ducklake_ro_password'
)
WHERE NOT EXISTS (
    SELECT 1 FROM pg_roles WHERE rolname = 'finintel_ducklake_ro'
)
  AND EXISTS (
    SELECT 1 FROM pg_roles
    WHERE rolname = current_user AND (rolsuper OR rolcreaterole)
)\gexec

SELECT format(
    'ALTER ROLE finintel_ducklake_ro WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD %L',
    :'ducklake_ro_password'
)
WHERE EXISTS (
    SELECT 1 FROM pg_roles WHERE rolname = 'finintel_ducklake_ro'
)
  AND EXISTS (
    SELECT 1 FROM pg_roles
    WHERE rolname = current_user AND (rolsuper OR rolcreaterole)
)\gexec

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'finintel_ducklake_ro') THEN
        GRANT CONNECT ON DATABASE ducklake_catalog TO finintel_ducklake_ro;
        GRANT USAGE ON SCHEMA public TO finintel_ducklake_ro;
        REVOKE CREATE ON SCHEMA public FROM PUBLIC;
        REVOKE CREATE ON SCHEMA public FROM finintel_ducklake_ro;
        GRANT SELECT ON ALL TABLES IN SCHEMA public TO finintel_ducklake_ro;
        ALTER DEFAULT PRIVILEGES IN SCHEMA public
            GRANT SELECT ON TABLES TO finintel_ducklake_ro;
    END IF;
END
$$;
SQL
    fi
fi

set --
export LC_ALL=C
for migration in /app/migrations/app_v3_*.sql /app/migrations/app_v4_*.sql /app/migrations/pipeline_state_*.sql; do
    if [ -f "$migration" ]; then
        set -- "$@" --file="$migration"
    fi
done

exec psql --no-psqlrc --set=ON_ERROR_STOP=1 --single-transaction --dbname=finintel_app "$@"
