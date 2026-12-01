-- Initialize isolated PostgreSQL databases for FinIntel:
--   1. ducklake_catalog: DuckLake catalog metadata
--   2. dagster_state:    Dagster run/event/schedule storage
--   3. finintel_app:     Identity, RBAC, PDPL consents, workspace, quota, pipeline_state, and audit logs
SELECT 'CREATE DATABASE ducklake_catalog'
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'ducklake_catalog')\gexec

SELECT 'CREATE DATABASE dagster_state'
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'dagster_state')\gexec

SELECT 'CREATE DATABASE finintel_app'
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'finintel_app')\gexec
