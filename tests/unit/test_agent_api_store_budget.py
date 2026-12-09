"""Comprehensive unit tests for V4 compliance guard, dual store, budget, router, PDPL & enqueue."""

from __future__ import annotations

import threading
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from prometheus_client import CollectorRegistry

from finintel.agents._store import (
    AlertEventRef,
    InMemoryForensicAgentStore,
    RunCompletionUpdate,
    RunStepInput,
    compute_alert_dedup_key,
    compute_on_demand_dedup_key,
)
from finintel.agents.alert_enqueue import enqueue_alert_investigations_in_tx
from finintel.agents.budget import (
    AgentBudgetConfig,
    AgentBudgetManager,
    AgentQuotaGuard,
    day_bucket_key,
    day_pool_limit_usd,
    estimate_llm_cost_usd,
    month_bucket_key,
)
from finintel.agents.router import (
    AgentApiError,
    ResolvedSnapshotTicker,
    mount_agent_router,
)
from finintel.auth._store import ConsentDbRecord, InMemoryAppStore, SessionRecord
from finintel.auth.dependencies import SESSION_COOKIE_NAME, UserRole
from finintel.auth.passwords import sha256_hex
from finintel.auth.pdpl_export import build_pdpl_export_payload
from finintel.auth.service import AuthService
from finintel.domain.compliance import COMPLIANCE_DISCLAIMER_VI, ConsentPurpose
from finintel.domain.compliance_guard import (
    check_compliance,
    find_internal_tokens,
    fold_vietnamese_ascii,
    sanitize_user_facing_text_vi,
    scan_compliance_payload,
    scan_compliance_text,
)
from finintel.serving.observability import (
    attach_observability,
    generate_metrics_payload,
    record_agent_enqueue,
    record_agent_enqueue_error,
)
from finintel.workspace.audit import sanitize_audit_metadata

REPO_ROOT = Path(__file__).resolve().parents[2]


# ---------------------------------------------------------------------------
# 1. Compliance Guard (Decree 88/2014 + Law 56/2024 + EN + internal tokens)
# ---------------------------------------------------------------------------


def test_compliance_guard_catches_obfuscated_vn_ascii_and_english_phrases() -> None:
    forbidden_samples = [
        "Đánh giá Xếp hạng tín nhiệm nội bộ mức A+",
        "Xep hang tin dung cho doanh nghiep",
        "Đ\u200bánh giá **t\u00adín** _nhiệm_ doanh nghiệp",
        "Khuyến nghị mua mạnh cổ phiếu này",
        "Khuyen nghi nam giu va tich luy",
        "Nên bán ra ngay và cắt lỗ 7%",
        "Chốt lời quanh giá mục tiêu 45.000 VND",
        "Đây là tư vấn đầu tư chính thức",
        "Strong buy with target price 50,000 VND",
        "Issuer credit rating downgraded",
        "Xếp hạng\ntín nhiệm đa dòng",
    ]
    for sample in forbidden_samples:
        hits = scan_compliance_text(sample)
        assert hits, f"Expected violation for: {sample!r}"


def test_compliance_guard_allows_canonical_disclaimer_and_quantitative_labels() -> None:
    assert scan_compliance_text(COMPLIANCE_DISCLAIMER_VI) == []
    assert (
        scan_compliance_text(
            "Nhóm cảnh báo rủi ro tài chính định lượng (R1–R5); không phải khuyến nghị đầu tư."
        )
        == []
    )
    assert fold_vietnamese_ascii("Định lượng đột biến") == "Dinh luong dot bien"


def test_compliance_guard_recursive_payload_and_internal_token_sanitizer() -> None:
    payload = {
        "executive_summary_vi": "Thanh khoản thay đổi mạnh theo BS_CASH_AND_EQUIVALENTS và RF_05_DEBT_SERVICE_DISTRESS.",
        "claims": [
            {
                "claim_id": "C1",
                "statement_vi": "Khuyến nghị mua theo snapshot_id finintel_app.",
            }
        ],
    }
    res = check_compliance(payload, check_internal_tokens=True)
    assert not res.passed
    assert any(v.field_path == "$.claims[0].statement_vi" for v in res.violations)
    leaked_tokens = {tok for _, tok in res.internal_token_leaks}
    assert "BS_CASH_AND_EQUIVALENTS" in leaked_tokens
    assert "RF_05_DEBT_SERVICE_DISTRESS" in leaked_tokens
    assert "snapshot_id" in leaked_tokens
    assert "finintel_app" in leaked_tokens

    cleaned = sanitize_user_facing_text_vi(
        "Phát hiện biến động (BS_TOTAL_DEBT, RF_05) trên finintel_app."
    )
    assert find_internal_tokens(cleaned) == []
    assert "Phát hiện biến động" in cleaned
    assert (
        scan_compliance_payload({"nested": [{"ok": "Phân tích định lượng R4"}]}) == []
    )


# ---------------------------------------------------------------------------
# 2. Store Leasing, Fencing, Reaper, HITL Expiry, Dedup & Budget Two-Phase Hold
# ---------------------------------------------------------------------------


def test_store_partial_dedup_leasing_fencing_reaper_and_gc() -> None:
    store = InMemoryForensicAgentStore()
    uid = uuid4()
    t0 = datetime(2026, 12, 8, 10, 0, tzinfo=UTC)
    dk = compute_on_demand_dedup_key(
        ticker="HPG",
        snapshot_id="snap_v9",
        validated_event_id=None,
        include_pdf=True,
        requested_by_user_id=uid,
        hitl_enabled=False,
    )
    run1, created1 = store.create_on_demand_run(
        ticker="HPG",
        snapshot_id="snap_v9",
        as_of_date=date(2026, 12, 8),
        dedup_key=dk,
        requested_by_user_id=uid,
        trigger_event_id=None,
        include_pdf=True,
        hitl_enabled=False,
        now=t0,
    )
    assert created1 is True
    run1_dup, created_dup = store.create_on_demand_run(
        ticker="HPG",
        snapshot_id="snap_v9",
        as_of_date=date(2026, 12, 8),
        dedup_key=dk,
        requested_by_user_id=uid,
        trigger_event_id=None,
        include_pdf=True,
        hitl_enabled=False,
        now=t0,
    )
    assert created_dup is False
    assert run1_dup.run_id == run1.run_id

    # Claim + fencing check
    claimed = store.claim_next_run(lease_owner="worker-a", lease_seconds=60, now=t0)
    assert claimed is not None and claimed.attempt_count == 1
    assert (
        store.renew_lease(
            run_id=run1.run_id, lease_owner="worker-b", now=t0 + timedelta(seconds=10)
        )
        is False
    )
    assert (
        store.renew_lease(
            run_id=run1.run_id,
            lease_owner="worker-a",
            lease_seconds=60,
            now=t0 + timedelta(seconds=10),
        )
        is True
    )

    # Expire lease twice -> requeued; 3rd attempt expires -> FAILED LEASE_EXHAUSTED
    requeued, exhausted = store.reap_expired_leases(now=t0 + timedelta(seconds=120))
    assert requeued == [run1.run_id] and exhausted == []
    claimed2 = store.claim_next_run(
        lease_owner="worker-b", lease_seconds=30, now=t0 + timedelta(seconds=200)
    )
    assert claimed2 is not None and claimed2.attempt_count == 2
    store.reap_expired_leases(now=t0 + timedelta(seconds=250))
    claimed3 = store.claim_next_run(
        lease_owner="worker-c", lease_seconds=30, now=t0 + timedelta(seconds=300)
    )
    assert claimed3 is not None and claimed3.attempt_count == 3
    requeued3, exhausted3 = store.reap_expired_leases(now=t0 + timedelta(seconds=350))
    assert requeued3 == [] and exhausted3 == [run1.run_id]
    failed_run = store.get_run(run1.run_id)
    assert (
        failed_run is not None
        and failed_run.status == "FAILED"
        and failed_run.error_code == "LEASE_EXHAUSTED"
    )

    # Partial unique index allows retry after FAILED under the same dedup_key!
    run2, created2 = store.create_on_demand_run(
        ticker="HPG",
        snapshot_id="snap_v9",
        as_of_date=date(2026, 12, 8),
        dedup_key=dk,
        requested_by_user_id=uid,
        trigger_event_id=None,
        include_pdf=True,
        hitl_enabled=False,
        now=t0 + timedelta(seconds=360),
    )
    assert created2 is True and run2.run_id != run1.run_id

    # GC only lists terminal runs older than cutoff
    gc_threads = store.list_terminal_threads_for_gc(
        older_than=t0 + timedelta(days=8), limit=50
    )
    assert gc_threads == [run1.thread_id]


def test_budget_two_phase_pool_split_overflow_and_concurrent_race() -> None:
    store = InMemoryForensicAgentStore()
    cfg = AgentBudgetConfig(
        daily_budget_usd=Decimal("0.100000"),  # ALERT=0.04, ON_DEMAND=0.06
        monthly_budget_usd=Decimal("1.000000"),
        estimated_run_hold_usd=Decimal("0.020000"),
    )
    mgr = AgentBudgetManager(store, config=cfg)
    t0 = datetime(2026, 12, 8, 12, 0, tzinfo=UTC)

    assert day_pool_limit_usd(cfg, "ALERT_EVENT") == Decimal("0.040000")
    assert day_pool_limit_usd(cfg, "ON_DEMAND") == Decimal("0.060000")

    # Concurrent burst of 10 ON_DEMAND holds -> strictly at most 3 succeed (3 * 0.02 = 0.06)
    results: list[bool] = []
    lock = threading.Lock()

    def _worker() -> None:
        dec = mgr.reserve_for_run(run_id=uuid4(), trigger_type="ON_DEMAND", now=t0)
        with lock:
            results.append(dec.allowed)

    threads = [threading.Thread(target=_worker) for _ in range(10)]
    for th in threads:
        th.start()
    for th in threads:
        th.join()

    assert sum(results) == 3
    ledger = store.get_budget_ledger_row(day_bucket_key(t0, "ON_DEMAND"))
    assert ledger is not None and ledger.reserved_usd == Decimal("0.060000")

    # ALERT_EVENT pool (40% = 0.04) is completely isolated from ON_DEMAND exhaustion
    a1, a2, a3 = uuid4(), uuid4(), uuid4()
    assert (
        mgr.reserve_for_run(run_id=a1, trigger_type="ALERT_EVENT", now=t0).allowed
        is True
    )
    assert (
        mgr.reserve_for_run(run_id=a2, trigger_type="ALERT_EVENT", now=t0).allowed
        is True
    )
    d3 = mgr.reserve_for_run(run_id=a3, trigger_type="ALERT_EVENT", now=t0)
    assert d3.allowed is False
    assert d3.error_code == "DAILY_BUDGET_EXCEEDED"
    assert d3.fallback_execution_mode == "DETERMINISTIC_ONLY"

    # Reconcile a1 to actual 0.005 -> frees 0.015 back to ALERT pool; release a2 -> frees 0.020
    mgr.reconcile_run(run_id=a1, actual_usd=Decimal("0.005000"), now=t0)
    mgr.reconcile_run(run_id=a1, actual_usd=Decimal("0.005000"), now=t0)  # idempotent
    mgr.release_run(run_id=a2, now=t0)
    alert_row = store.get_budget_ledger_row(day_bucket_key(t0, "ALERT_EVENT"))
    assert alert_row is not None
    assert alert_row.reserved_usd == Decimal("0.000000")
    assert alert_row.spent_usd == Decimal("0.005000")
    assert store.get_budget_ledger_row(month_bucket_key(t0)) is not None
    assert estimate_llm_cost_usd(
        model_id="gemini-3.1-flash-lite", input_tokens=10_000, output_tokens=2_000
    ) == Decimal("0.005500")


def test_quota_guard_enforces_active_cooldown_window_and_daily_caps() -> None:
    store = InMemoryForensicAgentStore()
    uid = uuid4()
    t0 = datetime(2026, 12, 8, 9, 0, tzinfo=UTC)
    cfg = AgentBudgetConfig(
        user_daily_max_runs=10,
        user_window_max_runs=3,
        user_window_seconds=600,
        user_max_active_runs=2,
        user_ticker_cooldown_seconds=600,
    )
    guard = AgentQuotaGuard(store, config=cfg)

    r1, _ = store.create_on_demand_run(
        ticker="VNM",
        snapshot_id="s1",
        as_of_date=date(2026, 12, 8),
        dedup_key="d1",
        requested_by_user_id=uid,
        trigger_event_id=None,
        include_pdf=True,
        hitl_enabled=False,
        now=t0,
    )
    # Cooldown on same ticker within 10m
    cd = guard.check_user_can_enqueue(
        user_id=uid, ticker="VNM", now=t0 + timedelta(seconds=60)
    )
    assert (
        not cd.allowed
        and cd.error_code == "TICKER_COOLDOWN"
        and (cd.retry_after_seconds or 0) > 0
    )

    r2, _ = store.create_on_demand_run(
        ticker="HPG",
        snapshot_id="s1",
        as_of_date=date(2026, 12, 8),
        dedup_key="d2",
        requested_by_user_id=uid,
        trigger_event_id=None,
        include_pdf=True,
        hitl_enabled=False,
        now=t0 + timedelta(seconds=10),
    )
    # Max 2 active runs hit
    act = guard.check_user_can_enqueue(
        user_id=uid, ticker="FPT", now=t0 + timedelta(seconds=20)
    )
    assert not act.allowed and act.error_code == "USER_QUOTA_EXCEEDED"

    # Complete both active runs -> 3rd succeeds, 4th within 10m hits window cap
    for rid in (r1.run_id, r2.run_id):
        claimed = store.claim_next_run(lease_owner="w1", now=t0 + timedelta(seconds=25))
        assert claimed is not None and claimed.run_id == rid
        store.complete_run(
            run_id=rid,
            lease_owner="w1",
            update=RunCompletionUpdate(
                status="COMPLETED", verifier_status="CERTIFIED", compliance_passed=True
            ),
            now=t0 + timedelta(seconds=30),
        )
    assert (
        guard.check_user_can_enqueue(
            user_id=uid, ticker="FPT", now=t0 + timedelta(seconds=40)
        ).allowed
        is True
    )
    store.create_on_demand_run(
        ticker="FPT",
        snapshot_id="s1",
        as_of_date=date(2026, 12, 8),
        dedup_key="d3",
        requested_by_user_id=uid,
        trigger_event_id=None,
        include_pdf=True,
        hitl_enabled=False,
        now=t0 + timedelta(seconds=40),
    )
    win = guard.check_user_can_enqueue(
        user_id=uid, ticker="MWG", now=t0 + timedelta(seconds=50)
    )
    assert not win.allowed and win.error_code == "USER_QUOTA_EXCEEDED"


# ---------------------------------------------------------------------------
# 3. FastAPI /api/v4/agents/* Router RBAC, CSRF, IDOR, HITL, Escalations & PDPL
# ---------------------------------------------------------------------------


def _build_test_api(
    *,
    expired_snapshots: set[str] | None = None,
    valid_tickers: set[str] | None = None,
    budget_config: AgentBudgetConfig | None = None,
) -> tuple[FastAPI, InMemoryAppStore, InMemoryForensicAgentStore, dict[str, str]]:
    app = FastAPI()
    attach_observability(app)
    app_store = InMemoryAppStore()
    auth_service = AuthService(app_store)
    agent_store = InMemoryForensicAgentStore(app_store=app_store)
    app.state._app_store = app_store
    app.state._auth_service = auth_service

    expired = expired_snapshots or set()
    tickers = valid_tickers or {"HPG", "VNM", "FPT", "NVL"}

    def _resolver(
        _req: Request, ticker: str, snap: str | None
    ) -> ResolvedSnapshotTicker:
        target_snap = snap or "snap_live_v9"
        if target_snap in expired:
            raise AgentApiError(
                status_code=410,
                error_code="SNAPSHOT_EXPIRED",
                detail_vi="Bản dữ liệu đã hết hạn.",
                cache_no_store=True,
            )
        if ticker not in tickers:
            raise AgentApiError(
                status_code=404,
                error_code="TICKER_NOT_FOUND",
                detail_vi="Không tìm thấy mã chứng khoán.",
            )
        return ResolvedSnapshotTicker(
            snapshot_id=target_snap, as_of_date=date(2026, 12, 8)
        )

    mount_agent_router(
        app,
        agent_store=agent_store,
        budget_config=budget_config or AgentBudgetConfig(),
        snapshot_ticker_resolver=_resolver,
    )

    tokens: dict[str, str] = {}
    now = datetime.now(UTC)
    for label, role in (
        ("user", UserRole.USER),
        ("researcher1", UserRole.RESEARCHER),
        ("researcher2", UserRole.RESEARCHER),
        ("ops", UserRole.INTERNAL_OPS),
    ):
        uid = uuid4()
        email = f"{label}@finintel.local"
        app_store.create_user(
            user_id=uid,
            email=email,
            email_sha256=sha256_hex(email),
            display_name=label,
            password_hash="not-used",
            role=role,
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
        raw_token = f"tok_{label}_{uuid4().hex}"
        app_store.create_session(
            SessionRecord(
                session_id=uuid4(),
                user_id=uid,
                token_sha256=sha256_hex(raw_token),
                user_agent_hash=None,
                ip_hash=None,
                created_at=now,
                last_seen_at=now,
                expires_at=now + timedelta(hours=2),
                revoked_at=None,
                max_expires_at=now + timedelta(days=7),
            )
        )
        tokens[label] = raw_token
        tokens[f"{label}_uid"] = str(uid)
    return app, app_store, agent_store, tokens


def _auth_headers(
    token: str, *, csrf: bool = True, extra: dict[str, str] | None = None
) -> dict[str, str]:
    h = {"Cookie": f"{SESSION_COOKIE_NAME}={token}"}
    if csrf:
        h["X-Requested-With"] = "FinIntel-Web"
    if extra:
        h.update(extra)
    return h


def test_router_rbac_csrf_order_and_snapshot_pinning() -> None:
    app, _app_store, agent_store, tokens = _build_test_api(
        expired_snapshots={"snap_expired_1"}
    )
    client = TestClient(app)

    # Unauthenticated -> 401 BEFORE CSRF
    r_anon = client.post("/api/v4/agents/investigations", json={"ticker": "HPG"})
    assert r_anon.status_code == 401

    # USER role has RESEARCHER investigation access, but is still blocked by 403 ROLE_FORBIDDEN BEFORE CSRF on INTERNAL_OPS-only escalations
    r_user_ops = client.patch(
        f"/api/v4/agents/escalations/{uuid4()}",
        json={"status": "IN_REVIEW", "resolution_note": "ops only"},
        headers=_auth_headers(tokens["user"], csrf=False),
    )
    assert r_user_ops.status_code == 403
    assert r_user_ops.json()["error_code"] == "ROLE_FORBIDDEN"

    # USER role without CSRF header on /investigations -> 403 CSRF (passes RBAC!)
    r_user_nocsrf = client.post(
        "/api/v4/agents/investigations",
        json={"ticker": "HPG"},
        headers=_auth_headers(tokens["user"], csrf=False),
    )
    assert r_user_nocsrf.status_code == 403
    assert r_user_nocsrf.json().get("error_code") != "ROLE_FORBIDDEN"

    # RESEARCHER without CSRF header -> 403 CSRF
    r_nocsrf = client.post(
        "/api/v4/agents/investigations",
        json={"ticker": "HPG"},
        headers=_auth_headers(tokens["researcher1"], csrf=False),
    )
    assert r_nocsrf.status_code == 403

    # Expired snapshot pin -> 410 SNAPSHOT_EXPIRED + Cache-Control: no-store
    r_exp = client.post(
        "/api/v4/agents/investigations",
        json={"ticker": "HPG", "snapshot_id": "snap_expired_1"},
        headers=_auth_headers(tokens["researcher1"]),
    )
    assert r_exp.status_code == 410
    assert r_exp.json()["error_code"] == "SNAPSHOT_EXPIRED"
    assert r_exp.headers.get("cache-control") == "no-store"

    # Unvalidated / mismatched trigger_event_id -> 422 EVENT_TICKER_MISMATCH
    other_ev_id = uuid4()
    agent_store.register_alert_event(
        AlertEventRef(
            other_ev_id, "VNM", "snap_live_v9", "CRITICAL", "NEW_RED_FLAG_TRIGGERED"
        )
    )
    r_mismatch = client.post(
        "/api/v4/agents/investigations",
        json={"ticker": "HPG", "trigger_event_id": str(other_ev_id)},
        headers=_auth_headers(tokens["researcher1"]),
    )
    assert r_mismatch.status_code == 422
    assert r_mismatch.json()["error_code"] == "EVENT_TICKER_MISMATCH"

    # Forbidden public ?snapshot_id= blocked with 422 while ?run_snapshot_id= succeeds (B-02)
    r_bad_q = client.get(
        "/api/v4/agents/investigations?snapshot_id=snap_live_v9",
        headers=_auth_headers(tokens["researcher1"], csrf=False),
    )
    assert r_bad_q.status_code == 422
    r_good_q = client.get(
        "/api/v4/agents/investigations?run_snapshot_id=snap_live_v9",
        headers=_auth_headers(tokens["researcher1"], csrf=False),
    )
    assert r_good_q.status_code == 200


def test_router_full_lifecycle_idor_hitl_resume_escalations_and_pdpl() -> None:
    app, app_store, agent_store, tokens = _build_test_api()
    client = TestClient(app)

    # Seed an ALERT_EVENT run with 2 trigger_event_ids
    ev1, ev2 = uuid4(), uuid4()
    agent_store.register_alert_event(
        AlertEventRef(ev1, "HPG", "snap_live_v9", "CRITICAL", "NEW_RED_FLAG_TRIGGERED")
    )
    alert_run, _ = agent_store.upsert_alert_run(
        ticker="HPG",
        snapshot_id="snap_live_v9",
        as_of_date=date(2026, 12, 8),
        dedup_key=compute_alert_dedup_key(ticker="HPG", snapshot_id="snap_live_v9"),
        trigger_event_id=ev1,
        trigger_event_ids=(ev1, ev2),
    )

    # Create ON_DEMAND run as researcher1 -> 202; duplicate -> 200 cached=True
    r1 = client.post(
        "/api/v4/agents/investigations",
        json={"ticker": "HPG", "trigger_event_id": str(ev1), "hitl_enabled": True},
        headers=_auth_headers(tokens["researcher1"]),
    )
    assert r1.status_code == 202
    run_id = r1.json()["run_id"]
    assert r1.json()["cached"] is False

    r1_dup = client.post(
        "/api/v4/agents/investigations",
        json={"ticker": "HPG", "trigger_event_id": str(ev1), "hitl_enabled": True},
        headers=_auth_headers(tokens["researcher1"]),
    )
    assert r1_dup.status_code == 200
    assert r1_dup.json()["run_id"] == run_id
    assert r1_dup.json()["cached"] is True

    # force_refresh on active run -> 409 FORCE_REFRESH_ACTIVE_RUN
    r_fr = client.post(
        "/api/v4/agents/investigations",
        json={
            "ticker": "HPG",
            "trigger_event_id": str(ev1),
            "hitl_enabled": True,
            "force_refresh": True,
        },
        headers=_auth_headers(tokens["researcher1"]),
    )
    assert r_fr.status_code == 409
    assert r_fr.json()["error_code"] == "FORCE_REFRESH_ACTIVE_RUN"

    # IDOR check: researcher2 gets uniform 404 on researcher1's ON_DEMAND, but 200 on ALERT_EVENT
    assert (
        client.get(
            f"/api/v4/agents/investigations/{run_id}",
            headers=_auth_headers(tokens["researcher2"], csrf=False),
        ).status_code
        == 404
    )
    assert (
        client.get(
            f"/api/v4/agents/investigations/{alert_run.run_id}",
            headers=_auth_headers(tokens["researcher2"], csrf=False),
        ).status_code
        == 200
    )

    # List filter by trigger_event_id matches ev2 stored inside trigger_event_ids_json
    r_list = client.get(
        f"/api/v4/agents/investigations?trigger_event_id={ev2}",
        headers=_auth_headers(tokens["researcher2"], csrf=False),
    )
    assert r_list.status_code == 200
    assert [item["run_id"] for item in r_list.json()["items"]] == [
        str(alert_run.run_id)
    ]

    # Resume when still PENDING -> 409 RUN_NOT_AWAITING_HUMAN
    r_early = client.post(
        f"/api/v4/agents/investigations/{run_id}/resume",
        json={"action": "APPROVE"},
        headers=_auth_headers(
            tokens["researcher1"], extra={"Idempotency-Key": "k-early"}
        ),
    )
    assert r_early.status_code == 409
    assert r_early.json()["error_code"] == "RUN_NOT_AWAITING_HUMAN"

    # Transition ON_DEMAND run to AWAITING_HUMAN (claim alert_run first, then run_id)
    for _ in range(2):
        c = agent_store.claim_next_run(lease_owner="w-test")
        assert c is not None
        if c.run_id == UUID(run_id):
            agent_store.append_step(
                RunStepInput(
                    run_id=c.run_id,
                    step_index=1,
                    node_name="pin_and_gather_node",
                    tool_name="T1",
                    result_sha256="a" * 64,
                )
            )
            assert agent_store.mark_awaiting_human(
                run_id=c.run_id,
                lease_owner="w-test",
                interrupt_payload_json={"preliminary_summary_vi": "Tóm tắt sơ bộ."},
                evidence_ledger_json={"stress_inputs": {}},
                awaiting_human_expires_at=datetime.now(UTC) + timedelta(hours=24),
            )

    # RESEARCHER trying approve_ops_qa_ticket=True -> 403 ROLE_FORBIDDEN
    r_forbid_ops = client.post(
        f"/api/v4/agents/investigations/{run_id}/resume",
        json={"action": "APPROVE", "approve_ops_qa_ticket": True},
        headers=_auth_headers(
            tokens["researcher1"], extra={"Idempotency-Key": "k-ops"}
        ),
    )
    assert r_forbid_ops.status_code == 403
    assert r_forbid_ops.json()["error_code"] == "ROLE_FORBIDDEN"

    # Out-of-bounds stress_overrides -> 422
    r_oob = client.post(
        f"/api/v4/agents/investigations/{run_id}/resume",
        json={
            "action": "ADJUST_STRESS",
            "stress_overrides": {"revenue_shock_pct": -0.95},
        },
        headers=_auth_headers(
            tokens["researcher1"], extra={"Idempotency-Key": "k-oob"}
        ),
    )
    assert r_oob.status_code == 422

    # Valid ADJUST_STRESS resume -> 202 + replay 200 + conflict 409
    resume_body = {
        "action": "ADJUST_STRESS",
        "stress_overrides": {
            "scenario_name": "Kịch bản biên",
            "revenue_shock_pct": -0.25,
            "gross_margin_shock_pp": -0.05,
            "interest_rate_shock_bps": 300,
        },
    }
    r_res = client.post(
        f"/api/v4/agents/investigations/{run_id}/resume",
        json=resume_body,
        headers=_auth_headers(tokens["researcher1"], extra={"Idempotency-Key": "k-1"}),
    )
    assert r_res.status_code == 202
    assert r_res.json()["status"] == "RESUME_PENDING"

    r_replay = client.post(
        f"/api/v4/agents/investigations/{run_id}/resume",
        json=resume_body,
        headers=_auth_headers(tokens["researcher1"], extra={"Idempotency-Key": "k-1"}),
    )
    assert r_replay.status_code == 200
    assert r_replay.json()["idempotent_replay"] is True

    r_conflict = client.post(
        f"/api/v4/agents/investigations/{run_id}/resume",
        json={"action": "APPROVE"},
        headers=_auth_headers(tokens["researcher1"], extra={"Idempotency-Key": "k-1"}),
    )
    assert r_conflict.status_code == 409
    assert r_conflict.json()["error_code"] == "IDEMPOTENCY_CONFLICT"

    # Escalations: RESEARCHER denied 403; INTERNAL_OPS lists & patches with compliance guard
    esc, created_esc = agent_store.upsert_ops_escalation(
        run_id=UUID(run_id),
        ticker="HPG",
        snapshot_id="snap_live_v9",
        approved_by_user_id=UUID(tokens["ops_uid"]),
        approved_by_role="INTERNAL_OPS",
        category="TT99_DISTORTION",
        summary_vi="Chênh lệch tái phân loại TT99.",
        evidence_refs=("T2.tt99_bridge",),
    )
    assert created_esc is True
    _, created_esc_dup = agent_store.upsert_ops_escalation(
        run_id=UUID(run_id),
        ticker="HPG",
        snapshot_id="snap_live_v9",
        approved_by_user_id=UUID(tokens["ops_uid"]),
        approved_by_role="INTERNAL_OPS",
        category="TT99_DISTORTION",
        summary_vi="Duplicate",
        evidence_refs=("T2.tt99_bridge",),
    )
    assert created_esc_dup is False

    assert (
        client.get(
            "/api/v4/agents/escalations",
            headers=_auth_headers(tokens["researcher1"], csrf=False),
        ).status_code
        == 403
    )
    r_esc_list = client.get(
        "/api/v4/agents/escalations?status=OPEN&ticker=HPG",
        headers=_auth_headers(tokens["ops"], csrf=False),
    )
    assert r_esc_list.status_code == 200 and r_esc_list.json()["total"] == 1

    # Non-compliant resolution note rejected 422 COMPLIANCE_VIOLATION
    r_bad_note = client.patch(
        f"/api/v4/agents/escalations/{esc.escalation_id}",
        json={
            "status": "ACKNOWLEDGED",
            "resolution_note": "Khuyến nghị mua mạnh sau rà soát",
        },
        headers=_auth_headers(tokens["ops"]),
    )
    assert r_bad_note.status_code == 422
    assert r_bad_note.json()["error_code"] == "COMPLIANCE_VIOLATION"

    r_ok_patch = client.patch(
        f"/api/v4/agents/escalations/{esc.escalation_id}",
        json={
            "status": "CLOSED",
            "resolution_note": "Đã xác minh thuyết minh TT99 và đối chiếu dữ liệu.",
        },
        headers=_auth_headers(tokens["ops"]),
    )
    assert r_ok_patch.status_code == 200
    assert r_ok_patch.json()["status"] == "CLOSED"

    # PDPL export includes forensic runs before erasure
    r1_uid = UUID(tokens["researcher1_uid"])
    export_doc = build_pdpl_export_payload(
        user_id=r1_uid, app_store=app_store, forensic_agent_store=agent_store
    )
    assert len(export_doc["forensic_investigation_runs"]) == 1

    # Pre-delete PDPL erasure scrubs ON_DEMAND runs & never leaks them to other users!
    app_store.erase_user_and_anonymize_audit(
        user_id=r1_uid, erased_at=datetime.now(UTC)
    )
    scrubbed = agent_store.get_run(UUID(run_id))
    assert scrubbed is not None
    assert scrubbed.requested_by_user_id is None
    assert scrubbed.status == "CANCELLED"
    assert scrubbed.resume_payload_json is None
    assert scrubbed.interrupt_payload_json is None
    assert scrubbed.dedup_key == f"erased:{run_id}"
    # Another RESEARCHER MUST STILL get 404 on erased ON_DEMAND run (requested_by_user_id is None!)
    assert (
        client.get(
            f"/api/v4/agents/investigations/{run_id}",
            headers=_auth_headers(tokens["researcher2"], csrf=False),
        ).status_code
        == 404
    )


def test_router_atomic_cancel_releases_budget_and_audit_strips_forbidden_keys() -> None:
    app, _app_store, agent_store, tokens = _build_test_api()
    client = TestClient(app)

    r = client.post(
        "/api/v4/agents/investigations",
        json={"ticker": "VNM", "hitl_enabled": True},
        headers=_auth_headers(tokens["researcher1"]),
    )
    assert r.status_code == 202
    rid = UUID(r.json()["run_id"])
    assert agent_store.get_budget_reservation(rid) is not None
    claimed = agent_store.claim_next_run(lease_owner="w-cancel")
    assert claimed is not None
    agent_store.mark_awaiting_human(
        run_id=rid,
        lease_owner="w-cancel",
        interrupt_payload_json={"preliminary_summary_vi": "Sơ bộ"},
        evidence_ledger_json={},
        awaiting_human_expires_at=datetime.now(UTC) + timedelta(hours=24),
    )
    r_cancel = client.post(
        f"/api/v4/agents/investigations/{rid}/resume",
        json={"action": "CANCEL"},
        headers=_auth_headers(
            tokens["researcher1"], extra={"Idempotency-Key": "k-cancel"}
        ),
    )
    assert r_cancel.status_code == 200
    assert r_cancel.json()["status"] == "CANCELLED"
    res_rec = agent_store.get_budget_reservation(rid)
    assert res_rec is not None and res_rec.status == "RELEASED"

    cleaned_meta = sanitize_audit_metadata(
        {
            "action": "APPROVE",
            "prompt": "secret",
            "completion": "secret",
            "pdf_text": "secret",
            "resume_payload": "secret",
            "api_key": "secret",
            "llm_key": "secret",
        }
    )
    assert cleaned_meta == {"action": "APPROVE"}


# ---------------------------------------------------------------------------
# 4. SAVEPOINT Alert Enqueue, Observability Metrics & Migration DDL Invariants
# ---------------------------------------------------------------------------


class _FakeTxConn:
    def __init__(
        self, *, rows: list[tuple[Any, ...]], fail_on_insert: bool = False
    ) -> None:
        self._rows = rows
        self._fail_on_insert = fail_on_insert
        self.executed: list[str] = []
        self.inserted_tickers: list[str] = []

    def execute(self, sql: str, params: tuple[Any, ...] | None = None) -> "_FakeCursor":
        norm = " ".join(sql.split())
        self.executed.append(norm)
        if "to_regclass" in norm:
            return _FakeCursor([("public.forensic_investigation_runs",)])
        if "FROM market_alert_events" in norm:
            return _FakeCursor(self._rows)
        if norm.startswith("INSERT INTO forensic_investigation_runs"):
            if self._fail_on_insert:
                raise RuntimeError("simulated lock timeout")
            assert params is not None
            self.inserted_tickers.append(str(params[3]))
            return _FakeCursor([(True,)])
        return _FakeCursor([])


class _FakeCursor:
    def __init__(self, rows: list[tuple[Any, ...]]) -> None:
        self._rows = rows

    def fetchone(self) -> tuple[Any, ...] | None:
        return self._rows[0] if self._rows else None

    def fetchall(self) -> list[tuple[Any, ...]]:
        return list(self._rows)


def test_alert_enqueue_savepoint_caps_at_15_and_rolls_back_cleanly() -> None:
    rows = [(uuid4(), f"T{i:02d}", "CRITICAL" if i < 5 else "HIGH") for i in range(20)]
    conn = _FakeTxConn(rows=rows)
    res = enqueue_alert_investigations_in_tx(
        conn, snapshot_id="snap_9", max_per_cycle=15
    )
    assert res.failed is False and res.enqueued == 15 and res.skipped == 5
    assert "SAVEPOINT sp_agent_enqueue" in conn.executed
    assert "SET LOCAL lock_timeout = '2s'" in conn.executed
    assert "RELEASE SAVEPOINT sp_agent_enqueue" in conn.executed
    assert len(conn.inserted_tickers) == 15

    # On lock/DB error -> rolls back strictly to savepoint without raising!
    bad_conn = _FakeTxConn(rows=rows[:2], fail_on_insert=True)
    res_err = enqueue_alert_investigations_in_tx(bad_conn, snapshot_id="snap_9")
    assert res_err.failed is True
    assert "ROLLBACK TO SAVEPOINT sp_agent_enqueue" in bad_conn.executed


def test_observability_emits_agent_counters_and_ddl_invariants_hold() -> None:
    record_agent_enqueue("ON_DEMAND", "LLM_CERTIFIED")
    record_agent_enqueue_error("ON_DEMAND", "DAILY_BUDGET_EXCEEDED")
    payload = generate_metrics_payload(CollectorRegistry()).decode("utf-8")
    assert "finintel_agent_api_enqueued_total" in payload
    assert "finintel_agent_enqueue_errors_total" in payload

    ddl = (
        REPO_ROOT / "config" / "migrations" / "app_v4_001_forensic_agent.sql"
    ).read_text(encoding="utf-8")
    assert "CREATE SCHEMA IF NOT EXISTS langgraph_checkpoints" in ddl
    assert "uq_forensic_runs_active_dedup" in ddl
    assert "ix_forensic_runs_queue" in ddl
    assert "SECURITY DEFINER" in ddl
    assert "SET search_path = public, pg_temp" in ddl
    assert (
        "REVOKE ALL ON FUNCTION public.check_active_ops_user(UUID) FROM PUBLIC" in ddl
    )
    assert "ALTER DEFAULT PRIVILEGES FOR ROLE finintel_agent_worker" in ddl
    assert "ON DELETE RESTRICT" not in ddl
    sql_without_comments = "\n".join(
        line for line in ddl.splitlines() if not line.lstrip().startswith("--")
    )
    assert "PASSWORD" not in sql_without_comments.upper()
    assert "CREATE ROLE" not in sql_without_comments.upper()


# ---------------------------------------------------------------------------
# 5. Wave 2A Adversarial Review Regression Tests (Findings #1-#5)
# ---------------------------------------------------------------------------


def test_compliance_guard_catches_underscore_separated_phrases_without_false_positive() -> (
    None
):
    for sample in (
        "xếp_hạng_tín_nhiệm",
        "khuyen_nghi_mua",
        "credit_rating",
        "strong_buy",
        "t_í_n_ n_h_i_ệ_m",
    ):
        assert scan_compliance_text(sample), f"Expected violation for {sample!r}"
    assert scan_compliance_text("private_credit_score") == []
    assert scan_compliance_text("PRIVATE_CREDIT_SCORE") == []


def test_resume_pending_crash_loop_terminates_with_lease_exhausted() -> None:
    store = InMemoryForensicAgentStore()
    cfg = AgentBudgetConfig(
        daily_budget_usd=Decimal("1.000000"),
        monthly_budget_usd=Decimal("10.000000"),
        estimated_run_hold_usd=Decimal("0.025000"),
    )
    mgr = AgentBudgetManager(store, config=cfg)
    uid = uuid4()
    t0 = datetime(2026, 12, 8, 10, 0, tzinfo=UTC)

    run, created, dec = mgr.create_on_demand_run_with_hold(
        ticker="HPG",
        snapshot_id="snap_v9",
        as_of_date=date(2026, 12, 8),
        dedup_key="dk-resume-crash",
        requested_by_user_id=uid,
        trigger_event_id=None,
        include_pdf=True,
        hitl_enabled=True,
        now=t0,
    )
    assert created and dec.allowed and run is not None
    c0 = store.claim_next_run(lease_owner="w0", lease_seconds=60, now=t0)
    assert c0 is not None and c0.attempt_count == 1
    assert store.mark_awaiting_human(
        run_id=run.run_id,
        lease_owner="w0",
        interrupt_payload_json={"preliminary_summary_vi": "Sơ bộ"},
        evidence_ledger_json={},
        awaiting_human_expires_at=t0 + timedelta(hours=24),
        estimated_cost_usd=Decimal("0.007000"),
        now=t0 + timedelta(seconds=5),
    )

    sub = store.submit_human_resume(
        run_id=run.run_id,
        action="APPROVE",
        idempotency_key="k-resume-crash",
        resume_payload={"action": "APPROVE"},
        now=t0 + timedelta(seconds=10),
    )
    assert sub.outcome == "ACCEPTED" and sub.run is not None
    assert sub.run.status == "RESUME_PENDING" and sub.run.attempt_count == 0

    # Crash 3 times during RESUME_PENDING -> attempt 1, 2 requeue; attempt 3 -> LEASE_EXHAUSTED
    for idx in range(1, 4):
        claim_t = t0 + timedelta(minutes=idx * 5)
        claimed = store.claim_next_run(
            lease_owner=f"w-crash-{idx}", lease_seconds=30, now=claim_t
        )
        assert claimed is not None and claimed.attempt_count == idx
        requeued, exhausted = store.reap_expired_leases(
            now=claim_t + timedelta(seconds=60), retry_backoff_seconds=5
        )
        if idx < 3:
            assert requeued == [run.run_id] and exhausted == []
            curr = store.get_run(run.run_id)
            assert curr is not None and curr.status == "RESUME_PENDING"
        else:
            assert requeued == [] and exhausted == [run.run_id]

    final = store.get_run(run.run_id)
    assert (
        final is not None
        and final.status == "FAILED"
        and final.error_code == "LEASE_EXHAUSTED"
    )
    res = store.get_budget_reservation(run.run_id)
    assert (
        res is not None
        and res.status == "SETTLED"
        and res.actual_usd == Decimal("0.007000")
    )


def test_budget_charges_incurred_spend_on_cancel_timeout_and_pdpl_erasure() -> None:
    store = InMemoryForensicAgentStore()
    cfg = AgentBudgetConfig(
        daily_budget_usd=Decimal("1.000000"),
        monthly_budget_usd=Decimal("10.000000"),
        estimated_run_hold_usd=Decimal("0.025000"),
    )
    mgr = AgentBudgetManager(store, config=cfg)
    t0 = datetime(2026, 12, 8, 11, 0, tzinfo=UTC)
    incurred = Decimal("0.008000")

    def _spawn_awaiting(uid: UUID, ticker: str) -> UUID:
        run, created, dec = mgr.create_on_demand_run_with_hold(
            ticker=ticker,
            snapshot_id="snap_v9",
            as_of_date=date(2026, 12, 8),
            dedup_key=f"dk-{ticker}-{uid}",
            requested_by_user_id=uid,
            trigger_event_id=None,
            include_pdf=True,
            hitl_enabled=True,
            now=t0,
        )
        assert created and dec.allowed and run is not None
        claimed = store.claim_next_run(lease_owner=f"w-{ticker}", now=t0)
        assert claimed is not None and claimed.run_id == run.run_id
        assert store.mark_awaiting_human(
            run_id=run.run_id,
            lease_owner=f"w-{ticker}",
            interrupt_payload_json={"preliminary_summary_vi": "Sơ bộ"},
            evidence_ledger_json={},
            awaiting_human_expires_at=t0 + timedelta(hours=1),
            estimated_cost_usd=incurred,
            now=t0 + timedelta(seconds=5),
        )
        return run.run_id

    # 1) CANCEL after paid LLM spend -> SETTLED at incurred cost (no $0 refund bypass!)
    u1 = uuid4()
    r_cancel = _spawn_awaiting(u1, "HPG")
    out = store.submit_human_resume(
        run_id=r_cancel,
        action="CANCEL",
        idempotency_key="k-c1",
        resume_payload={"action": "CANCEL"},
        now=t0 + timedelta(minutes=2),
    )
    assert out.outcome == "CANCELLED"
    res_c = store.get_budget_reservation(r_cancel)
    assert (
        res_c is not None and res_c.status == "SETTLED" and res_c.actual_usd == incurred
    )

    # 2) 24h HITL timeout -> SETTLED at incurred cost
    u2 = uuid4()
    r_exp = _spawn_awaiting(u2, "VNM")
    expired = store.expire_awaiting_human_runs(now=t0 + timedelta(hours=2))
    assert expired == [r_exp]
    res_e = store.get_budget_reservation(r_exp)
    assert (
        res_e is not None and res_e.status == "SETTLED" and res_e.actual_usd == incurred
    )

    # 3) PDPL erasure on incurred run -> SETTLED; unstarted PENDING run -> RELEASED ($0)
    u3 = uuid4()
    r_erased_paid = _spawn_awaiting(u3, "FPT")
    r_unstarted, _, _ = mgr.create_on_demand_run_with_hold(
        ticker="MWG",
        snapshot_id="snap_v9",
        as_of_date=date(2026, 12, 8),
        dedup_key=f"dk-MWG-{u3}",
        requested_by_user_id=u3,
        trigger_event_id=None,
        include_pdf=True,
        hitl_enabled=False,
        now=t0,
    )
    assert r_unstarted is not None
    store.erase_for_user(u3, erased_at=t0 + timedelta(minutes=5))
    res_ep = store.get_budget_reservation(r_erased_paid)
    res_eu = store.get_budget_reservation(r_unstarted.run_id)
    assert (
        res_ep is not None
        and res_ep.status == "SETTLED"
        and res_ep.actual_usd == incurred
    )
    assert (
        res_eu is not None
        and res_eu.status == "RELEASED"
        and res_eu.actual_usd == Decimal("0.000000")
    )

    ledger = store.get_budget_ledger_row(day_bucket_key(t0, "ON_DEMAND"))
    assert ledger is not None
    assert ledger.reserved_usd == Decimal("0.000000")
    assert ledger.spent_usd == incurred * 3


def test_atomic_on_demand_creation_with_budget_hold_prevents_unbudgeted_pending_rows() -> (
    None
):
    tight_cfg = AgentBudgetConfig(
        daily_budget_usd=Decimal("0.050000"),  # ON_DEMAND 60% = 0.030000
        monthly_budget_usd=Decimal("1.000000"),
        estimated_run_hold_usd=Decimal("0.020000"),
    )
    app, _app_store, agent_store, tokens = _build_test_api(budget_config=tight_cfg)
    client = TestClient(app)

    r1 = client.post(
        "/api/v4/agents/investigations",
        json={"ticker": "HPG"},
        headers=_auth_headers(tokens["researcher1"]),
    )
    assert r1.status_code == 202

    r2 = client.post(
        "/api/v4/agents/investigations",
        json={"ticker": "VNM"},
        headers=_auth_headers(tokens["researcher2"]),
    )
    assert r2.status_code == 429
    assert r2.json()["error_code"] == "DAILY_BUDGET_EXCEEDED"
    assert int(r2.headers.get("retry-after", "0")) >= 1

    # Zero unbudgeted PENDING row was ever created for VNM
    vnm_runs, total = agent_store.list_runs(
        viewer_user_id=None, is_ops=True, ticker="VNM"
    )
    assert total == 0 and vnm_runs == []


def test_router_strict_pin_header_with_blank_pin_fails_closed_410() -> None:
    from types import SimpleNamespace
    from typing import cast

    from finintel.agents.router import _default_resolve_snapshot_and_ticker

    class _DummyRepo:
        def pin_snapshot(self, *_args: object, **_kwargs: object) -> None:
            return None

    fake_req = SimpleNamespace(
        app=SimpleNamespace(
            state=SimpleNamespace(
                query_service=SimpleNamespace(repository=_DummyRepo()),
                duckdb_conn=None,
            )
        ),
        headers={"X-Pin-Snapshot-Strict": "1", "X-Pin-Snapshot-ID": "   "},
    )
    raised: AgentApiError | None = None
    try:
        _default_resolve_snapshot_and_ticker(cast(Request, fake_req), "HPG", None)
    except AgentApiError as exc:
        raised = exc
    assert raised is not None
    assert raised.status_code == 410
    assert raised.error_code == "SNAPSHOT_EXPIRED"
    assert raised.cache_no_store is True
