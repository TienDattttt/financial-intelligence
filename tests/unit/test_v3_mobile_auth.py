"""Unit and integration tests for V3.2 Mobile Bearer Auth, Grace-Window Rotation, CSRF, Rate Limits, and CORS."""

from __future__ import annotations

import os
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import polars as pl
import psycopg
import pytest

from finintel.auth._pg_store import PostgresAppStore
from finintel.auth._store import InMemoryAppStore
from finintel.auth.dependencies import SESSION_COOKIE_NAME, UserRole
from finintel.auth.email import InMemoryEmailOutbox
from finintel.auth.passwords import sha256_hex
from finintel.auth.service import AuthService
from finintel.domain.compliance import CURRENT_CONSENT_POLICY_VERSION
from finintel.pipeline.state_store import StateStore
from finintel.storage.snapshot_publisher import SnapshotPublisher

WEB_CSRF_HEADERS = {"X-Requested-With": "FinIntel-Web"}
MOBILE_CSRF_HEADERS = {"X-Requested-With": "FinIntel-Mobile"}


def _publish_minimal_snapshot(tmp_path: Path) -> Path:
    data_root = tmp_path / "data_mobile_auth_test"
    issuers = pl.DataFrame(
        {
            "issuer_id": ["HPG"],
            "ticker": ["HPG"],
            "exchange": ["HOSE"],
            "company_name_vn": ["Tập đoàn Hòa Phát"],
            "accounting_regime": ["CORPORATE"],
            "icb_code_level2": ["1700"],
            "icb_name_level2": ["Tài nguyên Cơ bản"],
            "icb_code_level3": ["1750"],
            "icb_name_level3": ["Kim loại"],
            "industry_snapshot_date": [date(2024, 1, 1)],
            "delisted_date": [None],
        },
        schema_overrides={"delisted_date": pl.Date},
    )
    snapshots_root = data_root / "published" / "snapshots"
    store = StateStore(data_root=data_root)
    store.initialize()
    store.start_run("run-mobile-test", "CLI_MANUAL", {}, None)
    publisher = SnapshotPublisher(snapshots_root, state_store=store)
    publisher.publish(
        "snap_v3_mobile_auth",
        {"issuers.parquet": issuers},
        run_id="run-mobile-test",
    )
    return data_root


def _build_test_app(
    tmp_path: Path,
    *,
    cors_origins: list[str] | None = None,
) -> tuple[Any, PostgresAppStore, str]:
    from finintel.serving.api import create_app

    app_dsn = os.environ["FININTEL_APP_PG_DSN"]
    data_root = _publish_minimal_snapshot(tmp_path)
    app = create_app(
        data_root=data_root,
        valkey_url="",
        cors_origins=cors_origins,
    )
    store = PostgresAppStore(app_dsn)
    app.state._app_store = store
    app.state._email_sender = InMemoryEmailOutbox()
    return app, store, app_dsn


def _register_user(
    client: Any,
    *,
    email: str,
    password: str = "MobileAuthPass!2026",
) -> str:
    res = client.post(
        "/api/v3/auth/register",
        json={
            "email": email,
            "password": password,
            "display_name": "Mobile Tester",
            "accepted_consent_version": CURRENT_CONSENT_POLICY_VERSION.version,
            "accept_account_core": True,
        },
    )
    assert res.status_code == 201, res.text
    return str(res.json()["user_id"])


def test_mobile_login_returns_bearer_token_and_device_label(tmp_path: Path) -> None:
    """Mobile login returns opaque Bearer token (+7d/+30d TTLs), sanitized device_label, and no Set-Cookie."""
    pytest.importorskip("fastapi")
    pytest.importorskip("argon2")
    from fastapi.testclient import TestClient

    app, store, _ = _build_test_app(tmp_path)
    with TestClient(app, base_url="https://testserver") as client:
        _register_user(client, email="mobile1@finintel.vn")

        before = datetime.now(UTC)
        r_login = client.post(
            "/api/v3/auth/mobile/login",
            json={
                "email": "mobile1@finintel.vn",
                "password": "MobileAuthPass!2026",
                "device_label": "  iPhone 15 Pro\x00\n  ",
            },
        )
        after = datetime.now(UTC)
        assert r_login.status_code == 200, r_login.text
        assert "set-cookie" not in {k.lower() for k in r_login.headers}

        body = r_login.json()
        token = body["session_token"]
        assert isinstance(token, str) and len(token) >= 32
        assert body["device_label"] == "iPhone 15 Pro"

        exp = datetime.fromisoformat(body["expires_at"].replace("Z", "+00:00"))
        max_exp = datetime.fromisoformat(body["max_expires_at"].replace("Z", "+00:00"))
        assert (
            before + timedelta(days=6, hours=23)
            <= exp
            <= after + timedelta(days=7, minutes=1)
        )
        assert (
            before + timedelta(days=29, hours=23)
            <= max_exp
            <= after + timedelta(days=30, minutes=1)
        )

        # Stored record has max_expires_at and sanitized device_label
        sess = store.get_session_by_token_hash(sha256_hex(token))
        assert sess is not None
        assert sess.device_label == "iPhone 15 Pro"
        assert sess.max_expires_at is not None

        # Bearer token authenticates GET /sessions and returns device_label
        r_sessions = client.get(
            "/api/v3/auth/sessions",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert r_sessions.status_code == 200, r_sessions.text
        sessions = r_sessions.json()["sessions"]
        assert len(sessions) == 1
        assert sessions[0]["device_label"] == "iPhone 15 Pro"
        assert sessions[0]["is_current"] is True


def test_bearer_mutating_routes_pass_csrf_with_mobile_header_and_reject_without(
    tmp_path: Path,
) -> None:
    """Bearer mutations pass CSRF only with X-Requested-With: FinIntel-Mobile; web cookie CSRF remains intact."""
    pytest.importorskip("fastapi")
    pytest.importorskip("argon2")
    from fastapi.testclient import TestClient

    app, store, app_dsn = _build_test_app(tmp_path)
    with (
        TestClient(app, base_url="https://testserver") as mobile_client,
        TestClient(app, base_url="https://testserver") as web_client,
    ):
        user_id = _register_user(mobile_client, email="csrfmobile@finintel.vn")
        # Promote to RESEARCHER so we can also test a require_role + verify_csrf_request route
        with psycopg.connect(app_dsn) as conn:
            conn.execute(
                "UPDATE users SET role = %s WHERE user_id = %s",
                (UserRole.RESEARCHER.value, user_id),
            )
            conn.commit()
        assert store.get_user_by_email("csrfmobile@finintel.vn") is not None

        r_mob = mobile_client.post(
            "/api/v3/auth/mobile/login",
            json={
                "email": "csrfmobile@finintel.vn",
                "password": "MobileAuthPass!2026",
                "device_label": "Pixel 9",
            },
        )
        assert r_mob.status_code == 200
        token = r_mob.json()["session_token"]

        # Missing X-Requested-With -> 403
        r_no_hdr = mobile_client.post(
            "/api/v3/workspace/watchlists",
            json={"name": "No Header"},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert r_no_hdr.status_code == 403

        # Wrong X-Requested-With (FinIntel-Web) on Bearer -> 403
        r_wrong_hdr = mobile_client.post(
            "/api/v3/workspace/watchlists",
            json={"name": "Wrong Header"},
            headers={"Authorization": f"Bearer {token}", **WEB_CSRF_HEADERS},
        )
        assert r_wrong_hdr.status_code == 403

        # Valid Bearer + X-Requested-With: FinIntel-Mobile + no Origin -> 201
        r_ok = mobile_client.post(
            "/api/v3/workspace/watchlists",
            json={"name": "Mobile Watchlist"},
            headers={"Authorization": f"Bearer {token}", **MOBILE_CSRF_HEADERS},
        )
        assert r_ok.status_code == 201, r_ok.text

        # Route using Depends(require_role(...)) + Depends(verify_csrf_request)
        r_role_no_hdr = mobile_client.post(
            "/api/v3/b2b/keys",
            json={"name": "Mobile Key"},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert r_role_no_hdr.status_code == 403

        r_role_ok = mobile_client.post(
            "/api/v3/b2b/keys",
            json={"name": "Mobile Key"},
            headers={"Authorization": f"Bearer {token}", **MOBILE_CSRF_HEADERS},
        )
        assert r_role_ok.status_code == 201, r_role_ok.text

        # Mobile logout requires authenticated mutation CSRF header
        r_logout_no_hdr = mobile_client.post(
            "/api/v3/auth/mobile/logout",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert r_logout_no_hdr.status_code == 403

        r_logout_ok = mobile_client.post(
            "/api/v3/auth/mobile/logout",
            headers={"Authorization": f"Bearer {token}", **MOBILE_CSRF_HEADERS},
        )
        assert r_logout_ok.status_code == 200
        assert (
            mobile_client.get(
                "/api/v3/auth/me",
                headers={"Authorization": f"Bearer {token}"},
            ).status_code
            == 401
        )

        # Web cookie + bad Origin -> still 403 untouched
        r_web = web_client.post(
            "/api/v3/auth/login",
            json={
                "email": "csrfmobile@finintel.vn",
                "password": "MobileAuthPass!2026",
            },
        )
        assert r_web.status_code == 200
        assert SESSION_COOKIE_NAME in web_client.cookies
        r_web_bad_origin = web_client.post(
            "/api/v3/workspace/watchlists",
            json={"name": "Bad Origin"},
            headers={**WEB_CSRF_HEADERS, "Origin": "https://evil.example"},
        )
        assert r_web_bad_origin.status_code == 403


def test_mobile_refresh_grace_window_accepts_t1_within_60s_and_revokes_after_60s(
    tmp_path: Path,
) -> None:
    """Rotating T1->T2 accepts T1 within 60s, but using T1 after 60s returns 401 and revokes T2."""
    pytest.importorskip("fastapi")
    pytest.importorskip("argon2")
    from fastapi.testclient import TestClient

    app, store, app_dsn = _build_test_app(tmp_path)
    with TestClient(app, base_url="https://testserver") as client:
        _register_user(client, email="grace@finintel.vn")
        r_login = client.post(
            "/api/v3/auth/mobile/login",
            json={
                "email": "grace@finintel.vn",
                "password": "MobileAuthPass!2026",
                "device_label": "Galaxy S24",
            },
        )
        assert r_login.status_code == 200
        t1 = r_login.json()["session_token"]
        sess1 = store.get_session_by_token_hash(sha256_hex(t1))
        assert sess1 is not None

        # Rotate T1 -> T2
        r_refresh = client.post(
            "/api/v3/auth/mobile/refresh",
            headers={"Authorization": f"Bearer {t1}"},
        )
        assert r_refresh.status_code == 200, r_refresh.text
        t2 = r_refresh.json()["session_token"]
        assert t2 != t1

        # Simulate t + 30s (within 60s grace window)
        with psycopg.connect(app_dsn) as conn:
            conn.execute(
                "UPDATE user_sessions SET rotated_at = %s WHERE session_id = %s",
                (datetime.now(UTC) - timedelta(seconds=30), sess1.session_id),
            )
            conn.commit()

        r_t1_grace = client.get(
            "/api/v3/auth/me",
            headers={"Authorization": f"Bearer {t1}"},
        )
        assert r_t1_grace.status_code == 200

        # Simulate t + 65s (outside 60s grace window) -> T1 returns 401 AND revokes T2
        with psycopg.connect(app_dsn) as conn:
            conn.execute(
                "UPDATE user_sessions SET rotated_at = %s WHERE session_id = %s",
                (datetime.now(UTC) - timedelta(seconds=65), sess1.session_id),
            )
            conn.commit()

        r_t1_expired = client.get(
            "/api/v3/auth/me",
            headers={"Authorization": f"Bearer {t1}"},
        )
        assert r_t1_expired.status_code == 401

        r_t2_revoked = client.get(
            "/api/v3/auth/me",
            headers={"Authorization": f"Bearer {t2}"},
        )
        assert r_t2_revoked.status_code == 401


def test_mobile_refresh_in_memory_store_dual_parity() -> None:
    """InMemoryAppStore supports mobile login, 60s grace-window rotation, and post-60s revocation."""
    pytest.importorskip("argon2")
    from finintel.auth._mobile_sessions import (
        mobile_login,
        refresh_mobile_session,
        resolve_session_with_grace,
    )

    store = InMemoryAppStore()
    svc = AuthService(store, email_sender=InMemoryEmailOutbox())
    svc.register(
        email="mem@finintel.vn",
        password="MobileAuthPass!2026",
        accepted_consent_version=CURRENT_CONSENT_POLICY_VERSION.version,
        accept_account_core=True,
    )
    login_res = mobile_login(
        store,
        svc,
        email="mem@finintel.vn",
        password="MobileAuthPass!2026",
        device_label="MemPhone\x07",
        client_ip="127.0.0.1",
        user_agent="FinIntel-Mobile/1.0",
    )
    t1 = login_res.session_token
    ref_res = refresh_mobile_session(store, raw_token=t1, client_ip="127.0.0.1")
    t2 = ref_res.session_token
    assert t2 != t1

    sess2 = store.get_session_by_token_hash(sha256_hex(t2))
    assert sess2 is not None and sess2.rotated_at is not None

    assert (
        resolve_session_with_grace(
            store, t1, now=sess2.rotated_at + timedelta(seconds=30)
        )
        is not None
    )
    assert (
        resolve_session_with_grace(
            store, t1, now=sess2.rotated_at + timedelta(seconds=65)
        )
        is None
    )
    assert (
        resolve_session_with_grace(
            store, t2, now=sess2.rotated_at + timedelta(seconds=66)
        )
        is None
    )


def test_mobile_refresh_rejects_web_cookie_session_with_null_max_expires_at(
    tmp_path: Path,
) -> None:
    """Web sessions (max_expires_at IS NULL) must be rejected with HTTP 401 by /mobile/refresh."""
    pytest.importorskip("fastapi")
    pytest.importorskip("argon2")
    from fastapi.testclient import TestClient

    app, _, _ = _build_test_app(tmp_path)
    with TestClient(app, base_url="https://testserver") as client:
        _register_user(client, email="websess@finintel.vn")
        r_login = client.post(
            "/api/v3/auth/login",
            json={"email": "websess@finintel.vn", "password": "MobileAuthPass!2026"},
        )
        assert r_login.status_code == 200
        cookie_token = client.cookies.get(SESSION_COOKIE_NAME)
        assert cookie_token

        # Cookie-only refresh -> 401
        r_cookie_only = client.post("/api/v3/auth/mobile/refresh")
        assert r_cookie_only.status_code == 401

        # Web session token passed as Bearer -> 401 (null max_expires_at)
        r_web_bearer = client.post(
            "/api/v3/auth/mobile/refresh",
            headers={"Authorization": f"Bearer {cookie_token}"},
        )
        assert r_web_bearer.status_code == 401


def test_register_and_password_reset_rate_limits_isolated_from_login_key(
    tmp_path: Path,
) -> None:
    """Exceeding /password-reset/request or /register limit returns 429 without blocking /login."""
    pytest.importorskip("fastapi")
    pytest.importorskip("argon2")
    from fastapi.testclient import TestClient

    app, _, _ = _build_test_app(tmp_path)
    with TestClient(app, base_url="https://testserver") as client:
        _register_user(client, email="isolated@finintel.vn")

        # 5 password-reset requests allowed, 6th -> 429
        for _ in range(5):
            r_pw = client.post(
                "/api/v3/auth/password-reset/request",
                json={"email": "isolated@finintel.vn"},
            )
            assert r_pw.status_code == 202

        r_pw_limited = client.post(
            "/api/v3/auth/password-reset/request",
            json={"email": "isolated@finintel.vn"},
        )
        assert r_pw_limited.status_code == 429
        assert int(r_pw_limited.headers["Retry-After"]) > 0

        # Login for the same IP + email MUST still succeed!
        r_login = client.post(
            "/api/v3/auth/login",
            json={"email": "isolated@finintel.vn", "password": "MobileAuthPass!2026"},
        )
        assert r_login.status_code == 200

        # Exhaust remaining 4 register slots with distinct emails (1 already used above) -> 6th -> 429
        for idx in range(4):
            r_reg = client.post(
                "/api/v3/auth/register",
                json={
                    "email": f"extra{idx}@finintel.vn",
                    "password": "MobileAuthPass!2026",
                    "accepted_consent_version": CURRENT_CONSENT_POLICY_VERSION.version,
                    "accept_account_core": True,
                },
            )
            assert r_reg.status_code == 201

        r_reg_limited = client.post(
            "/api/v3/auth/register",
            json={
                "email": "extra_blocked@finintel.vn",
                "password": "MobileAuthPass!2026",
                "accepted_consent_version": CURRENT_CONSENT_POLICY_VERSION.version,
                "accept_account_core": True,
            },
        )
        assert r_reg_limited.status_code == 429
        assert int(r_reg_limited.headers["Retry-After"]) > 0

        # Mobile login MUST still succeed!
        r_mob_login = client.post(
            "/api/v3/auth/mobile/login",
            json={
                "email": "isolated@finintel.vn",
                "password": "MobileAuthPass!2026",
                "device_label": "TestPhone",
            },
        )
        assert r_mob_login.status_code == 200


def test_sanitize_device_label_and_max_expires_ceiling() -> None:
    """Device labels strip control chars & cap at 48 chars; refresh clamps to max_expires_at."""
    pytest.importorskip("argon2")
    from finintel.auth._mobile_sessions import (
        MAX_DEVICE_LABEL_LENGTH,
        mobile_login,
        refresh_mobile_session,
        resolve_session_with_grace,
        sanitize_device_label,
    )
    from finintel.auth._store import SessionRecord

    assert sanitize_device_label(None) is None
    assert sanitize_device_label("   \x00\x1f\x7f\n\t  ") is None
    assert sanitize_device_label("Pixel\x00 9\nPro") == "Pixel 9Pro"
    long_label = "X" * 75
    sanitized_long = sanitize_device_label(long_label)
    assert sanitized_long is not None and len(sanitized_long) == MAX_DEVICE_LABEL_LENGTH

    store = InMemoryAppStore()
    svc = AuthService(store, email_sender=InMemoryEmailOutbox())
    svc.register(
        email="ceiling@finintel.vn",
        password="MobileAuthPass!2026",
        accepted_consent_version=CURRENT_CONSENT_POLICY_VERSION.version,
        accept_account_core=True,
    )
    res = mobile_login(
        store,
        svc,
        email="ceiling@finintel.vn",
        password="MobileAuthPass!2026",
        device_label="iPad Pro",
        client_ip="127.0.0.1",
        user_agent="FinIntel-Mobile/1.0",
    )
    sess = store.get_session_by_token_hash(sha256_hex(res.session_token))
    assert sess is not None

    # Shorten max_expires_at to +2 days: refresh must clamp expires_at to max_expires_at
    near_max = datetime.now(UTC) + timedelta(days=2)
    store._sessions[sess.session_id] = SessionRecord(
        **{**sess.__dict__, "max_expires_at": near_max}
    )
    ref = refresh_mobile_session(
        store, raw_token=res.session_token, client_ip="127.0.0.1"
    )
    assert ref.expires_at == near_max
    assert (
        resolve_session_with_grace(
            store, ref.session_token, now=near_max + timedelta(seconds=1)
        )
        is None
    )


def test_mobile_refresh_with_previous_token_within_grace_returns_401_without_revoking_t2(
    tmp_path: Path,
) -> None:
    """Calling /mobile/refresh with T1 at t+30s after T1->T2 returns 401 without revoking T2."""
    pytest.importorskip("fastapi")
    pytest.importorskip("argon2")
    from fastapi.testclient import TestClient

    app, store, app_dsn = _build_test_app(tmp_path)
    with TestClient(app, base_url="https://testserver") as client:
        _register_user(client, email="refreshgrace@finintel.vn")
        r_login = client.post(
            "/api/v3/auth/mobile/login",
            json={
                "email": "refreshgrace@finintel.vn",
                "password": "MobileAuthPass!2026",
                "device_label": "iPhone 16",
            },
        )
        assert r_login.status_code == 200
        t1 = r_login.json()["session_token"]
        sess1 = store.get_session_by_token_hash(sha256_hex(t1))
        assert sess1 is not None

        # Rotate T1 -> T2
        r_refresh_1 = client.post(
            "/api/v3/auth/mobile/refresh",
            headers={"Authorization": f"Bearer {t1}"},
        )
        assert r_refresh_1.status_code == 200
        t2 = r_refresh_1.json()["session_token"]
        assert t2 != t1

        # Simulate t + 30s (within 60s grace window): refreshing with T1 must fail 401
        with psycopg.connect(app_dsn) as conn:
            conn.execute(
                "UPDATE user_sessions SET rotated_at = %s WHERE session_id = %s",
                (datetime.now(UTC) - timedelta(seconds=30), sess1.session_id),
            )
            conn.commit()

        r_refresh_t1_grace = client.post(
            "/api/v3/auth/mobile/refresh",
            headers={"Authorization": f"Bearer {t1}"},
        )
        assert r_refresh_t1_grace.status_code == 401

        # T2 MUST remain valid (not rotated to T3 and not revoked!)
        r_me_t2 = client.get(
            "/api/v3/auth/me",
            headers={"Authorization": f"Bearer {t2}"},
        )
        assert r_me_t2.status_code == 200

        # Simulate t + 65s (outside 60s grace window): refreshing with T1 revokes T2
        with psycopg.connect(app_dsn) as conn:
            conn.execute(
                "UPDATE user_sessions SET rotated_at = %s WHERE session_id = %s",
                (datetime.now(UTC) - timedelta(seconds=65), sess1.session_id),
            )
            conn.commit()

        r_refresh_t1_expired = client.post(
            "/api/v3/auth/mobile/refresh",
            headers={"Authorization": f"Bearer {t1}"},
        )
        assert r_refresh_t1_expired.status_code == 401

        assert (
            client.get(
                "/api/v3/auth/me",
                headers={"Authorization": f"Bearer {t2}"},
            ).status_code
            == 401
        )


def test_cors_preflight_allows_authorization_and_x_confirm_password(
    tmp_path: Path,
) -> None:
    """CORS preflight allows Authorization and X-Confirm-Password request headers."""
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    origin = "https://app.finintel.vn"
    app, _, _ = _build_test_app(tmp_path, cors_origins=[origin])
    with TestClient(app, base_url="https://testserver") as client:
        r_preflight = client.options(
            "/api/v3/auth/me",
            headers={
                "Origin": origin,
                "Access-Control-Request-Method": "DELETE",
                "Access-Control-Request-Headers": "Authorization, X-Confirm-Password, X-Requested-With",
            },
        )
        assert r_preflight.status_code == 200
        allow_headers = {
            h.strip().lower()
            for h in r_preflight.headers.get("access-control-allow-headers", "").split(
                ","
            )
            if h.strip()
        }
        assert "authorization" in allow_headers
        assert "x-confirm-password" in allow_headers
        assert "x-requested-with" in allow_headers
