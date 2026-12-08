"""Regression tests for Phase 7A/7B live-PG, Windows loop, escalation, and abstention fixes."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from uuid import uuid4

from finintel.agents._graph_runtime import run_with_psycopg_loop
from finintel.agents._store import InMemoryForensicAgentStore
from finintel.agents.llm_adapter import DeterministicForensicChatModel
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
