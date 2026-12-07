-- FinIntel V3.3 — Security Audit Run-1 Schema & Constraint Hardening (`finintel_app`)
-- Target PostgreSQL: 16+
-- Idempotency: Safe to replay on every migrate-app.sh startup inside --single-transaction.

-- 1. Outbound Resend email batch accounting (prevents INSTANT N:1 daily quota amplification)
ALTER TABLE webhook_deliveries
    ADD COLUMN IF NOT EXISTS email_batch_id UUID NULL;

CREATE INDEX IF NOT EXISTS idx_webhook_deliveries_email_sent_day
    ON webhook_deliveries (channel, status, delivered_at)
    WHERE channel = 'EMAIL_DIGEST' AND status = 'SENT';

-- 2. Personal webhook non-empty URL & HMAC secret invariant
UPDATE alert_subscriptions
SET webhook_enabled = FALSE
WHERE webhook_enabled = TRUE
  AND (
      webhook_url IS NULL
      OR btrim(webhook_url) = ''
      OR webhook_secret_hmac IS NULL
      OR btrim(webhook_secret_hmac) = ''
  );

ALTER TABLE alert_subscriptions
    DROP CONSTRAINT IF EXISTS chk_alert_subscriptions_webhook_secret;

ALTER TABLE alert_subscriptions
    ADD CONSTRAINT chk_alert_subscriptions_webhook_secret CHECK (
        NOT webhook_enabled
        OR (
            webhook_url IS NOT NULL
            AND btrim(webhook_url) <> ''
            AND webhook_secret_hmac IS NOT NULL
            AND btrim(webhook_secret_hmac) <> ''
        )
    );

-- 3. B2B webhook per-user URL uniqueness and consecutive-failure circuit breaker counter
ALTER TABLE b2b_webhook_endpoints
    ADD COLUMN IF NOT EXISTS consecutive_failures INTEGER NOT NULL DEFAULT 0;

DELETE FROM b2b_webhook_endpoints a
USING b2b_webhook_endpoints b
WHERE a.user_id = b.user_id
  AND a.url = b.url
  AND (
      a.created_at > b.created_at
      OR (a.created_at = b.created_at AND a.endpoint_id::text > b.endpoint_id::text)
  );

CREATE UNIQUE INDEX IF NOT EXISTS uq_b2b_webhook_endpoints_user_url
    ON b2b_webhook_endpoints (user_id, url);

-- 4. Bounded endpoint path length on api_key_usage_daily
UPDATE api_key_usage_daily
SET endpoint = left(endpoint, 128)
WHERE char_length(endpoint) > 128;

ALTER TABLE api_key_usage_daily
    DROP CONSTRAINT IF EXISTS chk_api_key_usage_endpoint_len;

ALTER TABLE api_key_usage_daily
    ADD CONSTRAINT chk_api_key_usage_endpoint_len CHECK (char_length(endpoint) <= 128);
