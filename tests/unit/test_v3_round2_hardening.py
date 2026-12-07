"""Regression unit tests for Stage E Round #2 backend hardening fixes."""

from __future__ import annotations

import logging
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any, cast
from uuid import UUID, uuid4

import duckdb
import pytest

from finintel.alerts._expo_push import (
    ExpoPushAdapter,
    dispatch_expo_push_for_subscriber,
)
from finintel.alerts._store import (
    AlertSubscriptionRecord,
    InMemoryAlertStore,
    MatchedSubscriber,
    PushDeviceRecord,
)
from finintel.alerts.detector import AlertEvent, AlertEventType
from finintel.auth._mobile_sessions import (
    mobile_login,
    resolve_session_with_grace,
)
from finintel.auth._store import InMemoryAppStore, UserRecord
from finintel.auth.dependencies import AuthenticatedUser, UserRole
from finintel.auth.email import InMemoryEmailOutbox
from finintel.auth.passwords import sha256_hex
from finintel.auth.service import AuthService
from finintel.domain.compliance import CURRENT_CONSENT_POLICY_VERSION, ConsentPurpose
from finintel.ops.qa_service import InMemoryOpsQaStore, OpsQaService
from finintel.quota.guard import ValkeyBackedQuotaStore
from finintel.storage.ducklake_store import (
    SNAPSHOT_AUDIT_TABLE,
    PostgresActiveSnapshotPointer,
)


def test_mobile_grace_window_rejects_negative_clock_skew_and_uses_real_role(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Important #3: negative delta_seconds revokes session, emits real actor_role, and invokes on_sessions_revoked."""
    pytest.importorskip("argon2")

    app_store = InMemoryAppStore()
    revoked_calls: list[tuple[UUID, list[UUID] | None]] = []
    svc = AuthService(
        app_store,
        email_sender=InMemoryEmailOutbox(),
        on_sessions_revoked=lambda uid, sids: revoked_calls.append(
            (uid, list(sids) if sids is not None else None)
        ),
    )
    profile = svc.register(
        email="researcher-skew@finintel.vn",
        password="MobileAuthPass!2026",
        accepted_consent_version=CURRENT_CONSENT_POLICY_VERSION.version,
        accept_account_core=True,
    )
    app_store._users[profile.user_id] = UserRecord(
        **{**app_store._users[profile.user_id].__dict__, "role": UserRole.RESEARCHER}
    )

    login_res = mobile_login(
        app_store,
        svc,
        email="researcher-skew@finintel.vn",
        password="MobileAuthPass!2026",
        device_label="Pixel 9",
        client_ip="127.0.0.1",
        user_agent="FinIntel-Mobile/1.0",
    )
    t1 = login_res.session_token
    ref_res = svc.refresh_mobile_session(raw_token=t1, client_ip="127.0.0.1")
    t2 = ref_res.session_token
    sess2 = app_store.get_session_by_token_hash(sha256_hex(t2))
    assert sess2 is not None and sess2.rotated_at is not None

    # Negative clock skew: now = rotated_at - 5s -> must NOT satisfy grace window!
    skew_now = sess2.rotated_at - timedelta(seconds=5)
    assert (
        resolve_session_with_grace(
            app_store,
            t1,
            now=skew_now,
            on_sessions_revoked=svc._on_sessions_revoked,
        )
        is None
    )

    sess_after = app_store.get_session_by_token_hash(sha256_hex(t2))
    assert sess_after is not None and sess_after.revoked_at is not None
    assert resolve_session_with_grace(app_store, t2, now=skew_now) is None
    assert revoked_calls == [(profile.user_id, [sess2.session_id])]

    audits = [
        ev
        for ev in app_store._audit_logs
        if ev.action == "AUTH_MOBILE_TOKEN_REUSE_REVOKED"
    ]
    assert len(audits) == 1
    assert audits[0].actor_role == "RESEARCHER"


def test_mobile_post_grace_reuse_deactivates_push_devices_end_to_end(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Important #3: post-grace stale token reuse via AuthService immediately deactivates bound push devices."""
    pytest.importorskip("fastapi")
    pytest.importorskip("argon2")
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from finintel.alerts.router import mount_alerts_router
    from finintel.auth.router import mount_identity_workspace_routers

    api = FastAPI()
    app_store = InMemoryAppStore()
    alert_store = InMemoryAlertStore(app_store=app_store)
    api.state._alert_store = alert_store
    mount_identity_workspace_routers(
        api,
        valkey_url="",
        app_store=app_store,
        email_sender=InMemoryEmailOutbox(),
    )
    mount_alerts_router(api)

    with TestClient(api, base_url="https://testserver") as client:
        r_reg = client.post(
            "/api/v3/auth/register",
            json={
                "email": "push-theft@finintel.vn",
                "password": "MobileAuthPass!2026",
                "accepted_consent_version": CURRENT_CONSENT_POLICY_VERSION.version,
                "accept_account_core": True,
                "accept_alert_notifications": True,
            },
        )
        assert r_reg.status_code == 201
        uid = UUID(r_reg.json()["user_id"])
        app_store._users[uid] = UserRecord(
            **{**app_store._users[uid].__dict__, "role": UserRole.INTERNAL_OPS}
        )

        r_login = client.post(
            "/api/v3/auth/mobile/login",
            json={
                "email": "push-theft@finintel.vn",
                "password": "MobileAuthPass!2026",
                "device_label": "iPhone 16",
            },
        )
        assert r_login.status_code == 200
        t1 = r_login.json()["session_token"]
        sess = app_store.get_session_by_token_hash(sha256_hex(t1))
        assert sess is not None

        r_push = client.post(
            "/api/v3/alerts/devices",
            headers={
                "Authorization": f"Bearer {t1}",
                "X-Requested-With": "FinIntel-Mobile",
            },
            json={
                "expo_push_token": "ExponentPushToken[theft-device-001]",
                "platform": "ios",
                "device_label": "iPhone 16",
            },
        )
        assert r_push.status_code == 200

        r_ref = client.post(
            "/api/v3/auth/mobile/refresh",
            headers={"Authorization": f"Bearer {t1}"},
        )
        assert r_ref.status_code == 200
        t2 = r_ref.json()["session_token"]

        # Age rotated_at past 60s grace window
        from finintel.auth._store import SessionRecord

        curr_sess = app_store.get_session_by_token_hash(sha256_hex(t2))
        assert curr_sess is not None
        app_store._sessions[curr_sess.session_id] = SessionRecord(
            **{
                **curr_sess.__dict__,
                "rotated_at": datetime.now(UTC) - timedelta(seconds=90),
            }
        )

        # Replay stale T1 -> 401 and cascade-deactivate bound Expo push device
        r_reuse = client.post(
            "/api/v3/auth/mobile/refresh",
            headers={"Authorization": f"Bearer {t1}"},
        )
        assert r_reuse.status_code == 401
        devices = alert_store.list_push_devices(uid, active_only=False)
        assert len(devices) == 1
        assert devices[0].is_active is False

        audits = [
            ev
            for ev in app_store._audit_logs
            if ev.action == "AUTH_MOBILE_TOKEN_REUSE_REVOKED"
        ]
        assert len(audits) == 1
        assert audits[0].actor_role == "INTERNAL_OPS"


def test_inmemory_ops_qa_store_erase_for_user_and_mount_hook() -> None:
    """Important #5: InMemoryOpsQaStore.erase_for_user nulls actor references & mount_ops_routers hooks erasure."""
    pytest.importorskip("fastapi")
    from fastapi import FastAPI

    from finintel.auth.pdpl_export import invoke_user_erased_callbacks
    from finintel.ops.router import mount_ops_routers

    api = FastAPI()
    qa_store = InMemoryOpsQaStore()
    api.state._ops_qa_store = qa_store
    mount_ops_routers(api)

    target_uid = uuid4()
    other_uid = uuid4()
    actor = AuthenticatedUser(
        user_id=target_uid,
        email="ops1@finintel.vn",
        role=UserRole.INTERNAL_OPS,
        consents=frozenset({ConsentPurpose.ACCOUNT_CORE}),
    )
    other_actor = AuthenticatedUser(
        user_id=other_uid,
        email="ops2@finintel.vn",
        role=UserRole.INTERNAL_OPS,
        consents=frozenset({ConsentPurpose.ACCOUNT_CORE}),
    )

    qa_svc = OpsQaService(qa_store)
    t_target = qa_store.upsert_quarantine_ticket(
        {
            "issuer_id": "ISS_HPG",
            "ticker": "HPG",
            "filing_id": "FIL_1",
            "statement_scope": "CONSOLIDATED",
            "period_type": "QUARTER",
            "period_end_date": date(2025, 12, 31),
            "taxonomy_version": "VAS_TT200_2014",
            "rule_code": "RF_01",
        }
    )
    t_other = qa_store.upsert_quarantine_ticket(
        {
            "issuer_id": "ISS_VCB",
            "ticker": "VCB",
            "filing_id": "FIL_2",
            "statement_scope": "CONSOLIDATED",
            "period_type": "QUARTER",
            "period_end_date": date(2025, 12, 31),
            "taxonomy_version": "VAS_TT200_2014",
            "rule_code": "RF_02",
        }
    )
    qa_svc.assign_ticket(
        ticket_id=t_target.ticket_id,
        actor=actor,
        assigned_to_user_id=target_uid,
        root_cause_note="Investigating",
    )
    qa_svc.submit_revision(
        ticket_id=t_target.ticket_id,
        actor=actor,
        source_url="https://example.com/filing.pdf",
        raw_file_sha256=None,
        reason="Amended PDF uploaded",
    )
    qa_svc.decide_ticket(
        ticket_id=t_target.ticket_id,
        actor=actor,
        decision="APPROVE_REINGEST",
        note="Looks good",
    )
    qa_svc.assign_ticket(
        ticket_id=t_other.ticket_id,
        actor=other_actor,
        assigned_to_user_id=other_uid,
        root_cause_note="Other ops",
    )

    ev_target = qa_store.insert_lifecycle_event(
        issuer_id="ISS_HPG",
        ticker="HPG",
        exchange="HOSE",
        event_type="METADATA_SYNC",
        effective_date=date(2026, 1, 15),
        fy_end_month=12,
        previous_exchange=None,
        source_url="https://example.com/lc",
        notes="target user",
        status="QUEUED_FOR_SYNC",
        recorded_by_user_id=target_uid,
    )
    ev_other = qa_store.insert_lifecycle_event(
        issuer_id="ISS_VCB",
        ticker="VCB",
        exchange="HOSE",
        event_type="METADATA_SYNC",
        effective_date=date(2026, 1, 15),
        fy_end_month=12,
        previous_exchange=None,
        source_url="https://example.com/lc2",
        notes="other user",
        status="QUEUED_FOR_SYNC",
        recorded_by_user_id=other_uid,
    )

    invoke_user_erased_callbacks(api.state, target_uid)

    erased_ticket = qa_store.get_ticket(t_target.ticket_id)
    assert erased_ticket is not None
    assert erased_ticket.assigned_to_user_id is None
    assert erased_ticket.resolved_by_user_id is None
    assert [r.submitted_by_user_id for r in erased_ticket.revisions] == [None, None]

    untouched_ticket = qa_store.get_ticket(t_other.ticket_id)
    assert untouched_ticket is not None
    assert untouched_ticket.assigned_to_user_id == other_uid

    events_by_id = {e.event_id: e for e in qa_store.list_lifecycle_events()}
    assert events_by_id[ev_target.event_id].recorded_by_user_id is None
    assert events_by_id[ev_other.event_id].recorded_by_user_id == other_uid


def test_standalone_auth_export_limiter_forwards_valkey_url(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Important #7: standalone /me/export fallback constructs AuthRateLimiter with resolved Valkey URL."""
    pytest.importorskip("fastapi")
    pytest.importorskip("argon2")
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from finintel.auth.router import create_auth_router

    monkeypatch.setenv("FININTEL_VALKEY_URL", "redis://valkey-prod.internal:6379/2")
    app_store = InMemoryAppStore()
    svc = AuthService(app_store, email_sender=InMemoryEmailOutbox())
    profile = svc.register(
        email="export-valkey@finintel.vn",
        password="MobileAuthPass!2026",
        accepted_consent_version=CURRENT_CONSENT_POLICY_VERSION.version,
        accept_account_core=True,
    )
    login = svc.mobile_login(
        email="export-valkey@finintel.vn",
        password="MobileAuthPass!2026",
        device_label="Phone",
    )

    app = FastAPI()
    app.state._app_store = app_store
    app.state._auth_service = svc
    app.include_router(create_auth_router(get_auth_service=lambda: svc))

    with TestClient(app, base_url="https://testserver") as client:
        res = client.get(
            "/api/v3/auth/me/export",
            headers={"Authorization": f"Bearer {login.session_token}"},
        )
        assert res.status_code == 200
        assert res.json()["profile"]["user_id"] == str(profile.user_id)
        limiter = getattr(app.state, "_export_rate_limiter", None)
        assert limiter is not None
        assert limiter._valkey_url == "redis://valkey-prod.internal:6379/2"


def test_list_ducklake_snapshots_caps_at_active_postgres_pointer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Important #8: list_ducklake_snapshots excludes unpromoted snapshots ahead of public.finintel_active_snapshot."""
    import finintel.alerts._vps_snapshot_loader as loader_mod

    con = duckdb.connect(":memory:")
    try:
        con.execute("ATTACH ':memory:' AS finintel")
        con.execute(
            f"""
            CREATE TABLE finintel.{SNAPSHOT_AUDIT_TABLE} (
                snapshot_id VARCHAR,
                ducklake_version BIGINT,
                tables_json VARCHAR
            )
            """
        )
        con.execute(
            f"""
            INSERT INTO finintel.{SNAPSHOT_AUDIT_TABLE} VALUES
                ('snap_1', 1, '["issuers.parquet"]'),
                ('snap_2', 2, '["issuers.parquet"]'),
                ('snap_3_staged', 3, '["issuers.parquet"]')
            """
        )

        # Mock ducklake_snapshots('finintel') table function via monkeypatched query wrapper?
        # Easier: verify SQL via a tiny DuckDB connection proxy that intercepts ducklake_snapshots('finintel').
        class _ConProxy:
            def __init__(self, inner: duckdb.DuckDBPyConnection) -> None:
                self._inner = inner

            def execute(self, sql: str, *args: Any, **kwargs: Any) -> Any:
                if "ducklake_snapshots(" in sql:
                    return self._inner.execute(
                        "SELECT * FROM (VALUES (1), (2), (3)) AS t(snapshot_id)"
                    )
                return self._inner.execute(sql, *args, **kwargs)

        monkeypatch.setattr(
            loader_mod,
            "read_postgres_active_snapshot",
            lambda **_kw: PostgresActiveSnapshotPointer(
                snapshot_id="snap_2",
                ducklake_version=2,
                run_id="run_2",
                published_at="2026-01-02T00:00:00+00:00",
            ),
        )
        monkeypatch.setenv("FININTEL_DUCKLAKE_PG_DSN", "postgresql://unused/db")

        snaps = loader_mod.list_ducklake_snapshots(
            cast(duckdb.DuckDBPyConnection, _ConProxy(con)),
            catalog_alias="finintel",
        )
        assert [s.snapshot_id for s in snaps] == ["snap_1", "snap_2"]
    finally:
        con.close()


def test_vps_runner_auto_backend_falls_back_to_parquet_when_dsn_unset(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Important #8: vps_runner main() resolves backend='auto' to 'parquet' when ducklake_pg_dsn is unset."""
    import finintel.alerts.vps_runner as runner_mod
    from finintel.config import FinIntelRuntimeConfig

    captured: dict[str, object] = {}

    def _fake_run_once(**kwargs: Any) -> runner_mod.RunnerCycleResult:
        captured.update(kwargs)
        return runner_mod.RunnerCycleResult(status="NO_NEW_SNAPSHOT")

    monkeypatch.setenv("FININTEL_APP_PG_DSN", "postgresql://app/db")
    monkeypatch.delenv("FININTEL_DUCKLAKE_PG_DSN", raising=False)
    monkeypatch.setattr(
        runner_mod,
        "resolve_runtime_config",
        lambda: FinIntelRuntimeConfig(
            project_root=tmp_path,
            config_dir=tmp_path / "config",
            data_root=tmp_path / "data",
            settings_path=None,
            backend="auto",
            catalog_driver="postgres",
            postgres_dsn_env="FININTEL_DUCKLAKE_PG_DSN",
            postgres_dsn_configured=False,
            lakehouse_data_path=tmp_path / "data" / "lakehouse" / "data",
            catalog_alias="finintel",
        ),
    )
    monkeypatch.setattr(runner_mod, "run_once", _fake_run_once)

    rc = runner_mod.main(["--once"])
    assert rc == 0
    assert captured["storage_backend"] == "parquet"
    assert captured["ducklake_pg_dsn"] is None


def test_expo_push_redacts_tokens_before_persisting_last_error() -> None:
    """Minor #9: ExpoPushToken[...] and ExponentPushToken[...] are redacted before last_error[:200]."""
    app_store = InMemoryAppStore()
    alert_store = InMemoryAlertStore(app_store=app_store)
    uid = uuid4()
    did = uuid4()
    now = datetime.now(UTC)

    sub = MatchedSubscriber(
        user_id=uid,
        email="push-redact@finintel.vn",
        has_alert_consent=True,
        subscription=AlertSubscriptionRecord(
            subscription_id=uuid4(),
            user_id=uid,
            watchlist_id=None,
            event_types=(AlertEventType.NEW_FILING_PUBLISHED,),
            in_app_enabled=True,
            email_digest_enabled=False,
            email_frequency="DAILY_DIGEST",
            telegram_enabled=False,
            telegram_chat_id=None,
            webhook_enabled=False,
            webhook_url=None,
            webhook_secret_hmac=None,
            merton_dtd_threshold=1.5,
            is_active=True,
            created_at=now,
            updated_at=now,
            push_enabled=True,
        ),
        watched_tickers=frozenset({"HPG"}),
        push_devices=(
            PushDeviceRecord(
                device_id=did,
                user_id=uid,
                session_id=None,
                expo_push_token="ExponentPushToken[secret-device-token-xyz]",
                platform="ios",
                device_label="iPhone",
                is_active=True,
                created_at=now,
                updated_at=now,
            ),
        ),
    )
    ev = AlertEvent(
        dedup_key="HPG:FIL_NEW",
        snapshot_id="snap_2",
        ticker="HPG",
        event_type=AlertEventType.NEW_FILING_PUBLISHED,
        severity="HIGH",
        title_vi="HPG công bố BCTC mới",
        evidence={"period_end_date": "2025-12-31"},
        detected_at=now,
    )
    adapter = ExpoPushAdapter(
        sender=lambda _msgs: {
            "data": [
                {
                    "status": "error",
                    "message": (
                        "ExponentPushToken[secret-device-token-xyz] and "
                        "ExpoPushToken[another-secret-999] are invalid"
                    ),
                    "details": {"error": "DeviceNotRegistered"},
                }
            ]
        }
    )

    sent = dispatch_expo_push_for_subscriber(
        alert_store,
        adapter,
        sub=sub,
        items=[(ev, uuid4())],
        now_utc=now,
    )
    assert sent == 0
    deliveries = list(alert_store._deliveries.values())
    assert len(deliveries) == 1
    last_error = deliveries[0].last_error or ""
    assert "secret-device-token-xyz" not in last_error
    assert "another-secret-999" not in last_error
    assert "[REDACTED] and [REDACTED] are invalid" == last_error


def test_valkey_backed_quota_store_logs_warning_on_backend_errors(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Minor #16: list_usage_for_user and erase_for_user emit warning logs instead of bare except-pass."""

    class _BrokenRedis:
        def scan_iter(self, **_kw: Any) -> list[str]:
            raise RuntimeError("valkey down")

    def _broken_pg() -> Any:
        raise RuntimeError("pg down")

    store = ValkeyBackedQuotaStore(
        valkey_url="redis://127.0.0.1:6379/0", pg_dsn="postgresql://x/y"
    )
    store._redis_client = _BrokenRedis()
    setattr(store, "_connect_pg", _broken_pg)

    uid = uuid4()
    with caplog.at_level(logging.WARNING, logger="finintel.quota.guard"):
        rows = store.list_usage_for_user(uid)
        store.erase_for_user(uid)

    assert rows == []
    messages = [rec.message for rec in caplog.records]
    assert "quota_pg_usage_list_failed" in messages
    assert "quota_valkey_usage_list_failed" in messages
    assert "quota_valkey_erase_failed" in messages
    assert "quota_pg_erase_failed" in messages
