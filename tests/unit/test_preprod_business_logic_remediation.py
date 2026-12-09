"""Regression tests for pre-production business-logic & PDPL remediation (P0-1..P0-4, P1-1..P1-3)."""

from __future__ import annotations

from datetime import UTC, date, datetime
from uuid import uuid4

import pytest

from finintel.alerts._store import AlertSubscriptionUpsert, InMemoryAlertStore
from finintel.alerts.detector import AlertEvent, AlertEventType
from finintel.alerts.dispatcher import AlertDispatcher
from finintel.auth._store import ConsentDbRecord, InMemoryAppStore
from finintel.auth.dependencies import AuthenticatedUser, UserRole
from finintel.auth.passwords import (
    has_usable_password,
    make_unusable_oauth_password_hash,
    sha256_hex,
    verify_password,
)
from finintel.auth.rate_limit import AuthRateLimiter
from finintel.auth.service import AuthError, AuthService
from finintel.domain.compliance import CURRENT_CONSENT_POLICY_VERSION, ConsentPurpose
from finintel.hitl._store import InMemoryHitlStore
from finintel.hitl.schemas import HitlFeedbackRequest
from finintel.hitl.service import HitlService
from finintel.ops.qa_service import InMemoryOpsQaStore, OpsQaError, OpsQaService
from finintel.private_credit._store import InMemoryPrivateCreditStore
from finintel.private_credit.router import _to_preview_response
from finintel.private_credit.schemas import (
    PrivateClassicalScores,
    PrivateDupontBreakdown,
    PrivateMlAccountingOnlyResult,
    PrivateScoreResponse,
    PrivateStressResult,
)
from finintel.workspace.service import WorkspaceService


def _make_oauth_user(
    store: InMemoryAppStore, email: str = "oauth.user@gmail.com"
) -> AuthenticatedUser:
    uid = uuid4()
    now = datetime.now(UTC)
    store.create_user(
        user_id=uid,
        email=email,
        email_sha256=sha256_hex(email),
        display_name="Google Analyst",
        password_hash=make_unusable_oauth_password_hash(),
        role=UserRole.USER,
        consents=[
            ConsentDbRecord(
                consent_id=uuid4(),
                user_id=uid,
                purpose=ConsentPurpose.ACCOUNT_CORE,
                policy_version=CURRENT_CONSENT_POLICY_VERSION.version,
                granted=True,
                source_channel="google_oauth_web",
                recorded_at=now,
                withdrawn_at=None,
            )
        ],
    )
    store.mark_email_verified(user_id=uid, verified_at=now)
    return AuthenticatedUser(
        user_id=uid,
        email=email,
        role=UserRole.USER,
        consents=frozenset({ConsentPurpose.ACCOUNT_CORE}),
        display_name="Google Analyst",
    )


def test_p0_1_google_oauth_user_has_password_false_can_set_password_and_delete_by_email() -> (
    None
):
    """P0-1: OAuth-only users have has_password=False, can set password without current, or delete via email."""
    store = InMemoryAppStore()
    auth_svc = AuthService(store, rate_limiter=AuthRateLimiter(valkey_url=""))
    oauth_user = _make_oauth_user(store, "oauth.del@gmail.com")

    profile = auth_svc.get_profile(oauth_user)
    assert profile.has_password is False
    db_rec = store.get_user_by_id(oauth_user.user_id)
    assert db_rec is not None
    assert not has_usable_password(db_rec.password_hash)
    assert not verify_password(db_rec.password_hash, "AnythingAtAll!123")

    # Wrong confirm_email is denied
    with pytest.raises(AuthError) as bad_del:
        auth_svc.delete_account(user=oauth_user, confirm_email="wrong@gmail.com")
    assert bad_del.value.status_code == 401

    # Matching confirm_email completes PDPL erasure cleanly
    receipt = auth_svc.delete_account(
        user=oauth_user, confirm_email="OAUTH.DEL@gmail.com"
    )
    assert receipt.status == "COMPLETED"
    assert store.get_user_by_id(oauth_user.user_id) is None

    # Another OAuth user sets a local password without needing a current_password
    oauth_user2 = _make_oauth_user(store, "oauth.setpw@gmail.com")
    auth_svc.change_password(
        user=oauth_user2,
        current_password="",
        new_password="BrandNewLocalPass!2026",
    )
    profile2 = auth_svc.get_profile(oauth_user2)
    assert profile2.has_password is True
    # Once local password is set, delete_account requires that password
    with pytest.raises(AuthError) as need_pw:
        auth_svc.delete_account(user=oauth_user2, confirm_email="oauth.setpw@gmail.com")
    assert need_pw.value.status_code == 401
    receipt2 = auth_svc.delete_account(
        user=oauth_user2,
        current_password="BrandNewLocalPass!2026",
    )
    assert receipt2.status == "COMPLETED"


def test_p0_2_and_p1_2_alerts_block_unverified_email_and_preserve_dedup_on_no_consent() -> (
    None
):
    """P0-2 & P1-2: Unverified email gets zero outbound emails; SKIPPED_NO_CONSENT never burns dedup_key."""
    app_store = InMemoryAppStore()
    auth_svc = AuthService(app_store, rate_limiter=AuthRateLimiter(valkey_url=""))
    ws_svc = WorkspaceService(app_store)
    alert_store = InMemoryAlertStore(app_store=app_store)

    u = auth_svc.register(
        email="unverified@example.com",
        password="StrongPassword!2026",
        display_name="Unverified",
        accepted_consent_version=CURRENT_CONSENT_POLICY_VERSION.version,
        accept_account_core=True,
        accept_alert_notifications=False,
    )
    login = auth_svc.login(
        email="unverified@example.com", password="StrongPassword!2026"
    )
    actor = auth_svc.authenticate_session_token(login.session_token)
    assert actor is not None
    wl = ws_svc.create_watchlist(user=actor, name="Chính")
    ws_svc.add_ticker(user=actor, watchlist_id=wl.watchlist_id, ticker="FPT")
    alert_store.upsert_subscription(
        AlertSubscriptionUpsert(
            user_id=u.user_id,
            event_types=(AlertEventType.RISK_TIER_UPGRADE,),
            in_app_enabled=True,
            email_digest_enabled=True,
        )
    )

    ev = AlertEvent(
        dedup_key="f" * 64,
        snapshot_id="snap_p02",
        ticker="FPT",
        event_type=AlertEventType.RISK_TIER_UPGRADE,
        severity="HIGH",
        title_vi="FPT: Nhóm cảnh báo rủi ro thay đổi",
        evidence={"company_url": "/companies/FPT"},
        detected_at=datetime(2026, 12, 9, 10, 0, tzinfo=UTC),
    )
    sent_emails: list[str] = []
    dispatcher = AlertDispatcher(
        alert_store=alert_store,
        email_sender=lambda to, _s, _b: sent_emails.append(to),
    )

    # 1. No consent -> skipped without burning IN_APP dedup_key
    s1 = dispatcher.dispatch_events([ev])
    assert s1.skipped_no_consent == 1
    assert s1.in_app_created == 0
    assert sent_emails == []

    # 2. User grants ALERT_NOTIFICATIONS consent, but email is STILL unverified -> IN_APP created, EMAIL blocked!
    auth_svc.update_profile(
        user=actor,
        consents={ConsentPurpose.ALERT_NOTIFICATIONS: True},
    )
    s2 = dispatcher.dispatch_events([ev])
    assert s2.in_app_created == 1
    assert s2.email_digests_sent == 0
    assert sent_emails == []

    # 3. After email verification, next event delivers email cleanly
    app_store.mark_email_verified(user_id=u.user_id, verified_at=datetime.now(UTC))
    ev2 = AlertEvent(
        dedup_key="e" * 64,
        snapshot_id="snap_p02b",
        ticker="FPT",
        event_type=AlertEventType.RISK_TIER_UPGRADE,
        severity="HIGH",
        title_vi="FPT: Nhóm cảnh báo rủi ro thay đổi lần 2",
        evidence={"company_url": "/companies/FPT"},
        detected_at=datetime(2026, 12, 9, 11, 0, tzinfo=UTC),
    )
    s3 = dispatcher.dispatch_events([ev2])
    assert s3.email_digests_sent == 1
    assert sent_emails == ["unverified@example.com"]


def test_p0_3_hitl_rejects_private_tax_codes_and_protects_ops_verdict() -> None:
    """P0-3: Global HITL blocks SME tax codes / PRIVATE and prevents USER overwriting INTERNAL_OPS."""
    app_store = InMemoryAppStore()
    hitl_store = InMemoryHitlStore()
    hitl_svc = HitlService(hitl_store, audit_store=app_store)

    ops_id = uuid4()
    user_id = uuid4()
    now = datetime.now(UTC)
    for uid, email, role in (
        (ops_id, "ops@finintel.vn", UserRole.INTERNAL_OPS),
        (user_id, "user@finintel.vn", UserRole.USER),
    ):
        app_store.create_user(
            user_id=uid,
            email=email,
            email_sha256=sha256_hex(email),
            display_name=role.value,
            password_hash=make_unusable_oauth_password_hash(),
            role=role,
            consents=[],
        )

    ops_actor = AuthenticatedUser(
        user_id=ops_id,
        email="ops@finintel.vn",
        role=UserRole.INTERNAL_OPS,
        consents=frozenset(),
    )
    user_actor = AuthenticatedUser(
        user_id=user_id,
        email="user@finintel.vn",
        role=UserRole.USER,
        consents=frozenset(),
    )

    # Private SME tax code and "PRIVATE" are rejected
    for bad_ticker in ("0101234567", "PRIVATE"):
        with pytest.raises(ValueError):
            hitl_svc.submit_feedback(
                actor=user_actor,
                payload=HitlFeedbackRequest(
                    ticker=bad_ticker,
                    period_end_date=date(2025, 12, 31),
                    signal_code="RF_01",
                    verdict="BENIGN_DOMAIN_EXCEPTION",
                    reason_category="OTHER",
                    note="Hồ sơ tư nhân",
                ),
            )

    # Ops submits CONFIRMED_RISK first; USER later submits BENIGN_DOMAIN_EXCEPTION -> Ops verdict wins!
    hitl_svc.submit_feedback(
        actor=ops_actor,
        payload=HitlFeedbackRequest(
            ticker="FPT",
            period_end_date=date(2025, 12, 31),
            signal_code="RF_03",
            verdict="CONFIRMED_RISK",
            reason_category="CONFIRMED_FUNDAMENTAL_RISK",
            note="Xác nhận rủi ro từ Ops",
        ),
        resolved_icb_level2="9500",
    )
    hitl_svc.submit_feedback(
        actor=user_actor,
        payload=HitlFeedbackRequest(
            ticker="FPT",
            period_end_date=date(2025, 12, 31),
            signal_code="RF_03",
            verdict="BENIGN_DOMAIN_EXCEPTION",
            reason_category="OTHER",
            note="User cố ghi đè",
        ),
        resolved_icb_level2="9500",
    )
    summary = hitl_svc.summarize(signal_code="RF_03")
    assert summary.total_feedback == 1
    assert summary.items[0].confirmed_risk_count == 1
    assert summary.items[0].benign_exception_count == 0
    _ = now


def test_p0_4_ops_qa_resolved_ticket_is_terminal_409() -> None:
    """P0-4: RESOLVED Ops QA tickets reject assign, submit_revision, and decide with HTTP 409."""
    qa_store = InMemoryOpsQaStore()
    svc = OpsQaService(qa_store)
    ticket = qa_store.upsert_quarantine_ticket(
        {
            "issuer_id": "VN:NVT",
            "ticker": "NVT",
            "filing_id": "F_NVT_2025",
            "statement_scope": "CONSOLIDATED",
            "period_type": "ANNUAL",
            "period_end_date": date(2025, 12, 31),
            "taxonomy_version": "TT200",
            "rule_code": "QG1_BS_BALANCE",
            "severity": "CRITICAL",
            "details_json": "{}",
        }
    )
    ops_actor = AuthenticatedUser(
        user_id=uuid4(),
        email="ops@finintel.vn",
        role=UserRole.INTERNAL_OPS,
        consents=frozenset(),
    )
    resolved = svc.decide_ticket(
        ticket_id=ticket.ticket_id,
        actor=ops_actor,
        decision="KEEP_QUARANTINED",
        note="Giữ cách ly theo chuẩn QG1",
    )
    assert resolved.status == "RESOLVED"

    with pytest.raises(OpsQaError) as err_assign:
        svc.assign_ticket(
            ticket_id=ticket.ticket_id,
            actor=ops_actor,
            assigned_to_user_id=ops_actor.user_id,
            root_cause_note="Thử gán lại",
        )
    assert err_assign.value.status_code == 409

    with pytest.raises(OpsQaError) as err_rev:
        svc.submit_revision(
            ticket_id=ticket.ticket_id,
            actor=ops_actor,
            source_url="https://example.com/bctc.pdf",
            raw_file_sha256=None,
            reason="Thử nạp đính chính sau khi đóng",
        )
    assert err_rev.value.status_code == 409

    with pytest.raises(OpsQaError) as err_dec:
        svc.decide_ticket(
            ticket_id=ticket.ticket_id,
            actor=ops_actor,
            decision="KEEP_QUARANTINED",
            note="Thử quyết định lại",
        )
    assert err_dec.value.status_code == 409


def test_p1_3_private_dossier_preview_returns_persisted_latest_score() -> None:
    """P1-3: GET /private-credit/dossiers/{id} includes latest_score when already scored."""
    store = InMemoryPrivateCreditStore()
    uid = uuid4()
    rec = store.create_dossier(
        user_id=uid,
        company_name="Công ty TNHH Minh Họa",
        tax_code="0109998888",
        icb_code_level2="2300",
        statement_scope="SEPARATE",
        taxonomy_version="VAS_TT200_2014",
        unit_multiplier=1_000_000,
        source_filename="sme.xlsx",
        source_sha256="a" * 64,
        periods=[date(2025, 12, 31)],
        qg1_status="PASS",
        qg1_report_json={
            "status": "PASS",
            "discrepancies": [],
            "warnings": [],
            "info_signals": [],
        },
        facts=[],
    )
    score = PrivateScoreResponse(
        dossier_id=rec.dossier_id,
        company_name=rec.company_name,
        tax_code=rec.tax_code,
        taxonomy_version="VAS_TT200_2014",
        statement_scope="SEPARATE",
        scored_period_end_date=date(2025, 12, 31),
        qg1_status="PASS",
        ratios={"roa": 0.12},
        ratio_flags={"roa": "VALID"},
        dupont=PrivateDupontBreakdown(dupont_valid_flag=True, roe_total=0.18),
        classical=PrivateClassicalScores(
            altman_z_double_prime=6.2, altman_zone="SAFE_ZONE"
        ),
        red_flags=[],
        ml_assessment=PrivateMlAccountingOnlyResult(
            calibrated_distress_prob=0.05,
            is_calibrated=False,
            risk_tier="R2",
            model_version="v2",
            accounting_feature_coverage=0.8,
            missing_market_tt96_features=[],
            coverage_warning_vi="Chỉ dùng dữ liệu kế toán.",
        ),
        stress_test=PrivateStressResult(scenario_name="Chuẩn IMF"),
        elapsed_ms=12.5,
    )
    updated = store.save_score_result(
        user_id=uid,
        dossier_id=rec.dossier_id,
        score_json=score.model_dump(mode="json"),
    )
    assert updated is not None
    preview = _to_preview_response(updated)
    assert preview.latest_score is not None
    assert preview.latest_score.dossier_id == rec.dossier_id
    assert preview.latest_score.classical.altman_z_double_prime == 6.2
