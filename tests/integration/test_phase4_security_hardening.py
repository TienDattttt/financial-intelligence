"""Live PostgreSQL & Valkey integration tests for Phase 4 Task T4.1 security hardening."""

from __future__ import annotations

import os
import socket
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast
from uuid import uuid4

import psycopg
import pytest
import redis
from fastapi.testclient import TestClient

from finintel.api_gateway._pg_store import PostgresApiGatewayStore
from finintel.api_gateway.keys import generate_api_key
from finintel.api_gateway.rate_limiter import SlidingWindowRateLimiter
from finintel.auth._pg_store import PostgresAppStore
from finintel.auth.dependencies import UserRole, extract_client_ip
from finintel.auth.email import DeliveryResult, ResendEmailAdapter
from finintel.auth.passwords import sha256_hex
from finintel.auth.service import AuthService
from finintel.domain.compliance import CURRENT_CONSENT_POLICY_VERSION
from finintel.pipeline.state_store import StateStore
from finintel.quota.policies import current_quota_window
from finintel.serving.api import create_app
from finintel.storage.snapshot_publisher import SnapshotPublisher
from tests.unit.test_layer5_fastapi_serving import _build_synthetic_v2_tables


def _publish_real_snapshot(data_root: Path) -> None:
    tables = _build_synthetic_v2_tables()
    store = StateStore(data_root=data_root)
    store.initialize()
    store.start_run("run-t41-sec", "CLI_MANUAL", {}, None)
    publisher = SnapshotPublisher(
        data_root / "published" / "snapshots", state_store=store
    )
    publisher.publish("snap_t41_sec_001", tables, run_id="run-t41-sec")


def _flush_valkey_test_db() -> str:
    valkey_url = os.environ["FININTEL_VALKEY_URL"]
    client = redis.Redis.from_url(valkey_url, decode_responses=True)
    client.flushdb()
    return valkey_url


def _register_and_login(
    client: TestClient,
    *,
    email: str,
    password: str = "StrongPassword!2026",
) -> None:
    reg = client.post(
        "/api/v3/auth/register",
        json={
            "email": email,
            "password": password,
            "display_name": "Security Tester",
            "accepted_consent_version": CURRENT_CONSENT_POLICY_VERSION.version,
            "accept_account_core": True,
        },
    )
    assert reg.status_code == 201, reg.text
    login = client.post(
        "/api/v3/auth/login",
        json={"email": email, "password": password},
    )
    assert login.status_code == 200, login.text


def test_exports_require_auth_enforce_valkey_quota_and_bulkhead(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """T4.1: Anonymous exports get 401; authenticated USER hits 429 after 10/day; 404 refunds; bulkhead 503."""
    valkey_url = _flush_valkey_test_db()
    _publish_real_snapshot(tmp_path)
    monkeypatch.setenv("FININTEL_EXPORT_MAX_CONCURRENCY", "1")
    monkeypatch.setenv("FININTEL_EXPORT_SEMAPHORE_TIMEOUT", "0.05")

    app = create_app(data_root=tmp_path, valkey_url=valkey_url)
    with TestClient(app, base_url="https://testserver") as client:
        assert client.get("/api/v3/exports/companies/FPT.xlsx").status_code == 401
        assert client.get("/api/v3/exports/screener.xlsx").status_code == 401

        _register_and_login(client, email="quota_export@finintel.vn")

        # 404 unknown ticker must refund reserved export unit
        assert client.get("/api/v3/exports/companies/MISSING99.xlsx").status_code == 404

        for idx in range(10):
            res = client.get("/api/v3/exports/companies/FPT.xlsx")
            assert res.status_code == 200, f"Export {idx + 1} failed: {res.text}"
            assert res.headers.get("X-Quota-Limit") == "10"
            assert res.headers.get("X-Quota-Remaining") == str(9 - idx)

        blocked = client.get("/api/v3/exports/screener.xlsx")
        assert blocked.status_code == 429
        assert int(blocked.headers["Retry-After"]) >= 1
        assert blocked.headers.get("X-Quota-Remaining") == "0"

        # Saturate export bulkhead semaphore -> 503 without consuming quota
        client.get("/api/v3/exports/companies/FPT.xlsx")
        sem = app.state._export_semaphore
        assert sem.acquire(blocking=False)
        try:
            busy = client.get("/api/v3/exports/companies/FPT.xlsx")
            assert busy.status_code == 503
            assert busy.headers.get("Retry-After") == "2"
        finally:
            sem.release()


def test_extract_client_ip_trusts_only_configured_proxies_and_blocks_login_spoof(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """T4.1: Untrusted peers cannot spoof X-Forwarded-For to bypass login throttling."""
    valkey_url = _flush_valkey_test_db()
    _publish_real_snapshot(tmp_path)
    monkeypatch.setenv("FININTEL_TRUSTED_PROXIES", "172.16.0.0/12,127.0.0.1/32")

    untrusted_req = cast(
        Any,
        SimpleNamespace(
            client=SimpleNamespace(host="203.0.113.50"),
            headers={"x-forwarded-for": "198.51.100.1, 10.0.0.5"},
        ),
    )
    assert extract_client_ip(untrusted_req) == "203.0.113.50"

    trusted_req = cast(
        Any,
        SimpleNamespace(
            client=SimpleNamespace(host="172.18.0.10"),
            headers={"x-forwarded-for": "198.51.100.77, 203.0.113.99, 172.18.0.2"},
        ),
    )
    assert extract_client_ip(trusted_req) == "203.0.113.99"

    # When FININTEL_TRUSTED_PROXIES is empty, even loopback peer ignores XFF
    monkeypatch.setenv("FININTEL_TRUSTED_PROXIES", "")
    loopback_req = cast(
        Any,
        SimpleNamespace(
            client=SimpleNamespace(host="127.0.0.1"),
            headers={"x-forwarded-for": "198.51.100.2"},
        ),
    )
    assert extract_client_ip(loopback_req) == "127.0.0.1"

    # Login brute-force throttling cannot be bypassed by rotating XFF from untrusted client
    app = create_app(data_root=tmp_path, valkey_url=valkey_url)
    with TestClient(app, base_url="https://testserver") as client:
        for attempt in range(4):
            resp = client.post(
                "/api/v3/auth/login",
                json={
                    "email": "victim@finintel.vn",
                    "password": "WrongPassword!99",
                },
                headers={"X-Forwarded-For": f"198.51.100.{attempt + 10}"},
            )
            assert resp.status_code == 401
        throttled = client.post(
            "/api/v3/auth/login",
            json={
                "email": "victim@finintel.vn",
                "password": "WrongPassword!99",
            },
            headers={"X-Forwarded-For": "198.51.100.250"},
        )
        assert throttled.status_code == 429


def test_change_password_revokes_other_pg_sessions_and_failed_email_audits(
    tmp_path: Path,
) -> None:
    """T4.1: change_password revokes other PG sessions; failed Resend logs DELIVERY_FAILED."""
    valkey_url = _flush_valkey_test_db()
    _publish_real_snapshot(tmp_path)
    app = create_app(data_root=tmp_path, valkey_url=valkey_url)
    csrf = {"X-Requested-With": "FinIntel-Web"}

    with (
        TestClient(app, base_url="https://testserver") as client_a,
        TestClient(app, base_url="https://testserver") as client_b,
    ):
        _register_and_login(client_a, email="sessions_pg@finintel.vn")
        login_b = client_b.post(
            "/api/v3/auth/login",
            json={
                "email": "sessions_pg@finintel.vn",
                "password": "StrongPassword!2026",
            },
        )
        assert login_b.status_code == 200
        assert client_a.get("/api/v3/auth/me").status_code == 200
        assert client_b.get("/api/v3/auth/me").status_code == 200

        chg = client_a.post(
            "/api/v3/auth/password-change",
            json={
                "current_password": "StrongPassword!2026",
                "new_password": "EvenStrongerPassword!2027",
            },
            headers=csrf,
        )
        assert chg.status_code == 200, chg.text

        # Current session A remains valid; session B is revoked in PostgreSQL
        assert client_a.get("/api/v3/auth/me").status_code == 200
        assert client_b.get("/api/v3/auth/me").status_code == 401

        # Password reset without Resend API key logs DELIVERY_FAILED in Postgres user_audit_logs
        app_store = PostgresAppStore(os.environ["FININTEL_APP_PG_DSN"])
        auth_svc = AuthService(
            app_store,
            email_sender=ResendEmailAdapter(api_key=""),
        )
        res = ResendEmailAdapter(api_key="").send_password_reset_email(
            to_email="sessions_pg@finintel.vn",
            reset_token="tok-check",
            expires_minutes=15,
        )
        assert res == DeliveryResult(ok=False, error="RESEND_API_KEY_NOT_CONFIGURED")

        auth_svc.request_password_reset(
            email="sessions_pg@finintel.vn",
            client_ip="127.0.0.1",
        )
        user = app_store.get_user_by_email("sessions_pg@finintel.vn")
        assert user is not None
        logs, _ = app_store.list_audit_logs_ops(
            limit=20,
            offset=0,
            action="AUTH_PASSWORD_RESET_REQUEST",
            actor_user_id=user.user_id,
        )
        assert logs
        assert logs[0].outcome == "DELIVERY_FAILED"
        assert logs[0].metadata_json.get("dispatched") is False


def test_rate_limiter_ict_day_bucket_and_fail_closed_pg_revocation(
    tmp_path: Path,
) -> None:
    """T4.1: Rate limiter uses Asia/Ho_Chi_Minh daily reset and queries PG fail-closed when Valkey is down."""
    valkey_url = _flush_valkey_test_db()
    _publish_real_snapshot(tmp_path)

    # 2026-06-01T17:05:00Z == 2026-06-02T00:05:00+07:00 -> day_str is 2026-06-02 in ICT
    ts_ict_next_day = datetime(2026, 6, 1, 17, 5, 0, tzinfo=UTC)
    qdate, _ = current_quota_window(ts_ict_next_day)
    assert qdate.isoformat() == "2026-06-02"

    limiter_live = SlidingWindowRateLimiter(
        valkey_url=valkey_url,
        clock_fn=lambda: ts_ict_next_day.timestamp(),
    )
    kid = uuid4()
    decision = limiter_live.check_and_consume(
        key_id=kid, rate_limit_per_min=5, daily_limit=5
    )
    assert decision.allowed is True
    rclient = redis.Redis.from_url(valkey_url, decode_responses=True)
    assert rclient.get(f"finintel:b2b:rl:day:2026-06-02:{kid}") == "1"

    # Provision real RESEARCHER + B2B API keys in PostgreSQL
    pg_dsn = os.environ["FININTEL_APP_PG_DSN"]
    app_store = PostgresAppStore(pg_dsn)
    gw_store = PostgresApiGatewayStore(pg_dsn)
    auth_svc = AuthService(app_store)
    prof = auth_svc.register(
        email="b2b_sec@finintel.vn",
        password="StrongPassword!2026",
        display_name="B2B Security",
        accepted_consent_version=CURRENT_CONSENT_POLICY_VERSION.version,
        accept_account_core=True,
    )
    with psycopg.connect(pg_dsn) as conn:
        conn.execute(
            "UPDATE users SET role = %s WHERE user_id = %s",
            (UserRole.RESEARCHER.value, prof.user_id),
        )
        conn.commit()

    active_plain, active_prefix, active_hash = generate_api_key(prefix_mode="res")
    gw_store.create_api_key(
        user_id=prof.user_id,
        name="Active Key",
        key_prefix=active_prefix,
        key_hash=active_hash,
        scopes=("read:derived_risk",),
    )
    revoked_plain, revoked_prefix, revoked_hash = generate_api_key(prefix_mode="res")
    revoked_rec = gw_store.create_api_key(
        user_id=prof.user_id,
        name="Revoked Key",
        key_prefix=revoked_prefix,
        key_hash=revoked_hash,
        scopes=("read:derived_risk",),
    )
    gw_store.revoke_api_key(
        prof.user_id, revoked_rec.key_id, revoked_at=datetime.now(UTC)
    )

    # Bind an unused loopback port so Valkey connection is guaranteed refused (simulating Valkey down)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        dead_port = sock.getsockname()[1]

    dead_limiter = SlidingWindowRateLimiter(
        valkey_url=f"redis://127.0.0.1:{dead_port}/15",
        pg_dsn=pg_dsn,
    )
    assert dead_limiter.is_key_revoked_cached(revoked_hash) is True
    assert dead_limiter.is_key_revoked_cached(active_hash) is False
    assert dead_limiter.is_key_revoked_cached(sha256_hex("nonexistent")) is True

    # End-to-end HTTP check against /api/v3/open/companies/FPT/risk with dead Valkey
    app = create_app(data_root=tmp_path, valkey_url=f"redis://127.0.0.1:{dead_port}/15")
    with TestClient(app, base_url="https://testserver") as client:
        denied = client.get(
            "/api/v3/open/companies/FPT/risk",
            headers={"X-API-Key": revoked_plain},
        )
        assert denied.status_code == 401
        allowed = client.get(
            "/api/v3/open/companies/FPT/risk",
            headers={"X-API-Key": active_plain},
        )
        assert allowed.status_code == 200
