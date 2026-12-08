"""TDD regression tests for Final Code Review & Security Audit remediations."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
import yaml

from finintel.agents._graph_runtime import create_strict_memory_checkpointer
from finintel.agents._pdf_subprocess import _is_hidden_or_micro_span
from finintel.agents._store import InMemoryForensicAgentStore
from finintel.agents.budget import AgentBudgetConfig, AgentBudgetManager
from finintel.agents.llm_adapter import ForensicLlmAdapter
from finintel.agents.schemas import AbstentionItem, DraftForensicDossier
from finintel.agents.verifier import verify_draft_dossier
from finintel.agents.worker import ForensicAgentWorker
from finintel.domain.compliance_guard import scan_compliance_text
from finintel.storage.repository import ParquetRepository

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_medium_01_compliance_guard_catches_dot_separated_and_fullwidth_obfuscation() -> (
    None
):
    samples = [
        "tín.nhiệm",
        "khuyến.nghị.mua",
        "credit.rating",
        "tín\uff0dnhiệm",
        "credit\uff3frating",
        "credit\uff0erating",
        "khuyến\uff0fnghị\uff0fmua",
        "t.í.n n.h.i.ệ.m",
    ]
    for sample in samples:
        assert scan_compliance_text(sample), (
            f"Expected compliance block for obfuscated sample {sample!r}"
        )


def test_critical_02_worker_lease_loss_keeps_budget_held_and_retry_keeps_cost_floor(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = InMemoryForensicAgentStore()
    uid = uuid4()
    mgr = AgentBudgetManager(store, config=AgentBudgetConfig())
    run, created, dec = mgr.create_on_demand_run_with_hold(
        ticker="FPT",
        snapshot_id="snap_ll",
        as_of_date=date(2026, 3, 31),
        dedup_key="ll_dk_1",
        requested_by_user_id=uid,
        trigger_event_id=None,
        include_pdf=False,
        hitl_enabled=False,
    )
    assert created and run is not None and dec.allowed
    claimed_a = store.claim_next_run(lease_owner="worker-a")
    assert claimed_a is not None

    # Simulate reaper requeuing run to Worker B while Worker A is cancelled via lease loss.
    store._runs[claimed_a.run_id] = replace(
        store._runs[claimed_a.run_id],
        status="RUNNING",
        lease_owner="worker-b",
        attempt_count=2,
        estimated_cost_usd=Decimal("0.011000"),
    )

    class _CancelGraph:
        async def ainvoke(self, inp: Any, config: Any = None) -> Any:
            _ = inp, config
            raise asyncio.CancelledError()

    monkeypatch.setattr(
        "finintel.agents.worker.build_forensic_investigation_graph",
        lambda deps, checkpointer=None: _CancelGraph(),
    )

    worker_a = ForensicAgentWorker(
        store=store,
        repository=ParquetRepository(tmp_path),
        llm_adapter=ForensicLlmAdapter(provider="stub"),
        checkpointer=create_strict_memory_checkpointer(),
        budget_manager=mgr,
        lease_owner="worker-a",
    )
    res_a = asyncio.run(worker_a.execute_claimed_run(claimed_a))
    assert res_a == "LEASE_LOST"
    # Budget reservation MUST still be HELD for Worker B!
    hold = store.get_budget_reservation(claimed_a.run_id)
    assert hold is not None and hold.status == "HELD"

    # Now Worker B finishes with result_map reporting lower cost (0.004) than prior attempt (0.011)
    claimed_b = store.get_run(claimed_a.run_id)
    assert claimed_b is not None

    class _FinishGraph:
        def __init__(self, deps: Any) -> None:
            self._deps = deps

        async def ainvoke(self, inp: Any, config: Any = None) -> dict[str, Any]:
            _ = inp, config
            if self._deps.on_llm_cost is not None:
                self._deps.on_llm_cost(Decimal("0.004000"))
            return {
                "final_status": "COMPLETED",
                "verifier_status": "CERTIFIED",
                "execution_mode": "LLM_CERTIFIED",
                "final_dossier": {"executive_summary_vi": "Hoàn tất đối chiếu."},
                "evidence_ledger": {},
                "compliance_passed": True,
                "estimated_cost_usd_str": "0.004000",
                "input_tokens": 100,
                "output_tokens": 50,
            }

    monkeypatch.setattr(
        "finintel.agents.worker.build_forensic_investigation_graph",
        lambda deps, checkpointer=None: _FinishGraph(deps),
    )
    worker_b = ForensicAgentWorker(
        store=store,
        repository=ParquetRepository(tmp_path),
        llm_adapter=ForensicLlmAdapter(provider="stub"),
        checkpointer=create_strict_memory_checkpointer(),
        budget_manager=mgr,
        lease_owner="worker-b",
    )
    res_b = asyncio.run(worker_b.execute_claimed_run(claimed_b))
    assert res_b == "COMPLETED"
    settled = store.get_budget_reservation(claimed_a.run_id)
    assert settled is not None and settled.status == "SETTLED"
    # Floor preserves attempt 1's 0.011 + attempt 2's 0.004 = 0.015!
    assert settled.actual_usd == Decimal("0.015000")


def test_medium_03_pdpl_erasure_redacts_cross_user_resumed_run_and_returns_thread_id() -> (
    None
):
    store = InMemoryForensicAgentStore()
    owner_uid = uuid4()
    resumer_uid = uuid4()
    run, created = store.create_on_demand_run(
        ticker="FPT",
        snapshot_id="snap_pdpl",
        as_of_date=date(2026, 3, 31),
        dedup_key="pdpl_cross_1",
        requested_by_user_id=owner_uid,
        trigger_event_id=None,
        include_pdf=False,
        hitl_enabled=True,
    )
    assert created
    store._runs[run.run_id] = replace(
        store._runs[run.run_id],
        status="COMPLETED",
        resume_payload_json={
            "action": "ADJUST_STRESS",
            "resumed_by_user_id": str(resumer_uid),
            "stress_overrides": {"scenario_name": "Kịch bản riêng của Ops"},
        },
        dossier_json={
            "human_stress_result": {
                "scenario_name": "Kịch bản riêng của Ops",
                "stressed_interest_coverage": 2.1,
            }
        },
    )

    erased_threads = store.erase_for_user(resumer_uid)
    assert run.thread_id in erased_threads
    after = store.get_run(run.run_id)
    assert after is not None
    assert after.resume_payload_json is None
    assert after.dossier_json is not None
    assert after.dossier_json["human_stress_result"]["scenario_name"] == "[ERASED]"


def test_medium_04_and_important_02_compose_hardening() -> None:
    dev_compose_text = (REPO_ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    assert "dev_agent_worker_pg_pass" not in dev_compose_text
    assert "dev_ducklake_ro_pg_pass" not in dev_compose_text
    assert "${FININTEL_AGENT_PG_PASSWORD:?" in dev_compose_text
    assert "${FININTEL_DUCKLAKE_RO_PASSWORD:?" in dev_compose_text

    vps_compose = yaml.safe_load(
        (REPO_ROOT / "docker-compose.vps-api.yml").read_text(encoding="utf-8")
    )
    assert (
        vps_compose["services"]["agent-worker"]["environment"][
            "FININTEL_REMOTE_LOCAL_CACHE"
        ]
        == "${FININTEL_REMOTE_LOCAL_CACHE:-0}"
    )
    assert (
        vps_compose["services"]["api"]["environment"]["FININTEL_REMOTE_LOCAL_CACHE"]
        == "${FININTEL_REMOTE_LOCAL_CACHE:-1}"
    )


def test_medium_05_abstention_domain_reason_code_and_router_scenario_sanitization() -> (
    None
):
    ledger: dict[str, Any] = {
        "ticker": "FPT",
        "as_of_date": "2026-03-31",
        "filing_ids": [],
        "metrics": {},
        "pdf_pages": {},
        "mandatory_abstentions": [],
    }
    bad_domain_draft = DraftForensicDossier(
        executive_summary_vi="Báo cáo đối chiếu dữ liệu định lượng hiện hành.",
        abstentions=[
            AbstentionItem(
                domain="credit.rating",
                reason_code="NOT_DISCLOSED",
                detail_vi="Chưa ghi nhận dữ liệu bổ sung.",
            )
        ],
    )
    rep1 = verify_draft_dossier(
        bad_domain_draft, evidence_ledger=ledger, run_as_of=date(2026, 3, 31)
    )
    assert not rep1.passed
    assert not rep1.compliance_passed

    bad_num_reason_draft = DraftForensicDossier(
        executive_summary_vi="Báo cáo đối chiếu dữ liệu định lượng hiện hành.",
        abstentions=[
            AbstentionItem(
                domain="fx_debt_exposure",
                reason_code="TARGET_99999",
                detail_vi="Chưa ghi nhận dữ liệu bổ sung.",
            )
        ],
    )
    rep2 = verify_draft_dossier(
        bad_num_reason_draft, evidence_ledger=ledger, run_as_of=date(2026, 3, 31)
    )
    assert not rep2.passed

    # Router sanitizes internal tokens in scenario_name on resume
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from finintel.agents.router import ResolvedSnapshotTicker, mount_agent_router
    from finintel.auth._store import ConsentDbRecord, InMemoryAppStore, SessionRecord
    from finintel.auth.dependencies import UserRole
    from finintel.auth.passwords import sha256_hex
    from finintel.auth.service import AuthService
    from finintel.domain.compliance import ConsentPurpose

    app = FastAPI()
    app_store = InMemoryAppStore()
    auth_service = AuthService(app_store)
    agent_store = InMemoryForensicAgentStore(app_store=app_store)
    app.state._app_store = app_store
    app.state._auth_service = auth_service
    uid = uuid4()
    now = datetime.now(UTC)
    email = "ops-san@finintel.test"
    app_store.create_user(
        user_id=uid,
        email=email,
        email_sha256=sha256_hex(email),
        display_name="ops",
        password_hash="not-used",
        role=UserRole.INTERNAL_OPS,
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
    raw_token = f"tok_san_{uuid4().hex}"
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
    mount_agent_router(
        app,
        agent_store=agent_store,
        snapshot_ticker_resolver=lambda _req, _t, _s: ResolvedSnapshotTicker(
            snapshot_id="snap_s1", as_of_date=date(2026, 3, 31)
        ),
    )
    run, _ = agent_store.create_on_demand_run(
        ticker="FPT",
        snapshot_id="snap_s1",
        as_of_date=date(2026, 3, 31),
        dedup_key="san_dk_1",
        requested_by_user_id=uid,
        trigger_event_id=None,
        include_pdf=False,
        hitl_enabled=True,
    )
    agent_store._runs[run.run_id] = replace(
        agent_store._runs[run.run_id], status="AWAITING_HUMAN"
    )
    client = TestClient(app)
    resp = client.post(
        f"/api/v4/agents/investigations/{run.run_id}/resume",
        headers={
            "Authorization": f"Bearer {raw_token}",
            "X-Requested-With": "FinIntel-Mobile",
            "Idempotency-Key": "idem-san-tok",
        },
        json={
            "action": "ADJUST_STRESS",
            "stress_overrides": {
                "scenario_name": "Sốc BS_TOTAL_ASSETS và Valkey quý 1",
                "interest_rate_shock_bps": 150,
            },
        },
    )
    assert resp.status_code == 202
    stored = agent_store.get_run(run.run_id)
    assert stored is not None and stored.resume_payload_json is not None
    stored_name = stored.resume_payload_json["stress_overrides"]["scenario_name"]
    assert "BS_TOTAL_ASSETS" not in stored_name
    assert "Valkey" not in stored_name


def test_low_pdf_render_mode_7_and_openai_o3_reasoning_kwargs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert _is_hidden_or_micro_span(
        {
            "size": 10.0,
            "alpha": 255,
            "color": 0,
            "render_mode": 7,
            "bbox": [10, 10, 100, 30],
        },
        page_rect=(0.0, 0.0, 600.0, 800.0),
    )

    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-o3")
    adapter = ForensicLlmAdapter(provider="openai")
    o3_model: Any = adapter._build_chat_model("openai", "o3-mini")
    assert getattr(o3_model, "reasoning", None) is None
    assert getattr(o3_model, "temperature", None) is None
