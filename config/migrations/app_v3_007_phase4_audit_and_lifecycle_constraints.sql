-- FinIntel Phase 4 — Idempotent CHECK constraint updates for existing finintel_app DBs
ALTER TABLE user_audit_logs
    DROP CONSTRAINT IF EXISTS user_audit_logs_outcome_check;
ALTER TABLE user_audit_logs
    ADD CONSTRAINT user_audit_logs_outcome_check
    CHECK (outcome IN ('SUCCESS', 'FAILURE', 'DENIED', 'DELIVERY_FAILED'));

ALTER TABLE issuer_lifecycle_events
    DROP CONSTRAINT IF EXISTS issuer_lifecycle_events_status_check;
ALTER TABLE issuer_lifecycle_events
    ADD CONSTRAINT issuer_lifecycle_events_status_check
    CHECK (status IN ('RECORDED', 'QUEUED_FOR_SYNC', 'SYNCED', 'FAILED'));
