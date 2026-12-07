"""Unit and integration tests for P0 Task 6: PDPL 91/2025 JSON export & cross-store erasure."""

from __future__ import annotations

import json
import os
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any
from uuid import UUID

import polars as pl
import pytest

from finintel.alerts.detector import AlertEventType
from finintel.alerts._store import AlertSubscriptionUpsert, InMemoryAlertStore
from finintel.api_gateway._memory_store import InMemoryApiGatewayStore
from finintel.api_gateway.keys import generate_api_key
from finintel.auth._pg_store import PostgresAppStore
from finintel.auth._store import InMemoryAppStore, WorkspaceHandoffRecord
from finintel.auth.dependencies import AuthenticatedUser, UserRole
from finintel.auth.email import InMemoryEmailOutbox
from finintel.auth.passwords import hash_password, sha256_hex
from finintel.domain.compliance import CURRENT_CONSENT_POLICY_VERSION, ConsentPurpose
from finintel.hitl._store import InMemoryHitlStore, PostgresHitlStore
from finintel.pipeline.state_store import StateStore
from finintel.private_credit._qg1 import ParsedFactRow
from finintel.private_credit._store import (
    InMemoryPrivateCreditStore,
    PostgresPrivateCreditStore,
)
from finintel.quota.guard import InMemoryQuotaStore, QuotaGuard, ValkeyBackedQuotaStore
from finintel.storage.snapshot_publisher import SnapshotPublisher

CSRF_HEADERS = {"X-Requested-With": "FinIntel-Web"}
FORBIDDEN_EXPORT_KEYS = frozenset(
    {
        "password_hash",
        "token_sha256",
        "previous_token_sha256",
        "key_hash",
        "secret_hmac",
        "webhook_secret_hmac",
        "expo_push_token",
    }
)


def _publish_minimal_snapshot(tmp_path: Path) -> Path:
    data_root = tmp_path / "data_pdpl_test"
    issuers = pl.DataFrame(
        {
            "issuer_id": ["ISS_HPG"],
            "ticker": ["HPG"],
            "exchange": ["HOSE"],
            "company_name_vn": ["Tập đoàn Hòa Phát"],
            "accounting_regime": ["CORPORATE"],
            "icb_code_level2": ["1700"],
            "icb_name_level2": ["Tài nguyên Cơ bản"],
            "icb_code_level3": ["1750"],
            "icb_name_level3": ["Kim loại"],
            "industry_snapshot_date": [date(2025, 1, 1)],
            "delisted_date": [None],
        },
        schema_overrides={"delisted_date": pl.Date},
    )
    snapshots_root = data_root / "published" / "snapshots"
    store = StateStore(data_root=data_root)
    store.initialize()
    store.start_run("run-pdpl-test", "CLI_MANUAL", {}, None)
    publisher = SnapshotPublisher(snapshots_root, state_store=store)
    publisher.publish(
        "snap_v3_pdpl",
        {"issuers.parquet": issuers},
        run_id="run-pdpl-test",
    )
    return data_root


def _build_inmemory_app(tmp_path: Path) -> tuple[Any, dict[str, Any]]:
    from finintel.serving.api import create_app

    data_root = _publish_minimal_snapshot(tmp_path)
    app = create_app(data_root=data_root, valkey_url="")
    app_store = InMemoryAppStore()
    alert_store = InMemoryAlertStore(app_store=app_store)
    priv_store = InMemoryPrivateCreditStore()
    gw_store = InMemoryApiGatewayStore()
    quota_guard = QuotaGuard(InMemoryQuotaStore())
    hitl_store = InMemoryHitlStore()

    app.state._app_store = app_store
    app.state._email_sender = InMemoryEmailOutbox()
    app.state._alert_store = alert_store
    app.state._private_credit_store = priv_store
    app.state._api_gateway_store = gw_store
    app.state._quota_guard = quota_guard
    app.state._hitl_store = hitl_store
    app.state._alerts_dns_resolver = lambda _host: ["93.184.216.34"]

    stores = {
        "app": app_store,
        "alerts": alert_store,
        "private_credit": priv_store,
        "api_gateway": gw_store,
        "quota": quota_guard,
        "hitl": hitl_store,
    }
    return app, stores


def _walk_forbidden_keys_and_values(
    obj: Any, *, forbidden_values: tuple[str, ...]
) -> list[str]:
    findings: list[str] = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            if str(k) in FORBIDDEN_EXPORT_KEYS:
                findings.append(f"forbidden_key:{k}")
            findings.extend(
                _walk_forbidden_keys_and_values(v, forbidden_values=forbidden_values)
            )
    elif isinstance(obj, list):
        for item in obj:
            findings.extend(
                _walk_forbidden_keys_and_values(item, forbidden_values=forbidden_values)
            )
    elif isinstance(obj, str):
        for secret in forbidden_values:
            if secret and secret in obj:
                findings.append(f"forbidden_value:{secret[:16]}")
    return findings


def test_pdpl_export_includes_all_user_tables_without_truncation_and_redacts_secrets(
    tmp_path: Path,
) -> None:
    """PDPL export returns all user records across all stores with zero truncation and zero secrets."""
    pytest.importorskip("fastapi")
    pytest.importorskip("argon2")
    from fastapi.testclient import TestClient

    app, stores = _build_inmemory_app(tmp_path)
    app_store: InMemoryAppStore = stores["app"]
    alert_store: InMemoryAlertStore = stores["alerts"]
    priv_store: InMemoryPrivateCreditStore = stores["private_credit"]
    gw_store: InMemoryApiGatewayStore = stores["api_gateway"]
    quota_guard: QuotaGuard = stores["quota"]
    hitl_store: InMemoryHitlStore = stores["hitl"]

    password = "PdplExportStrong!2026"
    with TestClient(app, base_url="https://testserver") as client:
        reg = client.post(
            "/api/v3/auth/register",
            json={
                "email": "pdpl-user@finintel.vn",
                "password": password,
                "display_name": "PDPL Analyst",
                "accepted_consent_version": CURRENT_CONSENT_POLICY_VERSION.version,
                "accept_account_core": True,
                "accept_alert_notifications": False,
            },
        )
        assert reg.status_code == 201, reg.text
        user_id = UUID(reg.json()["user_id"])

        # Login web session + mobile session (plus revoke one mobile session)
        assert (
            client.post(
                "/api/v3/auth/login",
                json={"email": "pdpl-user@finintel.vn", "password": password},
            ).status_code
            == 200
        )
        m_login = client.post(
            "/api/v3/auth/mobile/login",
            json={
                "email": "pdpl-user@finintel.vn",
                "password": password,
                "device_label": "iPhone 16 Pro",
            },
        )
        assert m_login.status_code == 200, m_login.text
        mobile_token = m_login.json()["session_token"]

        # Create multiple consent revisions (False -> True -> False -> True)
        for granted in (True, False, True):
            r_patch = client.patch(
                "/api/v3/auth/me",
                json={"consents": {"ALERT_NOTIFICATIONS": granted}},
                headers=CSRF_HEADERS,
            )
            assert r_patch.status_code == 200

        # Watchlist + saved screen + multi-ticker notes + handoff
        wl = client.post(
            "/api/v3/workspace/watchlists",
            json={"name": "VN30 Theo doi"},
            headers=CSRF_HEADERS,
        )
        assert wl.status_code == 201
        wl_id = wl.json()["watchlist_id"]
        assert (
            client.put(
                f"/api/v3/workspace/watchlists/{wl_id}/items/HPG",
                headers=CSRF_HEADERS,
            ).status_code
            == 200
        )
        assert (
            client.post(
                "/api/v3/workspace/saved-screens",
                json={"name": "Low Leverage", "filters_json": {"risk_tiers": ["R1"]}},
                headers=CSRF_HEADERS,
            ).status_code
            == 201
        )
        for ticker in ("HPG", "FPT"):
            assert (
                client.post(
                    f"/api/v3/workspace/notes/{ticker}",
                    json={"title": f"Note {ticker}", "content": f"Analysis {ticker}"},
                    headers=CSRF_HEADERS,
                ).status_code
                == 201
            )
        app_store.upsert_handoff_state(
            WorkspaceHandoffRecord(
                user_id=user_id,
                route="/companies/HPG",
                ticker="HPG",
                tab="ratios",
                period="2025-Q4",
                scope="CONSOLIDATED",
                source_device="web",
                updated_at=datetime.now(UTC),
            )
        )

        # Alert subscription (with secret) + push device (with raw token) + > 50 notifications (55)
        alert_secret = "super-secret-alert-webhook-hmac-12345"
        alert_store.upsert_subscription(
            AlertSubscriptionUpsert(
                user_id=user_id,
                watchlist_id=UUID(wl_id),
                in_app_enabled=True,
                webhook_enabled=True,
                webhook_url="https://hooks.example.com/alerts",
                webhook_secret_hmac=alert_secret,
                push_enabled=True,
            )
        )
        raw_push_token = "ExponentPushToken[SecretMobilePush998877]"
        with TestClient(app, base_url="https://testserver") as mobile_client:
            assert (
                mobile_client.post(
                    "/api/v3/alerts/devices",
                    json={
                        "expo_push_token": raw_push_token,
                        "platform": "ios",
                        "device_label": "iPhone 16 Pro",
                    },
                    headers={
                        "Authorization": f"Bearer {mobile_token}",
                        "X-Requested-With": "FinIntel-Mobile",
                    },
                ).status_code
                == 200
            )
        for i in range(55):
            alert_store.create_notification_if_new(
                user_id=user_id,
                event_id=None,
                dedup_key=f"dedup-{i:03d}",
                ticker="HPG",
                event_type=AlertEventType.NEW_FILING_PUBLISHED,
                severity="INFO",
                title_vi=f"Cảnh báo {i}",
                company_url="/companies/HPG",
                evidence={"seq": i},
                created_at=datetime.now(UTC),
            )

        # Private dossier
        priv_store.create_dossier(
            user_id=user_id,
            company_name="Công ty TNHH PDPL",
            tax_code="0301234567",
            icb_code_level2="1700",
            statement_scope="SEPARATE",
            taxonomy_version="VAS_TT99_2025",
            unit_multiplier=1,
            source_filename="pdpl.xlsx",
            source_sha256="a" * 64,
            qg1_status="PASS",
            qg1_report_json={"status": "PASS"},
            periods=(date(2025, 12, 31),),
            facts=(
                ParsedFactRow(
                    statement_type="BALANCE_SHEET",
                    vas_code="270",
                    metric_id="BS_TOTAL_ASSETS",
                    line_label_vn="Tổng tài sản",
                    period_end_date=date(2025, 12, 31),
                    fiscal_year=2025,
                    value=1_000_000.0,
                ),
            ),
        )

        # B2B API key + usage + webhook
        raw_api_key, key_prefix, key_hash = generate_api_key(prefix_mode="res")
        key_rec = gw_store.create_api_key(
            user_id=user_id,
            name="PDPL Research Key",
            key_prefix=key_prefix,
            key_hash=key_hash,
            scopes=("read:derived_risk",),
        )
        gw_store.record_usage(
            usage_date=date(2026, 6, 1),
            key_id=key_rec.key_id,
            user_id=user_id,
            endpoint="/api/v3/open/companies/HPG/risk",
            status_code=200,
        )
        b2b_secret = "b2b-webhook-secret-hmac-99999"
        gw_store.create_webhook(
            user_id=user_id,
            label="B2B Hook",
            url="https://b2b.example.com/hook",
            secret_hmac=b2b_secret,
            event_types=("RISK_TIER_UPGRADE",),
        )

        # Quota usage
        auth_u = AuthenticatedUser(
            user_id=user_id,
            email="pdpl-user@finintel.vn",
            role=UserRole.USER,
            consents=frozenset({ConsentPurpose.ACCOUNT_CORE}),
        )
        quota_guard.enforce_and_consume(user=auth_u, meter="xlsx_export", units=2)

        # HITL feedback
        hitl_store.insert_feedback(
            user_id=user_id,
            ticker="HPG",
            icb_code_level2="1700",
            period_end_date=date(2025, 12, 31),
            signal_code="DSO_SPIKE",
            verdict="BENIGN_DOMAIN_EXCEPTION",
            reason_category="SEASONAL_WORKING_CAPITAL",
            note="Seasonal steel working capital",
            citation_page=12,
        )

        # Revoke mobile session so sessions list includes a revoked session too
        sessions_list = client.get("/api/v3/auth/sessions").json()["sessions"]
        assert len(sessions_list) >= 2
        other_sid = next(s["session_id"] for s in sessions_list if not s["is_current"])
        assert (
            client.delete(
                f"/api/v3/auth/sessions/{other_sid}", headers=CSRF_HEADERS
            ).status_code
            == 200
        )

        # Execute PDPL export
        r_exp = client.get("/api/v3/auth/me/export")
        assert r_exp.status_code == 200, r_exp.text
        assert (
            r_exp.headers.get("content-disposition")
            == 'attachment; filename="finintel-personal-data-export.json"'
        )
        payload = r_exp.json()

    # Check all required sections and zero truncation
    assert payload["profile"]["email"] == "pdpl-user@finintel.vn"
    assert payload["profile"]["user_id"] == str(user_id)
    assert len(payload["consents"]) == 5  # 2 initial + 3 revisions
    assert len(payload["sessions"]) >= 2
    assert any(s["revoked_at"] is not None for s in payload["sessions"])
    assert len(payload["watchlists"]) == 1
    assert payload["watchlists"][0]["items"] == ["HPG"]
    assert len(payload["saved_screens"]) == 1
    assert {n["ticker"] for n in payload["analyst_notes"]} == {"HPG", "FPT"}
    assert payload["workspace_handoff_state"]["ticker"] == "HPG"
    assert len(payload["alert_subscriptions"]) == 1
    assert payload["alert_subscriptions"][0]["webhook_secret_configured"] is True
    assert len(payload["alert_push_devices"]) == 1
    assert payload["alert_push_devices"][0]["configured"] is True
    assert payload["alert_push_devices"][0]["token_suffix"] == raw_push_token[-6:]
    assert len(payload["user_notifications"]) == 55
    assert len(payload["private_dossiers"]) == 1
    assert len(payload["api_keys"]) == 1
    assert payload["api_keys"][0]["key_prefix"] == key_prefix
    assert len(payload["b2b_webhook_endpoints"]) == 1
    assert payload["b2b_webhook_endpoints"][0]["webhook_secret_configured"] is True
    assert len(payload["api_key_usage_daily"]) == 1
    assert len(payload["usage_quota_daily"]) == 1
    assert payload["usage_quota_daily"][0]["used_count"] == 2
    assert any(a["action"] == "PDPL_DATA_EXPORT" for a in payload["user_audit_logs"])
    assert len(payload["hitl_flag_feedback"]) == 1

    # Zero secret leaks anywhere in JSON structure or raw text
    user_rec = app_store.get_user_by_id(user_id)
    assert user_rec is not None
    forbidden_vals = (
        user_rec.password_hash,
        alert_secret,
        b2b_secret,
        raw_push_token,
        "ExponentPushToken[",
        raw_api_key,
        key_hash,
        mobile_token,
        sha256_hex(mobile_token),
    )
    findings = _walk_forbidden_keys_and_values(payload, forbidden_values=forbidden_vals)
    assert findings == [], f"Secret leakage detected: {findings}"
    raw_json_text = json.dumps(payload, ensure_ascii=False)
    for fv in forbidden_vals:
        assert fv not in raw_json_text, f"Raw secret leaked in export: {fv[:16]}"


def test_pdpl_export_rate_limited_separately_from_login(tmp_path: Path) -> None:
    """6th export within 1h returns 429 Retry-After while /auth/login still returns 200."""
    pytest.importorskip("fastapi")
    pytest.importorskip("argon2")
    from fastapi.testclient import TestClient

    app, stores = _build_inmemory_app(tmp_path)
    app_store: InMemoryAppStore = stores["app"]
    password = "RateLimitExport!2026"

    with TestClient(app, base_url="https://testserver") as client:
        reg = client.post(
            "/api/v3/auth/register",
            json={
                "email": "ratelimit-export@finintel.vn",
                "password": password,
                "display_name": "RL User",
                "accepted_consent_version": CURRENT_CONSENT_POLICY_VERSION.version,
                "accept_account_core": True,
            },
        )
        assert reg.status_code == 201
        user_id = UUID(reg.json()["user_id"])

        assert (
            client.post(
                "/api/v3/auth/login",
                json={"email": "ratelimit-export@finintel.vn", "password": password},
            ).status_code
            == 200
        )

        for idx in range(5):
            res = client.get("/api/v3/auth/me/export")
            assert res.status_code == 200, f"Export #{idx + 1} failed: {res.text}"

        blocked = client.get("/api/v3/auth/me/export")
        assert blocked.status_code == 429
        assert int(blocked.headers.get("retry-after", "0")) >= 1

        # Login rate limiter must remain completely unaffected
        r_login_again = client.post(
            "/api/v3/auth/login",
            json={"email": "ratelimit-export@finintel.vn", "password": password},
        )
        assert r_login_again.status_code == 200

    export_audits = [
        a
        for a in app_store.list_user_audit_logs_all(user_id)
        if a.action == "PDPL_DATA_EXPORT" and a.outcome == "SUCCESS"
    ]
    assert len(export_audits) == 5


def test_inmemory_delete_account_erases_across_all_domain_stores(
    tmp_path: Path,
) -> None:
    """DELETE /api/v3/auth/me with X-Confirm-Password and empty body wipes all 6 stores."""
    pytest.importorskip("fastapi")
    pytest.importorskip("argon2")
    from fastapi.testclient import TestClient

    app, stores = _build_inmemory_app(tmp_path)
    app_store: InMemoryAppStore = stores["app"]
    alert_store: InMemoryAlertStore = stores["alerts"]
    priv_store: InMemoryPrivateCreditStore = stores["private_credit"]
    gw_store: InMemoryApiGatewayStore = stores["api_gateway"]
    quota_guard: QuotaGuard = stores["quota"]
    hitl_store: InMemoryHitlStore = stores["hitl"]

    password = "EraseAllStores!2026"
    with TestClient(app, base_url="https://testserver") as client:
        reg = client.post(
            "/api/v3/auth/register",
            json={
                "email": "erase-all@finintel.vn",
                "password": password,
                "display_name": "Erase User",
                "accepted_consent_version": CURRENT_CONSENT_POLICY_VERSION.version,
                "accept_account_core": True,
                "accept_alert_notifications": True,
            },
        )
        assert reg.status_code == 201
        user_id = UUID(reg.json()["user_id"])

        assert (
            client.post(
                "/api/v3/auth/login",
                json={"email": "erase-all@finintel.vn", "password": password},
            ).status_code
            == 200
        )

        # Populate all 6 stores
        app_store.upsert_handoff_state(
            WorkspaceHandoffRecord(
                user_id=user_id,
                route="/companies/HPG",
                ticker="HPG",
                tab=None,
                period=None,
                scope=None,
                source_device="mobile",
                updated_at=datetime.now(UTC),
            )
        )
        alert_store.upsert_subscription(
            AlertSubscriptionUpsert(user_id=user_id, in_app_enabled=True)
        )
        alert_store.upsert_push_device(
            user_id=user_id,
            session_id=None,
            expo_push_token="ExponentPushToken[EraseMeToken1234]",
            platform="android",
        )
        alert_store.create_notification_if_new(
            user_id=user_id,
            event_id=None,
            dedup_key="erase-notif-1",
            ticker="HPG",
            event_type=AlertEventType.NEW_FILING_PUBLISHED,
            severity="INFO",
            title_vi="Erase test",
            company_url="/companies/HPG",
            evidence={},
            created_at=datetime.now(UTC),
        )
        priv_store.create_dossier(
            user_id=user_id,
            company_name="Private Erase Co",
            tax_code=None,
            icb_code_level2="1700",
            statement_scope="SEPARATE",
            taxonomy_version="VAS_TT99_2025",
            unit_multiplier=1,
            source_filename="erase.xlsx",
            source_sha256="b" * 64,
            qg1_status="PASS",
            qg1_report_json={},
            periods=(date(2025, 12, 31),),
            facts=(),
        )
        _, key_prefix, key_hash = generate_api_key()
        key_rec = gw_store.create_api_key(
            user_id=user_id,
            name="Erase Key",
            key_prefix=key_prefix,
            key_hash=key_hash,
            scopes=("read:derived_risk",),
        )
        gw_store.record_usage(
            usage_date=date(2026, 6, 1),
            key_id=key_rec.key_id,
            user_id=user_id,
            endpoint="/api/v3/open/companies/HPG/risk",
            status_code=200,
        )
        gw_store.create_webhook(
            user_id=user_id,
            label="Erase Hook",
            url="https://hooks.example.com/erase",
            secret_hmac="erase-secret-1234",
            event_types=("RISK_TIER_UPGRADE",),
        )
        auth_u = AuthenticatedUser(
            user_id=user_id,
            email="erase-all@finintel.vn",
            role=UserRole.USER,
            consents=frozenset({ConsentPurpose.ACCOUNT_CORE}),
        )
        quota_guard.enforce_and_consume(user=auth_u, meter="xlsx_export", units=1)
        hitl_store.insert_feedback(
            user_id=user_id,
            ticker="HPG",
            icb_code_level2="1700",
            period_end_date=date(2025, 12, 31),
            signal_code="DSO_SPIKE",
            verdict="CONFIRMED_RISK",
            reason_category="OTHER",
            note="Erase test feedback",
            citation_page=1,
        )

        # Wrong X-Confirm-Password -> 401 and stores remain intact
        r_bad_del = client.request(
            "DELETE",
            "/api/v3/auth/me",
            content=b"",
            headers={**CSRF_HEADERS, "X-Confirm-Password": "WrongPassword!999"},
        )
        assert r_bad_del.status_code == 401
        assert alert_store.get_subscription(user_id) is not None
        assert len(priv_store.list_all_dossiers(user_id=user_id)) == 1

        # Delete via X-Confirm-Password header + empty body
        r_del = client.request(
            "DELETE",
            "/api/v3/auth/me",
            content=b"",
            headers={**CSRF_HEADERS, "X-Confirm-Password": password},
        )
        assert r_del.status_code == 200, r_del.text
        assert r_del.json()["status"] == "COMPLETED"
        assert client.get("/api/v3/auth/me").status_code == 401

    # Verify all 6 stores are erased / anonymized
    assert app_store.get_user_by_id(user_id) is None
    assert app_store.get_handoff_state(user_id) is None
    assert app_store.list_all_user_consents(user_id) == []
    assert app_store.list_user_audit_logs_all(user_id) == []

    assert alert_store.get_subscription(user_id) is None
    assert alert_store.list_push_devices(user_id, active_only=False) == []
    assert alert_store.list_notifications(user_id)[1] == 0
    assert alert_store.list_deliveries(user_id) == []

    assert priv_store.list_all_dossiers(user_id=user_id) == []
    assert gw_store.list_api_keys(user_id) == []
    assert gw_store.find_key_by_hash(key_hash) is None
    assert gw_store.list_webhooks(user_id) == []
    assert (
        gw_store.list_usage(
            user_id, from_date=date(1970, 1, 1), to_date=date(2999, 12, 31)
        )
        == []
    )

    assert quota_guard.list_usage_for_user(user_id) == []
    assert quota_guard.get_user_status(user=auth_u).meters[0].used == 0

    assert hitl_store.list_feedback_for_user(user_id) == []
    # Anonymized triage statistics preserved with user_id=None
    all_hitl = hitl_store.list_feedback(signal_code="DSO_SPIKE")
    assert len(all_hitl) == 1
    assert all_hitl[0].user_id is None


def test_postgres_stores_full_non_truncated_export_parity() -> None:
    """Postgres stores expose full non-truncated reads (consents, >100 dossiers, notes, audits, quota, HITL)."""
    pytest.importorskip("argon2")
    from datetime import timedelta
    from uuid import uuid4

    from finintel.api_gateway._pg_store import PostgresApiGatewayStore
    from finintel.auth._store import ConsentDbRecord, SessionRecord

    app_dsn = os.environ["FININTEL_APP_PG_DSN"]
    valkey_url = os.environ.get("FININTEL_VALKEY_URL")

    pg_app = PostgresAppStore(app_dsn)
    pg_priv = PostgresPrivateCreditStore(app_dsn)
    pg_hitl = PostgresHitlStore(app_dsn)
    pg_gw = PostgresApiGatewayStore(app_dsn)
    quota_store = ValkeyBackedQuotaStore(valkey_url=valkey_url, pg_dsn=app_dsn)

    uid = UUID("11111111-2222-3333-4444-555555555555")
    now = datetime.now(UTC)
    pg_app.create_user(
        user_id=uid,
        email="pg-parity@finintel.vn",
        email_sha256=sha256_hex("pg-parity@finintel.vn"),
        display_name="PG Parity",
        password_hash=hash_password("PgParityStrong!2026"),
        role=UserRole.USER,
        consents=[
            ConsentDbRecord(
                consent_id=uuid4(),
                user_id=uid,
                purpose=ConsentPurpose.ACCOUNT_CORE,
                policy_version="2026.01",
                granted=True,
                source_channel="web",
                recorded_at=now,
                withdrawn_at=None,
            )
        ],
    )
    pg_app.upsert_consent(
        ConsentDbRecord(
            consent_id=uuid4(),
            user_id=uid,
            purpose=ConsentPurpose.ALERT_NOTIFICATIONS,
            policy_version="2026.01",
            granted=True,
            source_channel="web",
            recorded_at=now + timedelta(seconds=1),
            withdrawn_at=None,
        )
    )
    pg_app.upsert_consent(
        ConsentDbRecord(
            consent_id=uuid4(),
            user_id=uid,
            purpose=ConsentPurpose.ALERT_NOTIFICATIONS,
            policy_version="2026.01",
            granted=False,
            source_channel="web",
            recorded_at=now + timedelta(seconds=2),
            withdrawn_at=now + timedelta(seconds=2),
        )
    )
    assert len(pg_app.list_all_user_consents(uid)) == 3

    pg_app.create_session(
        SessionRecord(
            session_id=uuid4(),
            user_id=uid,
            token_sha256=sha256_hex("pg-sess-1"),
            user_agent_hash=None,
            ip_hash=None,
            created_at=now,
            last_seen_at=now,
            expires_at=now + timedelta(days=7),
            revoked_at=now + timedelta(minutes=5),
            device_label="Revoked Phone",
            max_expires_at=now + timedelta(days=30),
        )
    )
    assert len(pg_app.list_all_sessions_for_user(uid)) == 1

    pg_app.create_note(
        user_id=uid, ticker="HPG", period_end_date=None, title="N1", content="C1"
    )
    pg_app.create_note(
        user_id=uid, ticker="FPT", period_end_date=None, title="N2", content="C2"
    )
    assert {n.ticker for n in pg_app.list_all_notes_for_user(uid)} == {"HPG", "FPT"}

    for idx in range(55):
        pg_app.append_audit_log(
            actor_user_id=uid,
            actor_subject_hash=sha256_hex(str(uid)),
            actor_role="USER",
            action="TEST_EVT",
            resource_type="test",
            resource_id=str(idx),
            outcome="SUCCESS",
            ip_hash="",
            metadata_json={},
        )
    assert len(pg_app.list_user_audit_logs_all(uid)) == 55

    # Create 105 private dossiers -> list_all_dossiers must return all 105 (not capped at 100)
    for i in range(105):
        pg_priv.create_dossier(
            user_id=uid,
            company_name=f"PG Co {i:03d}",
            tax_code=None,
            icb_code_level2="1700",
            statement_scope="SEPARATE",
            taxonomy_version="VAS_TT99_2025",
            unit_multiplier=1,
            source_filename=f"co_{i}.xlsx",
            source_sha256=f"{i:064x}",
            qg1_status="PASS",
            qg1_report_json={},
            periods=(date(2025, 12, 31),),
            facts=(),
        )
    assert len(pg_priv.list_all_dossiers(user_id=uid)) == 105

    _, kp, kh = generate_api_key()
    krec = pg_gw.create_api_key(
        user_id=uid,
        name="PG Key",
        key_prefix=kp,
        key_hash=kh,
        scopes=("read:derived_risk",),
    )
    pg_gw.record_usage(
        usage_date=date(2026, 6, 1),
        key_id=krec.key_id,
        user_id=uid,
        endpoint="/api/v3/open/companies/HPG/risk",
        status_code=200,
    )
    pg_gw.create_webhook(
        user_id=uid,
        label="PG Hook",
        url="https://pg.example.com/hook",
        secret_hmac="pg-secret",
        event_types=("RISK_TIER_UPGRADE",),
    )
    pg_gw.erase_for_user(uid)
    assert pg_gw.list_api_keys(uid) == []
    assert pg_gw.list_webhooks(uid) == []

    pg_hitl.insert_feedback(
        user_id=uid,
        ticker="FPT",
        icb_code_level2="9500",
        period_end_date=date(2025, 12, 31),
        signal_code="CCC_JUMP",
        verdict="CONFIRMED_RISK",
        reason_category="OTHER",
        note="PG HITL note",
        citation_page=3,
    )
    assert len(pg_hitl.list_feedback_for_user(uid)) == 1

    guard = QuotaGuard(quota_store)
    auth_u = AuthenticatedUser(
        user_id=uid,
        email="pg-parity@finintel.vn",
        role=UserRole.USER,
        consents=frozenset({ConsentPurpose.ACCOUNT_CORE}),
    )
    guard.enforce_and_consume(user=auth_u, meter="xlsx_export", units=1)
    assert len(guard.list_usage_for_user(uid)) == 1

    guard.erase_for_user(uid)
    assert guard.list_usage_for_user(uid) == []
    pg_hitl.erase_for_user(uid)
    assert pg_hitl.list_feedback_for_user(uid) == []
    pg_priv.erase_for_user(uid)
    assert pg_priv.list_all_dossiers(user_id=uid) == []
