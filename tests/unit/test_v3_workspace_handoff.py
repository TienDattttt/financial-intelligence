"""Unit and integration tests for V3.2 Desktop <-> Mobile Continuity Handoff Endpoints."""

from __future__ import annotations

import os
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import uuid4

import polars as pl
import psycopg
import pytest

from finintel.auth._pg_store import PostgresAppStore
from finintel.auth._store import (
    AppStoreProtocol,
    InMemoryAppStore,
    WorkspaceHandoffRecord,
)
from finintel.auth.dependencies import UserRole
from finintel.auth.email import InMemoryEmailOutbox
from finintel.auth.passwords import hash_password, sha256_hex
from finintel.domain.compliance import CURRENT_CONSENT_POLICY_VERSION
from finintel.pipeline.state_store import StateStore
from finintel.storage.snapshot_publisher import SnapshotPublisher

WEB_CSRF_HEADERS = {"X-Requested-With": "FinIntel-Web"}
MOBILE_CSRF_HEADERS = {"X-Requested-With": "FinIntel-Mobile"}


def _publish_minimal_snapshot(tmp_path: Path) -> Path:
    data_root = tmp_path / "data_handoff_test"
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
    store.start_run("run-handoff-test", "CLI_MANUAL", {}, None)
    publisher = SnapshotPublisher(snapshots_root, state_store=store)
    publisher.publish(
        "snap_v3_handoff",
        {"issuers.parquet": issuers},
        run_id="run-handoff-test",
    )
    return data_root


def _build_test_app(tmp_path: Path) -> tuple[Any, PostgresAppStore, str]:
    from finintel.serving.api import create_app

    app_dsn = os.environ["FININTEL_APP_PG_DSN"]
    data_root = _publish_minimal_snapshot(tmp_path)
    app = create_app(data_root=data_root, valkey_url="")
    store = PostgresAppStore(app_dsn)
    app.state._app_store = store
    app.state._email_sender = InMemoryEmailOutbox()
    return app, store, app_dsn


def _register_user(
    client: Any,
    *,
    email: str,
    password: str = "HandoffPass!2026",
) -> str:
    res = client.post(
        "/api/v3/auth/register",
        json={
            "email": email,
            "password": password,
            "display_name": "Handoff Tester",
            "accepted_consent_version": CURRENT_CONSENT_POLICY_VERSION.version,
            "accept_account_core": True,
        },
    )
    assert res.status_code == 201, res.text
    return str(res.json()["user_id"])


def test_handoff_requires_auth_and_returns_null_when_empty(tmp_path: Path) -> None:
    """Unauthenticated GET/PUT fail; authenticated user with no state gets JSON null."""
    pytest.importorskip("fastapi")
    pytest.importorskip("argon2")
    from fastapi.testclient import TestClient

    app, _, _ = _build_test_app(tmp_path)
    with TestClient(app, base_url="https://testserver") as client:
        assert client.get("/api/v3/workspace/handoff").status_code == 401
        assert (
            client.put(
                "/api/v3/workspace/handoff",
                json={"route": "/stocks/HPG", "source_device": "web"},
                headers=WEB_CSRF_HEADERS,
            ).status_code
            == 401
        )

        _register_user(client, email="empty@finintel.vn")
        r_login = client.post(
            "/api/v3/auth/login",
            json={"email": "empty@finintel.vn", "password": "HandoffPass!2026"},
        )
        assert r_login.status_code == 200

        r_empty = client.get("/api/v3/workspace/handoff")
        assert r_empty.status_code == 200
        assert r_empty.json() is None


def test_handoff_put_and_get_roundtrip_with_mobile_bearer_and_web_cookie(
    tmp_path: Path,
) -> None:
    """Mobile Bearer PUT is readable on Web Cookie GET, and Web Cookie PUT overwrites for Mobile Bearer GET."""
    pytest.importorskip("fastapi")
    pytest.importorskip("argon2")
    from fastapi.testclient import TestClient

    app, _, _ = _build_test_app(tmp_path)
    with (
        TestClient(app, base_url="https://testserver") as mobile_client,
        TestClient(app, base_url="https://testserver") as web_client,
        TestClient(app, base_url="https://testserver") as other_user_client,
    ):
        _register_user(mobile_client, email="continuity@finintel.vn")
        _register_user(other_user_client, email="other@finintel.vn")

        r_mob = mobile_client.post(
            "/api/v3/auth/mobile/login",
            json={
                "email": "continuity@finintel.vn",
                "password": "HandoffPass!2026",
                "device_label": "iPhone 15",
            },
        )
        assert r_mob.status_code == 200
        bearer_token = r_mob.json()["session_token"]

        r_web = web_client.post(
            "/api/v3/auth/login",
            json={"email": "continuity@finintel.vn", "password": "HandoffPass!2026"},
        )
        assert r_web.status_code == 200

        r_other = other_user_client.post(
            "/api/v3/auth/login",
            json={"email": "other@finintel.vn", "password": "HandoffPass!2026"},
        )
        assert r_other.status_code == 200

        # Mobile Bearer PUT without CSRF header -> 403
        assert (
            mobile_client.put(
                "/api/v3/workspace/handoff",
                json={"route": "/stocks/HPG", "source_device": "mobile"},
                headers={"Authorization": f"Bearer {bearer_token}"},
            ).status_code
            == 403
        )

        # Mobile Bearer PUT with FinIntel-Mobile header -> 200 and ticker trimmed+uppercased
        r_put_mob = mobile_client.put(
            "/api/v3/workspace/handoff",
            json={
                "route": "/stocks/HPG?tab=ratios",
                "ticker": "  hpg  ",
                "tab": "ratios",
                "period": "2025-Q4",
                "scope": "consolidated",
                "source_device": "mobile",
            },
            headers={"Authorization": f"Bearer {bearer_token}", **MOBILE_CSRF_HEADERS},
        )
        assert r_put_mob.status_code == 200, r_put_mob.text
        mob_body = r_put_mob.json()
        assert mob_body["route"] == "/stocks/HPG?tab=ratios"
        assert mob_body["ticker"] == "HPG"
        assert mob_body["tab"] == "ratios"
        assert mob_body["period"] == "2025-Q4"
        assert mob_body["scope"] == "consolidated"
        assert mob_body["source_device"] == "mobile"
        assert mob_body["updated_at"]

        # Web cookie GET reads mobile's state
        r_get_web = web_client.get("/api/v3/workspace/handoff")
        assert r_get_web.status_code == 200
        assert r_get_web.json()["route"] == "/stocks/HPG?tab=ratios"
        assert r_get_web.json()["ticker"] == "HPG"
        assert r_get_web.json()["source_device"] == "mobile"

        # Another user remains isolated (gets null)
        r_get_other = other_user_client.get("/api/v3/workspace/handoff")
        assert r_get_other.status_code == 200
        assert r_get_other.json() is None

        # Web cookie PUT without CSRF -> 403
        assert (
            web_client.put(
                "/api/v3/workspace/handoff",
                json={"route": "/screener", "source_device": "web"},
            ).status_code
            == 403
        )

        # Web cookie PUT overwrites via ON CONFLICT (user_id) DO UPDATE
        r_put_web = web_client.put(
            "/api/v3/workspace/handoff",
            json={
                "route": "/screener",
                "ticker": None,
                "tab": "filters",
                "period": None,
                "scope": "hose",
                "source_device": "web",
            },
            headers=WEB_CSRF_HEADERS,
        )
        assert r_put_web.status_code == 200, r_put_web.text

        # Mobile Bearer GET reads web's updated state
        r_get_mob = mobile_client.get(
            "/api/v3/workspace/handoff",
            headers={"Authorization": f"Bearer {bearer_token}"},
        )
        assert r_get_mob.status_code == 200
        get_mob_body = r_get_mob.json()
        assert get_mob_body["route"] == "/screener"
        assert get_mob_body["ticker"] is None
        assert get_mob_body["tab"] == "filters"
        assert get_mob_body["period"] is None
        assert get_mob_body["scope"] == "hose"
        assert get_mob_body["source_device"] == "web"


def test_handoff_older_than_7_days_returns_null(tmp_path: Path) -> None:
    """Handoff state older than 7 days returns null on GET."""
    pytest.importorskip("fastapi")
    pytest.importorskip("argon2")
    from fastapi.testclient import TestClient

    app, _, app_dsn = _build_test_app(tmp_path)
    with TestClient(app, base_url="https://testserver") as client:
        user_id = _register_user(client, email="stale@finintel.vn")
        assert (
            client.post(
                "/api/v3/auth/login",
                json={"email": "stale@finintel.vn", "password": "HandoffPass!2026"},
            ).status_code
            == 200
        )
        assert (
            client.put(
                "/api/v3/workspace/handoff",
                json={"route": "/stocks/FPT", "ticker": "FPT", "source_device": "web"},
                headers=WEB_CSRF_HEADERS,
            ).status_code
            == 200
        )

        # Within 7 days (e.g., 6 days old) -> still returned
        with psycopg.connect(app_dsn) as conn:
            conn.execute(
                "UPDATE workspace_handoff_state SET updated_at = %s WHERE user_id = %s",
                (datetime.now(UTC) - timedelta(days=6, hours=23), user_id),
            )
            conn.commit()
        r_fresh = client.get("/api/v3/workspace/handoff")
        assert r_fresh.status_code == 200
        assert r_fresh.json() is not None
        assert r_fresh.json()["ticker"] == "FPT"

        # Older than 7 days (7 days + 1 minute) -> returns null
        with psycopg.connect(app_dsn) as conn:
            conn.execute(
                "UPDATE workspace_handoff_state SET updated_at = %s WHERE user_id = %s",
                (datetime.now(UTC) - timedelta(days=7, minutes=1), user_id),
            )
            conn.commit()
        r_stale = client.get("/api/v3/workspace/handoff")
        assert r_stale.status_code == 200
        assert r_stale.json() is None


def test_handoff_rejects_invalid_source_device_or_non_relative_route_with_422(
    tmp_path: Path,
) -> None:
    """Invalid source_device or unsafe/non-relative routes fail with HTTP 422."""
    pytest.importorskip("fastapi")
    pytest.importorskip("argon2")
    from fastapi.testclient import TestClient

    app, _, _ = _build_test_app(tmp_path)
    with TestClient(app, base_url="https://testserver") as client:
        _register_user(client, email="validate@finintel.vn")
        assert (
            client.post(
                "/api/v3/auth/login",
                json={"email": "validate@finintel.vn", "password": "HandoffPass!2026"},
            ).status_code
            == 200
        )

        invalid_payloads: list[dict[str, object]] = [
            {"route": "/stocks/HPG", "source_device": "tablet"},
            {"route": "/stocks/HPG", "source_device": "ios"},
            {"route": "https://evil.example/stocks/HPG", "source_device": "web"},
            {"route": "//evil.example/stocks/HPG", "source_device": "web"},
            {"route": "stocks/HPG", "source_device": "web"},
            {"route": "", "source_device": "web"},
            {"route": "/stocks/HPG\nSet-Cookie: a=b", "source_device": "web"},
            {"route": "/stocks/HPG bad", "source_device": "web"},
            {"route": " /stocks/HPG", "source_device": "web"},
            {"route": "/stocks/HPG\x00", "source_device": "web"},
            {"route": "/" + "a" * 160, "source_device": "web"},
            {"route": "/stocks/HPG", "ticker": "A" * 17, "source_device": "web"},
        ]

        for payload in invalid_payloads:
            res = client.put(
                "/api/v3/workspace/handoff",
                json=payload,
                headers=WEB_CSRF_HEADERS,
            )
            assert res.status_code == 422, (
                f"Expected 422 for {payload!r}, got {res.status_code}"
            )


def test_handoff_dual_store_parity_and_erasure() -> None:
    """InMemoryAppStore and PostgresAppStore share identical handoff CRUD and erasure semantics."""
    pytest.importorskip("argon2")
    app_dsn = os.environ["FININTEL_APP_PG_DSN"]
    stores: list[AppStoreProtocol] = [InMemoryAppStore(), PostgresAppStore(app_dsn)]

    for idx, store in enumerate(stores):
        uid = uuid4()
        email = f"parity{idx}@finintel.vn"
        store.create_user(
            user_id=uid,
            email=email,
            email_sha256=sha256_hex(email),
            display_name="Parity User",
            password_hash=hash_password("ParityPass!2026"),
            role=UserRole.USER,
            consents=[],
        )
        assert store.get_handoff_state(uid) is None

        ts1 = datetime.now(UTC) - timedelta(minutes=5)
        rec1 = WorkspaceHandoffRecord(
            user_id=uid,
            route="/stocks/VNM",
            ticker="VNM",
            tab="overview",
            period="2025-Q4",
            scope="consolidated",
            source_device="web",
            updated_at=ts1,
        )
        saved1 = store.upsert_handoff_state(rec1)
        assert saved1.route == "/stocks/VNM"
        assert saved1.ticker == "VNM"
        assert saved1.source_device == "web"

        ts2 = datetime.now(UTC)
        rec2 = WorkspaceHandoffRecord(
            user_id=uid,
            route="/alerts",
            ticker=None,
            tab=None,
            period=None,
            scope=None,
            source_device="mobile",
            updated_at=ts2,
        )
        saved2 = store.upsert_handoff_state(rec2)
        assert saved2.route == "/alerts"
        assert saved2.ticker is None
        assert saved2.source_device == "mobile"

        fetched = store.get_handoff_state(uid)
        assert fetched is not None
        assert fetched.route == "/alerts"
        assert fetched.source_device == "mobile"

        store.erase_user_and_anonymize_audit(user_id=uid, erased_at=datetime.now(UTC))
        assert store.get_handoff_state(uid) is None
