"""PostgreSQL DDL and advisory lock helpers for ``pipeline_state``."""

from __future__ import annotations

import hashlib
import re

from finintel.ingestion.hasher import MANIFEST_SIGNATURE_FIELDS

_SCHEMA_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]*$")

_MATERIAL_CHANGE_FIELDS: tuple[str, ...] = (
    "issuer_id",
    "payload_nature",
    *(field for field in MANIFEST_SIGNATURE_FIELDS if field != "provider_attrs_json"),
)

PIPELINE_STATE_TABLES: tuple[str, ...] = (
    "pipeline_steps",
    "active_snapshot",
    "pipeline_runs",
    "api_key_registry",
    "fhsc_pagination_watermarks",
    "disclosure_cooldowns",
    "ticker_watermarks",
    "provider_rate_limits",
    "filings_manifest",
    "filing_manifest_watermark",
)


def validate_schema_name(schema: str) -> str:
    """Validate that a PostgreSQL schema name is a safe ASCII identifier."""
    if not isinstance(schema, str) or _SCHEMA_RE.fullmatch(schema) is None:
        raise ValueError(f"Invalid PostgreSQL schema name: {schema!r}")
    return schema


def advisory_lock_key(schema: str, lock_name: str) -> int:
    """Derive a deterministic signed 64-bit integer key for ``pg_advisory_lock``."""
    raw = f"finintel:{schema}:{lock_name}".encode("utf-8")
    digest = hashlib.blake2b(raw, digest_size=8).digest()
    return int.from_bytes(digest, byteorder="big", signed=True)


def build_pipeline_state_ddl(schema: str = "pipeline_state") -> tuple[str, ...]:
    """Build idempotent PostgreSQL DDL statements for ``schema`` matching ``pipeline_state_001.sql``."""
    s = validate_schema_name(schema)
    sig_diff_sql = "\n           OR ".join(
        f"NEW.{col} IS DISTINCT FROM OLD.{col}" for col in MANIFEST_SIGNATURE_FIELDS
    )
    mat_diff_sql = "\n            OR ".join(
        f"NEW.{col} IS DISTINCT FROM OLD.{col}" for col in _MATERIAL_CHANGE_FIELDS
    )
    return (
        f"CREATE SCHEMA IF NOT EXISTS {s}",
        f"""
        CREATE TABLE IF NOT EXISTS {s}.pipeline_runs (
            seq_id BIGINT GENERATED ALWAYS AS IDENTITY,
            run_id TEXT PRIMARY KEY,
            started_at TEXT NOT NULL,
            finished_at TEXT NULL,
            status TEXT NOT NULL CHECK (
                status IN ('RUNNING', 'SUCCEEDED', 'PARTIAL_SUCCESS', 'FAILED', 'ABORTED_CIRCUIT_OPEN')
            ),
            trigger_mode TEXT NOT NULL,
            cli_args_json TEXT NOT NULL,
            git_commit_sha TEXT NULL,
            published_snapshot_id TEXT NULL,
            snapshot_publish_order INTEGER NULL
        )
        """,
        f"""
        CREATE TABLE IF NOT EXISTS {s}.pipeline_steps (
            step_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            run_id TEXT NOT NULL REFERENCES {s}.pipeline_runs(run_id) ON DELETE CASCADE,
            stage_name TEXT NOT NULL,
            issuer_id TEXT NULL,
            filing_id TEXT NULL,
            started_at TEXT NOT NULL,
            finished_at TEXT NULL,
            status TEXT NOT NULL CHECK (
                status IN ('RUNNING', 'SUCCEEDED', 'QUARANTINED', 'INCOMPLETE', 'SKIPPED_UNCHANGED', 'FAILED')
            ),
            attempt_count INTEGER NOT NULL DEFAULT 1,
            error_type TEXT NULL,
            error_message TEXT NULL
        )
        """,
        f"CREATE INDEX IF NOT EXISTS pipeline_steps_by_run ON {s}.pipeline_steps (run_id, step_id)",
        f"CREATE INDEX IF NOT EXISTS pipeline_steps_by_stage_status ON {s}.pipeline_steps (stage_name, status, step_id)",
        f"""
        CREATE TABLE IF NOT EXISTS {s}.api_key_registry (
            provider_name TEXT PRIMARY KEY,
            key_fingerprint TEXT NOT NULL,
            provisioned_at TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            package_version TEXT NOT NULL
        )
        """,
        f"""
        CREATE TABLE IF NOT EXISTS {s}.active_snapshot (
            singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
            snapshot_id TEXT NOT NULL,
            run_id TEXT NOT NULL REFERENCES {s}.pipeline_runs(run_id),
            published_at TEXT NOT NULL
        )
        """,
        f"""
        CREATE TABLE IF NOT EXISTS {s}.fhsc_pagination_watermarks (
            ticker TEXT NOT NULL,
            statement_type TEXT NOT NULL,
            period_type TEXT NOT NULL,
            last_status TEXT NOT NULL,
            completed_at TEXT NULL,
            last_run_id TEXT NULL,
            PRIMARY KEY (ticker, statement_type, period_type)
        )
        """,
        f"""
        CREATE TABLE IF NOT EXISTS {s}.disclosure_cooldowns (
            provider_key TEXT PRIMARY KEY,
            consecutive_failures INTEGER NOT NULL DEFAULT 0,
            cooldown_until TEXT NULL,
            last_http_status INTEGER NULL,
            last_error_type TEXT NULL,
            last_failure_at TEXT NULL,
            updated_at TEXT NOT NULL
        )
        """,
        f"""
        CREATE TABLE IF NOT EXISTS {s}.ticker_watermarks (
            ticker TEXT PRIMARY KEY,
            last_swept_at TEXT NULL,
            last_attempted_at TEXT NULL,
            last_filing_seen_date TEXT NULL,
            consecutive_failures INTEGER NOT NULL DEFAULT 0
        )
        """,
        f"""
        CREATE TABLE IF NOT EXISTS {s}.provider_rate_limits (
            host TEXT PRIMARY KEY,
            next_allowed_at_epoch DOUBLE PRECISION NOT NULL
        )
        """,
        f"""
        CREATE TABLE IF NOT EXISTS {s}.filings_manifest (
            filing_id TEXT PRIMARY KEY,
            issuer_id TEXT NOT NULL,
            ticker_at_filing TEXT NOT NULL,
            source_provider TEXT NOT NULL,
            connector_name TEXT NOT NULL,
            payload_nature TEXT NOT NULL,
            statement_type TEXT NOT NULL,
            statement_scope TEXT NOT NULL,
            period_type TEXT NOT NULL,
            fiscal_year INTEGER NOT NULL,
            fiscal_quarter INTEGER NULL,
            fiscal_year_start_date TEXT NOT NULL,
            period_start_date TEXT NOT NULL,
            period_end_date TEXT NOT NULL,
            published_at TEXT NULL,
            published_at_basis TEXT NOT NULL,
            effective_available_at TEXT NOT NULL,
            audit_status TEXT NOT NULL,
            audit_opinion TEXT NOT NULL,
            is_filed_late BOOLEAN NULL,
            revision_no INTEGER NOT NULL DEFAULT 1,
            revision_reason TEXT NOT NULL,
            fetched_at TEXT NOT NULL,
            payload_file_sha256 TEXT NOT NULL,
            canonical_content_sha256 TEXT NOT NULL,
            raw_archive_path TEXT NOT NULL,
            raw_record_locator TEXT NULL,
            provider_attrs_json TEXT NULL,
            manifest_sig_sha256 TEXT NULL
        )
        """,
        f"""
        CREATE UNIQUE INDEX IF NOT EXISTS filings_manifest_by_revision
        ON {s}.filings_manifest (
            source_provider, issuer_id, statement_type, statement_scope,
            period_type, period_end_date, revision_no
        )
        """,
        f"CREATE INDEX IF NOT EXISTS filings_manifest_by_provider_ticker ON {s}.filings_manifest (source_provider, ticker_at_filing)",
        f"CREATE INDEX IF NOT EXISTS filings_manifest_by_provider_issuer_sig ON {s}.filings_manifest (source_provider, issuer_id, filing_id, manifest_sig_sha256)",
        f"""
        CREATE TABLE IF NOT EXISTS {s}.filing_manifest_watermark (
            singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
            revision BIGINT NOT NULL DEFAULT 0
        )
        """,
        f"INSERT INTO {s}.filing_manifest_watermark (singleton, revision) SELECT 1, COUNT(*) FROM {s}.filings_manifest ON CONFLICT (singleton) DO NOTHING",
        f"""
        CREATE OR REPLACE FUNCTION {s}.invalidate_manifest_sig_on_update()
        RETURNS TRIGGER
        LANGUAGE plpgsql
        AS $$
        BEGIN
            IF NEW.manifest_sig_sha256 IS NOT NULL
               AND NEW.manifest_sig_sha256 IS NOT DISTINCT FROM OLD.manifest_sig_sha256
               AND (
                   {sig_diff_sql}
               )
            THEN
                NEW.manifest_sig_sha256 := NULL;
            END IF;
            RETURN NEW;
        END;
        $$
        """,
        f"DROP TRIGGER IF EXISTS filings_manifest_invalidate_sig_on_update ON {s}.filings_manifest",
        f"""
        CREATE TRIGGER filings_manifest_invalidate_sig_on_update
            BEFORE UPDATE ON {s}.filings_manifest
            FOR EACH ROW
            EXECUTE FUNCTION {s}.invalidate_manifest_sig_on_update()
        """,
        f"""
        CREATE OR REPLACE FUNCTION {s}.bump_manifest_watermark()
        RETURNS TRIGGER
        LANGUAGE plpgsql
        AS $$
        BEGIN
            IF TG_OP = 'UPDATE' THEN
                IF NOT (
                    {mat_diff_sql}
                ) THEN
                    RETURN NEW;
                END IF;
            END IF;
            UPDATE {s}.filing_manifest_watermark
            SET revision = revision + 1
            WHERE singleton = 1;
            RETURN COALESCE(NEW, OLD);
        END;
        $$
        """,
        f"DROP TRIGGER IF EXISTS filings_manifest_watermark_bump ON {s}.filings_manifest",
        f"""
        CREATE TRIGGER filings_manifest_watermark_bump
            AFTER INSERT OR UPDATE OR DELETE ON {s}.filings_manifest
            FOR EACH ROW
            EXECUTE FUNCTION {s}.bump_manifest_watermark()
        """,
    )
