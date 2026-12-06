-- FinIntel V3.2 — Mobile Continuity, Bearer Session Rotation, Expo Push & Handoff Schema (`finintel_app`)
-- Target PostgreSQL: 16+
-- Idempotency: Safe to replay on every migrate-app.sh startup inside --single-transaction.

-- 1. Mobile Bearer sessions & 60s grace-window token rotation
ALTER TABLE user_sessions
    ADD COLUMN IF NOT EXISTS device_label VARCHAR(48) NULL,
    ADD COLUMN IF NOT EXISTS max_expires_at TIMESTAMPTZ NULL,
    ADD COLUMN IF NOT EXISTS previous_token_sha256 TEXT NULL,
    ADD COLUMN IF NOT EXISTS rotated_at TIMESTAMPTZ NULL;

CREATE INDEX IF NOT EXISTS idx_user_sessions_previous_token
    ON user_sessions (previous_token_sha256)
    WHERE previous_token_sha256 IS NOT NULL;

-- 2. Mobile push notification devices (Expo Push tokens)
CREATE TABLE IF NOT EXISTS alert_push_devices (
    device_id UUID PRIMARY KEY,
    user_id UUID NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    session_id UUID NULL REFERENCES user_sessions(session_id) ON DELETE SET NULL,
    expo_push_token TEXT UNIQUE NOT NULL,
    platform TEXT NOT NULL CHECK (platform IN ('ios', 'android')),
    device_label VARCHAR(48) NULL,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_alert_push_devices_user_active
    ON alert_push_devices (user_id, is_active);

CREATE INDEX IF NOT EXISTS idx_alert_push_devices_session
    ON alert_push_devices (session_id);

-- 3. Alert subscription push opt-in flag (defaults TRUE for mobile opt-in preservation)
ALTER TABLE alert_subscriptions
    ADD COLUMN IF NOT EXISTS push_enabled BOOLEAN NOT NULL DEFAULT TRUE;

-- 4. Extend webhook_deliveries.channel CHECK constraint with EXPO_PUSH
DO $$
DECLARE
    v_conname TEXT;
BEGIN
    FOR v_conname IN
        SELECT c.conname
        FROM pg_constraint c
        JOIN pg_attribute a
          ON a.attrelid = c.conrelid
         AND a.attnum = ANY (c.conkey)
        WHERE c.conrelid = 'webhook_deliveries'::regclass
          AND c.contype = 'c'
          AND a.attname = 'channel'
    LOOP
        EXECUTE format(
            'ALTER TABLE webhook_deliveries DROP CONSTRAINT IF EXISTS %I',
            v_conname
        );
    END LOOP;
END $$;

ALTER TABLE webhook_deliveries
    DROP CONSTRAINT IF EXISTS webhook_deliveries_channel_check;
ALTER TABLE webhook_deliveries
    ADD CONSTRAINT webhook_deliveries_channel_check
    CHECK (channel IN ('IN_APP', 'TELEGRAM', 'EMAIL_DIGEST', 'WEBHOOK', 'EXPO_PUSH'));

-- 5. Standalone VPS alert-dispatcher snapshot watermark
CREATE TABLE IF NOT EXISTS alert_dispatch_watermark (
    dispatcher_key TEXT PRIMARY KEY,
    last_snapshot_id TEXT NOT NULL,
    last_ducklake_version BIGINT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 6. Desktop <-> Mobile workspace continuity handoff state
CREATE TABLE IF NOT EXISTS workspace_handoff_state (
    user_id UUID PRIMARY KEY REFERENCES users(user_id) ON DELETE CASCADE,
    route TEXT NOT NULL,
    ticker TEXT NULL,
    tab TEXT NULL,
    period TEXT NULL,
    scope TEXT NULL,
    source_device TEXT NOT NULL CHECK (source_device IN ('web', 'mobile')),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
