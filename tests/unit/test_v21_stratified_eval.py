"""Unit tests for Task 3 / Fix #2B (pure-NumPy PRG-AUC and stratified within-year paired cluster bootstrap)."""

from __future__ import annotations

from datetime import date
from typing import Any, cast

import numpy as np
import polars as pl
import pytest
from numpy.typing import NDArray

from finintel.exceptions import ContractViolationError
from finintel.ml.supervised import train as train_mod
from finintel.ml.supervised.stratified_eval import (
    METRIC_KEYS,
    compute_prg_auc,
    stratified_paired_cluster_bootstrap_delta,
)
from finintel.ml.supervised.train import (
    TrainingResult,
    paired_cluster_bootstrap_delta,
    run_expanding_walk_forward_evaluation,
    select_champion_model,
)
from finintel.ml.unsupervised import CrossSectionalPreprocessor


def _logit(p: NDArray[np.float64]) -> NDArray[np.float64]:
    clipped = np.clip(p, 1e-6, 1.0 - 1e-6)
    return np.log(clipped / (1.0 - clipped))


def _sigmoid(z: NDArray[np.float64]) -> NDArray[np.float64]:
    return 1.0 / (1.0 + np.exp(-z))


def test_compute_prg_auc_exact_properties_and_tie_handling() -> None:
    """Flach & Kull (2015) PRG-AUC handles ties, crossings, invariance, and edge cases exactly."""
    assert METRIC_KEYS == ("pr_auc", "prg_auc", "roc_auc", "brier_score")

    # Perfect ranker (distinct and tied within classes) -> exact 1.0.
    y_perfect = np.array([1, 1, 1, 0, 0, 0, 0], dtype=np.int8)
    s_perfect = np.array([0.95, 0.85, 0.80, 0.30, 0.20, 0.10, 0.05])
    s_perfect_tied = np.array([0.90, 0.90, 0.90, 0.10, 0.10, 0.10, 0.10])
    assert compute_prg_auc(y_perfect, s_perfect) == pytest.approx(1.0, abs=1e-12)
    assert compute_prg_auc(y_perfect, s_perfect_tied) == pytest.approx(1.0, abs=1e-12)

    # Constant / all-tied scores -> exact 0.0 (no NaN or ZeroDivisionError).
    assert compute_prg_auc(y_perfect, np.full_like(s_perfect, 0.25)) == pytest.approx(
        0.0, abs=1e-12
    )

    # Exact hand-calculated partial tie straddling tp_zero_recg = 3*3/6 = 1.5:
    # Points: (1,0) -> (2,1) -> (3,1) -> (3,3); crossing at (1.5, 0.5).
    y_tie = np.array([1, 1, 0, 1, 0, 0], dtype=np.int8)
    s_tie = np.array([0.9, 0.7, 0.7, 0.5, 0.3, 0.3])
    assert compute_prg_auc(y_tie, s_tie) == pytest.approx(7.0 / 12.0, abs=1e-12)

    # Exact hit on tp_zero_recg (TP[k] == tp_zero_recg) with vertical FP step at recG=0.
    y_exact_hit = np.array([1, 0, 1, 0], dtype=np.int8)
    s_exact_hit = np.array([0.9, 0.8, 0.5, 0.2])
    assert compute_prg_auc(y_exact_hit, s_exact_hit) == pytest.approx(0.25, abs=1e-12)

    # Inverted ranker -> strictly negative (< 0.0).
    y_inv = np.array([1, 1, 0, 0], dtype=np.int8)
    s_inv = np.array([0.1, 0.2, 0.8, 0.9])
    prg_inv = compute_prg_auc(y_inv, s_inv)
    assert prg_inv is not None
    assert prg_inv == pytest.approx(-0.5, abs=1e-12)

    # Strictly monotone increasing transformation -> identical PRG-AUC (<= 1e-12).
    rng = np.random.default_rng(11)
    y_mix = np.array([1] * 15 + [0] * 45, dtype=np.int8)
    s_mix = rng.uniform(0.05, 0.95, size=y_mix.size)
    s_mix[0:3] = s_mix[15:18] = 0.55  # Include ties across classes.
    prg_raw = compute_prg_auc(y_mix, s_mix)
    prg_sig = compute_prg_auc(y_mix, _sigmoid(3.0 * s_mix - 1.0))
    prg_exp = compute_prg_auc(y_mix, np.exp(4.0 * s_mix))
    assert prg_raw is not None and prg_sig is not None and prg_exp is not None
    assert prg_raw == pytest.approx(prg_sig, abs=1e-12)
    assert prg_raw == pytest.approx(prg_exp, abs=1e-12)

    # Non-finite score filtering leaves aligned finite rows only.
    y_nf = np.append(y_tie, np.array([1, 0], dtype=np.int8))
    s_nf = np.append(s_tie, np.array([np.nan, np.inf]))
    assert compute_prg_auc(y_nf, s_nf) == pytest.approx(7.0 / 12.0, abs=1e-12)

    # Single-class, empty, or all-non-finite -> None.
    assert compute_prg_auc(np.zeros(10, dtype=np.int8), np.linspace(0, 1, 10)) is None
    assert compute_prg_auc(np.ones(10, dtype=np.int8), np.linspace(0, 1, 10)) is None
    assert compute_prg_auc(np.empty(0, dtype=np.int8), np.empty(0)) is None
    assert (
        compute_prg_auc(np.array([0, 1], dtype=np.int8), np.array([np.nan, np.inf]))
        is None
    )

    # Shape mismatch or invalid labels -> ContractViolationError.
    with pytest.raises(ContractViolationError):
        compute_prg_auc(np.array([0, 1], dtype=np.int8), np.array([0.1, 0.2, 0.3]))
    with pytest.raises(ContractViolationError):
        compute_prg_auc(np.array([0, 2], dtype=np.int8), np.array([0.1, 0.9]))


def test_stratified_paired_bootstrap_is_strictly_invariant_to_per_year_saerens_shifts() -> (
    None
):
    """Per-year Saerens logit shifts perturb pooled deltas but leave stratified ranking deltas invariant."""
    rng = np.random.default_rng(101)
    years_list = [2022, 2023, 2024, 2025]
    n_issuers = 60

    y_parts: list[NDArray[np.int8]] = []
    a_parts: list[NDArray[np.float64]] = []
    b_parts: list[NDArray[np.float64]] = []
    c_parts: list[NDArray[Any]] = []
    yr_parts: list[NDArray[np.int32]] = []

    for yr in years_list:
        iss = np.array([f"ISS_{i:02d}" for i in range(n_issuers)])
        y_yr = np.array([1] * 10 + [0] * (n_issuers - 10), dtype=np.int8)
        base = rng.uniform(0.05, 0.55, size=n_issuers)
        score_b = np.clip(base + 0.18 * y_yr, 0.01, 0.99)
        score_a = np.clip(base + 0.30 * y_yr, 0.01, 0.99)
        y_parts.append(y_yr)
        a_parts.append(score_a)
        b_parts.append(score_b)
        c_parts.append(iss)
        yr_parts.append(np.full(n_issuers, yr, dtype=np.int32))

    y_all = np.concatenate(y_parts)
    a_raw = np.concatenate(a_parts)
    b_raw = np.concatenate(b_parts)
    clusters = np.concatenate(c_parts)
    years = np.concatenate(yr_parts)

    # Apply distinct per-year Saerens-style logit shifts (including asymmetric shifts).
    shifts_a = {2022: -1.6, 2023: 1.4, 2024: -1.1, 2025: 1.8}
    shifts_b = {2022: -1.1, 2023: 0.9, 2024: -0.7, 2025: 1.3}
    a_shift = a_raw.copy()
    b_shift = b_raw.copy()
    for yr in years_list:
        mask = years == yr
        a_shift[mask] = _sigmoid(_logit(a_raw[mask]) + shifts_a[yr])
        b_shift[mask] = _sigmoid(_logit(b_raw[mask]) + shifts_b[yr])

    # Confirm pooled scores DO change materially under inter-year logit shifts.
    pooled_raw = paired_cluster_bootstrap_delta(
        y_all, a_raw, b_raw, clusters, n_bootstrap=80, seed=42
    )
    pooled_shift = paired_cluster_bootstrap_delta(
        y_all, a_shift, b_shift, clusters, n_bootstrap=80, seed=42
    )
    assert (
        abs(pooled_shift["delta_point"]["pr_auc"] - pooled_raw["delta_point"]["pr_auc"])
        > 1e-3
    )

    res_raw = stratified_paired_cluster_bootstrap_delta(
        y_all, a_raw, b_raw, clusters, years, n_bootstrap=80, seed=42
    )
    res_shift = stratified_paired_cluster_bootstrap_delta(
        y_all, a_shift, b_shift, clusters, years, n_bootstrap=80, seed=42
    )

    assert res_raw["evaluated_years"] == years_list
    assert res_shift["evaluated_years"] == years_list
    for agg in ("equal_year_macro", "positive_weighted"):
        for metric in ("pr_auc", "prg_auc", "roc_auc"):
            assert res_shift[agg]["delta_point"][metric] == pytest.approx(
                res_raw[agg]["delta_point"][metric], abs=1e-12
            )
            assert res_shift[agg]["delta_ci95"][metric] == pytest.approx(
                res_raw[agg]["delta_ci95"][metric], abs=1e-12
            )
            assert res_shift[agg]["p_value_two_sided"][metric] == pytest.approx(
                res_raw[agg]["p_value_two_sided"][metric], abs=1e-12
            )
    for yr in years_list:
        for metric in ("pr_auc", "prg_auc", "roc_auc"):
            assert res_shift["per_year_deltas"][str(yr)][metric] == pytest.approx(
                res_raw["per_year_deltas"][str(yr)][metric], abs=1e-12
            )
    # Probability calibration shifts MUST change brier_score delta as expected.
    assert res_shift["equal_year_macro"]["delta_point"]["brier_score"] != pytest.approx(
        res_raw["equal_year_macro"]["delta_point"]["brier_score"], abs=1e-4
    )


def test_stratified_bootstrap_skips_single_class_year_per_draw_and_counts_wins() -> (
    None
):
    """Review Focus #3: single-class year in draw b is skipped only for that year, keeping draws valid."""
    rng = np.random.default_rng(202)
    y_parts: list[NDArray[np.int8]] = []
    a_parts: list[NDArray[np.float64]] = []
    b_parts: list[NDArray[np.float64]] = []
    c_parts: list[NDArray[Any]] = []
    yr_parts: list[NDArray[np.int32]] = []

    # Years 2022-2024: 24 clusters (8 positives, 16 negatives); Model A better on ranking & Brier.
    for yr in (2022, 2023, 2024):
        iss = np.array([f"I_{i:02d}" for i in range(24)])
        y_yr = np.array([1] * 8 + [0] * 16, dtype=np.int8)
        noise = rng.uniform(0.0, 0.25, size=24)
        score_a = np.where(y_yr == 1, 0.75 + noise * 0.5, 0.10 + noise * 0.6)
        score_b = np.where(y_yr == 1, 0.35 + noise * 1.2, 0.25 + noise * 1.2)
        y_parts.append(y_yr)
        a_parts.append(score_a)
        b_parts.append(score_b)
        c_parts.append(iss)
        yr_parts.append(np.full(24, yr, dtype=np.int32))

    # Year 2025: only 1 positive cluster ('I_00') + 23 negative clusters, so ~37% of draws
    # omit 'I_00' in 2025. Also give Model A worse Brier in 2025 while still ranking better!
    iss_25 = np.array([f"I_{i:02d}" for i in range(24)])
    y_25 = np.array([1] + [0] * 23, dtype=np.int8)
    # Ranks positive #1 in A vs middle in B, but A's negative probs are miscalibrated high (worse Brier).
    score_a_25 = np.array([0.99] + [0.40 + 0.01 * i for i in range(23)])
    score_b_25 = np.array([0.20] + [0.05 + 0.015 * i for i in range(23)])
    y_parts.append(y_25)
    a_parts.append(score_a_25)
    b_parts.append(score_b_25)
    c_parts.append(iss_25)
    yr_parts.append(np.full(24, 2025, dtype=np.int32))

    res = stratified_paired_cluster_bootstrap_delta(
        np.concatenate(y_parts),
        np.concatenate(a_parts),
        np.concatenate(b_parts),
        np.concatenate(c_parts),
        np.concatenate(yr_parts),
        n_bootstrap=50,
        seed=42,
    )

    assert res["n_bootstrap_valid"] == 50
    assert res["n_clusters"] == 24
    assert res["evaluated_years"] == [2022, 2023, 2024, 2025]
    assert res["per_year_win_count"]["pr_auc"] == [4, 4]
    assert res["per_year_win_count"]["prg_auc"] == [4, 4]
    assert res["per_year_win_count"]["roc_auc"] == [4, 4]
    # Brier win requires delta < 0.0: wins 2022-2024, loses 2025 -> [3, 4].
    assert res["per_year_deltas"]["2025"]["brier_score"] > 0.0
    assert res["per_year_win_count"]["brier_score"] == [3, 4]
    for agg in ("equal_year_macro", "positive_weighted"):
        for metric in METRIC_KEYS:
            assert res[agg]["delta_point"][metric] is not None
            assert np.isfinite(res[agg]["delta_point"][metric])
            assert res[agg]["delta_ci95"][metric] is not None
            assert res[agg]["p_value_two_sided"][metric] is not None


def test_stratified_bootstrap_edge_cases_under_10_draws_and_empty() -> None:
    """Under-10 valid draws keep delta_point with None CI/p-value; empty/single-class return clean skeleton."""
    y = np.array([1, 1, 0, 0, 1, 0, 1, 0], dtype=np.int8)
    a = np.array([0.9, 0.8, 0.1, 0.2, 0.85, 0.15, 0.75, 0.25])
    b = np.array([0.7, 0.6, 0.3, 0.4, 0.65, 0.35, 0.55, 0.45])
    c = np.array(["C0", "C1", "C2", "C3", "C0", "C1", "C2", "C3"])
    yrs = np.array([2022, 2022, 2022, 2022, 2023, 2023, 2023, 2023], dtype=np.int32)

    under_10 = stratified_paired_cluster_bootstrap_delta(
        y, a, b, c, yrs, n_bootstrap=5, seed=42
    )
    assert under_10["n_bootstrap_valid"] == 5
    assert under_10["n_clusters"] == 4
    assert under_10["evaluated_years"] == [2022, 2023]
    for agg in ("equal_year_macro", "positive_weighted"):
        for metric in METRIC_KEYS:
            assert under_10[agg]["delta_point"][metric] is not None
            assert under_10[agg]["delta_ci95"][metric] is None
            assert under_10[agg]["p_value_two_sided"][metric] is None

    zero_boot = stratified_paired_cluster_bootstrap_delta(
        y, a, b, c, yrs, n_bootstrap=0, seed=42
    )
    assert zero_boot["n_bootstrap_valid"] == 0
    assert zero_boot["n_clusters"] == 4
    assert zero_boot["equal_year_macro"]["delta_point"]["pr_auc"] is not None
    assert zero_boot["equal_year_macro"]["delta_ci95"]["pr_auc"] is None

    for y_empty, a_empty, b_empty, c_empty, yrs_empty in (
        (
            np.empty(0, dtype=np.int8),
            np.empty(0),
            np.empty(0),
            np.empty(0),
            np.empty(0, dtype=np.int32),
        ),
        (np.zeros_like(y), a, b, c, yrs),
        (y, np.full_like(a, np.nan), b, c, yrs),
    ):
        skel = stratified_paired_cluster_bootstrap_delta(
            y_empty, a_empty, b_empty, c_empty, yrs_empty, n_bootstrap=20, seed=42
        )
        assert skel["evaluated_years"] == []
        assert skel["per_year_deltas"] == {}
        assert skel["n_bootstrap_valid"] == 0
        assert skel["n_clusters"] == 0
        for metric in METRIC_KEYS:
            assert skel["per_year_win_count"][metric] == [0, 0]
            for agg in ("equal_year_macro", "positive_weighted"):
                assert skel[agg]["delta_point"][metric] is None
                assert skel[agg]["delta_ci95"][metric] is None
                assert skel[agg]["p_value_two_sided"][metric] is None

    with pytest.raises(ContractViolationError):
        stratified_paired_cluster_bootstrap_delta(y[:-1], a, b, c, yrs)
    with pytest.raises(ContractViolationError):
        stratified_paired_cluster_bootstrap_delta(y, a, b, c, yrs.astype(np.float64))


def test_walk_forward_emits_stratified_oos_comparisons_without_altering_champion_selection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """run_expanding_walk_forward_evaluation emits stratified_oos_comparisons while select_champion_model stays untouched."""

    def _mk_df(
        issuer_ids: list[str],
        targets: list[int],
        alt: list[float],
        log: list[float],
        xgb: list[float],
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
                "_stub_alt": alt,
                "_stub_log": log,
                "_stub_xgb": xgb,
            }
        )

    fake_splits = {
        2022: {
            "train": _mk_df(["TR1"], [0], [0.05], [0.05], [0.05]),
            "test": _mk_df(
                [f"A{i}" for i in range(8)],
                [0, 0, 0, 0, 1, 1, 1, 1],
                [0.40, 0.38, 0.35, 0.32, 0.55, 0.50, 0.45, 0.30],
                [0.25, 0.25, 0.20, 0.20, 0.70, 0.65, 0.60, 0.22],
                [0.05, 0.05, 0.05, 0.05, 0.90, 0.90, 0.90, 0.90],
            ),
        },
        2023: {
            "train": _mk_df(["TR2"], [0], [0.05], [0.05], [0.05]),
            "test": _mk_df(
                [f"B{i}" for i in range(8)],
                [0, 0, 0, 0, 1, 1, 1, 1],
                [0.42, 0.40, 0.36, 0.30, 0.58, 0.52, 0.48, 0.28],
                [0.26, 0.26, 0.22, 0.18, 0.72, 0.68, 0.62, 0.20],
                [0.08, 0.08, 0.08, 0.08, 0.92, 0.92, 0.92, 0.92],
            ),
        },
    }
    monkeypatch.setattr(
        train_mod,
        "build_expanding_walk_forward_splits",
        lambda *a, **kw: fake_splits,
    )
    dummy_prep = CrossSectionalPreprocessor(features=("roa",))
    fake_trained = TrainingResult(
        features=("roa",),
        preprocessor=dummy_prep,
        classifier=cast(Any, None),
        calibrated=cast(Any, None),
        baseline_logit=cast(Any, None),
        validation_metrics={},
        train_prevalence=0.05,
        risk_tier_cutoffs=(0.02, 0.05, 0.10, 0.20),
        f2_thresholds={
            "Baseline_1_AltmanZ": 0.5,
            "Baseline_2_Logit": 0.5,
            "XGBoost": 0.5,
        },
    )
    monkeypatch.setattr(
        train_mod, "train_distress_model", lambda *a, **kw: fake_trained
    )
    monkeypatch.setattr(
        train_mod,
        "evaluate_distress_models",
        lambda *a, **kw: {
            "common_sample_count": 8,
            "positive_count": 4,
            "unique_positive_issuers": 4,
            "models": {
                m: {
                    "roc_auc": 0.8,
                    "pr_auc": 0.6,
                    "brier_score": 0.1,
                    "brier_skill_score": 0.1,
                    "recall_at_top_5_percent": 0.5,
                    "recall_at_top_10_percent": 0.5,
                }
                for m in ("Baseline_1_AltmanZ", "Baseline_2_Logit", "XGBoost")
            },
        },
    )
    monkeypatch.setattr(train_mod, "filter_true_unseen_issuers", lambda df, **kw: df)
    monkeypatch.setattr(
        train_mod,
        "_score_three_models",
        lambda _t, df, *, target: (
            df[target].to_numpy().astype(np.int8),
            df["_stub_alt"].to_numpy().astype(np.float64),
            df["_stub_log"].to_numpy().astype(np.float64),
            df["_stub_xgb"].to_numpy().astype(np.float64),
            np.ones(df.height, dtype=bool),
        ),
    )

    wf = run_expanding_walk_forward_evaluation(
        pl.DataFrame(),
        pl.DataFrame(),
        as_of=date(2024, 1, 1),
        test_years=(2022, 2023),
        n_bootstrap=30,
        seed=42,
    )

    strat = wf["stratified_oos_comparisons"]
    assert (
        set(strat)
        == set(wf["paired_oos_comparisons"])
        == {
            "XGBoost_vs_Logit",
            "XGBoost_vs_AltmanZ",
            "Logit_vs_AltmanZ",
        }
    )
    for pair in strat.values():
        assert set(pair) == {
            "equal_year_macro",
            "positive_weighted",
            "per_year_deltas",
            "per_year_win_count",
            "evaluated_years",
            "n_bootstrap_valid",
            "n_clusters",
        }
        assert pair["evaluated_years"] == [2022, 2023]
        assert set(pair["per_year_deltas"]) == {"2022", "2023"}
        assert pair["n_clusters"] == 16
        assert pair["n_bootstrap_valid"] == 30

    xgb_vs_logit = strat["XGBoost_vs_Logit"]
    assert xgb_vs_logit["per_year_win_count"]["pr_auc"] == [2, 2]
    assert xgb_vs_logit["equal_year_macro"]["delta_point"]["pr_auc"] > 0.0
    assert xgb_vs_logit["equal_year_macro"]["delta_point"]["prg_auc"] > 0.0

    # select_champion_model remains strictly driven by paired_oos_comparisons only.
    wf_without_strat = dict(wf)
    wf_without_strat.pop("stratified_oos_comparisons")
    assert select_champion_model(wf) == select_champion_model(wf_without_strat)
