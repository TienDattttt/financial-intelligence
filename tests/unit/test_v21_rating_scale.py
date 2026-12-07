"""Unit tests for Task 2 / Fix #1A (Bayes LR Master Scale, tier occupancy audit) and Ruling T1-C2."""

from __future__ import annotations

from datetime import date
from typing import Any, cast

import numpy as np
import polars as pl
import pytest

from finintel.exceptions import ContractViolationError
from finintel.ml.supervised import train as train_mod
from finintel.ml.supervised.rating_scale import (
    DEFAULT_BAYES_LR_MULTIPLIERS,
    MASTER_SCALE_METHOD,
    compute_bayes_lr_master_scale_cutoffs,
    evaluate_tier_occupancy_and_monotonicity,
    resolve_master_scale_anchor_prior,
)
from finintel.ml.supervised.train import (
    RISK_TIER_LABELS,
    TrainingResult,
    adjust_prior_shift_probabilities,
    assign_risk_tiers,
    compute_ttc_risk_tier_cutoffs,
    evaluate_per_event_type_recall,
    export_risk_tier_cutoffs_spec,
)
from finintel.ml.unsupervised import CrossSectionalPreprocessor


def test_bayes_lr_cutoffs_exact_algebra_and_strict_order() -> None:
    """Bayes LR Master Scale matches Tasche (2013) odds formula and is strictly ordered in (0, 1)."""
    assert DEFAULT_BAYES_LR_MULTIPLIERS == (0.75, 1.50, 3.00, 5.00)
    assert MASTER_SCALE_METHOD == "BAYES_LR_MASTER_SCALE"

    base_rate = 0.05
    odds = base_rate / (1.0 - base_rate)
    expected = tuple((m * odds) / (1.0 + m * odds) for m in (0.75, 1.50, 3.00, 5.00))
    cutoffs = compute_bayes_lr_master_scale_cutoffs(base_rate)
    assert len(cutoffs) == 4
    assert cutoffs == pytest.approx(expected, rel=1e-12, abs=0.0)
    assert 0.0 < cutoffs[0] < cutoffs[1] < cutoffs[2] < cutoffs[3] < 1.0

    # Thin delegation wrapper in train.py matches identically regardless of oof_probs.
    assert compute_ttc_risk_tier_cutoffs(
        np.array([0.001, 0.002]), base_rate=base_rate
    ) == pytest.approx(cutoffs, rel=1e-12, abs=0.0)


def test_bayes_lr_tiers_strictly_invariant_under_saerens_prior_shift() -> None:
    """Review Focus #5: R1..R5 tier assignment is bit-for-bit invariant under Saerens prior-shift."""
    pi_source = 0.0679
    pi_target = 0.0490
    p_raw = np.concatenate(
        [
            np.array([0.0, 0.005, 0.03, 0.055, 0.11, 0.21, 0.45, 0.90, 1.0, np.nan]),
            np.linspace(0.001, 0.95, 500),
        ]
    )
    p_adj = adjust_prior_shift_probabilities(
        p_raw, source_prior=pi_source, target_prior=pi_target
    )
    c_raw = compute_bayes_lr_master_scale_cutoffs(pi_source)
    c_adj = compute_bayes_lr_master_scale_cutoffs(pi_target)

    assert c_raw != c_adj
    assert all(adj < raw for adj, raw in zip(c_adj, c_raw, strict=True))

    tiers_raw = assign_risk_tiers(p_raw, c_raw)
    tiers_adj = assign_risk_tiers(p_adj, c_adj)
    assert tiers_raw == tiers_adj
    assert set(t for t in tiers_raw if t is not None) == set(RISK_TIER_LABELS)

    # Also verify upward prior shift invariance.
    pi_up = 0.0950
    p_up = adjust_prior_shift_probabilities(
        p_raw, source_prior=pi_source, target_prior=pi_up
    )
    c_up = compute_bayes_lr_master_scale_cutoffs(pi_up)
    assert c_up != c_raw
    assert assign_risk_tiers(p_raw, c_raw) == assign_risk_tiers(p_up, c_up)


def test_bayes_lr_rejects_invalid_multipliers_and_clamps_degenerate_base_rate() -> None:
    """Review Focus #5: invalid multipliers raise ContractViolationError; degenerate base_rate clamps safely."""
    bad_multipliers: list[object] = [
        (True, 1.5, 3.0, 5.0),
        (0.75, 1.5, 3.0, np.bool_(True)),
        (False, 1.5, 3.0, 5.0),
        (float("nan"), 1.5, 3.0, 5.0),
        (0.75, float("inf"), 3.0, 5.0),
        (0.75, 1.5, float("-inf"), 5.0),
        (0.0, 1.5, 3.0, 5.0),
        (-0.5, 1.5, 3.0, 5.0),
        (0.75, 1.5, 3.0),
        (0.75, 1.5, 3.0, 5.0, 7.0),
        (),
        (0.75, 1.5, 1.5, 5.0),
        (0.75, 3.0, 1.5, 5.0),
        "abcd",
        None,
        123,
    ]
    for bad in bad_multipliers:
        with pytest.raises(ContractViolationError):
            compute_bayes_lr_master_scale_cutoffs(0.05, multipliers=cast(Any, bad))

    fallback_cutoffs = compute_bayes_lr_master_scale_cutoffs(0.02)
    low_clamp_cutoffs = compute_bayes_lr_master_scale_cutoffs(1e-4)
    high_clamp_cutoffs = compute_bayes_lr_master_scale_cutoffs(0.5)

    for degenerate in (
        0.0,
        -0.1,
        float("nan"),
        float("inf"),
        float("-inf"),
        1.0,
        1.5,
        cast(Any, True),
    ):
        cutoffs = compute_bayes_lr_master_scale_cutoffs(degenerate)
        assert 0.0 < cutoffs[0] < cutoffs[1] < cutoffs[2] < cutoffs[3] < 1.0
        assert cutoffs == pytest.approx(fallback_cutoffs, rel=1e-12, abs=0.0)

    assert compute_bayes_lr_master_scale_cutoffs(1e-7) == pytest.approx(
        low_clamp_cutoffs, rel=1e-12, abs=0.0
    )
    assert compute_bayes_lr_master_scale_cutoffs(0.8) == pytest.approx(
        high_clamp_cutoffs, rel=1e-12, abs=0.0
    )


def test_resolve_master_scale_anchor_prior_precedence() -> None:
    """Anchor prior selects target_prior when shifted, calibration_prevalence otherwise, else train_prevalence."""
    assert resolve_master_scale_anchor_prior(
        prior_shift_applied=True,
        prior_shift_target_prior=0.049,
        calibration_prevalence=0.0679,
        train_prevalence=0.052,
    ) == pytest.approx(0.049)

    # Ruling R15: unshifted Platt model anchors on calibration_prevalence, not train_prevalence.
    assert resolve_master_scale_anchor_prior(
        prior_shift_applied=False,
        prior_shift_target_prior=0.049,
        calibration_prevalence=0.0679,
        train_prevalence=0.052,
    ) == pytest.approx(0.0679)

    # Falls back to train_prevalence only when calibration_prevalence is None or invalid.
    for missing_or_invalid in (None, 0.0, -0.1, 1.0, float("nan"), cast(Any, True)):
        assert resolve_master_scale_anchor_prior(
            prior_shift_applied=False,
            prior_shift_target_prior=None,
            calibration_prevalence=cast(Any, missing_or_invalid),
            train_prevalence=0.052,
        ) == pytest.approx(0.052)

    # Shifted flag with missing target falls back to calibration_prevalence then train_prevalence.
    assert resolve_master_scale_anchor_prior(
        prior_shift_applied=True,
        prior_shift_target_prior=None,
        calibration_prevalence=0.0679,
        train_prevalence=0.052,
    ) == pytest.approx(0.0679)


def test_evaluate_tier_occupancy_detects_empty_r1_and_handles_legacy_missing_per_year() -> (
    None
):
    """Per-year tier occupancy flags Empty-R1 years and tolerates legacy fixtures omitting risk_tier_reliability."""

    def _year_entry(counts: dict[str, int]) -> dict[str, Any]:
        total = max(1, sum(counts.values()))
        return {
            "test": {
                "risk_tier_reliability": {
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
            }
        }

    empty_r1_per_year = {
        "2022": _year_entry({"R1": 1200, "R2": 500, "R3": 200, "R4": 60, "R5": 40}),
        "2023": _year_entry({"R1": 0, "R2": 1800, "R3": 300, "R4": 120, "R5": 80}),
        "2024": _year_entry({"R1": 0, "R2": 1750, "R3": 310, "R4": 140, "R5": 82}),
        "2025": _year_entry({"R1": 1100, "R2": 600, "R3": 300, "R4": 120, "R5": 80}),
    }
    audit_empty = evaluate_tier_occupancy_and_monotonicity(
        empty_r1_per_year,
        {"is_monotone_non_decreasing": False},
    )
    assert audit_empty["pooled_is_monotone_non_decreasing"] is False
    assert audit_empty["all_years_r1_non_empty"] is False
    assert audit_empty["empty_r1_years"] == ["2023", "2024"]
    assert audit_empty["min_r1_share_across_years"] == pytest.approx(0.0)
    assert audit_empty["per_year_r1_counts"] == {
        "2022": 1200,
        "2023": 0,
        "2024": 0,
        "2025": 1100,
    }
    assert audit_empty["per_year_r1_shares"] == {
        "2022": pytest.approx(1200 / 2000),
        "2023": pytest.approx(0.0),
        "2024": pytest.approx(0.0),
        "2025": pytest.approx(1100 / 2200),
    }
    assert audit_empty["empty_tier_years"]["R1"] == ["2023", "2024"]
    assert audit_empty["evaluated_year_count"] == 4

    populated_per_year = {
        "2022": _year_entry({"R1": 450, "R2": 300, "R3": 150, "R4": 100, "R5": 0}),
        "2023": _year_entry({"R1": 520, "R2": 280, "R3": 120, "R4": 50, "R5": 30}),
        "2024": _year_entry({"R1": 610, "R2": 240, "R3": 90, "R4": 40, "R5": 20}),
    }
    audit_ok = evaluate_tier_occupancy_and_monotonicity(
        populated_per_year,
        {"is_monotone_non_decreasing": True},
    )
    assert audit_ok["pooled_is_monotone_non_decreasing"] is True
    assert audit_ok["all_years_r1_non_empty"] is True
    assert audit_ok["empty_r1_years"] == []
    assert audit_ok["min_r1_share_across_years"] == pytest.approx(0.45)
    assert audit_ok["per_year_r1_counts"] == {"2022": 450, "2023": 520, "2024": 610}
    assert audit_ok["per_year_r1_shares"] == {
        "2022": pytest.approx(0.45),
        "2023": pytest.approx(0.52),
        "2024": pytest.approx(0.61),
    }
    assert audit_ok["empty_tier_years"]["R1"] == []
    assert audit_ok["empty_tier_years"]["R5"] == ["2022"]
    assert audit_ok["evaluated_year_count"] == 3

    # Fallback when tier dicts omit "share": computes cnt / total_count.
    no_share_per_year = {
        "2024": {
            "test": {
                "risk_tier_reliability": {
                    "tiers": [
                        {"risk_tier": "R1", "count": 30},
                        {"risk_tier": "R2", "count": 70},
                    ]
                }
            }
        }
    }
    audit_no_share = evaluate_tier_occupancy_and_monotonicity(no_share_per_year, None)
    assert audit_no_share["per_year_r1_counts"] == {"2024": 30}
    assert audit_no_share["per_year_r1_shares"] == {"2024": pytest.approx(0.3)}

    legacy_per_year: dict[str, Any] = {
        "2022": {"test": {"models": {}}},
        "2023": {"test": {}},
    }
    audit_legacy = evaluate_tier_occupancy_and_monotonicity(legacy_per_year, None)
    assert audit_legacy["pooled_is_monotone_non_decreasing"] is False
    assert audit_legacy["all_years_r1_non_empty"] is None
    assert audit_legacy["min_r1_share_across_years"] is None
    assert audit_legacy["per_year_r1_counts"] == {}
    assert audit_legacy["per_year_r1_shares"] == {}
    assert audit_legacy["empty_r1_years"] == []
    assert audit_legacy["evaluated_year_count"] == 0


def test_export_risk_tier_cutoffs_spec_includes_master_scale_metadata() -> None:
    """export_risk_tier_cutoffs_spec includes Bayes LR Master Scale metadata and ordered cutoffs."""
    anchor = 0.049
    cutoffs = compute_bayes_lr_master_scale_cutoffs(anchor)
    dummy_prep = CrossSectionalPreprocessor(features=("roa",))
    result = TrainingResult(
        features=("roa",),
        preprocessor=dummy_prep,
        classifier=cast(Any, None),
        calibrated=cast(Any, None),
        baseline_logit=cast(Any, None),
        validation_metrics={},
        train_prevalence=0.055,
        risk_tier_cutoffs=cutoffs,
        calibration_prevalence=0.0679,
        prior_shift_calibration="prior_adjusted_recent8q",
        prior_shift_applied=True,
        prior_shift_target_prior=anchor,
    )
    spec = export_risk_tier_cutoffs_spec(result)
    assert spec["method"] == "BAYES_LR_MASTER_SCALE"
    assert spec["lr_multipliers"] == [0.75, 1.5, 3.0, 5.0]
    assert spec["anchor_prior"] == pytest.approx(anchor)
    assert spec["tier_labels"] == list(RISK_TIER_LABELS)
    assert spec["R2_min_pd"] == pytest.approx(cutoffs[0])
    assert spec["R3_min_pd"] == pytest.approx(cutoffs[1])
    assert spec["R4_min_pd"] == pytest.approx(cutoffs[2])
    assert spec["R5_min_pd"] == pytest.approx(cutoffs[3])

    # Unshifted Platt result anchors on calibration_prevalence (Ruling R15).
    unshifted_cutoffs = compute_bayes_lr_master_scale_cutoffs(0.0679)
    unshifted_result = TrainingResult(
        features=("roa",),
        preprocessor=dummy_prep,
        classifier=cast(Any, None),
        calibrated=cast(Any, None),
        baseline_logit=cast(Any, None),
        validation_metrics={},
        train_prevalence=0.055,
        risk_tier_cutoffs=unshifted_cutoffs,
        calibration_prevalence=0.0679,
        prior_shift_applied=False,
    )
    unshifted_spec = export_risk_tier_cutoffs_spec(unshifted_result)
    assert unshifted_spec["anchor_prior"] == pytest.approx(0.0679)
    assert unshifted_spec["method"] == "BAYES_LR_MASTER_SCALE"


def test_evaluate_per_event_type_recall_respects_merton_effective_trade_date(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Ruling T1-C2: Saturday filing with Monday merton_effective_trade_date excludes Monday FIRST_ENTRY."""
    sat_filing = date(2025, 1, 4)
    mon_trade = date(2025, 1, 6)
    wed_later = date(2025, 1, 8)

    test_df = pl.DataFrame(
        {
            "issuer_id": ["AAA", "BBB"],
            "accounting_regime": ["CORPORATE", "CORPORATE"],
            "statement_scope": ["CONSOLIDATED", "CONSOLIDATED"],
            "taxonomy_version": ["VAS_TT200_2014", "VAS_TT200_2014"],
            "altman_z_double_prime": [1.5, 2.5],
            "_period_available_at": [sat_filing, sat_filing],
            "merton_effective_trade_date": [mon_trade, mon_trade],
            "distress_target": [1, 0],
        }
    )

    dummy_prep = CrossSectionalPreprocessor(features=("roa",))
    trained = TrainingResult(
        features=("roa",),
        preprocessor=dummy_prep,
        classifier=cast(Any, None),
        calibrated=cast(Any, None),
        baseline_logit=cast(Any, None),
        validation_metrics={},
        f2_thresholds={
            "Baseline_1_AltmanZ": 0.5,
            "Baseline_2_Logit": 0.5,
            "XGBoost": 0.5,
        },
    )

    def _fake_score_three(
        _trained: object, df: pl.DataFrame, *, target: str
    ) -> tuple[
        np.ndarray[tuple[int, ...], np.dtype[np.int8]],
        np.ndarray[tuple[int, ...], np.dtype[np.float64]],
        np.ndarray[tuple[int, ...], np.dtype[np.float64]],
        np.ndarray[tuple[int, ...], np.dtype[np.float64]],
        np.ndarray[tuple[int, ...], np.dtype[np.bool_]],
    ]:
        y = df[target].to_numpy().astype(np.int8)
        p = np.where(y == 1, 0.8, 0.1).astype(np.float64)
        mask = np.ones(len(y), dtype=bool)
        return y, p, p, p, mask

    monkeypatch.setattr(train_mod, "_score_three_models", _fake_score_three)

    monday_only_events = pl.DataFrame(
        {
            "issuer_id": ["AAA"],
            "event_date": [mon_trade],
            "event_type": ["CONTROL"],
            "event_stage": ["FIRST_ENTRY"],
        },
        schema={
            "issuer_id": pl.String,
            "event_date": pl.Date,
            "event_type": pl.String,
            "event_stage": pl.String,
        },
    )
    res_mon = evaluate_per_event_type_recall(trained, test_df, monday_only_events)
    assert res_mon["common_positive_count"] == 1
    assert res_mon["attributed_positive_count"] == 0
    assert res_mon["unattributed_positive_count"] == 1
    assert res_mon["per_event_type"]["CONTROL"]["support"] == 0

    # A strictly later Wednesday event after Monday merton_effective_trade_date IS attributed.
    mon_and_wed_events = pl.DataFrame(
        {
            "issuer_id": ["AAA", "AAA"],
            "event_date": [mon_trade, wed_later],
            "event_type": ["CONTROL", "SUSPENSION"],
            "event_stage": ["FIRST_ENTRY", "FIRST_ENTRY"],
        },
        schema={
            "issuer_id": pl.String,
            "event_date": pl.Date,
            "event_type": pl.String,
            "event_stage": pl.String,
        },
    )
    res_wed = evaluate_per_event_type_recall(trained, test_df, mon_and_wed_events)
    assert res_wed["attributed_positive_count"] == 1
    assert res_wed["per_event_type"]["CONTROL"]["support"] == 0
    assert res_wed["per_event_type"]["SUSPENSION"]["support"] == 1
    assert res_wed["per_event_type"]["SUSPENSION"]["hits"]["XGBoost"] == 1


def test_walk_forward_wires_tier_occupancy_audit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """run_expanding_walk_forward_evaluation attaches tier_occupancy_audit from per_year and pooled reliability."""
    from finintel.ml.supervised.train import (
        evaluate_risk_tier_reliability,
        run_expanding_walk_forward_evaluation,
    )

    def _mk_df(
        issuer_ids: list[str], targets: list[int], probs: list[float]
    ) -> pl.DataFrame:
        return pl.DataFrame(
            {
                "issuer_id": issuer_ids,
                "accounting_regime": ["CORPORATE"] * len(issuer_ids),
                "statement_scope": ["CONSOLIDATED"] * len(issuer_ids),
                "taxonomy_version": ["VAS_TT200_2014"] * len(issuer_ids),
                "altman_z_double_prime": [2.0] * len(issuer_ids),
                "_period_available_at": [date(2022, 1, 1)] * len(issuer_ids),
                "distress_target": targets,
                "_stub_p": probs,
            }
        )

    fake_splits = {
        2022: {
            "train": _mk_df(["TR1"], [0], [0.01]),
            "test": _mk_df(["A1", "A2"], [0, 1], [0.005, 0.25]),
        },
        2023: {
            "train": _mk_df(["TR2"], [0], [0.01]),
            "test": _mk_df(["B1", "B2"], [0, 1], [0.08, 0.25]),
        },
    }
    monkeypatch.setattr(
        train_mod,
        "build_expanding_walk_forward_splits",
        lambda *a, **kw: fake_splits,
    )
    dummy_prep = CrossSectionalPreprocessor(features=("roa",))
    cutoffs = compute_bayes_lr_master_scale_cutoffs(0.05)
    fake_trained = TrainingResult(
        features=("roa",),
        preprocessor=dummy_prep,
        classifier=cast(Any, None),
        calibrated=cast(Any, None),
        baseline_logit=cast(Any, None),
        validation_metrics={},
        train_prevalence=0.05,
        risk_tier_cutoffs=cutoffs,
        f2_thresholds={
            "Baseline_1_AltmanZ": 0.5,
            "Baseline_2_Logit": 0.5,
            "XGBoost": 0.5,
        },
    )
    monkeypatch.setattr(
        train_mod, "train_distress_model", lambda *a, **kw: fake_trained
    )

    def _fake_eval(_trained: object, df: pl.DataFrame, **kw: Any) -> dict[str, Any]:
        y = df["distress_target"].to_numpy().astype(np.int8)
        p = df["_stub_p"].to_numpy().astype(np.float64)
        return {
            "common_sample_count": int(len(y)),
            "positive_count": int((y == 1).sum()),
            "unique_positive_issuers": int((y == 1).sum()),
            "models": {
                m: {
                    "roc_auc": 0.8,
                    "pr_auc": 0.5,
                    "brier_score": 0.1,
                    "brier_skill_score": 0.1,
                    "recall_at_top_5_percent": 0.5,
                    "recall_at_top_10_percent": 0.5,
                }
                for m in ("Baseline_1_AltmanZ", "Baseline_2_Logit", "XGBoost")
            },
            "risk_tier_reliability": evaluate_risk_tier_reliability(y, p, cutoffs),
        }

    monkeypatch.setattr(train_mod, "evaluate_distress_models", _fake_eval)
    monkeypatch.setattr(train_mod, "filter_true_unseen_issuers", lambda df, **kw: df)
    monkeypatch.setattr(
        train_mod,
        "_score_three_models",
        lambda _t, df, *, target: (
            df[target].to_numpy().astype(np.int8),
            df["_stub_p"].to_numpy().astype(np.float64),
            df["_stub_p"].to_numpy().astype(np.float64),
            df["_stub_p"].to_numpy().astype(np.float64),
            np.ones(df.height, dtype=bool),
        ),
    )

    wf = run_expanding_walk_forward_evaluation(
        pl.DataFrame(),
        pl.DataFrame(),
        as_of=date(2024, 1, 1),
        test_years=(2022, 2023),
        n_bootstrap=10,
    )
    audit = wf["tier_occupancy_audit"]
    assert audit["evaluated_year_count"] == 2
    assert audit["all_years_r1_non_empty"] is False
    assert audit["empty_r1_years"] == ["2023"]
    assert audit["per_year_r1_counts"] == {"2022": 1, "2023": 0}
    assert audit["per_year_r1_shares"] == {
        "2022": pytest.approx(0.5),
        "2023": pytest.approx(0.0),
    }
    assert audit["pooled_is_monotone_non_decreasing"] is True
