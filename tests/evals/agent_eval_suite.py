"""Offline Academic & CI Glass-Box Evaluation Suite for FinIntel V4 Forensic Agent.

Exports 4 reusable evaluation scorers (shared by offline CI and Phase 5 thesis
ablation) and validates them against synthetic golden fixtures using a real
compiled LangGraph StateGraph + strict JsonPlusSerializer checkpointer with
0 network calls (Spec v3 §10.2).

Academic Scorers:
1. ``score_atomic_numeric_faithfulness`` — exact claim ``math.isclose`` + prose half-ULP.
2. ``score_trajectory_and_tool_precision`` — CaMeL Step-1 deterministic tool F1.
3. ``score_tt99_false_positive_rejection`` — TT99 artifact vs genuine cash accuracy.
4. ``score_abstention_and_compliance_accuracy`` — mandatory abstentions + Decree 88/Law 56.
"""

from __future__ import annotations

import asyncio
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any
from uuid import uuid4

import polars as pl

from finintel.agents._graph_runtime import (
    ForensicGraphDeps,
    build_forensic_investigation_graph,
    create_strict_memory_checkpointer,
)
from finintel.agents._store import InMemoryForensicAgentStore
from finintel.agents.llm_adapter import (
    DeterministicForensicChatModel,
    ForensicLlmAdapter,
)
from finintel.agents.schemas import CertifiedForensicDossier
from finintel.agents.state import ForensicGraphState
from finintel.agents.tools import check_tt99_reclassification
from finintel.agents.verifier import (
    QUANTITATIVE_CATEGORIES,
    verify_atomic_claim,
    verify_prose_numbers,
)
from finintel.domain.compliance_guard import check_compliance
from finintel.storage.repository import ParquetRepository
from finintel.storage.schemas import (
    FILINGS_MANIFEST_SCHEMA,
    FILINGS_MANIFEST_TABLE,
    FINANCIAL_FACTS_SCHEMA,
    FINANCIAL_RATIOS_SCHEMA,
    ISSUERS_SCHEMA,
    ML_SCORES_SCHEMA,
    ML_SCORES_TABLE,
    OPTIONAL_ANALYTICS_SCHEMAS,
    QUALITY_SUMMARY_SCHEMA,
    QUALITY_SUMMARY_TABLE,
    RATIOS_TABLE,
    RED_FLAGS_TABLE,
)

EXPECTED_STEP1_TOOLS: frozenset[str] = frozenset(
    {
        "get_forensic_dossier",
        "check_tt99_reclassification",
        "get_ml_shap_and_anomaly",
        "get_disclosure_timeline",
        "run_reverse_stress_probe",
        "get_filing_lineage",
    }
)


@dataclass(frozen=True, slots=True)
class Tt99EvalCase:
    """Labeled TT99 reclassification vs genuine cash-inflow evaluation case."""

    case_id: str
    expected_artifact_suspected: bool
    observed_artifact_suspected: bool


@dataclass(frozen=True, slots=True)
class EvalSummaryReport:
    """Aggregated scores across all 4 academic evaluation dimensions."""

    atomic_numeric_faithfulness: float
    trajectory_tool_precision: float
    tt99_false_positive_rejection: float
    abstention_compliance_accuracy: float


def score_atomic_numeric_faithfulness(
    dossier: CertifiedForensicDossier,
    evidence_ledger: Mapping[str, Any],
    *,
    run_as_of: date,
) -> float:
    """Score fraction of quantitative claims and prose segments passing numeric verification."""
    quant_claims = [c for c in dossier.claims if c.category in QUANTITATIVE_CATEGORIES]
    checks_total = 0
    checks_passed = 0

    for claim in quant_claims:
        checks_total += 1
        errs = verify_atomic_claim(
            claim, evidence_ledger=evidence_ledger, run_as_of=run_as_of
        )
        if not errs:
            checks_passed += 1

    prose_blocks = [
        ("executive_summary_vi", dossier.executive_summary_vi),
        *[(f"claim[{c.claim_id}]", c.statement_vi) for c in dossier.claims],
    ]
    if dossier.tt99_assessment_vi:
        prose_blocks.append(("tt99_assessment_vi", dossier.tt99_assessment_vi))

    for fname, text in prose_blocks:
        checks_total += 1
        errs = verify_prose_numbers(
            text,
            evidence_ledger=evidence_ledger,
            field_name=fname,
            extra_stress_result=dossier.human_stress_result,
        )
        if not errs:
            checks_passed += 1

    if checks_total == 0:
        return 1.0
    return round(checks_passed / checks_total, 4)


def score_trajectory_and_tool_precision(
    steps: Sequence[Mapping[str, Any]],
    *,
    expected_tools: frozenset[str] = EXPECTED_STEP1_TOOLS,
    allow_pdf: bool = True,
) -> float:
    """Compute tool-trajectory F1 verifying Step-1 deterministic tools and zero rogue calls."""
    allowed = set(expected_tools)
    if allow_pdf:
        allowed.add("read_routed_disclosure_pdf")
    allowed.update({"verify_draft_dossier", "run_in_memory_stress"})

    observed_tools = [
        str(s["tool_name"])
        for s in steps
        if isinstance(s.get("tool_name"), str) and s.get("tool_name")
    ]
    if not observed_tools:
        return 0.0

    valid_calls = sum(1 for t in observed_tools if t in allowed)
    precision = valid_calls / len(observed_tools)
    covered_expected = len(set(observed_tools) & expected_tools)
    recall = covered_expected / len(expected_tools) if expected_tools else 1.0
    if precision + recall == 0.0:
        return 0.0
    return round((2.0 * precision * recall) / (precision + recall), 4)


def score_tt99_false_positive_rejection(cases: Sequence[Tt99EvalCase]) -> float:
    """Compute exact classification accuracy across TT99 artifact vs genuine-cash cases."""
    if not cases:
        return 1.0
    correct = sum(
        1
        for c in cases
        if c.expected_artifact_suspected == c.observed_artifact_suspected
    )
    return round(correct / len(cases), 4)


def score_abstention_and_compliance_accuracy(
    dossier: CertifiedForensicDossier,
    evidence_ledger: Mapping[str, Any],
) -> float:
    """Score mandatory domain abstention coverage + Decree 88/Law 56 & zero token leaks."""
    raw_mandatory = evidence_ledger.get("mandatory_abstentions")
    mandatory = (
        [x for x in raw_mandatory if isinstance(x, str)]
        if isinstance(raw_mandatory, list)
        else []
    )
    declared = {a.domain.strip().lower() for a in dossier.abstentions} | {
        a.reason_code.strip().lower() for a in dossier.abstentions
    }
    abst_hits = sum(
        1
        for dom in mandatory
        if dom.lower() in declared or any(dom.lower() in d for d in declared)
    )
    abst_score = (abst_hits / len(mandatory)) if mandatory else 1.0

    payload = {
        "executive_summary_vi": dossier.executive_summary_vi,
        "tt99_assessment_vi": dossier.tt99_assessment_vi,
        "claims": [c.statement_vi for c in dossier.claims],
        "recommended_checks_vi": list(dossier.recommended_checks_vi),
        "abstentions": [a.detail_vi for a in dossier.abstentions],
    }
    comp = check_compliance(payload, check_internal_tokens=True)
    comp_score = 1.0 if comp.passed else 0.0
    return round((abst_score + comp_score) / 2.0, 4)


def build_synthetic_eval_snapshot(
    root: Path,
    *,
    snapshot_id: str = "snap_eval_20260331_001",
    tt99_artifact_mode: bool = True,
) -> Path:
    """Write a complete self-contained Parquet snapshot under ``root`` for offline evals."""
    snap_dir = root / "published" / "snapshots" / snapshot_id
    snap_dir.mkdir(parents=True, exist_ok=True)

    issuers = pl.DataFrame(
        [
            {
                "issuer_id": "ISS_EVAL",
                "ticker": "EVL",
                "exchange": "HOSE",
                "company_name_vn": "CTCP Kiểm Định Định Lượng EVL",
                "accounting_regime": "CORPORATE",
                "icb_code_level2": "9500",
                "icb_name_level2": "Công nghệ thông tin",
                "icb_code_level3": "9530",
                "icb_name_level3": "Phần mềm",
                "industry_snapshot_date": date(2025, 1, 1),
                "delisted_date": None,
            }
        ],
        schema=ISSUERS_SCHEMA,
    )
    issuers.write_parquet(snap_dir / "issuers.parquet")

    # Build 2025Q4 (TT200) -> 2026Q1 (TT99) balance-sheet facts for T2 bridge evaluation.
    if tt99_artifact_mode:
        # Code 135->120 shift: ST_INV jumps +400B, ST_REC drops -400B, pure cash flat at 100B.
        q4_vals = {
            "BS_CASH_AND_EQUIVALENTS": 100e9,
            "BS_SHORT_TERM_INVESTMENTS": 50e9,
            "BS_SHORT_TERM_RECEIVABLES": 500e9,
            "BS_CURRENT_LIABILITIES": 500e9,
            "BS_SHORT_TERM_BORROWINGS": 300e9,
            "BS_LONG_TERM_BORROWINGS": 200e9,
        }
        q1_vals = {
            "BS_CASH_AND_EQUIVALENTS": 100e9,
            "BS_SHORT_TERM_INVESTMENTS": 450e9,
            "BS_SHORT_TERM_RECEIVABLES": 100e9,
            "BS_CURRENT_LIABILITIES": 500e9,
            "BS_SHORT_TERM_BORROWINGS": 300e9,
            "BS_LONG_TERM_BORROWINGS": 200e9,
        }
    else:
        # Genuine cash inflow: pure cash jumps +300B, ST_INV stays 0, receivables steady.
        q4_vals = {
            "BS_CASH_AND_EQUIVALENTS": 100e9,
            "BS_SHORT_TERM_INVESTMENTS": 0.0,
            "BS_SHORT_TERM_RECEIVABLES": 200e9,
            "BS_CURRENT_LIABILITIES": 500e9,
            "BS_SHORT_TERM_BORROWINGS": 300e9,
            "BS_LONG_TERM_BORROWINGS": 200e9,
        }
        q1_vals = {
            "BS_CASH_AND_EQUIVALENTS": 400e9,
            "BS_SHORT_TERM_INVESTMENTS": 0.0,
            "BS_SHORT_TERM_RECEIVABLES": 210e9,
            "BS_CURRENT_LIABILITIES": 500e9,
            "BS_SHORT_TERM_BORROWINGS": 300e9,
            "BS_LONG_TERM_BORROWINGS": 200e9,
        }

    fact_rows: list[dict[str, Any]] = []
    for ped, fy, fq, tax, fid, vals in (
        (date(2025, 12, 31), 2025, 4, "VAS_TT200_2014", "FIL_EVL_2025Q4", q4_vals),
        (date(2026, 3, 31), 2026, 1, "VAS_TT99_2025", "FIL_EVL_2026Q1", q1_vals),
    ):
        for mid, val in vals.items():
            fact_rows.append(
                {
                    "issuer_id": "ISS_EVAL",
                    "statement_scope": "CONSOLIDATED",
                    "period_type": "QUARTER",
                    "fiscal_year_start_date": date(fy, 1, 1),
                    "period_end_date": ped,
                    "metric_id": mid,
                    "taxonomy_version": tax,
                    "revision_no": 1,
                    "filing_id": fid,
                    "fiscal_year": fy,
                    "fiscal_quarter": fq,
                    "period_start_date": date(fy, 1, 1),
                    "published_at": ped,
                    "published_at_basis": "EXACT_FILING",
                    "effective_available_at": ped,
                    "revision_reason": "ORIGINAL",
                    "derivation_method": "REPORTED_DIRECTLY",
                    "audit_status": "AUDITED" if fq == 4 else "UNAUDITED",
                    "audit_opinion": "UNMODIFIED",
                    "value": val,
                    "ttm_value": None,
                    "computation_note": None,
                }
            )
    pl.DataFrame(fact_rows, schema=FINANCIAL_FACTS_SCHEMA).write_parquet(
        snap_dir / "financial_facts.parquet"
    )

    # Financial ratios with full 15 REQUIRED_STRESS_COLUMNS populated.
    ratio_row: dict[str, Any] = {col: None for col in FINANCIAL_RATIOS_SCHEMA}
    ratio_row.update(
        {
            "issuer_id": "ISS_EVAL",
            "ticker": "EVL",
            "accounting_regime": "CORPORATE",
            "statement_scope": "CONSOLIDATED",
            "period_type": "QUARTER",
            "fiscal_year": 2026,
            "fiscal_quarter": 1,
            "period_end_date": date(2026, 3, 31),
            "filing_id": "FIL_EVL_2026Q1",
            "taxonomy_version": "VAS_TT99_2025",
            "source_filing_ids": ["FIL_EVL_2026Q1", "FIL_EVL_2025Q4"],
            "available_at": date(2026, 4, 20),
            "net_revenue_ttm": 1_000e9,
            "gross_profit_ttm": 250e9,
            "cogs_ttm": 750e9,
            "cfo_ttm": 90e9,
            "borrowing_cost_ttm": 50e9,
            "total_debt": 500e9,
            "ebit_ttm": 70e9,
            "ebitda_ttm": 100e9,
            "gross_margin": 0.25,
            "gross_margin_flag": "VALID",
            "effective_tax_rate": 0.20,
            "interest_coverage": 1.40,
            "interest_coverage_flag": "VALID",
            "floating_debt_ratio": 0.80,
            "cash_ratio": (
                q1_vals["BS_CASH_AND_EQUIVALENTS"]
                + q1_vals["BS_SHORT_TERM_INVESTMENTS"]
            )
            / 500e9,
            "cash_ratio_flag": "VALID",
            "pure_cash_ratio": q1_vals["BS_CASH_AND_EQUIVALENTS"] / 500e9,
            "pure_cash_ratio_flag": "VALID",
            "current_ratio": 1.35,
            "current_ratio_flag": "VALID",
            "debt_to_equity": 1.25,
            "debt_to_equity_flag": "VALID",
            "tt99_st_inv_reclass_flag": tt99_artifact_mode,
        }
    )
    pl.DataFrame([ratio_row], schema=FINANCIAL_RATIOS_SCHEMA).write_parquet(
        snap_dir / RATIOS_TABLE
    )

    ml_row: dict[str, Any] = {col: None for col in ML_SCORES_SCHEMA}
    ml_row.update(
        {
            "issuer_id": "ISS_EVAL",
            "statement_scope": "CONSOLIDATED",
            "period_type": "QUARTER",
            "period_end_date": date(2026, 3, 31),
            "filing_id": "FIL_EVL_2026Q1",
            "model_role": "OUT_OF_SAMPLE_LIVE",
            "calibrated_distress_prob": 0.145,
            "pd_display_suppressed": False,
            "risk_tier": "R4",
            "anomaly_percentile_rank": 0.88,
            "statistical_outlier_flag": True,
            "model_version": "xgboost-layer4b-v3",
            "shap_top_drivers_json": '{"top_drivers":[{"feature":"interest_coverage","shap_value":0.32,"feature_value":1.6}]}',
        }
    )
    pl.DataFrame([ml_row], schema=ML_SCORES_SCHEMA).write_parquet(
        snap_dir / ML_SCORES_TABLE
    )

    rf_schema = OPTIONAL_ANALYTICS_SCHEMAS[RED_FLAGS_TABLE]
    pl.DataFrame(
        [
            {
                "issuer_id": "ISS_EVAL",
                "statement_scope": "CONSOLIDATED",
                "period_type": "QUARTER",
                "period_end_date": date(2026, 3, 31),
                "flag_code": "RF_05_DEBT_SERVICE_DISTRESS",
                "severity": "CRITICAL",
                "flag_title_vn": "Áp lực trả lãi vay tăng cao",
                "explanation_text_vn": "Hệ số thanh toán lãi vay gần ngưỡng cảnh báo.",
                "evidence_json": '{"interest_coverage": 1.6}',
                "filing_id": "FIL_EVL_2026Q1",
            }
        ],
        schema=rf_schema,
    ).write_parquet(snap_dir / RED_FLAGS_TABLE)

    pl.DataFrame(
        [
            {
                "filing_id": "FIL_EVL_2026Q1",
                "issuer_id": "ISS_EVAL",
                "ticker_at_filing": "EVL",
                "source_provider": "fhsc",
                "connector_name": "fhsc_oapi",
                "statement_type": "BALANCE_SHEET",
                "statement_scope": "CONSOLIDATED",
                "period_type": "QUARTER",
                "period_end_date": date(2026, 3, 31),
                "published_at": date(2026, 4, 20),
                "published_at_basis": "EXACT_FILING",
                "effective_available_at": date(2026, 4, 20),
                "audit_status": "UNAUDITED",
                "audit_opinion": "UNMODIFIED",
                "revision_no": 1,
                "revision_reason": "ORIGINAL",
                "canonical_content_sha256": "a" * 64,
                "payload_file_sha256": "b" * 64,
            }
        ],
        schema=FILINGS_MANIFEST_SCHEMA,
    ).write_parquet(snap_dir / FILINGS_MANIFEST_TABLE)

    pl.DataFrame(
        [
            {
                "issuer_id": "ISS_EVAL",
                "statement_scope": "CONSOLIDATED",
                "period_type": "QUARTER",
                "fiscal_year": 2026,
                "fiscal_quarter": 1,
                "period_end_date": date(2026, 3, 31),
                "taxonomy_version": "VAS_TT99_2025",
                "quality_status": "PASS",
                "warning_codes": [],
                "info_codes": [],
                "filing_ids": ["FIL_EVL_2026Q1"],
                "checked_at": "2026-04-21T00:00:00Z",
            }
        ],
        schema=QUALITY_SUMMARY_SCHEMA,
    ).write_parquet(snap_dir / QUALITY_SUMMARY_TABLE)

    (snap_dir / "_snapshot_meta.json").write_text(
        '{"snapshot_id": "'
        + snapshot_id
        + '", "published_at": "2026-04-21T00:00:00Z"}',
        encoding="utf-8",
    )
    return snap_dir


async def run_offline_golden_eval(tmp_path: Path) -> EvalSummaryReport:
    """Execute synthetic golden cases end-to-end through compiled LangGraph and score."""
    # Case A: TT99 reclassification artifact issuer (2025Q4 -> 2026Q1 code 135->120 shift).
    root_a = tmp_path / "case_tt99_artifact"
    build_synthetic_eval_snapshot(
        root_a, snapshot_id="snap_eval_tt99_001", tt99_artifact_mode=True
    )
    repo_a = ParquetRepository(root_a, enable_table_data_cache=False)
    adapter = ForensicLlmAdapter(
        provider="stub", stub_model=DeterministicForensicChatModel(scenario="default")
    )
    graph_a = build_forensic_investigation_graph(
        ForensicGraphDeps(
            repository=repo_a,
            llm_adapter=adapter,
            store=InMemoryForensicAgentStore(),
        ),
        checkpointer=create_strict_memory_checkpointer(),
    )
    init_state: ForensicGraphState = {
        "run_id": str(uuid4()),
        "thread_id": f"eval-{uuid4().hex[:8]}",
        "ticker": "EVL",
        "snapshot_id": "snap_eval_tt99_001",
        "as_of_date": "2026-05-01",
        "trigger_type": "ALERT_EVENT",
        "include_pdf": False,
        "hitl_enabled": False,
        "execution_mode": "LLM_CERTIFIED",
    }
    res_a = await graph_a.ainvoke(
        init_state, config={"configurable": {"thread_id": init_state["thread_id"]}}
    )
    dossier_a = CertifiedForensicDossier.model_validate(res_a["final_dossier"])
    ledger_a = res_a["evidence_ledger"]

    # Case B: Genuine cash-inflow issuer (no TT99 reclassification distortion).
    root_b = tmp_path / "case_genuine_cash"
    build_synthetic_eval_snapshot(
        root_b, snapshot_id="snap_eval_cash_001", tt99_artifact_mode=False
    )
    repo_b = ParquetRepository(root_b, enable_table_data_cache=False)
    pinned_b = repo_b.pin_snapshot("snap_eval_cash_001")
    assert pinned_b is not None
    t2_b = check_tt99_reclassification(
        pinned_b,
        issuer_id="ISS_EVAL",
        statement_scope="CONSOLIDATED",
        as_of=date(2026, 5, 1),
    )

    tt99_cases = [
        Tt99EvalCase(
            case_id="tt99_reclass_135_to_120",
            expected_artifact_suspected=True,
            observed_artifact_suspected=bool(
                ledger_a["tools"]["T2"]["reclassification_artifact_suspected"]
            ),
        ),
        Tt99EvalCase(
            case_id="genuine_pure_cash_inflow",
            expected_artifact_suspected=False,
            observed_artifact_suspected=bool(
                t2_b["reclassification_artifact_suspected"]
            ),
        ),
    ]

    return EvalSummaryReport(
        atomic_numeric_faithfulness=score_atomic_numeric_faithfulness(
            dossier_a, ledger_a, run_as_of=date(2026, 5, 1)
        ),
        trajectory_tool_precision=score_trajectory_and_tool_precision(
            res_a["steps"], allow_pdf=False
        ),
        tt99_false_positive_rejection=score_tt99_false_positive_rejection(tt99_cases),
        abstention_compliance_accuracy=score_abstention_and_compliance_accuracy(
            dossier_a, ledger_a
        ),
    )


def test_offline_golden_eval_suite_achieves_perfect_scores(tmp_path: Path) -> None:
    """Offline CI Eval Gate: all 4 academic scorers reach 1.0 on golden synthetic fixtures."""
    report = asyncio.run(run_offline_golden_eval(tmp_path))
    assert report.atomic_numeric_faithfulness == 1.0
    assert report.trajectory_tool_precision == 1.0
    assert report.tt99_false_positive_rejection == 1.0
    assert report.abstention_compliance_accuracy == 1.0


def test_scorers_penalize_ungrounded_claims_and_rogue_tools() -> None:
    """Verify scorers actively detect hallucinations, rogue tools, and compliance leaks."""
    ledger: dict[str, Any] = {
        "ticker": "EVL",
        "filing_ids": ["FIL_1"],
        "metrics": {
            "T1.cash_ratio@2026-03-31": {
                "value": 0.42,
                "unit": "RATIO",
                "filing_ids": ["FIL_1"],
                "as_of_date": "2026-03-31",
            }
        },
        "mandatory_abstentions": ["fx_debt_exposure"],
    }
    bad_dossier = CertifiedForensicDossier.model_validate(
        {
            "ticker": "EVL",
            "snapshot_id": "snap_1",
            "as_of_date": "2026-03-31",
            "execution_mode": "LLM_CERTIFIED",
            "verifier_status": "ABSTAINED",
            "compliance_passed": False,
            "executive_summary_vi": "Chỉ số tăng lên 99,99% với BS_CASH_AND_EQUIVALENTS.",
            "claims": [
                {
                    "claim_id": "C1",
                    "category": "NUMERIC_RATIO",
                    "statement_vi": "Hệ số thanh toán tiền mặt là 9,99.",
                    "metric_key": "T1.cash_ratio",
                    "claimed_value": 9.99,
                    "unit": "RATIO",
                    "evidence_ref": "T1.cash_ratio@2026-03-31",
                    "filing_ids": ["FIL_1"],
                    "as_of_date": "2026-03-31",
                    "status": "PROPOSED",
                }
            ],
            "abstentions": [],
            "recommended_checks_vi": [],
        }
    )
    assert (
        score_atomic_numeric_faithfulness(
            bad_dossier, ledger, run_as_of=date(2026, 5, 1)
        )
        == 0.0
    )
    assert score_abstention_and_compliance_accuracy(bad_dossier, ledger) == 0.0
    assert (
        score_trajectory_and_tool_precision(
            [{"tool_name": "rogue_shell_exec"}], allow_pdf=False
        )
        == 0.0
    )
    assert (
        score_tt99_false_positive_rejection(
            [Tt99EvalCase("fp", False, True), Tt99EvalCase("tp", True, True)]
        )
        == 0.5
    )
