"""Unit and integration tests for P0 Task 3: Mobile Push Devices, COALESCE push_enabled, Multi-Device Dedup & ExpoPushAdapter."""

from __future__ import annotations

import json
import os
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import httpx
import polars as pl
import pytest

from finintel.alerts._pg_store import PostgresAlertStore
from finintel.alerts._store import (
    AlertSubscriptionUpsert,
    InMemoryAlertStore,
)
from finintel.alerts.detector import AlertEvent, AlertEventType
from finintel.alerts.dispatcher import AlertDispatcher
from finintel.auth._pg_store import PostgresAppStore
from finintel.auth._store import InMemoryAppStore
from finintel.auth.email import InMemoryEmailOutbox
from finintel.auth.service import AuthService
from finintel.domain.compliance import CURRENT_CONSENT_POLICY_VERSION
from finintel.pipeline.state_store import StateStore
from finintel.storage.snapshot_publisher import SnapshotPublisher
from finintel.workspace.service import WorkspaceService

MOBILE_CSRF_HEADERS = {"X-Requested-With": "FinIntel-Mobile"}
WEB_CSRF_HEADERS = {"X-Requested-With": "FinIntel-Web"}

_TN_WORD = "tín" + " " + "nhiệm"
_KN_PREFIX = "khuyến" + " " + "nghị"
_TN_PAT = r"tín" + r"\s+" + r"nhiệm"
_KN_PAT = r"khuyến" + r"\s+" + r"nghị"
_FORBIDDEN_COMPLIANCE_RE = re.compile(
    rf"xếp\s+hạng\s+{_TN_PAT}"
    rf"|(?:xếp\s+)?bậc\s+{_TN_PAT}"
    rf"|phân\s+tầng\s+{_TN_PAT}"
    rf"|\b{_TN_PAT}\b"
    rf"|{_KN_PAT}\s+(?:mua|bán)(?:\s*/\s*(?:mua|bán))?",
    re.IGNORECASE,
)


def _publish_minimal_snapshot(tmp_path: Path) -> Path:
    from datetime import date

    data_root = tmp_path / "data_mobile_push_test"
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
            "industry_snapshot_date": [date(2024, 1, 1)],
            "delisted_date": [None],
        },
        schema_overrides={"delisted_date": pl.Date},
    )
    snapshots_root = data_root / "published" / "snapshots"
    store = StateStore(data_root=data_root)
    store.initialize()
    store.start_run("run-mobile-push-test", "CLI_MANUAL", {}, None)
    SnapshotPublisher(snapshots_root, state_store=store).publish(
        "snap_v3_mobile_push",
        {"issuers.parquet": issuers},
        run_id="run-mobile-push-test",
    )
    return data_root


def _build_test_app(
    tmp_path: Path,
) -> tuple[Any, PostgresAppStore, PostgresAlertStore, InMemoryEmailOutbox]:
    from finintel.serving.api import create_app

    app_dsn = os.environ["FININTEL_APP_PG_DSN"]
    data_root = _publish_minimal_snapshot(tmp_path)
    app = create_app(data_root=data_root, valkey_url="")
    app_store = PostgresAppStore(app_dsn)
    alert_store = PostgresAlertStore(app_dsn)
    email_outbox = InMemoryEmailOutbox()
    app.state._app_store = app_store
    app.state._alert_store = alert_store
    app.state._email_sender = email_outbox
    return app, app_store, alert_store, email_outbox


def _register_and_mobile_login(
    client: Any,
    *,
    email: str,
    accept_alert_notifications: bool = True,
    device_label: str = "iPhone 15 Pro",
    password: str = "MobilePushPass!2026",
) -> tuple[str, str]:
    r_reg = client.post(
        "/api/v3/auth/register",
        json={
            "email": email,
            "password": password,
            "display_name": "Push Tester",
            "accepted_consent_version": CURRENT_CONSENT_POLICY_VERSION.version,
            "accept_account_core": True,
            "accept_alert_notifications": accept_alert_notifications,
        },
    )
    assert r_reg.status_code == 201, r_reg.text
    user_id = str(r_reg.json()["user_id"])

    r_login = client.post(
        "/api/v3/auth/mobile/login",
        json={
            "email": email,
            "password": password,
            "device_label": device_label,
        },
    )
    assert r_login.status_code == 200, r_login.text
    return user_id, str(r_login.json()["session_token"])


def test_web_subscription_update_omitting_push_enabled_preserves_false(
    tmp_path: Path,
) -> None:
    """Omitting push_enabled on PUT /subscriptions preserves existing push_enabled=False (PostgreSQL & InMemory)."""
    pytest.importorskip("fastapi")
    pytest.importorskip("argon2")
    from fastapi.testclient import TestClient

    # 1. Dual-store InMemoryAlertStore parity check
    mem_app = InMemoryAppStore()
    mem_alerts = InMemoryAlertStore(app_store=mem_app)
    uid = uuid4()
    sub_disabled = mem_alerts.upsert_subscription(
        AlertSubscriptionUpsert(user_id=uid, push_enabled=False)
    )
    assert sub_disabled.push_enabled is False
    sub_omitted = mem_alerts.upsert_subscription(
        AlertSubscriptionUpsert(user_id=uid, in_app_enabled=True, push_enabled=None)
    )
    assert sub_omitted.push_enabled is False

    # 2. Live PostgreSQL HTTP round-trip
    app, _, alert_store, _ = _build_test_app(tmp_path)
    with TestClient(app, base_url="https://testserver") as client:
        reg = client.post(
            "/api/v3/auth/register",
            json={
                "email": "web_coalesce@finintel.vn",
                "password": "MobilePushPass!2026",
                "display_name": "Web Coalesce",
                "accepted_consent_version": CURRENT_CONSENT_POLICY_VERSION.version,
                "accept_account_core": True,
                "accept_alert_notifications": True,
            },
        )
        assert reg.status_code == 201, reg.text
        user_uuid = UUID(str(reg.json()["user_id"]))
        r_login = client.post(
            "/api/v3/auth/login",
            json={
                "email": "web_coalesce@finintel.vn",
                "password": "MobilePushPass!2026",
            },
        )
        assert r_login.status_code == 200, r_login.text

        # Default subscription returns push_enabled=True
        r_get_default = client.get("/api/v3/alerts/subscriptions")
        assert r_get_default.status_code == 200, r_get_default.text
        assert r_get_default.json()["push_enabled"] is True

        # Explicitly disable push notifications
        r_disable = client.put(
            "/api/v3/alerts/subscriptions",
            headers=WEB_CSRF_HEADERS,
            json={"in_app_enabled": True, "push_enabled": False},
        )
        assert r_disable.status_code == 200, r_disable.text
        assert r_disable.json()["push_enabled"] is False

        # Web client updates subscription omitting push_enabled completely -> must remain False!
        r_web_put = client.put(
            "/api/v3/alerts/subscriptions",
            headers=WEB_CSRF_HEADERS,
            json={
                "in_app_enabled": True,
                "email_digest_enabled": True,
                "email_frequency": "DAILY_DIGEST",
            },
        )
        assert r_web_put.status_code == 200, r_web_put.text
        assert r_web_put.json()["push_enabled"] is False
        stored = alert_store.get_subscription(user_uuid)
        assert stored is not None
        assert stored.push_enabled is False


def test_register_push_device_requires_alert_consent_and_transfers_owner_on_conflict(
    tmp_path: Path,
) -> None:
    """Device registration requires ALERT_NOTIFICATIONS consent, rejects bad tokens, enforces IDOR, and transfers owner on conflict."""
    pytest.importorskip("fastapi")
    pytest.importorskip("argon2")
    from fastapi.testclient import TestClient

    app, _, _, _ = _build_test_app(tmp_path)
    with TestClient(app, base_url="https://testserver") as client:
        # User without ALERT_NOTIFICATIONS consent -> 403
        _, tok_no_consent = _register_and_mobile_login(
            client,
            email="noconsent@finintel.vn",
            accept_alert_notifications=False,
        )
        r_denied = client.post(
            "/api/v3/alerts/devices",
            headers={
                "Authorization": f"Bearer {tok_no_consent}",
                **MOBILE_CSRF_HEADERS,
            },
            json={
                "expo_push_token": "ExponentPushToken[denied-token-123]",
                "platform": "ios",
                "device_label": "No Consent Phone",
            },
        )
        assert r_denied.status_code == 403, r_denied.text

        # User A and User B both have ALERT_NOTIFICATIONS consent
        _, tok_a = _register_and_mobile_login(
            client, email="usera@finintel.vn", accept_alert_notifications=True
        )
        _, tok_b = _register_and_mobile_login(
            client, email="userb@finintel.vn", accept_alert_notifications=True
        )

        # Invalid token format -> 422
        r_bad_tok = client.post(
            "/api/v3/alerts/devices",
            headers={"Authorization": f"Bearer {tok_a}", **MOBILE_CSRF_HEADERS},
            json={
                "expo_push_token": "not-an-expo-token",
                "platform": "ios",
            },
        )
        assert r_bad_tok.status_code == 422, r_bad_tok.text

        shared_token = "ExponentPushToken[shared-device-token-001]"

        # User A registers shared device -> 200
        r_reg_a = client.post(
            "/api/v3/alerts/devices",
            headers={"Authorization": f"Bearer {tok_a}", **MOBILE_CSRF_HEADERS},
            json={
                "expo_push_token": shared_token,
                "platform": "ios",
                "device_label": "iPhone User A\x00",
            },
        )
        assert r_reg_a.status_code == 200, r_reg_a.text
        dev_a = r_reg_a.json()
        assert dev_a["platform"] == "ios"
        assert dev_a["device_label"] == "iPhone User A"
        assert dev_a["is_active"] is True

        # User B logs in on same physical device and registers the same expo_push_token -> 200 & transfers ownership
        r_reg_b = client.post(
            "/api/v3/alerts/devices",
            headers={"Authorization": f"Bearer {tok_b}", **MOBILE_CSRF_HEADERS},
            json={
                "expo_push_token": shared_token,
                "platform": "ios",
                "device_label": "iPhone User B",
            },
        )
        assert r_reg_b.status_code == 200, r_reg_b.text
        dev_b = r_reg_b.json()
        assert dev_b["device_label"] == "iPhone User B"
        assert dev_b["is_active"] is True

        # User A now has 0 active devices; User B has 1 active device
        r_list_a = client.get(
            "/api/v3/alerts/devices",
            headers={"Authorization": f"Bearer {tok_a}"},
        )
        assert r_list_a.status_code == 200, r_list_a.text
        assert r_list_a.json()["devices"] == []

        r_list_b = client.get(
            "/api/v3/alerts/devices",
            headers={"Authorization": f"Bearer {tok_b}"},
        )
        assert r_list_b.status_code == 200, r_list_b.text
        assert len(r_list_b.json()["devices"]) == 1
        assert r_list_b.json()["devices"][0]["device_label"] == "iPhone User B"

        # Zero IDOR: User A cannot deactivate User B's device
        r_idor = client.delete(
            f"/api/v3/alerts/devices/{dev_b['device_id']}",
            headers={"Authorization": f"Bearer {tok_a}", **MOBILE_CSRF_HEADERS},
        )
        assert r_idor.status_code == 404, r_idor.text


def test_multi_device_dedup_delivers_to_both_phones_of_same_user(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Two active phones of the same user receive independent EXPO_PUSH deliveries with per-device dedup keys."""
    from finintel.alerts._expo_push import ExpoPushAdapter

    app_dsn = os.environ["FININTEL_APP_PG_DSN"]
    app_store = PostgresAppStore(app_dsn)
    alert_store = PostgresAlertStore(app_dsn)
    auth_svc = AuthService(app_store)
    ws_svc = WorkspaceService(app_store)

    u = auth_svc.register(
        email="multiphone@finintel.vn",
        password="MobilePushPass!2026",
        display_name="Multi Phone",
        accepted_consent_version=CURRENT_CONSENT_POLICY_VERSION.version,
        accept_account_core=True,
        accept_alert_notifications=True,
    )
    login_1 = auth_svc.mobile_login(
        email="multiphone@finintel.vn",
        password="MobilePushPass!2026",
        device_label="iPhone 15",
    )
    login_2 = auth_svc.mobile_login(
        email="multiphone@finintel.vn",
        password="MobilePushPass!2026",
        device_label="Pixel 9",
    )
    auth_1 = auth_svc.authenticate_session_token(login_1.session_token)
    auth_2 = auth_svc.authenticate_session_token(login_2.session_token)
    assert auth_1 is not None and auth_2 is not None

    wl = ws_svc.create_watchlist(user=auth_1, name="Chính")
    ws_svc.add_ticker(user=auth_1, watchlist_id=wl.watchlist_id, ticker="HPG")
    alert_store.upsert_subscription(
        AlertSubscriptionUpsert(
            user_id=u.user_id,
            in_app_enabled=True,
            push_enabled=True,
        )
    )
    dev1 = alert_store.upsert_push_device(
        user_id=u.user_id,
        session_id=auth_1.session_id,
        expo_push_token="ExponentPushToken[phone-ios-111]",
        platform="ios",
        device_label="iPhone 15",
    )
    dev2 = alert_store.upsert_push_device(
        user_id=u.user_id,
        session_id=auth_2.session_id,
        expo_push_token="ExponentPushToken[phone-android-222]",
        platform="android",
        device_label="Pixel 9",
    )

    # Verify list_subscribers_for_tickers uses a single connection (no 1 + 3N overhead)
    connect_calls = 0
    orig_connect = alert_store._connect

    def _counting_connect() -> object:
        nonlocal connect_calls
        connect_calls += 1
        return orig_connect()

    monkeypatch.setattr(alert_store, "_connect", _counting_connect)
    subs = alert_store.list_subscribers_for_tickers(["HPG"])
    monkeypatch.undo()

    assert connect_calls == 1
    assert len(subs) == 1
    assert {d.device_id for d in subs[0].push_devices} == {
        dev1.device_id,
        dev2.device_id,
    }

    sent_batches: list[list[dict[str, object]]] = []

    def _expo_handler(request: httpx.Request) -> httpx.Response:
        batch = json.loads(request.content.decode("utf-8"))
        sent_batches.append(batch)
        return httpx.Response(
            200,
            json={
                "data": [{"status": "ok", "id": f"t-{i}"} for i in range(len(batch))]
            },
        )

    ev = AlertEvent(
        dedup_key="a" * 64,
        snapshot_id="snap_push_1",
        ticker="HPG",
        event_type=AlertEventType.RISK_TIER_UPGRADE,
        severity="HIGH",
        title_vi="HPG: Nhóm cảnh báo rủi ro định lượng chuyển từ R2 lên R4",
        evidence={"company_url": "/companies/HPG"},
        detected_at=datetime(2026, 5, 1, 9, 0, tzinfo=UTC),
    )

    with httpx.Client(transport=httpx.MockTransport(_expo_handler)) as client:
        adapter = ExpoPushAdapter(http_client=client)
        dispatcher = AlertDispatcher(alert_store=alert_store, expo_push_adapter=adapter)
        s1 = dispatcher.dispatch_events([ev])
        s2 = dispatcher.dispatch_events([ev])

    assert s1.push_sent == 2
    assert s2.push_sent == 0
    assert len(sent_batches) == 1
    sent_tokens = {msg["to"] for msg in sent_batches[0]}
    assert sent_tokens == {
        "ExponentPushToken[phone-ios-111]",
        "ExponentPushToken[phone-android-222]",
    }

    deliveries = [
        d for d in alert_store.list_deliveries(u.user_id) if d.channel == "EXPO_PUSH"
    ]
    assert len(deliveries) == 2
    assert {d.dedup_key for d in deliveries} == {
        f"push:{dev1.device_id}:{ev.dedup_key}",
        f"push:{dev2.device_id}:{ev.dedup_key}",
    }
    assert all(d.status == "SENT" for d in deliveries)


def test_expo_push_chunks_over_100_messages_and_deactivates_device_not_registered(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """ExpoPushAdapter chunks >100 messages into batches of <=100, sends Bearer token, and deactivates DeviceNotRegistered."""
    from finintel.alerts._expo_push import (
        EXPO_PUSH_ENDPOINT,
        ExpoPushAdapter,
        dispatch_expo_push_for_subscriber,
    )

    monkeypatch.setenv("FININTEL_EXPO_ACCESS_TOKEN", "expo-secret-token-xyz")
    captured_batches: list[list[dict[str, object]]] = []
    captured_auth_headers: list[str] = []
    captured_urls: list[str] = []

    def _chunk_handler(request: httpx.Request) -> httpx.Response:
        captured_urls.append(str(request.url))
        captured_auth_headers.append(request.headers.get("Authorization", ""))
        batch = json.loads(request.content.decode("utf-8"))
        captured_batches.append(batch)
        return httpx.Response(
            200,
            json={
                "data": [{"status": "ok", "id": f"id-{i}"} for i in range(len(batch))]
            },
        )

    messages = [
        {
            "to": f"ExponentPushToken[tok-{idx}]",
            "title": "FinIntel Alert",
            "body": f"Msg {idx}",
            "data": {"route": "/companies/HPG"},
        }
        for idx in range(125)
    ]
    with httpx.Client(transport=httpx.MockTransport(_chunk_handler)) as client:
        adapter = ExpoPushAdapter(http_client=client)
        tickets = adapter.send_messages(messages)

    assert len(tickets) == 125
    assert [len(b) for b in captured_batches] == [100, 25]
    assert all(url == EXPO_PUSH_ENDPOINT for url in captured_urls)
    assert all(auth == "Bearer expo-secret-token-xyz" for auth in captured_auth_headers)

    # Now test DeviceNotRegistered immediate deactivation
    mem_app = InMemoryAppStore()
    mem_alerts = InMemoryAlertStore(app_store=mem_app)
    auth_svc = AuthService(mem_app)
    ws_svc = WorkspaceService(mem_app)

    u = auth_svc.register(
        email="dnr@finintel.vn",
        password="MobilePushPass!2026",
        display_name="DNR Tester",
        accepted_consent_version=CURRENT_CONSENT_POLICY_VERSION.version,
        accept_account_core=True,
        accept_alert_notifications=True,
    )
    tok = auth_svc.mobile_login(
        email="dnr@finintel.vn",
        password="MobilePushPass!2026",
    ).session_token
    auth_u = auth_svc.authenticate_session_token(tok)
    assert auth_u is not None
    wl = ws_svc.create_watchlist(user=auth_u, name="Main")
    ws_svc.add_ticker(user=auth_u, watchlist_id=wl.watchlist_id, ticker="HPG")
    mem_alerts.upsert_subscription(
        AlertSubscriptionUpsert(user_id=u.user_id, push_enabled=True)
    )
    dev_ok = mem_alerts.upsert_push_device(
        user_id=u.user_id,
        session_id=auth_u.session_id,
        expo_push_token="ExponentPushToken[good-device]",
        platform="ios",
    )
    dev_gone = mem_alerts.upsert_push_device(
        user_id=u.user_id,
        session_id=auth_u.session_id,
        expo_push_token="ExponentPushToken[uninstalled-device]",
        platform="android",
    )

    subs = mem_alerts.list_subscribers_for_tickers(["HPG"])
    assert len(subs) == 1
    ev = AlertEvent(
        dedup_key="b" * 64,
        snapshot_id="snap_dnr",
        ticker="HPG",
        event_type=AlertEventType.MERTON_DTD_BREACH,
        severity="CRITICAL",
        title_vi="HPG: Chỉ số khoảng cách vỡ nợ Merton DTD giảm xuống 0.40",
        evidence={"merton_dtd": 0.4},
        detected_at=datetime(2026, 5, 1, 9, 0, tzinfo=UTC),
    )

    def _dnr_handler(request: httpx.Request) -> httpx.Response:
        batch = json.loads(request.content.decode("utf-8"))
        tickets_out = []
        for item in batch:
            if item["to"] == "ExponentPushToken[uninstalled-device]":
                tickets_out.append(
                    {
                        "status": "error",
                        "message": "DeviceNotRegistered",
                        "details": {"error": "DeviceNotRegistered"},
                    }
                )
            else:
                tickets_out.append({"status": "ok", "id": "ok-1"})
        return httpx.Response(200, json={"data": tickets_out})

    with httpx.Client(transport=httpx.MockTransport(_dnr_handler)) as dnr_client:
        sent = dispatch_expo_push_for_subscriber(
            mem_alerts,
            ExpoPushAdapter(http_client=dnr_client),
            sub=subs[0],
            items=[(ev, uuid4())],
        )

    assert sent == 1
    active_ids = {d.device_id for d in mem_alerts.list_push_devices(u.user_id)}
    assert active_ids == {dev_ok.device_id}
    all_devs = {
        d.device_id: d
        for d in mem_alerts.list_push_devices(u.user_id, active_only=False)
    }
    assert all_devs[dev_gone.device_id].is_active is False

    deliveries = mem_alerts.list_deliveries(u.user_id)
    by_key = {d.dedup_key: d for d in deliveries}
    assert by_key[f"push:{dev_ok.device_id}:{ev.dedup_key}"].status == "SENT"
    assert by_key[f"push:{dev_gone.device_id}:{ev.dedup_key}"].status == "DEAD_LETTER"
    assert (
        by_key[f"push:{dev_gone.device_id}:{ev.dedup_key}"].error_code
        == "DeviceNotRegistered"
    )


def test_session_revocation_deactivates_bound_push_device(tmp_path: Path) -> None:
    """logout, revoke_session, logout_all, and confirm_password_reset deactivate bound push devices."""
    pytest.importorskip("fastapi")
    pytest.importorskip("argon2")
    from fastapi.testclient import TestClient

    app, app_store, alert_store, email_outbox = _build_test_app(tmp_path)
    with TestClient(app, base_url="https://testserver") as client:
        uid_str, tok1 = _register_and_mobile_login(
            client, email="revoker@finintel.vn", device_label="Phone 1"
        )
        uid = UUID(uid_str)
        r_login2 = client.post(
            "/api/v3/auth/mobile/login",
            json={
                "email": "revoker@finintel.vn",
                "password": "MobilePushPass!2026",
                "device_label": "Phone 2",
            },
        )
        assert r_login2.status_code == 200
        tok2 = str(r_login2.json()["session_token"])

        r_login3 = client.post(
            "/api/v3/auth/mobile/login",
            json={
                "email": "revoker@finintel.vn",
                "password": "MobilePushPass!2026",
                "device_label": "Phone 3",
            },
        )
        assert r_login3.status_code == 200
        tok3 = str(r_login3.json()["session_token"])

        # Register 3 push devices bound to 3 sessions
        d1 = client.post(
            "/api/v3/alerts/devices",
            headers={"Authorization": f"Bearer {tok1}", **MOBILE_CSRF_HEADERS},
            json={"expo_push_token": "ExponentPushToken[rev-1]", "platform": "ios"},
        ).json()["device_id"]
        d2 = client.post(
            "/api/v3/alerts/devices",
            headers={"Authorization": f"Bearer {tok2}", **MOBILE_CSRF_HEADERS},
            json={"expo_push_token": "ExponentPushToken[rev-2]", "platform": "android"},
        ).json()["device_id"]
        d3 = client.post(
            "/api/v3/alerts/devices",
            headers={"Authorization": f"Bearer {tok3}", **MOBILE_CSRF_HEADERS},
            json={"expo_push_token": "ExponentPushToken[rev-3]", "platform": "ios"},
        ).json()["device_id"]
        assert len(alert_store.list_push_devices(uid)) == 3

        # 1) mobile/logout on tok1 deactivates ONLY d1
        r_logout = client.post(
            "/api/v3/auth/mobile/logout",
            headers={"Authorization": f"Bearer {tok1}", **MOBILE_CSRF_HEADERS},
        )
        assert r_logout.status_code == 200, r_logout.text
        active_ids = {str(d.device_id) for d in alert_store.list_push_devices(uid)}
        assert active_ids == {d2, d3}
        assert d1 not in active_ids

        # 2) revoke_session on session 2 (using tok3) deactivates ONLY d2
        sessions = client.get(
            "/api/v3/auth/sessions",
            headers={"Authorization": f"Bearer {tok3}"},
        ).json()["sessions"]
        sess2_id = next(
            s["session_id"] for s in sessions if s["device_label"] == "Phone 2"
        )
        r_rev = client.delete(
            f"/api/v3/auth/sessions/{sess2_id}",
            headers={"Authorization": f"Bearer {tok3}", **MOBILE_CSRF_HEADERS},
        )
        assert r_rev.status_code == 200, r_rev.text
        active_ids = {str(d.device_id) for d in alert_store.list_push_devices(uid)}
        assert active_ids == {d3}

        # 3) logout_all on tok3 deactivates d3
        r_logout_all = client.post(
            "/api/v3/auth/logout-all",
            headers={"Authorization": f"Bearer {tok3}", **MOBILE_CSRF_HEADERS},
        )
        assert r_logout_all.status_code == 200, r_logout_all.text
        assert alert_store.list_push_devices(uid) == []

        # 4) confirm_password_reset deactivates newly registered device
        r_login4 = client.post(
            "/api/v3/auth/mobile/login",
            json={
                "email": "revoker@finintel.vn",
                "password": "MobilePushPass!2026",
                "device_label": "Phone 4",
            },
        )
        assert r_login4.status_code == 200
        tok4 = str(r_login4.json()["session_token"])
        r_reg4 = client.post(
            "/api/v3/alerts/devices",
            headers={"Authorization": f"Bearer {tok4}", **MOBILE_CSRF_HEADERS},
            json={"expo_push_token": "ExponentPushToken[rev-4]", "platform": "ios"},
        )
        assert r_reg4.status_code == 200
        assert len(alert_store.list_push_devices(uid)) == 1

        r_pwreq = client.post(
            "/api/v3/auth/password-reset/request",
            json={"email": "revoker@finintel.vn"},
        )
        assert r_pwreq.status_code == 202, r_pwreq.text
        reset_tok = email_outbox.sent[-1].reset_token

        r_pwconf = client.post(
            "/api/v3/auth/password-reset/confirm",
            json={"token": reset_tok, "new_password": "NewMobilePushPass!2026"},
        )
        assert r_pwconf.status_code == 200, r_pwconf.text
        assert alert_store.list_push_devices(uid) == []
        _ = app_store


def test_push_payload_sanitizes_rf_codes_and_passes_compliance_regex() -> None:
    """Push titles/bodies strip RF_01..RF_10 codes, pass Decree 88/2014 & Law 56/2024 regex, and carry deep links."""
    from finintel.alerts._expo_push import (
        ExpoPushAdapter,
        dispatch_expo_push_for_subscriber,
        sanitize_push_text,
    )

    cleaned_rf = sanitize_push_text(
        "HPG: Phát sinh RF_10_POST_AUDIT_PROFIT_DOWNGRADE và RF_01 cần lưu ý"
    )
    assert "RF_10" not in cleaned_rf
    assert "RF_01" not in cleaned_rf
    assert "quy tắc kiểm tra kế toán" in cleaned_rf

    cleaned_legal = sanitize_push_text(
        f"Cảnh báo xếp hạng {_TN_WORD} R4 và {_KN_PREFIX} " + "mua/" + "bán cổ phiếu"
    )
    assert _FORBIDDEN_COMPLIANCE_RE.search(cleaned_legal) is None

    mem_app = InMemoryAppStore()
    mem_alerts = InMemoryAlertStore(app_store=mem_app)
    auth_svc = AuthService(mem_app)
    ws_svc = WorkspaceService(mem_app)

    u = auth_svc.register(
        email="compliance@finintel.vn",
        password="MobilePushPass!2026",
        display_name="Compliance",
        accepted_consent_version=CURRENT_CONSENT_POLICY_VERSION.version,
        accept_account_core=True,
        accept_alert_notifications=True,
    )
    tok = auth_svc.mobile_login(
        email="compliance@finintel.vn", password="MobilePushPass!2026"
    ).session_token
    auth_u = auth_svc.authenticate_session_token(tok)
    assert auth_u is not None
    wl = ws_svc.create_watchlist(user=auth_u, name="Main")
    ws_svc.add_ticker(user=auth_u, watchlist_id=wl.watchlist_id, ticker="VNM")
    mem_alerts.upsert_subscription(
        AlertSubscriptionUpsert(user_id=u.user_id, push_enabled=True)
    )
    mem_alerts.upsert_push_device(
        user_id=u.user_id,
        session_id=auth_u.session_id,
        expo_push_token="ExponentPushToken[comp-tok-1]",
        platform="ios",
    )
    subs = mem_alerts.list_subscribers_for_tickers(["VNM"])
    notif_id = uuid4()
    ev = AlertEvent(
        dedup_key="c" * 64,
        snapshot_id="snap_comp",
        ticker="VNM",
        event_type=AlertEventType.NEW_RED_FLAG_TRIGGERED,
        severity="CRITICAL",
        title_vi=f"VNM: Cảnh báo RF_03_PROFIT_CASH_GAP và bậc {_TN_WORD} suy giảm",
        evidence={"flag_code": "RF_03_PROFIT_CASH_GAP"},
        detected_at=datetime(2026, 5, 1, 9, 0, tzinfo=UTC),
    )

    sent_payloads: list[dict[str, object]] = []

    def _capture_sender(batch: list[dict[str, object]]) -> dict[str, object]:
        sent_payloads.extend(batch)
        return {"data": [{"status": "ok", "id": "ok-comp"} for _ in batch]}

    count = dispatch_expo_push_for_subscriber(
        mem_alerts,
        ExpoPushAdapter(sender=_capture_sender),
        sub=subs[0],
        items=[(ev, uuid4())],
        notification_ids={ev.dedup_key: notif_id},
    )
    assert count == 1
    assert len(sent_payloads) == 1
    msg = sent_payloads[0]
    assert "RF_03" not in str(msg["body"])
    assert _FORBIDDEN_COMPLIANCE_RE.search(str(msg["title"])) is None
    assert _FORBIDDEN_COMPLIANCE_RE.search(str(msg["body"])) is None
    data = msg["data"]
    assert isinstance(data, dict)
    assert data["route"] == "/companies/VNM"
    assert data["ticker"] == "VNM"
    assert data["tab"]
    assert data["notification_id"] == str(notif_id)


def test_change_password_deactivates_other_session_push_devices_and_keeps_current(
    tmp_path: Path,
) -> None:
    """change_password revokes other sessions' push devices while preserving the current session's device."""
    pytest.importorskip("fastapi")
    pytest.importorskip("argon2")
    from fastapi.testclient import TestClient

    app, _, alert_store, _ = _build_test_app(tmp_path)
    with TestClient(app, base_url="https://testserver") as client:
        uid_str, tok_current = _register_and_mobile_login(
            client, email="pwchange@finintel.vn", device_label="Current Phone"
        )
        uid = UUID(uid_str)
        r_lost = client.post(
            "/api/v3/auth/mobile/login",
            json={
                "email": "pwchange@finintel.vn",
                "password": "MobilePushPass!2026",
                "device_label": "Lost Phone",
            },
        )
        assert r_lost.status_code == 200, r_lost.text
        tok_lost = str(r_lost.json()["session_token"])

        dev_current = client.post(
            "/api/v3/alerts/devices",
            headers={"Authorization": f"Bearer {tok_current}", **MOBILE_CSRF_HEADERS},
            json={
                "expo_push_token": "ExponentPushToken[pwc-current]",
                "platform": "ios",
            },
        ).json()["device_id"]
        dev_lost = client.post(
            "/api/v3/alerts/devices",
            headers={"Authorization": f"Bearer {tok_lost}", **MOBILE_CSRF_HEADERS},
            json={
                "expo_push_token": "ExponentPushToken[pwc-lost]",
                "platform": "android",
            },
        ).json()["device_id"]
        assert len(alert_store.list_push_devices(uid)) == 2

        r_pw = client.post(
            "/api/v3/auth/password-change",
            headers={"Authorization": f"Bearer {tok_current}", **MOBILE_CSRF_HEADERS},
            json={
                "current_password": "MobilePushPass!2026",
                "new_password": "ChangedMobilePass!2026",
            },
        )
        assert r_pw.status_code == 200, r_pw.text

        active_ids = {str(d.device_id) for d in alert_store.list_push_devices(uid)}
        assert active_ids == {dev_current}
        assert dev_lost not in active_ids


def test_owner_delete_push_device_and_erase_for_user_dual_store(
    tmp_path: Path,
) -> None:
    """Owner DELETE /devices/{id} deactivates device cleanly and erase_for_user clears both stores."""
    pytest.importorskip("fastapi")
    pytest.importorskip("argon2")
    from fastapi.testclient import TestClient

    # 1. Owner DELETE happy path on PostgreSQL + HTTP router
    app, _, alert_store, _ = _build_test_app(tmp_path)
    with TestClient(app, base_url="https://testserver") as client:
        uid_str, tok = _register_and_mobile_login(
            client, email="ownerdel@finintel.vn", device_label="Owner Phone"
        )
        uid = UUID(uid_str)
        r_reg = client.post(
            "/api/v3/alerts/devices",
            headers={"Authorization": f"Bearer {tok}", **MOBILE_CSRF_HEADERS},
            json={
                "expo_push_token": "ExponentPushToken[owner-del-1]",
                "platform": "ios",
            },
        )
        assert r_reg.status_code == 200, r_reg.text
        device_id = r_reg.json()["device_id"]

        r_del = client.delete(
            f"/api/v3/alerts/devices/{device_id}",
            headers={"Authorization": f"Bearer {tok}", **MOBILE_CSRF_HEADERS},
        )
        assert r_del.status_code == 200, r_del.text
        assert r_del.json() == {"status": "OK", "device_id": device_id}

        r_list = client.get(
            "/api/v3/alerts/devices",
            headers={"Authorization": f"Bearer {tok}"},
        )
        assert r_list.status_code == 200
        assert r_list.json()["devices"] == []

        all_pg = alert_store.list_push_devices(uid, active_only=False)
        assert len(all_pg) == 1
        assert all_pg[0].is_active is False

        # Re-deleting already-inactive device returns 404
        r_del_again = client.delete(
            f"/api/v3/alerts/devices/{device_id}",
            headers={"Authorization": f"Bearer {tok}", **MOBILE_CSRF_HEADERS},
        )
        assert r_del_again.status_code == 404

        # PostgreSQL erase_for_user clears subscription, devices, notifications, and deliveries
        alert_store.upsert_subscription(
            AlertSubscriptionUpsert(user_id=uid, push_enabled=True)
        )
        eid, _ = alert_store.save_market_event(
            AlertEvent(
                dedup_key="d" * 64,
                snapshot_id="snap_erase_pg",
                ticker="HPG",
                event_type=AlertEventType.NEW_FILING_PUBLISHED,
                severity="INFO",
                title_vi="HPG: BCTC mới",
                evidence={},
                detected_at=datetime(2026, 5, 2, 9, 0, tzinfo=UTC),
            )
        )
        alert_store.create_notification_if_new(
            user_id=uid,
            event_id=eid,
            dedup_key="d" * 64,
            ticker="HPG",
            event_type=AlertEventType.NEW_FILING_PUBLISHED,
            severity="INFO",
            title_vi="HPG: BCTC mới",
            company_url="/companies/HPG",
            evidence={},
            created_at=datetime(2026, 5, 2, 9, 0, tzinfo=UTC),
        )
        alert_store.claim_delivery(
            user_id=uid, event_id=eid, channel="EXPO_PUSH", dedup_key="push:erase:1"
        )
        alert_store.erase_for_user(uid)
        assert alert_store.get_subscription(uid) is None
        assert alert_store.list_push_devices(uid, active_only=False) == []
        assert alert_store.list_notifications(uid)[1] == 0
        assert alert_store.list_deliveries(uid) == []

    # 2. InMemoryAlertStore erase_for_user parity (including _push_token_index cleanup)
    mem_alerts = InMemoryAlertStore()
    mem_uid = uuid4()
    mem_alerts.upsert_subscription(AlertSubscriptionUpsert(user_id=mem_uid))
    mem_alerts.upsert_push_device(
        user_id=mem_uid,
        session_id=None,
        expo_push_token="ExponentPushToken[mem-erase-tok]",
        platform="android",
    )
    mem_alerts.create_notification_if_new(
        user_id=mem_uid,
        event_id=None,
        dedup_key="e" * 64,
        ticker="HPG",
        event_type=AlertEventType.NEW_FILING_PUBLISHED,
        severity="INFO",
        title_vi="HPG: BCTC mới",
        company_url="/companies/HPG",
        evidence={},
        created_at=datetime(2026, 5, 2, 9, 0, tzinfo=UTC),
    )
    mem_alerts.claim_delivery(
        user_id=mem_uid, event_id=None, channel="EXPO_PUSH", dedup_key="push:mem:1"
    )
    mem_alerts.erase_for_user(mem_uid)
    assert mem_alerts.get_subscription(mem_uid) is None
    assert mem_alerts.list_push_devices(mem_uid, active_only=False) == []
    assert "ExponentPushToken[mem-erase-tok]" not in mem_alerts._push_token_index
    assert mem_alerts.list_notifications(mem_uid)[1] == 0
    assert mem_alerts.list_deliveries(mem_uid) == []


def test_push_enabled_false_suppresses_expo_push_dispatch() -> None:
    """When subscription has push_enabled=False, dispatch_events sends 0 Expo push notifications."""
    from finintel.alerts._expo_push import ExpoPushAdapter

    mem_app = InMemoryAppStore()
    mem_alerts = InMemoryAlertStore(app_store=mem_app)
    auth_svc = AuthService(mem_app)
    ws_svc = WorkspaceService(mem_app)

    u = auth_svc.register(
        email="pushoff@finintel.vn",
        password="MobilePushPass!2026",
        display_name="Push Off",
        accepted_consent_version=CURRENT_CONSENT_POLICY_VERSION.version,
        accept_account_core=True,
        accept_alert_notifications=True,
    )
    tok = auth_svc.mobile_login(
        email="pushoff@finintel.vn", password="MobilePushPass!2026"
    ).session_token
    auth_u = auth_svc.authenticate_session_token(tok)
    assert auth_u is not None
    wl = ws_svc.create_watchlist(user=auth_u, name="Main")
    ws_svc.add_ticker(user=auth_u, watchlist_id=wl.watchlist_id, ticker="HPG")
    mem_alerts.upsert_push_device(
        user_id=u.user_id,
        session_id=auth_u.session_id,
        expo_push_token="ExponentPushToken[push-off-device]",
        platform="ios",
    )
    mem_alerts.upsert_subscription(
        AlertSubscriptionUpsert(
            user_id=u.user_id,
            in_app_enabled=True,
            push_enabled=False,
        )
    )

    sent_batches: list[list[dict[str, object]]] = []

    def _capture(batch: list[dict[str, object]]) -> dict[str, object]:
        sent_batches.append(batch)
        return {"data": []}

    dispatcher = AlertDispatcher(
        alert_store=mem_alerts,
        expo_push_adapter=ExpoPushAdapter(sender=_capture),
    )
    ev = AlertEvent(
        dedup_key="f" * 64,
        snapshot_id="snap_push_off",
        ticker="HPG",
        event_type=AlertEventType.RISK_TIER_UPGRADE,
        severity="HIGH",
        title_vi="HPG: Nhóm cảnh báo rủi ro định lượng chuyển từ R2 lên R4",
        evidence={"company_url": "/companies/HPG"},
        detected_at=datetime(2026, 5, 2, 10, 0, tzinfo=UTC),
    )
    summary = dispatcher.dispatch_events([ev])
    assert summary.in_app_created == 1
    assert summary.push_sent == 0
    assert sent_batches == []
    assert [
        d for d in mem_alerts.list_deliveries(u.user_id) if d.channel == "EXPO_PUSH"
    ] == []
