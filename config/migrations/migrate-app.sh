#!/bin/sh
set -eu

# The original Postgres volume may predate the application database.
psql --no-psqlrc --set=ON_ERROR_STOP=1 --dbname=postgres <<'SQL'
SELECT 'CREATE DATABASE finintel_app'
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'finintel_app')\gexec
SQL

set --
export LC_ALL=C
for migration in /app/migrations/app_v3_*.sql /app/migrations/pipeline_state_*.sql; do
    if [ -f "$migration" ]; then
        set -- "$@" --file="$migration"
    fi
done

exec psql --no-psqlrc --set=ON_ERROR_STOP=1 --single-transaction --dbname=finintel_app "$@"
