"""Unit tests for V2.1 Task 5: Manski survivorship bounds, Fix #5B audit footnote & ModelCard V2.1 DTOs."""

from __future__ import annotations

import ast
import json
import os
import re
import subprocess
import sys
from datetime import date
from pathlib import Path
from typing import Any

import polars as pl
import pytest

from finintel.exceptions import ContractViolationError

REPO_ROOT = Path(__file__).resolve().parents[2]

_FORBIDDEN_COMPLIANCE_RE = re.compile(
    r"xếp\s+hạng\s+tín\s+nhiệm"
    r"|(?:xếp\s+)?bậc\s+tín\s+nhiệm"
    r"|phân\s+tầng\s+tín\s+nhiệm"
    r"|\btín\s+nhiệm\b"
    r"|khuyến\s+nghị\s+(?:mua|bán)(?:\s*/\s*(?:mua|bán))?",
    re.IGNORECASE,
)


def _sample_audit_report() -> dict[str, Any]:
    return {
        "window": {"start_year": 2018, "end_year": 2025},
        "forced_delisting_summary": {
            "total_forced_delisted_tickers": 154,
            "covered_in_catalog_count": 93,
            "missing_from_catalog_count": 61,
            "survivorship_omission_rate": 61 / 154,
            "non_corporate_missing_forced_tickers": ["ART"],
            "corporate_only_forced_total": 153,
            "corporate_only_missing_forced_count": 60,
            "corporate_only_omission_rate": 60 / 153,
            "by_year": {
                "2021": {
                    "total_forced": 15,
                    "covered": 6,
                    "missing": 9,
                    "missing_tickers": ["CLG", "NGC"],
                },
                "2022": {
                    "total_forced": 14,
                    "covered": 13,
                    "missing": 1,
                    "missing_tickers": ["ROS"],
                },
                "2023": {
                    "total_forced": 28,
                    "covered": 15,
                    "missing": 13,
                    "missing_tickers": [
                        "AMD",
                        "ART",
                        "BII",
                        "FLC",
                        "GAB",
                        "HAI",
                        "IBC",
                        "LCS",
                        "LUT",
                        "TGG",
                        "TKC",
                        "VE2",
                        "VTL",
                    ],
                },
                "2024": {
                    "total_forced": 27,
                    "covered": 20,
                    "missing": 7,
                    "missing_tickers": [
                        "DAG",
                        "DZM",
                        "HTP",
                        "KLF",
                        "MIM",
                        "RGC",
                        "TKG",
                    ],
                },
                "2025": {
                    "total_forced": 15,
                    "covered": 10,
                    "missing": 5,
                    "missing_tickers": ["CTC", "LGM", "PSH", "RDP", "VE8"],
                },
            },
        },
        "v3_ledger_cross_check": {
            "external_forced_in_catalog_absent_from_v3_tickers": [
                "CTX",
                "DNM",
                "KSQ",
                "PXS",
            ]
        },
    }


def _sample_reg_events() -> pl.DataFrame:
    return pl.DataFrame(
        {
            "issuer_id": [
                "CTX",
                "DNM",
                "KSQ",
                "PXS",
                "DCS",
                "PVX",
                "QBS",
                "VKC",
                "PCG",
                "BOT",
                "TTF",
            ],
            "event_date": [
                date(2021, 10, 25),
                date(2023, 5, 11),
                date(2024, 4, 8),
                date(2020, 4, 20),
                date(2019, 4, 4),
                date(2021, 9, 4),
                date(2024, 4, 4),
                date(2024, 8, 21),
                date(2025, 5, 14),
                date(2025, 5, 20),
                date(2026, 10, 16),
            ],
            "event_stage": [
                "FIRST_ENTRY",
                "FIRST_ENTRY",
                "FIRST_ENTRY",
                "FIRST_ENTRY",
                "FIRST_ENTRY",
                "ESCALATION",
                "ESCALATION",
                "ESCALATION",
                "ESCALATION",
                "ESCALATION",
                "ESCALATION",
            ],
            "event_type": [
                "CONTROL",
                "CONTROL",
                "CONTROL",
                "CONTROL",
                "ADVERSE_OR_DISCLAIMER_AUDIT",
                "ADVERSE_OR_DISCLAIMER_AUDIT",
                "ADVERSE_OR_DISCLAIMER_AUDIT",
                "ADVERSE_OR_DISCLAIMER_AUDIT",
                "ADVERSE_OR_DISCLAIMER_AUDIT",
                "ADVERSE_OR_DISCLAIMER_AUDIT",
                "ADVERSE_OR_DISCLAIMER_AUDIT",
            ],
        }
    )


def test_manski_survivorship_bounds_exact_math_and_v3_onset_check() -> None:
    """Verify exact Manski base-rate sensitivity, EBA MoC multipliers, and V3 onset check."""
    from finintel.ml.survivorship_bounds import (
        MANSKI_SCENARIOS,
        compute_survivorship_sensitivity_bounds,
    )

    report = _sample_audit_report()
    reg_events = _sample_reg_events()
    obs_rows = 6836
    obs_pos = 366

    res = compute_survivorship_sensitivity_bounds(
        report,
        evaluated_years=[2022, 2023, 2024, 2025],
        observed_rows=obs_rows,
        observed_positives=obs_pos,
        regulatory_events=reg_events,
    )

    assert res["full_window_start_year"] == 2018
    assert res["full_window_end_year"] == 2025
    assert res["full_window_total_forced"] == 154
    assert res["full_window_covered"] == 93
    assert res["full_window_missing"] == 61
    assert res["full_window_omission_rate"] == pytest.approx(61 / 154, rel=1e-9)
    assert res["corporate_only_forced_total"] == 153
    assert res["corporate_only_missing_count"] == 60
    assert res["corporate_only_omission_rate"] == pytest.approx(60 / 153, rel=1e-9)
    assert res["evaluated_years"] == [2022, 2023, 2024, 2025]
    assert res["window_total_forced"] == 84
    assert res["window_covered"] == 58
    assert res["window_missing_total"] == 26
    assert res["window_missing_corporate_count"] == 25
    assert res["observed_rows"] == 6836
    assert res["observed_positives"] == 366

    obs_rate = obs_pos / obs_rows
    assert res["observed_base_rate"] == pytest.approx(obs_rate, rel=1e-9)
    obs_odds = obs_rate / (1.0 - obs_rate)

    for name, avg_pos_q, avg_tot_q in MANSKI_SCENARIOS:
        scen = res["scenarios"][name]
        assert scen["avg_positive_quarters"] == avg_pos_q
        assert scen["avg_total_quarters"] == avg_tot_q
        exp_rate = (obs_pos + 25 * avg_pos_q) / (obs_rows + 25 * avg_tot_q)
        exp_moc = (exp_rate / (1.0 - exp_rate)) / obs_odds
        assert scen["adjusted_base_rate"] == pytest.approx(exp_rate, rel=1e-9)
        assert scen["moc_odds_multiplier"] == pytest.approx(exp_moc, rel=1e-9)

    assert res["external_forced_in_catalog_absent_from_v3_tickers"] == [
        "CTX",
        "DNM",
        "KSQ",
        "PXS",
    ]
    assert res["v3_onset_verified_tickers"] == ["CTX", "DNM", "KSQ", "PXS"]
    assert res["v3_onset_verified_count"] == 4

    esc_only = reg_events.with_columns(pl.lit("ESCALATION").alias("event_stage"))
    res_esc = compute_survivorship_sensitivity_bounds(
        report,
        evaluated_years=[2022, 2023, 2024, 2025],
        observed_rows=obs_rows,
        observed_positives=obs_pos,
        regulatory_events=esc_only,
    )
    assert res_esc["v3_onset_verified_tickers"] == []
    assert res_esc["v3_onset_verified_count"] == 0

    res_none = compute_survivorship_sensitivity_bounds(
        report,
        evaluated_years=[2022, 2023, 2024, 2025],
        observed_rows=obs_rows,
        observed_positives=obs_pos,
        regulatory_events=None,
    )
    assert res_none["v3_onset_verified_tickers"] == []
    assert res_none["v3_onset_verified_count"] is None

    # Optional real-data check when repo metadata artifacts are present.
    real_audit = REPO_ROOT / "data" / "metadata" / "survivorship_audit_report.json"
    real_reg = REPO_ROOT / "data" / "regulatory_ledger" / "regulatory_events.parquet"
    if real_audit.is_file() and real_reg.is_file():
        real_payload = json.loads(real_audit.read_text(encoding="utf-8"))
        real_res = compute_survivorship_sensitivity_bounds(
            real_payload,
            evaluated_years=[2022, 2023, 2024, 2025],
            observed_rows=6836,
            observed_positives=366,
            regulatory_events=pl.read_parquet(real_reg),
        )
        assert real_res["full_window_missing"] == 61
        assert real_res["corporate_only_missing_count"] == 60
        assert real_res["window_missing_corporate_count"] == 25
        assert real_res["v3_onset_verified_count"] == 4


def test_load_survivorship_sensitivity_missing_path_returns_none(
    tmp_path: Path,
) -> None:
    """Missing/None audit paths return None; invalid counts raise ContractViolationError."""
    from finintel.ml.survivorship_bounds import (
        compute_survivorship_sensitivity_bounds,
        load_survivorship_sensitivity_for_card,
        load_survivorship_sensitivity_from_walk_forward,
    )

    assert (
        load_survivorship_sensitivity_for_card(
            None,
            evaluated_years=[2022, 2023],
            observed_rows=100,
            observed_positives=5,
        )
        is None
    )
    assert (
        load_survivorship_sensitivity_for_card(
            tmp_path / "missing_audit.json",
            evaluated_years=[2022, 2023],
            observed_rows=100,
            observed_positives=5,
        )
        is None
    )

    valid_audit = tmp_path / "survivorship_audit_report.json"
    valid_audit.write_text(json.dumps(_sample_audit_report()), encoding="utf-8")

    assert (
        load_survivorship_sensitivity_for_card(
            valid_audit,
            evaluated_years=[2022, 2023],
            observed_rows=0,
            observed_positives=0,
        )
        is None
    )

    for bad_rows, bad_pos in ((0, 0), (-10, 0), (10, -1), (10, 11), (True, 0)):
        with pytest.raises(ContractViolationError):
            compute_survivorship_sensitivity_bounds(
                _sample_audit_report(),
                evaluated_years=[2022],
                observed_rows=bad_rows,
                observed_positives=bad_pos,
            )

    with pytest.raises(ContractViolationError):
        compute_survivorship_sensitivity_bounds(
            {},
            evaluated_years=[2022],
            observed_rows=10,
            observed_positives=1,
        )

    wf_fallback = {
        "evaluated_years": [2022, 2023, 2024, 2025],
        "per_year": {
            "2022": {"test": {"sample_count": 1500, "positive_count": 90}},
            "2023": {"test": {"sample_count": 1700, "positive_count": 100}},
            "2024": {"test": {"sample_count": 1800, "positive_count": 96}},
            "2025": {"test": {"sample_count": 1836, "positive_count": 80}},
        },
    }
    loaded_wf = load_survivorship_sensitivity_from_walk_forward(
        valid_audit,
        wf_raw=wf_fallback,
        regulatory_events=_sample_reg_events(),
    )
    assert loaded_wf is not None
    assert loaded_wf["observed_rows"] == 6836
    assert loaded_wf["observed_positives"] == 366
    assert loaded_wf["v3_onset_verified_count"] == 4


def test_build_v21_limitations_includes_manski_and_programmatic_audit_escalation_footnote() -> (
    None
):
    """Verify programmatic Fix #4A Manski and Fix #5B audit ESCALATION footnotes without forbidden wording."""
    from finintel.ml.survivorship_bounds import (
        build_v21_model_card_limitations,
        compute_survivorship_sensitivity_bounds,
    )

    reg_events = _sample_reg_events()
    surv = compute_survivorship_sensitivity_bounds(
        _sample_audit_report(),
        evaluated_years=[2022, 2023, 2024, 2025],
        observed_rows=6836,
        observed_positives=366,
        regulatory_events=reg_events,
    )
    limitations = build_v21_model_card_limitations(
        ["Base limitation 1."],
        survivorship_sensitivity=surv,
        regulatory_events=reg_events,
        evaluated_years=[2022, 2023, 2024, 2025],
    )

    assert len(limitations) == 3
    assert limitations[0] == "Base limitation 1."

    manski_bullet = limitations[1]
    assert "Shumway (1997)" in manski_bullet
    assert "Manski (1990)" in manski_bullet
    assert "EBA/GL/2017/16" in manski_bullet
    assert "61/154" in manski_bullet
    assert "60/153" in manski_bullet
    assert "5.35%" in manski_bullet
    assert "6.13%" in manski_bullet
    assert "6.58%" in manski_bullet
    assert "4/4" in manski_bullet

    audit_bullet = limitations[2]
    assert "ADVERSE_OR_DISCLAIMER_AUDIT" in audit_bullet
    assert "onset support = 0" in audit_bullet
    assert "6/7" in audit_bullet
    assert "4/4" in audit_bullet
    assert "ESCALATION" in audit_bullet
    assert "already_distressed_at_t" in audit_bullet

    for line in limitations:
        assert not _FORBIDDEN_COMPLIANCE_RE.search(line), (
            f"Forbidden compliance wording found in: {line}"
        )

    real_audit = REPO_ROOT / "data" / "metadata" / "survivorship_audit_report.json"
    real_reg = REPO_ROOT / "data" / "regulatory_ledger" / "regulatory_events.parquet"
    if real_audit.is_file() and real_reg.is_file():
        real_surv = compute_survivorship_sensitivity_bounds(
            json.loads(real_audit.read_text(encoding="utf-8")),
            evaluated_years=[2022, 2023, 2024, 2025],
            observed_rows=6836,
            observed_positives=366,
            regulatory_events=pl.read_parquet(real_reg),
        )
        real_lims = build_v21_model_card_limitations(
            ["Base limitation 1."],
            survivorship_sensitivity=real_surv,
            regulatory_events=pl.read_parquet(real_reg),
            evaluated_years=[2022, 2023, 2024, 2025],
        )
        assert "6/7" in real_lims[2]
        assert "4/4" in real_lims[2]
        for line in real_lims:
            assert not _FORBIDDEN_COMPLIANCE_RE.search(line)


def test_model_card_response_deserializes_legacy_v3_and_v21_payloads() -> None:
    """Review Focus #4: Legacy V3 JSON without V2.1 fields validates cleanly alongside full V2.1 payloads."""
    from finintel.ml.survivorship_bounds import compute_survivorship_sensitivity_bounds
    from finintel.serving.schemas import (
        ModelCardResponse,
        StratifiedAggregateItem,
        StratifiedPairComparisonItem,
        SurvivorshipScenarioItem,
        SurvivorshipSensitivityItem,
        TierOccupancyAuditItem,
    )

    legacy_payload: dict[str, Any] = {
        "snapshot_id": "snap_legacy_v3",
        "schema_version": 1,
        "run_id": "run_legacy_001",
        "model_version": "xgboost-layer4b-v3",
        "model_role": "SCREENING_INDICATOR",
        "target_mode": "REGULATORY_DISTRESS",
        "statement_scope": "CONSOLIDATED",
        "feature_set": "v2_parsimonious_multimodal",
        "feature_count": 2,
        "selected_features": ["roa", "excess_return_12m"],
        "peer_standardization_mode": "PIT_REGIME_SYMMETRIC",
        "trained_as_of": "2026-08-15",
        "generated_at": "2026-08-15T12:00:00+00:00",
        "artifact_sha256": "abc123",
        "platt_slope": 1.1,
        "platt_intercept": -0.2,
        "train_prevalence": 0.05,
        "risk_tier_cutoffs": {
            "R2_min_pd": 0.02,
            "R3_min_pd": 0.04,
            "R4_min_pd": 0.08,
            "R5_min_pd": 0.14,
        },
        "f2_thresholds": {"XGBoost": 0.12},
        "walk_forward": {
            "test_years": [2022],
            "skipped_years": [2021],
            "skipped_year_reasons": {"2021": "insufficient_positives"},
            "per_year": [],
            "summary_all_oos": [],
            "summary_true_unseen": [],
        },
        "risk_tier_reliability": {
            "cutoffs": {
                "R2_min_pd": 0.02,
                "R3_min_pd": 0.04,
                "R4_min_pd": 0.08,
                "R5_min_pd": 0.14,
            },
            "tiers": [
                {
                    "risk_tier": "R1",
                    "count": 100,
                    "share": 1.0,
                    "positive_count": 2,
                    "empirical_event_rate": 0.02,
                    "mean_predicted_pd": 0.015,
                }
            ],
            "is_monotone_non_decreasing": True,
        },
        "taxonomy_drift_psi": {
            "reference_taxonomy": "VAS_TT200_2014",
            "target_taxonomy": "VAS_TT99_2025",
            "reference_rows": 500,
            "target_rows": 200,
            "mean_feature_psi": 0.14,
            "max_feature_psi": 0.268,
            "features_psi_gt_0_25": ["excess_return_12m"],
            "mean_ref_missing_rate": 0.01,
            "mean_tgt_missing_rate": 0.01,
            "feature_drift": [
                {
                    "feature": "excess_return_12m",
                    "psi": 0.268,
                    "ref_missing_rate": 0.01,
                    "tgt_missing_rate": 0.01,
                    "missing_rate_delta": 0.0,
                }
            ],
        },
        "tt99_mrm_gate": {
            "verdict": "DRIFT_BREACH",
            "shadow_mode_active": True,
            "auto_promote_allowed": False,
            "tt99_sample_count": 200,
            "min_shadow_samples": 30,
            "min_ga_samples": 150,
            "psi_breach_threshold": 0.25,
            "missing_jump_threshold": 0.15,
            "summary_vi": "Legacy gate payload.",
        },
        "case_studies": [],
        "limitations": ["Base limitation."],
    }

    legacy_card = ModelCardResponse(**legacy_payload)
    assert legacy_card.survivorship_sensitivity is None
    assert legacy_card.walk_forward.stratified_oos_comparisons is None
    assert legacy_card.walk_forward.tier_occupancy_audit is None
    assert legacy_card.tt99_mrm_gate is not None
    assert legacy_card.tt99_mrm_gate.market_regime_advisory is False
    assert legacy_card.tt99_mrm_gate.market_advisory_features == []
    assert legacy_card.tt99_mrm_gate.active_missing_psi_features == []
    assert legacy_card.tt99_mrm_gate.gate_scope is None
    assert legacy_card.taxonomy_drift_psi.shap_weighted_psi is None
    assert legacy_card.taxonomy_drift_psi.gain_weighted_psi is None
    assert legacy_card.taxonomy_drift_psi.active_feature_max_psi is None
    assert legacy_card.taxonomy_drift_psi.active_missing_psi_features == []
    assert legacy_card.taxonomy_drift_psi.feature_drift[0].domain is None

    surv_dict = compute_survivorship_sensitivity_bounds(
        _sample_audit_report(),
        evaluated_years=[2022, 2023, 2024, 2025],
        observed_rows=6836,
        observed_positives=366,
        regulatory_events=_sample_reg_events(),
    )
    v21_payload = json.loads(json.dumps(legacy_payload))
    v21_payload["survivorship_sensitivity"] = surv_dict
    v21_payload["walk_forward"]["stratified_oos_comparisons"] = {
        "XGBoost_vs_Logit": {
            "equal_year_macro": {
                "delta_point": {"pr_auc": 0.0388, "prg_auc": 0.0412},
                "delta_ci95": {"pr_auc": [0.01, 0.07], "prg_auc": [0.01, 0.08]},
                "p_value_two_sided": {"pr_auc": 0.004, "prg_auc": 0.002},
            },
            "positive_weighted": {
                "delta_point": {"pr_auc": 0.0425, "prg_auc": 0.045},
                "delta_ci95": {"pr_auc": [0.015, 0.075], "prg_auc": [0.012, 0.082]},
                "p_value_two_sided": {"pr_auc": 0.002, "prg_auc": 0.002},
            },
            "per_year_deltas": {"2022": {"pr_auc": 0.0513}},
            "per_year_win_count": {"pr_auc": [4, 4]},
            "evaluated_years": [2022, 2023, 2024, 2025],
            "n_bootstrap_valid": 1000,
            "n_clusters": 600,
        }
    }
    v21_payload["walk_forward"]["tier_occupancy_audit"] = {
        "pooled_is_monotone_non_decreasing": True,
        "all_years_r1_non_empty": True,
        "empty_r1_years": [],
        "min_r1_share_across_years": 0.455,
        "per_year_r1_counts": {"2022": 700},
        "per_year_r1_shares": {"2022": 0.52},
        "empty_tier_years": {"R1": []},
        "evaluated_year_count": 4,
    }
    v21_payload["taxonomy_drift_psi"].update(
        {
            "shap_weighted_psi": 0.021,
            "gain_weighted_psi": 0.019,
            "active_feature_max_psi": 0.044,
            "active_missing_psi_features": [],
        }
    )
    v21_payload["taxonomy_drift_psi"]["feature_drift"][0]["domain"] = "MARKET"
    v21_payload["tt99_mrm_gate"].update(
        {
            "verdict": "READY_FOR_GA",
            "shadow_mode_active": False,
            "auto_promote_allowed": True,
            "gate_scope": "ACCOUNTING_AND_MODEL_OUTPUT",
            "accounting_max_psi": 0.0326,
            "accounting_max_missing_jump": 0.015,
            "score_psi": 0.0188,
            "shap_weighted_psi": 0.021,
            "gain_weighted_psi": 0.019,
            "market_regime_advisory": True,
            "market_advisory_features": ["excess_return_12m"],
            "active_missing_psi_features": [],
        }
    )

    v21_card = ModelCardResponse(**v21_payload)
    assert isinstance(v21_card.survivorship_sensitivity, SurvivorshipSensitivityItem)
    assert isinstance(
        v21_card.survivorship_sensitivity.scenarios["mid"],
        SurvivorshipScenarioItem,
    )
    assert v21_card.survivorship_sensitivity.v3_onset_verified_count == 4
    assert v21_card.walk_forward.stratified_oos_comparisons is not None
    comp = v21_card.walk_forward.stratified_oos_comparisons["XGBoost_vs_Logit"]
    assert isinstance(comp, StratifiedPairComparisonItem)
    assert isinstance(comp.equal_year_macro, StratifiedAggregateItem)
    assert comp.per_year_win_count["pr_auc"] == [4, 4]
    assert isinstance(
        v21_card.walk_forward.tier_occupancy_audit, TierOccupancyAuditItem
    )
    assert v21_card.walk_forward.tier_occupancy_audit.all_years_r1_non_empty is True
    assert v21_card.tt99_mrm_gate is not None
    assert v21_card.tt99_mrm_gate.market_regime_advisory is True
    assert v21_card.tt99_mrm_gate.market_advisory_features == ["excess_return_12m"]
    assert v21_card.taxonomy_drift_psi.shap_weighted_psi == pytest.approx(0.021)
    assert v21_card.taxonomy_drift_psi.feature_drift[0].domain == "MARKET"


def test_format_walk_forward_and_psi_for_card_preserve_v21_fields() -> None:
    """_format_walk_forward_for_card and _format_psi_for_card forward all V2.1 fields."""
    from finintel.ml.tables import _format_psi_for_card, _format_walk_forward_for_card
    from finintel.transform.incremental import MLTransformConfig

    wf_raw = {
        "test_years": [2021, 2022],
        "evaluated_years": [2022],
        "skipped_years": [2021],
        "skipped_year_reasons": {"2021": "insufficient_positives"},
        "per_year": {},
        "yearly_summary_all_oos": {},
        "pooled_oos_cluster_bootstrap": {},
        "yearly_summary_true_unseen": {},
        "pooled_true_unseen_cluster_bootstrap": {},
        "stratified_oos_comparisons": {"XGBoost_vs_Logit": {"n_clusters": 100}},
        "tier_occupancy_audit": {
            "pooled_is_monotone_non_decreasing": True,
            "all_years_r1_non_empty": True,
            "evaluated_year_count": 1,
        },
    }
    wf_card = _format_walk_forward_for_card(wf_raw)
    assert wf_card["stratified_oos_comparisons"] == wf_raw["stratified_oos_comparisons"]
    assert wf_card["tier_occupancy_audit"] == wf_raw["tier_occupancy_audit"]

    psi_raw = {
        "reference_rows": 500,
        "target_rows": 200,
        "mean_feature_psi": 0.14,
        "max_feature_psi": 0.268,
        "features_psi_gt_0_25": ["excess_return_12m"],
        "mean_ref_missing_rate": 0.01,
        "mean_tgt_missing_rate": 0.01,
        "shap_weighted_psi": 0.021,
        "gain_weighted_psi": 0.019,
        "active_feature_max_psi": 0.044,
        "active_missing_psi_features": ["merton_dtd"],
        "feature_drift": {
            "excess_return_12m": {
                "psi": 0.268,
                "ref_missing_rate": 0.01,
                "tgt_missing_rate": 0.01,
                "missing_rate_delta": 0.0,
                "domain": "MARKET",
            }
        },
    }
    psi_card = _format_psi_for_card(psi_raw)
    assert psi_card["feature_drift"][0]["domain"] == "MARKET"
    assert psi_card["shap_weighted_psi"] == pytest.approx(0.021)
    assert psi_card["gain_weighted_psi"] == pytest.approx(0.019)
    assert psi_card["active_feature_max_psi"] == pytest.approx(0.044)
    assert psi_card["active_missing_psi_features"] == ["merton_dtd"]

    cfg = MLTransformConfig()
    assert cfg.survivorship_audit_path is None
    custom_path = Path("data/metadata/survivorship_audit_report.json")
    assert (
        MLTransformConfig(survivorship_audit_path=custom_path).survivorship_audit_path
        == custom_path
    )


def test_survivorship_bounds_lazy_import_hygiene() -> None:
    """Ruling P1: survivorship_bounds has zero top-level ML/numpy/supervised imports."""
    rel = "src/finintel/ml/survivorship_bounds.py"
    tree = ast.parse((REPO_ROOT / rel).read_text(encoding="utf-8"), filename=rel)
    forbidden_roots = {"numpy", "scipy", "sklearn", "xgboost", "shap"}
    for stmt in tree.body:
        if isinstance(stmt, ast.Import):
            for alias in stmt.names:
                root = alias.name.split(".", 1)[0]
                assert root not in forbidden_roots
                assert not alias.name.startswith("finintel.ml.supervised")
        elif isinstance(stmt, ast.ImportFrom) and stmt.module:
            root = stmt.module.split(".", 1)[0]
            assert root not in forbidden_roots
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

from finintel.ml.survivorship_bounds import (
    build_v21_model_card_limitations,
    compute_survivorship_sensitivity_bounds,
)

res = compute_survivorship_sensitivity_bounds(
    {"window": {"start_year": 2018, "end_year": 2025}, "forced_delisting_summary": {"total_forced_delisted_tickers": 10, "covered_in_catalog_count": 8, "missing_from_catalog_count": 2, "by_year": {"2024": {"total_forced": 5, "covered": 4, "missing": 1, "missing_tickers": ["AAA"]}}}},
    evaluated_years=[2024],
    observed_rows=100,
    observed_positives=5,
)
assert res["window_missing_corporate_count"] == 1
lims = build_v21_model_card_limitations(["base"], survivorship_sensitivity=res, regulatory_events=None, evaluated_years=[2024])
assert len(lims) == 2
print("LAZY_SURVIVORSHIP_IMPORT_OK")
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
    assert "LAZY_SURVIVORSHIP_IMPORT_OK" in proc.stdout


def test_resolve_audit_path_and_build_model_card_payload_end_to_end(
    tmp_path: Path,
) -> None:
    """Positive end-to-end test for resolve_audit_path, build_card_survivorship_and_limitations & build_model_card_payload."""
    from datetime import timedelta

    from finintel.ml.survivorship_bounds import (
        build_card_survivorship_and_limitations,
        resolve_audit_path,
    )
    from finintel.ml.supervised.train import train_distress_model
    from finintel.ml.tables import build_model_card_payload
    from finintel.serving.schemas import (
        ModelCardResponse,
        SurvivorshipSensitivityItem,
    )
    from finintel.transform.incremental import MLTransformConfig

    custom_audit = tmp_path / "custom" / "audit.json"
    model_dir = tmp_path / "data" / "metadata" / "ml_models"
    assert (
        resolve_audit_path(
            MLTransformConfig(
                survivorship_audit_path=custom_audit, model_artifact_dir=model_dir
            )
        )
        == custom_audit
    )
    assert (
        resolve_audit_path(MLTransformConfig(model_artifact_dir=model_dir))
        == tmp_path / "data" / "metadata" / "survivorship_audit_report.json"
    )
    assert resolve_audit_path(MLTransformConfig()) is None

    audit_path = tmp_path / "data" / "metadata" / "survivorship_audit_report.json"
    audit_path.parent.mkdir(parents=True, exist_ok=True)
    audit_path.write_text(json.dumps(_sample_audit_report()), encoding="utf-8")
    reg_events = _sample_reg_events()

    cutoffs = {
        "R2_min_pd": 0.02,
        "R3_min_pd": 0.04,
        "R4_min_pd": 0.08,
        "R5_min_pd": 0.14,
    }
    wf_raw: dict[str, Any] = {
        "test_years": [2021, 2022, 2023, 2024, 2025],
        "evaluated_years": [2022, 2023, 2024, 2025],
        "skipped_years": [2021],
        "skipped_year_reasons": {"2021": "insufficient_positives"},
        "per_year": {},
        "yearly_summary_all_oos": {},
        "pooled_oos_cluster_bootstrap": {},
        "yearly_summary_true_unseen": {},
        "pooled_true_unseen_cluster_bootstrap": {},
        "paired_oos_comparisons": {},
        "stratified_oos_comparisons": {
            "XGBoost_vs_Logit": {
                "equal_year_macro": {
                    "delta_point": {"pr_auc": 0.0388, "prg_auc": 0.0412},
                    "delta_ci95": {"pr_auc": [0.01, 0.07], "prg_auc": [0.01, 0.08]},
                    "p_value_two_sided": {"pr_auc": 0.004, "prg_auc": 0.002},
                },
                "positive_weighted": {
                    "delta_point": {"pr_auc": 0.0425, "prg_auc": 0.045},
                    "delta_ci95": {"pr_auc": [0.015, 0.075], "prg_auc": [0.012, 0.082]},
                    "p_value_two_sided": {"pr_auc": 0.002, "prg_auc": 0.002},
                },
                "per_year_deltas": {"2022": {"pr_auc": 0.0513}},
                "per_year_win_count": {"pr_auc": [4, 4]},
                "evaluated_years": [2022, 2023, 2024, 2025],
                "n_bootstrap_valid": 1000,
                "n_clusters": 600,
            }
        },
        "tier_occupancy_audit": {
            "pooled_is_monotone_non_decreasing": True,
            "all_years_r1_non_empty": True,
            "empty_r1_years": [],
            "min_r1_share_across_years": 0.455,
            "per_year_r1_counts": {"2022": 700},
            "per_year_r1_shares": {"2022": 0.52},
            "empty_tier_years": {"R1": []},
            "evaluated_year_count": 4,
        },
        "pooled_oos_risk_tier_reliability": {
            "cutoffs": cutoffs,
            "tiers": [
                {
                    "risk_tier": "R1",
                    "count": 6470,
                    "share": 6470 / 6836,
                    "positive_count": 100,
                    "empirical_event_rate": 100 / 6470,
                    "mean_predicted_pd": 0.015,
                },
                {
                    "risk_tier": "R5",
                    "count": 366,
                    "share": 366 / 6836,
                    "positive_count": 266,
                    "empirical_event_rate": 266 / 366,
                    "mean_predicted_pd": 0.30,
                },
            ],
            "is_monotone_non_decreasing": True,
        },
    }

    surv_direct, lims_direct = build_card_survivorship_and_limitations(
        audit_path, wf_raw, reg_events, "PIT_REGIME_SYMMETRIC"
    )
    assert surv_direct is not None
    assert surv_direct["window_missing_corporate_count"] == 25
    assert surv_direct["v3_onset_verified_count"] == 4
    assert len(lims_direct) == 5
    assert "61/154" in lims_direct[3]
    assert "6/7" in lims_direct[4] and "4/4" in lims_direct[4]

    def _make_panel(
        issuers_count: int, q_dates: list[date], pos_issuers: set[int]
    ) -> pl.DataFrame:
        rows: list[dict[str, Any]] = []
        for i in range(issuers_count):
            is_pos = i in pos_issuers
            for q_idx, p_end in enumerate(q_dates):
                avail = p_end + timedelta(days=30)
                target = 1 if (is_pos and q_idx % 2 == 0) else 0
                rows.append(
                    {
                        "issuer_id": f"ISS{i:02d}",
                        "accounting_regime": "CORPORATE",
                        "statement_scope": "CONSOLIDATED",
                        "taxonomy_version": "VAS_TT200_2014",
                        "icb_code_level2": "5000",
                        "period_end_date": p_end,
                        "_period_available_at": avail,
                        "label_available_at": avail + timedelta(days=365),
                        "already_distressed_at_t": False,
                        "distress_target": target,
                        "roa": -0.05 if target == 1 else 0.08 + 0.002 * i,
                        "interest_coverage": 0.4 if target == 1 else 4.5 + 0.1 * i,
                        "altman_z_double_prime": 0.8 if target == 1 else 3.2 + 0.05 * i,
                    }
                )
        return pl.DataFrame(rows)

    train_df = _make_panel(
        8,
        [
            date(2020, 3, 31),
            date(2020, 6, 30),
            date(2020, 9, 30),
            date(2020, 12, 31),
            date(2021, 3, 31),
            date(2021, 6, 30),
            date(2021, 9, 30),
            date(2021, 12, 31),
        ],
        pos_issuers={0, 1, 2},
    )
    val_df = _make_panel(
        6,
        [date(2023, 3, 31), date(2023, 6, 30)],
        pos_issuers={0, 1},
    )
    training = train_distress_model(
        train_df,
        val_df,
        features=("roa", "interest_coverage"),
        min_unique_positive_issuers=2,
    )

    eval_report = {
        "taxonomy_drift_psi": {
            "reference_rows": 500,
            "target_rows": 200,
            "mean_feature_psi": 0.03,
            "max_feature_psi": 0.04,
            "features_psi_gt_0_25": [],
            "mean_ref_missing_rate": 0.01,
            "mean_tgt_missing_rate": 0.01,
            "shap_weighted_psi": 0.021,
            "gain_weighted_psi": 0.019,
            "active_feature_max_psi": 0.04,
            "active_missing_psi_features": [],
            "feature_drift": {
                "roa": {
                    "psi": 0.04,
                    "ref_missing_rate": 0.01,
                    "tgt_missing_rate": 0.01,
                    "missing_rate_delta": 0.0,
                    "domain": "VAS_ACCOUNTING",
                },
                "interest_coverage": {
                    "psi": 0.02,
                    "ref_missing_rate": 0.01,
                    "tgt_missing_rate": 0.01,
                    "missing_rate_delta": 0.0,
                    "domain": "VAS_ACCOUNTING",
                },
            },
            "tt99_mrm_gate": {
                "verdict": "READY_FOR_GA",
                "shadow_mode_active": False,
                "auto_promote_allowed": True,
                "tt99_sample_count": 200,
                "min_shadow_samples": 30,
                "min_ga_samples": 150,
                "psi_breach_threshold": 0.25,
                "missing_jump_threshold": 0.15,
                "gate_scope": "ACCOUNTING_AND_MODEL_OUTPUT",
                "accounting_max_psi": 0.04,
                "accounting_max_missing_jump": 0.0,
                "score_psi": 0.0188,
                "shap_weighted_psi": 0.021,
                "gain_weighted_psi": 0.019,
                "market_regime_advisory": True,
                "market_advisory_features": ["excess_return_12m"],
                "active_missing_psi_features": [],
                "summary_vi": "Đạt chuẩn kiểm định MRM TT99/2025.",
            },
        }
    }

    empty = pl.DataFrame()
    card = build_model_card_payload(
        training=training,
        evaluation_report=eval_report,
        facts=empty,
        issuers=empty,
        eligible_scored_quarters=empty,
        scores_table=empty,
        as_of=date(2026, 8, 15),
        run_id="test_v21_e2e_card",
        feature_set="sector_adjusted",
        selected_features=("roa", "interest_coverage"),
        statement_scope="CONSOLIDATED",
        taxonomy_version="VAS_TT200_2014",
        target_mode="REGULATORY_DISTRESS",
        peer_standardization_mode="PIT_REGIME_SYMMETRIC",
        require_exact_filing=True,
        reference_frame=val_df,
        regulatory_events=reg_events,
        precomputed_walk_forward=wf_raw,
        survivorship_audit_path=audit_path,
    )

    assert card["survivorship_sensitivity"] == surv_direct
    assert card["limitations"] == lims_direct
    for line in card["limitations"]:
        assert not _FORBIDDEN_COMPLIANCE_RE.search(line)

    validated = ModelCardResponse.model_validate(
        {"snapshot_id": "snap_v21_e2e", **card}
    )
    assert isinstance(validated.survivorship_sensitivity, SurvivorshipSensitivityItem)
    assert validated.survivorship_sensitivity.window_missing_corporate_count == 25
    assert validated.survivorship_sensitivity.v3_onset_verified_count == 4
    assert validated.survivorship_sensitivity.scenarios["mid"].adjusted_base_rate == (
        pytest.approx((366 + 25 * 3.5) / (6836 + 25 * 8.0), rel=1e-9)
    )
    assert validated.walk_forward.stratified_oos_comparisons is not None
    assert validated.walk_forward.tier_occupancy_audit is not None
    assert validated.taxonomy_drift_psi.shap_weighted_psi == pytest.approx(0.021)
    assert validated.taxonomy_drift_psi.feature_drift[0].domain == "VAS_ACCOUNTING"
    assert validated.tt99_mrm_gate is not None
    assert validated.tt99_mrm_gate.market_regime_advisory is True


def test_survivorship_helpers_ignore_none_tickers_resolve_str_paths_and_preserve_zero_samples(
    tmp_path: Path,
) -> None:
    """Pin _tks None guard, resolve_audit_path str + metadata_dir/ml_models layout, and sample_count == 0 preservation."""
    from types import SimpleNamespace

    from finintel.ml.survivorship_bounds import (
        _tks,
        load_survivorship_sensitivity_from_walk_forward,
        resolve_audit_path,
    )

    assert _tks([None, "ROS", "  ", None, " art "]) == ["ROS", "ART"]
    assert _tks(None) == []

    # metadata_dir/ml_models layout (config.py:67) with string model_artifact_dir
    meta_root = tmp_path / "custom_meta_dir"
    ml_models_dir = meta_root / "ml_models"
    ml_models_dir.mkdir(parents=True)
    sibling_audit = meta_root / "survivorship_audit_report.json"
    sibling_audit.write_text(json.dumps(_sample_audit_report()), encoding="utf-8")

    cfg_str_meta = SimpleNamespace(
        survivorship_audit_path=None,
        model_artifact_dir=str(ml_models_dir),
    )
    assert resolve_audit_path(cfg_str_meta) == sibling_audit.resolve()

    # Fallback data/models/... layout with string model_artifact_dir
    cfg_str_models = SimpleNamespace(
        survivorship_audit_path=None,
        model_artifact_dir=str(tmp_path / "alt_data" / "models" / "v2"),
    )
    assert (
        resolve_audit_path(cfg_str_models)
        == (
            tmp_path / "alt_data" / "metadata" / "survivorship_audit_report.json"
        ).resolve()
    )

    # Explicit sample_count == 0 must not fall through to common_sample_count / total_sample_count
    wf_zero_samples = {
        "evaluated_years": [2024],
        "per_year": {
            "2024": {
                "test": {
                    "sample_count": 0,
                    "common_sample_count": 1500,
                    "total_sample_count": 2000,
                    "positive_count": 0,
                }
            }
        },
    }
    assert (
        load_survivorship_sensitivity_from_walk_forward(
            sibling_audit, wf_raw=wf_zero_samples, regulatory_events=None
        )
        is None
    )
