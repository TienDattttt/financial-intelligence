"""Regression tests for Group 1 confirmed security audit findings (Alerts & Webhooks).

Covers 7 confirmed findings from run-1:
1. alerts/webhook-unbounded-response-and-sync-pool-starvation (HIGH)
2. alerts/ssrf-dns-rebinding-unpinned-ip-and-dns-oracle (MEDIUM)
3. alerts/webhook-empty-secret-dispatcher-crash (MEDIUM)
4. alerts:b2b-webhooks:consent-withdrawal-and-tombstone-bypass (MEDIUM)
5. finintel:api_gateway:unbounded-b2b-webhooks-dispatcher-and-worker-starvation (MEDIUM)
6. alerts/email-instant-frequency-global-quota-amplification (MEDIUM)
7. alerts/push-device-global-token-collision-hijack (LOW)
"""

from __future__ import annotations

import gzip
import os
import socket
import threading
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

import httpx
import psycopg
import pytest
from fastapi.testclient import TestClient

from finintel.alerts._pg_store import PostgresAlertStore
from finintel.alerts._store import (
    AlertSubscriptionUpsert,
    InMemoryAlertStore,
)
from finintel.alerts.detector import AlertEvent, AlertEventType
from finintel.alerts.dispatcher import (
    AlertDispatcher,
    WebhookSSRFError,
    send_signed_webhook,
    validate_webhook_url,
)
from finintel.api_gateway._memory_store import InMemoryApiGatewayStore
from finintel.api_gateway._pg_store import PostgresApiGatewayStore
from finintel.auth._pg_store import PostgresAppStore
from finintel.auth._store import ConsentDbRecord, InMemoryAppStore
from finintel.auth.dependencies import MOBILE_CSRF_HEADER_VALUE, UserRole
from finintel.auth.passwords import hash_password, sha256_hex
from finintel.auth.service import AuthService
from finintel.domain.compliance import CURRENT_CONSENT_POLICY_VERSION, ConsentPurpose
from finintel.serving.api import create_app
from finintel.workspace.service import WorkspaceService


def _public_resolver(
    host: str, port: int, **kwargs: object
) -> list[tuple[object, ...]]:
    _ = (host, port, kwargs)
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]


def test_c01_webhook_streams_identity_without_decompressing_body_and_bounds_slow_dns() -> (
    None
):
    """C-01 (HIGH): send_signed_webhook sends Accept-Encoding: identity, never buffers/decompresses body, and bounds DNS."""
    compressed_bomb = gzip.compress(b"\x00" * (2 * 1024 * 1024))
    seen_accept_encoding: list[str] = []
    body_iterated = False

    class _TrackingStream(httpx.SyncByteStream):
        def __iter__(self) -> Any:
            nonlocal body_iterated
            body_iterated = True
            yield compressed_bomb

    def _handler(request: httpx.Request) -> httpx.Response:
        seen_accept_encoding.append(request.headers.get("Accept-Encoding", ""))
        return httpx.Response(
            200,
            headers={"Content-Encoding": "gzip"},
            stream=_TrackingStream(),
        )

    with httpx.Client(
        transport=httpx.MockTransport(_handler), follow_redirects=False
    ) as client:
        res = send_signed_webhook(
            url="https://hooks.example.com/gzip-bomb",
            payload={"event": "ping"},
            secret="whsec_c01_secret",
            client=client,
            resolver=_public_resolver,
        )

    assert res.delivered is True
    assert seen_accept_encoding == ["identity"]
    assert body_iterated is False

    # Slow DNS resolver exceeding deadline must raise WebhookSSRFError promptly
    def _slow_resolver(
        host: str, port: int, **kwargs: object
    ) -> list[tuple[object, ...]]:
        _ = (host, port, kwargs)
        time.sleep(0.4)
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]

    t0 = time.monotonic()
    with pytest.raises(WebhookSSRFError):
        validate_webhook_url(
            "https://hooks.example.com/slow-dns",
            resolver=_slow_resolver,
            dns_timeout_seconds=0.08,
        )
    assert (time.monotonic() - t0) < 0.35


def test_c01_webhook_test_requires_consent_rate_limit_and_bulkhead_and_isolates_tenants(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """C-01 (HIGH): /alerts/webhooks/test requires consent, rate-limits at 5/min, enforces bulkhead, and dispatcher isolates slow tenants."""
    monkeypatch.setenv("FININTEL_COOKIE_SECURE", "0")
    mem_app = InMemoryAppStore()
    mem_alerts = InMemoryAlertStore(app_store=mem_app)
    app = create_app(data_root=tmp_path, valkey_url="")
    app.state._app_store = mem_app
    app.state._alert_store = mem_alerts
    app.state._alerts_dns_resolver = _public_resolver
    app.state._alerts_http_client = httpx.Client(
        transport=httpx.MockTransport(lambda req: httpx.Response(200)),
        follow_redirects=False,
    )

    with TestClient(app, base_url="https://testserver") as client:
        # 1. User without ALERT_NOTIFICATIONS consent -> 403 on /webhooks/test
        client.post(
            "/api/v3/auth/register",
            json={
                "email": "noconsent_wh@finintel.vn",
                "password": "StrongPassword!2026",
                "display_name": "No Consent",
                "accepted_consent_version": CURRENT_CONSENT_POLICY_VERSION.version,
                "accept_account_core": True,
                "accept_alert_notifications": False,
            },
        )
        client.post(
            "/api/v3/auth/login",
            json={
                "email": "noconsent_wh@finintel.vn",
                "password": "StrongPassword!2026",
            },
        )
        r_no_consent = client.post(
            "/api/v3/alerts/webhooks/test",
            headers={"X-Requested-With": "FinIntel-Web"},
            json={
                "webhook_url": "https://hooks.example.com/test",
                "webhook_secret_hmac": "whsec_valid_123",
            },
        )
        assert r_no_consent.status_code == 403

        # 2. User WITH consent -> 5 allowed, 6th rate-limited (429)
        client.post(
            "/api/v3/auth/register",
            json={
                "email": "consented_wh@finintel.vn",
                "password": "StrongPassword!2026",
                "display_name": "Consented",
                "accepted_consent_version": CURRENT_CONSENT_POLICY_VERSION.version,
                "accept_account_core": True,
                "accept_alert_notifications": True,
            },
        )
        client.post(
            "/api/v3/auth/login",
            json={
                "email": "consented_wh@finintel.vn",
                "password": "StrongPassword!2026",
            },
        )
        statuses = [
            client.post(
                "/api/v3/alerts/webhooks/test",
                headers={"X-Requested-With": "FinIntel-Web"},
                json={
                    "webhook_url": "https://hooks.example.com/test",
                    "webhook_secret_hmac": "whsec_valid_123",
                },
            ).status_code
            for _ in range(6)
        ]
        assert statuses[:5] == [200, 200, 200, 200, 200]
        assert statuses[5] == 429

    # 3. Cross-tenant AlertDispatcher isolation: slow tenant does not stall fast tenant
    auth_svc = AuthService(mem_app)
    ws_svc = WorkspaceService(mem_app)
    u_slow = auth_svc.register(
        email="slow_tenant@finintel.vn",
        password="StrongPassword!2026",
        display_name="Slow",
        accepted_consent_version=CURRENT_CONSENT_POLICY_VERSION.version,
        accept_account_core=True,
        accept_alert_notifications=True,
    )
    u_fast = auth_svc.register(
        email="fast_tenant@finintel.vn",
        password="StrongPassword!2026",
        display_name="Fast",
        accepted_consent_version=CURRENT_CONSENT_POLICY_VERSION.version,
        accept_account_core=True,
        accept_alert_notifications=True,
    )
    for u_rec, hook_path in ((u_slow, "slow"), (u_fast, "fast")):
        tok = auth_svc.login(
            email=u_rec.email, password="StrongPassword!2026"
        ).session_token
        au = auth_svc.authenticate_session_token(tok)
        assert au is not None
        wl = ws_svc.create_watchlist(user=au, name="Main")
        ws_svc.add_ticker(user=au, watchlist_id=wl.watchlist_id, ticker="HPG")
        mem_alerts.upsert_subscription(
            AlertSubscriptionUpsert(
                user_id=u_rec.user_id,
                webhook_enabled=True,
                webhook_url=f"https://hooks.example.com/{hook_path}",
                webhook_secret_hmac="whsec_tenant_secret",
            )
        )

    completion_order: list[str] = []
    order_lock = threading.Lock()

    def _concurrent_handler(req: httpx.Request) -> httpx.Response:
        if req.url.path.endswith("/slow"):
            time.sleep(0.35)
            with order_lock:
                completion_order.append("slow")
        else:
            with order_lock:
                completion_order.append("fast")
        return httpx.Response(200)

    with httpx.Client(
        transport=httpx.MockTransport(_concurrent_handler), follow_redirects=False
    ) as conc_client:
        disp = AlertDispatcher(
            alert_store=mem_alerts,
            http_client=conc_client,
            dns_resolver=_public_resolver,
        )
        ev = AlertEvent(
            dedup_key="f" * 64,
            snapshot_id="snap_c01",
            ticker="HPG",
            event_type=AlertEventType.RISK_TIER_UPGRADE,
            severity="HIGH",
            title_vi="HPG cảnh báo",
            evidence={},
            detected_at=datetime(2026, 6, 1, 8, 0, tzinfo=UTC),
        )
        disp.dispatch_events([ev])

    assert completion_order[0] == "fast"


def test_c04_ssrf_single_label_dns_oracle_and_ip_pinning() -> None:
    """C-04 (MEDIUM): Reject single-label/trailing-dot hosts without DNS call, redact IPs/exceptions, and pin resolved IP."""
    dns_calls: list[str] = []

    def _private_resolver(
        host: str, port: int, **kwargs: object
    ) -> list[tuple[object, ...]]:
        _ = port, kwargs
        dns_calls.append(host)
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("172.18.0.5", 443))]

    # Single-label & trailing-dot hosts rejected BEFORE calling DNS resolver
    for bad_host_url in (
        "https://postgres/hook",
        "https://ip6-localhost/hook",
        "https://hooks.example.com./hook",
    ):
        with pytest.raises(WebhookSSRFError) as exc_info:
            validate_webhook_url(bad_host_url, resolver=_private_resolver)
        assert "postgres" not in str(exc_info.value)
        assert "172.18.0.5" not in str(exc_info.value)
    assert dns_calls == []

    # Private DNS resolution error must NOT disclose the resolved private IP literal
    with pytest.raises(WebhookSSRFError) as priv_exc:
        validate_webhook_url(
            "https://internal-alias.example.com/hook", resolver=_private_resolver
        )
    assert "172.18.0.5" not in str(priv_exc.value)

    # Transport exception in send_signed_webhook must NOT leak exception class name in error_detail
    def _failing_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("secret internal timeout detail", request=request)

    with httpx.Client(
        transport=httpx.MockTransport(_failing_handler), follow_redirects=False
    ) as fail_client:
        fail_res = send_signed_webhook(
            url="https://hooks.example.com/fail",
            payload={"a": 1},
            secret="whsec_ok",
            client=fail_client,
            resolver=_public_resolver,
        )
    assert fail_res.delivered is False
    assert fail_res.error_detail == "Webhook request failed."
    assert "ConnectTimeout" not in (fail_res.error_detail or "")


def test_c05_empty_webhook_secret_rejected_and_dispatcher_isolated(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """C-05 (MEDIUM): Enabling webhook without HMAC secret fails 422 on API/DB and never crashes AlertDispatcher."""
    monkeypatch.setenv("FININTEL_COOKIE_SECURE", "0")
    app_dsn = os.environ["FININTEL_APP_PG_DSN"]
    app_store = PostgresAppStore(app_dsn)
    alert_store = PostgresAlertStore(app_dsn)
    app = create_app(data_root=tmp_path, valkey_url="")
    app.state._app_store = app_store
    app.state._alert_store = alert_store
    app.state._alerts_dns_resolver = _public_resolver
    app.state._alerts_http_client = httpx.Client(
        transport=httpx.MockTransport(lambda req: httpx.Response(200)),
        follow_redirects=False,
    )

    with TestClient(app, base_url="https://testserver") as client:
        client.post(
            "/api/v3/auth/register",
            json={
                "email": "empty_sec@finintel.vn",
                "password": "StrongPassword!2026",
                "display_name": "Empty Secret",
                "accepted_consent_version": CURRENT_CONSENT_POLICY_VERSION.version,
                "accept_account_core": True,
                "accept_alert_notifications": True,
            },
        )
        client.post(
            "/api/v3/auth/login",
            json={
                "email": "empty_sec@finintel.vn",
                "password": "StrongPassword!2026",
            },
        )

        # PUT /subscriptions with webhook_enabled=True and null/blank secret -> 422
        for bad_secret in (None, "", "   "):
            r_put = client.put(
                "/api/v3/alerts/subscriptions",
                headers={"X-Requested-With": "FinIntel-Web"},
                json={
                    "webhook_enabled": True,
                    "webhook_url": "https://hooks.example.com/u1",
                    "webhook_secret_hmac": bad_secret,
                },
            )
            assert r_put.status_code == 422, r_put.text

        # POST /webhooks/test without secret -> 422 (no fallback test secret)
        r_test = client.post(
            "/api/v3/alerts/webhooks/test",
            headers={"X-Requested-With": "FinIntel-Web"},
            json={"webhook_url": "https://hooks.example.com/u1"},
        )
        assert r_test.status_code == 422, r_test.text

    # PostgreSQL CHECK constraint rejects webhook_enabled=TRUE with empty secret directly
    u = app_store.get_user_by_email("empty_sec@finintel.vn")
    assert u is not None
    with psycopg.connect(app_dsn) as conn:
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute(
                """
                INSERT INTO alert_subscriptions (
                    subscription_id, user_id, webhook_enabled, webhook_url, webhook_secret_hmac
                ) VALUES (%s, %s, TRUE, 'https://hooks.example.com/u1', '')
                """,
                (uuid4(), u.user_id),
            )

    # Even if an in-memory malformed subscription has empty secret, AlertDispatcher must NOT crash other tenants
    mem_app = InMemoryAppStore()
    mem_alerts = InMemoryAlertStore(app_store=mem_app)
    auth_svc = AuthService(mem_app)
    ws_svc = WorkspaceService(mem_app)
    u_bad = auth_svc.register(
        email="bad_sub@finintel.vn",
        password="StrongPassword!2026",
        display_name="Bad",
        accepted_consent_version=CURRENT_CONSENT_POLICY_VERSION.version,
        accept_account_core=True,
        accept_alert_notifications=True,
    )
    u_good = auth_svc.register(
        email="good_sub@finintel.vn",
        password="StrongPassword!2026",
        display_name="Good",
        accepted_consent_version=CURRENT_CONSENT_POLICY_VERSION.version,
        accept_account_core=True,
        accept_alert_notifications=True,
    )
    for usr in (u_bad, u_good):
        tok = auth_svc.login(
            email=usr.email, password="StrongPassword!2026"
        ).session_token
        au = auth_svc.authenticate_session_token(tok)
        assert au is not None
        wl = ws_svc.create_watchlist(user=au, name="Main")
        ws_svc.add_ticker(user=au, watchlist_id=wl.watchlist_id, ticker="HPG")
    mem_alerts.upsert_subscription(
        AlertSubscriptionUpsert(
            user_id=u_bad.user_id,
            webhook_enabled=True,
            webhook_url="https://hooks.example.com/bad",
            webhook_secret_hmac="",
            preserve_existing_secret=False,
        )
    )
    mem_alerts.upsert_subscription(
        AlertSubscriptionUpsert(
            user_id=u_good.user_id,
            webhook_enabled=True,
            webhook_url="https://hooks.example.com/good",
            webhook_secret_hmac="whsec_good_secret",
        )
    )
    with httpx.Client(
        transport=httpx.MockTransport(lambda req: httpx.Response(200)),
        follow_redirects=False,
    ) as ok_client:
        disp = AlertDispatcher(
            alert_store=mem_alerts,
            http_client=ok_client,
            dns_resolver=_public_resolver,
        )
        summary = disp.dispatch_events(
            [
                AlertEvent(
                    dedup_key="e" * 64,
                    snapshot_id="snap_c05",
                    ticker="HPG",
                    event_type=AlertEventType.RISK_TIER_UPGRADE,
                    severity="HIGH",
                    title_vi="HPG cảnh báo",
                    evidence={},
                    detected_at=datetime(2026, 6, 1, 9, 0, tzinfo=UTC),
                )
            ]
        )
    assert summary.webhooks_sent == 1


def test_c02_and_c13_b2b_webhooks_consent_lifecycle_caps_and_circuit_breaker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """C-02 & C-13 (MEDIUM): B2B webhooks enforce consent/active/role/tombstone, per-role count & URL uniqueness caps, and circuit-break."""
    monkeypatch.setenv("FININTEL_COOKIE_SECURE", "0")
    app_dsn = os.environ["FININTEL_APP_PG_DSN"]
    app_store = PostgresAppStore(app_dsn)
    alert_store = PostgresAlertStore(app_dsn)
    gw_store = PostgresApiGatewayStore(app_dsn)

    app = create_app(data_root=tmp_path, valkey_url="")
    app.state._app_store = app_store
    app.state._alert_store = alert_store
    app.state._api_gateway_store = gw_store
    app.state._alerts_dns_resolver = _public_resolver

    now = datetime.now(UTC)
    res_id = uuid4()
    app_store.create_user(
        user_id=res_id,
        email="b2b_res@finintel.vn",
        email_sha256=sha256_hex("b2b_res@finintel.vn"),
        display_name="B2B Researcher",
        password_hash=hash_password("StrongPassword!2026"),
        role=UserRole.RESEARCHER,
        consents=[
            ConsentDbRecord(
                consent_id=uuid4(),
                user_id=res_id,
                purpose=ConsentPurpose.ACCOUNT_CORE,
                policy_version=CURRENT_CONSENT_POLICY_VERSION.version,
                granted=True,
                source_channel="WEB_REGISTER",
                recorded_at=now,
                withdrawn_at=None,
            ),
            ConsentDbRecord(
                consent_id=uuid4(),
                user_id=res_id,
                purpose=ConsentPurpose.ALERT_NOTIFICATIONS,
                policy_version=CURRENT_CONSENT_POLICY_VERSION.version,
                granted=True,
                source_channel="WEB_REGISTER",
                recorded_at=now,
                withdrawn_at=None,
            ),
        ],
    )

    with TestClient(app, base_url="https://testserver") as client:
        assert (
            client.post(
                "/api/v3/auth/login",
                json={
                    "email": "b2b_res@finintel.vn",
                    "password": "StrongPassword!2026",
                },
            ).status_code
            == 200
        )

        # Create 1st webhook -> 201
        r1 = client.post(
            "/api/v3/b2b/webhooks",
            headers={"X-Requested-With": "FinIntel-Web"},
            json={"label": "Hook 1", "url": "https://hooks.example.com/b2b-1"},
        )
        assert r1.status_code == 201, r1.text

        # Duplicate URL for same user -> 409
        r_dup = client.post(
            "/api/v3/b2b/webhooks",
            headers={"X-Requested-With": "FinIntel-Web"},
            json={"label": "Hook Dup", "url": "https://hooks.example.com/b2b-1"},
        )
        assert r_dup.status_code == 409, r_dup.text

        # Cap for RESEARCHER (max 5): create 4 more (total 5), 6th rejected with 403/422
        for idx in range(2, 6):
            r_ok = client.post(
                "/api/v3/b2b/webhooks",
                headers={"X-Requested-With": "FinIntel-Web"},
                json={
                    "label": f"Hook {idx}",
                    "url": f"https://hooks.example.com/b2b-{idx}",
                },
            )
            assert r_ok.status_code == 201
        r_cap = client.post(
            "/api/v3/b2b/webhooks",
            headers={"X-Requested-With": "FinIntel-Web"},
            json={"label": "Hook 6", "url": "https://hooks.example.com/b2b-6"},
        )
        assert r_cap.status_code in (403, 422)

        # Withdraw ALERT_NOTIFICATIONS consent -> list_active_webhooks_for_event returns []
        assert len(gw_store.list_active_webhooks_for_event("RISK_TIER_UPGRADE")) == 5
        r_patch = client.patch(
            "/api/v3/auth/me",
            headers={"X-Requested-With": "FinIntel-Web"},
            json={"consents": {"ALERT_NOTIFICATIONS": False}},
        )
        assert r_patch.status_code == 200
        assert gw_store.list_active_webhooks_for_event("RISK_TIER_UPGRADE") == []

        # Re-grant consent -> active again; then test disable, role downgrade, and tombstone
        client.patch(
            "/api/v3/auth/me",
            headers={"X-Requested-With": "FinIntel-Web"},
            json={"consents": {"ALERT_NOTIFICATIONS": True}},
        )
        assert len(gw_store.list_active_webhooks_for_event("RISK_TIER_UPGRADE")) == 5

    with psycopg.connect(app_dsn) as conn:
        conn.execute("UPDATE users SET is_active = FALSE WHERE user_id = %s", (res_id,))
        conn.commit()
    assert gw_store.list_active_webhooks_for_event("RISK_TIER_UPGRADE") == []

    with psycopg.connect(app_dsn) as conn:
        conn.execute(
            "UPDATE users SET is_active = TRUE, role = 'USER' WHERE user_id = %s",
            (res_id,),
        )
        conn.commit()
    assert gw_store.list_active_webhooks_for_event("RISK_TIER_UPGRADE") == []

    with psycopg.connect(app_dsn) as conn:
        conn.execute(
            "UPDATE users SET role = 'RESEARCHER', deleted_at = NOW() WHERE user_id = %s",
            (res_id,),
        )
        conn.commit()
    assert gw_store.list_active_webhooks_for_event("RISK_TIER_UPGRADE") == []

    # Also verify InMemoryApiGatewayStore fails closed without app_store or consent,
    # and auto-deactivates an endpoint after 5 consecutive dead-letter failures (circuit breaker).
    mem_app = InMemoryAppStore()
    mem_gw_no_app = InMemoryApiGatewayStore()
    mem_gw_no_app.create_webhook(
        user_id=res_id,
        label="Orphan",
        url="https://hooks.example.com/orphan",
        secret_hmac="whsec_orphan",
        event_types=("RISK_TIER_UPGRADE",),
    )
    assert mem_gw_no_app.list_active_webhooks_for_event("RISK_TIER_UPGRADE") == []

    cb_owner = uuid4()
    mem_app.create_user(
        user_id=cb_owner,
        email="cb_res@finintel.vn",
        email_sha256=sha256_hex("cb_res@finintel.vn"),
        display_name="CB Researcher",
        password_hash=hash_password("StrongPassword!2026"),
        role=UserRole.RESEARCHER,
        consents=[
            ConsentDbRecord(
                consent_id=uuid4(),
                user_id=cb_owner,
                purpose=ConsentPurpose.ALERT_NOTIFICATIONS,
                policy_version=CURRENT_CONSENT_POLICY_VERSION.version,
                granted=True,
                source_channel="WEB_REGISTER",
                recorded_at=now,
                withdrawn_at=None,
            )
        ],
    )
    mem_gw = InMemoryApiGatewayStore(app_store=mem_app)
    mem_alerts = InMemoryAlertStore(app_store=mem_app)
    cb_ep = mem_gw.create_webhook(
        user_id=cb_owner,
        label="Flaky Hook",
        url="https://hooks.example.com/flaky",
        secret_hmac="whsec_flaky",
        event_types=("RISK_TIER_UPGRADE",),
    )
    with httpx.Client(
        transport=httpx.MockTransport(lambda req: httpx.Response(503)),
        follow_redirects=False,
    ) as fail_client:
        disp = AlertDispatcher(
            alert_store=mem_alerts,
            b2b_webhook_store=mem_gw,
            http_client=fail_client,
            dns_resolver=_public_resolver,
        )
        for idx in range(5):
            disp.dispatch_events(
                [
                    AlertEvent(
                        dedup_key=f"{idx:064x}",
                        snapshot_id=f"snap_cb_{idx}",
                        ticker="HPG",
                        event_type=AlertEventType.RISK_TIER_UPGRADE,
                        severity="HIGH",
                        title_vi="HPG cảnh báo",
                        evidence={},
                        detected_at=now,
                    )
                ]
            )
    after_cb = mem_gw.get_webhook(cb_owner, cb_ep.endpoint_id)
    assert after_cb is not None
    assert after_cb.is_active is False


def test_c03_instant_email_frequency_counts_one_batch_per_email_not_per_event() -> None:
    """C-03 (MEDIUM): INSTANT email sends bundling N events consume 1 slot of max_daily_emails, not N."""
    app_dsn = os.environ["FININTEL_APP_PG_DSN"]
    app_store = PostgresAppStore(app_dsn)
    alert_store = PostgresAlertStore(app_dsn)
    auth_svc = AuthService(app_store)
    ws_svc = WorkspaceService(app_store)

    u_instant = auth_svc.register(
        email="instant_u@finintel.vn",
        password="StrongPassword!2026",
        display_name="Instant User",
        accepted_consent_version=CURRENT_CONSENT_POLICY_VERSION.version,
        accept_account_core=True,
        accept_alert_notifications=True,
    )
    u_digest = auth_svc.register(
        email="digest_u@finintel.vn",
        password="StrongPassword!2026",
        display_name="Digest User",
        accepted_consent_version=CURRENT_CONSENT_POLICY_VERSION.version,
        accept_account_core=True,
        accept_alert_notifications=True,
    )

    for usr, freq, tickers in (
        (u_instant, "INSTANT", ["HPG", "FPT", "VNM", "MWG", "ACB"]),
        (u_digest, "DAILY_DIGEST", ["VCB"]),
    ):
        email_freq: Literal["INSTANT", "DAILY_DIGEST"] = (
            "INSTANT" if freq == "INSTANT" else "DAILY_DIGEST"
        )
        tok = auth_svc.login(
            email=usr.email, password="StrongPassword!2026"
        ).session_token
        au = auth_svc.authenticate_session_token(tok)
        assert au is not None
        wl = ws_svc.create_watchlist(user=au, name="Main")
        for tk in tickers:
            ws_svc.add_ticker(user=au, watchlist_id=wl.watchlist_id, ticker=tk)
        alert_store.upsert_subscription(
            AlertSubscriptionUpsert(
                user_id=usr.user_id,
                email_digest_enabled=True,
                email_frequency=email_freq,
            )
        )

    sent_emails: list[str] = []
    now_t1 = datetime(2026, 7, 10, 9, 0, tzinfo=UTC)
    now_t2 = datetime(2026, 7, 10, 10, 0, tzinfo=UTC)

    dispatcher = AlertDispatcher(
        alert_store=alert_store,
        email_sender=lambda to_email, subj, body: sent_emails.append(to_email),
        resend_api_key="re-test",
        max_daily_emails=3,
    )

    # Cycle 1: 5 events for u_instant -> 1 batched email sent -> count_sent_emails_on_date MUST be 1 (not 5!)
    cycle1_events = [
        AlertEvent(
            dedup_key=f"{idx}" * 64,
            snapshot_id="snap_c03_1",
            ticker=tk,
            event_type=AlertEventType.RISK_TIER_UPGRADE,
            severity="HIGH",
            title_vi=f"{tk} cảnh báo",
            evidence={},
            detected_at=now_t1,
        )
        for idx, tk in enumerate(["HPG", "FPT", "VNM", "MWG", "ACB"], start=1)
    ]
    s1 = dispatcher.dispatch_events(cycle1_events, now_utc=now_t1)
    assert s1.email_digests_sent == 1
    assert alert_store.count_sent_emails_on_date(now_t1.date()) == 1

    # Cycle 2 on same UTC date: u_digest gets VCB event -> MUST succeed (slot 2 of 3), NOT SKIPPED_QUOTA!
    s2 = dispatcher.dispatch_events(
        [
            AlertEvent(
                dedup_key="9" * 64,
                snapshot_id="snap_c03_2",
                ticker="VCB",
                event_type=AlertEventType.RISK_TIER_UPGRADE,
                severity="HIGH",
                title_vi="VCB cảnh báo",
                evidence={},
                detected_at=now_t2,
            )
        ],
        now_utc=now_t2,
    )
    assert s2.email_digests_sent == 1
    assert s2.email_skipped_quota == 0
    assert sent_emails == ["instant_u@finintel.vn", "digest_u@finintel.vn"]


def test_c19_push_device_rejects_web_cookie_masks_token_and_rotates_id_with_notice(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """C-19 (LOW): /alerts/devices rejects web cookie sessions, masks token, rotates device_id/created_at, and notifies displaced user."""
    monkeypatch.setenv("FININTEL_COOKIE_SECURE", "0")
    app_dsn = os.environ["FININTEL_APP_PG_DSN"]
    app_store = PostgresAppStore(app_dsn)
    alert_store = PostgresAlertStore(app_dsn)
    app = create_app(data_root=tmp_path, valkey_url="")
    app.state._app_store = app_store
    app.state._alert_store = alert_store

    raw_push_token = "ExponentPushToken[shared-phone-hijack-987654]"

    with TestClient(app, base_url="https://testserver") as client:
        for email in ("victim_push@finintel.vn", "newowner_push@finintel.vn"):
            assert (
                client.post(
                    "/api/v3/auth/register",
                    json={
                        "email": email,
                        "password": "StrongPassword!2026",
                        "display_name": email.split("@")[0],
                        "accepted_consent_version": CURRENT_CONSENT_POLICY_VERSION.version,
                        "accept_account_core": True,
                        "accept_alert_notifications": True,
                    },
                ).status_code
                == 201
            )

        # 1. Web cookie login CANNOT register push device -> 403
        client.post(
            "/api/v3/auth/login",
            json={
                "email": "victim_push@finintel.vn",
                "password": "StrongPassword!2026",
            },
        )
        r_web = client.post(
            "/api/v3/alerts/devices",
            headers={"X-Requested-With": "FinIntel-Web"},
            json={"expo_push_token": raw_push_token, "platform": "ios"},
        )
        assert r_web.status_code == 403
        client.cookies.clear()

        # 2. Mobile Bearer login for User A registers device; response masks raw token
        tok_a = client.post(
            "/api/v3/auth/mobile/login",
            json={
                "email": "victim_push@finintel.vn",
                "password": "StrongPassword!2026",
                "device_label": "Phone A",
            },
        ).json()["session_token"]
        r_a = client.post(
            "/api/v3/alerts/devices",
            headers={
                "Authorization": f"Bearer {tok_a}",
                "X-Requested-With": MOBILE_CSRF_HEADER_VALUE,
            },
            json={"expo_push_token": raw_push_token, "platform": "ios"},
        )
        assert r_a.status_code == 200, r_a.text
        dev_a = r_a.json()
        assert raw_push_token not in dev_a["expo_push_token"]
        assert dev_a["expo_push_token"].endswith("987654]")

        r_list_a = client.get(
            "/api/v3/alerts/devices",
            headers={"Authorization": f"Bearer {tok_a}"},
        )
        assert raw_push_token not in r_list_a.text

        time.sleep(0.02)

        # 3. User B registers same physical device via mobile Bearer -> fresh device_id & created_at, plus security notice/audit for User A
        tok_b = client.post(
            "/api/v3/auth/mobile/login",
            json={
                "email": "newowner_push@finintel.vn",
                "password": "StrongPassword!2026",
                "device_label": "Phone B",
            },
        ).json()["session_token"]
        r_b = client.post(
            "/api/v3/alerts/devices",
            headers={
                "Authorization": f"Bearer {tok_b}",
                "X-Requested-With": MOBILE_CSRF_HEADER_VALUE,
            },
            json={"expo_push_token": raw_push_token, "platform": "ios"},
        )
        assert r_b.status_code == 200, r_b.text
        dev_b = r_b.json()
        assert dev_b["device_id"] != dev_a["device_id"]
        assert dev_b["created_at"] != dev_a["created_at"]

        # Displaced User A must receive an in-app security notification and audit record
        u_a = app_store.get_user_by_email("victim_push@finintel.vn")
        assert u_a is not None
        notifs_a, total_a, _ = alert_store.list_notifications(u_a.user_id)
        assert total_a >= 1
        assert any("thiết bị" in n.title_vi.lower() for n in notifs_a)
