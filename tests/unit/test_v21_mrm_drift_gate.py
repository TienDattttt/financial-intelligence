"""Unit tests for V2.1 Fix #3: Two-tier domain-scoped SR 11-7 MRM drift gate."""

from __future__ import annotations

import ast
import importlib
import json
import os
import subprocess
import sys
from collections.abc import Mapping, Sequence
from datetime import date
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl
import pytest

from finintel.ml.mrm_drift_monitor import (
    DISCLOSURE_TIMING_FEATURES,
    MARKET_FEATURES,
    NON_TT99_ADVISORY_FEATURES,
    classify_mrm_feature_domain,
    compute_model_weighted_psi,
)
from finintel.ml.mrm_tt99 import (
    TT99GateVerdict,
    evaluate_tt99_gate_from_psi_report,
    evaluate_tt99_mrm_gate,
)
from scripts.check_constraints import _FORBIDDEN_COMPLIANCE_WORDING_RE

REPO_ROOT = Path(__file__).resolve().parents[2]


def _make_panel_slice(
    *,
    taxonomy_version: str,
    fiscal_year: int,
    period_end: date,
    roa_vals: list[float],
    extra_cols: Mapping[str, Sequence[float | None]],
) -> pl.DataFrame:
    n = len(roa_vals)
    data: dict[str, Any] = {
        "issuer_id": [f"ISS{i % 30:02d}" for i in range(n)],
        "accounting_regime": ["CORPORATE"] * n,
        "statement_scope": ["CONSOLIDATED"] * n,
        "period_type": ["QUARTER"] * n,
        "period_end_date": [period_end] * n,
        "filing_id": [f"{taxonomy_version}_{i}" for i in range(n)],
        "taxonomy_version": [taxonomy_version] * n,
        "fiscal_year": [fiscal_year] * n,
        "roa": roa_vals,
    }
    data.update(extra_cols)
    return pl.DataFrame(data)


def test_domain_classifier_explicit_allowlist_and_fail_closed_unknown() -> None:
    """Explicit allowlist classifies MARKET/DISCLOSURE; VAS & unknown features fail closed."""
    expected_market = {
        "merton_dtd",
        "equity_volatility_1y",
        "naive_edf",
        "excess_return_12m",
        "idiosyncratic_volatility_1y",
        "drawdown_from_52w_high",
        "zero_volume_day_ratio_6m",
        "relative_market_cap_pct",
    }
    expected_disclosure = {
        "overdue_or_late_count_4q",
        "is_filed_late",
        "prior_warning_active_at_t",
        "audit_qualified_or_gc_count_8q",
        "filing_extension_notice_count_4q",
        "auditor_change_count_8q",
        "key_exec_turnover_count_4q",
    }
    assert MARKET_FEATURES == expected_market
    assert DISCLOSURE_TIMING_FEATURES == expected_disclosure
    assert NON_TT99_ADVISORY_FEATURES == (expected_market | expected_disclosure)
    assert len(MARKET_FEATURES) == 8
    assert len(DISCLOSURE_TIMING_FEATURES) == 7

    for feat in MARKET_FEATURES:
        assert classify_mrm_feature_domain(feat) == "MARKET"
    for feat in DISCLOSURE_TIMING_FEATURES:
        assert classify_mrm_feature_domain(feat) == "DISCLOSURE"

    vas_14 = (
        "roa",
        "interest_coverage",
        "liabilities_to_assets",
        "current_ratio",
        "ocf_to_current_liabilities",
        "altman_z_double_prime",
        "piotroski_f_score",
        "sector_z_ebit_margin",
        "consecutive_loss_quarters",
        "delta_roa_4q",
        "delta_liabilities_to_assets_4q",
        "delta_current_ratio_4q",
        "q4_audit_ni_downward_gap_to_assets",
        "dechow_f_score_proxy",
    )
    for feat in vas_14:
        assert classify_mrm_feature_domain(feat) == "VAS_ACCOUNTING"

    for unknown in ("new_vas_line_x", "__summary__", "", "excess_return_12m_v2"):
        assert classify_mrm_feature_domain(unknown) == "VAS_ACCOUNTING"


def test_excess_return_advisory_allows_ga_when_accounting_and_output_stable() -> None:
    """2026-Q1..Q3 scenario: excess_return_12m > 0.25 triggers MARKET_REGIME_ADVISORY without blocking GA."""
    report = evaluate_tt99_mrm_gate(
        tt99_sample_count=1656,
        feature_psi={
            "roa": 0.0324,
            "dechow_f_score_proxy": 0.0326,
            "excess_return_12m": 0.2680,
        },
        missing_rate_delta={
            "roa": 0.0040,
            "dechow_f_score_proxy": 0.0194,
            "excess_return_12m": 0.0110,
        },
        score_psi=0.0188,
        shap_weighted_psi=0.0224,
        gain_weighted_psi=0.0216,
    )
    assert report.verdict == TT99GateVerdict.READY_FOR_GA
    assert report.shadow_mode_active is False
    assert report.auto_promote_allowed is True
    assert report.gate_scope == "ACCOUNTING_AND_MODEL_OUTPUT"
    assert report.market_regime_advisory is True
    assert report.market_advisory_features == ("excess_return_12m",)
    assert report.breached_psi_features == ()
    assert report.breached_missing_features == ()
    assert report.accounting_max_psi == pytest.approx(0.0326)
    assert report.accounting_max_missing_jump == pytest.approx(0.0194)
    assert report.max_feature_psi == pytest.approx(0.2680)
    assert report.score_psi == pytest.approx(0.0188)
    assert report.shap_weighted_psi == pytest.approx(0.0224)
    assert report.gain_weighted_psi == pytest.approx(0.0216)
    assert report.active_missing_psi_features == ()
    assert "MARKET_REGIME_ADVISORY" in report.summary_vi
    assert "excess_return_12m" in report.summary_vi
    assert _FORBIDDEN_COMPLIANCE_WORDING_RE.search(report.summary_vi) is None

    serialized = report.to_dict()
    json.dumps(serialized, allow_nan=False)
    assert serialized["market_regime_advisory"] is True
    assert serialized["market_advisory_features"] == ["excess_return_12m"]

    # DISCLOSURE feature shift also remains advisory when accounting and output stay below 0.25.
    disc_report = evaluate_tt99_mrm_gate(
        tt99_sample_count=1656,
        feature_psi={
            "roa": 0.03,
            "excess_return_12m": 0.27,
            "prior_warning_active_at_t": 0.31,
        },
        missing_rate_delta={
            "roa": 0.01,
            "excess_return_12m": 0.01,
            "prior_warning_active_at_t": 0.01,
        },
        score_psi=0.02,
        shap_weighted_psi=0.02,
        gain_weighted_psi=0.02,
    )
    assert disc_report.verdict == TT99GateVerdict.READY_FOR_GA
    assert disc_report.market_advisory_features == (
        "excess_return_12m",
        "prior_warning_active_at_t",
    )


def test_market_drift_escalates_to_breach_when_score_psi_or_shap_or_gain_breaches() -> (
    None
):
    """Any output/sensitivity breach or non-finite output metric escalates to DRIFT_BREACH."""
    base_psi = {"roa": 0.03, "excess_return_12m": 0.27}
    base_miss = {"roa": 0.01, "excess_return_12m": 0.01}

    score_breach = evaluate_tt99_mrm_gate(
        tt99_sample_count=1656,
        feature_psi=base_psi,
        missing_rate_delta=base_miss,
        score_psi=0.25,
        shap_weighted_psi=0.02,
        gain_weighted_psi=0.02,
    )
    assert score_breach.verdict == TT99GateVerdict.DRIFT_BREACH
    assert score_breach.shadow_mode_active is True
    assert score_breach.auto_promote_allowed is False
    assert score_breach.market_regime_advisory is False
    assert score_breach.market_advisory_features == ("excess_return_12m",)
    assert _FORBIDDEN_COMPLIANCE_WORDING_RE.search(score_breach.summary_vi) is None

    shap_breach = evaluate_tt99_mrm_gate(
        tt99_sample_count=1656,
        feature_psi=base_psi,
        missing_rate_delta=base_miss,
        score_psi=0.02,
        shap_weighted_psi=0.25,
        gain_weighted_psi=0.02,
    )
    assert shap_breach.verdict == TT99GateVerdict.DRIFT_BREACH
    assert shap_breach.auto_promote_allowed is False
    assert shap_breach.market_regime_advisory is False
    assert shap_breach.market_advisory_features == ("excess_return_12m",)

    gain_fallback_breach = evaluate_tt99_mrm_gate(
        tt99_sample_count=1656,
        feature_psi=base_psi,
        missing_rate_delta=base_miss,
        score_psi=0.02,
        shap_weighted_psi=None,
        gain_weighted_psi=0.25,
    )
    assert gain_fallback_breach.verdict == TT99GateVerdict.DRIFT_BREACH
    assert gain_fallback_breach.auto_promote_allowed is False
    assert gain_fallback_breach.market_regime_advisory is False
    assert gain_fallback_breach.market_advisory_features == ("excess_return_12m",)

    nan_score = evaluate_tt99_mrm_gate(
        tt99_sample_count=1656,
        feature_psi=base_psi,
        missing_rate_delta=base_miss,
        score_psi=float("nan"),
        shap_weighted_psi=0.02,
        gain_weighted_psi=0.02,
    )
    assert nan_score.verdict == TT99GateVerdict.DRIFT_BREACH
    assert nan_score.shadow_mode_active is True
    assert nan_score.market_regime_advisory is False
    assert nan_score.market_advisory_features == ("excess_return_12m",)
    assert nan_score.score_psi is None
    json.dumps(nan_score.to_dict(), allow_nan=False)


def test_market_regime_advisory_is_false_on_non_ga_verdicts() -> None:
    """market_regime_advisory is True only for READY_FOR_GA while market_advisory_features keeps telemetry."""
    base_psi = {"roa": 0.03, "excess_return_12m": 0.30}
    base_miss = {"roa": 0.01, "excess_return_12m": 0.01}

    breach_report = evaluate_tt99_mrm_gate(
        tt99_sample_count=1656,
        feature_psi={"roa": 0.35, "excess_return_12m": 0.30},
        missing_rate_delta=base_miss,
        score_psi=0.02,
        shap_weighted_psi=0.02,
        gain_weighted_psi=0.02,
    )
    assert breach_report.verdict == TT99GateVerdict.DRIFT_BREACH
    assert breach_report.market_regime_advisory is False
    assert breach_report.market_advisory_features == ("excess_return_12m",)

    shadow_report = evaluate_tt99_mrm_gate(
        tt99_sample_count=80,
        feature_psi=base_psi,
        missing_rate_delta=base_miss,
        score_psi=0.02,
        shap_weighted_psi=0.02,
        gain_weighted_psi=0.02,
    )
    assert shadow_report.verdict == TT99GateVerdict.SHADOW_MONITORING
    assert shadow_report.market_regime_advisory is False
    assert shadow_report.market_advisory_features == ("excess_return_12m",)

    insuff_report = evaluate_tt99_mrm_gate(
        tt99_sample_count=10,
        feature_psi=base_psi,
        missing_rate_delta=base_miss,
        score_psi=0.02,
        shap_weighted_psi=0.02,
        gain_weighted_psi=0.02,
    )
    assert insuff_report.verdict == TT99GateVerdict.INSUFFICIENT_TT99_SAMPLES
    assert insuff_report.market_regime_advisory is False
    assert insuff_report.market_advisory_features == ("excess_return_12m",)


def test_active_non_vas_missing_psi_or_missing_jump_or_zero_blocking_fails_closed() -> (
    None
):
    """Fail-closed Review Focus #1 invariants across missing active PSI, jumps, unknown features & domains."""
    # (a) Active non-VAS feature with missing PSI fails closed even when score_psi is low.
    rep_active_missing = evaluate_tt99_mrm_gate(
        tt99_sample_count=1656,
        feature_psi={"roa": 0.02, "merton_dtd": 0.02},
        missing_rate_delta={"roa": 0.01, "merton_dtd": 0.01},
        score_psi=0.02,
        shap_weighted_psi=None,
        gain_weighted_psi=None,
        active_missing_psi_features=("merton_dtd",),
    )
    assert rep_active_missing.verdict == TT99GateVerdict.DRIFT_BREACH
    assert rep_active_missing.active_missing_psi_features == ("merton_dtd",)
    assert rep_active_missing.auto_promote_allowed is False

    # (b) >= 15 pp missingness jump on a MARKET feature fails closed across ALL domains.
    rep_miss_jump = evaluate_tt99_mrm_gate(
        tt99_sample_count=1656,
        feature_psi={"roa": 0.02, "excess_return_12m": 0.05},
        missing_rate_delta={"roa": 0.01, "excess_return_12m": 0.15},
        score_psi=0.02,
        shap_weighted_psi=0.02,
        gain_weighted_psi=0.02,
    )
    assert rep_miss_jump.verdict == TT99GateVerdict.DRIFT_BREACH
    assert rep_miss_jump.breached_missing_features == ("excess_return_12m",)

    # (c) missing_rate_delta=None on a MARKET feature fails closed.
    rep_miss_none = evaluate_tt99_mrm_gate(
        tt99_sample_count=1656,
        feature_psi={"roa": 0.02, "excess_return_12m": 0.05},
        missing_rate_delta={"roa": 0.01, "excess_return_12m": None},
        score_psi=0.02,
        shap_weighted_psi=0.02,
        gain_weighted_psi=0.02,
    )
    assert rep_miss_none.verdict == TT99GateVerdict.DRIFT_BREACH

    # (d) Unknown feature classifies as VAS_ACCOUNTING and breaches on PSI >= 0.25.
    rep_unknown_feat = evaluate_tt99_mrm_gate(
        tt99_sample_count=1656,
        feature_psi={"roa": 0.02, "new_vas_line_x": 0.30},
        missing_rate_delta={"roa": 0.01, "new_vas_line_x": 0.01},
        score_psi=0.02,
        shap_weighted_psi=0.02,
        gain_weighted_psi=0.02,
    )
    assert rep_unknown_feat.verdict == TT99GateVerdict.DRIFT_BREACH
    assert rep_unknown_feat.breached_psi_features == ("new_vas_line_x",)

    # (e) Zero-blocking-signal guard: market-only features with no output/SHAP/gain evidence fail closed.
    rep_zero_signal = evaluate_tt99_mrm_gate(
        tt99_sample_count=1656,
        feature_psi={"excess_return_12m": 0.05},
        missing_rate_delta={"excess_return_12m": 0.01},
        score_psi=None,
        shap_weighted_psi=None,
        gain_weighted_psi=None,
    )
    assert rep_zero_signal.verdict == TT99GateVerdict.DRIFT_BREACH

    # (f) Malformed domain string fails closed to VAS_ACCOUNTING.
    rep_bad_domain = evaluate_tt99_mrm_gate(
        tt99_sample_count=1656,
        feature_psi={"roa": 0.02, "excess_return_12m": 0.30},
        missing_rate_delta={"roa": 0.01, "excess_return_12m": 0.01},
        score_psi=0.02,
        shap_weighted_psi=0.02,
        gain_weighted_psi=0.02,
        feature_domains={"roa": "VAS_ACCOUNTING", "excess_return_12m": "UNKNOWN"},
    )
    assert rep_bad_domain.verdict == TT99GateVerdict.DRIFT_BREACH
    assert rep_bad_domain.breached_psi_features == ("excess_return_12m",)

    # Forwarding via evaluate_tt99_gate_from_psi_report preserves malformed domain fail-closed behavior.
    from_report = evaluate_tt99_gate_from_psi_report(
        {
            "target_rows": 1656,
            "feature_drift": {
                "roa": {
                    "psi": 0.02,
                    "missing_rate_delta": 0.01,
                    "domain": "VAS_ACCOUNTING",
                },
                "excess_return_12m": {
                    "psi": 0.30,
                    "missing_rate_delta": 0.01,
                    "domain": "BOGUS",
                },
            },
            "score_drift": {"score_psi": 0.02},
            "shap_weighted_psi": 0.02,
            "gain_weighted_psi": 0.02,
            "active_missing_psi_features": [],
        }
    )
    assert from_report["verdict"] == "DRIFT_BREACH"
    assert from_report["breached_psi_features"] == ["excess_return_12m"]


def test_compute_model_weighted_psi_with_real_xgboost_booster_and_missing_active_feature() -> (
    None
):
    """Real XGBoost booster: unused shifted market feature passes GA; missing active PSI fails closed."""
    import xgboost as xgb

    from finintel.ml.supervised.train import (
        MarginPlattCalibrator,
        TrainingResult,
        compute_taxonomy_drift_psi,
    )
    from finintel.ml.unsupervised import CrossSectionalPreprocessor

    LogisticRegression = getattr(
        importlib.import_module("sklearn.linear_model"), "LogisticRegression"
    )

    n_rows = 180
    # Construct orthogonal excess_return_12m (symmetric across positive/negative roa) so
    # XGBClassifier(max_depth=1) splits purely on roa and leaves excess_return_12m unused.
    roa_ref = [
        float(-0.08 + 0.16 * ((i // 2) / (n_rows // 2 - 1))) for i in range(n_rows)
    ]
    y_arr = np.array([1 if v < 0.0 else 0 for v in roa_ref], dtype=np.int8)
    # Alternate ex_ref identically across classes so gain on ex_ref == 0.0.
    ex_ref = [float(((i % 18) - 9) * 0.03) for i in range(n_rows)]

    ref_df = _make_panel_slice(
        taxonomy_version="VAS_TT200_2014",
        fiscal_year=2024,
        period_end=date(2024, 12, 31),
        roa_vals=roa_ref,
        extra_cols={"excess_return_12m": ex_ref},
    )
    tgt_shifted = _make_panel_slice(
        taxonomy_version="VAS_TT99_2025",
        fiscal_year=2026,
        period_end=date(2026, 9, 30),
        roa_vals=roa_ref,
        extra_cols={"excess_return_12m": [v + 0.50 for v in ex_ref]},
    )

    features = ("roa", "excess_return_12m")
    prep = CrossSectionalPreprocessor(features).fit(ref_df)
    X = prep.transform(ref_df).select(features).to_numpy()
    clf = xgb.XGBClassifier(
        n_estimators=2,
        max_depth=1,
        learning_rate=0.5,
        random_state=7,
        subsample=1.0,
        colsample_bytree=1.0,
    ).fit(X, y_arr)
    cal = MarginPlattCalibrator(clf).fit(X, y_arr)
    logit = LogisticRegression().fit(X, y_arr)
    training = TrainingResult(
        features=features,
        preprocessor=prep,
        classifier=clf,
        calibrated=cal,
        baseline_logit=logit,
        validation_metrics={},
    )

    report = compute_taxonomy_drift_psi(
        ref_df,
        tgt_shifted,
        features=features,
        result=training,
    )
    from finintel.ml.supervised.explain import export_global_feature_importance

    imp1 = {
        entry["feature"]: entry
        for entry in export_global_feature_importance(training, ref_df)["features"]
    }
    assert imp1["roa"]["gain_share"] > 0.0
    assert imp1["excess_return_12m"]["gain_share"] == 0.0
    assert imp1["excess_return_12m"]["tree_coverage"] == 0.0
    assert imp1["excess_return_12m"]["mean_abs_shap"] == 0.0

    assert report["feature_drift"]["roa"]["domain"] == "VAS_ACCOUNTING"
    assert report["feature_drift"]["excess_return_12m"]["domain"] == "MARKET"
    assert report["feature_drift"]["excess_return_12m"]["psi"] > 0.25
    assert "excess_return_12m" in report["features_psi_gt_0_25"]
    assert report["shap_weighted_psi"] == pytest.approx(0.0, abs=1e-6)
    assert report["gain_weighted_psi"] == pytest.approx(0.0, abs=1e-6)
    assert report["active_feature_max_psi"] == pytest.approx(0.0, abs=1e-6)
    assert report["active_missing_psi_features"] == []

    gate = report["tt99_mrm_gate"]
    assert gate["verdict"] == "READY_FOR_GA"
    assert gate["shadow_mode_active"] is False
    assert gate["auto_promote_allowed"] is True
    assert gate["market_regime_advisory"] is True
    assert gate["market_advisory_features"] == ["excess_return_12m"]
    assert gate["breached_psi_features"] == []
    json.dumps(report, allow_nan=False)

    # Now train a 2-active-feature XGBoost booster (roa + merton_dtd both split) and verify
    # missing active PSI is NEVER silently renormalized away.
    active_features = ("roa", "merton_dtd")
    merton_ref = [float(-1.5 + 3.0 * ((i % 15) / 14.0)) for i in range(n_rows)]
    # Make roa + merton_dtd jointly predictive & orthogonal so both features split.
    y_active = np.array(
        [
            1 if (r < -0.02 or m < -0.7) else 0
            for r, m in zip(roa_ref, merton_ref, strict=True)
        ],
        dtype=np.int8,
    )
    active_ref_df = _make_panel_slice(
        taxonomy_version="VAS_TT200_2014",
        fiscal_year=2024,
        period_end=date(2024, 12, 31),
        roa_vals=roa_ref,
        extra_cols={"merton_dtd": merton_ref},
    )
    prep2 = CrossSectionalPreprocessor(active_features).fit(active_ref_df)
    X2 = prep2.transform(active_ref_df).select(active_features).to_numpy()
    clf2 = xgb.XGBClassifier(
        n_estimators=4,
        max_depth=2,
        learning_rate=0.5,
        random_state=11,
        subsample=1.0,
        colsample_bytree=1.0,
    ).fit(X2, y_active)
    cal2 = MarginPlattCalibrator(clf2).fit(X2, y_active)
    logit2 = LogisticRegression().fit(X2, y_active)
    training2 = TrainingResult(
        features=active_features,
        preprocessor=prep2,
        classifier=clf2,
        calibrated=cal2,
        baseline_logit=logit2,
        validation_metrics={},
    )
    imp2 = {
        entry["feature"]: entry
        for entry in export_global_feature_importance(training2, active_ref_df)[
            "features"
        ]
    }
    assert imp2["roa"]["gain_share"] > 0.0 and imp2["roa"]["mean_abs_shap"] > 0.0
    assert (
        imp2["merton_dtd"]["gain_share"] > 0.0
        and imp2["merton_dtd"]["mean_abs_shap"] > 0.0
    )

    weighted_missing = compute_model_weighted_psi(
        {
            "roa": {"psi": 0.01, "missing_rate_delta": 0.0},
            "merton_dtd": {"psi": None, "missing_rate_delta": 0.02},
        },
        result=training2,
        reference_frame=active_ref_df,
    )
    assert weighted_missing["active_missing_psi_features"] == ["merton_dtd"]
    assert weighted_missing["shap_weighted_psi"] is None
    assert weighted_missing["gain_weighted_psi"] is None
    assert weighted_missing["active_feature_max_psi"] == pytest.approx(0.01)

    # Omitting an active booster feature from feature_drift must also fail closed.
    weighted_omitted = compute_model_weighted_psi(
        {"roa": {"psi": 0.01, "missing_rate_delta": 0.0}},
        result=training2,
        reference_frame=active_ref_df,
    )
    assert weighted_omitted["active_missing_psi_features"] == ["merton_dtd"]
    assert weighted_omitted["shap_weighted_psi"] is None
    assert weighted_omitted["gain_weighted_psi"] is None
    assert weighted_omitted["active_feature_max_psi"] == pytest.approx(0.01)

    # Omitting an unused feature (zero gain/coverage/SHAP) does not trigger missing active PSI.
    weighted_unused_omitted = compute_model_weighted_psi(
        {"roa": {"psi": 0.02, "missing_rate_delta": 0.0}},
        result=training,
        reference_frame=ref_df,
    )
    assert weighted_unused_omitted["active_missing_psi_features"] == []
    assert weighted_unused_omitted["shap_weighted_psi"] == pytest.approx(0.02, abs=1e-6)
    assert weighted_unused_omitted["gain_weighted_psi"] == pytest.approx(0.02, abs=1e-6)

    # End-to-end check: sparse target (< 10 finite merton_dtd rows) with missing delta < 0.15
    # must fail closed to DRIFT_BREACH due to active_missing_psi_features.
    ref_sparse_merton: list[float | None] = [
        merton_ref[i] if i < 20 else None for i in range(n_rows)
    ]  # 88.9% missing
    tgt_sparse_merton: list[float | None] = [
        merton_ref[i] if i < 9 else None for i in range(n_rows)
    ]  # 95.0% missing -> delta = +0.061 < 0.15, finite count = 9 < 10 -> psi is None
    ref_sparse_df = _make_panel_slice(
        taxonomy_version="VAS_TT200_2014",
        fiscal_year=2024,
        period_end=date(2024, 12, 31),
        roa_vals=roa_ref,
        extra_cols={"merton_dtd": ref_sparse_merton},
    )
    tgt_sparse_df = _make_panel_slice(
        taxonomy_version="VAS_TT99_2025",
        fiscal_year=2026,
        period_end=date(2026, 9, 30),
        roa_vals=roa_ref,
        extra_cols={"merton_dtd": tgt_sparse_merton},
    )
    sparse_report = compute_taxonomy_drift_psi(
        ref_sparse_df,
        tgt_sparse_df,
        features=active_features,
        result=training2,
    )
    assert sparse_report["feature_drift"]["merton_dtd"]["psi"] is None
    assert sparse_report["active_missing_psi_features"] == ["merton_dtd"]
    assert sparse_report["shap_weighted_psi"] is None
    assert sparse_report["gain_weighted_psi"] is None
    assert sparse_report["tt99_mrm_gate"]["verdict"] == "DRIFT_BREACH"
    assert sparse_report["tt99_mrm_gate"]["active_missing_psi_features"] == [
        "merton_dtd"
    ]


def test_mrm_drift_monitor_lazy_import_hygiene() -> None:
    """Ruling P1: mrm_drift_monitor & mrm_tt99 have zero top-level ML/supervised imports."""
    forbidden_roots = {"numpy", "scipy", "sklearn", "xgboost", "shap"}
    for rel in ("src/finintel/ml/mrm_drift_monitor.py", "src/finintel/ml/mrm_tt99.py"):
        tree = ast.parse((REPO_ROOT / rel).read_text(encoding="utf-8"), filename=rel)
        for stmt in tree.body:
            if isinstance(stmt, ast.Import):
                for alias in stmt.names:
                    root = alias.name.split(".", 1)[0]
                    assert root not in forbidden_roots, f"{rel} imports {alias.name}"
                    assert not alias.name.startswith("finintel.ml.supervised")
            elif isinstance(stmt, ast.ImportFrom) and stmt.module:
                root = stmt.module.split(".", 1)[0]
                assert root not in forbidden_roots, f"{rel} imports {stmt.module}"
                assert not stmt.module.startswith("finintel.ml.supervised")

    probe = """
import importlib.abc
import sys

BLOCKED = frozenset({"numpy", "scipy", "sklearn", "xgboost", "shap"})

class _BlockML(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path, target=None):
        root = fullname.split(".", 1)[0]
        if root in BLOCKED or fullname.startswith("finintel.ml.supervised"):
            raise ModuleNotFoundError(fullname)
        return None

sys.meta_path.insert(0, _BlockML())

from finintel.ml.mrm_drift_monitor import classify_mrm_feature_domain
from finintel.ml.mrm_tt99 import evaluate_tt99_mrm_gate

assert classify_mrm_feature_domain("excess_return_12m") == "MARKET"
assert classify_mrm_feature_domain("unknown_x") == "VAS_ACCOUNTING"
gate = evaluate_tt99_mrm_gate(
    tt99_sample_count=200,
    feature_psi={"roa": 0.02, "excess_return_12m": 0.30},
    missing_rate_delta={"roa": 0.01, "excess_return_12m": 0.01},
    score_psi=0.02,
    shap_weighted_psi=0.02,
    gain_weighted_psi=0.02,
)
assert gate.verdict.value == "READY_FOR_GA"
print("LAZY_MRM_IMPORT_OK")
"""
    proc = subprocess.run(
        [sys.executable, "-c", probe],
        cwd=str(REPO_ROOT),
        env={**os.environ, "PYTHONPATH": str(REPO_ROOT / "src")},
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert "LAZY_MRM_IMPORT_OK" in proc.stdout
