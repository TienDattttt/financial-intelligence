-- FinIntel V3.0 — Non-Commercial Fair-Use Quota (`finintel_app`)
-- Target PostgreSQL: 16+

CREATE TABLE IF NOT EXISTS usage_quota_daily (
    quota_date DATE NOT NULL,
    user_id UUID NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    meter TEXT NOT NULL CHECK (meter IN ('xlsx_export', 'api_call')),
    used_count INTEGER NOT NULL DEFAULT 0 CHECK (used_count >= 0),
    daily_limit INTEGER NOT NULL CHECK (daily_limit >= 0),
    reset_at TIMESTAMPTZ NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (quota_date, user_id, meter)
);

CREATE INDEX IF NOT EXISTS idx_usage_quota_daily_user_date
    ON usage_quota_daily (user_id, quota_date DESC);
