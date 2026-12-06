"""Tests for idempotent mobile support migration (app_v3_008_mobile_support.sql)."""

from __future__ import annotations

import os
import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS_DIR = REPO_ROOT / "config" / "migrations"
MIGRATION_007 = "app_v3_007_phase4_audit_and_lifecycle_constraints.sql"
MIGRATION_008 = "app_v3_008_mobile_support.sql"


def _strip_sql_comments(sql_text: str) -> str:
    """Remove SQL line comments and collapse whitespace for structural DDL checks."""
    lines = [re.sub(r"--.*$", "", line) for line in sql_text.splitlines()]
    return re.sub(r"\s+", " ", " ".join(lines)).strip()


def test_migration_008_exists_sorts_after_007_and_is_idempotent() -> None:
    """Verify migration 008 sorts after 007 in C locale and uses idempotent DDL."""
    migration_files = sorted(
        (p.name for p in MIGRATIONS_DIR.glob("app_v3_*.sql")),
        key=lambda name: name.encode("utf-8"),
    )
    assert MIGRATION_007 in migration_files
    assert MIGRATION_008 in migration_files
    assert migration_files.index(MIGRATION_008) > migration_files.index(MIGRATION_007)

    ddl_path = MIGRATIONS_DIR / MIGRATION_008
    raw_sql = ddl_path.read_text(encoding="utf-8")
    normalized = _strip_sql_comments(raw_sql)
    upper_sql = normalized.upper()

    # 1. Every CREATE TABLE must use IF NOT EXISTS.
    create_tables = re.findall(
        r"\bCREATE\s+TABLE\b(?:\s+IF\s+NOT\s+EXISTS\b)?", upper_sql
    )
    assert create_tables, "Expected at least one CREATE TABLE statement"
    assert all("IF NOT EXISTS" in stmt for stmt in create_tables)

    # 2. Every ADD COLUMN must use IF NOT EXISTS.
    add_columns = re.findall(r"\bADD\s+COLUMN\b(?:\s+IF\s+NOT\s+EXISTS\b)?", upper_sql)
    assert add_columns, "Expected at least one ADD COLUMN statement"
    assert all("IF NOT EXISTS" in stmt for stmt in add_columns)

    # 3. Every CREATE INDEX / CREATE UNIQUE INDEX must use IF NOT EXISTS.
    create_indexes = re.findall(
        r"\bCREATE\s+(?:UNIQUE\s+)?INDEX\b(?:\s+IF\s+NOT\s+EXISTS\b)?",
        upper_sql,
    )
    assert create_indexes, "Expected at least one CREATE INDEX statement"
    assert all("IF NOT EXISTS" in stmt for stmt in create_indexes)

    # 4. Constraint update drops before adding idempotently.
    drop_idx = upper_sql.find(
        "DROP CONSTRAINT IF EXISTS WEBHOOK_DELIVERIES_CHANNEL_CHECK"
    )
    add_idx = upper_sql.find("ADD CONSTRAINT WEBHOOK_DELIVERIES_CHANNEL_CHECK")
    assert drop_idx != -1, (
        "Missing DROP CONSTRAINT IF EXISTS webhook_deliveries_channel_check"
    )
    assert add_idx != -1, "Missing ADD CONSTRAINT webhook_deliveries_channel_check"
    assert drop_idx < add_idx

    # 5. Required schema objects across all 6 mobile support additions:
    # (a) user_sessions mobile columns & partial index
    for fragment in (
        "ALTER TABLE user_sessions",
        "device_label VARCHAR(48) NULL",
        "max_expires_at TIMESTAMPTZ NULL",
        "previous_token_sha256 TEXT NULL",
        "rotated_at TIMESTAMPTZ NULL",
        "ON user_sessions (previous_token_sha256) WHERE previous_token_sha256 IS NOT NULL",
    ):
        assert fragment.lower() in normalized.lower(), (
            f"Missing user_sessions fragment: {fragment}"
        )

    # (b) alert_push_devices table & indexes
    for fragment in (
        "CREATE TABLE IF NOT EXISTS alert_push_devices",
        "device_id UUID PRIMARY KEY",
        "user_id UUID NOT NULL REFERENCES users(user_id) ON DELETE CASCADE",
        "session_id UUID NULL REFERENCES user_sessions(session_id) ON DELETE SET NULL",
        "expo_push_token TEXT UNIQUE NOT NULL",
        "platform TEXT NOT NULL CHECK (platform IN ('ios', 'android'))",
        "device_label VARCHAR(48) NULL",
        "is_active BOOLEAN NOT NULL DEFAULT TRUE",
        "ON alert_push_devices (user_id, is_active)",
        "ON alert_push_devices (session_id)",
    ):
        assert fragment.lower() in normalized.lower(), (
            f"Missing alert_push_devices fragment: {fragment}"
        )

    # (c) alert_subscriptions.push_enabled
    assert "alter table alert_subscriptions" in normalized.lower()
    assert (
        "add column if not exists push_enabled boolean not null default true"
        in normalized.lower()
    )

    # (d) webhook_deliveries channel check includes EXPO_PUSH
    for channel in (
        "'IN_APP'",
        "'TELEGRAM'",
        "'EMAIL_DIGEST'",
        "'WEBHOOK'",
        "'EXPO_PUSH'",
    ):
        assert channel in normalized, (
            f"Missing channel {channel} in webhook_deliveries check"
        )

    # (e) alert_dispatch_watermark table
    for fragment in (
        "CREATE TABLE IF NOT EXISTS alert_dispatch_watermark",
        "dispatcher_key TEXT PRIMARY KEY",
        "last_snapshot_id TEXT NOT NULL",
        "last_ducklake_version BIGINT NULL",
    ):
        assert fragment.lower() in normalized.lower(), (
            f"Missing alert_dispatch_watermark fragment: {fragment}"
        )

    # (f) workspace_handoff_state table
    for fragment in (
        "CREATE TABLE IF NOT EXISTS workspace_handoff_state",
        "user_id UUID PRIMARY KEY REFERENCES users(user_id) ON DELETE CASCADE",
        "route TEXT NOT NULL",
        "ticker TEXT NULL",
        "tab TEXT NULL",
        "period TEXT NULL",
        "scope TEXT NULL",
        "source_device TEXT NOT NULL CHECK (source_device IN ('web', 'mobile'))",
    ):
        assert fragment.lower() in normalized.lower(), (
            f"Missing workspace_handoff_state fragment: {fragment}"
        )


def test_migration_008_double_apply_postgres() -> None:
    """When FININTEL_TEST_PG_DSN is set, execute all app_v3_*.sql files twice in PostgreSQL."""
    dsn = os.getenv("FININTEL_TEST_PG_DSN", "").strip()
    if not dsn:
        return

    import psycopg

    migration_paths = sorted(
        MIGRATIONS_DIR.glob("app_v3_*.sql"),
        key=lambda path: path.name.encode("utf-8"),
    )
    assert any(p.name == MIGRATION_008 for p in migration_paths)

    with psycopg.connect(dsn, connect_timeout=10) as conn:
        for _attempt in range(2):
            with conn.transaction():
                for path in migration_paths:
                    conn.execute(path.read_text(encoding="utf-8"))

        tables = {
            row[0]
            for row in conn.execute(
                """
                SELECT table_name
                FROM information_schema.tables
                WHERE table_schema = current_schema()
                """
            ).fetchall()
        }
        assert {
            "alert_push_devices",
            "alert_dispatch_watermark",
            "workspace_handoff_state",
        }.issubset(tables)

        session_cols = {
            row[0]
            for row in conn.execute(
                """
                SELECT column_name
                FROM information_schema.columns
                WHERE table_schema = current_schema()
                  AND table_name = 'user_sessions'
                """
            ).fetchall()
        }
        assert {
            "device_label",
            "max_expires_at",
            "previous_token_sha256",
            "rotated_at",
        }.issubset(session_cols)

        sub_cols = {
            row[0]
            for row in conn.execute(
                """
                SELECT column_name
                FROM information_schema.columns
                WHERE table_schema = current_schema()
                  AND table_name = 'alert_subscriptions'
                """
            ).fetchall()
        }
        assert "push_enabled" in sub_cols

        check_def_row = conn.execute(
            """
            SELECT pg_get_constraintdef(c.oid)
            FROM pg_constraint c
            WHERE c.conrelid = 'webhook_deliveries'::regclass
              AND c.conname = 'webhook_deliveries_channel_check'
            """
        ).fetchone()
        assert check_def_row is not None
        assert "EXPO_PUSH" in str(check_def_row[0])
