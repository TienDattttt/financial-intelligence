-- FinIntel V3.2 — Pipeline State, Filing Manifest, Locks & Pacing Schema (`finintel_app`)
-- Target PostgreSQL: 16+
-- Durable, multi-worker PostgreSQL pipeline state.

CREATE SCHEMA IF NOT EXISTS pipeline_state;

CREATE TABLE IF NOT EXISTS pipeline_state.pipeline_runs (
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
);

CREATE TABLE IF NOT EXISTS pipeline_state.pipeline_steps (
    step_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES pipeline_state.pipeline_runs(run_id) ON DELETE CASCADE,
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
);

CREATE INDEX IF NOT EXISTS pipeline_steps_by_run
    ON pipeline_state.pipeline_steps (run_id, step_id);

CREATE INDEX IF NOT EXISTS pipeline_steps_by_stage_status
    ON pipeline_state.pipeline_steps (stage_name, status, step_id);

CREATE TABLE IF NOT EXISTS pipeline_state.api_key_registry (
    provider_name TEXT PRIMARY KEY,
    key_fingerprint TEXT NOT NULL,
    provisioned_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    package_version TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS pipeline_state.active_snapshot (
    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
    snapshot_id TEXT NOT NULL,
    run_id TEXT NOT NULL REFERENCES pipeline_state.pipeline_runs(run_id),
    published_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS pipeline_state.fhsc_pagination_watermarks (
    ticker TEXT NOT NULL,
    statement_type TEXT NOT NULL,
    period_type TEXT NOT NULL,
    last_status TEXT NOT NULL,
    completed_at TEXT NULL,
    last_run_id TEXT NULL,
    PRIMARY KEY (ticker, statement_type, period_type)
);

CREATE TABLE IF NOT EXISTS pipeline_state.disclosure_cooldowns (
    provider_key TEXT PRIMARY KEY,
    consecutive_failures INTEGER NOT NULL DEFAULT 0,
    cooldown_until TEXT NULL,
    last_http_status INTEGER NULL,
    last_error_type TEXT NULL,
    last_failure_at TEXT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS pipeline_state.ticker_watermarks (
    ticker TEXT PRIMARY KEY,
    last_swept_at TEXT NULL,
    last_attempted_at TEXT NULL,
    last_filing_seen_date TEXT NULL,
    consecutive_failures INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS pipeline_state.provider_rate_limits (
    host TEXT PRIMARY KEY,
    next_allowed_at_epoch DOUBLE PRECISION NOT NULL
);

CREATE TABLE IF NOT EXISTS pipeline_state.filings_manifest (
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
);

CREATE UNIQUE INDEX IF NOT EXISTS filings_manifest_by_revision
    ON pipeline_state.filings_manifest (
        source_provider, issuer_id, statement_type, statement_scope,
        period_type, period_end_date, revision_no
    );

CREATE INDEX IF NOT EXISTS filings_manifest_by_provider_ticker
    ON pipeline_state.filings_manifest (source_provider, ticker_at_filing);

CREATE INDEX IF NOT EXISTS filings_manifest_by_provider_issuer_sig
    ON pipeline_state.filings_manifest (
        source_provider, issuer_id, filing_id, manifest_sig_sha256
    );

CREATE TABLE IF NOT EXISTS pipeline_state.filing_manifest_watermark (
    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
    revision BIGINT NOT NULL DEFAULT 0
);

INSERT INTO pipeline_state.filing_manifest_watermark (singleton, revision)
SELECT 1, COUNT(*) FROM pipeline_state.filings_manifest
ON CONFLICT (singleton) DO NOTHING;

CREATE OR REPLACE FUNCTION pipeline_state.invalidate_manifest_sig_on_update()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    IF NEW.manifest_sig_sha256 IS NOT NULL
       AND NEW.manifest_sig_sha256 IS NOT DISTINCT FROM OLD.manifest_sig_sha256
       AND (
           NEW.canonical_content_sha256 IS DISTINCT FROM OLD.canonical_content_sha256
           OR NEW.payload_file_sha256 IS DISTINCT FROM OLD.payload_file_sha256
           OR NEW.published_at IS DISTINCT FROM OLD.published_at
           OR NEW.published_at_basis IS DISTINCT FROM OLD.published_at_basis
           OR NEW.effective_available_at IS DISTINCT FROM OLD.effective_available_at
           OR NEW.is_filed_late IS DISTINCT FROM OLD.is_filed_late
           OR NEW.statement_scope IS DISTINCT FROM OLD.statement_scope
           OR NEW.audit_status IS DISTINCT FROM OLD.audit_status
           OR NEW.audit_opinion IS DISTINCT FROM OLD.audit_opinion
           OR NEW.revision_reason IS DISTINCT FROM OLD.revision_reason
           OR NEW.fiscal_year_start_date IS DISTINCT FROM OLD.fiscal_year_start_date
           OR NEW.period_start_date IS DISTINCT FROM OLD.period_start_date
           OR NEW.period_end_date IS DISTINCT FROM OLD.period_end_date
           OR NEW.revision_no IS DISTINCT FROM OLD.revision_no
           OR NEW.statement_type IS DISTINCT FROM OLD.statement_type
           OR NEW.period_type IS DISTINCT FROM OLD.period_type
           OR NEW.fiscal_year IS DISTINCT FROM OLD.fiscal_year
           OR NEW.fiscal_quarter IS DISTINCT FROM OLD.fiscal_quarter
           OR NEW.ticker_at_filing IS DISTINCT FROM OLD.ticker_at_filing
           OR NEW.source_provider IS DISTINCT FROM OLD.source_provider
           OR NEW.connector_name IS DISTINCT FROM OLD.connector_name
           OR NEW.raw_archive_path IS DISTINCT FROM OLD.raw_archive_path
           OR NEW.raw_record_locator IS DISTINCT FROM OLD.raw_record_locator
           OR NEW.provider_attrs_json IS DISTINCT FROM OLD.provider_attrs_json
       )
    THEN
        NEW.manifest_sig_sha256 := NULL;
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS filings_manifest_invalidate_sig_on_update
    ON pipeline_state.filings_manifest;

CREATE TRIGGER filings_manifest_invalidate_sig_on_update
    BEFORE UPDATE ON pipeline_state.filings_manifest
    FOR EACH ROW
    EXECUTE FUNCTION pipeline_state.invalidate_manifest_sig_on_update();

CREATE OR REPLACE FUNCTION pipeline_state.bump_manifest_watermark()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    IF TG_OP = 'UPDATE' THEN
        IF NOT (
            NEW.issuer_id IS DISTINCT FROM OLD.issuer_id
            OR NEW.payload_nature IS DISTINCT FROM OLD.payload_nature
            OR NEW.canonical_content_sha256 IS DISTINCT FROM OLD.canonical_content_sha256
            OR NEW.payload_file_sha256 IS DISTINCT FROM OLD.payload_file_sha256
            OR NEW.published_at IS DISTINCT FROM OLD.published_at
            OR NEW.published_at_basis IS DISTINCT FROM OLD.published_at_basis
            OR NEW.effective_available_at IS DISTINCT FROM OLD.effective_available_at
            OR NEW.is_filed_late IS DISTINCT FROM OLD.is_filed_late
            OR NEW.statement_scope IS DISTINCT FROM OLD.statement_scope
            OR NEW.audit_status IS DISTINCT FROM OLD.audit_status
            OR NEW.audit_opinion IS DISTINCT FROM OLD.audit_opinion
            OR NEW.revision_reason IS DISTINCT FROM OLD.revision_reason
            OR NEW.fiscal_year_start_date IS DISTINCT FROM OLD.fiscal_year_start_date
            OR NEW.period_start_date IS DISTINCT FROM OLD.period_start_date
            OR NEW.period_end_date IS DISTINCT FROM OLD.period_end_date
            OR NEW.revision_no IS DISTINCT FROM OLD.revision_no
            OR NEW.statement_type IS DISTINCT FROM OLD.statement_type
            OR NEW.period_type IS DISTINCT FROM OLD.period_type
            OR NEW.fiscal_year IS DISTINCT FROM OLD.fiscal_year
            OR NEW.fiscal_quarter IS DISTINCT FROM OLD.fiscal_quarter
            OR NEW.ticker_at_filing IS DISTINCT FROM OLD.ticker_at_filing
            OR NEW.source_provider IS DISTINCT FROM OLD.source_provider
            OR NEW.connector_name IS DISTINCT FROM OLD.connector_name
            OR NEW.raw_archive_path IS DISTINCT FROM OLD.raw_archive_path
            OR NEW.raw_record_locator IS DISTINCT FROM OLD.raw_record_locator
        ) THEN
            RETURN NEW;
        END IF;
    END IF;
    UPDATE pipeline_state.filing_manifest_watermark
    SET revision = revision + 1
    WHERE singleton = 1;
    RETURN COALESCE(NEW, OLD);
END;
$$;

DROP TRIGGER IF EXISTS filings_manifest_watermark_bump
    ON pipeline_state.filings_manifest;

CREATE TRIGGER filings_manifest_watermark_bump
    AFTER INSERT OR UPDATE OR DELETE ON pipeline_state.filings_manifest
    FOR EACH ROW
    EXECUTE FUNCTION pipeline_state.bump_manifest_watermark();
