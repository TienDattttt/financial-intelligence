-- FinIntel V4.0 — Forensic Early-Warning Investigation Agent Schema (`finintel_app`)
-- Target PostgreSQL: 16+
-- Spec: docs/superpowers/specs/2026-12-08-forensic-early-warning-agent-design.md (Revision v3)
-- Idempotent & 100% password-free DDL (safe for migrate-app.sh, tests/conftest.py, and re-runs).

CREATE SCHEMA IF NOT EXISTS langgraph_checkpoints;

CREATE TABLE IF NOT EXISTS forensic_investigation_runs (
    run_id UUID PRIMARY KEY,
    thread_id TEXT NOT NULL UNIQUE,
    dedup_key TEXT NOT NULL,
    ticker TEXT NOT NULL,
    snapshot_id TEXT NOT NULL,
    as_of_date DATE NOT NULL,
    trigger_type TEXT NOT NULL CHECK (
        trigger_type IN ('ALERT_EVENT', 'ON_DEMAND')
    ),
    trigger_event_id UUID NULL REFERENCES market_alert_events(event_id) ON DELETE SET NULL,
    trigger_event_ids_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    requested_by_user_id UUID NULL REFERENCES users(user_id) ON DELETE SET NULL,
    include_pdf BOOLEAN NOT NULL DEFAULT TRUE,
    hitl_enabled BOOLEAN NOT NULL DEFAULT FALSE,
    execution_mode TEXT NOT NULL DEFAULT 'LLM_CERTIFIED' CHECK (
        execution_mode IN ('LLM_CERTIFIED', 'DETERMINISTIC_ONLY')
    ),
    status TEXT NOT NULL CHECK (
        status IN (
            'PENDING',
            'RUNNING',
            'AWAITING_HUMAN',
            'RESUME_PENDING',
            'COMPLETED',
            'ABSTAINED',
            'FAILED',
            'CANCELLED'
        )
    ),
    lease_owner TEXT NULL,
    lease_expires_at TIMESTAMPTZ NULL,
    attempt_count SMALLINT NOT NULL DEFAULT 0 CHECK (attempt_count >= 0),
    max_attempts SMALLINT NOT NULL DEFAULT 3 CHECK (max_attempts >= 1),
    next_retry_at TIMESTAMPTZ NULL,
    awaiting_human_expires_at TIMESTAMPTZ NULL,
    interrupt_payload_json JSONB NULL,
    resume_payload_json JSONB NULL,
    resume_idempotency_key TEXT NULL,
    dossier_json JSONB NULL,
    evidence_ledger_json JSONB NULL,
    verifier_status TEXT NULL CHECK (
        verifier_status IS NULL
        OR verifier_status IN (
            'CERTIFIED',
            'REPAIRED_CERTIFIED',
            'ABSTAINED',
            'REJECTED'
        )
    ),
    compliance_passed BOOLEAN NULL,
    model_id TEXT NULL,
    prompt_version TEXT NOT NULL DEFAULT 'v4.0',
    input_tokens INTEGER NOT NULL DEFAULT 0 CHECK (input_tokens >= 0),
    output_tokens INTEGER NOT NULL DEFAULT 0 CHECK (output_tokens >= 0),
    estimated_cost_usd NUMERIC(10, 6) NOT NULL DEFAULT 0 CHECK (estimated_cost_usd >= 0),
    elapsed_ms INTEGER NULL CHECK (elapsed_ms IS NULL OR elapsed_ms >= 0),
    error_code TEXT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    completed_at TIMESTAMPTZ NULL
);

CREATE UNIQUE INDEX IF NOT EXISTS uq_forensic_runs_active_dedup
    ON forensic_investigation_runs (dedup_key)
    WHERE status IN (
        'PENDING',
        'RUNNING',
        'AWAITING_HUMAN',
        'RESUME_PENDING',
        'COMPLETED'
    );

CREATE INDEX IF NOT EXISTS ix_forensic_runs_queue
    ON forensic_investigation_runs (created_at)
    WHERE status IN ('PENDING', 'RESUME_PENDING');

CREATE INDEX IF NOT EXISTS ix_forensic_runs_trigger_event_ids_gin
    ON forensic_investigation_runs USING GIN (trigger_event_ids_json);

CREATE INDEX IF NOT EXISTS ix_forensic_runs_ticker_created
    ON forensic_investigation_runs (ticker, created_at DESC);

CREATE INDEX IF NOT EXISTS ix_forensic_runs_user_created
    ON forensic_investigation_runs (requested_by_user_id, created_at DESC)
    WHERE requested_by_user_id IS NOT NULL;

CREATE INDEX IF NOT EXISTS ix_forensic_runs_running_lease
    ON forensic_investigation_runs (lease_expires_at)
    WHERE status = 'RUNNING';

CREATE INDEX IF NOT EXISTS ix_forensic_runs_awaiting_exp
    ON forensic_investigation_runs (awaiting_human_expires_at)
    WHERE status = 'AWAITING_HUMAN';

CREATE TABLE IF NOT EXISTS forensic_investigation_steps (
    step_id UUID PRIMARY KEY,
    run_id UUID NOT NULL REFERENCES forensic_investigation_runs(run_id) ON DELETE CASCADE,
    step_index SMALLINT NOT NULL,
    node_name TEXT NOT NULL,
    tool_name TEXT NULL,
    tool_args_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    result_sha256 CHAR(64) NOT NULL,
    result_summary_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    latency_ms INTEGER NOT NULL DEFAULT 0 CHECK (latency_ms >= 0),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS ix_forensic_steps_run_idx
    ON forensic_investigation_steps (run_id, step_index, created_at);

CREATE TABLE IF NOT EXISTS forensic_pdf_extracts (
    pdf_sha256 CHAR(64) NOT NULL,
    doc_type TEXT NOT NULL,
    extractor_version TEXT NOT NULL,
    ticker TEXT NOT NULL,
    period_end_date DATE NULL,
    source_url TEXT NOT NULL,
    routed_pages INT[] NOT NULL DEFAULT '{}',
    extraction_mode TEXT NOT NULL CHECK (
        extraction_mode IN ('TEXT', 'VISION_FALLBACK', 'HTML_TEXT_FALLBACK')
    ),
    pii_redactions_count INTEGER NOT NULL DEFAULT 0 CHECK (pii_redactions_count >= 0),
    extracted_json JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (pdf_sha256, doc_type, extractor_version)
);

CREATE INDEX IF NOT EXISTS ix_forensic_pdf_extracts_ticker
    ON forensic_pdf_extracts (ticker, created_at DESC);

CREATE TABLE IF NOT EXISTS forensic_ops_escalations (
    escalation_id UUID PRIMARY KEY,
    run_id UUID NOT NULL REFERENCES forensic_investigation_runs(run_id) ON DELETE CASCADE,
    ticker TEXT NOT NULL,
    snapshot_id TEXT NOT NULL,
    approved_by_user_id UUID NULL REFERENCES users(user_id) ON DELETE SET NULL,
    approved_by_role TEXT NOT NULL DEFAULT 'INTERNAL_OPS',
    category TEXT NOT NULL CHECK (
        category IN (
            'TT99_DISTORTION',
            'PDF_CONTRADICTION',
            'FILING_ANOMALY',
            'REGULATORY_ESCALATION'
        )
    ),
    summary_vi TEXT NOT NULL,
    evidence_refs_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    status TEXT NOT NULL DEFAULT 'OPEN' CHECK (
        status IN ('OPEN', 'ACKNOWLEDGED', 'CLOSED')
    ),
    resolution_note TEXT NULL,
    resolved_by_user_id UUID NULL REFERENCES users(user_id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (run_id, category)
);

CREATE INDEX IF NOT EXISTS ix_forensic_escalations_status_created
    ON forensic_ops_escalations (status, created_at DESC);

CREATE INDEX IF NOT EXISTS ix_forensic_escalations_ticker
    ON forensic_ops_escalations (ticker, created_at DESC);

CREATE TABLE IF NOT EXISTS forensic_budget_ledger (
    bucket_key TEXT PRIMARY KEY,
    limit_usd NUMERIC(10, 6) NOT NULL CHECK (limit_usd >= 0),
    reserved_usd NUMERIC(10, 6) NOT NULL DEFAULT 0 CHECK (reserved_usd >= 0),
    spent_usd NUMERIC(10, 6) NOT NULL DEFAULT 0 CHECK (spent_usd >= 0),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS forensic_budget_reservations (
    reservation_id UUID PRIMARY KEY,
    run_id UUID NOT NULL UNIQUE REFERENCES forensic_investigation_runs(run_id) ON DELETE CASCADE,
    day_bucket_key TEXT NOT NULL,
    month_bucket_key TEXT NOT NULL,
    reserved_usd NUMERIC(10, 6) NOT NULL CHECK (reserved_usd >= 0),
    actual_usd NUMERIC(10, 6) NULL CHECK (actual_usd IS NULL OR actual_usd >= 0),
    status TEXT NOT NULL CHECK (status IN ('HELD', 'SETTLED', 'RELEASED')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    settled_at TIMESTAMPTZ NULL
);

CREATE INDEX IF NOT EXISTS ix_forensic_budget_res_status
    ON forensic_budget_reservations (status, created_at DESC);

CREATE OR REPLACE FUNCTION public.check_active_ops_user(p_user_id UUID)
RETURNS BOOLEAN
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
    SELECT EXISTS (
        SELECT 1
        FROM public.users
        WHERE user_id = p_user_id
          AND role = 'INTERNAL_OPS'
          AND is_active = TRUE
          AND deleted_at IS NULL
    );
$$;

REVOKE ALL ON FUNCTION public.check_active_ops_user(UUID) FROM PUBLIC;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'finintel_agent_worker') THEN
        GRANT USAGE ON SCHEMA public TO finintel_agent_worker;
        REVOKE DELETE ON TABLE
            public.forensic_investigation_runs,
            public.forensic_investigation_steps,
            public.forensic_pdf_extracts,
            public.forensic_ops_escalations,
            public.forensic_budget_ledger,
            public.forensic_budget_reservations
        FROM finintel_agent_worker;
        REVOKE UPDATE ON TABLE public.forensic_investigation_steps FROM finintel_agent_worker;
        GRANT SELECT, INSERT, UPDATE ON TABLE
            public.forensic_investigation_runs,
            public.forensic_pdf_extracts,
            public.forensic_ops_escalations,
            public.forensic_budget_ledger,
            public.forensic_budget_reservations
        TO finintel_agent_worker;
        GRANT SELECT, INSERT ON TABLE public.forensic_investigation_steps TO finintel_agent_worker;
        GRANT SELECT ON TABLE public.market_alert_events TO finintel_agent_worker;
        GRANT INSERT ON TABLE public.user_audit_logs TO finintel_agent_worker;
        GRANT USAGE, SELECT ON SEQUENCE public.user_audit_logs_audit_id_seq TO finintel_agent_worker;
        GRANT USAGE, CREATE ON SCHEMA langgraph_checkpoints TO finintel_agent_worker;
        GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA langgraph_checkpoints TO finintel_agent_worker;
        GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA langgraph_checkpoints TO finintel_agent_worker;
        GRANT EXECUTE ON FUNCTION public.check_active_ops_user(UUID) TO finintel_agent_worker;

        IF (
            SELECT rolsuper FROM pg_roles WHERE rolname = current_user
        ) OR pg_has_role(current_user, 'finintel_agent_worker', 'MEMBER') THEN
            GRANT SELECT, DELETE ON ALL TABLES IN SCHEMA langgraph_checkpoints TO CURRENT_USER;
            ALTER DEFAULT PRIVILEGES FOR ROLE finintel_agent_worker
                IN SCHEMA langgraph_checkpoints
                GRANT SELECT, DELETE ON TABLES TO CURRENT_USER;
        END IF;
    END IF;
END
$$;
