"""Unit tests for Task 6: GATE-ML-5 V2.1 contract and --publish-only audit wiring."""

from __future__ import annotations

import ast
import importlib
import inspect
import json
import textwrap
from datetime import date
from pathlib import Path
from typing import Any, cast

import numpy as np
import polars as pl
import pytest

from finintel.ml.supervised.rating_scale import (
    RISK_TIER_LABELS,
    evaluate_gate_ml_5,
)


def _year_entry(
    counts: dict[str, int], *, include_reliability: bool = True
) -> dict[str, Any]:
    total = max(1, sum(counts.values()))
    models = {
        m: {
            "roc_auc": 0.80,
            "pr_auc": 0.25,
            "brier_score": 0.02,
            "brier_skill_score": 0.10,
            "recall_at_top_5_percent": 0.30,
            "recall_at_top_10_percent": 0.50,
        }
        for m in ("Baseline_1_AltmanZ", "Baseline_2_Logit", "XGBoost")
    }
    test_block: dict[str, Any] = {
        "common_sample_count": total,
        "positive_count": max(1, total // 20),
        "unique_positive_issuers": max(1, total // 40),
        "models": models,
    }
    if include_reliability:
        test_block["risk_tier_reliability"] = {
            "tiers": [
                {
                    "risk_tier": tier,
                    "count": counts.get(tier, 0),
                    "share": counts.get(tier, 0) / total,
                }
                for tier in RISK_TIER_LABELS
            ],
            "is_monotone_non_decreasing": True,
        }
    return {
        "oof_strategy": "PURGED_TEMPORAL_OOF",
        "platt_slope": 1.2,
        "test": test_block,
    }


def _pooled_reliability(*, monotone: bool) -> dict[str, Any]:
    rates = (
        [0.008, 0.015, 0.032, 0.075, 0.220]
        if monotone
        else [0.020, 0.011, 0.035, 0.080, 0.200]
    )
    return {
        "tiers": [
            {
                "risk_tier": tier,
                "count": 200,
                "positive_count": max(1, int(round(200 * rate))),
                "empirical_event_rate": rate,
            }
            for tier, rate in zip(RISK_TIER_LABELS, rates, strict=True)
        ],
        "is_monotone_non_decreasing": monotone,
    }


def _wf_payload(
    counts_by_year: dict[str, dict[str, int]],
    *,
    monotone: bool = True,
    include_reliability: bool = True,
    include_precomputed_audit: bool = False,
) -> dict[str, Any]:
    per_year = {
        yr: _year_entry(counts, include_reliability=include_reliability)
        for yr, counts in counts_by_year.items()
    }
    pooled = _pooled_reliability(monotone=monotone)
    payload: dict[str, Any] = {
        "evaluated_years": [int(yr) for yr in counts_by_year],
        "skipped_year_reasons": {"2021": "insufficient_positives"},
        "per_year": per_year,
        "pooled_oos_cluster_bootstrap": {
            m: {"ci95": {"roc_auc": [0.70, 0.88]}}
            for m in ("Baseline_1_AltmanZ", "Baseline_2_Logit", "XGBoost")
        },
        "pooled_oos_risk_tier_reliability": pooled,
    }
    if include_precomputed_audit:
        all_non_empty = all(
            counts.get("R1", 0) > 0 for counts in counts_by_year.values()
        )
        payload["tier_occupancy_audit"] = {
            "pooled_is_monotone_non_decreasing": monotone,
            "all_years_r1_non_empty": all_non_empty if include_reliability else None,
            "min_r1_share_across_years": 0.45 if all_non_empty else 0.0,
            "per_year_r1_counts": {
                yr: counts.get("R1", 0) for yr, counts in counts_by_year.items()
            },
            "empty_r1_years": [
                yr for yr, counts in counts_by_year.items() if counts.get("R1", 0) <= 0
            ],
            "empty_tier_years": {tier: [] for tier in RISK_TIER_LABELS},
            "evaluated_year_count": len(counts_by_year) if include_reliability else 0,
        }
    return payload


def _psi_payload(
    *,
    mean_psi: object = 0.042,
    psi_gt_025: list[str] | None = None,
    feature_count: int = 28,
    feature_drift_as_list: bool = False,
    tt99_mrm_gate: dict[str, Any] | None = None,
) -> dict[str, Any]:
    names = [f"feat_{idx}" for idx in range(feature_count)]
    if feature_count >= 1 and psi_gt_025:
        names[0] = psi_gt_025[0]
    drift: dict[str, Any] | list[dict[str, Any]]
    if feature_drift_as_list:
        drift = [{"feature": name, "psi": 0.02} for name in names]
    else:
        drift = {name: {"psi": 0.02} for name in names}
    report: dict[str, Any] = {
        "mean_feature_psi": mean_psi,
        "features_psi_gt_0_25": list(psi_gt_025 or []),
        "feature_drift": drift,
        "score_drift": {"score_psi": 0.0188, "r4_r5_share_delta": 0.005},
    }
    if tt99_mrm_gate is not None:
        report["tt99_mrm_gate"] = tt99_mrm_gate
    return report


def _ready_ga_advisory_gate() -> dict[str, Any]:
    return {
        "verdict": "READY_FOR_GA",
        "shadow_mode_active": False,
        "auto_promote_allowed": True,
        "market_regime_advisory": True,
        "market_advisory_features": ["excess_return_12m"],
        "breached_psi_features": [],
        "breached_missing_features": [],
        "active_missing_psi_features": [],
        "non_finite_features": [],
    }


def test_gate_ml_5_passes_with_market_advisory_and_fails_on_empty_r1_or_drift_breach() -> (
    None
):
    """evaluate_gate_ml_5 passes READY_FOR_GA + market advisory, fails Empty-R1/DRIFT_BREACH/non-monotone, and supports legacy fallback."""
    ok_counts = {
        "2022": {"R1": 500, "R2": 200, "R3": 100, "R4": 50, "R5": 30},
        "2023": {"R1": 480, "R2": 210, "R3": 110, "R4": 55, "R5": 35},
        "2024": {"R1": 510, "R2": 195, "R3": 105, "R4": 48, "R5": 32},
        "2025": {"R1": 490, "R2": 205, "R3": 100, "R4": 52, "R5": 38},
    }
    wf_ex_ok = _wf_payload(ok_counts, monotone=True, include_precomputed_audit=False)
    wf_exp_ok = _wf_payload(ok_counts, monotone=True)
    prod_oof_ok = _pooled_reliability(monotone=True)
    psi_advisory = _psi_payload(
        mean_psi=0.042,
        psi_gt_025=["excess_return_12m"],
        feature_count=28,
        tt99_mrm_gate=_ready_ga_advisory_gate(),
    )

    # (a) V2.1 pass with READY_FOR_GA + market_regime_advisory=True (excess_return_12m > 0.25)
    passed, audit = evaluate_gate_ml_5(wf_ex_ok, wf_exp_ok, prod_oof_ok, psi_advisory)
    assert passed is True
    assert audit["pass"] is True
    assert audit["pooled_monotone_ok"] is True
    assert audit["rel_b1_ok"] is True
    assert audit["rel_b2_ok"] is True
    assert audit["rel_oof_ok"] is True
    assert audit["all_years_r1_non_empty"] is True
    assert audit["tt99_psi_ok"] is True
    assert audit["tt99_verdict"] == "READY_FOR_GA"
    assert audit["mean_feature_psi"] == pytest.approx(0.042)
    assert audit["features_psi_gt_0_25_count"] == 1
    assert audit["feature_count"] == 28
    assert audit["tier_occupancy_audit"]["evaluated_year_count"] == 4

    # Reuses existing tier_occupancy_audit when already present.
    wf_ex_pre = _wf_payload(ok_counts, monotone=True, include_precomputed_audit=True)
    passed_pre, audit_pre = evaluate_gate_ml_5(
        wf_ex_pre, wf_exp_ok, prod_oof_ok, psi_advisory
    )
    assert passed_pre is True
    assert audit_pre["all_years_r1_non_empty"] is True

    # (b) Fails when year 2023 has R1 == 0
    empty_r1_counts = {
        **ok_counts,
        "2023": {"R1": 0, "R2": 690, "R3": 110, "R4": 55, "R5": 35},
    }
    wf_ex_empty = _wf_payload(empty_r1_counts, monotone=True)
    passed_r1, audit_r1 = evaluate_gate_ml_5(
        wf_ex_empty, wf_exp_ok, prod_oof_ok, psi_advisory
    )
    assert passed_r1 is False
    assert audit_r1["pass"] is False
    assert audit_r1["all_years_r1_non_empty"] is False
    assert audit_r1["tier_occupancy_audit"]["empty_r1_years"] == ["2023"]
    assert audit_r1["pooled_monotone_ok"] is True
    assert audit_r1["tt99_psi_ok"] is True

    # (c) Fails on DRIFT_BREACH or any blocking breach list
    psi_breach = _psi_payload(
        mean_psi=0.08,
        psi_gt_025=["roa"],
        feature_count=28,
        tt99_mrm_gate={
            "verdict": "DRIFT_BREACH",
            "breached_psi_features": ["roa"],
            "breached_missing_features": [],
            "active_missing_psi_features": [],
            "non_finite_features": [],
        },
    )
    passed_b, audit_b = evaluate_gate_ml_5(wf_ex_ok, wf_exp_ok, prod_oof_ok, psi_breach)
    assert passed_b is False
    assert audit_b["tt99_psi_ok"] is False
    assert audit_b["tt99_verdict"] == "DRIFT_BREACH"

    for blocker_key in (
        "breached_psi_features",
        "breached_missing_features",
        "active_missing_psi_features",
        "non_finite_features",
    ):
        gate_partial = _ready_ga_advisory_gate()
        gate_partial[blocker_key] = ["merton_dtd"]
        psi_blk = _psi_payload(tt99_mrm_gate=gate_partial)
        blk_pass, blk_audit = evaluate_gate_ml_5(
            wf_ex_ok, wf_exp_ok, prod_oof_ok, psi_blk
        )
        assert blk_pass is False
        assert blk_audit["tt99_psi_ok"] is False

    # (d) Fails when Branch 2 or prod_oof_rel is non-monotone; passes in publish-only (None)
    wf_exp_bad = _wf_payload(ok_counts, monotone=False)
    p_b2, a_b2 = evaluate_gate_ml_5(wf_ex_ok, wf_exp_bad, prod_oof_ok, psi_advisory)
    assert p_b2 is False
    assert a_b2["pooled_monotone_ok"] is False
    assert a_b2["rel_b1_ok"] is True
    assert a_b2["rel_b2_ok"] is False

    oof_bad = _pooled_reliability(monotone=False)
    p_oof, a_oof = evaluate_gate_ml_5(wf_ex_ok, wf_exp_ok, oof_bad, psi_advisory)
    assert p_oof is False
    assert a_oof["pooled_monotone_ok"] is False
    assert a_oof["rel_oof_ok"] is False

    p_po, a_po = evaluate_gate_ml_5(wf_ex_ok, None, None, psi_advisory)
    assert p_po is True
    assert a_po["pooled_monotone_ok"] is True
    assert a_po["rel_b2_ok"] is None
    assert a_po["rel_oof_ok"] is None

    wf_ex_bad = _wf_payload(ok_counts, monotone=False)
    p_b1, a_b1 = evaluate_gate_ml_5(wf_ex_bad, None, None, psi_advisory)
    assert p_b1 is False
    assert a_b1["pooled_monotone_ok"] is False
    assert a_b1["rel_b1_ok"] is False

    # (e) Legacy fallback: omits tt99_mrm_gate and per-year risk_tier_reliability
    wf_ex_leg = _wf_payload(ok_counts, monotone=True, include_reliability=False)
    wf_exp_leg = _wf_payload(ok_counts, monotone=True, include_reliability=False)
    psi_leg_ok = _psi_payload(
        mean_psi=0.05,
        psi_gt_025=[],
        feature_count=23,
        feature_drift_as_list=True,
        tt99_mrm_gate=None,
    )
    p_leg, a_leg = evaluate_gate_ml_5(wf_ex_leg, wf_exp_leg, prod_oof_ok, psi_leg_ok)
    assert p_leg is True
    assert a_leg["tt99_verdict"] is None
    assert a_leg["tt99_psi_ok"] is True
    assert a_leg["all_years_r1_non_empty"] is None
    assert a_leg["feature_count"] == 23

    bad_legacy_cases: tuple[tuple[object, list[str]], ...] = (
        (0.25, []),
        (0.05, ["roa"]),
        (None, []),
        (float("nan"), []),
        (True, []),
    )
    for bad_mean, bad_gt025 in bad_legacy_cases:
        psi_leg_bad = _psi_payload(
            mean_psi=bad_mean,
            psi_gt_025=bad_gt025,
            feature_count=23,
            tt99_mrm_gate=None,
        )
        p_lb, a_lb = evaluate_gate_ml_5(wf_ex_leg, wf_exp_leg, prod_oof_ok, psi_leg_bad)
        assert p_lb is False
        assert a_lb["tt99_psi_ok"] is False

    # Defensive None inputs fail closed without raising
    p_none, a_none = evaluate_gate_ml_5(None, None, None, None)
    assert p_none is False
    assert a_none["pooled_monotone_ok"] is False
    assert a_none["tt99_psi_ok"] is False
    assert a_none["all_years_r1_non_empty"] is None


def test_gate_ml_5_closes_np_bool_and_verdict_allowlist_fail_open_gaps() -> None:
    """np.bool_(False) in tier_occupancy_audit and non-allowlisted TT99 verdicts fail GATE-ML-5 closed."""
    ok_counts = {
        "2022": {"R1": 500, "R2": 200, "R3": 100, "R4": 50, "R5": 30},
        "2023": {"R1": 480, "R2": 210, "R3": 110, "R4": 55, "R5": 35},
    }
    wf_ex_np_false = _wf_payload(
        ok_counts, monotone=True, include_precomputed_audit=True
    )
    wf_ex_np_false["tier_occupancy_audit"]["all_years_r1_non_empty"] = np.bool_(False)
    wf_exp_ok = _wf_payload(ok_counts, monotone=True)
    prod_oof_ok = _pooled_reliability(monotone=True)
    psi_ready = _psi_payload(
        mean_psi=0.04,
        psi_gt_025=[],
        feature_count=28,
        tt99_mrm_gate=_ready_ga_advisory_gate(),
    )

    p_np_false, a_np_false = evaluate_gate_ml_5(
        wf_ex_np_false, wf_exp_ok, prod_oof_ok, psi_ready
    )
    assert p_np_false is False
    assert a_np_false["all_years_r1_non_empty"] is False
    assert type(a_np_false["all_years_r1_non_empty"]) is bool

    wf_ex_np_true = _wf_payload(
        ok_counts, monotone=True, include_precomputed_audit=True
    )
    wf_ex_np_true["tier_occupancy_audit"]["all_years_r1_non_empty"] = np.bool_(True)
    p_np_true, a_np_true = evaluate_gate_ml_5(
        wf_ex_np_true, wf_exp_ok, prod_oof_ok, psi_ready
    )
    assert p_np_true is True
    assert a_np_true["all_years_r1_non_empty"] is True
    assert type(a_np_true["all_years_r1_non_empty"]) is bool

    for bad_verdict in ("INSUFFICIENT_TT99_SAMPLES", "UNKNOWN_VERDICT", "PASS"):
        gate_bad = {
            **_ready_ga_advisory_gate(),
            "verdict": bad_verdict,
        }
        p_ver, a_ver = evaluate_gate_ml_5(
            wf_ex_np_true,
            wf_exp_ok,
            prod_oof_ok,
            _psi_payload(mean_psi=0.01, psi_gt_025=[], tt99_mrm_gate=gate_bad),
        )
        assert p_ver is False
        assert a_ver["tt99_psi_ok"] is False
        assert a_ver["tt99_verdict"] == bad_verdict

    gate_shadow = {
        **_ready_ga_advisory_gate(),
        "verdict": "SHADOW_MONITORING",
        "shadow_mode_active": True,
        "auto_promote_allowed": False,
    }
    p_shadow, a_shadow = evaluate_gate_ml_5(
        wf_ex_np_true,
        wf_exp_ok,
        prod_oof_ok,
        _psi_payload(mean_psi=0.04, psi_gt_025=[], tt99_mrm_gate=gate_shadow),
    )
    assert p_shadow is True
    assert a_shadow["tt99_psi_ok"] is True
    assert a_shadow["tt99_verdict"] == "SHADOW_MONITORING"

    gate_shadow_breach = {
        **gate_shadow,
        "breached_psi_features": ["roa"],
    }
    p_shadow_bad, a_shadow_bad = evaluate_gate_ml_5(
        wf_ex_np_true,
        wf_exp_ok,
        prod_oof_ok,
        _psi_payload(mean_psi=0.04, psi_gt_025=[], tt99_mrm_gate=gate_shadow_breach),
    )
    assert p_shadow_bad is False
    assert a_shadow_bad["tt99_psi_ok"] is False


def test_compute_gate_ml_checks_delegates_to_v21_gate_ml_5() -> None:
    """scripts.run_ml_eval_685.compute_gate_ml_checks delegates GATE-ML-5 to evaluate_gate_ml_5."""
    eval_mod = cast(Any, importlib.import_module("scripts.run_ml_eval_685"))
    ok_counts = {
        "2022": {"R1": 500, "R2": 200, "R3": 100, "R4": 50, "R5": 30},
        "2023": {"R1": 480, "R2": 210, "R3": 110, "R4": 55, "R5": 35},
        "2024": {"R1": 510, "R2": 195, "R3": 105, "R4": 48, "R5": 32},
        "2025": {"R1": 490, "R2": 205, "R3": 100, "R4": 52, "R5": 38},
    }

    def _base_summary(wf_ex: dict[str, Any], psi_ex: dict[str, Any]) -> dict[str, Any]:
        return {
            "issuers_count": 685,
            "exchange_counts": {"HOSE": 280, "HNX": 110, "UPCOM": 295},
            "reg_events_count": 1400,
            "reg_positive_issuers": 240,
            "reg_provenance_complete": True,
            "industry_snapshot_backdated_count": 0,
            "serving_feature_set": "v2_parsimonious_multimodal",
            "walk_forward_exact": wf_ex,
            "walk_forward_expanded": _wf_payload(ok_counts, monotone=True),
            "walk_forward_expanded_delay37": _wf_payload(ok_counts, monotone=True),
            "production_oof_reliability": _pooled_reliability(monotone=True),
            "psi_exact": psi_ex,
            "publish_info": None,
        }

    wf_ok = _wf_payload(ok_counts, monotone=True)
    psi_adv = _psi_payload(
        mean_psi=0.042,
        psi_gt_025=["excess_return_12m"],
        feature_count=28,
        tt99_mrm_gate=_ready_ga_advisory_gate(),
    )
    gates_ok = eval_mod.compute_gate_ml_checks(_base_summary(wf_ok, psi_adv))
    g5_ok = next(g for g in gates_ok if g["gate"] == "GATE-ML-5")
    assert g5_ok["passed"] is True
    assert "1/28" in g5_ok["detail"]
    assert "READY_FOR_GA" in g5_ok["detail"]

    empty_counts = {
        **ok_counts,
        "2023": {"R1": 0, "R2": 690, "R3": 110, "R4": 55, "R5": 35},
    }
    gates_r1 = eval_mod.compute_gate_ml_checks(
        _base_summary(_wf_payload(empty_counts, monotone=True), psi_adv)
    )
    g5_r1 = next(g for g in gates_r1 if g["gate"] == "GATE-ML-5")
    assert g5_r1["passed"] is False

    psi_breach = _psi_payload(
        mean_psi=0.09,
        psi_gt_025=["roa"],
        feature_count=28,
        tt99_mrm_gate={
            "verdict": "DRIFT_BREACH",
            "breached_psi_features": ["roa"],
            "breached_missing_features": [],
            "active_missing_psi_features": [],
            "non_finite_features": [],
        },
    )
    gates_breach = eval_mod.compute_gate_ml_checks(_base_summary(wf_ok, psi_breach))
    g5_breach = next(g for g in gates_breach if g["gate"] == "GATE-ML-5")
    assert g5_breach["passed"] is False
    assert "DRIFT_BREACH" in g5_breach["detail"]

    # Legacy summary without tt99_mrm_gate or per-year risk_tier_reliability still passes
    wf_leg = _wf_payload(ok_counts, monotone=True, include_reliability=False)
    psi_leg = _psi_payload(mean_psi=0.05, psi_gt_025=[], feature_count=0)
    gates_leg = eval_mod.compute_gate_ml_checks(_base_summary(wf_leg, psi_leg))
    g5_leg = next(g for g in gates_leg if g["gate"] == "GATE-ML-5")
    assert g5_leg["passed"] is True
    assert "0/23" in g5_leg["detail"]


def test_publish_only_mode_wires_survivorship_gate_ml5_and_stratified_comparisons(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """_run_publish_only_mode resolves sandbox-safe survivorship_audit_path and emits gate_ml_5_audit + stratified_oos_comparisons in both branches."""
    eval_mod = cast(Any, importlib.import_module("scripts.run_ml_eval_685"))

    # 1. Verify survivorship audit path precedence: universe_dir.parent/metadata wins over sandbox publish_root
    universe_dir = tmp_path / "real_data" / "universe_600_800"
    universe_dir.mkdir(parents=True)
    sandbox_root = tmp_path / "sandbox_publish"
    sandbox_root.mkdir(parents=True)
    assert eval_mod._resolve_survivorship_audit_path(universe_dir, sandbox_root) is None

    sandbox_audit = sandbox_root / "metadata" / "survivorship_audit_report.json"
    sandbox_audit.parent.mkdir(parents=True)
    sandbox_audit.write_text("{}", encoding="utf-8")
    assert (
        eval_mod._resolve_survivorship_audit_path(universe_dir, sandbox_root)
        == sandbox_audit.resolve()
    )

    universe_audit = (
        tmp_path / "real_data" / "metadata" / "survivorship_audit_report.json"
    )
    universe_audit.parent.mkdir(parents=True)
    universe_audit.write_text("{}", encoding="utf-8")
    assert (
        eval_mod._resolve_survivorship_audit_path(universe_dir, sandbox_root)
        == universe_audit.resolve()
    )

    # 2. Verify AST wiring on publish_production_685_snapshot & main
    pub_src = textwrap.dedent(
        inspect.getsource(eval_mod.publish_production_685_snapshot)
    )
    assert "survivorship_audit_path: Path | None = None" in pub_src
    pub_tree = ast.parse(pub_src)
    mc_calls = [
        node
        for node in ast.walk(pub_tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "build_model_card_payload"
    ]
    assert len(mc_calls) == 1
    assert any(kw.arg == "survivorship_audit_path" for kw in mc_calls[0].keywords)

    main_src = textwrap.dedent(inspect.getsource(eval_mod.main))
    main_tree = ast.parse(main_src)
    main_pub_calls = [
        node
        for node in ast.walk(main_tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "publish_production_685_snapshot"
    ]
    assert len(main_pub_calls) == 1
    assert any(kw.arg == "survivorship_audit_path" for kw in main_pub_calls[0].keywords)

    ok_counts = {
        "2022": {"R1": 500, "R2": 200, "R3": 100, "R4": 50, "R5": 30},
        "2023": {"R1": 480, "R2": 210, "R3": 110, "R4": 55, "R5": 35},
        "2024": {"R1": 510, "R2": 195, "R3": 105, "R4": 48, "R5": 32},
        "2025": {"R1": 490, "R2": 205, "R3": 100, "R4": 52, "R5": 38},
    }
    stratified_fixture = {
        "XGBoost_vs_Logit": {
            "equal_year_macro": {"delta_point": {"pr_auc": 0.0388, "prg_auc": 0.0412}},
            "positive_weighted": {"delta_point": {"pr_auc": 0.0425, "prg_auc": 0.045}},
            "per_year_win_count": {"pr_auc": [4, 4]},
        }
    }
    wf_fixture = _wf_payload(ok_counts, monotone=True, include_precomputed_audit=True)
    wf_fixture["stratified_oos_comparisons"] = stratified_fixture
    wf_fixture["pooled_prior_shift_calibration_diagnostics"] = {"status": "ok"}

    psi_fixture = _psi_payload(
        mean_psi=0.042,
        psi_gt_025=["excess_return_12m"],
        feature_count=28,
        tt99_mrm_gate=_ready_ga_advisory_gate(),
    )
    eval_report_fixture: dict[str, Any] = {
        "prior_shift_applied": True,
        "prior_shift_target_prior": 0.049,
        "taxonomy_drift_psi": psi_fixture,
    }
    train_vs_test_fixture = {
        "mean_psi": 0.03,
        "max_psi": 0.12,
        "alert_threshold": 0.10,
        "features_above_0_10": [],
    }

    monkeypatch.setattr(
        eval_mod,
        "_load_leading_disclosure_events_for_eval",
        lambda *a, **kw: (None, {"total": 0}),
    )
    monkeypatch.setattr(
        eval_mod, "_resolve_leading_disclosure_source_path", lambda *a, **kw: None
    )

    issuers_df = pl.DataFrame({"issuer_id": ["AAA"]})
    facts_df = pl.DataFrame({"issuer_id": ["AAA"]})
    reg_df = pl.DataFrame({"issuer_id": ["AAA"]})
    px_path = tmp_path / "market_prices.parquet"
    features_28 = tuple(f"feat_{idx}" for idx in range(28))

    # 3. Branch A: --publish-only (not args.skip_publish)
    captured_pub_kwargs: dict[str, Any] = {}
    ml_runs_pub = sandbox_root / "metadata" / "ml_runs" / "run_po_pub"

    def _fake_publish_snapshot(**kwargs: Any) -> dict[str, Any]:
        captured_pub_kwargs.update(kwargs)
        ml_runs_pub.mkdir(parents=True, exist_ok=True)
        (ml_runs_pub / "train_vs_test_23feat_psi.json").write_text(
            json.dumps(train_vs_test_fixture), encoding="utf-8"
        )
        (ml_runs_pub / "evaluation_report.json").write_text(
            json.dumps(eval_report_fixture), encoding="utf-8"
        )
        (ml_runs_pub / "model_card.json").write_text(
            json.dumps({"run_id": "run_po_pub"}), encoding="utf-8"
        )
        (ml_runs_pub / "walk_forward_exact.json").write_text(
            json.dumps(wf_fixture), encoding="utf-8"
        )
        return {"run_id": "run_po_pub", "snapshot_id": "snap_001"}

    monkeypatch.setattr(
        eval_mod, "publish_production_685_snapshot", _fake_publish_snapshot
    )
    args_pub = eval_mod._parse_args(["--publish-only"])
    rc_pub = eval_mod._run_publish_only_mode(
        args=args_pub,
        facts=facts_df,
        issuers=issuers_df,
        reg_events=reg_df,
        universe_dir=universe_dir,
        publish_root=sandbox_root,
        px_path=px_path,
        as_of=date(2026, 11, 22),
        run_id="run_po_pub",
        ml_runs_dir=ml_runs_pub,
        serving_feature_set="v2_parsimonious_multimodal",
        selected_serving_features=features_28,
        prior_shift_calibration="prior_adjusted_recent8q",
    )
    assert rc_pub == 0
    assert captured_pub_kwargs["survivorship_audit_path"] == universe_audit.resolve()
    summary_pub = json.loads(
        (ml_runs_pub / "eval_summary_685.json").read_text(encoding="utf-8")
    )
    assert summary_pub["gate_ml_5_audit"]["pass"] is True
    assert summary_pub["gate_ml_5_audit"]["tt99_verdict"] == "READY_FOR_GA"
    assert summary_pub["gate_ml_5_audit"]["all_years_r1_non_empty"] is True
    assert summary_pub["gate_ml_5_audit"]["rel_b2_ok"] is None
    assert summary_pub["gate_ml_5_audit"]["rel_oof_ok"] is None
    assert summary_pub["stratified_oos_comparisons"] == stratified_fixture

    # 4. Branch B: --publish-only --skip-publish (args.skip_publish=True)
    captured_card_kwargs: dict[str, Any] = {}
    ml_runs_skip = sandbox_root / "metadata" / "ml_runs" / "run_po_skip"

    class _DummyQG:
        clean_facts = facts_df

    class _DummyArch:
        def fit(self, _df: pl.DataFrame) -> _DummyArch:
            return self

        def transform(self, _df: pl.DataFrame) -> pl.DataFrame:
            return pl.DataFrame({"issuer_id": ["AAA"], "period_key": ["2025Q1"]})

    class _DummyTraining:
        prior_shift_applied = True
        prior_shift_target_prior = 0.049

    dummy_join = pl.DataFrame({"issuer_id": ["AAA"], "period_key": ["2025Q1"]})
    monkeypatch.setattr(eval_mod, "evaluate_quality_gate", lambda *a, **kw: _DummyQG())
    monkeypatch.setattr(
        eval_mod,
        "resolve_multimodal_inputs_for_features",
        lambda *a, **kw: (None, None, False),
    )
    monkeypatch.setattr(eval_mod, "prepare_periods", lambda *a, **kw: facts_df)
    monkeypatch.setattr(eval_mod, "calculate_ratios", lambda *a, **kw: facts_df)
    monkeypatch.setattr(
        eval_mod,
        "add_classical_scores",
        lambda *a, **kw: pl.DataFrame(
            {
                "issuer_id": ["AAA"],
                "period_key": ["2025Q1"],
                "statement_scope": ["CONSOLIDATED"],
                "period_type": ["QUARTER"],
                "taxonomy_version": ["VAS_TT200_2014"],
                "_exact_filing_basis": [True],
            }
        ),
    )
    monkeypatch.setattr(eval_mod, "benchmark_ratios", lambda *a, **kw: facts_df)
    monkeypatch.setattr(
        eval_mod,
        "build_pit_ml_splits",
        lambda *a, **kw: {"train": facts_df, "test": facts_df},
    )
    monkeypatch.setattr(
        eval_mod,
        "resolve_peer_standardization_mode",
        lambda *a, **kw: "PIT_REGIME_SYMMETRIC",
    )
    monkeypatch.setattr(eval_mod, "FinancialArchetypes", _DummyArch)
    monkeypatch.setattr(
        eval_mod, "train_distress_model", lambda *a, **kw: _DummyTraining()
    )
    monkeypatch.setattr(eval_mod, "build_evaluation_report", lambda *a, **kw: {})
    monkeypatch.setattr(
        eval_mod,
        "_enrich_evaluation_report_metadata",
        lambda *a, **kw: dict(eval_report_fixture),
    )
    monkeypatch.setattr(eval_mod, "attach_pit_sector_z_features", lambda df, **kw: df)
    monkeypatch.setattr(
        eval_mod, "attach_multimodal_features_for_serving", lambda df, **kw: df
    )
    monkeypatch.setattr(eval_mod, "refresh_tt99_mrm_gate", lambda *a, **kw: psi_fixture)
    monkeypatch.setattr(
        eval_mod,
        "score_and_explain_with_pit_roles",
        lambda *a, **kw: (
            dummy_join.with_columns(pl.lit("OUT_OF_SAMPLE_TEST").alias("model_role")),
            dummy_join,
        ),
    )
    monkeypatch.setattr(
        eval_mod,
        "attach_active_regulatory_distress",
        lambda *a, **kw: dummy_join.with_columns(
            pl.lit("IN_SAMPLE_TRAIN").alias("model_role")
        ),
    )
    monkeypatch.setattr(eval_mod, "ML_SCORES_KEY", ("issuer_id", "period_key"))
    monkeypatch.setattr(
        eval_mod,
        "ML_SCORES_SCHEMA",
        {
            "issuer_id": pl.String,
            "period_key": pl.String,
            "model_role": pl.String,
            "run_id": pl.String,
        },
    )
    monkeypatch.setattr(eval_mod, "validate_analytics_table", lambda *a, **kw: None)
    monkeypatch.setattr(
        eval_mod,
        "run_expanding_walk_forward_evaluation",
        lambda *a, **kw: dict(wf_fixture),
    )
    monkeypatch.setattr(eval_mod, "_assert_required_wf_years", lambda *a, **kw: None)
    monkeypatch.setattr(
        eval_mod, "_compute_training_artifact_sha256", lambda *a, **kw: "sha256"
    )
    monkeypatch.setattr(
        eval_mod, "select_champion_model", lambda *a, **kw: {"decision": "XGB_WINS"}
    )
    monkeypatch.setattr(
        eval_mod,
        "persist_train_test_feature_drift_artifacts",
        lambda *a, **kw: dict(train_vs_test_fixture),
    )

    def _fake_build_card(**kwargs: Any) -> dict[str, Any]:
        captured_card_kwargs.update(kwargs)
        return {
            "run_id": kwargs["run_id"],
            "survivorship_sensitivity": {"status": "wired"},
        }

    monkeypatch.setattr(eval_mod, "build_model_card_payload", _fake_build_card)

    args_skip = eval_mod._parse_args(["--publish-only", "--skip-publish"])
    rc_skip = eval_mod._run_publish_only_mode(
        args=args_skip,
        facts=facts_df,
        issuers=issuers_df,
        reg_events=reg_df,
        universe_dir=universe_dir,
        publish_root=sandbox_root,
        px_path=px_path,
        as_of=date(2026, 11, 22),
        run_id="run_po_skip",
        ml_runs_dir=ml_runs_skip,
        serving_feature_set="v2_parsimonious_multimodal",
        selected_serving_features=features_28,
        prior_shift_calibration="prior_adjusted_recent8q",
    )
    assert rc_skip == 0
    assert captured_card_kwargs["survivorship_audit_path"] == universe_audit.resolve()
    summary_skip = json.loads(
        (ml_runs_skip / "eval_summary_685.json").read_text(encoding="utf-8")
    )
    assert summary_skip["skip_publish"] is True
    assert summary_skip["publish_info"] is None
    assert summary_skip["gate_ml_5_audit"]["pass"] is True
    assert summary_skip["gate_ml_5_audit"]["tt99_verdict"] == "READY_FOR_GA"
    assert summary_skip["gate_ml_5_audit"]["all_years_r1_non_empty"] is True
    assert summary_skip["stratified_oos_comparisons"] == stratified_fixture
