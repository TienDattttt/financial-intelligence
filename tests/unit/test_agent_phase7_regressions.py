"""Regression tests for Phase 7A/7B live-PG, Windows loop, escalation, and abstention fixes."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import uuid4

import asyncio
import json
import pytest
from langchain_core.messages import HumanMessage

from finintel.agents._graph_helpers import build_investigator_messages
from finintel.agents._graph_runtime import run_with_psycopg_loop
from finintel.agents._store import InMemoryForensicAgentStore
from finintel.agents.budget import estimate_llm_cost_usd
from finintel.agents.llm_adapter import (
    DeterministicForensicChatModel,
    ForensicLlmAdapter,
    ProviderCircuitBreaker,
)
from finintel.agents.pdf_router import run_isolated_pdf_subprocess
from finintel.agents.schemas import DraftForensicDossier
from finintel.agents.verifier import (
    build_deterministic_dossier,
    humanize_abstention_detail_vi,
)


def test_abstention_detail_vi_uses_clean_vietnamese_without_raw_enum_tokens() -> None:
    """Machine keys remain in domain/reason_code; detail_vi uses humanized Vietnamese."""
    raw_tokens = (
        "fx_debt_exposure",
        "corporate_bond_signals",
        "merton_dtd",
        "SCANNED_PDF_PII_POLICY",
        "PDF_UNAVAILABLE",
    )
    for dom, reason in (
        ("fx_debt_exposure", "NOT_DISCLOSED"),
        ("corporate_bond_signals", "PORT_DATA_ABSENT"),
        ("merton_dtd", "NOT_DISCLOSED"),
        ("disclosure_pdf", "SCANNED_PDF_PII_POLICY"),
        ("disclosure_pdf", "PDF_UNAVAILABLE"),
    ):
        detail = humanize_abstention_detail_vi(dom, reason)
        assert detail.strip()
        for tok in raw_tokens:
            assert tok not in detail, f"Raw token {tok!r} leaked into {detail!r}"

    ledger = {
        "ticker": "FPT",
        "as_of_date": "2026-09-30",
        "filing_ids": ["FIL_1"],
        "metrics": {},
        "tools": {"T2": {}, "T3": {}, "T5": {}},
        "mandatory_abstentions": [
            "fx_debt_exposure",
            "corporate_bond_signals",
            "merton_dtd",
        ],
    }
    det = build_deterministic_dossier(
        ticker="FPT",
        snapshot_id="snap_reg_01",
        as_of_date=date(2026, 9, 30),
        evidence_ledger=ledger,
        execution_mode="DETERMINISTIC_ONLY",
        verifier_status="ABSTAINED",
    )
    assert {a.domain for a in det.abstentions} == {
        "fx_debt_exposure",
        "corporate_bond_signals",
        "merton_dtd",
    }
    for abst in det.abstentions:
        for tok in raw_tokens:
            assert tok not in abst.detail_vi

    stub = DeterministicForensicChatModel()
    draft = stub._build_draft_dossier(
        DraftForensicDossier,
        ledger,
        {"abstain_reason": "SCANNED_PDF_PII_POLICY"},
        call_idx=1,
    )
    assert isinstance(draft, DraftForensicDossier)
    assert any(a.reason_code == "SCANNED_PDF_PII_POLICY" for a in draft.abstentions)
    for abst in draft.abstentions:
        for tok in raw_tokens:
            assert tok not in abst.detail_vi


def test_in_memory_escalation_patch_preserves_resolution_note_on_close() -> None:
    """PATCH CLOSED with resolution_note=None preserves prior ACKNOWLEDGED note."""
    store = InMemoryForensicAgentStore()
    ops_uid = uuid4()
    esc, created = store.upsert_ops_escalation(
        run_id=uuid4(),
        ticker="HPG",
        snapshot_id="snap_reg_01",
        approved_by_user_id=ops_uid,
        approved_by_role="INTERNAL_OPS",
        category="TT99_DISTORTION",
        summary_vi="Kiểm tra phân loại TT99.",
        evidence_refs=["T2.current.cash_ratio_gap@2026-09-30"],
    )
    assert created is True
    note = "Đã đối chiếu BCTC hợp nhất quý 3."
    acked = store.patch_escalation(
        escalation_id=esc.escalation_id,
        status="ACKNOWLEDGED",
        resolution_note=note,
        resolved_by_user_id=ops_uid,
    )
    assert acked is not None and acked.resolution_note == note

    closed = store.patch_escalation(
        escalation_id=esc.escalation_id,
        status="CLOSED",
        resolution_note=None,
        resolved_by_user_id=ops_uid,
    )
    assert closed is not None
    assert closed.status == "CLOSED"
    assert closed.resolution_note == note


def test_pdf_subprocess_runs_under_psycopg_compatible_event_loop(
    tmp_path: Path,
) -> None:
    """Isolated PDF subprocess succeeds under SelectorEventLoop on Windows (psycopg compat)."""
    bad_file = tmp_path / "invalid.pdf"
    bad_file.write_bytes(b"NOT_A_PDF_HEADER")
    result = run_with_psycopg_loop(run_isolated_pdf_subprocess(bad_file))
    assert result["ok"] is False
    assert result["error_code"] == "PDF_INVALID_MAGIC"


def test_openai_compatible_groq_adapter_config_failover_and_pricing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """OpenAI-compatible base_url (Groq) resolves GROQ_API_KEY, chat completions, low effort, and same-provider failover."""
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test_dummy_key")
    monkeypatch.setenv(
        "FININTEL_AGENT_OPENAI_BASE_URL", "https://api.groq.com/openai/v1"
    )
    monkeypatch.delenv("FININTEL_AGENT_OPENAI_USE_RESPONSES_API", raising=False)
    monkeypatch.delenv("FININTEL_AGENT_OPENAI_REASONING_EFFORT", raising=False)

    captured: dict[str, Any] = {}

    class _FakeChatOpenAI:
        def __init__(self, **kwargs: Any) -> None:
            captured.update(kwargs)

    import langchain_openai

    monkeypatch.setattr(langchain_openai, "ChatOpenAI", _FakeChatOpenAI)

    adapter = ForensicLlmAdapter(
        provider="openai",
        primary_model="openai/gpt-oss-120b",
        failover_model="openai/gpt-oss-20b",
    )
    assert adapter.has_configured_credentials() is True
    adapter._build_chat_model("openai", "openai/gpt-oss-120b")
    assert captured["base_url"] == "https://api.groq.com/openai/v1"
    assert captured["use_responses_api"] is False
    assert "store" not in captured
    assert captured["reasoning_effort"] == "low"
    assert adapter._candidate_chain(use_escalation=False) == [
        ("openai", "openai/gpt-oss-120b"),
        ("openai", "openai/gpt-oss-20b"),
    ]

    # Same-provider model failover succeeds without tripping provider circuit breaker.
    cb = ProviderCircuitBreaker(valkey_url="", failure_threshold=1, open_seconds=120.0)
    calls: list[str] = []

    def _factory(prov: str, mid: str) -> Any:
        calls.append(f"{prov}:{mid}")
        if mid == "openai/gpt-oss-120b":
            return DeterministicForensicChatModel(
                scenario="provider_error", model_id=mid
            )
        return DeterministicForensicChatModel(scenario="default", model_id=mid)

    failover_adapter = ForensicLlmAdapter(
        provider="openai",
        primary_model="openai/gpt-oss-120b",
        failover_model="openai/gpt-oss-20b",
        circuit_breaker=cb,
        model_factory=_factory,
    )
    res = asyncio.run(
        failover_adapter.invoke_structured(
            DraftForensicDossier,
            [HumanMessage(content="<evidence_ledger_json>{}</evidence_ledger_json>")],
        )
    )
    assert calls == ["openai:openai/gpt-oss-120b", "openai:openai/gpt-oss-20b"]
    assert res.model_id == "openai/gpt-oss-20b"
    assert cb.is_open("openai") is False
    assert estimate_llm_cost_usd(
        model_id="openai/gpt-oss-120b", input_tokens=1_000_000, output_tokens=1_000_000
    ) == Decimal("0.750000")
    assert estimate_llm_cost_usd(
        model_id="openai/gpt-oss-20b", input_tokens=1_000_000, output_tokens=1_000_000
    ) == Decimal("0.375000")


def test_build_investigator_messages_compacts_repeated_filing_ids_without_mutating_state() -> (
    None
):
    """Prompt compactor strips repeated per-metric filing_ids UUID arrays while preserving full state ledger."""
    fids = [f"00000000-0000-5000-8000-{i:012d}" for i in range(24)]
    metrics = {
        f"T1.metric_{i}@2026-09-30": {
            "value": round(0.1 * (i + 1), 4),
            "unit": "RATIO",
            "as_of_date": "2026-09-30",
            "filing_ids": list(fids),
        }
        for i in range(60)
    }
    ledger = {
        "ticker": "HBC",
        "issuer_id": "ISS_HBC",
        "company_name_vn": "HBC Corp",
        "accounting_regime": "TT99",
        "snapshot_id": "snap_compact_1",
        "as_of_date": "2026-09-30",
        "filing_ids": list(fids),
        "mandatory_abstentions": ["fx_debt_exposure"],
        "stress_inputs": {"ebit_ttm": 100.0},
        "metrics": metrics,
        "tools": {
            "T1": {
                "latest_filing_id": fids[-1],
                "ratios": {"cash_ratio": 0.1},
                "source_filing_ids": list(fids),
                "red_flags": [
                    {"flag_code": "RF_1", "triggered": True, "name_vi": "Cảnh báo"}
                ],
            },
            "T2": {"reclassification_artifact_suspected": True},
            "T4": {
                "leading_events": [{"title": f"Sự kiện {i}" * 30} for i in range(20)],
                "regulatory_events": [],
            },
            "T6": {
                "quality_summary": {"grade": "A"},
                "filings": [{"id": f} for f in fids],
            },
        },
    }
    raw_len = len(json.dumps(ledger, ensure_ascii=False))
    state: Any = {"evidence_ledger": ledger, "verification_errors": []}
    msgs = build_investigator_messages(state)
    human_text = str(msgs[1].content)
    assert len(human_text) < raw_len * 0.25
    assert "stress_inputs" not in human_text
    assert fids[-1] in human_text
    # Original state evidence_ledger remains completely unmutated for Symbolic Certifier & HITL.
    assert len(ledger["filing_ids"]) == 24
    assert "stress_inputs" in ledger
    assert len(ledger["metrics"]["T1.metric_0@2026-09-30"]["filing_ids"]) == 24
