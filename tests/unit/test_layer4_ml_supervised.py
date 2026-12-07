"""Layer 4B acceptance tests for screening models and leakage controls.

Verified Sources:
    improve_ML_docs/01_SPEC_ML_IMPROVEMENT_V1.md.
    docs/v2_specs/06_STREAM_A4_LAYER4B_ML_REMEDIATION_SECTOR_ADJ_AND_REGULATORY_TARGET.md.
"""

from datetime import date, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl
import pytest

from finintel.exceptions import ContractViolationError
from finintel.ml.supervised.target import build_distress_targets
from finintel.ml.supervised.temporal_split import purged_walk_forward_split


def _periods(*, late_q1: bool = False, gap: bool = False) -> pl.DataFrame:
    rows = []
    quarter_ends = {1: (3, 31), 2: (6, 30), 3: (9, 30), 4: (12, 31)}
    for year in range(2020, 2023):
        for quarter in range(1, 5):
            if gap and year == 2021 and quarter == 2:
                continue
            month, day = quarter_ends[quarter]
            rows.append(
                {
                    "issuer_id": "ABC",
                    "statement_scope": "CONSOLIDATED",
                    "period_type": "QUARTER",
                    "fiscal_year": year,
                    "fiscal_quarter": quarter,
                    "period_end_date": date(year, month, day),
                    "accounting_regime": "CORPORATE",
                    "BS_TOTAL_EQUITY": -1 if year == 2021 and quarter == 4 else 100,
                    "parent_equity": 100,
                    "interest_coverage": 2.0,
                    "CF_OPERATING_CASH_FLOW": 1.0,
                    "current_ratio": 2.0,
                    "roa": 0.05,
                    "_period_available_at": date(year, month, day)
                    if not (late_q1 and year == 2021 and quarter == 1)
                    else date(2022, 6, 1),
                }
            )
    return pl.DataFrame(rows)


def test_target_looks_ahead_four_exact_quarters_and_tracks_onset() -> None:
    targets = build_distress_targets(_periods())
    base_2020_q4 = targets.filter(
        (pl.col("fiscal_year") == 2020) & (pl.col("fiscal_quarter") == 4)
    ).row(0, named=True)
    assert base_2020_q4["distress_target"] == 1
    assert base_2020_q4["label_available_at"] == date(2021, 12, 31)
    distressed = targets.filter(
        (pl.col("fiscal_year") == 2021) & (pl.col("fiscal_quarter") == 4)
    ).row(0, named=True)
    assert distressed["already_distressed_at_t"] is True


def test_positive_target_uses_disclosure_establishing_distress_onset() -> None:
    targets = build_distress_targets(_periods(late_q1=True))
    base_2020_q4 = targets.filter(
        (pl.col("fiscal_year") == 2020) & (pl.col("fiscal_quarter") == 4)
    ).row(0, named=True)
    assert base_2020_q4["distress_target"] == 1
    assert base_2020_q4["label_available_at"] == date(2021, 12, 31)


def test_target_emits_zero_for_a_complete_healthy_horizon() -> None:
    targets = build_distress_targets(_periods())
    healthy = targets.filter(
        (pl.col("fiscal_year") == 2020) & (pl.col("fiscal_quarter") == 1)
    ).row(0, named=True)
    assert healthy["distress_target"] == 0
    assert healthy["already_distressed_at_t"] is False


def test_missing_quarter_censors_negatives_but_preserves_verified_positive() -> None:
    source = _periods(gap=True).with_columns(
        pl.when(pl.col("fiscal_year") == 2022)
        .then(pl.lit("BANK"))
        .otherwise(pl.col("accounting_regime"))
        .alias("accounting_regime")
    )
    targets = build_distress_targets(source)
    row = targets.filter(
        (pl.col("fiscal_year") == 2020) & (pl.col("fiscal_quarter") == 4)
    ).row(0, named=True)
    assert row["distress_target"] == 1
    incomplete_negative = targets.filter(
        (pl.col("fiscal_year") == 2020) & (pl.col("fiscal_quarter") == 3)
    ).row(0, named=True)
    assert incomplete_negative["distress_target"] is None
    assert targets.filter(pl.col("accounting_regime") == "BANK").height == 0


def test_purged_walk_forward_drops_late_labels_at_each_boundary() -> None:
    source = pl.DataFrame(
        {
            "period_end_date": [
                date(2020, 12, 31),
                date(2022, 3, 31),
                date(2022, 9, 30),
                date(2022, 10, 31),
            ],
            "_period_available_at": [
                date(2020, 12, 31),
                date(2022, 3, 31),
                date(2022, 9, 30),
                date(2022, 10, 31),
            ],
            "label_available_at": [
                date(2021, 12, 31),
                date(2022, 6, 1),
                date(2022, 11, 1),
                date(2023, 3, 31),
            ],
            "distress_target": [0, 1, 0, 1],
        }
    )
    split = purged_walk_forward_split(
        source, validation_start=date(2022, 1, 1), test_start=date(2022, 10, 1)
    )
    assert split["train"].height == 1
    assert split["validation"].height == 1
    assert split["test"].height == 1
    train_label_max = split["train"]["label_available_at"].max()
    validation_label_max = split["validation"]["label_available_at"].max()
    assert isinstance(train_label_max, date)
    assert isinstance(validation_label_max, date)
    assert train_label_max <= date(2022, 1, 1)
    assert validation_label_max <= date(2022, 10, 1)


def test_split_rejects_overlapping_boundaries() -> None:
    with pytest.raises(ContractViolationError):
        purged_walk_forward_split(
            pl.DataFrame(
                {
                    "period_end_date": [date(2020, 1, 1)],
                    "_period_available_at": [date(2020, 1, 1)],
                    "label_available_at": [date(2021, 1, 1)],
                    "distress_target": [1],
                }
            ),
            validation_start=date(2022, 1, 1),
            test_start=date(2022, 1, 1),
        )


def test_monotone_constraints_cover_exact_model_feature_sets() -> None:
    from finintel.ml.supervised.train import BASE_FEATURES, _constraints

    constraints = dict(zip(BASE_FEATURES, _constraints(BASE_FEATURES), strict=True))
    assert constraints["roa"] == -1
    assert constraints["interest_coverage"] == -1
    assert constraints["debt_to_equity"] == 1
    assert constraints["revenue_growth_yoy"] == 0
    with pytest.raises(ContractViolationError):
        _constraints(("unmapped_feature",))


def test_accruals_to_assets_is_unconstrained_monotone() -> None:
    from finintel.ml.supervised.train import (
        BASE_FEATURES,
        SECTOR_ADJUSTED_FEATURES,
        _constraints,
    )

    # T2.3: the empirical correlation of accruals_to_assets with distress is
    # negative on both train (-0.091) and test (-0.050) — distressed VN firms
    # book provisions/losses so NI << CFO (deeply negative accruals). A +1
    # monotone constraint is inverted; unconstrained (0) is correct.
    assert _constraints(("accruals_to_assets",)) == (0,)
    # The move is a reclassification only: the feature count must not change.
    assert len(BASE_FEATURES) == 23
    assert len(SECTOR_ADJUSTED_FEATURES) == 23


def test_ablation_feature_sets_all_have_monotone_definitions() -> None:
    """T2.5: every feature in the 4 pre-registered ablation sets (+ the
    is_filed_late branch) has a monotone definition, so _constraints never
    raises ContractViolationError on an ablation feature list."""
    from finintel.ml.supervised.train import (
        ABLATION_CANDIDATE_MONOTONE_CONSTRAINTS,
        BASE_FEATURES,
        BEAVER_INSOLVENCY_ABLATION_FEATURES,
        DELTA_4Q_ABLATION_FEATURES,
        DISCLOSURE_LEADING_ABLATION_FEATURES,
        FORENSIC_PROXY_ABLATION_FEATURES,
        IS_FILED_LATE_ABLATION_FEATURES,
        MERTON_ABLATION_FEATURES,
        NEGATIVE,
        PARSIMONIOUS_VN_CORE_FEATURES,
        POSITIVE,
        SECTOR_ADJUSTED_FEATURES,
        SHUMWAY_MARKET_ABLATION_FEATURES,
        UNCONSTRAINED,
        _constraints,
    )

    defined = (
        NEGATIVE
        | POSITIVE
        | UNCONSTRAINED
        | set(ABLATION_CANDIDATE_MONOTONE_CONSTRAINTS)
    )
    sets = {
        "BEAVER_INSOLVENCY": BEAVER_INSOLVENCY_ABLATION_FEATURES,
        "DELTA_4Q": DELTA_4Q_ABLATION_FEATURES,
        "SHUMWAY_MARKET": SHUMWAY_MARKET_ABLATION_FEATURES,
        "DISCLOSURE_LEADING": DISCLOSURE_LEADING_ABLATION_FEATURES,
        "FORENSIC_PROXIES": FORENSIC_PROXY_ABLATION_FEATURES,
        "PARSIMONIOUS_VN_CORE": PARSIMONIOUS_VN_CORE_FEATURES,
        "IS_FILED_LATE": IS_FILED_LATE_ABLATION_FEATURES,
    }
    for label, features in sets.items():
        missing = [f for f in features if f not in defined]
        assert not missing, f"{label} lacks monotone definitions: {missing}"
        # _constraints must accept the full list (it raises otherwise).
        _constraints(tuple(features))
        # No duplicate features inside a set.
        assert len(set(features)) == len(features), f"{label} has duplicates"
    # The Beaver branch's new ratio is its defining addition.
    assert "ocf_to_total_debt" in BEAVER_INSOLVENCY_ABLATION_FEATURES
    assert "ocf_to_total_debt" not in SECTOR_ADJUSTED_FEATURES
    # T5.1: Shumway/Campbell market branch expands the Merton hybrid set (26)
    # with the 5 PIT market & VN liquidity signals (31 features total), while
    # keeping BASE_FEATURES / SECTOR_ADJUSTED_FEATURES untouched at 23.
    from finintel.analytics.market_signals import MARKET_SIGNAL_FEATURES

    assert SHUMWAY_MARKET_ABLATION_FEATURES == (
        *MERTON_ABLATION_FEATURES,
        *MARKET_SIGNAL_FEATURES,
    )
    assert len(SHUMWAY_MARKET_ABLATION_FEATURES) == 31
    assert len(SECTOR_ADJUSTED_FEATURES) == 23
    shumway_cmap = dict(
        zip(
            SHUMWAY_MARKET_ABLATION_FEATURES,
            _constraints(SHUMWAY_MARKET_ABLATION_FEATURES),
            strict=True,
        )
    )
    assert shumway_cmap["excess_return_12m"] == -1
    assert shumway_cmap["idiosyncratic_volatility_1y"] == 1
    assert shumway_cmap["drawdown_from_52w_high"] == 1
    assert shumway_cmap["zero_volume_day_ratio_6m"] == 1
    assert shumway_cmap["relative_market_cap_pct"] == 0
    # T5.2: Disclosure leading branch expands the 23-feature base with 5 PIT
    # leading disclosure signals (28 features total, all monotone +1), while
    # keeping BASE_FEATURES / SECTOR_ADJUSTED_FEATURES untouched at 23.
    from finintel.analytics.disclosure_signals import DISCLOSURE_SIGNAL_FEATURES

    assert DISCLOSURE_LEADING_ABLATION_FEATURES == (
        *SECTOR_ADJUSTED_FEATURES,
        *DISCLOSURE_SIGNAL_FEATURES,
    )
    assert len(DISCLOSURE_LEADING_ABLATION_FEATURES) == 28
    assert len(BASE_FEATURES) == 23
    assert len(SECTOR_ADJUSTED_FEATURES) == 23
    disclosure_cmap = dict(
        zip(
            DISCLOSURE_LEADING_ABLATION_FEATURES,
            _constraints(DISCLOSURE_LEADING_ABLATION_FEATURES),
            strict=True,
        )
    )
    for feat in DISCLOSURE_SIGNAL_FEATURES:
        assert disclosure_cmap[feat] == 1
        assert feat not in BASE_FEATURES
        assert feat not in SECTOR_ADJUSTED_FEATURES
    # T5.3: Forensic proxy branch expands the 23-feature base with 2 strictly
    # PIT forensic accounting features (25 features total, both monotone +1),
    # while keeping BASE_FEATURES / SECTOR_ADJUSTED_FEATURES untouched at 23.
    from finintel.analytics.forensic_proxies import FORENSIC_PROXY_FEATURES

    assert FORENSIC_PROXY_ABLATION_FEATURES == (
        *SECTOR_ADJUSTED_FEATURES,
        *FORENSIC_PROXY_FEATURES,
    )
    assert len(FORENSIC_PROXY_ABLATION_FEATURES) == 25
    assert len(BASE_FEATURES) == 23
    assert len(SECTOR_ADJUSTED_FEATURES) == 23
    forensic_cmap = dict(
        zip(
            FORENSIC_PROXY_ABLATION_FEATURES,
            _constraints(FORENSIC_PROXY_ABLATION_FEATURES),
            strict=True,
        )
    )
    for feat in FORENSIC_PROXY_FEATURES:
        assert forensic_cmap[feat] == 1
        assert feat not in BASE_FEATURES
        assert feat not in SECTOR_ADJUSTED_FEATURES
    # The parsimonious core is a strict subset of the 23-feature base.
    assert set(PARSIMONIOUS_VN_CORE_FEATURES) < set(SECTOR_ADJUSTED_FEATURES)
    assert len(PARSIMONIOUS_VN_CORE_FEATURES) < len(SECTOR_ADJUSTED_FEATURES)
    # is_filed_late is a separate CONTROL-motivated branch, not a member of
    # any of the 4 pre-registered sets.
    for label in (
        "BEAVER_INSOLVENCY",
        "DELTA_4Q",
        "SHUMWAY_MARKET",
        "PARSIMONIOUS_VN_CORE",
    ):
        assert "is_filed_late" not in sets[label]
    assert "is_filed_late" in IS_FILED_LATE_ABLATION_FEATURES


def test_paired_cluster_bootstrap_delta_pr_auc() -> None:
    """T2.5: the paired issuer-clustered bootstrap CI on ΔPR-AUC (the
    PLAN_03 gate for every feature change) — same resampling scheme as
    cluster_bootstrap_metrics, but on the per-draw difference so the CI is
    paired, not a difference of two independent CIs."""
    from finintel.ml.supervised.train import paired_cluster_bootstrap_delta_pr_auc

    # 10 issuers x 2 rows; 4 positive issuers, 6 negative (prevalence 0.4).
    issuers = np.array([f"I{i}" for i in range(10) for _ in range(2)])
    y = np.array(
        [1] * 8 + [0] * 12,
        dtype=np.int8,
    )
    # Base: constant score, no discrimination -> PR-AUC = prevalence = 0.4.
    score_a = np.full(20, 0.5)
    # Branch: perfect ranking -> PR-AUC = 1.0.
    score_b = np.where(y == 1, 0.9, 0.1).astype(np.float64)
    result = paired_cluster_bootstrap_delta_pr_auc(
        y, score_a, score_b, issuers, n_bootstrap=200, seed=42
    )
    assert result["point"] == pytest.approx(1.0 - 0.4, abs=1e-9)
    lo, hi = result["ci95"]
    assert lo > 0.0  # CI excludes 0: the branch is genuinely better.
    assert hi <= 1.0
    assert result["n_bootstrap_valid"] > 0
    assert result["n_clusters"] == 10

    # Identical scores: the delta is exactly zero on every resample.
    same = paired_cluster_bootstrap_delta_pr_auc(
        y, score_b, score_b, issuers, n_bootstrap=50, seed=42
    )
    assert same["point"] == pytest.approx(0.0, abs=1e-12)
    assert same["ci95"] == [0.0, 0.0]

    # Degenerate single-class sample: no CI, like cluster_bootstrap_metrics.
    y_one = np.zeros(20, dtype=np.int8)
    degenerate = paired_cluster_bootstrap_delta_pr_auc(
        y_one, score_a, score_b, issuers, n_bootstrap=50, seed=42
    )
    assert degenerate["point"] is None
    assert degenerate["ci95"] is None
    assert degenerate["n_bootstrap_valid"] == 0


def test_paired_cluster_bootstrap_delta_uses_shared_draws_and_detects_gain() -> None:
    """T3.1 (PLAN_03): the generalized paired issuer-clustered bootstrap
    CI for Δ = metric(A) − metric(B) on the SAME drawn_clusters per draw —
    pr_auc + roc_auc + brier_score, with a two-sided bootstrap p-value.

    (a) Two highly-covariant models (score_a = score_b + a small boost on
    positives): the paired PR-AUC CI is much narrower than the two
    separate marginal CIs and excludes 0 (lo > 0). (b) Identical scores
    give an exactly-zero delta on every metric. The sign convention is
    pinned across metric directions: A better means a POSITIVE delta for
    pr_auc/roc_auc and a NEGATIVE delta for brier_score."""
    from finintel.ml.supervised.train import (
        cluster_bootstrap_metrics,
        paired_cluster_bootstrap_delta,
    )

    # 20 issuers x 4 rows; 10 positive issuers, 10 negative (prevalence 0.5).
    rng = np.random.default_rng(7)
    issuers = np.array([f"I{i}" for i in range(20) for _ in range(4)])
    y = np.array([1] * 40 + [0] * 40, dtype=np.int8)
    u = rng.random(len(y))
    score_b = np.where(y == 1, 0.4 + 0.5 * u, 0.1 + 0.5 * u)
    score_a = score_b + 0.05 * y

    result = paired_cluster_bootstrap_delta(
        y, score_a, score_b, issuers, n_bootstrap=200, seed=42
    )
    # A ranks better: positive deltas for the AUC metrics, negative for
    # brier (lower is better) — the A − B sign convention, documented.
    assert result["delta_point"]["pr_auc"] > 0.0
    assert result["delta_point"]["roc_auc"] > 0.0
    assert result["delta_point"]["brier_score"] < 0.0
    lo, hi = result["delta_ci95"]["pr_auc"]
    assert lo > 0.0  # paired CI excludes 0: A is genuinely better.
    # The paired CI is much narrower than the two marginal CIs combined:
    # the shared draws cancel the sampling variation common to both models.
    marg_a = cluster_bootstrap_metrics(y, score_a, issuers, n_bootstrap=200, seed=42)
    marg_b = cluster_bootstrap_metrics(y, score_b, issuers, n_bootstrap=200, seed=42)
    width_a = marg_a["ci95"]["pr_auc"][1] - marg_a["ci95"]["pr_auc"][0]
    width_b = marg_b["ci95"]["pr_auc"][1] - marg_b["ci95"]["pr_auc"][0]
    assert (hi - lo) < 0.5 * (width_a + width_b)
    # The other two metrics' paired CIs also exclude 0, in their own
    # directions (roc_auc above 0, brier_score below 0).
    assert result["delta_ci95"]["roc_auc"][0] > 0.0
    assert result["delta_ci95"]["brier_score"][1] < 0.0
    # Two-sided p-values: the gain is significant on every metric.
    assert result["p_value_two_sided"]["pr_auc"] < 0.05
    assert result["p_value_two_sided"]["roc_auc"] < 0.05
    assert result["p_value_two_sided"]["brier_score"] < 0.05
    assert result["n_bootstrap_valid"] > 0
    assert result["n_clusters"] == 20

    # Identical scores: the delta is exactly zero on every resample.
    same = paired_cluster_bootstrap_delta(
        y, score_b, score_b, issuers, n_bootstrap=50, seed=42
    )
    for key in ("pr_auc", "roc_auc", "brier_score"):
        assert same["delta_point"][key] == pytest.approx(0.0, abs=1e-12)
        assert same["delta_ci95"][key] == [0.0, 0.0]
        assert same["p_value_two_sided"][key] == pytest.approx(1.0, abs=1e-12)

    # Degenerate single-class sample: no CI, like cluster_bootstrap_metrics.
    y_one = np.zeros(80, dtype=np.int8)
    degenerate = paired_cluster_bootstrap_delta(
        y_one, score_a, score_b, issuers, n_bootstrap=50, seed=42
    )
    for key in ("pr_auc", "roc_auc", "brier_score"):
        assert degenerate["delta_point"][key] is None
        assert degenerate["delta_ci95"][key] is None
        assert degenerate["p_value_two_sided"][key] is None
    assert degenerate["n_bootstrap_valid"] == 0
    assert degenerate["n_clusters"] == 0


def test_paired_cluster_bootstrap_delta_wired_into_walk_forward_result(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """T3.1 (coordinator-added): run_expanding_walk_forward_evaluation
    attaches paired_oos_comparisons (XGBoost_vs_Logit, XGBoost_vs_AltmanZ,
    Logit_vs_AltmanZ) computed on the pooled OOS rows. Same stubbed-WF
    harness as P1-2/T2.5, but with distinct per-model stub scores so the
    deltas actually discriminate (XGB ranks best, Altman worst)."""
    from finintel.ml.supervised import train as train_mod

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
                "period_end_date": [date(2021, 12, 31)] * len(issuer_ids),
                "_period_available_at": [date(2021, 1, 1)] * len(issuer_ids),
                "distress_target": targets,
                "_stub_alt": alt,
                "_stub_log": log,
                "_stub_xgb": xgb,
            }
        )

    # 8 pooled rows per fold, 4 positives / 4 negatives each; XGB ranks
    # perfectly, Logit misses one positive, Altman overlaps heavily.
    fake_splits = {
        2021: {
            "train": _mk_df(["TR1"], [0], [0.01], [0.01], [0.01]),
            "test": _mk_df(
                ["A1", "A2", "A3", "A4", "A5", "A6", "A7", "A8"],
                [0, 0, 0, 0, 1, 1, 1, 1],
                [0.50, 0.45, 0.40, 0.35, 0.60, 0.55, 0.50, 0.45],
                [0.30, 0.30, 0.30, 0.25, 0.70, 0.70, 0.70, 0.20],
                [0.10, 0.10, 0.10, 0.10, 0.90, 0.90, 0.90, 0.90],
            ),
        },
        2022: {
            "train": _mk_df(["TR2"], [0], [0.05], [0.05], [0.05]),
            "test": _mk_df(
                ["B1", "B2", "B3", "B4", "B5", "B6", "B7", "B8"],
                [0, 0, 0, 0, 1, 1, 1, 1],
                [0.50, 0.45, 0.40, 0.35, 0.60, 0.55, 0.50, 0.45],
                [0.30, 0.30, 0.30, 0.25, 0.70, 0.70, 0.70, 0.20],
                [0.10, 0.10, 0.10, 0.10, 0.90, 0.90, 0.90, 0.90],
            ),
        },
    }
    cutoffs_by_train = {
        "TR1": (0.01, 0.02, 0.05, 0.10),
        "TR2": (0.05, 0.10, 0.20, 0.30),
    }

    monkeypatch.setattr(
        train_mod,
        "build_expanding_walk_forward_splits",
        lambda *a, **kw: fake_splits,
    )

    class _FakeTrained:
        def __init__(self, cutoffs: tuple[float, float, float, float]) -> None:
            self.risk_tier_cutoffs = cutoffs
            self.train_prevalence = 0.05
            self.oof_strategy = "PURGED_TEMPORAL_OOF"
            self.best_n_estimators = 20
            self.scale_pos_weight = 1.0
            self.min_child_weight = 2.0
            self.platt_slope = 1.0
            self.platt_intercept = 0.0
            self.f2_thresholds = {
                "Baseline_1_AltmanZ": 0.5,
                "Baseline_2_Logit": 0.5,
                "XGBoost": 0.5,
            }

    monkeypatch.setattr(
        train_mod,
        "train_distress_model",
        lambda tr_df, *a, **kw: _FakeTrained(cutoffs_by_train[tr_df["issuer_id"][0]]),
    )
    monkeypatch.setattr(
        train_mod,
        "evaluate_distress_models",
        lambda *a, **kw: {
            "common_sample_count": 2,
            "positive_count": 1,
            "unique_positive_issuers": 1,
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
        },
    )
    monkeypatch.setattr(
        train_mod,
        "filter_true_unseen_issuers",
        lambda df, **kw: df,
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
        alt = df["_stub_alt"].to_numpy().astype(np.float64)
        log = df["_stub_log"].to_numpy().astype(np.float64)
        xgb = df["_stub_xgb"].to_numpy().astype(np.float64)
        mask = np.ones(len(y), dtype=bool)
        return y, alt, log, xgb, mask

    monkeypatch.setattr(train_mod, "_score_three_models", _fake_score_three)

    wf = train_mod.run_expanding_walk_forward_evaluation(
        pl.DataFrame(),
        pl.DataFrame(),
        as_of=date(2023, 1, 1),
        test_years=(2021, 2022),
        n_bootstrap=50,
    )
    comparisons = wf["paired_oos_comparisons"]
    assert set(comparisons) == {
        "XGBoost_vs_Logit",
        "XGBoost_vs_AltmanZ",
        "Logit_vs_AltmanZ",
    }
    for pair in comparisons.values():
        assert set(pair) == {
            "delta_point",
            "delta_ci95",
            "p_value_two_sided",
            "n_bootstrap_valid",
            "n_clusters",
        }
        assert pair["n_clusters"] == 16
        assert pair["n_bootstrap_valid"] > 0
    # XGB ranks best, Altman worst: both AUC deltas positive, brier negative.
    assert comparisons["XGBoost_vs_Logit"]["delta_point"]["pr_auc"] > 0.0
    assert comparisons["Logit_vs_AltmanZ"]["delta_point"]["pr_auc"] > 0.0
    assert comparisons["XGBoost_vs_AltmanZ"]["delta_point"]["pr_auc"] > 0.0
    assert comparisons["XGBoost_vs_Logit"]["delta_point"]["brier_score"] < 0.0
    # The three deltas are consistent: XGB−Altman = (XGB−Logit) + (Logit−Altman).
    assert comparisons["XGBoost_vs_AltmanZ"]["delta_point"]["pr_auc"] == pytest.approx(
        comparisons["XGBoost_vs_Logit"]["delta_point"]["pr_auc"]
        + comparisons["Logit_vs_AltmanZ"]["delta_point"]["pr_auc"],
        abs=1e-9,
    )


def _paired_wf_dict(
    keys: list[tuple[str, str]], y: list[int], scores: list[float]
) -> dict[str, object]:
    """T2.5 fix loop round 1 (F2): minimal pooled-WF dicts for
    _paired_delta_vs_base — 11 unique (issuer, date) keys, both classes."""
    return {
        "pooled_oos_row_keys": keys,
        "pooled_oos_y": y,
        "pooled_oos_scores": {"XGBoost": scores},
    }


def _paired_f2_keys() -> list[tuple[str, str]]:
    return [(f"I{i}", "2025-03-31") for i in range(11)]


def test_paired_delta_vs_base_fails_closed_on_duplicate_branch_keys() -> None:
    """T2.5 fix loop round 1 (F2): a duplicated branch key must NOT be
    aligned (and bootstrap-weighted) twice — the helper must return the
    duplicate-keys reason instead of a silently doubled alignment
    (adjudicator probe P4: 12 aligned rows from 11 unique keys)."""
    import scripts.run_ml_eval_685 as eval_mod

    keys = _paired_f2_keys()
    y = [1, 1, 1, 1, 1, 0, 0, 0, 0, 0, 0]
    base_scores = [0.9, 0.8, 0.7, 0.6, 0.5, 0.4, 0.3, 0.2, 0.1, 0.05, 0.01]
    branch_scores = [0.95, 0.85, 0.75, 0.65, 0.55, 0.45, 0.35, 0.25, 0.15, 0.1, 0.05]
    base_wf = _paired_wf_dict(keys, y, base_scores)
    # Branch repeats the first key: 12 rows / 11 unique keys.
    branch_wf = _paired_wf_dict(
        keys + [keys[0]], y + [y[0]], branch_scores + [branch_scores[0]]
    )
    result = eval_mod._paired_delta_vs_base(base_wf, branch_wf, n_bootstrap=50)
    assert result["point"] is None
    assert result["ci95"] is None
    assert result.get("reason") == (
        "duplicate (issuer_id, period_end_date) keys in pooled scores"
    )
    assert result["n_aligned_rows"] == 11


def test_paired_delta_vs_base_fails_closed_on_duplicate_base_keys() -> None:
    """T2.5 fix loop round 1 (F2): a duplicated base key must NOT silently
    overwrite the earlier (y, score) pair — one duplicated key with a
    flipped label corrupted the paired point 0.0 -> -0.29 (adjudicator
    probe P5). The helper must return the duplicate-keys reason."""
    import scripts.run_ml_eval_685 as eval_mod

    keys = _paired_f2_keys()
    y = [1, 1, 1, 1, 1, 0, 0, 0, 0, 0, 0]
    base_scores = [0.9, 0.8, 0.7, 0.6, 0.5, 0.4, 0.3, 0.2, 0.1, 0.05, 0.01]
    branch_scores = [0.95, 0.85, 0.75, 0.65, 0.55, 0.45, 0.35, 0.25, 0.15, 0.1, 0.05]
    # Base repeats the first key with a FLIPPED label (y=0 where the
    # original has y=1): 12 rows / 11 unique keys.
    base_wf = _paired_wf_dict(keys + [keys[0]], y + [0], base_scores + [base_scores[0]])
    branch_wf = _paired_wf_dict(keys, y, branch_scores)
    result = eval_mod._paired_delta_vs_base(base_wf, branch_wf, n_bootstrap=50)
    assert result["point"] is None
    assert result["ci95"] is None
    assert result.get("reason") == (
        "duplicate (issuer_id, period_end_date) keys in pooled scores"
    )
    assert result["n_aligned_rows"] == 11


def test_walk_forward_returns_pooled_scores_for_paired_ablation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """T2.5: run_expanding_walk_forward_evaluation(return_pooled_scores=True)
    returns the pooled OOS row keys + per-model scores so the eval script can
    align two runs and pair their ΔPR-AUC. Same stubbed-WF harness as P1-2."""
    from finintel.ml.supervised import train as train_mod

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
                "period_end_date": [date(2021, 12, 31)] * len(issuer_ids),
                "_period_available_at": [date(2021, 1, 1)] * len(issuer_ids),
                "distress_target": targets,
                "_stub_p": probs,
            }
        )

    fake_splits = {
        2021: {
            "train": _mk_df(["TR1"], [0], [0.01]),
            "test": _mk_df(["A1", "A2"], [0, 1], [0.005, 0.015]),
        },
        2022: {
            "train": _mk_df(["TR2"], [0], [0.05]),
            "test": _mk_df(["B1", "B2", "B3"], [0, 0, 1], [0.015, 0.08, 0.25]),
        },
    }
    cutoffs_by_train = {
        "TR1": (0.01, 0.02, 0.05, 0.10),
        "TR2": (0.05, 0.10, 0.20, 0.30),
    }

    monkeypatch.setattr(
        train_mod,
        "build_expanding_walk_forward_splits",
        lambda *a, **kw: fake_splits,
    )

    class _FakeTrained:
        def __init__(self, cutoffs: tuple[float, float, float, float]) -> None:
            self.risk_tier_cutoffs = cutoffs
            self.train_prevalence = 0.05
            self.oof_strategy = "PURGED_TEMPORAL_OOF"
            self.best_n_estimators = 20
            self.scale_pos_weight = 1.0
            self.min_child_weight = 2.0
            self.platt_slope = 1.0
            self.platt_intercept = 0.0
            self.f2_thresholds = {
                "Baseline_1_AltmanZ": 0.5,
                "Baseline_2_Logit": 0.5,
                "XGBoost": 0.5,
            }

    monkeypatch.setattr(
        train_mod,
        "train_distress_model",
        lambda tr_df, *a, **kw: _FakeTrained(cutoffs_by_train[tr_df["issuer_id"][0]]),
    )
    monkeypatch.setattr(
        train_mod,
        "evaluate_distress_models",
        lambda *a, **kw: {
            "common_sample_count": 2,
            "positive_count": 1,
            "unique_positive_issuers": 1,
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
        },
    )
    monkeypatch.setattr(
        train_mod,
        "filter_true_unseen_issuers",
        lambda df, **kw: df,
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
        p = df["_stub_p"].to_numpy().astype(np.float64)
        mask = np.ones(len(y), dtype=bool)
        return y, p, p, p, mask

    monkeypatch.setattr(train_mod, "_score_three_models", _fake_score_three)

    # Default: no pooled scores (existing callers see no behavior change).
    wf_plain = train_mod.run_expanding_walk_forward_evaluation(
        pl.DataFrame(),
        pl.DataFrame(),
        as_of=date(2023, 1, 1),
        test_years=(2021, 2022),
        n_bootstrap=10,
    )
    assert wf_plain["pooled_oos_row_keys"] is None
    assert wf_plain["pooled_oos_scores"] is None
    assert wf_plain["pooled_oos_y"] is None

    wf = train_mod.run_expanding_walk_forward_evaluation(
        pl.DataFrame(),
        pl.DataFrame(),
        as_of=date(2023, 1, 1),
        test_years=(2021, 2022),
        n_bootstrap=10,
        return_pooled_scores=True,
    )
    # 2 rows from 2021 + 3 rows from 2022, in year order, keyed by
    # (issuer_id, period_end_date); all three models carry the stub probs.
    assert wf["pooled_oos_y"] == [0, 1, 0, 0, 1]
    assert wf["pooled_oos_row_keys"] == [
        ["A1", "2021-12-31"],
        ["A2", "2021-12-31"],
        ["B1", "2021-12-31"],
        ["B2", "2021-12-31"],
        ["B3", "2021-12-31"],
    ]
    assert wf["pooled_oos_scores"]["XGBoost"] == [0.005, 0.015, 0.015, 0.08, 0.25]
    assert wf["pooled_oos_scores"]["Baseline_1_AltmanZ"] == [
        0.005,
        0.015,
        0.015,
        0.08,
        0.25,
    ]
    assert wf["pooled_oos_scores"]["Baseline_2_Logit"] == [
        0.005,
        0.015,
        0.015,
        0.08,
        0.25,
    ]


def test_fitted_model_respects_interest_and_roa_monotonicity() -> None:
    from finintel.ml.supervised.train import score_distress_model
    from tests.real_financial import real_ml_panel
    from tests.unit.test_ml_phase3_contracts import _real_training

    result = _real_training()
    panel = real_ml_panel().filter(pl.col("taxonomy_version") == "VAS_TT200_2014")
    trees = result.classifier.get_booster().trees_to_dataframe()
    assert set(trees.loc[trees["Feature"] != "Leaf", "Feature"])
    probe = panel.filter(pl.col("period_end_date") >= date(2025, 1, 1)).head(1)
    assert probe.height == 1
    for feature in ("interest_coverage", "roa"):
        constraints = result.classifier.get_params()["monotone_constraints"]
        assert constraints[result.features.index(feature)] == -1
        # Sensitivity probes use observed feature values, with a model fitted
        # exclusively on unchanged archived observations and mature labels.
        grid = np.unique(
            np.quantile(panel[feature].drop_nulls().to_numpy(), np.linspace(0, 1, 12))
        )
        assert grid.size > 1
        probes = pl.concat(
            [probe.with_columns(pl.lit(float(value)).alias(feature)) for value in grid]
        )
        scores = score_distress_model(result, probes)["distress_risk_score"].to_numpy()
        assert np.isfinite(scores).all()
        assert np.all(np.diff(scores) <= 1e-12)


def test_target_preserves_debt_free_labels_positive_events_and_exact_quarter_onset() -> (
    None
):
    debt_free = _periods().with_columns(
        pl.lit(None, dtype=pl.Float64).alias("interest_coverage"),
        pl.lit("NO_INTEREST_EXPENSE").alias("interest_coverage_flag"),
    )
    targets = build_distress_targets(debt_free)
    q1_2020 = targets.filter(
        (pl.col("fiscal_year") == 2020) & (pl.col("fiscal_quarter") == 1)
    ).row(0, named=True)
    assert q1_2020["distress_target"] == 0
    assert q1_2020["already_distressed_at_t"] is False

    partial_secondary = _periods().with_columns(
        pl.when((pl.col("fiscal_year") == 2021) & (pl.col("fiscal_quarter") == 2))
        .then(pl.lit(None, dtype=pl.Float64))
        .otherwise(pl.col("roa"))
        .alias("roa")
    )
    q4_2020 = (
        build_distress_targets(partial_secondary)
        .filter((pl.col("fiscal_year") == 2020) & (pl.col("fiscal_quarter") == 4))
        .row(0, named=True)
    )
    assert q4_2020["distress_target"] == 1

    gapped = pl.DataFrame(
        {
            "issuer_id": ["GAP", "GAP"],
            "statement_scope": ["CONSOLIDATED", "CONSOLIDATED"],
            "period_type": ["QUARTER", "QUARTER"],
            "fiscal_year": [2020, 2023],
            "fiscal_quarter": [1, 1],
            "period_end_date": [date(2020, 3, 31), date(2023, 3, 31)],
            "accounting_regime": ["CORPORATE", "CORPORATE"],
            "BS_TOTAL_EQUITY": [100.0, 100.0],
            "parent_equity": [100.0, 100.0],
            "interest_coverage": [0.5, 0.5],
            "CF_OPERATING_CASH_FLOW": [-5.0, -5.0],
            "current_ratio": [0.8, 0.8],
            "roa": [0.02, 0.02],
            "_period_available_at": [date(2020, 5, 1), date(2023, 5, 1)],
        }
    )
    gapped_out = build_distress_targets(gapped)
    assert gapped_out["already_distressed_at_t"].to_list() == [False, False]


def test_treeshap_additivity_original_feature_names_and_per_period_peer_medians() -> (
    None
):
    import json
    from finintel.analytics.comparisons import benchmark_ratios
    from finintel.ml.supervised.explain import (
        compute_shap_contributions,
        explain_distress,
        explain_global_importance,
    )
    from finintel.ml.supervised.train import score_distress_model, train_distress_model
    from tests.real_financial import real_ml_panel

    features = ("roa", "interest_coverage", "debt_to_equity", "altman_z_double_prime")
    panel = real_ml_panel().filter(pl.col("taxonomy_version") == "VAS_TT200_2014")
    train = panel.filter(
        (pl.col("label_available_at") <= date(2025, 1, 1))
        & pl.col("distress_target").is_not_null()
    )
    evaluation = panel.filter(
        (pl.col("period_end_date") >= date(2025, 1, 1))
        & pl.col("distress_target").is_not_null()
    ).head(12)
    assert evaluation.height == 12
    result = train_distress_model(train, features=features)
    benchmarks = benchmark_ratios(panel)
    expected_medians = {
        (
            row["issuer_id"],
            row["statement_scope"],
            row["period_type"],
            row["period_end_date"],
            row["metric_or_ratio_name"],
        ): row["peer_median"]
        for row in benchmarks.iter_rows(named=True)
    }
    explained = explain_distress(result, evaluation, peer_medians=benchmarks)
    scored = score_distress_model(result, evaluation)
    base, original_features, contributions, margins = compute_shap_contributions(
        result, evaluation
    )
    assert original_features == features
    assert np.allclose(
        base + contributions.sum(axis=1),
        scored["distress_risk_score"].to_numpy(),
        rtol=1e-6,
        atol=1e-6,
    )
    assert np.allclose(margins, scored["distress_risk_score"].to_numpy(), atol=1e-6)
    for idx, raw in enumerate(explained["shap_top_drivers_json"].to_list()):
        payload = json.loads(raw)
        drivers = payload["top_risk_increasing"] + payload["top_risk_decreasing"]
        row = evaluation.row(idx, named=True)
        for driver in drivers:
            assert driver["feature"] in features
            key = (
                row["issuer_id"],
                row["statement_scope"],
                row["period_type"],
                row["period_end_date"],
                driver["feature"],
            )
            expected = expected_medians.get(key)
            if expected is not None:
                assert driver["peer_median"] == pytest.approx(expected)
        reconstructed = payload["base_value"] + sum(
            driver["shap_delta"] for driver in drivers
        )
        assert reconstructed == pytest.approx(
            scored["distress_risk_score"][idx], abs=1e-6
        )
    importance = explain_global_importance(result, evaluation)
    assert set(importance) == set(features)
    assert all(not name.endswith("_missing") for name in importance)


def test_export_global_feature_importance_folds_missing_indicators() -> None:
    """T3.3 (B-11, F2/F5): booster gain/weight shares and unique-tree coverage
    fold *_missing indicators into their base feature (union of tree IDs, never
    double-counting a tree that splits on both base and *_missing), shares sum
    to 1.0, mean_abs_shap matches explain_global_importance, and output order
    is deterministic (-gain_share, feature)."""
    from finintel.ml.supervised.explain import (
        explain_global_importance,
        export_global_feature_importance,
    )
    from finintel.ml.supervised.train import train_distress_model
    from tests.real_financial import real_ml_panel

    features = ("roa", "interest_coverage", "debt_to_equity", "altman_z_double_prime")
    panel = real_ml_panel().filter(pl.col("taxonomy_version") == "VAS_TT200_2014")
    base_train = panel.filter(
        (pl.col("label_available_at") <= date(2025, 1, 1))
        & pl.col("distress_target").is_not_null()
    )
    # Deterministic partial masking on distressed rows ensures XGBoost genuinely
    # splits on both base features AND *_missing indicators, including trees
    # where base and *_missing co-occur (exercising tree-ID union semantics).
    train = (
        base_train.with_row_index("_row_i")
        .with_columns(
            pl.when((pl.col("distress_target") == 1) & ((pl.col("_row_i") % 2) == 0))
            .then(pl.lit(None, dtype=pl.Float64))
            .otherwise(pl.col("interest_coverage"))
            .alias("interest_coverage"),
            pl.when((pl.col("distress_target") == 1) & ((pl.col("_row_i") % 3) == 0))
            .then(pl.lit(None, dtype=pl.Float64))
            .otherwise(pl.col("roa"))
            .alias("roa"),
        )
        .drop("_row_i")
    )
    evaluation = panel.filter(
        (pl.col("period_end_date") >= date(2025, 1, 1))
        & pl.col("distress_target").is_not_null()
    ).head(12)
    assert evaluation.height == 12
    result = train_distress_model(train, features=features)
    booster = result.classifier.get_booster()
    gain = booster.get_score(importance_type="total_gain")
    weight = booster.get_score(importance_type="weight")
    missing_keys = [
        f"f{idx}"
        for idx, name in enumerate(result.features)
        if name.endswith("_missing")
    ]
    # Anti-mutation-blindness precondition: booster must split on >=1 *_missing indicator.
    assert any(key in weight for key in missing_keys)

    trees_df = booster.trees_to_dataframe()
    split_nodes = trees_df[trees_df["Feature"] != "Leaf"]
    num_rounds = int(booster.num_boosted_rounds())
    assert num_rounds > 0

    # Precondition: at least one feature has both base and *_missing in the same tree
    # so naive sum of coverages would strictly exceed true union coverage.
    overlapping_features: list[str] = []
    for base_name in features:
        base_idx = result.features.index(base_name)
        miss_name = f"{base_name}_missing"
        if miss_name not in result.features:
            continue
        miss_idx = result.features.index(miss_name)
        base_trees = set(
            split_nodes.loc[split_nodes["Feature"] == f"f{base_idx}", "Tree"].tolist()
        )
        miss_trees = set(
            split_nodes.loc[split_nodes["Feature"] == f"f{miss_idx}", "Tree"].tolist()
        )
        if base_trees & miss_trees:
            overlapping_features.append(base_name)
    assert overlapping_features, (
        "Expected at least one feature with base and *_missing splits in the same tree."
    )

    exported = export_global_feature_importance(result, evaluation)
    entries = exported["features"]
    assert {entry["feature"] for entry in entries} == set(features)
    assert not any(entry["feature"].endswith("_missing") for entry in entries)
    assert sum(entry["gain_share"] for entry in entries) == pytest.approx(1.0)
    assert sum(entry["split_share"] for entry in entries) == pytest.approx(1.0)
    assert exported["total_splits"] > 0
    assert exported["reference_rows"] == 12

    # Deterministic ordering: gain_share descending, ties by feature name ascending.
    sort_keys = [(-entry["gain_share"], entry["feature"]) for entry in entries]
    assert sort_keys == sorted(sort_keys)

    total_gain = float(sum(gain.values()))
    total_splits = int(sum(weight.values()))
    assert exported["total_gain"] == pytest.approx(total_gain)
    assert exported["total_splits"] == total_splits
    shap_values = explain_global_importance(result, evaluation)
    for entry in entries:
        assert entry["mean_abs_shap"] == pytest.approx(shap_values[entry["feature"]])
        folded_idx = [
            idx
            for idx, name in enumerate(result.features)
            if name == entry["feature"] or name == f"{entry['feature']}_missing"
        ]
        folded_keys = [f"f{idx}" for idx in folded_idx]
        expected_gain = sum(gain.get(key, 0.0) for key in folded_keys)
        assert entry["gain_share"] == pytest.approx(expected_gain / total_gain)
        expected_splits = sum(weight.get(key, 0.0) for key in folded_keys)
        assert entry["split_share"] == pytest.approx(expected_splits / total_splits)
        expected_tree_ids = set(
            split_nodes.loc[split_nodes["Feature"].isin(folded_keys), "Tree"].tolist()
        )
        expected_coverage = len(expected_tree_ids) / num_rounds
        assert 0.0 <= entry["tree_coverage"] <= 1.0
        assert entry["tree_coverage"] == pytest.approx(expected_coverage, abs=1e-12)
        if entry["feature"] in overlapping_features:
            naive_sum = (
                sum(
                    len(
                        set(
                            split_nodes.loc[
                                split_nodes["Feature"] == key, "Tree"
                            ].tolist()
                        )
                    )
                    for key in folded_keys
                )
                / num_rounds
            )
            assert entry["tree_coverage"] < naive_sum


def test_export_global_feature_importance_fails_closed_on_zero_split_model() -> None:
    """T3.3 (B-11): a model whose booster grew stumps only (constant
    features -> get_score returns {}) or 0 boosted rounds yields an empty
    feature list, never a fabricated uniform distribution."""
    from dataclasses import replace

    import xgboost as xgb

    from finintel.ml.supervised.explain import export_global_feature_importance
    from finintel.ml.supervised.train import train_distress_model
    from tests.real_financial import real_ml_panel

    features = ("roa", "interest_coverage", "debt_to_equity", "altman_z_double_prime")
    panel = real_ml_panel().filter(pl.col("taxonomy_version") == "VAS_TT200_2014")
    train = panel.filter(
        (pl.col("label_available_at") <= date(2025, 1, 1))
        & pl.col("distress_target").is_not_null()
    )
    evaluation = panel.filter(
        (pl.col("period_end_date") >= date(2025, 1, 1))
        & pl.col("distress_target").is_not_null()
    ).head(12)
    const_train = train.with_columns([pl.lit(0.5).alias(name) for name in features])
    const_result = train_distress_model(const_train, features=features)
    booster = const_result.classifier.get_booster()
    assert booster.get_score(importance_type="total_gain") == {}
    assert booster.get_score(importance_type="weight") == {}
    exported = export_global_feature_importance(const_result, evaluation)
    assert exported["features"] == []
    assert exported["total_splits"] == 0
    assert exported["total_gain"] == pytest.approx(0.0)
    assert exported["reference_rows"] == 12

    # 0-round booster also fails closed cleanly without raising on trees_to_dataframe().
    matrix = (
        const_result.preprocessor.transform(evaluation)
        .select(const_result.features)
        .to_numpy()
    )
    zero_clf = xgb.XGBClassifier(n_estimators=0, max_depth=2, random_state=42)
    zero_clf.fit(matrix, np.array([0, 1] * (matrix.shape[0] // 2)))
    assert zero_clf.get_booster().num_boosted_rounds() == 0
    zero_result = replace(const_result, classifier=zero_clf)
    zero_exported = export_global_feature_importance(zero_result, evaluation)
    assert zero_exported == {
        "features": [],
        "total_gain": 0.0,
        "total_splits": 0,
        "reference_rows": 12,
    }


def test_export_global_feature_importance_fails_closed_on_empty_frame() -> None:
    """T3.3 (B-11, F6): an empty reference frame still validates the booster
    and required columns, preserves the booster's true total_gain and
    total_splits, and returns an empty feature list with reference_rows == 0."""
    from dataclasses import replace

    from finintel.ml.supervised.explain import export_global_feature_importance
    from finintel.ml.supervised.train import train_distress_model
    from tests.real_financial import real_ml_panel

    features = ("roa", "interest_coverage", "debt_to_equity", "altman_z_double_prime")
    panel = real_ml_panel().filter(pl.col("taxonomy_version") == "VAS_TT200_2014")
    train = panel.filter(
        (pl.col("label_available_at") <= date(2025, 1, 1))
        & pl.col("distress_target").is_not_null()
    )
    evaluation = panel.filter(
        (pl.col("period_end_date") >= date(2025, 1, 1))
        & pl.col("distress_target").is_not_null()
    ).head(12)
    result = train_distress_model(train, features=features)
    empty_valid = evaluation.head(0)

    # (a) Invalid classifier must fail closed even on an empty reference frame.
    with pytest.raises(ContractViolationError):
        export_global_feature_importance(
            replace(result, classifier=object()), empty_valid
        )

    # (b) Empty frame missing a required preprocessor feature must fail closed.
    with pytest.raises(ContractViolationError):
        export_global_feature_importance(result, empty_valid.drop("roa"))

    # (c) Valid empty frame preserves true booster total_gain and total_splits.
    booster = result.classifier.get_booster()
    expected_gain = float(sum(booster.get_score(importance_type="total_gain").values()))
    expected_splits = int(sum(booster.get_score(importance_type="weight").values()))
    assert expected_gain > 0.0
    assert expected_splits > 0
    exported = export_global_feature_importance(result, empty_valid)
    assert exported["features"] == []
    assert exported["reference_rows"] == 0
    assert exported["total_gain"] == pytest.approx(expected_gain)
    assert exported["total_splits"] == expected_splits


def test_export_global_feature_importance_supports_named_booster_and_rejects_schema_mismatch() -> (
    None
):
    """T3.3 (B-11, F3): named boosters (booster.feature_names == training.features)
    produce identical importance to unnamed boosters, while schema mismatches
    and non-XGBoost classifiers fail closed with ContractViolationError."""
    from dataclasses import replace

    from finintel.ml.supervised.explain import export_global_feature_importance
    from finintel.ml.supervised.train import train_distress_model
    from tests.real_financial import real_ml_panel

    features = ("roa", "interest_coverage", "debt_to_equity", "altman_z_double_prime")
    panel = real_ml_panel().filter(pl.col("taxonomy_version") == "VAS_TT200_2014")
    train = panel.filter(
        (pl.col("label_available_at") <= date(2025, 1, 1))
        & pl.col("distress_target").is_not_null()
    )
    evaluation = panel.filter(
        (pl.col("period_end_date") >= date(2025, 1, 1))
        & pl.col("distress_target").is_not_null()
    ).head(12)
    result = train_distress_model(train, features=features)

    # Pure contract check (F4): export_global_feature_importance does NOT implicitly
    # filter already_distressed_at_t rows — callers decide cohort filtering.
    with_distressed_flag = evaluation.with_columns(
        pl.lit(True).alias("already_distressed_at_t")
    )
    unnamed_exported = export_global_feature_importance(result, with_distressed_flag)
    assert unnamed_exported["reference_rows"] == evaluation.height
    assert sum(e["gain_share"] for e in unnamed_exported["features"]) == pytest.approx(
        1.0
    )

    # (a) Named booster produces identical non-zero gain_share / split_share / tree_coverage.
    booster = result.classifier.get_booster()
    booster.feature_names = list(result.features)
    named_exported = export_global_feature_importance(result, with_distressed_flag)
    assert named_exported["total_gain"] == pytest.approx(unnamed_exported["total_gain"])
    assert named_exported["total_splits"] == unnamed_exported["total_splits"]
    assert named_exported["reference_rows"] == unnamed_exported["reference_rows"]
    assert sum(e["gain_share"] for e in named_exported["features"]) == pytest.approx(
        1.0
    )
    for named_e, unnamed_e in zip(
        named_exported["features"], unnamed_exported["features"], strict=True
    ):
        assert named_e["feature"] == unnamed_e["feature"]
        assert named_e["gain_share"] == pytest.approx(unnamed_e["gain_share"])
        assert named_e["split_share"] == pytest.approx(unnamed_e["split_share"])
        assert named_e["tree_coverage"] == pytest.approx(
            unnamed_e["tree_coverage"], abs=1e-12
        )
        assert named_e["mean_abs_shap"] == pytest.approx(unnamed_e["mean_abs_shap"])

    # (b) Mismatched booster.feature_names raises ContractViolationError.
    booster.feature_names = list(reversed(result.features))
    with pytest.raises(ContractViolationError):
        export_global_feature_importance(result, evaluation)
    booster.feature_names = None

    # (c) Mismatched len(training.features) != booster.num_features() raises ContractViolationError.
    with pytest.raises(ContractViolationError):
        export_global_feature_importance(
            replace(result, features=result.features[:-1]), evaluation
        )

    # (d) Duplicate feature names in training.features raises ContractViolationError.
    dup_features = (result.features[0], *result.features[:-1])
    with pytest.raises(ContractViolationError):
        export_global_feature_importance(
            replace(result, features=dup_features), evaluation
        )

    # (e) Non-XGBoost classifier raises ContractViolationError on non-empty frame.
    with pytest.raises(ContractViolationError):
        export_global_feature_importance(
            replace(result, classifier=object()), evaluation
        )


def test_pit_splits_prevent_restatement_leakage_and_enforce_exact_filing() -> None:
    from finintel.ml.supervised.temporal_split import (
        build_pit_ml_splits,
        purged_walk_forward_split,
    )
    from tests.unit.test_layer4_analytics import facts, issuer

    sample = pl.DataFrame(
        {
            "period_end_date": [date(2020, 12, 31), date(2020, 12, 31)],
            "_period_available_at": [date(2021, 2, 1), date(2021, 2, 1)],
            "label_available_at": [date(2021, 12, 31), date(2021, 12, 31)],
            "distress_target": [0, 1],
            "_exact_filing_basis": [True, False],
            "_label_exact_filing_basis": [True, True],
        }
    )
    strict = purged_walk_forward_split(
        sample,
        validation_start=date(2022, 1, 1),
        test_start=date(2023, 1, 1),
        require_exact_filing=True,
    )
    assert strict["train"].height == 1
    assert strict["train"]["distress_target"].item() == 0

    quarter_template: dict[str, float | None] = {
        "BS_TOTAL_ASSETS": 1000.0,
        "BS_TOTAL_EQUITY": 500.0,
        "BS_MINORITY_INTEREST": 0.0,
        "BS_TOTAL_LIABILITIES": 500.0,
        "BS_CURRENT_ASSETS": 400.0,
        "BS_CURRENT_LIABILITIES": 200.0,
        "BS_CASH_AND_EQUIVALENTS": 100.0,
        "BS_SHORT_TERM_BORROWINGS": 100.0,
        "BS_RETAINED_EARNINGS": 200.0,
        "IS_NET_REVENUE": 300.0,
        "IS_GROSS_PROFIT": 120.0,
        "IS_PROFIT_BEFORE_TAX": 50.0,
        "IS_INTEREST_EXPENSE": 5.0,
        "IS_NET_INCOME": 40.0,
        "IS_NET_INCOME_PARENT": 40.0,
        "CF_OPERATING_CASH_FLOW": 45.0,
    }
    raw_facts = facts(
        {(y, q): quarter_template for y in range(2019, 2024) for q in range(1, 5)}
    ).with_columns(
        pl.lit("EXACT_FILING").alias("published_at_basis"),
        pl.col("effective_available_at").alias("published_at"),
    )
    restatement_2024 = raw_facts.filter(
        (pl.col("fiscal_year") == 2020)
        & (pl.col("fiscal_quarter") == 4)
        & (pl.col("metric_id") == "BS_CURRENT_ASSETS")
    ).with_columns(
        pl.lit(9999.0).alias("value"),
        pl.lit(2, dtype=pl.Int64).alias("revision_no"),
        pl.lit("FPT-2020-4-RESTATED-2024").alias("filing_id"),
        pl.lit(["FPT-2020-4-RESTATED-2024"]).alias("source_filing_ids"),
        pl.lit(date(2024, 5, 1)).alias("published_at"),
        pl.lit(date(2024, 5, 1)).alias("effective_available_at"),
    )
    splits = build_pit_ml_splits(
        pl.concat([raw_facts, restatement_2024]),
        issuer(),
        validation_start=date(2022, 3, 1),
        test_start=date(2023, 3, 1),
        as_of=date(2025, 1, 1),
        require_exact_filing=True,
    )
    q4_2020_train = splits["train"].filter(
        (pl.col("fiscal_year") == 2020) & (pl.col("fiscal_quarter") == 4)
    )
    assert q4_2020_train.height == 1
    assert q4_2020_train["current_ratio"].item() == pytest.approx(2.0)


def test_ml_pipeline_guardrails_and_publishable_ml_scores_snapshot(
    tmp_path: Path,
) -> None:
    import json
    from finintel.pipeline.analytics import AnalyticsHandler
    from finintel.pipeline.runner import RunRequest, Stage, StepContext
    from finintel.pipeline.state_store import StateStore
    from finintel.storage.ducklake_store import DuckLakeStore
    from finintel.storage.repository import ParquetRepository
    from finintel.storage.schemas import ML_SCORES_KEY, ML_SCORES_TABLE
    from tests.real_financial import AS_OF
    from tests.unit.test_ml08_model_card import build_ml08_real_shape_fixture

    original_facts, issuers, events = build_ml08_real_shape_fixture()
    curated = tmp_path / "curated"
    curated.mkdir()
    original_facts.write_parquet(curated / "financial_facts.parquet")
    issuers.write_parquet(curated / "issuers.parquet")
    events.write_parquet(curated / "regulatory_events.parquet")
    state = StateStore(data_root=tmp_path)
    state.initialize()
    request = RunRequest(source="file")
    ml_options: dict[str, object] = {
        "enabled": True,
        "approved_target": True,
        "validation_start": None,
        "test_start": "2025-01-01",
        "target_mode": "REGULATORY_DISTRESS",
        "regulatory_events_path": "curated/regulatory_events.parquet",
    }
    for run_id, overrides, message in (
        ("unapproved", {"approved_target": False}, "approved_target"),
        ("relaxed-provenance", {"require_exact_filing": False}, "require_exact_filing"),
    ):
        state.start_run(run_id, "CLI_MANUAL", request.log_arguments(), None)
        with pytest.raises(ContractViolationError, match=message):
            AnalyticsHandler(
                state,
                tmp_path,
                {"as_of": AS_OF.isoformat(), "ml": {**ml_options, **overrides}},
            )(StepContext(run_id, Stage.ANALYTICS, request, (), None))
    state.start_run("exact-pipeline", "CLI_MANUAL", request.log_arguments(), None)
    AnalyticsHandler(state, tmp_path, {"as_of": AS_OF.isoformat(), "ml": ml_options})(
        StepContext("exact-pipeline", Stage.ANALYTICS, request, (), None)
    )
    batch = curated / "analytics/exact-pipeline"
    tables = {path.name: pl.read_parquet(path) for path in batch.glob("*.parquet")}
    assert ML_SCORES_TABLE in tables
    report = json.loads(
        (batch / "model_evaluation_report.json").read_text(encoding="utf-8")
    )
    assert set(report["test"]["models"]) == {
        "Baseline_1_AltmanZ",
        "Baseline_2_Logit",
        "XGBoost",
    }
    assert "by_fiscal_year" in report["test"]
    assert report["validation"]["evaluation_role"] == "INNER_PURGED_OOF_CALIBRATION"
    manifest = json.loads((batch / "_ml_run_manifest.json").read_text(encoding="utf-8"))
    assert manifest["require_exact_filing"] is True
    assert manifest["facts_sha256"]
    lake = DuckLakeStore(data_path=tmp_path / "lakehouse/data", state_store=state)
    lake.publish_snapshot(
        "snap_actual_ml",
        {
            "financial_facts.parquet": original_facts,
            "issuers.parquet": issuers,
            **tables,
        },
        run_id="exact-pipeline",
    )
    published = ParquetRepository(data_root=tmp_path, backend="ducklake").read_table(
        ML_SCORES_TABLE
    )
    assert published.sort(ML_SCORES_KEY).equals(
        tables[ML_SCORES_TABLE].sort(ML_SCORES_KEY)
    )
    assert published.height > 0
    roles = set(published["model_role"].drop_nulls().to_list())
    assert roles <= {
        "IN_SAMPLE_TRAIN",
        "OUT_OF_SAMPLE_WALK_FORWARD",
        "OUT_OF_SAMPLE_LIVE",
        "SCREENING_INDICATOR",
    }
    assert "OUT_OF_SAMPLE_LIVE" in roles
    assert published["shap_top_drivers_json"].drop_nulls().len() > 0


def test_sparse_explicit_holdout_is_evaluation_only() -> None:
    from finintel.ml.supervised.train import (
        evaluate_distress_models,
        train_distress_model,
    )
    from tests.real_financial import real_ml_panel
    from tests.unit.test_ml_phase3_contracts import _real_training

    panel = real_ml_panel().filter(
        (pl.col("taxonomy_version") == "VAS_TT200_2014")
        & pl.col("distress_target").is_not_null()
    )
    train = panel.filter(pl.col("label_available_at") <= date(2025, 1, 1))
    holdout = panel.filter(pl.col("period_end_date") >= date(2025, 1, 1))
    assert (
        holdout.filter(
            ~pl.col("already_distressed_at_t") & (pl.col("distress_target") == 1)
        ).height
        == 1
    )
    reference = _real_training()
    evaluated = train_distress_model(train, holdout)
    assert evaluated.oof_strategy == "PURGED_TEMPORAL_OOF"
    assert (
        evaluated.temporal_validation_windows == reference.temporal_validation_windows
    )
    assert evaluated.platt_slope == reference.platt_slope
    assert evaluated.platt_intercept == reference.platt_intercept
    assert (
        evaluated.validation_metrics
        == evaluate_distress_models(reference, holdout)["models"]
    )


def test_target_gap03_indirect_cf_trap_4q_persistence_not_7q_and_event3_all_quarters() -> (
    None
):
    quarter_ends = {1: (3, 31), 2: (6, 30), 3: (9, 30), 4: (12, 31)}

    # 1. POM simulation: CFO > 0 (indirect CF working capital liquidate), EBIT < 0 (IC < 0),
    # CR = 0.35 < 0.80, total_debt > 0, ROA = -0.13 < -0.10.
    pom_rows = []
    for year in range(2020, 2023):
        for q in range(1, 5):
            m, d = quarter_ends[q]
            in_distress = (year == 2021 and q >= 1) or (year == 2022 and q == 1)
            pom_rows.append(
                {
                    "issuer_id": "POM",
                    "statement_scope": "CONSOLIDATED",
                    "period_type": "QUARTER",
                    "fiscal_year": year,
                    "fiscal_quarter": q,
                    "period_end_date": date(year, m, d),
                    "accounting_regime": "CORPORATE",
                    "BS_TOTAL_EQUITY": 500.0,
                    "parent_equity": 500.0,
                    "total_debt": 800.0,
                    "interest_coverage": -0.4 if in_distress else 2.5,
                    "CF_OPERATING_CASH_FLOW": 20.0,  # CFO > 0 trap!
                    "current_ratio": 0.35 if in_distress else 1.8,
                    "roa": -0.13 if in_distress else 0.06,
                    "_period_available_at": date(year, m, d),
                }
            )
    pom_targets = build_distress_targets(pl.DataFrame(pom_rows))
    q4_2020 = pom_targets.filter(
        (pl.col("fiscal_year") == 2020) & (pl.col("fiscal_quarter") == 4)
    ).row(0, named=True)
    assert q4_2020["distress_target"] == 1
    assert q4_2020["already_distressed_at_t"] is False
    for q_idx in range(1, 5):
        row_2021 = pom_targets.filter(
            (pl.col("fiscal_year") == 2021) & (pl.col("fiscal_quarter") == q_idx)
        ).row(0, named=True)
        assert row_2021["already_distressed_at_t"] is True

    # 2. Prove 4Q persistence (NO 7-quarter lookback bug):
    # 2 quarters of liquidity_bad at t-6 (2020-Q1) and t-5 (2020-Q2), then healthy for 5 quarters
    # t-4..t (2020-Q3, 2020-Q4, 2021-Q1, 2021-Q2, 2021-Q3).
    rec_rows = []
    for year in range(2020, 2023):
        for q in range(1, 5):
            m, d = quarter_ends[q]
            liq_hit = year == 2020 and q in (1, 2)
            rec_rows.append(
                {
                    "issuer_id": "REC",
                    "statement_scope": "CONSOLIDATED",
                    "period_type": "QUARTER",
                    "fiscal_year": year,
                    "fiscal_quarter": q,
                    "period_end_date": date(year, m, d),
                    "accounting_regime": "CORPORATE",
                    "BS_TOTAL_EQUITY": 200.0,
                    "parent_equity": 200.0,
                    "interest_coverage": 0.4 if liq_hit else 3.0,
                    "CF_OPERATING_CASH_FLOW": -10.0 if liq_hit else 15.0,
                    "current_ratio": 0.7 if liq_hit else 1.8,
                    "roa": 0.02,
                    "_period_available_at": date(year, m, d),
                }
            )
    rec_targets = build_distress_targets(pl.DataFrame(rec_rows))
    # At 2020-Q4 (t-3..t includes 2020-Q1 and 2020-Q2), trailing_liquidity_4q == 2 -> True
    assert (
        rec_targets.filter(
            (pl.col("fiscal_year") == 2020) & (pl.col("fiscal_quarter") == 4)
        )["already_distressed_at_t"].item()
        is True
    )
    # At 2021-Q3 (t-6 and t-5 were bad, t-4..t are all healthy), already_distressed_at_t MUST be False!
    assert (
        rec_targets.filter(
            (pl.col("fiscal_year") == 2021) & (pl.col("fiscal_quarter") == 3)
        )["already_distressed_at_t"].item()
        is False
    )

    # 3. GATE-ML-2 (ML-04): Mode A evaluates TTM-based Event 3 strictly at t+4 (0% TTM overlap).
    # Severe loss ONLY at 2021-Q2 must NOT trigger 2020-Q4 (t+2 has 50% TTM overlap),
    # while triggering cleanly at 2020-Q2 (where t+4 == 2021-Q2 has 0% TTM overlap).
    ev3_df = _periods().with_columns(
        pl.lit(100.0).alias("BS_TOTAL_EQUITY"),
        pl.when((pl.col("fiscal_year") == 2021) & (pl.col("fiscal_quarter") == 2))
        .then(pl.lit(-0.15))
        .otherwise(pl.lit(0.05))
        .alias("roa"),
        pl.when((pl.col("fiscal_year") == 2021) & (pl.col("fiscal_quarter") == 2))
        .then(pl.lit(-5.0))
        .otherwise(pl.lit(10.0))
        .alias("CF_OPERATING_CASH_FLOW"),
    )
    ev3_targets = build_distress_targets(ev3_df)
    assert (
        ev3_targets.filter(
            (pl.col("fiscal_year") == 2020) & (pl.col("fiscal_quarter") == 4)
        )["distress_target"].item()
        == 0
    )
    assert (
        ev3_targets.filter(
            (pl.col("fiscal_year") == 2020) & (pl.col("fiscal_quarter") == 2)
        )["distress_target"].item()
        == 1
    )


def test_target_gap04_label_exact_filing_basis_uses_period_exact_filing() -> None:
    from finintel.analytics.intermediates import prepare_periods
    from finintel.analytics.ratios import calculate_ratios
    from tests.unit.test_layer4_analytics import facts, issuer

    template: dict[str, float | None] = {
        "BS_TOTAL_ASSETS": 1000.0,
        "BS_TOTAL_EQUITY": 500.0,
        "BS_MINORITY_INTEREST": 0.0,
        "BS_TOTAL_LIABILITIES": 500.0,
        "BS_CURRENT_ASSETS": 400.0,
        "BS_CURRENT_LIABILITIES": 200.0,
        "BS_CASH_AND_EQUIVALENTS": 100.0,
        "BS_SHORT_TERM_BORROWINGS": 100.0,
        "BS_RETAINED_EARNINGS": 200.0,
        "IS_NET_REVENUE": 300.0,
        "IS_GROSS_PROFIT": 120.0,
        "IS_PROFIT_BEFORE_TAX": 50.0,
        "IS_INTEREST_EXPENSE": 5.0,
        "IS_NET_INCOME": 40.0,
        "IS_NET_INCOME_PARENT": 40.0,
        "CF_OPERATING_CASH_FLOW": 45.0,
    }
    raw_facts = facts(
        {(y, q): template for y in range(2017, 2021) for q in range(1, 5)}
    ).with_columns(
        pl.when(pl.col("fiscal_year") == 2017)
        .then(pl.lit("STATUTORY_LAG"))
        .otherwise(pl.lit("EXACT_FILING"))
        .alias("published_at_basis"),
        pl.when(pl.col("fiscal_year") == 2017)
        .then(pl.lit(None, dtype=pl.Date))
        .otherwise(pl.col("effective_available_at"))
        .alias("published_at"),
    )
    periods = prepare_periods(
        raw_facts, issuer(), as_of=date(2021, 6, 1), include_ml_inputs=True
    )
    ratios = calculate_ratios(periods)
    targets = build_distress_targets(ratios, as_of=date(2021, 6, 1))
    window_rows = targets.filter(
        ((pl.col("fiscal_year") == 2018) & (pl.col("fiscal_quarter") == 4))
        | ((pl.col("fiscal_year") == 2019) & pl.col("fiscal_quarter").is_in([1, 2, 3]))
    )
    assert window_rows.height == 4
    assert window_rows["_label_exact_filing_basis"].to_list() == [True] * 4


def test_pit_symmetric_peer_z_prevents_future_icb_leakage_and_upgrades_when_historical_icb_present() -> (
    None
):
    from finintel.ml.supervised.temporal_split import (
        build_pit_ml_splits,
        resolve_peer_standardization_mode,
    )
    from finintel.ml.supervised.train import (
        BASE_FEATURES,
        SECTOR_ADJUSTED_FEATURES,
        _constraints,
    )
    from tests.unit.test_layer4_analytics import facts

    assert len(BASE_FEATURES) == 23
    assert len(SECTOR_ADJUSTED_FEATURES) == 23
    adj_constraints = dict(
        zip(
            SECTOR_ADJUSTED_FEATURES,
            _constraints(SECTOR_ADJUSTED_FEATURES),
            strict=True,
        )
    )
    assert adj_constraints["sector_z_cash_conversion_cycle"] == 1
    assert adj_constraints["sector_z_debt_to_equity"] == 1
    assert adj_constraints["sector_z_asset_turnover"] == -1
    assert adj_constraints["sector_z_ebit_margin"] == -1
    assert adj_constraints["overdue_or_late_count_4q"] == 1
    assert adj_constraints["consecutive_loss_quarters"] == 1
    assert adj_constraints["cross_sectional_asset_size_pct"] == 0

    def make_corp_facts(idx: int) -> pl.DataFrame:
        template: dict[str, float | None] = {
            "BS_TOTAL_ASSETS": 1000.0 * (1.0 + 0.05 * idx),
            "BS_TOTAL_EQUITY": 450.0 * (1.0 + 0.04 * idx),
            "BS_MINORITY_INTEREST": 10.0,
            "BS_TOTAL_LIABILITIES": 550.0 * (1.0 + 0.06 * idx),
            "BS_CURRENT_ASSETS": 360.0,
            "BS_CURRENT_LIABILITIES": 200.0,
            "BS_CASH_AND_EQUIVALENTS": 80.0,
            "BS_SHORT_TERM_BORROWINGS": 120.0 + 10.0 * idx,
            "BS_LONG_TERM_BORROWINGS": 90.0,
            "BS_RETAINED_EARNINGS": 150.0,
            "BS_INVENTORIES": 70.0 + 3.0 * idx,
            "BS_TRADE_RECEIVABLES_ST": 95.0 + 2.0 * idx,
            "BS_TRADE_PAYABLES_ST": 65.0 + 4.0 * idx,
            "BS_TANGIBLE_FIXED_ASSETS": 300.0,
            "IS_NET_REVENUE": 260.0 + 12.0 * idx,
            "IS_COST_OF_GOODS_SOLD": 160.0 + 6.0 * idx,
            "IS_GROSS_PROFIT": 100.0 + 6.0 * idx,
            "IS_OPERATING_PROFIT": 42.0 + 2.0 * idx,
            "IS_PROFIT_BEFORE_TAX": 38.0 + 2.0 * idx,
            "IS_INTEREST_EXPENSE": 4.0,
            "IS_CURRENT_INCOME_TAX": 7.0,
            "IS_DEFERRED_INCOME_TAX": 0.5,
            "IS_NET_INCOME": 30.5 + 1.5 * idx,
            "IS_NET_INCOME_PARENT": 28.0 + 1.5 * idx,
            "IS_SELLING_EXPENSES": 12.0,
            "IS_ADMINISTRATIVE_EXPENSES": 15.0,
            "CF_OPERATING_CASH_FLOW": 34.0 + 1.0 * idx,
            "CF_CAPITAL_EXPENDITURE": -12.0,
            "CF_DEPRECIATION_AMORTIZATION": 8.0,
        }
        return facts(
            {(y, q): template for y in range(2018, 2025) for q in range(1, 5)},
            issuer_id=f"P_{idx:02d}",
        ).with_columns(
            pl.lit("EXACT_FILING").alias("published_at_basis"),
            pl.col("effective_available_at").alias("published_at"),
        )

    all_facts = pl.concat([make_corp_facts(i) for i in range(10)])
    issuers_2025_a = pl.DataFrame(
        {
            "issuer_id": [f"P_{i:02d}" for i in range(10)],
            "ticker": [f"P{i:02d}" for i in range(10)],
            "accounting_regime": ["CORPORATE"] * 10,
            "icb_code_level2": ["2000" if i < 5 else "3000" for i in range(10)],
            "icb_code_level3": ["201010" if i < 5 else "301010" for i in range(10)],
            "industry_snapshot_date": [date(2025, 1, 1)] * 10,
        }
    )
    issuers_2025_b = issuers_2025_a.with_columns(
        pl.lit("9000").alias("icb_code_level2"),
        pl.lit("901010").alias("icb_code_level3"),
    )
    splits_a = build_pit_ml_splits(
        all_facts,
        issuers_2025_a,
        validation_start=date(2021, 12, 1),
        test_start=date(2023, 3, 1),
        as_of=date(2025, 3, 1),
    )
    splits_b = build_pit_ml_splits(
        all_facts,
        issuers_2025_b,
        validation_start=date(2021, 12, 1),
        test_start=date(2023, 3, 1),
        as_of=date(2025, 3, 1),
    )
    assert (
        resolve_peer_standardization_mode(splits_a["train"], splits_a["validation"])
        == "PIT_REGIME_SYMMETRIC"
    )
    for fold_name in ("train", "validation", "test"):
        assert splits_a[fold_name].height > 0
        for z_col in (
            "sector_z_cash_conversion_cycle",
            "sector_z_asset_turnover",
            "sector_z_debt_to_equity",
            "sector_z_ebit_margin",
        ):
            assert np.allclose(
                splits_a[fold_name][z_col].to_numpy(),
                splits_b[fold_name][z_col].to_numpy(),
                atol=1e-12,
                equal_nan=True,
            )

    issuers_2017 = issuers_2025_a.with_columns(
        pl.lit(date(2017, 1, 1)).alias("industry_snapshot_date")
    )
    splits_hist = build_pit_ml_splits(
        all_facts,
        issuers_2017,
        validation_start=date(2021, 12, 1),
        test_start=date(2023, 3, 1),
        as_of=date(2025, 3, 1),
    )
    assert (
        resolve_peer_standardization_mode(
            splits_hist["train"], splits_hist["validation"]
        )
        == "PIT_ICB"
    )


def test_margin_platt_calibrator_and_real_temporal_positive_issuer_guard() -> None:
    from finintel.ml.supervised.train import (
        MarginPlattCalibrator,
        train_distress_model,
    )
    from finintel.ml.unsupervised import InsufficientModelData

    # 1. Direct test on MarginPlattCalibrator: degenerate inverted margins (w <= 0)
    # must trigger monotone MLE intercept-only fallback (slope == 1.0) matching validation prevalence
    raw_margins_deg = np.array([-2.0, -1.5, -1.0, -0.5, 0.5, 1.0, 1.5, 2.0])
    y_deg = np.array([1, 1, 1, 0, 0, 0, 0, 0], dtype=np.int8)
    cal_deg = MarginPlattCalibrator(classifier=None).fit_margins(raw_margins_deg, y_deg)
    assert cal_deg.slope == pytest.approx(1.0)
    probs_deg = cal_deg.predict_margin_proba(raw_margins_deg)[:, 1]
    assert np.all(np.diff(probs_deg) > 0.0)
    assert float(np.mean(probs_deg)) == pytest.approx(float(np.mean(y_deg)), abs=1e-4)

    # 1b. Shifted raw_margin where LogisticRegression slope exceeds PLATT_MAX_SLOPE (5.0):
    # _fit_platt_params clamps slope=5.0 (H-07 [0.15, 5.0]) and solves centered 1D MLE intercept.
    rng_shift = np.random.default_rng(0)
    shifted_margins = np.concatenate(
        [
            rng_shift.uniform(-4.5, -4.05, size=2500),
            rng_shift.uniform(-3.95, -3.5, size=2500),
        ]
    )
    y_shift = np.array([0] * 2500 + [1] * 2500, dtype=np.int8)
    cal_shift = MarginPlattCalibrator(classifier=None).fit_margins(
        shifted_margins, y_shift
    )
    assert cal_shift.slope == pytest.approx(5.0)
    assert cal_shift.intercept > 17.0
    probs_shift = cal_shift.predict_margin_proba(shifted_margins)[:, 1]
    assert float(np.mean(probs_shift)) == pytest.approx(0.5, abs=5e-3)

    # Sparse evaluation must never trigger shuffled calibration.
    from tests.real_financial import real_ml_panel
    from tests.unit.test_ml_phase3_contracts import _real_training

    trained = _real_training()
    assert trained.oof_strategy == "PURGED_TEMPORAL_OOF"
    assert 0.15 <= trained.platt_slope <= 5.0
    panel = real_ml_panel().filter(
        (pl.col("label_available_at") <= date(2025, 1, 1))
        & (pl.col("taxonomy_version") == "VAS_TT200_2014")
        & pl.col("distress_target").is_not_null()
        & ~pl.col("already_distressed_at_t")
    )
    positive_issuers = (
        panel.filter(pl.col("distress_target") == 1)["issuer_id"]
        .unique()
        .head(2)
        .to_list()
    )
    assert len(positive_issuers) == 2
    insufficient = panel.filter(
        (pl.col("distress_target") == 0) | pl.col("issuer_id").is_in(positive_issuers)
    )
    with pytest.raises(InsufficientModelData, match="unique positive issuers"):
        train_distress_model(insufficient, min_unique_positive_issuers=3)


def test_cli_ml_config_accepts_two_way_split_and_rejects_invalid_dates(
    tmp_path: Path,
) -> None:
    from finintel.pipeline.analytics import AnalyticsHandler
    from finintel.pipeline.state_store import StateStore

    state = StateStore(data_root=tmp_path)
    base: dict[str, object] = {
        "enabled": True,
        "approved_target": True,
        "test_start": "2025-01-01",
    }
    for optional in ({}, {"validation_start": None}):
        config = AnalyticsHandler(
            state, tmp_path, {"ml": {**base, **optional}}
        )._build_ml_config()
        assert config.validation_start is None
        assert config.test_start == date(2025, 1, 1)
    explicit = AnalyticsHandler(
        state, tmp_path, {"ml": {**base, "validation_start": "2022-01-01"}}
    )._build_ml_config()
    assert explicit.validation_start == date(2022, 1, 1)
    for field in ("validation_start", "test_start"):
        with pytest.raises(ContractViolationError, match=field):
            AnalyticsHandler(
                state, tmp_path, {"ml": {**base, field: "invalid-date"}}
            )._build_ml_config()


def test_mode_b_regulatory_distress_offline_contract_delisting_and_right_censoring(
    tmp_path: Path,
) -> None:
    from finintel.pipeline.analytics import AnalyticsHandler
    from finintel.pipeline.runner import RunRequest, Stage, StepContext
    from finintel.pipeline.state_store import StateStore

    base = _periods().with_columns(pl.lit(100.0).alias("BS_TOTAL_EQUITY"))

    # (a) Missing or invalid regulatory_events raises ContractViolationError
    with pytest.raises(ContractViolationError, match="regulatory_events"):
        build_distress_targets(
            base,
            mode="REGULATORY_DISTRESS",
            regulatory_events=None,
            as_of=date(2023, 12, 31),
        )

    bad_events = pl.DataFrame(
        {
            "issuer_id": ["ABC"],
            "event_date": [date(2021, 5, 1)],
            "event_type": ["UNKNOWN_EVENT"],
        }
    )
    with pytest.raises(ContractViolationError, match="event_type"):
        build_distress_targets(
            base,
            mode="REGULATORY_DISTRESS",
            regulatory_events=bad_events,
            as_of=date(2023, 12, 31),
        )

    # (b) FORCED_DELISTING at a_t + 180d produces distress_target == 1 even when post-delisting
    # quarters t+3 and t+4 are absent, (c) multiple events in 1 year do not duplicate rows,
    # and (B-01) label_available_at is symmetrically locked to a_t + 365d for y=1 as well as y=0.
    delisted_periods = base.filter(
        (pl.col("fiscal_year") == 2020)
        | ((pl.col("fiscal_year") == 2021) & pl.col("fiscal_quarter").is_in([1, 2]))
    )
    multi_events = pl.DataFrame(
        {
            "issuer_id": ["ABC", "ABC"],
            "event_date": [date(2021, 4, 15), date(2021, 6, 20)],
            "event_type": ["CONTROL", "FORCED_DELISTING"],
        }
    )
    out_delist = build_distress_targets(
        delisted_periods,
        mode="REGULATORY_DISTRESS",
        as_of=date(2022, 3, 1),
        regulatory_events=multi_events,
    )
    assert out_delist.height == delisted_periods.height
    q4_2020 = out_delist.filter(
        (pl.col("fiscal_year") == 2020) & (pl.col("fiscal_quarter") == 4)
    ).row(0, named=True)
    assert q4_2020["distress_target"] == 1
    assert q4_2020["label_available_at"] == date(2021, 12, 31)

    # (d) Symmetric right-censoring lock (B-01) on BOTH y=1 and y=0:
    # For 2020-Q4 (a_t = 2020-12-31), horizon_end = a_t + 365d = 2021-12-31.
    # If as_of = 2021-10-01, BOTH negative AND positive rows (even with event on 2021-04-15)
    # stay censored (distress_target is None) because a_t + 365d > as_of.
    early_filings = base.with_columns(
        pl.when(pl.col("fiscal_year") == 2021)
        .then(pl.lit(date(2021, 9, 1)))
        .otherwise(pl.col("_period_available_at"))
        .alias("_period_available_at"),
        pl.when((pl.col("fiscal_year") == 2021) & (pl.col("fiscal_quarter") == 4))
        .then(pl.lit(date(2021, 9, 1)))
        .otherwise(pl.col("period_end_date"))
        .alias("period_end_date"),
    )
    empty_events = pl.DataFrame(
        schema={"issuer_id": pl.String, "event_date": pl.Date, "event_type": pl.String}
    )
    censored_neg = build_distress_targets(
        early_filings,
        mode="REGULATORY_DISTRESS",
        as_of=date(2021, 10, 1),
        regulatory_events=empty_events,
    )
    q4_censored = censored_neg.filter(
        (pl.col("fiscal_year") == 2020) & (pl.col("fiscal_quarter") == 4)
    ).row(0, named=True)
    assert q4_censored["distress_target"] is None
    assert q4_censored["label_available_at"] is None

    censored_pos = build_distress_targets(
        delisted_periods,
        mode="REGULATORY_DISTRESS",
        as_of=date(2021, 10, 1),
        regulatory_events=multi_events,
    )
    q4_censored_pos = censored_pos.filter(
        (pl.col("fiscal_year") == 2020) & (pl.col("fiscal_quarter") == 4)
    ).row(0, named=True)
    assert q4_censored_pos["distress_target"] is None
    assert q4_censored_pos["label_available_at"] is None

    uncensored = build_distress_targets(
        early_filings,
        mode="REGULATORY_DISTRESS",
        as_of=date(2022, 1, 15),
        regulatory_events=empty_events,
    )
    q4_uncensored = uncensored.filter(
        (pl.col("fiscal_year") == 2020) & (pl.col("fiscal_quarter") == 4)
    ).row(0, named=True)
    assert q4_uncensored["distress_target"] == 0
    assert q4_uncensored["label_available_at"] == date(2021, 12, 31)

    # (d2) Pure exogenous Mode B decouples label provenance from future BCTC STATUTORY_LAG
    # and enforces symmetric label_available_at = a_t + 365d regardless of Mode A future filings.
    stat_lag_periods = _periods().with_columns(
        pl.when((pl.col("fiscal_year") == 2021) & (pl.col("fiscal_quarter") == 4))
        .then(pl.lit(date(2021, 10, 1)))
        .otherwise(pl.col("_period_available_at"))
        .alias("_period_available_at"),
        pl.when((pl.col("fiscal_year") == 2021) & (pl.col("fiscal_quarter") == 4))
        .then(pl.lit(False))
        .otherwise(pl.lit(True))
        .alias("_period_exact_filing"),
        pl.lit(True).alias("_exact_filing_basis"),
    )
    late_reg_events = pl.DataFrame(
        {
            "issuer_id": ["ABC"],
            "event_date": [date(2021, 11, 15)],
            "event_type": ["CONTROL"],
        }
    )
    late_reg_out = build_distress_targets(
        stat_lag_periods,
        mode="REGULATORY_DISTRESS",
        as_of=date(2022, 1, 1),
        regulatory_events=late_reg_events,
    )
    q4_late_reg = late_reg_out.filter(
        (pl.col("fiscal_year") == 2020) & (pl.col("fiscal_quarter") == 4)
    ).row(0, named=True)
    assert q4_late_reg["distress_target"] == 1
    assert q4_late_reg["label_available_at"] == date(2021, 12, 31)
    assert q4_late_reg["_label_exact_filing_basis"] is True
    # Because label_available_at = 2021-12-31 > validation_start = 2021-11-01, B-01 purges it
    # from train symmetrically (no 100% prevalence cliff before cutoff).
    split_strict_reg = purged_walk_forward_split(
        late_reg_out,
        validation_start=date(2021, 11, 1),
        test_start=date(2022, 1, 1),
        require_exact_filing=True,
    )
    assert (
        split_strict_reg["train"]
        .filter((pl.col("fiscal_year") == 2020) & (pl.col("fiscal_quarter") == 4))
        .height
        == 0
    )

    early_reg_events = pl.DataFrame(
        {
            "issuer_id": ["ABC"],
            "event_date": [date(2021, 8, 1)],
            "event_type": ["CONTROL"],
        }
    )
    early_reg_out = build_distress_targets(
        stat_lag_periods,
        mode="REGULATORY_DISTRESS",
        as_of=date(2022, 1, 1),
        regulatory_events=early_reg_events,
    )
    q4_early_reg = early_reg_out.filter(
        (pl.col("fiscal_year") == 2020) & (pl.col("fiscal_quarter") == 4)
    ).row(0, named=True)
    assert q4_early_reg["distress_target"] == 1
    assert q4_early_reg["label_available_at"] == date(2021, 12, 31)
    assert q4_early_reg["_label_exact_filing_basis"] is True

    # (e) Path-confinement and end-to-end AnalyticsHandler forwarding for ml.* options
    import json

    from finintel.storage.schemas import ML_SCORES_TABLE

    state = StateStore(data_root=tmp_path)
    state.initialize()
    handler = AnalyticsHandler(
        state,
        tmp_path,
        {
            "ml": {
                "enabled": True,
                "approved_target": True,
                "validation_start": "2021-12-01",
                "test_start": "2023-03-01",
                "target_mode": "REGULATORY_DISTRESS",
                "regulatory_events_path": "../outside.parquet",
            }
        },
    )
    for bad_path in (
        "../outside.parquet",
        str((tmp_path / "abs.parquet").resolve()),
        "/outside.parquet",
        r"\outside.parquet",
        "C:outside.parquet",
    ):
        with pytest.raises(ContractViolationError, match="escapes|relative"):
            handler._confined_ml_input_path(bad_path, "ml.regulatory_events_path")

    from tests.real_financial import AS_OF, SOURCE, real_ml_panel

    actual_ids = real_ml_panel()["issuer_id"].unique().to_list()
    curated = tmp_path / "curated"
    curated.mkdir()
    actual_facts = (
        pl.scan_parquet(
            SOURCE / "curated/financial_facts/ml03b_full/financial_facts.parquet"
        )
        .filter(pl.col("issuer_id").is_in(actual_ids) & (pl.col("fiscal_year") >= 2010))
        .collect()
    )
    actual_issuers = pl.read_parquet(SOURCE / "curated/issuers.parquet").filter(
        pl.col("issuer_id").is_in(actual_ids)
    )
    actual_events = pl.read_parquet(
        SOURCE / "regulatory_ledger/regulatory_events.parquet"
    ).filter(pl.col("issuer_id").is_in(actual_ids))
    assert (
        actual_facts.height > 0
        and actual_issuers.height > 0
        and actual_events.height > 0
    )
    actual_facts.write_parquet(curated / "financial_facts.parquet")
    actual_issuers.write_parquet(curated / "issuers.parquet")
    actual_events.write_parquet(curated / "regulatory_events.parquet")

    req = RunRequest(source="file")
    state.start_run("run_mode_b_e2e", "CLI_MANUAL", req.log_arguments(), None)
    AnalyticsHandler(
        state,
        tmp_path,
        {
            "as_of": AS_OF.isoformat(),
            "ml": {
                "enabled": True,
                "approved_target": True,
                "validation_start": None,
                "test_start": "2025-01-01",
                "scored_taxonomies": ["VAS_TT200_2014", "VAS_TT99_2025"],
                "feature_set": "sector_adjusted",
                "target_mode": "REGULATORY_DISTRESS",
                "regulatory_events_path": "curated/regulatory_events.parquet",
            },
        },
    )(StepContext("run_mode_b_e2e", Stage.ANALYTICS, req, (), None))

    batch = curated / "analytics/run_mode_b_e2e"
    assert (batch / ML_SCORES_TABLE).is_file()
    manifest = json.loads((batch / "_ml_run_manifest.json").read_text(encoding="utf-8"))
    report = json.loads(
        (batch / "model_evaluation_report.json").read_text(encoding="utf-8")
    )
    assert manifest["target_mode"] == "REGULATORY_DISTRESS"
    assert manifest["feature_set"] == "sector_adjusted"
    assert manifest["scored_taxonomies"] == ["VAS_TT200_2014", "VAS_TT99_2025"]
    assert report["target_mode"] == "REGULATORY_DISTRESS"
    assert manifest["split_counts"]["train"]["positive_labels"] > 0
    assert manifest["split_counts"]["test"]["positive_labels"] > 0


def test_treeshap_waterfall_other_features_delta_and_vietnamese_display_names() -> None:
    import json

    from finintel.ml.supervised.explain import explain_distress
    from finintel.ml.supervised.train import (
        SECTOR_ADJUSTED_FEATURES,
        score_distress_model,
        train_distress_model,
    )

    from finintel.ml.supervised.temporal_split import attach_pit_sector_z_features
    from tests.real_financial import real_ml_panel

    panel = attach_pit_sector_z_features(real_ml_panel()).filter(
        (pl.col("taxonomy_version") == "VAS_TT200_2014")
        & pl.col("distress_target").is_not_null()
    )
    train_df = panel.filter(pl.col("label_available_at") <= date(2025, 1, 1))
    eval_df = panel.filter(pl.col("period_end_date") >= date(2025, 1, 1)).head(15)
    assert eval_df.height == 15
    trained = train_distress_model(train_df, features=SECTOR_ADJUSTED_FEATURES)
    explained = explain_distress(trained, eval_df)
    scored = score_distress_model(trained, eval_df)

    for idx, payload_str in enumerate(explained["shap_top_drivers_json"].to_list()):
        payload = json.loads(payload_str)
        assert "other_features_delta" in payload
        inc = payload["top_risk_increasing"]
        dec = payload["top_risk_decreasing"]
        total = (
            payload["base_value"]
            + sum(d["shap_delta"] for d in inc)
            + sum(d["shap_delta"] for d in dec)
            + payload["other_features_delta"]
        )
        assert total == pytest.approx(scored["distress_risk_score"][idx], abs=1e-6)
        assert total == pytest.approx(payload["prediction_score"], abs=1e-6)
        for driver in inc + dec:
            assert driver["feature"] in SECTOR_ADJUSTED_FEATURES
            assert (
                isinstance(driver["display_name_vn"], str) and driver["display_name_vn"]
            )
            if driver["feature"].startswith("sector_z_"):
                assert driver["peer_median"] == pytest.approx(0.0)
                assert (
                    "chuẩn hóa toàn thị trường (Z-Score)" in driver["display_name_vn"]
                )
                assert "chuẩn hóa ngành" not in driver["display_name_vn"]

    explained_icb = explain_distress(
        trained, eval_df, peer_standardization_mode="PIT_ICB"
    )
    sector_z_icb_names = [
        drv["display_name_vn"]
        for payload_str in explained_icb["shap_top_drivers_json"].to_list()
        for drv in (
            json.loads(payload_str)["top_risk_increasing"]
            + json.loads(payload_str)["top_risk_decreasing"]
        )
        if drv["feature"].startswith("sector_z_")
    ]
    assert sector_z_icb_names
    assert all("chuẩn hóa ngành (Z-Score)" in name for name in sector_z_icb_names)


def test_ml04_gate_ml2_symmetric_censoring_continuous_state_first_onset_and_zero_ttm_overlap() -> (
    None
):
    """Prove GATE-ML-2 (B-01 + H-05 + Mode A 0% TTM overlap + Mode B auto-activation)."""
    quarter_ends = {1: (3, 31), 2: (6, 30), 3: (9, 30), 4: (12, 31)}
    rows = []
    for issuer in ("HBC_SIM", "HNG_SIM", "HEALTHY_GAP"):
        for year in range(2020, 2026):
            for quarter in range(1, 5):
                # HEALTHY_GAP is missing future quarters in 2024 and has null roa in 2023-Q2
                if issuer == "HEALTHY_GAP" and year == 2024:
                    continue
                month, day = quarter_ends[quarter]
                p_end = date(year, month, day)
                avail = date(
                    year + (1 if month == 12 else 0),
                    1 if month == 12 else month + 1,
                    25,
                )
                rows.append(
                    {
                        "issuer_id": issuer,
                        "statement_scope": "CONSOLIDATED",
                        "period_type": "QUARTER",
                        "fiscal_year": year,
                        "fiscal_quarter": quarter,
                        "period_end_date": p_end,
                        "accounting_regime": "CORPORATE",
                        "BS_TOTAL_EQUITY": 500.0,
                        "parent_equity": 500.0,
                        "interest_coverage": 0.2 if issuer == "HBC_SIM" else 4.0,
                        "CF_OPERATING_CASH_FLOW": -10.0
                        if issuer == "HBC_SIM"
                        else 50.0,
                        "current_ratio": 0.7 if issuer == "HBC_SIM" else 2.0,
                        "roa": None
                        if (issuer == "HEALTHY_GAP" and year == 2023 and quarter == 2)
                        else (-0.15 if issuer == "HBC_SIM" else 0.08),
                        "_period_available_at": avail,
                    }
                )
    panel = pl.DataFrame(rows)

    # HBC_SIM: CONTROL starts 2022-04-10 (FIRST_ENTRY), persists > 2 years until FORCED_DELISTING
    # on 2024-07-26 (ESCALATION, resolution_date=None).
    # HNG_SIM: CONTROL 2021-04-10..2022-04-10 (resolved), then relapse FIRST_ENTRY on 2024-04-10.
    events = pl.DataFrame(
        {
            "issuer_id": ["HBC_SIM", "HBC_SIM", "HNG_SIM", "HNG_SIM"],
            "event_date": [
                date(2022, 4, 10),
                date(2024, 7, 26),
                date(2021, 4, 10),
                date(2024, 4, 10),
            ],
            "effective_from": [
                date(2022, 4, 10),
                date(2024, 7, 26),
                date(2021, 4, 10),
                date(2024, 4, 10),
            ],
            "resolution_date": [
                date(2024, 7, 26),
                None,
                date(2022, 4, 10),
                None,
            ],
            "event_type": [
                "CONTROL",
                "FORCED_DELISTING",
                "CONTROL",
                "CONTROL",
            ],
            "event_stage": [
                "FIRST_ENTRY",
                "ESCALATION",
                "FIRST_ENTRY",
                "FIRST_ENTRY",
            ],
        }
    )

    # 1. Auto-activation of Mode B as Primary Target when regulatory_events is supplied (mode omitted)
    out = build_distress_targets(
        panel, as_of=date(2025, 12, 31), regulatory_events=events
    )

    # 2. H-05 Continuous distress state: HBC_SIM stays already_distressed_at_t == True in Year 2 & Year 3
    # (2023-Q2..2025-Q1), even > 365d after initial 2022-04-10 CONTROL, and NEVER triggers false onset for ESCALATION.
    hbc_2021_q4 = out.filter(
        (pl.col("issuer_id") == "HBC_SIM")
        & (pl.col("fiscal_year") == 2021)
        & (pl.col("fiscal_quarter") == 4)
    ).row(0, named=True)
    # Even though HBC_SIM has weak financial ratios at 2021-Q4, pure Mode B keeps it eligible for onset!
    assert hbc_2021_q4["already_distressed_at_t"] is False
    assert hbc_2021_q4["distress_target"] == 1
    assert hbc_2021_q4["label_available_at"] == date(2023, 1, 25)

    hbc_year2 = out.filter(
        (pl.col("issuer_id") == "HBC_SIM")
        & (pl.col("fiscal_year") == 2023)
        & (pl.col("fiscal_quarter") == 3)
    ).row(0, named=True)
    # 2023-Q3 available 2023-10-25 is > 365d after 2022-04-10, yet inside [2022-04-10, 2024-07-26)
    assert hbc_year2["already_distressed_at_t"] is True
    # FORCED_DELISTING on 2024-07-26 is ESCALATION, NOT FIRST_ENTRY -> distress_target == 0
    assert hbc_year2["distress_target"] == 0

    hbc_after_delist = out.filter(
        (pl.col("issuer_id") == "HBC_SIM")
        & (pl.col("fiscal_year") == 2024)
        & (pl.col("fiscal_quarter") == 3)
    ).row(0, named=True)
    # resolution_date is None on FORCED_DELISTING -> stays continuously distressed forever
    assert hbc_after_delist["already_distressed_at_t"] is True

    # 3. H-05 Recovery & Relapse: HNG_SIM exits distress on resolution_date=2022-04-10,
    # becomes eligible again in 2022-Q2..2023-Q4, and predicts the 2024-04-10 relapse FIRST_ENTRY.
    hng_active = out.filter(
        (pl.col("issuer_id") == "HNG_SIM")
        & (pl.col("fiscal_year") == 2021)
        & (pl.col("fiscal_quarter") == 4)
    ).row(0, named=True)
    assert hng_active["already_distressed_at_t"] is True

    hng_recovered = out.filter(
        (pl.col("issuer_id") == "HNG_SIM")
        & (pl.col("fiscal_year") == 2022)
        & (pl.col("fiscal_quarter") == 2)
    ).row(0, named=True)
    assert hng_recovered["already_distressed_at_t"] is False
    assert hng_recovered["distress_target"] == 0

    hng_relapse_lead = out.filter(
        (pl.col("issuer_id") == "HNG_SIM")
        & (pl.col("fiscal_year") == 2023)
        & (pl.col("fiscal_quarter") == 4)
    ).row(0, named=True)
    assert hng_relapse_lead["already_distressed_at_t"] is False
    assert hng_relapse_lead["distress_target"] == 1

    # 4. H-05 Decoupled pure exogenous negative_verified: HEALTHY_GAP is missing all of 2024
    # and has null roa in 2023-Q2, yet still gets verified y=0 when a_t + 365d <= as_of.
    healthy_2023_q3 = out.filter(
        (pl.col("issuer_id") == "HEALTHY_GAP")
        & (pl.col("fiscal_year") == 2023)
        & (pl.col("fiscal_quarter") == 3)
    ).row(0, named=True)
    assert healthy_2023_q3["distress_target"] == 0
    assert healthy_2023_q3["label_available_at"] == date(2024, 10, 24)

    # 5. B-01 Symmetric Horizon Completeness at historical cutoff as_of = 2022-07-01:
    # At 2021-Q4 (a_t = 2022-01-25), a_t + 365d = 2023-01-25 > 2022-07-01.
    # Even though HBC_SIM already entered CONTROL on 2022-04-10 (<= 2022-07-01),
    # BOTH HBC_SIM (y=1 candidate) and HEALTHY_GAP (y=0 candidate) MUST be censored to None!
    pit_2022 = build_distress_targets(
        panel, as_of=date(2022, 7, 1), regulatory_events=events
    )
    for iss in ("HBC_SIM", "HEALTHY_GAP"):
        r = pit_2022.filter(
            (pl.col("issuer_id") == iss)
            & (pl.col("fiscal_year") == 2021)
            & (pl.col("fiscal_quarter") == 4)
        ).row(0, named=True)
        assert r["distress_target"] is None
        assert r["label_available_at"] is None

    # 6. PIT masking of future resolution_date: at as_of = 2022-03-01 (before HNG resolution 2022-04-10),
    # HNG_SIM has no known resolution_date yet.
    pit_before_res = build_distress_targets(
        panel, as_of=date(2022, 3, 1), regulatory_events=events
    )
    hng_2021_q4_pit = pit_before_res.filter(
        (pl.col("issuer_id") == "HNG_SIM")
        & (pl.col("fiscal_year") == 2021)
        & (pl.col("fiscal_quarter") == 4)
    ).row(0, named=True)
    assert hng_2021_q4_pit["already_distressed_at_t"] is True

    # 7. Mode A 0% TTM overlap for liquidity distress:
    # Liquidity bad ONLY at t+1..t+3 (2021-Q1..Q3), healthy at t+4 (2021-Q4) -> 2020-Q4 MUST be y=0!
    liq_overlap = _periods().with_columns(
        pl.lit(100.0).alias("BS_TOTAL_EQUITY"),
        pl.when(
            (pl.col("fiscal_year") == 2021) & pl.col("fiscal_quarter").is_in([1, 2, 3])
        )
        .then(pl.lit(0.4))
        .otherwise(pl.lit(3.0))
        .alias("interest_coverage"),
        pl.when(
            (pl.col("fiscal_year") == 2021) & pl.col("fiscal_quarter").is_in([1, 2, 3])
        )
        .then(pl.lit(-10.0))
        .otherwise(pl.lit(15.0))
        .alias("CF_OPERATING_CASH_FLOW"),
        pl.when(
            (pl.col("fiscal_year") == 2021) & pl.col("fiscal_quarter").is_in([1, 2, 3])
        )
        .then(pl.lit(0.6))
        .otherwise(pl.lit(2.0))
        .alias("current_ratio"),
    )
    mode_a_out = build_distress_targets(liq_overlap, mode="FUNDAMENTAL_DISTRESS")
    assert (
        mode_a_out.filter(
            (pl.col("fiscal_year") == 2020) & (pl.col("fiscal_quarter") == 4)
        )["distress_target"].item()
        == 0
    )
    # At 2020-Q3, t+4 is 2021-Q3 (0% TTM overlap with 2020-Q3) -> MUST be y=1!
    assert (
        mode_a_out.filter(
            (pl.col("fiscal_year") == 2020) & (pl.col("fiscal_quarter") == 3)
        )["distress_target"].item()
        == 1
    )

    # 8. Contract validation rejects inverted resolution_date < effective_from and invalid event_stage
    bad_stage = events.with_columns(pl.lit("INVALID_STAGE").alias("event_stage"))
    with pytest.raises(ContractViolationError, match="event_stage"):
        build_distress_targets(
            panel, regulatory_events=bad_stage, as_of=date(2026, 12, 1)
        )
    bad_interval = events.with_columns(
        pl.lit(date(2019, 1, 1)).alias("resolution_date")
    )
    with pytest.raises(ContractViolationError, match="resolution_date"):
        build_distress_targets(
            panel, regulatory_events=bad_interval, as_of=date(2026, 12, 1)
        )

    # 9. Retroactive effective_from < event_date MUST NOT leak before event_date announcement,
    #    and boundary a_t == resolution_date is resolved while a_t == event_date is active.
    retro_panel = pl.DataFrame(
        {
            "issuer_id": ["RETRO"] * 4,
            "statement_scope": ["CONSOLIDATED"] * 4,
            "period_type": ["QUARTER"] * 4,
            "fiscal_year": [2022, 2022, 2022, 2022],
            "fiscal_quarter": [1, 2, 3, 4],
            "period_end_date": [
                date(2022, 3, 31),
                date(2022, 6, 30),
                date(2022, 9, 30),
                date(2022, 12, 31),
            ],
            "accounting_regime": ["CORPORATE"] * 4,
            "BS_TOTAL_EQUITY": [100.0] * 4,
            "parent_equity": [100.0] * 4,
            "interest_coverage": [5.0] * 4,
            "CF_OPERATING_CASH_FLOW": [10.0] * 4,
            "current_ratio": [2.0] * 4,
            "roa": [0.05] * 4,
            "_period_available_at": [
                date(
                    2022, 7, 30
                ),  # effective_from < a_t < event_date -> MUST be eligible y=1
                date(2022, 9, 15),  # a_t == event_date -> active, not future
                date(2022, 12, 1),  # a_t == resolution_date -> resolved
                date(2023, 1, 30),  # post-resolution
            ],
        }
    )
    retro_events = pl.DataFrame(
        {
            "issuer_id": ["RETRO"],
            "event_date": [date(2022, 9, 15)],
            "effective_from": [date(2022, 6, 1)],
            "resolution_date": [date(2022, 12, 1)],
            "event_type": ["CONTROL"],
            "event_stage": ["FIRST_ENTRY"],
        },
        schema={
            "issuer_id": pl.String,
            "event_date": pl.Date,
            "effective_from": pl.Date,
            "resolution_date": pl.Date,
            "event_type": pl.String,
            "event_stage": pl.String,
        },
    )
    retro_out = build_distress_targets(
        retro_panel, as_of=date(2024, 6, 1), regulatory_events=retro_events
    )
    retro_by_q = {int(r["fiscal_quarter"]): r for r in retro_out.to_dicts()}
    assert retro_by_q[1]["already_distressed_at_t"] is False
    assert retro_by_q[1]["distress_target"] == 1
    assert retro_by_q[2]["already_distressed_at_t"] is True
    assert retro_by_q[2]["distress_target"] == 0
    assert retro_by_q[3]["already_distressed_at_t"] is False
    assert retro_by_q[3]["distress_target"] == 0


def test_ml06_two_way_purged_oof_fair_three_model_calibration_bss_unseen_bootstrap_and_psi() -> (
    None
):
    """Prove ML-06 (B-02, H-07, M-05, GATE-ML-3..5) on 2-way Train_OOF -> Test."""

    from finintel.ml.supervised.temporal_split import purged_two_way_split
    from finintel.ml.supervised.train import (
        BASE_FEATURES,
        LOGIT_CLIP_RANGE,
        PLATT_MAX_SLOPE,
        PLATT_MIN_SLOPE,
        XGB_EQUILIBRIUM_BASE_SCORE,
        MarginPlattCalibrator,
        _compute_xgb_base_score,
        _compute_xgb_regularization,
        build_evaluation_report,
        cluster_bootstrap_metrics,
        compute_taxonomy_drift_psi,
        evaluate_distress_models,
        filter_true_unseen_issuers,
        train_distress_model,
    )

    # 1. Anti-overfitting & fold-invariant equilibrium prior: single positive leaf forbidden
    #    and imbalanced distress folds share an identical weighted-equilibrium base_score.
    for pos, neg in ((4, 36), (14, 1455), (50, 2500), (160, 7000)):
        spw, mcw = _compute_xgb_regularization(pos, neg)
        assert 0.25 * spw < mcw
        assert _compute_xgb_base_score(pos, neg, spw) == pytest.approx(
            XGB_EQUILIBRIUM_BASE_SCORE
        )

    # 2. Unpenalized MarginPlattCalibrator (H-07): preserves risk spread on ~2% prevalence
    #    and clamps weak positive slope to PLATT_MIN_SLOPE = 0.15
    rng = np.random.default_rng(77)
    n_imbal = 2000
    margins_imbal = rng.normal(0.0, 1.0, size=n_imbal)
    true_p = 1.0 / (1.0 + np.exp(-(1.8 * margins_imbal - 4.5)))
    y_imbal = (rng.uniform(0.0, 1.0, size=n_imbal) < true_p).astype(np.int8)
    cal_unpen = MarginPlattCalibrator(None).fit_margins(margins_imbal, y_imbal)
    assert PLATT_MIN_SLOPE <= cal_unpen.slope <= PLATT_MAX_SLOPE
    p_pred = cal_unpen.predict_margin_proba(margins_imbal)[:, 1]
    assert float(np.max(p_pred) - np.min(p_pred)) > 0.15
    assert float(np.mean(p_pred)) == pytest.approx(float(np.mean(y_imbal)), abs=0.01)

    weak_margins = np.linspace(-100.0, 100.0, 400)
    y_weak = np.array([0] * 190 + [1] * 10 + [0] * 185 + [1] * 15, dtype=np.int8)
    cal_weak = MarginPlattCalibrator(None).fit_margins(weak_margins, y_weak)
    assert cal_weak.slope == pytest.approx(PLATT_MIN_SLOPE)

    # 3. 2-way Purged Split + inner PURGED_TEMPORAL_OOF + Fair 3-model Platt calibration + BSS
    from tests.real_financial import SOURCE, real_ml_panel

    panel = real_ml_panel().filter(
        (pl.col("taxonomy_version") == "VAS_TT200_2014")
        & pl.col("distress_target").is_not_null()
    )
    two_way = purged_two_way_split(
        panel,
        test_start=date(2025, 1, 1),
        test_end=date(2026, 1, 1),
        require_exact_filing=True,
    )
    assert two_way["train"]["label_available_at"].max() <= date(2025, 1, 1)  # type: ignore[operator]
    assert two_way["test"]["period_end_date"].min() >= date(2025, 1, 1)  # type: ignore[operator]

    trained = train_distress_model(
        two_way["train"],
        validation=None,
        features=BASE_FEATURES,
        min_unique_positive_issuers=2,
    )
    assert trained.oof_strategy == "PURGED_TEMPORAL_OOF"
    assert trained.logit_preprocessor is not None
    assert trained.logit_preprocessor.clip_range == LOGIT_CLIP_RANGE
    assert trained.calibrated_altman is not None
    assert trained.calibrated_logit is not None
    assert PLATT_MIN_SLOPE <= trained.platt_slope <= PLATT_MAX_SLOPE
    assert PLATT_MIN_SLOPE <= trained.altman_platt_slope <= PLATT_MAX_SLOPE
    assert PLATT_MIN_SLOPE <= trained.logit_platt_slope <= PLATT_MAX_SLOPE
    assert 15 <= trained.best_n_estimators <= 300
    assert 0.25 * trained.scale_pos_weight < trained.min_child_weight
    y_tr_arr = (
        two_way["train"]
        .filter(~pl.col("already_distressed_at_t"))["distress_target"]
        .to_numpy()
    )
    assert trained.classifier.get_params()["base_score"] == pytest.approx(
        _compute_xgb_base_score(
            int((y_tr_arr == 1).sum()),
            int((y_tr_arr == 0).sum()),
            trained.scale_pos_weight,
        )
    )

    # Verify BSS strictly uses train_prevalence, NOT y_test.mean()
    test_eval = evaluate_distress_models(trained, two_way["test"])
    assert test_eval["reference_train_prevalence"] == pytest.approx(
        trained.train_prevalence
    )
    assert test_eval["unique_positive_issuers"] > 0
    for model_name in ("Baseline_1_AltmanZ", "Baseline_2_Logit", "XGBoost"):
        m_dict = test_eval["models"][model_name]
        assert m_dict["brier_skill_score"] is not None
        assert m_dict["recall_at_top_5_percent"] is not None
        assert m_dict["recall_at_top_10_percent"] is not None

    # Exact numerical BSS verification against train_prevalence when test prevalence differs
    from finintel.ml.supervised.train import _metrics

    y_custom = np.array([0, 0, 0, 0, 1, 1, 1, 1], dtype=np.int8)  # test mean = 0.50
    s_custom = np.array([0.05, 0.10, 0.15, 0.20, 0.60, 0.70, 0.80, 0.90])
    train_prev_ref = 0.05
    m_custom = _metrics(y_custom, s_custom, reference_prevalence=train_prev_ref)
    expected_brier = float(np.mean((y_custom - s_custom) ** 2))
    expected_clim = float(np.mean((y_custom - train_prev_ref) ** 2))
    assert m_custom["brier_skill_score"] == pytest.approx(
        1.0 - expected_brier / expected_clim
    )
    # Row-wise PIT climatology vector (each pooled OOS year uses its own prior train_prevalence)
    ref_vec = np.array([0.01, 0.01, 0.01, 0.01, 0.05, 0.05, 0.05, 0.05])
    m_vec = _metrics(y_custom, s_custom, reference_prevalence=ref_vec)
    expected_clim_vec = float(np.mean((y_custom - ref_vec) ** 2))
    assert m_vec["brier_skill_score"] == pytest.approx(
        1.0 - expected_brier / expected_clim_vec
    )
    boot_vec = cluster_bootstrap_metrics(
        y_custom,
        s_custom,
        np.array(["I0", "I1", "I2", "I3", "I4", "I5", "I6", "I7"]),
        reference_prevalence=ref_vec,
        n_bootstrap=40,
        seed=42,
    )
    assert boot_vec["point"]["brier_skill_score"] == pytest.approx(
        1.0 - expected_brier / expected_clim_vec
    )

    report = build_evaluation_report(
        trained, train=two_way["train"], validation=None, test=two_way["test"]
    )
    assert report["validation"]["evaluation_role"] == "INNER_PURGED_OOF_CALIBRATION"
    assert "in_sample_models" in report["train_summary"]

    # 4. True Unseen Issuers removes BOTH y=0 and y=1 of prior-event issuers
    prior_reg = pl.read_parquet(SOURCE / "regulatory_ledger/regulatory_events.parquet")
    unseen = filter_true_unseen_issuers(
        two_way["test"], test_start=date(2025, 1, 1), regulatory_events=prior_reg
    )
    prior_ids = set(
        prior_reg.filter(pl.col("event_date") < date(2025, 1, 1))["issuer_id"].to_list()
    )
    assert (
        set(unseen["issuer_id"].to_list())
        == set(two_way["test"]["issuer_id"].to_list()) - prior_ids
    )

    # 5. Cluster Bootstrap 95% CI (clustered by issuer_id)
    boot = cluster_bootstrap_metrics(
        two_way["test"]["distress_target"].to_numpy().astype(np.int8),
        trained.calibrated.predict_proba(
            trained.preprocessor.transform(two_way["test"])
        )[:, 1],
        two_way["test"]["issuer_id"].to_numpy(),
        reference_prevalence=trained.train_prevalence,
        n_bootstrap=100,
        seed=42,
    )
    assert boot["n_bootstrap_valid"] > 0
    assert boot["ci95"]["roc_auc"] is not None
    lo, hi = boot["ci95"]["roc_auc"]
    assert 0.0 <= lo <= hi <= 1.0

    # 6. Taxonomy Drift PSI (M-05): ~0 on identical slice, > 0.25 on shifted slice
    same_psi = compute_taxonomy_drift_psi(
        two_way["test"], two_way["test"], features=BASE_FEATURES, result=trained
    )
    assert same_psi["max_feature_psi"] == pytest.approx(0.0, abs=1e-6)
    shifted_test = two_way["test"].with_columns((pl.col("roa") + 0.50).alias("roa"))
    shift_psi = compute_taxonomy_drift_psi(
        two_way["test"], shifted_test, features=BASE_FEATURES, result=trained
    )
    assert "roa" in shift_psi["features_psi_gt_0_25"]
    assert shift_psi["score_drift"]["score_psi"] is not None
    assert "ref_r4_r5_share" in shift_psi["score_drift"]
    assert "tgt_r4_r5_share" in shift_psi["score_drift"]

    # 7. Regression guard: when earliest temporal inner block has an all-null feature
    #    missing early YoY evidence must never enable shuffled/grouped OOF:
    #    (a) when later inner blocks retain valid purged history (fiscal_year <= 2020 nulled),
    #        Ruling R16 keeps strictly PURGED_TEMPORAL_OOF with zero lookahead;
    #    (b) when no inner training block has observed YoY evidence (fiscal_year <= 2022 nulled),
    #        training fails closed with InsufficientModelData (never shuffled/grouped CV).
    early_null_train = two_way["train"].with_columns(
        pl.when(pl.col("fiscal_year") <= 2020)
        .then(pl.lit(None, dtype=pl.Float64))
        .otherwise(pl.col("revenue_growth_yoy"))
        .alias("revenue_growth_yoy")
    )
    trained_early_null = train_distress_model(
        early_null_train,
        validation=None,
        features=BASE_FEATURES,
        min_unique_positive_issuers=2,
    )
    assert trained_early_null.oof_strategy == "PURGED_TEMPORAL_OOF"
    stop_avail = trained_early_null.temporal_validation_windows[
        "early_stopping_labels_available_at"
    ]
    cal_dates = trained_early_null.temporal_validation_windows["calibration"]
    assert isinstance(stop_avail, list) and isinstance(cal_dates, list)
    assert stop_avail and cal_dates and max(stop_avail) <= min(cal_dates)

    no_inner_tr_yoy_train = two_way["train"].with_columns(
        pl.when(pl.col("fiscal_year") <= 2022)
        .then(pl.lit(None, dtype=pl.Float64))
        .otherwise(pl.col("revenue_growth_yoy"))
        .alias("revenue_growth_yoy")
    )
    from finintel.ml.unsupervised import InsufficientModelData

    with pytest.raises(
        InsufficientModelData, match="No temporal early-stopping window"
    ):
        train_distress_model(
            no_inner_tr_yoy_train,
            validation=None,
            features=BASE_FEATURES,
            min_unique_positive_issuers=2,
        )


def test_cluster_bootstrap_metrics_supports_per_observation_f2_threshold_vector_and_emits_ci() -> (
    None
):
    """T0.3 (B-03): per-observation f2 thresholds + ci95["f2_score"].

    Two groups with different frozen OOF thresholds (year 1: 0.05, year 2: 0.20);
    every score lies in [0.06, 0.35] (< 0.50), mirroring real FinIntel XGBoost
    (max_p = 0.4228) where the 0.5 default yields pooled F2 = 0.0.
    """
    import importlib

    fbeta_score = importlib.import_module("sklearn.metrics").fbeta_score

    from finintel.ml.supervised.train import _metrics, cluster_bootstrap_metrics

    rng = np.random.default_rng(7)
    n_per_group = 40
    score = np.concatenate(
        [rng.uniform(0.06, 0.35, size=n_per_group) for _ in range(2)]
    )
    y = np.array([0, 1] * n_per_group, dtype=np.int8)  # 40 pos / 40 neg, balanced
    thr_vec = np.concatenate([np.full(n_per_group, 0.05), np.full(n_per_group, 0.20)])
    issuers = np.array([f"I{i // 4}" for i in range(2 * n_per_group)])  # 20 clusters

    result = cluster_bootstrap_metrics(
        y, score, issuers, f2_threshold=thr_vec, n_bootstrap=200, seed=42
    )
    expected_f2 = float(fbeta_score(y, score >= thr_vec, beta=2, zero_division=0))
    assert expected_f2 > 0.0  # fixture guard: must actually discriminate
    assert result["point"]["f2_score"] == pytest.approx(expected_f2)
    assert result["point"]["f2_score"] > 0.0
    ci = result["ci95"]["f2_score"]
    assert ci is not None
    lo, hi = ci
    assert np.isfinite(lo) and np.isfinite(hi)
    assert 0.0 <= lo <= hi <= 1.0
    # Value pin (F1, debate): the bounds above pass for the MISALIGNED CI too
    # ([0.5707, 0.7759] when the bootstrap loop passes the full unsliced
    # threshold vector), so only the exact value discriminates the slicing
    # fix at train.py:1676 (thr_b = thr_fin[idx]). Deterministic under the
    # test's fixed seed=42, n_bootstrap=200; tolerance 1e-3 still separates
    # the aligned 0.8155 from the misaligned 0.7759 (gap 0.04).
    assert ci == pytest.approx([0.5714, 0.8155], abs=1e-3)
    assert result["n_bootstrap_valid"] > 0

    # NaN scores: the threshold vector stays aligned to the ORIGINAL rows
    # (thr_vec[finite]), not to the post-mask rows.
    score_nan = score.copy()
    score_nan[0] = np.nan
    score_nan[50] = np.nan
    finite = np.isfinite(score_nan)
    result_nan = cluster_bootstrap_metrics(
        y, score_nan, issuers, f2_threshold=thr_vec, n_bootstrap=200, seed=42
    )
    expected_nan = float(
        fbeta_score(
            y[finite], score_nan[finite] >= thr_vec[finite], beta=2, zero_division=0
        )
    )
    assert result_nan["point"]["f2_score"] == pytest.approx(expected_nan)
    # Same alignment contract at the _metrics level.
    assert _metrics(y, score, f2_threshold=thr_vec)["f2_score"] == pytest.approx(
        expected_f2
    )
    assert _metrics(y, score_nan, f2_threshold=thr_vec)["f2_score"] == pytest.approx(
        expected_nan
    )


def test_cluster_bootstrap_metrics_rejects_mismatched_f2_threshold_length() -> None:
    """T0.3 (B-03): a threshold vector whose length does not match y is a contract violation."""
    from finintel.ml.supervised.train import _metrics, cluster_bootstrap_metrics

    y = np.array([0, 0, 1, 1, 0, 1, 0, 1], dtype=np.int8)
    score = np.array([0.10, 0.20, 0.30, 0.15, 0.25, 0.35, 0.12, 0.28])
    issuers = np.array(["I0", "I1", "I2", "I3", "I4", "I5", "I6", "I7"])
    bad_thr = np.full(7, 0.10)  # one short of len(y) == 8
    with pytest.raises(ContractViolationError, match="f2_threshold"):
        cluster_bootstrap_metrics(
            y, score, issuers, f2_threshold=bad_thr, n_bootstrap=10, seed=42
        )
    with pytest.raises(ContractViolationError, match="f2_threshold"):
        _metrics(y, score, f2_threshold=bad_thr)
    # A scalar threshold still works (backward compatibility).
    ok = cluster_bootstrap_metrics(
        y, score, issuers, f2_threshold=0.10, n_bootstrap=10, seed=42
    )
    assert ok["point"]["f2_score"] is not None


def test_ml07a_credit_risk_triad_ttc_tiers_pit_percentile_lift_and_reliability() -> (
    None
):
    """Prove ML-07a (H-07 / ADR-ML-04): TTC R1..R5 decoupled from PIT quarter percentile + lift."""

    from finintel.ml.supervised.train import (
        RISK_TIER_LABELS,
        assign_risk_tiers,
        compute_cross_sectional_risk_percentile,
        compute_ttc_risk_tier_cutoffs,
        evaluate_risk_tier_reliability,
        score_distress_model,
    )

    # 1. TTC cutoffs are strictly increasing and assign R1..R5 without embedding "[Top 5%]"
    oof_p = np.linspace(0.002, 0.35, 200)
    cutoffs = compute_ttc_risk_tier_cutoffs(oof_p, base_rate=0.025)
    assert cutoffs[0] < cutoffs[1] < cutoffs[2] < cutoffs[3]
    tiers_check = assign_risk_tiers(
        np.array([0.001, cutoffs[0], cutoffs[1], cutoffs[2], cutoffs[3], np.nan]),
        cutoffs,
    )
    assert tiers_check == ["R1", "R2", "R3", "R4", "R5", None]
    assert all("Top" not in label for label in RISK_TIER_LABELS)

    # 2. Prove TTC vs PIT decoupling:
    #    In a crisis quarter where ALL companies have high PD >= cutoffs[3],
    #    ALL companies receive TTC risk_tier == "R5", while PIT risk_market_percentile still spans (0, 100]!
    crisis_df = pl.DataFrame(
        {
            "issuer_id": ["A", "B", "C", "D"],
            "statement_scope": ["CONSOLIDATED"] * 4,
            "period_type": ["QUARTER"] * 4,
            "period_end_date": [date(2023, 6, 30)] * 4,
            "calibrated_distress_prob": [0.40, 0.50, 0.60, 0.80],
        }
    )
    crisis_tiers = assign_risk_tiers(
        crisis_df["calibrated_distress_prob"].to_numpy(), cutoffs
    )
    assert crisis_tiers == ["R5", "R5", "R5", "R5"]
    crisis_ranked = compute_cross_sectional_risk_percentile(crisis_df)
    assert crisis_ranked["risk_market_percentile"].to_list() == pytest.approx(
        [25.0, 50.0, 75.0, 100.0]
    )

    # 3. End-to-end score_distress_model emits all 4 additive fields + exact lift = pd / base_rate
    from tests.real_financial import real_ml_panel
    from tests.unit.test_ml_phase3_contracts import _real_training

    df_all = real_ml_panel().filter(
        (pl.col("taxonomy_version") == "VAS_TT200_2014")
        & (pl.col("period_end_date") >= date(2025, 1, 1))
        & pl.col("distress_target").is_not_null()
    )
    trained = _real_training()
    scored = score_distress_model(trained, df_all)
    assert {
        "risk_tier",
        "risk_market_percentile",
        "market_base_rate",
        "relative_risk_lift",
    } <= set(scored.columns)
    assert set(scored["risk_tier"].drop_nulls().unique().to_list()) <= set(
        RISK_TIER_LABELS
    )
    pcts = scored["risk_market_percentile"].to_numpy()
    assert np.all((pcts > 0.0) & (pcts <= 100.0))
    base_rates = scored["market_base_rate"].to_numpy()
    probs = scored["calibrated_distress_prob"].to_numpy()
    lifts = scored["relative_risk_lift"].to_numpy()
    assert np.allclose(base_rates, trained.train_prevalence, rtol=1e-9)
    assert np.allclose(lifts, probs / trained.train_prevalence, rtol=1e-9)

    rel = evaluate_risk_tier_reliability(
        trained.oof_targets,
        trained.oof_calibrated_probs,
        trained.risk_tier_cutoffs,
    )
    assert len(rel["tiers"]) == 5
    assert all(int(row["count"]) > 0 for row in rel["tiers"])
    mean_pds = [float(row["mean_predicted_pd"]) for row in rel["tiers"]]
    assert all(mean_pds[idx] < mean_pds[idx + 1] for idx in range(4))
    emp_rates = [float(row["empirical_event_rate"]) for row in rel["tiers"]]
    assert emp_rates[4] > 5.0 * emp_rates[0]
    assert isinstance(rel["is_monotone_non_decreasing"], bool)

    # Pin evaluate_risk_tier_reliability monotonicity detection on well-powered Bayes-LR vectors.
    bayes_cutoffs = compute_ttc_risk_tier_cutoffs(oof_p, base_rate=0.05)
    tier_mids = (
        0.5 * bayes_cutoffs[0],
        0.5 * (bayes_cutoffs[0] + bayes_cutoffs[1]),
        0.5 * (bayes_cutoffs[1] + bayes_cutoffs[2]),
        0.5 * (bayes_cutoffs[2] + bayes_cutoffs[3]),
        min(0.95, bayes_cutoffs[3] * 1.5),
    )
    mono_probs = np.concatenate([np.full(100, mid) for mid in tier_mids])
    mono_y = np.concatenate(
        [
            np.array([1] * pos + [0] * (100 - pos), dtype=np.int8)
            for pos in (2, 6, 12, 20, 40)
        ]
    )
    rel_mono = evaluate_risk_tier_reliability(mono_y, mono_probs, bayes_cutoffs)
    assert [int(r["count"]) for r in rel_mono["tiers"]] == [100, 100, 100, 100, 100]
    assert rel_mono["is_monotone_non_decreasing"] is True

    inv_y = np.concatenate(
        [
            np.array([1] * pos + [0] * (100 - pos), dtype=np.int8)
            for pos in (30, 10, 12, 20, 40)
        ]
    )
    rel_inv = evaluate_risk_tier_reliability(inv_y, mono_probs, bayes_cutoffs)
    assert rel_inv["is_monotone_non_decreasing"] is False

    # 4. Backward compatibility: unpickled pre-ML-07a TrainingResult lacking risk_tier_cutoffs/train_prevalence
    from finintel.ml.supervised.train import TrainingResult

    legacy_res = object.__new__(TrainingResult)
    legacy_res.__dict__.update(
        {
            "features": trained.features,
            "preprocessor": trained.preprocessor,
            "classifier": trained.classifier,
            "calibrated": trained.calibrated,
            "baseline_logit": trained.baseline_logit,
            "validation_metrics": trained.validation_metrics,
            "f2_thresholds": trained.f2_thresholds,
            "platt_slope": trained.platt_slope,
            "platt_intercept": trained.platt_intercept,
            "oof_validation_metrics": trained.oof_validation_metrics,
        }
    )
    legacy_scored = score_distress_model(legacy_res, df_all.head(10))
    assert legacy_scored.height == 10
    assert legacy_scored["risk_tier"].null_count() == 0
    assert legacy_scored["market_base_rate"].null_count() == 10
    assert legacy_scored["relative_risk_lift"].null_count() == 10


def test_ml05_leak_free_overdue_loss_streak_asset_size_pct_momentum_and_labels() -> (
    None
):
    """Prove ML-05 (H-06 / GATE-ML-2..5): 0% leakage, discrete loss streak, PIT size rank & labels."""
    from finintel.analytics.intermediates import prepare_periods
    from finintel.ml.supervised.explain import get_feature_display_names
    from finintel.ml.supervised.train import (
        BASE_FEATURES,
        SECTOR_ADJUSTED_FEATURES,
        _constraints,
    )
    from tests.unit.test_layer4_analytics import facts

    # 1. Retained feature set & ablation-candidate monotonicity rules
    assert {
        "consecutive_loss_quarters",
        "overdue_or_late_count_4q",
        "cross_sectional_asset_size_pct",
    } <= set(BASE_FEATURES)
    assert {
        "consecutive_loss_quarters",
        "overdue_or_late_count_4q",
        "cross_sectional_asset_size_pct",
    } <= set(SECTOR_ADJUSTED_FEATURES)
    # Dropped noisy delta_4q candidates must NOT pollute BASE_FEATURES / SECTOR_ADJUSTED_FEATURES
    for dropped in (
        "delta_roa_4q",
        "delta_liabilities_to_assets_4q",
        "delta_current_ratio_4q",
    ):
        assert dropped not in BASE_FEATURES
        assert dropped not in SECTOR_ADJUSTED_FEATURES
    assert _constraints(
        (
            "overdue_or_late_count_4q",
            "consecutive_loss_quarters",
            "cross_sectional_asset_size_pct",
            "delta_roa_4q",
            "delta_liabilities_to_assets_4q",
            "delta_current_ratio_4q",
        )
    ) == (1, 1, 0, -1, 1, 0)

    # Vietnamese SHAP labels exist for all retained + candidate features
    labels_market = get_feature_display_names("PIT_REGIME_SYMMETRIC")
    assert labels_market["consecutive_loss_quarters"] == "Số quý lỗ ròng liên tiếp"
    assert (
        labels_market["overdue_or_late_count_4q"]
        == "Số quý nộp trễ hoặc quá hạn công bố BCTC (4Q)"
    )
    assert (
        labels_market["cross_sectional_asset_size_pct"]
        == "Phân vị quy mô tổng tài sản theo quý"
    )

    # 2. Build multi-issuer panel testing:
    #    - Issuer LATE_EVADE:
    #        2021-Q1 (2021-03-31): filed ON TIME 2021-04-28 (<= deadline 2021-05-04),
    #                              then restated 2021-09-01 (still counts ON TIME!)
    #        2021-Q2 (2021-06-30): filed LATE 2021-10-15 (> deadline 2021-08-30, > Q3 a_t? Wait: arrives 2021-12-01!)
    #        2021-Q3 (2021-09-30): EVADED / NEVER FILED!
    #        2021-Q4 (2021-12-31): filed ON TIME 2022-01-25 (<= deadline 2022-02-07)
    #        2022-Q1..Q4: all filed ON TIME
    #      And net income discrete sequence for LATE_EVADE:
    #        2021-Q1: +100 (big profit so 4Q TTM stays positive!),
    #        2021-Q2: -10 (loss, arrives 2021-12-01), 2021-Q3: missing,
    #        2021-Q4: -15, 2022-Q1: -20, 2022-Q2: -5 (3 consecutive discrete losses even if TTM > 0!)
    #    - Issuer LATE_IPO: starts reporting at 2022-Q1 (pre-IPO 2021 quarters must NOT count overdue!)
    #    - Issuer BIG_PEER: larger assets for cross_sectional_asset_size_pct check
    def mk_template(
        assets: float, liab: float, ca: float, cl: float, ni: float
    ) -> dict[str, float | None]:
        return {
            "BS_TOTAL_ASSETS": assets,
            "BS_TOTAL_EQUITY": assets - liab,
            "BS_TOTAL_LIABILITIES": liab,
            "BS_CURRENT_ASSETS": ca,
            "BS_CURRENT_LIABILITIES": cl,
            "IS_NET_REVENUE": 200.0,
            "IS_NET_INCOME": ni,
        }

    def set_exact_dates(
        df: pl.DataFrame,
        avail_map: dict[tuple[int, int], tuple[date, bool]],
        *,
        audit_status: str = "UNAUDITED",
    ) -> pl.DataFrame:
        out_rows = []
        for row in df.to_dicts():
            key = (int(row["fiscal_year"]), int(row["fiscal_quarter"]))
            pub, late = avail_map[key]
            row["published_at"] = pub
            row["effective_available_at"] = pub
            row["published_at_basis"] = "EXACT_FILING"
            row["is_filed_late"] = late
            if key[1] == 2:
                row["audit_status"] = "REVIEWED"
            else:
                row["audit_status"] = audit_status
            out_rows.append(row)
        return pl.DataFrame(out_rows, schema=df.schema)

    evade_base = facts(
        {
            (2021, 1): mk_template(100.0, 40.0, 50.0, 25.0, 100.0),
            (2021, 2): mk_template(100.0, 45.0, 45.0, 25.0, -10.0),
            # (2021, 3) EVADED!
            (2021, 4): mk_template(100.0, 50.0, 40.0, 25.0, -15.0),
            (2022, 1): mk_template(100.0, 55.0, 35.0, 25.0, -20.0),
            (2022, 2): mk_template(100.0, 60.0, 30.0, 25.0, -5.0),
            (2022, 3): mk_template(100.0, 65.0, 30.0, 25.0, 12.0),
        },
        issuer_id="LATE_EVADE",
    )
    evade_dates = {
        (2021, 1): (date(2021, 4, 28), False),
        (2021, 2): (date(2022, 3, 15), True),  # Arrives AFTER 2021-Q4 (2022-01-25)!
        (2021, 4): (date(2022, 1, 25), False),
        (2022, 1): (date(2022, 4, 25), False),
        (2022, 2): (date(2022, 8, 20), False),
        (2022, 3): (date(2022, 10, 25), False),
    }
    evade_facts = set_exact_dates(evade_base, evade_dates)
    # Add an audited restatement for 2021-Q1 arriving late in 2021-09-01: must NOT turn 2021-Q1 overdue!
    evade_q1_restated = evade_facts.filter(
        (pl.col("fiscal_year") == 2021) & (pl.col("fiscal_quarter") == 1)
    ).with_columns(
        pl.lit(2, dtype=pl.Int64).alias("revision_no"),
        pl.lit("LATE_EVADE-2021-1-R2").alias("filing_id"),
        pl.lit(["LATE_EVADE-2021-1-R2"]).alias("source_filing_ids"),
        pl.lit(date(2021, 9, 1)).alias("published_at"),
        pl.lit(date(2021, 9, 1)).alias("effective_available_at"),
        pl.lit(True).alias("is_filed_late"),
        pl.lit("AUDITED_UPDATE").alias("revision_reason"),
    )

    ipo_base = facts(
        {
            (2022, 1): mk_template(200.0, 80.0, 80.0, 40.0, 10.0),
            (2022, 2): mk_template(200.0, 80.0, 80.0, 40.0, 10.0),
        },
        issuer_id="LATE_IPO",
    )
    ipo_facts = set_exact_dates(
        ipo_base,
        {
            (2022, 1): (date(2022, 4, 25), False),
            (2022, 2): (date(2022, 8, 20), False),
        },
    )

    big_base = facts(
        {
            (2021, 4): mk_template(1000.0, 300.0, 400.0, 100.0, 50.0),
            (2022, 1): mk_template(1000.0, 300.0, 400.0, 100.0, 50.0),
            (2022, 2): mk_template(1000.0, 300.0, 400.0, 100.0, 50.0),
        },
        issuer_id="BIG_PEER",
    )
    big_facts = set_exact_dates(
        big_base,
        {
            (2021, 4): (date(2022, 1, 25), False),
            (2022, 1): (date(2022, 4, 25), False),
            (2022, 2): (date(2022, 8, 20), False),
        },
    )

    all_facts = pl.concat([evade_facts, evade_q1_restated, ipo_facts, big_facts])
    issuers_df = pl.DataFrame(
        {
            "issuer_id": ["LATE_EVADE", "LATE_IPO", "BIG_PEER"],
            "ticker": ["LE", "LI", "BP"],
            "accounting_regime": ["CORPORATE"] * 3,
        }
    )

    # 0% lookahead invariance check: 2021-Q4 (available 2022-01-25) evaluated at
    # as_of=2022-02-01 (before 2021-Q2 late filing arrives on 2022-03-15) vs
    # as_of=2022-12-31 (after 2021-Q2 late filing arrived) MUST produce identical values!
    early_p = prepare_periods(
        all_facts, issuers_df, as_of=date(2022, 2, 1), include_ml_inputs=True
    )
    late_p = prepare_periods(
        all_facts, issuers_df, as_of=date(2022, 12, 31), include_ml_inputs=True
    )

    q4_early = early_p.filter(
        (pl.col("issuer_id") == "LATE_EVADE")
        & (pl.col("fiscal_year") == 2021)
        & (pl.col("fiscal_quarter") == 4)
    ).row(0, named=True)
    q4_late = late_p.filter(
        (pl.col("issuer_id") == "LATE_EVADE")
        & (pl.col("fiscal_year") == 2021)
        & (pl.col("fiscal_quarter") == 4)
    ).row(0, named=True)
    # 2021-Q1 restated on time (0), 2021-Q2 overdue (1), 2021-Q3 evaded (1), 2021-Q4 on time (0) -> 2.0!
    assert q4_early["overdue_or_late_count_4q"] == pytest.approx(2.0)
    assert q4_late["overdue_or_late_count_4q"] == pytest.approx(2.0)
    assert q4_early["consecutive_loss_quarters"] == pytest.approx(1.0)
    assert q4_late["consecutive_loss_quarters"] == pytest.approx(1.0)

    # By 2022-Q2 (available 2022-08-20):
    # - 2021-Q3 evaded (1) + 2021-Q4 on time (0) + 2022-Q1 on time (0) + 2022-Q2 on time (0) -> overdue = 1.0
    # - Discrete losses: 2021-Q4 (-15), 2022-Q1 (-20), 2022-Q2 (-5) -> streak = 3.0 (stopped at 2021-Q3 gap!)
    # - 2022-Q3 returns to profit (+12) -> streak resets to 0.0!
    ev_22_q2 = late_p.filter(
        (pl.col("issuer_id") == "LATE_EVADE")
        & (pl.col("fiscal_year") == 2022)
        & (pl.col("fiscal_quarter") == 2)
    ).row(0, named=True)
    ev_22_q3 = late_p.filter(
        (pl.col("issuer_id") == "LATE_EVADE")
        & (pl.col("fiscal_year") == 2022)
        & (pl.col("fiscal_quarter") == 3)
    ).row(0, named=True)
    assert ev_22_q2["overdue_or_late_count_4q"] == pytest.approx(1.0)
    assert ev_22_q2["consecutive_loss_quarters"] == pytest.approx(3.0)
    assert ev_22_q3["consecutive_loss_quarters"] == pytest.approx(0.0)

    # Pre-IPO quarters must NOT be flagged overdue on LATE_IPO's first quarter (2022-Q1)
    ipo_q1 = late_p.filter(
        (pl.col("issuer_id") == "LATE_IPO")
        & (pl.col("fiscal_year") == 2022)
        & (pl.col("fiscal_quarter") == 1)
    ).row(0, named=True)
    assert ipo_q1["overdue_or_late_count_4q"] == pytest.approx(0.0)

    # Cross-sectional asset size pct in 2022-Q2: assets = [100, 200, 1000] -> [0.0, 50.0, 100.0],
    # and invariant to uniform 10x nominal asset inflation across all issuers!
    q2_22 = late_p.filter(
        (pl.col("fiscal_year") == 2022) & (pl.col("fiscal_quarter") == 2)
    ).sort("BS_TOTAL_ASSETS")
    assert q2_22["cross_sectional_asset_size_pct"].to_list() == pytest.approx(
        [0.0, 50.0, 100.0]
    )
    inflated_facts = all_facts.with_columns(
        pl.when(pl.col("metric_id") == "BS_TOTAL_ASSETS")
        .then(pl.col("value") * 10.0)
        .otherwise(pl.col("value"))
        .alias("value")
    )
    inflated_q2_22 = (
        prepare_periods(
            inflated_facts, issuers_df, as_of=date(2022, 12, 31), include_ml_inputs=True
        )
        .filter((pl.col("fiscal_year") == 2022) & (pl.col("fiscal_quarter") == 2))
        .sort("BS_TOTAL_ASSETS")
    )
    assert inflated_q2_22["cross_sectional_asset_size_pct"].to_list() == pytest.approx(
        [0.0, 50.0, 100.0]
    )

    # 4Q delta calculations & cross-taxonomy guard
    assert ev_22_q2["delta_liabilities_to_assets_4q"] == pytest.approx(0.60 - 0.45)
    assert ev_22_q2["delta_current_ratio_4q"] == pytest.approx(
        (30.0 / 25.0) - (45.0 / 25.0)
    )
    tt99_incompat = all_facts.with_columns(
        pl.when(pl.col("fiscal_year") == 2022)
        .then(pl.lit("VAS_TT99_2025"))
        .otherwise(pl.col("taxonomy_version"))
        .alias("taxonomy_version"),
        pl.when(pl.col("fiscal_year") == 2022)
        .then(pl.lit(False))
        .otherwise(pl.col("comparable_across_taxonomy"))
        .alias("comparable_across_taxonomy"),
    )
    incompat_q2 = (
        prepare_periods(
            tt99_incompat, issuers_df, as_of=date(2022, 12, 31), include_ml_inputs=True
        )
        .filter(
            (pl.col("issuer_id") == "LATE_EVADE")
            & (pl.col("fiscal_year") == 2022)
            & (pl.col("fiscal_quarter") == 2)
        )
        .row(0, named=True)
    )
    assert incompat_q2["delta_liabilities_to_assets_4q"] is None
    assert incompat_q2["delta_liabilities_to_assets_4q"] is None
    assert incompat_q2["delta_current_ratio_4q"] is None


def test_p0_2_model_role_preserved_and_case_studies_exclude_in_sample(
    tmp_path: Path,
) -> None:
    """P0-2: model_role distinguishes IN_SAMPLE_TRAIN vs OUT_OF_SAMPLE_* and case_studies exclude IN_SAMPLE_TRAIN."""
    from finintel.ml.tables import build_historical_case_studies

    scores = pl.DataFrame(
        {
            "issuer_id": ["HBC", "HBC", "HNG"],
            "statement_scope": ["CONSOLIDATED"] * 3,
            "period_type": ["QUARTER"] * 3,
            "period_end_date": [
                date(2019, 3, 31),
                date(2022, 12, 31),
                date(2018, 12, 31),
            ],
            "filing_id": ["HBC-2019-1", "HBC-2022-4", "HNG-2018-4"],
            "model_role": [
                "IN_SAMPLE_TRAIN",
                "OUT_OF_SAMPLE_WALK_FORWARD",
                "IN_SAMPLE_TRAIN",
            ],
            "calibrated_distress_prob": [0.45, 0.18, 0.50],
            "risk_tier": ["R5", "R4", "R5"],
            "risk_market_percentile": [98.0, 92.0, 99.0],
            "relative_risk_lift": [15.0, 6.0, 16.0],
            "shap_top_drivers_json": [None, None, None],
        },
        schema_overrides={"shap_top_drivers_json": pl.String},
    )
    issuers_df = pl.DataFrame(
        {
            "issuer_id": ["HBC", "HNG"],
            "ticker": ["HBC", "HNG"],
            "exchange": ["HOSE", "HOSE"],
            "company_name_vn": ["HBC Corp", "HNG Corp"],
            "delisted_date": [None, None],
        },
        schema_overrides={"delisted_date": pl.Date},
    )
    reg_events = pl.DataFrame(
        {
            "issuer_id": ["HBC", "HNG"],
            "event_date": [date(2023, 5, 1), date(2020, 4, 1)],
            "event_type": ["CONTROL", "CONTROL"],
            "exchange_delisted_from": [None, None],
        },
        schema_overrides={"exchange_delisted_from": pl.String},
    )

    cases = build_historical_case_studies(
        scores,
        issuers_df,
        regulatory_events=reg_events,
        tickers=("HBC", "HNG"),
    )
    assert len(cases) == 1
    assert cases[0]["ticker"] == "HBC"
    assert cases[0]["first_r4_r5_period_end_date"] == "2022-12-31"
    assert cases[0]["first_r4_r5_risk_tier"] == "R4"


def test_p0_2_2020_statutory_fallback_arm_never_labeled_exact_wf() -> None:
    """P0-2: Year 2020 fallback trained with require_exact_filing=False must be labeled STATUTORY_PRE2020_WF."""
    import scripts.run_ml_eval_685 as eval_mod

    assert eval_mod._resolve_case_study_arm_label(False, 2020) == "STATUTORY_PRE2020_WF"
    assert eval_mod._resolve_case_study_arm_label(True, 2020) == "STATUTORY_PRE2020_WF"
    assert eval_mod._resolve_case_study_arm_label(False, 2021) == "EXACT_WF"
    assert eval_mod._resolve_case_study_arm_label(True, 2022) == "STATUTORY_WF"


def test_p1_1_explain_float32_tolerance_and_two_way_incremental(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """P1-1: explain.py allows 2.7e-6 float32 ULP drift (< 1e-5) and incremental supports validation_start=None."""
    from finintel.ml.supervised import explain as explain_mod
    from finintel.transform.incremental import (
        MLTransformConfig,
        run_incremental_analytics_transform,
    )

    from tests.real_financial import AS_OF, real_ml_panel
    from tests.unit.test_ml08_model_card import build_ml08_real_shape_fixture
    from tests.unit.test_ml_phase3_contracts import _real_training

    df = real_ml_panel().filter(pl.col("taxonomy_version") == "VAS_TT200_2014").head(40)
    trained = _real_training()

    from finintel.exceptions import ContractViolationError

    orig_predict = trained.classifier.predict
    drift_amount = 2.7e-6

    def _drifted_predict(
        x: object, *, output_margin: bool = False
    ) -> np.ndarray[tuple[int, ...], np.dtype[np.float64]]:
        out = np.asarray(orig_predict(x, output_margin=output_margin), dtype=np.float64)
        if output_margin and out.size > 0:
            out = out.copy()
            out[0] += drift_amount
        return out

    monkeypatch.setattr(trained.classifier, "predict", _drifted_predict)
    base_v, _, agg, margins = explain_mod.compute_shap_contributions(trained, df)
    assert float(np.max(np.abs(base_v + agg.sum(axis=1) - margins))) < 1e-5

    drift_amount = 1e-3
    with pytest.raises(ContractViolationError):
        explain_mod.compute_shap_contributions(trained, df)
    monkeypatch.undo()

    # Two-way incremental transform over unchanged original financial/event observations.
    all_facts, issuers, events = build_ml08_real_shape_fixture()
    bundle = run_incremental_analytics_transform(
        all_facts,
        issuers,
        as_of=AS_OF,
        run_id="inc_twoway_01",
        ml_config=MLTransformConfig(
            enabled=True,
            mode="retrain",
            approved_target=True,
            require_exact_filing=True,
            validation_start=None,
            test_start=date(2025, 1, 1),
            target_mode="REGULATORY_DISTRESS",
            regulatory_events=events,
        ),
    )
    assert bundle.evaluation_report is not None
    assert bundle.evaluation_report["split_mode"] == "TWO_WAY_PURGED_OOF"
    assert bundle.ml_run_manifest is not None
    assert bundle.ml_run_manifest["validation_start"] is None
    assert bundle.ml_run_manifest["split_mode"] == "TWO_WAY_PURGED_OOF"
    ml_roles = set(bundle.ml_scores["model_role"].drop_nulls().to_list())
    assert "OUT_OF_SAMPLE_LIVE" in ml_roles
    assert "IN_SAMPLE_TRAIN" in ml_roles


def test_p1_2_walk_forward_uses_per_fold_pit_cutoffs_without_lookahead(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """P1-2: pooled_oos_risk_tier_reliability assigns risk tiers per fold using PIT cutoffs before pooling."""
    from finintel.ml.supervised import train as train_mod

    # Mock splits and train_distress_model with deterministic fold probabilities & cutoffs:
    # Fold 2021: cutoffs = (0.01, 0.02, 0.05, 0.10), test probs = [0.005 (y=0), 0.015 (y=1)] -> R1 (0%), R2 (100%)
    # Fold 2022: cutoffs = (0.05, 0.10, 0.20, 0.30), test probs = [0.015 (y=0), 0.08 (y=0), 0.25 (y=1)] -> R1 (0%), R2 (0%), R4 (100%)
    # With look-ahead Fold 2022 cutoffs (c1=0.05) applied retroactively to Fold 2021:
    #   Fold 2021's 0.015 (y=1) gets demoted to R1! -> R1 = 1/3 (33%), R2 = 0/1 (0%) -> BROKEN MONOTONICITY!
    # With PIT per-fold cutoffs:
    #   R1 = {0.005(0), 0.015_f2(0)} -> 0/2 = 0%
    #   R2 = {0.015_f1(1), 0.08_f2(0)} -> 1/2 = 50%  (wait: make 2022 have y=1 at R4, y=0 at R1 so R1(0%) <= R2(50%) <= R4(100%)!)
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
                "_period_available_at": [date(2021, 1, 1)] * len(issuer_ids),
                "distress_target": targets,
                "_stub_p": probs,
            }
        )

    fake_splits = {
        2021: {
            "train": _mk_df(["TR1"], [0], [0.01]),
            "test": _mk_df(["A1", "A2"], [0, 1], [0.005, 0.015]),
        },
        2022: {
            "train": _mk_df(["TR2"], [0], [0.05]),
            "test": _mk_df(["B1", "B2", "B3"], [0, 0, 1], [0.015, 0.08, 0.25]),
        },
    }
    cutoffs_by_train = {
        "TR1": (0.01, 0.02, 0.05, 0.10),
        "TR2": (0.05, 0.10, 0.20, 0.30),
    }

    monkeypatch.setattr(
        train_mod,
        "build_expanding_walk_forward_splits",
        lambda *a, **kw: fake_splits,
    )

    class _FakeTrained:
        def __init__(self, cutoffs: tuple[float, float, float, float]) -> None:
            self.risk_tier_cutoffs = cutoffs
            self.train_prevalence = 0.05
            self.oof_strategy = "PURGED_TEMPORAL_OOF"
            self.best_n_estimators = 20
            self.scale_pos_weight = 1.0
            self.min_child_weight = 2.0
            self.platt_slope = 1.0
            self.platt_intercept = 0.0
            self.f2_thresholds = {
                "Baseline_1_AltmanZ": 0.5,
                "Baseline_2_Logit": 0.5,
                "XGBoost": 0.5,
            }

    monkeypatch.setattr(
        train_mod,
        "train_distress_model",
        lambda tr_df, *a, **kw: _FakeTrained(cutoffs_by_train[tr_df["issuer_id"][0]]),
    )
    monkeypatch.setattr(
        train_mod,
        "evaluate_distress_models",
        lambda *a, **kw: {
            "common_sample_count": 2,
            "positive_count": 1,
            "unique_positive_issuers": 1,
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
        },
    )
    monkeypatch.setattr(
        train_mod,
        "filter_true_unseen_issuers",
        lambda df, **kw: df,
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
        p = df["_stub_p"].to_numpy().astype(np.float64)
        mask = np.ones(len(y), dtype=bool)
        return y, p, p, p, mask

    monkeypatch.setattr(train_mod, "_score_three_models", _fake_score_three)

    wf = train_mod.run_expanding_walk_forward_evaluation(
        pl.DataFrame(),
        pl.DataFrame(),
        as_of=date(2023, 1, 1),
        test_years=(2021, 2022),
        n_bootstrap=10,
    )
    rel = wf["pooled_oos_risk_tier_reliability"]
    assert rel is not None
    tiers_by_name = {row["risk_tier"]: row for row in rel["tiers"]}
    assert tiers_by_name["R1"]["count"] == 2
    assert tiers_by_name["R1"]["positive_count"] == 0
    assert tiers_by_name["R2"]["count"] == 2
    assert tiers_by_name["R2"]["positive_count"] == 1
    assert tiers_by_name["R4"]["count"] == 1
    assert tiers_by_name["R4"]["positive_count"] == 1
    assert rel["is_monotone_non_decreasing"] is True


def test_t1_5_walk_forward_wiring_reports_per_event_type_recall_values(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """T1.5 Fix 1 (B-I1): the WF wiring must report per-event-type recall values.

    Same stubbed-WF harness as P1-2, but with a NON-None regulatory_events
    ledger: the 2021 test fold holds two positive onsets (A2 CONTROL,
    A3 SUSPENSION, both attributed inside the 365-day window). The per-year
    value must equal a direct evaluate_per_event_type_recall call on the
    same fold (same trained, same prepared test fold, same ledger), with the
    per-type values pinned — not just key presence (R4 precedent). Deleting
    the wiring at train.py:2104-2108 (or dropping regulatory_events to None)
    makes this test FAIL.
    """
    from finintel.ml.supervised import train as train_mod
    from finintel.ml.supervised.train import (
        _prepare_eval_fold,
        evaluate_per_event_type_recall,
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
                "_period_available_at": [date(2021, 1, 1)] * len(issuer_ids),
                "distress_target": targets,
                "_stub_p": probs,
            }
        )

    fake_splits = {
        2021: {
            "train": _mk_df(["TR1"], [0], [0.01]),
            "test": _mk_df(["A1", "A2", "A3"], [0, 1, 1], [0.01, 0.90, 0.10]),
        },
    }
    ledger = pl.DataFrame(
        {
            "issuer_id": ["A2", "A3"],
            "event_date": [date(2021, 6, 1), date(2021, 3, 1)],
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

    monkeypatch.setattr(
        train_mod,
        "build_expanding_walk_forward_splits",
        lambda *a, **kw: fake_splits,
    )

    class _FakeTrained:
        def __init__(self, cutoffs: tuple[float, float, float, float]) -> None:
            self.risk_tier_cutoffs = cutoffs
            self.train_prevalence = 0.05
            self.oof_strategy = "PURGED_TEMPORAL_OOF"
            self.best_n_estimators = 20
            self.scale_pos_weight = 1.0
            self.min_child_weight = 2.0
            self.platt_slope = 1.0
            self.platt_intercept = 0.0
            self.f2_thresholds = {
                "Baseline_1_AltmanZ": 0.5,
                "Baseline_2_Logit": 0.5,
                "XGBoost": 0.5,
            }

    monkeypatch.setattr(
        train_mod,
        "train_distress_model",
        lambda tr_df, *a, **kw: _FakeTrained((0.01, 0.02, 0.05, 0.10)),
    )
    monkeypatch.setattr(
        train_mod,
        "evaluate_distress_models",
        lambda *a, **kw: {
            "common_sample_count": 3,
            "positive_count": 2,
            "unique_positive_issuers": 2,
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
        },
    )
    monkeypatch.setattr(
        train_mod,
        "filter_true_unseen_issuers",
        lambda df, **kw: df,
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
        p = df["_stub_p"].to_numpy().astype(np.float64)
        mask = np.ones(len(y), dtype=bool)
        return y, p, p, p, mask

    monkeypatch.setattr(train_mod, "_score_three_models", _fake_score_three)

    wf = train_mod.run_expanding_walk_forward_evaluation(
        pl.DataFrame(),
        pl.DataFrame(),
        as_of=date(2022, 1, 1),
        test_years=(2021,),
        n_bootstrap=10,
        regulatory_events=ledger,
    )
    wired = wf["per_year"]["2021"]["per_event_type_recall"]
    assert wired is not None

    # Same fold, same trained, same ledger — the wired value must equal the
    # direct helper call exactly (all three models share the stub prob, so
    # A2 at p=0.90 is a hit for every model, A3 at p=0.10 a miss).
    trained: Any = _FakeTrained((0.01, 0.02, 0.05, 0.10))
    te_prepared = _prepare_eval_fold(
        fake_splits[2021]["test"], target="distress_target"
    )
    direct = evaluate_per_event_type_recall(trained, te_prepared, ledger)
    assert wired == direct

    assert wired["total_positive_count"] == 2
    assert wired["common_positive_count"] == 2
    assert wired["attributed_positive_count"] == 2
    assert wired["unattributed_positive_count"] == 0
    control = wired["per_event_type"]["CONTROL"]
    assert control["support"] == 1
    assert control["hits"] == {
        "Baseline_1_AltmanZ": 1,
        "Baseline_2_Logit": 1,
        "XGBoost": 1,
    }
    assert control["recall"] == {
        "Baseline_1_AltmanZ": pytest.approx(1.0),
        "Baseline_2_Logit": pytest.approx(1.0),
        "XGBoost": pytest.approx(1.0),
    }
    suspension = wired["per_event_type"]["SUSPENSION"]
    assert suspension["support"] == 1
    assert suspension["hits"] == {
        "Baseline_1_AltmanZ": 0,
        "Baseline_2_Logit": 0,
        "XGBoost": 0,
    }
    assert suspension["recall"] == {
        "Baseline_1_AltmanZ": pytest.approx(0.0),
        "Baseline_2_Logit": pytest.approx(0.0),
        "XGBoost": pytest.approx(0.0),
    }
    for event_type in (
        "TRADING_RESTRICTION",
        "FORCED_DELISTING",
        "ADVERSE_OR_DISCLAIMER_AUDIT",
    ):
        assert wired["per_event_type"][event_type]["support"] == 0
        assert wired["per_event_type"][event_type]["recall"] == {
            "Baseline_1_AltmanZ": None,
            "Baseline_2_Logit": None,
            "XGBoost": None,
        }


def test_p1_3_statutory_delay_sensitivity_37d_and_overdue_count() -> None:
    """P1-3: STATUTORY_LAG + 37d shifts availability on STATUTORY_LAG rows and flags unverified deadlines."""
    from finintel.analytics.intermediates import prepare_periods
    from finintel.domain.schemas import (
        EMPIRICAL_STATUTORY_DELAY_P90_DAYS,
        FilingMetadata,
        PeriodType,
        StatementType,
    )
    from tests.unit.test_layer4_analytics import facts

    assert EMPIRICAL_STATUTORY_DELAY_P90_DAYS == 37
    meta = FilingMetadata(
        issuer_id="UP1",
        ticker_at_filing="UP1",
        statement_type=StatementType.BALANCE_SHEET,
        period_type=PeriodType.QUARTER,
        fiscal_year=2023,
        fiscal_quarter=1,
        fiscal_year_start_date=date(2023, 1, 1),
        period_start_date=date(2023, 1, 1),
        period_end_date=date(2023, 3, 31),
        published_at=None,
    )
    assert meta.effective_available_at_with_delay(37) == (
        meta.effective_available_at + timedelta(days=37)
    )

    template: dict[str, float | None] = {
        "BS_TOTAL_ASSETS": 100.0,
        "BS_TOTAL_EQUITY": 50.0,
        "BS_TOTAL_LIABILITIES": 50.0,
        "BS_CURRENT_ASSETS": 40.0,
        "BS_CURRENT_LIABILITIES": 20.0,
        "IS_NET_REVENUE": 100.0,
        "IS_NET_INCOME": 5.0,
    }
    meta_q2 = FilingMetadata(
        issuer_id="UP1",
        ticker_at_filing="UP1",
        statement_type=StatementType.BALANCE_SHEET,
        period_type=PeriodType.QUARTER,
        fiscal_year=2023,
        fiscal_quarter=2,
        fiscal_year_start_date=date(2023, 1, 1),
        period_start_date=date(2023, 4, 1),
        period_end_date=date(2023, 6, 30),
        published_at=None,
    )
    raw = facts({(2023, 1): template, (2023, 2): template}, issuer_id="UP1")
    stat_facts = raw.with_columns(
        pl.lit("STATUTORY_LAG").alias("published_at_basis"),
        pl.lit(None, dtype=pl.Date).alias("published_at"),
        pl.lit(None, dtype=pl.Boolean).alias("is_filed_late"),
        pl.when(pl.col("fiscal_quarter") == 1)
        .then(pl.lit(meta.effective_available_at))
        .otherwise(pl.lit(meta_q2.effective_available_at))
        .alias("effective_available_at"),
    )
    issuers_df = pl.DataFrame(
        {
            "issuer_id": ["UP1"],
            "ticker": ["UP1"],
            "accounting_regime": ["CORPORATE"],
        }
    )
    base_p = prepare_periods(
        stat_facts, issuers_df, as_of=date(2024, 1, 1), include_ml_inputs=True
    )
    delayed_p = prepare_periods(
        stat_facts,
        issuers_df,
        as_of=date(2024, 1, 1),
        include_ml_inputs=True,
        statutory_delay_days=37,
    )
    q1_base = base_p.filter(pl.col("fiscal_quarter") == 1).row(0, named=True)
    q1_del = delayed_p.filter(pl.col("fiscal_quarter") == 1).row(0, named=True)
    assert q1_del["_period_available_at"] == q1_base[
        "_period_available_at"
    ] + timedelta(days=37)

    # At +0d, neither Q1 nor Q2 exceeded its statutory deadline; at +37d, both Q1 and Q2 did.
    q2_base = base_p.filter(pl.col("fiscal_quarter") == 2).row(0, named=True)
    q2_del = delayed_p.filter(pl.col("fiscal_quarter") == 2).row(0, named=True)
    assert q2_base["overdue_or_late_count_4q"] == pytest.approx(0.0)
    assert q2_del["overdue_or_late_count_4q"] == pytest.approx(2.0)


def test_p1_6_dynamic_gate_ml_checks_reflect_actual_failures() -> None:
    """P1-6: GATE-ML-1..6 status is computed dynamically from real summary metrics (never hardcoded PASS)."""
    import scripts.run_ml_eval_685 as eval_mod

    fake_models = {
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
    fake_boot = {
        m: {
            "point": fake_models[m],
            "ci95": {
                "roc_auc": [0.70, 0.88],
                "pr_auc": [0.15, 0.35],
                "brier_skill_score": [0.02, 0.18],
            },
        }
        for m in ("Baseline_1_AltmanZ", "Baseline_2_Logit", "XGBoost")
    }
    fake_yr_sum = {
        m: {
            "roc_auc": {"mean": 0.80, "std": 0.04},
            "pr_auc": {"mean": 0.25, "std": 0.05},
        }
        for m in ("Baseline_1_AltmanZ", "Baseline_2_Logit", "XGBoost")
    }
    fake_per_year = {
        str(yr): {
            "oof_strategy": "STRATIFIED_GROUP_OOF"
            if yr == 2021
            else "PURGED_TEMPORAL_OOF",
            "best_n_estimators": 20,
            "platt_slope": 5.0 if yr == 2021 else 1.5,
            "train_rows": 1000,
            "train_positive_rows": 25,
            "train_unique_positive_issuers": 10,
            "train_models": fake_models,
            "test": {
                "common_sample_count": 500,
                "positive_count": 15,
                "unique_positive_issuers": 8,
                "models": fake_models,
            },
            "true_unseen_issuers": {
                "common_sample_count": 400,
                "positive_count": 10,
                "unique_positive_issuers": 6,
                "models": fake_models,
            },
        }
        for yr in (2021, 2022, 2023, 2024, 2025)
    }
    tiers_ok = [
        {
            "risk_tier": f"R{i}",
            "count": 100,
            "positive_count": i,
            "empirical_event_rate": 0.01 * i,
        }
        for i in range(1, 6)
    ]
    tiers_broken = [
        {
            "risk_tier": "R1",
            "count": 100,
            "positive_count": 3,
            "empirical_event_rate": 0.03,
        },
        {
            "risk_tier": "R2",
            "count": 100,
            "positive_count": 1,
            "empirical_event_rate": 0.01,
        },
        {
            "risk_tier": "R3",
            "count": 100,
            "positive_count": 2,
            "empirical_event_rate": 0.02,
        },
        {
            "risk_tier": "R4",
            "count": 100,
            "positive_count": 4,
            "empirical_event_rate": 0.04,
        },
        {
            "risk_tier": "R5",
            "count": 100,
            "positive_count": 10,
            "empirical_event_rate": 0.10,
        },
    ]

    def _wf_block(monotone: bool) -> dict[str, Any]:
        return {
            "evaluated_years": [2021, 2022, 2023, 2024, 2025],
            "per_year": fake_per_year,
            "yearly_summary_all_oos": fake_yr_sum,
            "yearly_summary_true_unseen": fake_yr_sum,
            "pooled_oos_cluster_bootstrap": fake_boot,
            "pooled_true_unseen_cluster_bootstrap": fake_boot,
            "pooled_oos_risk_tier_reliability": {
                "tiers": tiers_ok if monotone else tiers_broken,
                "is_monotone_non_decreasing": monotone,
            },
        }

    psi_ok = {
        "reference_rows": 100,
        "target_rows": 50,
        "mean_feature_psi": 0.05,
        "max_feature_psi": 0.12,
        "features_psi_gt_0_25": [],
        "mean_ref_missing_rate": 0.01,
        "mean_tgt_missing_rate": 0.01,
        "score_drift": {
            "score_psi": 0.02,
            "ref_r4_r5_share": 0.10,
            "tgt_r4_r5_share": 0.11,
            "r4_r5_share_delta": 0.01,
        },
    }

    summary = {
        "generated_at": "2026-11-23T00:00:00+00:00",
        "as_of": "2026-11-22",
        "issuers_count": 685,
        "exchange_counts": {"HOSE": 280, "HNX": 110, "UPCOM": 295},
        "facts_raw_rows": 100000,
        "stub_harmonized_rows": 0,
        "qg1_clean_facts": 99000,
        "qg1_critical_issuers": 0,
        "qg1_critical_ratio": 0.0,
        "reg_events_count": 1406,
        "reg_positive_issuers": 247,
        "reg_provenance_complete": True,
        "industry_snapshot_backdated_count": 0,
        "onset_by_year": [],
        "walk_forward_exact": _wf_block(monotone=False),
        "walk_forward_expanded": _wf_block(monotone=True),
        "walk_forward_expanded_delay37": _wf_block(monotone=True),
        "walk_forward_mode_a": _wf_block(monotone=True),
        "production_oof_reliability": {
            "tiers": tiers_ok,
            "is_monotone_non_decreasing": True,
        },
        "reliability_exact_2022_2025": {
            "tiers": tiers_ok,
            "is_monotone_non_decreasing": True,
        },
        "psi_exact": psi_ok,
        "psi_expanded": psi_ok,
        "case_studies": [],
        "publish_info": None,
    }
    gates = eval_mod.compute_gate_ml_checks(summary)
    by_gate = {g["gate"]: g for g in gates}
    assert by_gate["GATE-ML-5"]["passed"] is False
    assert by_gate["GATE-ML-6"]["passed"] is False
    md = eval_mod.render_report_markdown(summary)
    assert "**FAIL**" in md
    assert "STRATIFIED_GROUP_OOF" in md
    assert "[0.15, 5.0]" in md


def test_p2_7_run_ml_eval_685_port_writes_inside_pipeline_write_lock() -> None:
    """P2-7: publish_production_685_snapshot wraps Port DuckLake writes inside pipeline_write_lock."""
    import inspect

    import scripts.run_ml_eval_685 as eval_mod

    src = inspect.getsource(eval_mod.publish_production_685_snapshot)
    assert "pipeline_write_lock" in src
    lock_pos = src.index("pipeline_write_lock")
    port_pos = src.index('"regulatory_events"')
    assert lock_pos < port_pos


def test_p2_10_pit_cross_sectional_peer_filtering_blocks_late_filer_leakage() -> None:
    """P2-10: Late filers (_period_available_at later) must not contaminate earlier filers' sector_z_* or asset rank."""
    from finintel.ml.supervised.temporal_split import build_pit_two_way_split
    from tests.unit.test_layer4_analytics import facts

    def _mk_q(iid: str, assets: float, ebit: float, avail: date) -> pl.DataFrame:
        rows = []
        for yr in (2020, 2021, 2022):
            for q in (1, 2, 3, 4):
                p_avail = (
                    avail
                    if (yr == 2021 and q == 4)
                    else date(yr, q * 3, 28) + timedelta(days=25)
                )
                rows.append(
                    facts(
                        {
                            (yr, q): {
                                "BS_TOTAL_ASSETS": assets,
                                "BS_TOTAL_EQUITY": assets * 0.5,
                                "BS_MINORITY_INTEREST": 0.0,
                                "BS_TOTAL_LIABILITIES": assets * 0.5,
                                "BS_CURRENT_ASSETS": assets * 0.4,
                                "BS_CURRENT_LIABILITIES": assets * 0.2,
                                "BS_CASH_AND_EQUIVALENTS": assets * 0.1,
                                "BS_SHORT_TERM_BORROWINGS": assets * 0.1,
                                "BS_LONG_TERM_BORROWINGS": assets * 0.1,
                                "BS_RETAINED_EARNINGS": assets * 0.1,
                                "BS_INVENTORIES": assets * 0.1,
                                "BS_TRADE_RECEIVABLES_ST": assets * 0.1,
                                "BS_TRADE_PAYABLES_ST": assets * 0.1,
                                "BS_TANGIBLE_FIXED_ASSETS": assets * 0.3,
                                "IS_NET_REVENUE": 100.0,
                                "IS_COST_OF_GOODS_SOLD": 100.0 - ebit - 10.0,
                                "IS_GROSS_PROFIT": ebit + 10.0,
                                "IS_OPERATING_PROFIT": ebit,
                                "IS_PROFIT_BEFORE_TAX": ebit,
                                "IS_INTEREST_EXPENSE": 1.0,
                                "IS_CURRENT_INCOME_TAX": 1.0,
                                "IS_DEFERRED_INCOME_TAX": 0.0,
                                "IS_NET_INCOME": ebit - 2.0,
                                "IS_NET_INCOME_PARENT": ebit - 2.0,
                                "IS_SELLING_EXPENSES": 5.0,
                                "IS_ADMINISTRATIVE_EXPENSES": 5.0,
                                "CF_OPERATING_CASH_FLOW": ebit,
                                "CF_CAPITAL_EXPENDITURE": -2.0,
                                "CF_DEPRECIATION_AMORTIZATION": 2.0,
                            }
                        },
                        issuer_id=iid,
                    ).with_columns(
                        pl.lit("EXACT_FILING").alias("published_at_basis"),
                        pl.lit(p_avail).alias("published_at"),
                        pl.lit(p_avail).alias("effective_available_at"),
                    )
                )
        return pl.concat(rows)

    early_a = _mk_q("EARLY_A", 100.0, 10.0, date(2022, 1, 25))
    early_b = _mk_q("EARLY_B", 200.0, 20.0, date(2022, 1, 25))
    late_c = _mk_q("LATE_C", 50.0, 90.0, date(2023, 6, 15))
    issuers_df = pl.DataFrame(
        {
            "issuer_id": ["EARLY_A", "EARLY_B", "LATE_C"],
            "ticker": ["EA", "EB", "LC"],
            "accounting_regime": ["CORPORATE"] * 3,
        }
    )
    reg_events = pl.DataFrame(
        {
            "issuer_id": ["EARLY_A"],
            "event_date": [date(2020, 6, 1)],
            "effective_from": [date(2020, 6, 1)],
            "resolution_date": [date(2020, 12, 1)],
            "event_type": ["CONTROL"],
            "event_stage": ["FIRST_ENTRY"],
        }
    )

    split_early = build_pit_two_way_split(
        pl.concat([early_a, early_b, late_c]),
        issuers_df,
        test_start=date(2021, 1, 1),
        as_of=date(2023, 2, 1),
        target_mode="REGULATORY_DISTRESS",
        regulatory_events=reg_events,
    )
    split_late = build_pit_two_way_split(
        pl.concat([early_a, early_b, late_c]),
        issuers_df,
        test_start=date(2021, 1, 1),
        as_of=date(2023, 12, 31),
        target_mode="REGULATORY_DISTRESS",
        regulatory_events=reg_events,
    )
    row_early = (
        split_early["test"]
        .filter(
            (pl.col("issuer_id") == "EARLY_A")
            & (pl.col("fiscal_year") == 2021)
            & (pl.col("fiscal_quarter") == 4)
        )
        .row(0, named=True)
    )
    row_late = (
        split_late["test"]
        .filter(
            (pl.col("issuer_id") == "EARLY_A")
            & (pl.col("fiscal_year") == 2021)
            & (pl.col("fiscal_quarter") == 4)
        )
        .row(0, named=True)
    )
    assert row_early["cross_sectional_asset_size_pct"] == pytest.approx(
        row_late["cross_sectional_asset_size_pct"]
    )
    assert row_early["sector_z_ebit_margin"] == pytest.approx(
        row_late["sector_z_ebit_margin"]
    )


def test_b06_historical_test_fold_features_isolated_from_future_years_while_keeping_test_rows() -> (
    None
):
    """T2.6 B-06: test features are materialized at test_feature_cutoff = min(as_of, test_end + 120d).

    WF-2021 consistency: test_end=2022-01-01 -> cutoff = min(2026-11-26, 2022-05-01) = 2022-05-01.
    The issuer's ICB snapshot (2025-06-30) postdates the cutoff, so icb_code_level2/3 must be
    None on every FY2021 test row (no 2025 ICB leak), while all 4 FY2021 quarters are kept and
    their 12-month future labels are still scored at as_of (distress_target=1, label_available_at
    = a_t + 365d). On BASE this test FAILS: features are materialized at as_of, so the 2025 ICB
    leaks into the 2021 rows.
    """
    from finintel.ml.supervised.temporal_split import build_pit_two_way_split
    from tests.unit.test_layer4_analytics import facts

    def _mk_q(iid: str) -> pl.DataFrame:
        rows = []
        for q in (1, 2, 3, 4):
            p_avail = date(2021, q * 3, 28) + timedelta(days=25)
            rows.append(
                facts(
                    {
                        (2021, q): {
                            "BS_TOTAL_ASSETS": 100.0,
                            "BS_TOTAL_EQUITY": 50.0,
                            "BS_MINORITY_INTEREST": 0.0,
                            "BS_TOTAL_LIABILITIES": 50.0,
                            "BS_CURRENT_ASSETS": 40.0,
                            "BS_CURRENT_LIABILITIES": 20.0,
                            "BS_CASH_AND_EQUIVALENTS": 10.0,
                            "BS_SHORT_TERM_BORROWINGS": 10.0,
                            "BS_LONG_TERM_BORROWINGS": 10.0,
                            "BS_RETAINED_EARNINGS": 10.0,
                            "BS_INVENTORIES": 10.0,
                            "BS_TRADE_RECEIVABLES_ST": 10.0,
                            "BS_TRADE_PAYABLES_ST": 10.0,
                            "BS_TANGIBLE_FIXED_ASSETS": 30.0,
                            "IS_NET_REVENUE": 100.0,
                            "IS_COST_OF_GOODS_SOLD": 80.0,
                            "IS_GROSS_PROFIT": 20.0,
                            "IS_OPERATING_PROFIT": 10.0,
                            "IS_PROFIT_BEFORE_TAX": 10.0,
                            "IS_INTEREST_EXPENSE": 1.0,
                            "IS_CURRENT_INCOME_TAX": 1.0,
                            "IS_DEFERRED_INCOME_TAX": 0.0,
                            "IS_NET_INCOME": 8.0,
                            "IS_NET_INCOME_PARENT": 8.0,
                            "IS_SELLING_EXPENSES": 5.0,
                            "IS_ADMINISTRATIVE_EXPENSES": 5.0,
                            "CF_OPERATING_CASH_FLOW": 10.0,
                            "CF_CAPITAL_EXPENDITURE": -2.0,
                            "CF_DEPRECIATION_AMORTIZATION": 2.0,
                        }
                    },
                    issuer_id=iid,
                ).with_columns(
                    pl.lit("EXACT_FILING").alias("published_at_basis"),
                    pl.lit(p_avail).alias("published_at"),
                    pl.lit(p_avail).alias("effective_available_at"),
                )
            )
        return pl.concat(rows)

    issuers_df = pl.DataFrame(
        {
            "issuer_id": ["B06"],
            "ticker": ["B06"],
            "accounting_regime": ["CORPORATE"],
            "industry_snapshot_date": [date(2025, 6, 30)],
            "icb_code_level2": ["8600"],
            "icb_code_level3": ["8601"],
        }
    )
    reg_events = pl.DataFrame(
        {
            "issuer_id": ["B06"],
            "event_date": [date(2022, 3, 1)],
            "effective_from": [date(2022, 3, 1)],
            "resolution_date": [date(2022, 12, 1)],
            "event_type": ["CONTROL"],
            "event_stage": ["FIRST_ENTRY"],
        }
    )

    splits = build_pit_two_way_split(
        _mk_q("B06"),
        issuers_df,
        test_start=date(2021, 1, 1),
        test_end=date(2022, 1, 1),
        as_of=date(2026, 11, 26),
        target_mode="REGULATORY_DISTRESS",
        regulatory_events=reg_events,
    )
    test = splits["test"].sort(["fiscal_quarter"])
    # (a) All FY2021 quarters are kept.
    assert test.height == 4
    assert test["fiscal_quarter"].to_list() == [1, 2, 3, 4]
    # (b) The 2025 ICB snapshot must NOT leak into 2021 features.
    assert test["icb_code_level2"].to_list() == [None, None, None, None]
    assert test["icb_code_level3"].to_list() == [None, None, None, None]
    # (c) 12-month future labels are still scored at as_of.
    assert test["distress_target"].to_list() == [1, 1, 1, 1]
    assert test["label_available_at"].to_list() == [
        date(2022, 4, 22),
        date(2022, 7, 23),
        date(2022, 10, 23),
        date(2023, 1, 22),
    ]


def test_b07_sector_z_excludes_self_on_same_availability_date() -> None:
    """T2.6 B-07 site 1: a row's own value must not be in its same-day peer pool.

    LONE files earliest (2022-01-10) so its peer pool is empty -> sector_z_* is None (not 0.0).
    A (10.0) and B (100.0) file the same day (2022-01-25): each one's LOO pool is the other
    issuer plus LONE. A: pool [0.0, 100.0] -> median 50, IQR 50 -> z = (10-50)/(50*0.7413011).
    B: pool [0.0, 10.0] -> median 5, IQR 5 -> z = (100-5)/(5*0.7413011) = 25.6 -> clipped to 5.0.
    Changing A's value 10 -> 20 must not move B's z (still 5.0). On BASE this test FAILS: the
    same-day rows are pooled before z is computed, so LONE gets 0.0 and A/B contaminate each other.
    """
    from finintel.ml.supervised.temporal_split import attach_pit_sector_z_features

    def _mk_frame(a_value: float) -> pl.DataFrame:
        return pl.DataFrame(
            {
                "issuer_id": ["LONE", "A", "B"],
                "accounting_regime": ["CORPORATE"] * 3,
                "statement_scope": ["CONSOLIDATED"] * 3,
                "period_type": ["QUARTER"] * 3,
                "period_end_date": [date(2021, 12, 31)] * 3,
                "fiscal_year": [2021] * 3,
                "fiscal_quarter": [4] * 3,
                "_period_available_at": [
                    date(2022, 1, 10),
                    date(2022, 1, 25),
                    date(2022, 1, 25),
                ],
                "cash_conversion_cycle": [0.0, a_value, 100.0],
                "asset_turnover": [0.0, a_value, 100.0],
                "debt_to_equity": [0.0, a_value, 100.0],
                "ebit_margin": [0.0, a_value, 100.0],
            }
        )

    z_cols = (
        "sector_z_cash_conversion_cycle",
        "sector_z_asset_turnover",
        "sector_z_debt_to_equity",
        "sector_z_ebit_margin",
    )
    out = attach_pit_sector_z_features(_mk_frame(10.0))
    lone = out.filter(pl.col("issuer_id") == "LONE").row(0, named=True)
    row_a = out.filter(pl.col("issuer_id") == "A").row(0, named=True)
    row_b = out.filter(pl.col("issuer_id") == "B").row(0, named=True)
    for z_col in z_cols:
        assert lone[z_col] is None
        assert row_a[z_col] == pytest.approx((10.0 - 50.0) / (50.0 * 0.7413011))
        assert row_b[z_col] == 5.0

    out_moved = attach_pit_sector_z_features(_mk_frame(20.0))
    row_a_moved = out_moved.filter(pl.col("issuer_id") == "A").row(0, named=True)
    row_b_moved = out_moved.filter(pl.col("issuer_id") == "B").row(0, named=True)
    for z_col in z_cols:
        assert row_a_moved[z_col] == pytest.approx((20.0 - 50.0) / (50.0 * 0.7413011))
        assert row_b_moved[z_col] == 5.0

    # Part 2 (regression guard for the B-07 rewrite): an ICB3 code whose rows appear on D1,
    # then NOT on D2, then again on D3 must keep its D1 prior peers. The D3 row (code 111,
    # value 5.0) has ICB3 pool [1..9] + its own 5.0; leave-one-out median 5 -> z = 0.0.
    # (An implementation that rebuilds the prior pool from only the current date group loses
    # the D1 peers and falls back to the all-pool z of about -0.68.)
    icb_specs = (
        [
            ("111", v, date(2022, 1, 10))
            for v in (1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0)
        ]
        + [
            ("222", v, date(2022, 1, 15))
            for v in (101.0, 102.0, 103.0, 104.0, 105.0, 106.0, 107.0, 108.0, 109.0)
        ]
        + [("111", 5.0, date(2022, 1, 20))]
    )
    frame_icb = pl.DataFrame(
        {
            "issuer_id": [f"I{i:02d}" for i in range(len(icb_specs))],
            "accounting_regime": ["CORPORATE"] * len(icb_specs),
            "statement_scope": ["CONSOLIDATED"] * len(icb_specs),
            "period_type": ["QUARTER"] * len(icb_specs),
            "period_end_date": [date(2021, 12, 31)] * len(icb_specs),
            "fiscal_year": [2021] * len(icb_specs),
            "fiscal_quarter": [4] * len(icb_specs),
            "_period_available_at": [spec[2] for spec in icb_specs],
            "cash_conversion_cycle": [spec[1] for spec in icb_specs],
            "asset_turnover": [spec[1] for spec in icb_specs],
            "debt_to_equity": [spec[1] for spec in icb_specs],
            "ebit_margin": [spec[1] for spec in icb_specs],
            "icb_code_level2": [spec[0][:2] for spec in icb_specs],
            "icb_code_level3": [spec[0] for spec in icb_specs],
        }
    )
    out_icb = attach_pit_sector_z_features(frame_icb, mode="PIT_ICB")
    late_row = out_icb.filter(pl.col("issuer_id") == "I18").row(0, named=True)
    for z_col in z_cols:
        assert late_row[z_col] == pytest.approx(0.0, abs=1e-9)


def test_b07_asset_size_pct_excludes_self_on_same_availability_date() -> None:
    """T2.6 B-07 site 2: a row's own issuer must not be in its same-day peer pool.

    Part 1 (brief construction): LONE files earliest -> 50.0; A (10.0) and B (100.0) file the
    same day -> 0.0 / 100.0; changing A 10 -> 20 leaves B at 100.0. NOTE: for distinct issuers
    the percentile value is algebraically invariant to self-inclusion (the buggy
    100*(avg_rank-1)/(count-1) over the pool-including-self equals the leave-one-out
    fraction-below over peers, ties included), so Part 1 alone passes on BASE too -- it pins
    the specified values, not the mechanism.
    Part 2 (discriminating case): issuer X has TWO rows on the same date (40.0, 60.0) with
    priors P1=10.0, P2=90.0. Leave-one-ISSUER-out gives both X rows 50.0 (peers [10.0, 90.0]);
    the BASE code gives 33.33 / 66.67 because X's sibling row stays in the pool. This part
    makes the test FAIL on BASE (RED) and PASS after the fix.
    """
    from finintel.analytics.intermediates import (
        _compute_pit_cross_sectional_asset_size_pct,
    )

    asset_group = [
        "accounting_regime",
        "statement_scope",
        "period_type",
        "period_end_date",
        "fiscal_year",
        "fiscal_quarter",
    ]

    def _mk_frame(
        issuers: list[str], assets: list[float], avails: list[date]
    ) -> pl.DataFrame:
        return pl.DataFrame(
            {
                "issuer_id": issuers,
                "accounting_regime": ["CORPORATE"] * len(issuers),
                "statement_scope": ["CONSOLIDATED"] * len(issuers),
                "period_type": ["QUARTER"] * len(issuers),
                "period_end_date": [date(2021, 12, 31)] * len(issuers),
                "fiscal_year": [2021] * len(issuers),
                "fiscal_quarter": [4] * len(issuers),
                "_period_available_at": avails,
                "BS_TOTAL_ASSETS": assets,
            }
        )

    # Part 1: brief construction.
    frame = _mk_frame(
        ["LONE", "A", "B"],
        [50.0, 10.0, 100.0],
        [date(2022, 1, 10), date(2022, 1, 25), date(2022, 1, 25)],
    )
    pct = _compute_pit_cross_sectional_asset_size_pct(
        frame, pl.col("BS_TOTAL_ASSETS").cast(pl.Float64), asset_group
    ).to_list()
    assert pct == [50.0, 0.0, 100.0]
    frame_moved = _mk_frame(
        ["LONE", "A", "B"],
        [50.0, 20.0, 100.0],
        [date(2022, 1, 10), date(2022, 1, 25), date(2022, 1, 25)],
    )
    pct_moved = _compute_pit_cross_sectional_asset_size_pct(
        frame_moved, pl.col("BS_TOTAL_ASSETS").cast(pl.Float64), asset_group
    ).to_list()
    assert pct_moved == [50.0, 0.0, 100.0]

    # Part 2: duplicate-issuer discriminator (one issuer, two rows, same date).
    frame_dup = _mk_frame(
        ["P1", "P2", "X", "X"],
        [10.0, 90.0, 40.0, 60.0],
        [
            date(2022, 1, 10),
            date(2022, 1, 11),
            date(2022, 1, 25),
            date(2022, 1, 25),
        ],
    )
    pct_dup = _compute_pit_cross_sectional_asset_size_pct(
        frame_dup, pl.col("BS_TOTAL_ASSETS").cast(pl.Float64), asset_group
    ).to_list()
    assert pct_dup == [50.0, 100.0, 50.0, 50.0]


def test_b06_three_way_test_fold_features_isolated_from_future_years() -> None:
    """T2.6 fix loop F1: B-06 also applies to the 3-way legacy branch of build_pit_ml_splits.

    Same fixture shape as test_b06_... but through build_pit_ml_splits with
    validation_start set: test features must be materialized at
    min(as_of, test_end + 120d) = 2022-05-01, so the 2025 ICB snapshot stays out
    of the FY2021 test rows, while labels are still scored at as_of
    (distress_target=1, label_available_at = a_t + 365d). On FIX_BASE this test
    FAILS: the 3-way branch materializes test at as_of, so icb_code_level2 is
    ['8600' x 4] on all FY2021 rows (adjudicator probe P1a).
    """
    from finintel.ml.supervised.temporal_split import build_pit_ml_splits
    from tests.unit.test_layer4_analytics import facts

    def _mk_q(iid: str) -> pl.DataFrame:
        rows = []
        for q in (1, 2, 3, 4):
            p_avail = date(2021, q * 3, 28) + timedelta(days=25)
            rows.append(
                facts(
                    {
                        (2021, q): {
                            "BS_TOTAL_ASSETS": 100.0,
                            "BS_TOTAL_EQUITY": 50.0,
                            "BS_MINORITY_INTEREST": 0.0,
                            "BS_TOTAL_LIABILITIES": 50.0,
                            "BS_CURRENT_ASSETS": 40.0,
                            "BS_CURRENT_LIABILITIES": 20.0,
                            "BS_CASH_AND_EQUIVALENTS": 10.0,
                            "BS_SHORT_TERM_BORROWINGS": 10.0,
                            "BS_LONG_TERM_BORROWINGS": 10.0,
                            "BS_RETAINED_EARNINGS": 10.0,
                            "BS_INVENTORIES": 10.0,
                            "BS_TRADE_RECEIVABLES_ST": 10.0,
                            "BS_TRADE_PAYABLES_ST": 10.0,
                            "BS_TANGIBLE_FIXED_ASSETS": 30.0,
                            "IS_NET_REVENUE": 100.0,
                            "IS_COST_OF_GOODS_SOLD": 80.0,
                            "IS_GROSS_PROFIT": 20.0,
                            "IS_OPERATING_PROFIT": 10.0,
                            "IS_PROFIT_BEFORE_TAX": 10.0,
                            "IS_INTEREST_EXPENSE": 1.0,
                            "IS_CURRENT_INCOME_TAX": 1.0,
                            "IS_DEFERRED_INCOME_TAX": 0.0,
                            "IS_NET_INCOME": 8.0,
                            "IS_NET_INCOME_PARENT": 8.0,
                            "IS_SELLING_EXPENSES": 5.0,
                            "IS_ADMINISTRATIVE_EXPENSES": 5.0,
                            "CF_OPERATING_CASH_FLOW": 10.0,
                            "CF_CAPITAL_EXPENDITURE": -2.0,
                            "CF_DEPRECIATION_AMORTIZATION": 2.0,
                        }
                    },
                    issuer_id=iid,
                ).with_columns(
                    pl.lit("EXACT_FILING").alias("published_at_basis"),
                    pl.lit(p_avail).alias("published_at"),
                    pl.lit(p_avail).alias("effective_available_at"),
                )
            )
        return pl.concat(rows)

    issuers_df = pl.DataFrame(
        {
            "issuer_id": ["B06"],
            "ticker": ["B06"],
            "accounting_regime": ["CORPORATE"],
            "industry_snapshot_date": [date(2025, 6, 30)],
            "icb_code_level2": ["8600"],
            "icb_code_level3": ["8601"],
        }
    )
    reg_events = pl.DataFrame(
        {
            "issuer_id": ["B06"],
            "event_date": [date(2022, 3, 1)],
            "effective_from": [date(2022, 3, 1)],
            "resolution_date": [date(2022, 12, 1)],
            "event_type": ["CONTROL"],
            "event_stage": ["FIRST_ENTRY"],
        }
    )

    splits = build_pit_ml_splits(
        _mk_q("B06"),
        issuers_df,
        validation_start=date(2020, 1, 1),
        test_start=date(2021, 1, 1),
        test_end=date(2022, 1, 1),
        as_of=date(2026, 11, 26),
        target_mode="REGULATORY_DISTRESS",
        regulatory_events=reg_events,
    )
    test = splits["test"].sort(["fiscal_quarter"])
    # (a) All FY2021 quarters are kept.
    assert test.height == 4
    assert test["fiscal_quarter"].to_list() == [1, 2, 3, 4]
    # (b) The 2025 ICB snapshot must NOT leak into 2021 features.
    assert test["icb_code_level2"].to_list() == [None, None, None, None]
    assert test["icb_code_level3"].to_list() == [None, None, None, None]
    # (c) 12-month future labels are still scored at as_of.
    assert test["distress_target"].to_list() == [1, 1, 1, 1]
    assert test["label_available_at"].to_list() == [
        date(2022, 4, 22),
        date(2022, 7, 23),
        date(2022, 10, 23),
        date(2023, 1, 22),
    ]


def test_b06_three_way_without_test_end_keeps_as_of_materialization() -> None:
    """T2.6 fix loop F1 (C2 pin): 3-way + test_end=None + historical as_of still
    materializes test at as_of -- documented live behavior, NOT a defect.

    Without test_end there is no fold boundary to cut at, and the production
    retrain path (validation_start set, as_of = today, test_end=None) depends on
    it. Callers wanting PIT isolation in the 3-way path must pass test_end (then
    F1 applies the cutoff). This test pins the live behavior so a future change
    cannot silently break retrain.
    """
    from finintel.ml.supervised.temporal_split import build_pit_ml_splits
    from tests.unit.test_layer4_analytics import facts

    def _mk_q(iid: str) -> pl.DataFrame:
        rows = []
        for q in (1, 2, 3, 4):
            p_avail = date(2021, q * 3, 28) + timedelta(days=25)
            rows.append(
                facts(
                    {
                        (2021, q): {
                            "BS_TOTAL_ASSETS": 100.0,
                            "BS_TOTAL_EQUITY": 50.0,
                            "BS_MINORITY_INTEREST": 0.0,
                            "BS_TOTAL_LIABILITIES": 50.0,
                            "BS_CURRENT_ASSETS": 40.0,
                            "BS_CURRENT_LIABILITIES": 20.0,
                            "BS_CASH_AND_EQUIVALENTS": 10.0,
                            "BS_SHORT_TERM_BORROWINGS": 10.0,
                            "BS_LONG_TERM_BORROWINGS": 10.0,
                            "BS_RETAINED_EARNINGS": 10.0,
                            "BS_INVENTORIES": 10.0,
                            "BS_TRADE_RECEIVABLES_ST": 10.0,
                            "BS_TRADE_PAYABLES_ST": 10.0,
                            "BS_TANGIBLE_FIXED_ASSETS": 30.0,
                            "IS_NET_REVENUE": 100.0,
                            "IS_COST_OF_GOODS_SOLD": 80.0,
                            "IS_GROSS_PROFIT": 20.0,
                            "IS_OPERATING_PROFIT": 10.0,
                            "IS_PROFIT_BEFORE_TAX": 10.0,
                            "IS_INTEREST_EXPENSE": 1.0,
                            "IS_CURRENT_INCOME_TAX": 1.0,
                            "IS_DEFERRED_INCOME_TAX": 0.0,
                            "IS_NET_INCOME": 8.0,
                            "IS_NET_INCOME_PARENT": 8.0,
                            "IS_SELLING_EXPENSES": 5.0,
                            "IS_ADMINISTRATIVE_EXPENSES": 5.0,
                            "CF_OPERATING_CASH_FLOW": 10.0,
                            "CF_CAPITAL_EXPENDITURE": -2.0,
                            "CF_DEPRECIATION_AMORTIZATION": 2.0,
                        }
                    },
                    issuer_id=iid,
                ).with_columns(
                    pl.lit("EXACT_FILING").alias("published_at_basis"),
                    pl.lit(p_avail).alias("published_at"),
                    pl.lit(p_avail).alias("effective_available_at"),
                )
            )
        return pl.concat(rows)

    issuers_df = pl.DataFrame(
        {
            "issuer_id": ["B06"],
            "ticker": ["B06"],
            "accounting_regime": ["CORPORATE"],
            "industry_snapshot_date": [date(2025, 6, 30)],
            "icb_code_level2": ["8600"],
            "icb_code_level3": ["8601"],
        }
    )
    reg_events = pl.DataFrame(
        {
            "issuer_id": ["B06"],
            "event_date": [date(2022, 3, 1)],
            "effective_from": [date(2022, 3, 1)],
            "resolution_date": [date(2022, 12, 1)],
            "event_type": ["CONTROL"],
            "event_stage": ["FIRST_ENTRY"],
        }
    )

    splits = build_pit_ml_splits(
        _mk_q("B06"),
        issuers_df,
        validation_start=date(2020, 1, 1),
        test_start=date(2021, 1, 1),
        test_end=None,
        as_of=date(2026, 11, 26),
        target_mode="REGULATORY_DISTRESS",
        regulatory_events=reg_events,
    )
    test = splits["test"].sort(["fiscal_quarter"])
    assert test.height == 4
    assert test["icb_code_level2"].to_list() == ["8600"] * 4
    assert test["icb_code_level3"].to_list() == ["8601"] * 4


def test_b07_icb3_minimum_size_boundary_eight_falls_back_nine_uses_icb3() -> None:
    """T2.6 fix loop F2: the ICB3 >= 8 threshold counts LEAVE-ONE-OUT peers only.

    An ICB3 cohort of exactly 8 members incl. self (LOO 7) MUST fall back to the
    ICB2 pool; exactly 9 (LOO 8) MUST use the ICB3 pool. Pool values are chosen
    so the ICB3 z and the fallback z differ observably (asserted below). On
    pre-T2.6 BASE the 8-member case FAILS (the threshold counted self: 8 >= 8
    used ICB3), and under the >= 8 -> >= 7 mutation it FAILS too (LOO 7 >= 7
    uses ICB3).
    """
    from finintel.ml.supervised.temporal_split import attach_pit_sector_z_features

    def _expected_loo_z(value: float, pool: list[float]) -> float:
        loo = list(pool)
        loo.remove(value)
        arr = np.asarray(sorted(loo), dtype=np.float64)
        q25, med, q75 = np.quantile(arr, [0.25, 0.50, 0.75], method="linear")
        scale = max(float(q75 - q25) * 0.7413011, 1e-6)
        return float(np.clip((value - float(med)) / scale, -5.0, 5.0))

    def _mk_frame(specs: list[tuple[str, str, str, float]]) -> pl.DataFrame:
        # specs: (issuer_id, icb2, icb3, value); one cohort, one availability date.
        return pl.DataFrame(
            {
                "issuer_id": [s[0] for s in specs],
                "accounting_regime": ["CORPORATE"] * len(specs),
                "statement_scope": ["CONSOLIDATED"] * len(specs),
                "period_type": ["QUARTER"] * len(specs),
                "period_end_date": [date(2021, 12, 31)] * len(specs),
                "fiscal_year": [2021] * len(specs),
                "fiscal_quarter": [4] * len(specs),
                "_period_available_at": [date(2022, 1, 25)] * len(specs),
                "cash_conversion_cycle": [s[3] for s in specs],
                "asset_turnover": [s[3] for s in specs],
                "debt_to_equity": [s[3] for s in specs],
                "ebit_margin": [s[3] for s in specs],
                "icb_code_level2": [s[1] for s in specs],
                "icb_code_level3": [s[2] for s in specs],
            }
        )

    # Exactly 8 in ICB3 "111" (LOO 7 < 8): probe 5.0 must use the ICB2 pool
    # [1..8, 101..109] minus self, NOT the ICB3 pool [1..8] minus self.
    frame8 = _mk_frame(
        [(f"A{i}", "11", "111", float(i)) for i in range(1, 9)]
        + [(f"B{i}", "11", "222", float(100 + i)) for i in range(1, 10)]
    )
    out8 = attach_pit_sector_z_features(frame8, mode="PIT_ICB")
    probe8 = out8.filter(pl.col("issuer_id") == "A5").row(0, named=True)
    icb2_pool = [float(i) for i in range(1, 9)] + [float(100 + i) for i in range(1, 10)]
    icb3_pool = [float(i) for i in range(1, 9)]
    expected_fallback = _expected_loo_z(5.0, icb2_pool)
    expected_icb3 = _expected_loo_z(5.0, icb3_pool)
    assert abs(expected_fallback - expected_icb3) > 0.5  # pools differ observably
    assert probe8["sector_z_cash_conversion_cycle"] == pytest.approx(expected_fallback)

    # Exactly 9 in ICB3 "111" (LOO 8 >= 8): probe 5.0 must use the ICB3 pool.
    frame9 = _mk_frame(
        [(f"A{i}", "11", "111", float(i)) for i in range(1, 10)]
        + [(f"B{i}", "11", "222", float(100 + i)) for i in range(1, 10)]
    )
    out9 = attach_pit_sector_z_features(frame9, mode="PIT_ICB")
    probe9 = out9.filter(pl.col("issuer_id") == "A5").row(0, named=True)
    icb3_pool9 = [float(i) for i in range(1, 10)]
    assert probe9["sector_z_cash_conversion_cycle"] == pytest.approx(
        _expected_loo_z(5.0, icb3_pool9)
    )


def test_b07_icb2_minimum_size_boundary_five_falls_back_six_uses_icb2() -> None:
    """T2.6 fix loop F2: the ICB2 >= 5 threshold counts LEAVE-ONE-OUT peers only.

    An ICB2 cohort of exactly 5 members incl. self (LOO 4) MUST fall back to the
    all-pool; exactly 6 (LOO 5) MUST use the ICB2 pool. The ICB3 cohorts stay
    below 8 members in both cases so ICB3 is never selected. On pre-T2.6 BASE the
    5-member case FAILS (the threshold counted self: 5 >= 5 used ICB2), and under
    the >= 5 -> >= 4 mutation it FAILS too (LOO 4 >= 4 uses ICB2).
    """
    from finintel.ml.supervised.temporal_split import attach_pit_sector_z_features

    def _expected_loo_z(value: float, pool: list[float]) -> float:
        loo = list(pool)
        loo.remove(value)
        arr = np.asarray(sorted(loo), dtype=np.float64)
        q25, med, q75 = np.quantile(arr, [0.25, 0.50, 0.75], method="linear")
        scale = max(float(q75 - q25) * 0.7413011, 1e-6)
        return float(np.clip((value - float(med)) / scale, -5.0, 5.0))

    def _mk_frame(specs: list[tuple[str, str, str, float]]) -> pl.DataFrame:
        # specs: (issuer_id, icb2, icb3, value); one cohort, one availability date.
        return pl.DataFrame(
            {
                "issuer_id": [s[0] for s in specs],
                "accounting_regime": ["CORPORATE"] * len(specs),
                "statement_scope": ["CONSOLIDATED"] * len(specs),
                "period_type": ["QUARTER"] * len(specs),
                "period_end_date": [date(2021, 12, 31)] * len(specs),
                "fiscal_year": [2021] * len(specs),
                "fiscal_quarter": [4] * len(specs),
                "_period_available_at": [date(2022, 1, 25)] * len(specs),
                "cash_conversion_cycle": [s[3] for s in specs],
                "asset_turnover": [s[3] for s in specs],
                "debt_to_equity": [s[3] for s in specs],
                "ebit_margin": [s[3] for s in specs],
                "icb_code_level2": [s[1] for s in specs],
                "icb_code_level3": [s[2] for s in specs],
            }
        )

    # Exactly 5 in ICB2 "33" (LOO 4 < 5): probe 3.0 must use the all-pool
    # [1..5, 101..105] minus self, NOT the ICB2 pool [1..5] minus self.
    frame5 = _mk_frame(
        [(f"A{i}", "33", "333", float(i)) for i in range(1, 6)]
        + [(f"B{i}", "44", "444", float(100 + i)) for i in range(1, 6)]
    )
    out5 = attach_pit_sector_z_features(frame5, mode="PIT_ICB")
    probe5 = out5.filter(pl.col("issuer_id") == "A3").row(0, named=True)
    all_pool = [float(i) for i in range(1, 6)] + [float(100 + i) for i in range(1, 6)]
    icb2_pool = [float(i) for i in range(1, 6)]
    expected_fallback = _expected_loo_z(3.0, all_pool)
    expected_icb2 = _expected_loo_z(3.0, icb2_pool)
    assert abs(expected_fallback - expected_icb2) > 0.5  # pools differ observably
    assert probe5["sector_z_cash_conversion_cycle"] == pytest.approx(expected_fallback)

    # Exactly 6 in ICB2 "33" (LOO 5 >= 5): probe 3.0 must use the ICB2 pool.
    frame6 = _mk_frame(
        [(f"A{i}", "33", "333", float(i)) for i in range(1, 7)]
        + [(f"B{i}", "44", "444", float(100 + i)) for i in range(1, 7)]
    )
    out6 = attach_pit_sector_z_features(frame6, mode="PIT_ICB")
    probe6 = out6.filter(pl.col("issuer_id") == "A3").row(0, named=True)
    icb2_pool6 = [float(i) for i in range(1, 7)]
    assert probe6["sector_z_cash_conversion_cycle"] == pytest.approx(
        _expected_loo_z(3.0, icb2_pool6)
    )


def test_quantiles_after_removal_rejects_less_than_two_element_pool() -> None:
    """T2.6 fix loop F4: _quantiles_after_removal fails closed on a < 2-element pool.

    With fewer than 2 elements the shortened array is empty and quantiles are
    undefined; the old code raised a bare IndexError. The guard raises ValueError
    with a clear message. A 2-element pool still works (the single remaining
    element is returned for all three quantiles).
    """
    from finintel.ml.supervised.temporal_split import _quantiles_after_removal

    with pytest.raises(ValueError):
        _quantiles_after_removal(np.array([5.0]), 0)
    with pytest.raises(ValueError):
        _quantiles_after_removal(np.array([5.0]), 1)
    with pytest.raises(ValueError):
        _quantiles_after_removal(np.array([], dtype=np.float64), 0)
    assert _quantiles_after_removal(np.array([1.0, 2.0]), 0) == (2.0, 2.0, 2.0)
    assert _quantiles_after_removal(np.array([1.0, 2.0]), 1) == (1.0, 1.0, 1.0)


def test_leave_one_out_z_raises_when_value_not_in_pool() -> None:
    """T2.6 fix loop F5: _compute_leave_one_out_z fails closed when the value is
    not in the pool, instead of silently returning the full-pool (self-included) z.

    The branch is unreachable from all 3 call sites (the row always contributed
    its value), but if it were ever reached the old fallback returned B-07's exact
    failure mode. Reachable behavior is unchanged: a lone value returns None and
    a normal leave-one-out z is still computed.
    """
    from finintel.ml.supervised.temporal_split import _compute_leave_one_out_z

    with pytest.raises(ContractViolationError):
        _compute_leave_one_out_z(99.0, np.array([1.0, 2.0, 3.0]))
    assert _compute_leave_one_out_z(5.0, np.array([5.0])) is None
    assert _compute_leave_one_out_z(5.0, np.array([1.0, 5.0, 9.0])) == pytest.approx(
        0.0
    )


def test_mode_b_continuation_marks_already_distressed_without_creating_positive_onset() -> (
    None
):
    """T1.2: a CONTINUATION stage never creates a y=1 onset but still marks already-distressed."""
    cont_events = pl.DataFrame(
        {
            "issuer_id": ["ABC"],
            "event_date": [date(2022, 5, 1)],
            "event_type": ["TRADING_RESTRICTION"],
            "event_stage": ["CONTINUATION"],
            "resolution_date": [None],
        },
        schema={
            "issuer_id": pl.String,
            "event_date": pl.Date,
            "event_type": pl.String,
            "event_stage": pl.String,
            "resolution_date": pl.Date,
        },
    )
    out = build_distress_targets(
        _periods(),
        mode="REGULATORY_DISTRESS",
        as_of=date(2023, 12, 31),
        regulatory_events=cont_events,
    )
    # Quarter before the event, inside the 365-day horizon: no fake onset,
    # and not yet already distressed (the event is not public at a_t).
    q3_2021 = out.filter(
        (pl.col("fiscal_year") == 2021) & (pl.col("fiscal_quarter") == 3)
    ).row(0, named=True)
    assert q3_2021["distress_target"] == 0
    assert q3_2021["already_distressed_at_t"] is False
    # Quarter after the event: the open CONTINUATION interval marks the
    # issuer already distressed (excluded from the onset set).
    q2_2022 = out.filter(
        (pl.col("fiscal_year") == 2022) & (pl.col("fiscal_quarter") == 2)
    ).row(0, named=True)
    assert q2_2022["already_distressed_at_t"] is True
    assert q2_2022["distress_target"] == 0


def test_evaluate_per_event_type_recall_breaks_down_positive_hits() -> None:
    """T1.5: per-event-type recall breaks down OOS positive hits by causing event.

    Fixture (real data, no mocks): the 30-issuer real panel, 2-way purged
    split test_start=2025-01-01, model trained on the pre-2025 train fold
    (BASE_FEATURES, min_unique_positive_issuers=2 — same fixture as
    test_ml06). The 2025 test fold holds exactly ONE positive onset:
    TTF 2025-Q3 (a_t 2025-10-30), a CONTROL FIRST_ENTRY. The deterministic
    baselines (Altman Z'' and Logit) catch it at their OOF-frozen F2
    thresholds (hits=1, recall=1.0). For XGBoost (subsample=0.75,
    colsample_bytree=0.7, random_state=42), C++ STL RNG distributions
    diverge across GCC libstdc++ (Linux: ~0.0643 < ~0.0981 -> miss) and
    MSVC STL (Windows: ~0.1557 >= ~0.0978 -> hit), with both probabilities
    strictly below 0.5. Rather than pinning the Linux-only miss outcome,
    this test verifies exact parity between XGBoost's real calibrated
    probability and its frozen F2 threshold, asserts 0 < prob < 0.5 (so a
    hardcoded 0.5 threshold fails), and pins both miss (threshold = prob +
    1e-4 -> hit=0) and exact >= boundary hit (threshold = prob -> hit=1)
    deterministically across OSes via dataclasses.replace.
    """
    import dataclasses

    from tests.real_financial import SOURCE, real_ml_panel

    from finintel.ml.supervised.temporal_split import purged_two_way_split
    from finintel.ml.supervised.train import (
        BASE_FEATURES,
        evaluate_per_event_type_recall,
        score_distress_model,
        train_distress_model,
    )

    panel = real_ml_panel().filter(
        (pl.col("taxonomy_version") == "VAS_TT200_2014")
        & pl.col("distress_target").is_not_null()
    )
    two_way = purged_two_way_split(
        panel,
        test_start=date(2025, 1, 1),
        test_end=date(2026, 1, 1),
        require_exact_filing=True,
    )
    trained = train_distress_model(
        two_way["train"],
        validation=None,
        features=BASE_FEATURES,
        min_unique_positive_issuers=2,
    )
    regulatory = pl.read_parquet(SOURCE / "regulatory_ledger/regulatory_events.parquet")
    result = evaluate_per_event_type_recall(trained, two_way["test"], regulatory)

    # Totals pin the fold preparation: 1 positive, all common, attributed.
    assert result["total_positive_count"] == 1
    assert result["common_positive_count"] == 1
    assert result["attributed_positive_count"] == 1
    assert result["unattributed_positive_count"] == 0

    per_type = result["per_event_type"]
    assert set(per_type) == {
        "CONTROL",
        "TRADING_RESTRICTION",
        "SUSPENSION",
        "FORCED_DELISTING",
        "ADVERSE_OR_DISCLAIMER_AUDIT",
    }
    scored = score_distress_model(trained, two_way["test"])
    ttf_scored = scored.filter(
        (pl.col("issuer_id") == "TTF")
        & (pl.col("period_end_date") == date(2025, 9, 30))
    )
    assert ttf_scored.height == 1
    ttf_xgb_prob = float(ttf_scored["calibrated_distress_prob"].item())
    assert 0.0 < ttf_xgb_prob < 0.5
    expected_xgb_hit = int(ttf_xgb_prob >= trained.f2_thresholds["XGBoost"])

    control = per_type["CONTROL"]
    assert control["support"] == 1
    assert control["hits"]["Baseline_1_AltmanZ"] == 1
    assert control["hits"]["Baseline_2_Logit"] == 1
    assert control["hits"]["XGBoost"] == expected_xgb_hit
    assert control["recall"]["Baseline_1_AltmanZ"] == pytest.approx(1.0)
    assert control["recall"]["Baseline_2_Logit"] == pytest.approx(1.0)
    assert control["recall"]["XGBoost"] == pytest.approx(float(expected_xgb_hit))
    for event_type in (
        "TRADING_RESTRICTION",
        "SUSPENSION",
        "FORCED_DELISTING",
        "ADVERSE_OR_DISCLAIMER_AUDIT",
    ):
        assert per_type[event_type]["support"] == 0
        assert per_type[event_type]["hits"] == {
            "Baseline_1_AltmanZ": 0,
            "Baseline_2_Logit": 0,
            "XGBoost": 0,
        }
        assert per_type[event_type]["recall"] == {
            "Baseline_1_AltmanZ": None,
            "Baseline_2_Logit": None,
            "XGBoost": None,
        }

    # Deterministic cross-OS boundary assertions on the real trained model:
    # verify both strict miss (threshold > score) and exact >= boundary hit.
    trained_above = dataclasses.replace(
        trained,
        f2_thresholds={**trained.f2_thresholds, "XGBoost": ttf_xgb_prob + 1e-4},
    )
    miss_control = evaluate_per_event_type_recall(
        trained_above, two_way["test"], regulatory
    )["per_event_type"]["CONTROL"]
    assert miss_control["hits"]["Baseline_1_AltmanZ"] == 1
    assert miss_control["hits"]["Baseline_2_Logit"] == 1
    assert miss_control["hits"]["XGBoost"] == 0
    assert miss_control["recall"]["XGBoost"] == pytest.approx(0.0)

    trained_at = dataclasses.replace(
        trained,
        f2_thresholds={**trained.f2_thresholds, "XGBoost": ttf_xgb_prob},
    )
    hit_control = evaluate_per_event_type_recall(
        trained_at, two_way["test"], regulatory
    )["per_event_type"]["CONTROL"]
    assert hit_control["hits"]["Baseline_1_AltmanZ"] == 1
    assert hit_control["hits"]["Baseline_2_Logit"] == 1
    assert hit_control["hits"]["XGBoost"] == 1
    assert hit_control["recall"]["XGBoost"] == pytest.approx(1.0)

    # Fail-closed edges: no regulatory events, and an empty fold.
    with pytest.raises(ContractViolationError, match="regulatory_events"):
        evaluate_per_event_type_recall(trained, two_way["test"], None)
    empty = evaluate_per_event_type_recall(trained, two_way["test"].head(0), regulatory)
    assert empty["total_positive_count"] == 0
    assert empty["common_positive_count"] == 0
    assert all(
        entry["support"] == 0
        and entry["recall"]
        == {
            "Baseline_1_AltmanZ": None,
            "Baseline_2_Logit": None,
            "XGBoost": None,
        }
        for entry in empty["per_event_type"].values()
    )


def _t1_5_train_real_fold() -> tuple[Any, Any, Any]:
    """Shared T1.5 fixture: train on the real 30-issuer panel's pre-2025 fold.

    Returns ``(trained, test_fold, regulatory_ledger)`` — the same fixture as
    test_evaluate_per_event_type_recall_breaks_down_positive_hits (one
    positive onset: TTF 2025-Q3, a CONTROL FIRST_ENTRY).
    """
    from tests.real_financial import SOURCE, real_ml_panel

    from finintel.ml.supervised.temporal_split import purged_two_way_split
    from finintel.ml.supervised.train import BASE_FEATURES, train_distress_model

    panel = real_ml_panel().filter(
        (pl.col("taxonomy_version") == "VAS_TT200_2014")
        & pl.col("distress_target").is_not_null()
    )
    two_way = purged_two_way_split(
        panel,
        test_start=date(2025, 1, 1),
        test_end=date(2026, 1, 1),
        require_exact_filing=True,
    )
    trained = train_distress_model(
        two_way["train"],
        validation=None,
        features=BASE_FEATURES,
        min_unique_positive_issuers=2,
    )
    regulatory = pl.read_parquet(SOURCE / "regulatory_ledger/regulatory_events.parquet")
    return trained, two_way["test"], regulatory


def test_t1_5_unattributed_positive_when_ledger_misses_first_entry() -> None:
    """T1.5 Fix 3a (B-M2): a positive with no FIRST_ENTRY event is unattributed.

    The ledger with every TTF FIRST_ENTRY event removed leaves the single
    2025 positive (TTF 2025-Q3) with nothing to attribute to: attributed 0,
    unattributed 1, CONTROL support 0 — never silently assigned.
    """
    from finintel.ml.supervised.train import evaluate_per_event_type_recall

    trained, test_fold, regulatory = _t1_5_train_real_fold()
    ledger_without_ttf = regulatory.filter(
        ~((pl.col("issuer_id") == "TTF") & (pl.col("event_stage") == "FIRST_ENTRY"))
    )
    result = evaluate_per_event_type_recall(trained, test_fold, ledger_without_ttf)

    assert result["total_positive_count"] == 1
    assert result["common_positive_count"] == 1
    assert result["attributed_positive_count"] == 0
    assert result["unattributed_positive_count"] == 1
    assert result["per_event_type"]["CONTROL"]["support"] == 0
    assert all(
        entry["support"] == 0
        and entry["recall"]
        == {
            "Baseline_1_AltmanZ": None,
            "Baseline_2_Logit": None,
            "XGBoost": None,
        }
        for entry in result["per_event_type"].values()
    )


def test_t1_5_unsupported_first_entry_type_raises_contract_violation() -> None:
    """T1.5 Fix 3b (B-M2): an out-of-vocabulary FIRST_ENTRY type fails closed.

    Rewriting TTF's FIRST_ENTRY event type to RESOLUTION (outside the five
    Port 1 types) must raise ContractViolationError — never silently fold the
    positive into another type's support.
    """
    from finintel.ml.supervised.train import evaluate_per_event_type_recall

    trained, test_fold, regulatory = _t1_5_train_real_fold()
    ledger_bad_type = regulatory.with_columns(
        pl.when(
            (pl.col("issuer_id") == "TTF") & (pl.col("event_stage") == "FIRST_ENTRY")
        )
        .then(pl.lit("RESOLUTION"))
        .otherwise(pl.col("event_type"))
        .alias("event_type")
    )
    with pytest.raises(ContractViolationError, match="unsupported"):
        evaluate_per_event_type_recall(trained, test_fold, ledger_bad_type)


def test_t1_5_row_idx_collision_in_test_fold_does_not_break_helper() -> None:
    """T1.5 Fix 4 (B-M3): a test fold already carrying _row_idx must not fail.

    ``_row_idx`` is used as a staging column elsewhere in-repo, so a future
    caller can hand this helper a frame that already carries it. Before the
    fix, ``with_row_index("_row_idx")`` raised DuplicateError; after the
    fix (namespaced staging column) the helper returns the exact same
    payload as the unstaged test fold for the TTF 2025-Q3 CONTROL onset.
    """
    from finintel.ml.supervised.train import (
        evaluate_per_event_type_recall,
        score_distress_model,
    )

    trained, test_fold, regulatory = _t1_5_train_real_fold()
    baseline = evaluate_per_event_type_recall(trained, test_fold, regulatory)
    staged = test_fold.with_columns(pl.lit(999).alias("_row_idx"))
    result = evaluate_per_event_type_recall(trained, staged, regulatory)

    assert result == baseline
    assert result["total_positive_count"] == 1
    assert result["common_positive_count"] == 1
    assert result["attributed_positive_count"] == 1
    assert result["unattributed_positive_count"] == 0
    control = result["per_event_type"]["CONTROL"]
    assert control["support"] == 1
    assert control["hits"]["Baseline_1_AltmanZ"] == 1
    assert control["hits"]["Baseline_2_Logit"] == 1

    ttf_scored = score_distress_model(trained, test_fold).filter(
        (pl.col("issuer_id") == "TTF")
        & (pl.col("period_end_date") == date(2025, 9, 30))
    )
    assert ttf_scored.height == 1
    ttf_xgb_prob = float(ttf_scored["calibrated_distress_prob"].item())
    expected_xgb_hit = int(ttf_xgb_prob >= trained.f2_thresholds["XGBoost"])
    assert control["hits"]["XGBoost"] == expected_xgb_hit
    assert control["recall"]["XGBoost"] == pytest.approx(float(expected_xgb_hit))


def test_compute_calibration_ece_perfect_and_twofold_overpredict() -> None:
    """T3.2 (B-10): binned ECE is 0.0 on perfectly calibrated probs and
    detects a fixed 2x over-prediction (ratio 2.0, ECE > 0).

    Perfect case: predicted prob equals the label on every row, so every
    bin's mean prediction equals its empirical rate. 2x case: mean
    predicted 0.5 against a 0.25 event rate (pattern [0.4, 0.4, 0.4, 0.8]
    over [0, 0, 0, 1], repeated): uniform ECE is exactly 0.75*|0.4-0|
    + 0.25*|0.8-1| = 0.35. The quantile edges collapse to the two distinct
    probs, so there is a single quantile bin [0.4, 0.8] and ece_quantile
    is |0.5-0.25| = 0.25 — tied probs never split across quantile bins.
    """
    from finintel.ml.supervised.train import compute_calibration_ece

    y_perfect = np.array([0] * 50 + [1] * 50, dtype=np.int8)
    p_perfect = y_perfect.astype(np.float64)
    perfect = compute_calibration_ece(y_perfect, p_perfect)
    assert perfect["ece_uniform"] == 0.0
    assert perfect["ece_quantile"] == 0.0
    assert perfect["mean_predicted_prob"] == pytest.approx(0.5)
    assert perfect["empirical_rate"] == pytest.approx(0.5)
    assert perfect["pred_to_emp_ratio"] == pytest.approx(1.0)

    # Constant prob == empirical rate is perfectly calibrated in aggregate:
    # the single uniform bin holds mean_pred == empirical_rate.
    p_const = np.full(100, 0.5, dtype=np.float64)
    const = compute_calibration_ece(y_perfect, p_const)
    assert const["ece_uniform"] == 0.0

    y_over = np.array(([0, 0, 0, 1] * 25), dtype=np.int8)
    p_over = np.array(([0.4, 0.4, 0.4, 0.8] * 25), dtype=np.float64)
    over = compute_calibration_ece(y_over, p_over)
    assert over["mean_predicted_prob"] == pytest.approx(0.5)
    assert over["empirical_rate"] == pytest.approx(0.25)
    assert over["pred_to_emp_ratio"] == pytest.approx(2.0)
    assert over["ece_uniform"] == pytest.approx(0.35)
    assert over["ece_quantile"] == pytest.approx(0.25)
    assert over["ece_uniform"] > 0.0
    bins = over["bins_quantile"]
    assert len(bins) == 1
    assert sum(b["count"] for b in bins) == 100
    assert [b["count"] for b in bins] == [100]
    assert bins[0]["lower_edge"] == pytest.approx(0.4)
    assert bins[0]["upper_edge"] == pytest.approx(0.8)
    for b in bins:
        assert set(b) == {
            "bin",
            "lower_edge",
            "upper_edge",
            "count",
            "mean_predicted_prob",
            "empirical_rate",
        }

    # Distinct probs: the quantile edges stay distinct, so all 10 bins
    # exist and the counts sum to n.
    p_distinct = np.linspace(0.05, 0.95, 100, dtype=np.float64)
    y_distinct = np.array([0] * 75 + [1] * 25, dtype=np.int8)
    distinct = compute_calibration_ece(y_distinct, p_distinct)
    assert distinct["pred_to_emp_ratio"] == pytest.approx(2.0)
    assert distinct["ece_quantile"] > 0.0
    assert len(distinct["bins_quantile"]) == 10
    assert sum(b["count"] for b in distinct["bins_quantile"]) == 100


def test_compute_calibration_ece_fails_closed_on_degenerate_input() -> None:
    """T3.2 (B-10): empty / single-class input never yields a fake ECE.

    ECEs are None, the ratio is None (never inf/nan — the all-zero-label
    case has empirical_rate == 0), and no reliability bins are emitted.
    """
    from finintel.ml.supervised.train import compute_calibration_ece

    empty = compute_calibration_ece(
        np.empty(0, dtype=np.int8), np.empty(0, dtype=np.float64)
    )
    assert empty["ece_uniform"] is None
    assert empty["ece_quantile"] is None
    assert empty["mean_predicted_prob"] is None
    assert empty["empirical_rate"] is None
    assert empty["pred_to_emp_ratio"] is None
    assert empty["bins_quantile"] == []

    y_zero = np.zeros(20, dtype=np.int8)
    p_any = np.full(20, 0.3, dtype=np.float64)
    single_class = compute_calibration_ece(y_zero, p_any)
    assert single_class["ece_uniform"] is None
    assert single_class["ece_quantile"] is None
    assert single_class["pred_to_emp_ratio"] is None
    assert single_class["bins_quantile"] == []
    assert single_class["empirical_rate"] == pytest.approx(0.0)

    with pytest.raises(ContractViolationError, match="n_bins"):
        compute_calibration_ece(y_zero, p_any, n_bins=0)


def test_compute_calibration_ece_rejects_out_of_domain_inputs() -> None:
    """Action 7 (T3.2-D5): fail-closed domain validation on prob, y, and n_bins."""
    from typing import Any

    from finintel.ml.supervised.train import compute_calibration_ece

    valid_y = np.array([0, 1], dtype=np.int8)
    valid_p = np.array([0.2, 0.8], dtype=np.float64)
    bad_prob_list: Any = [True, 0.5]
    bad_float_bins: Any = 2.5

    # Out-of-domain finite probabilities
    with pytest.raises(ContractViolationError):
        compute_calibration_ece(valid_y, np.array([0.1, 1.5], dtype=np.float64))
    with pytest.raises(ContractViolationError):
        compute_calibration_ece(valid_y, np.array([-0.1, 0.5], dtype=np.float64))
    # Boolean probability inputs
    with pytest.raises(ContractViolationError):
        compute_calibration_ece(valid_y, np.array([True, False], dtype=bool))
    with pytest.raises(ContractViolationError):
        compute_calibration_ece(valid_y, bad_prob_list)
    # Non-binary / boolean label inputs
    with pytest.raises(ContractViolationError):
        compute_calibration_ece(np.array([0, 2], dtype=np.int8), valid_p)
    with pytest.raises(ContractViolationError):
        compute_calibration_ece(np.array([-1, 1], dtype=np.int8), valid_p)
    with pytest.raises(ContractViolationError):
        compute_calibration_ece(np.array([0.0, 0.5], dtype=np.float64), valid_p)
    with pytest.raises(ContractViolationError):
        compute_calibration_ece(np.array([True, False], dtype=bool), valid_p)
    # Invalid n_bins (bool, float, <= 0)
    with pytest.raises(ContractViolationError, match="n_bins"):
        compute_calibration_ece(valid_y, valid_p, n_bins=True)
    with pytest.raises(ContractViolationError, match="n_bins"):
        compute_calibration_ece(valid_y, valid_p, n_bins=bad_float_bins)
    with pytest.raises(ContractViolationError, match="n_bins"):
        compute_calibration_ece(valid_y, valid_p, n_bins=-2)

    # C3: +/-inf in prob, non-finite y masked by prob=NaN, nested mixed-bool / non-1D / 0-D inputs
    for bad_inf_p in (
        np.array([np.inf, 0.2, 0.8], dtype=np.float64),
        np.array([-np.inf, 0.2, 0.8], dtype=np.float64),
    ):
        with pytest.raises(ContractViolationError):
            compute_calibration_ece(np.array([1, 0, 1], dtype=np.int8), bad_inf_p)
    bad_nonfinite_cases: tuple[Any, ...] = (
        np.array([np.nan, 0.0, 1.0], dtype=np.float64),
        np.array([np.inf, 0.0, 1.0], dtype=np.float64),
    )
    for bad_nonfinite_y in bad_nonfinite_cases:
        with pytest.raises(ContractViolationError):
            compute_calibration_ece(
                bad_nonfinite_y, np.array([np.nan, 0.2, 0.8], dtype=np.float64)
            )
    nested_bool_y: Any = [[True, 0]]
    nested_bool_p: Any = [[True, 0.5]]
    scalar_y: Any = 1
    scalar_p: Any = 0.5
    with pytest.raises(ContractViolationError):
        compute_calibration_ece(nested_bool_y, valid_p)
    with pytest.raises(ContractViolationError):
        compute_calibration_ece(valid_y, nested_bool_p)
    with pytest.raises(ContractViolationError):
        compute_calibration_ece(
            np.array([[0, 1]], dtype=np.int8), np.array([[0.2, 0.8]], dtype=np.float64)
        )
    with pytest.raises(ContractViolationError):
        compute_calibration_ece(scalar_y, scalar_p)

    # NaN prob entries continue to drop cleanly with positional y alignment.
    res_nan = compute_calibration_ece(
        np.array([1, 0, 1], dtype=np.int8),
        np.array([np.nan, 0.2, 0.8], dtype=np.float64),
    )
    res_clean = compute_calibration_ece(valid_y, valid_p)
    assert res_nan["ece_uniform"] == pytest.approx(res_clean["ece_uniform"])
    assert res_nan["ece_quantile"] == pytest.approx(res_clean["ece_quantile"])


def test_evaluate_distress_models_n_bootstrap_zero_skips_bootstrap_preserving_metrics() -> (
    None
):
    """Action 3 (T3.2-D7): n_bootstrap=0 skips cluster bootstrap cleanly and preserves point metrics."""
    from typing import Any

    from finintel.ml.supervised.train import (
        cluster_bootstrap_metrics,
        evaluate_distress_models,
    )

    trained, test_fold, _regulatory = _t1_5_train_real_fold()
    eval_zero = evaluate_distress_models(trained, test_fold, n_bootstrap=0)
    eval_boot = evaluate_distress_models(trained, test_fold, n_bootstrap=20, seed=42)

    assert eval_zero["cluster_bootstrap_ci95"] == {
        "Baseline_1_AltmanZ": None,
        "Baseline_2_Logit": None,
        "XGBoost": None,
    }
    assert eval_zero["models"] == eval_boot["models"]
    assert eval_zero["calibration_ece"] == eval_boot["calibration_ece"]
    assert eval_zero["unique_issuers"] == eval_boot["unique_issuers"]

    # Empty fold with n_bootstrap=0 also returns None cleanly.
    eval_empty_zero = evaluate_distress_models(
        trained, test_fold.head(0), n_bootstrap=0
    )
    assert eval_empty_zero["cluster_bootstrap_ci95"] == {
        "Baseline_1_AltmanZ": None,
        "Baseline_2_Logit": None,
        "XGBoost": None,
    }

    # Direct cluster_bootstrap_metrics(..., n_bootstrap=0) handles 0 draws cleanly.
    sample_y = np.array([0, 1, 0, 1], dtype=np.int8)
    sample_s = np.array([0.1, 0.9, 0.2, 0.8], dtype=np.float64)
    sample_iss = np.array(["AAA", "BBB", "CCC", "DDD"])
    direct_zero = cluster_bootstrap_metrics(
        sample_y,
        sample_s,
        sample_iss,
        n_bootstrap=0,
    )
    assert direct_zero["n_bootstrap_valid"] == 0
    assert all(v is None for v in direct_zero["ci95"].values())
    assert direct_zero["point"]["roc_auc"] == pytest.approx(1.0)

    # C2: negative, bool, and non-integer n_bootstrap fail closed with ContractViolationError.
    invalid_bootstraps: tuple[Any, ...] = (-1, True, False, 2.5)
    for bad_n in invalid_bootstraps:
        with pytest.raises(ContractViolationError, match="n_bootstrap"):
            evaluate_distress_models(trained, test_fold, n_bootstrap=bad_n)
        with pytest.raises(ContractViolationError, match="n_bootstrap"):
            cluster_bootstrap_metrics(sample_y, sample_s, sample_iss, n_bootstrap=bad_n)


def test_walk_forward_card_and_dto_preserve_f2_ci95_and_per_event_type_recall() -> None:
    """Actions 5 & 6: model card, DTO, and summary table preserve ci95['f2_score'] & per_event_type_recall."""
    from finintel.ml.supervised.train import format_walk_forward_summary_table
    from finintel.ml.tables import _format_walk_forward_for_card
    from finintel.serving._schema_extensions import WalkForwardReportItem

    sample_metrics = {
        "roc_auc": 0.81,
        "pr_auc": 0.34,
        "brier_score": 0.04,
        "brier_skill_score": 0.12,
        "f2_score": 0.58,
        "recall_at_top_5_percent": 0.45,
        "recall_at_top_10_percent": 0.65,
    }
    sample_ci = {
        "roc_auc": [0.75, 0.87],
        "pr_auc": [0.22, 0.46],
        "brier_score": [0.03, 0.05],
        "brier_skill_score": [0.05, 0.19],
        "f2_score": [0.42, 0.74],
        "recall_at_top_5_percent": [0.30, 0.60],
        "recall_at_top_10_percent": [0.50, 0.80],
    }
    sample_per_event = {
        "total_positive_count": 3,
        "common_positive_count": 3,
        "attributed_positive_count": 3,
        "unattributed_positive_count": 0,
        "per_event_type": {
            "CONTROL": {
                "support": 2,
                "hits": {
                    "Baseline_1_AltmanZ": 1,
                    "Baseline_2_Logit": 1,
                    "XGBoost": 2,
                },
                "recall": {
                    "Baseline_1_AltmanZ": 0.5,
                    "Baseline_2_Logit": 0.5,
                    "XGBoost": 1.0,
                },
            },
            "TRADING_RESTRICTION": {
                "support": 1,
                "hits": {
                    "Baseline_1_AltmanZ": 0,
                    "Baseline_2_Logit": 1,
                    "XGBoost": 1,
                },
                "recall": {
                    "Baseline_1_AltmanZ": 0.0,
                    "Baseline_2_Logit": 1.0,
                    "XGBoost": 1.0,
                },
            },
        },
    }
    models_block = {
        m: dict(sample_metrics)
        for m in ("Baseline_1_AltmanZ", "Baseline_2_Logit", "XGBoost")
    }
    boot_block = {
        m: {
            "point": dict(sample_metrics),
            "ci95": dict(sample_ci),
            "n_bootstrap_valid": 100,
            "n_clusters": 50,
        }
        for m in ("Baseline_1_AltmanZ", "Baseline_2_Logit", "XGBoost")
    }
    wf_raw = {
        "evaluated_years": [2025],
        "skipped_years": [],
        "skipped_year_reasons": {},
        "per_year": {
            "2025": {
                "train_rows": 500,
                "train_positive_rows": 25,
                "train_unique_positive_issuers": 10,
                "train_prevalence": 0.05,
                "test": {
                    "common_sample_count": 100,
                    "positive_count": 3,
                    "unique_positive_issuers": 3,
                    "models": models_block,
                },
                "true_unseen_issuers": {
                    "common_sample_count": 80,
                    "positive_count": 2,
                    "unique_positive_issuers": 2,
                    "models": models_block,
                },
                "per_event_type_recall": sample_per_event,
            }
        },
        "yearly_summary_all_oos": {},
        "yearly_summary_true_unseen": {},
        "pooled_oos_cluster_bootstrap": boot_block,
        "pooled_true_unseen_cluster_bootstrap": boot_block,
    }

    card_wf = _format_walk_forward_for_card(wf_raw)
    xgb_all = next(s for s in card_wf["summary_all_oos"] if s["model"] == "XGBoost")
    assert xgb_all["pooled_ci95"]["f2_score"] == [0.42, 0.74]
    assert card_wf["per_year"][0]["per_event_type_recall"] == sample_per_event

    parsed = WalkForwardReportItem(**card_wf)
    parsed_xgb = next(s for s in parsed.summary_all_oos if s.model == "XGBoost")
    assert parsed_xgb.pooled_ci95.f2_score == [0.42, 0.74]
    assert parsed.per_year[0].per_event_type_recall == sample_per_event

    # Legacy snapshots lacking f2_score in pooled_ci95 or per_event_type_recall default cleanly to None.
    legacy_wf = {
        **card_wf,
        "per_year": [
            {
                k: v
                for k, v in card_wf["per_year"][0].items()
                if k != "per_event_type_recall"
            }
        ],
        "summary_all_oos": [
            {
                **row,
                "pooled_ci95": {
                    k: v for k, v in row["pooled_ci95"].items() if k != "f2_score"
                },
            }
            for row in card_wf["summary_all_oos"]
        ],
    }
    parsed_legacy = WalkForwardReportItem(**legacy_wf)
    assert parsed_legacy.per_year[0].per_event_type_recall is None
    assert parsed_legacy.summary_all_oos[0].pooled_ci95.f2_score is None

    # Flat summary table also surfaces pooled_f2_score & pooled_f2_score_ci95.
    flat_rows = format_walk_forward_summary_table(wf_raw)
    xgb_flat = next(
        r for r in flat_rows if r["scope"] == "ALL_OOS" and r["model"] == "XGBoost"
    )
    assert xgb_flat["pooled_f2_score"] == pytest.approx(0.58)
    assert xgb_flat["pooled_f2_score_ci95"] == [0.42, 0.74]


def test_fold_emits_unique_issuers_and_ci() -> None:
    """T3.2 (B-10): the test-fold eval emits unique_issuers, calibration_ece
    and cluster_bootstrap_ci95.

    ``evaluate_distress_models`` returns the exact dict the walk-forward
    stores as ``per_year[yr]["test"]`` (and ``build_evaluation_report``
    stores as ``["test"]``), so asserting on its real 2025-fold output
    proves the test section carries the three new keys. Deleting any of
    the three keys from the return dict makes this test FAIL (KeyError).
    The expected issuer count is the distinct issuers surviving
    ``_prepare_eval_fold`` (already-distressed rows and null targets
    dropped), replicated here from its documented filters.
    """
    from finintel.ml.supervised.train import evaluate_distress_models

    trained, test_fold, _regulatory = _t1_5_train_real_fold()
    prepared = test_fold.filter(
        ~pl.col("already_distressed_at_t").fill_null(True)
        & pl.col("distress_target").is_not_null()
    )
    expected_unique = int(prepared["issuer_id"].n_unique())
    assert expected_unique > 0

    test_eval = evaluate_distress_models(trained, test_fold, n_bootstrap=200)
    assert test_eval["unique_issuers"] == expected_unique
    ece = test_eval["calibration_ece"]
    assert set(ece) == {"Baseline_1_AltmanZ", "Baseline_2_Logit", "XGBoost"}
    for model_name, entry in ece.items():
        assert 0.0 <= entry["ece_uniform"] <= 1.0, model_name
        assert 0.0 <= entry["ece_quantile"] <= 1.0, model_name
        assert entry["pred_to_emp_ratio"] is None or entry["pred_to_emp_ratio"] > 0.0
    ci = test_eval["cluster_bootstrap_ci95"]
    assert set(ci) == {"Baseline_1_AltmanZ", "Baseline_2_Logit", "XGBoost"}
    for model_name, entry in ci.items():
        assert entry["n_clusters"] > 0, model_name
        assert entry["n_bootstrap_valid"] > 0, model_name
        assert entry["ci95"]["pr_auc"] is not None, model_name
        lo, hi = entry["ci95"]["pr_auc"]
        assert 0.0 <= lo <= hi <= 1.0, model_name


def test_select_champion_model_all_branches_and_fail_closed() -> None:
    """T3.4 (B-09): select_champion_model covers XGB_WINS, LOGIT_WINS,
    STATISTICAL_TIE (CI includes 0 + below practical delta + all 3 tie-break
    sub-cases), INSUFFICIENT_EVIDENCE, and fail-closed validation guards."""
    import finintel.ml as ml_pkg
    from finintel.ml.supervised.train import (
        PAIRED_DELTA_PRACTICAL_MIN,
        select_champion_model,
    )

    assert PAIRED_DELTA_PRACTICAL_MIN == pytest.approx(0.01)
    assert ml_pkg.select_champion_model is select_champion_model

    def _wf_report(
        *,
        delta_pr: float | None,
        ci_pr: list[float] | None,
        p_pr: float | None = 0.02,
        delta_roc: float | None = 0.02,
        xgb_f2: float | None = 0.35,
        logit_f2: float | None = 0.30,
    ) -> dict[str, Any]:
        return {
            "paired_oos_comparisons": {
                "XGBoost_vs_Logit": {
                    "delta_point": {"pr_auc": delta_pr, "roc_auc": delta_roc},
                    "delta_ci95": {"pr_auc": ci_pr},
                    "p_value_two_sided": {"pr_auc": p_pr},
                }
            },
            "pooled_oos_cluster_bootstrap": {
                "XGBoost": {"point": {"f2_score": xgb_f2}},
                "Baseline_2_Logit": {"point": {"f2_score": logit_f2}},
            },
        }

    expected_keys = {
        "status",
        "selected_model",
        "baseline_challenger",
        "min_practical_delta",
        "delta_pr_auc_point",
        "delta_pr_auc_ci95",
        "p_value_two_sided",
        "tie_break_metrics",
        "rationale",
    }

    # 1. XGB_WINS: lo > 0.0 and delta >= min_practical_delta
    xgb_win = select_champion_model(
        _wf_report(delta_pr=0.045, ci_pr=[0.012, 0.078], p_pr=0.004)
    )
    assert set(xgb_win) == expected_keys
    assert xgb_win["status"] == "XGB_WINS"
    assert xgb_win["selected_model"] == "XGBoost"
    assert xgb_win["baseline_challenger"] == "Baseline_2_Logit"
    assert xgb_win["min_practical_delta"] == pytest.approx(0.01)
    assert xgb_win["delta_pr_auc_point"] == pytest.approx(0.045)
    assert xgb_win["delta_pr_auc_ci95"] == pytest.approx([0.012, 0.078])
    assert xgb_win["p_value_two_sided"] == pytest.approx(0.004)
    assert xgb_win["rationale"]

    # 2. LOGIT_WINS: hi < 0.0 and delta <= -min_practical_delta
    logit_win = select_champion_model(
        _wf_report(delta_pr=-0.032, ci_pr=[-0.060, -0.005], p_pr=0.014)
    )
    assert set(logit_win) == expected_keys
    assert logit_win["status"] == "LOGIT_WINS"
    assert logit_win["selected_model"] == "Baseline_2_Logit"
    assert logit_win["delta_pr_auc_point"] == pytest.approx(-0.032)
    assert logit_win["delta_pr_auc_ci95"] == pytest.approx([-0.060, -0.005])
    assert "Baseline_2_Logit" in logit_win["rationale"]

    # 3a. STATISTICAL_TIE (CI includes 0.0) -> tie-break favors XGBoost (ROC > 0, F2 >= 0)
    tie_xgb = select_champion_model(
        _wf_report(
            delta_pr=0.015,
            ci_pr=[-0.010, 0.040],
            p_pr=0.22,
            delta_roc=0.018,
            xgb_f2=0.36,
            logit_f2=0.31,
        )
    )
    assert tie_xgb["status"] == "STATISTICAL_TIE"
    assert tie_xgb["selected_model"] == "XGBoost"
    assert tie_xgb["tie_break_metrics"]["delta_roc_auc_point"] == pytest.approx(0.018)
    assert tie_xgb["tie_break_metrics"]["xgb_f2"] == pytest.approx(0.36)
    assert tie_xgb["tie_break_metrics"]["logit_f2"] == pytest.approx(0.31)
    assert tie_xgb["tie_break_metrics"]["delta_f2"] == pytest.approx(0.05)
    assert (
        tie_xgb["tie_break_metrics"]["explainability_advantage"]
        == "XGBoost_exact_TreeSHAP_vs_Logit_linear"
    )
    assert "0" in tie_xgb["rationale"]

    # 3b. STATISTICAL_TIE -> tie-break favors XGBoost even when F2 is unavailable (delta_f2 is None)
    tie_xgb_no_f2 = select_champion_model(
        _wf_report(
            delta_pr=0.004,
            ci_pr=[-0.020, 0.028],
            delta_roc=0.010,
            xgb_f2=None,
            logit_f2=0.30,
        )
    )
    assert tie_xgb_no_f2["status"] == "STATISTICAL_TIE"
    assert tie_xgb_no_f2["selected_model"] == "XGBoost"
    assert tie_xgb_no_f2["tie_break_metrics"]["delta_f2"] is None

    # 3c. STATISTICAL_TIE -> tie-break favors Baseline_2_Logit when BOTH ROC < 0 and F2 < 0
    tie_logit = select_champion_model(
        _wf_report(
            delta_pr=-0.008,
            ci_pr=[-0.030, 0.012],
            delta_roc=-0.015,
            xgb_f2=0.28,
            logit_f2=0.33,
        )
    )
    assert tie_logit["status"] == "STATISTICAL_TIE"
    assert tie_logit["selected_model"] == "Baseline_2_Logit"
    assert tie_logit["tie_break_metrics"]["delta_roc_auc_point"] == pytest.approx(
        -0.015
    )
    assert tie_logit["tie_break_metrics"]["delta_f2"] == pytest.approx(-0.05)

    # 3d. STATISTICAL_TIE -> mixed secondary metrics retain incumbent XGBoost (Ask-First Spec V1 §7)
    tie_mixed = select_champion_model(
        _wf_report(
            delta_pr=-0.002,
            ci_pr=[-0.020, 0.016],
            delta_roc=-0.010,
            xgb_f2=0.34,
            logit_f2=0.30,
        )
    )
    assert tie_mixed["status"] == "STATISTICAL_TIE"
    assert tie_mixed["selected_model"] == "XGBoost"
    assert "TreeSHAP" in tie_mixed["rationale"]

    # 3e. STATISTICAL_TIE when CI strictly > 0.0 but |delta| < min_practical_delta
    tie_practical = select_champion_model(
        _wf_report(
            delta_pr=0.006,
            ci_pr=[0.001, 0.009],
            p_pr=0.01,
            delta_roc=0.005,
            xgb_f2=0.35,
            logit_f2=0.35,
        )
    )
    assert tie_practical["status"] == "STATISTICAL_TIE"
    assert tie_practical["selected_model"] == "XGBoost"
    assert "practical" in tie_practical["rationale"].lower()

    # Custom min_practical_delta threshold shifts an otherwise winning delta into a tie.
    tie_custom = select_champion_model(
        _wf_report(delta_pr=0.03, ci_pr=[0.01, 0.05]),
        min_practical_delta=0.05,
    )
    assert tie_custom["status"] == "STATISTICAL_TIE"
    assert tie_custom["min_practical_delta"] == pytest.approx(0.05)

    # 4. INSUFFICIENT_EVIDENCE: missing paired section, missing CI, or non-finite values
    bad_reports: tuple[dict[str, Any], ...] = (
        {},
        {"paired_oos_comparisons": {}},
        _wf_report(delta_pr=None, ci_pr=[0.01, 0.05]),
        _wf_report(delta_pr=0.02, ci_pr=None),
        _wf_report(delta_pr=float("nan"), ci_pr=[0.01, 0.05]),
        _wf_report(delta_pr=0.02, ci_pr=[0.01, float("inf")]),
    )
    for bad_report in bad_reports:
        insuff = select_champion_model(bad_report)
        assert set(insuff) == expected_keys
        assert insuff["status"] == "INSUFFICIENT_EVIDENCE"
        assert insuff["selected_model"] == "XGBoost"
        assert insuff["baseline_challenger"] == "Baseline_2_Logit"
        assert insuff["delta_pr_auc_point"] is None
        assert insuff["delta_pr_auc_ci95"] is None
        assert insuff["p_value_two_sided"] is None
        assert insuff["tie_break_metrics"] == {}
        assert insuff["rationale"]

    # 5. Fail-closed guards: negative / non-finite / bool min_practical_delta, or inverted CI
    for bad_delta in (-0.01, float("nan"), float("inf"), float("-inf")):
        with pytest.raises(ContractViolationError):
            select_champion_model(
                _wf_report(delta_pr=0.04, ci_pr=[0.01, 0.07]),
                min_practical_delta=bad_delta,
            )
    bool_delta: Any = True
    with pytest.raises(ContractViolationError):
        select_champion_model(
            _wf_report(delta_pr=0.04, ci_pr=[0.01, 0.07]),
            min_practical_delta=bool_delta,
        )
    np_bool_delta: Any = np.bool_(True)
    with pytest.raises(ContractViolationError):
        select_champion_model(
            _wf_report(delta_pr=0.04, ci_pr=[0.01, 0.07]),
            min_practical_delta=np_bool_delta,
        )
    with pytest.raises(ContractViolationError):
        select_champion_model(_wf_report(delta_pr=0.03, ci_pr=[0.05, 0.01]))

    # 6. F4 + F5: NumPy Real / ndarray inputs, p_value [0,1] validation, and exact boundary mutants
    np_f32_delta: Any = np.float32(0.01)
    np_win = select_champion_model(
        {
            "paired_oos_comparisons": {
                "XGBoost_vs_Logit": {
                    "delta_point": {
                        "pr_auc": np.float32(0.035),
                        "roc_auc": np.float32(0.012),
                    },
                    "delta_ci95": {
                        "pr_auc": np.array([0.010, 0.060], dtype=np.float32),
                    },
                    "p_value_two_sided": {"pr_auc": np.float32(0.01)},
                }
            },
            "pooled_oos_cluster_bootstrap": {
                "XGBoost": {"point": {"f2_score": np.float32(0.40)}},
                "Baseline_2_Logit": {"point": {"f2_score": np.float32(0.32)}},
            },
        },
        min_practical_delta=np_f32_delta,
    )
    assert np_win["status"] == "XGB_WINS"
    assert np_win["selected_model"] == "XGBoost"
    assert np_win["delta_pr_auc_point"] == pytest.approx(0.035, abs=1e-6)
    assert np_win["delta_pr_auc_ci95"] == pytest.approx([0.010, 0.060], abs=1e-6)

    # Boolean ndarray CI fails closed to INSUFFICIENT_EVIDENCE (never coerced to [0.0, 1.0])
    np_bool_ci = select_champion_model(
        {
            "paired_oos_comparisons": {
                "XGBoost_vs_Logit": {
                    "delta_point": {"pr_auc": 0.04},
                    "delta_ci95": {"pr_auc": np.array([False, True])},
                    "p_value_two_sided": {"pr_auc": 0.02},
                }
            }
        }
    )
    assert np_bool_ci["status"] == "INSUFFICIENT_EVIDENCE"

    # Out-of-range p_value_two_sided raises ContractViolationError
    for bad_p in (-0.01, 1.0001):
        with pytest.raises(ContractViolationError, match="p_value_two_sided"):
            select_champion_model(
                _wf_report(delta_pr=0.04, ci_pr=[0.01, 0.07], p_pr=bad_p)
            )

    # Exact CI zero-boundary mutants: lo == 0.0 and hi == 0.0 MUST be STATISTICAL_TIE
    lo_zero = select_champion_model(
        _wf_report(
            delta_pr=0.025,
            ci_pr=[0.0, 0.050],
            delta_roc=0.01,
            xgb_f2=0.35,
            logit_f2=0.30,
        )
    )
    assert lo_zero["status"] == "STATISTICAL_TIE"
    hi_zero = select_champion_model(
        _wf_report(
            delta_pr=-0.025,
            ci_pr=[-0.050, 0.0],
            delta_roc=-0.01,
            xgb_f2=0.30,
            logit_f2=0.35,
        )
    )
    assert hi_zero["status"] == "STATISTICAL_TIE"

    # Exact practical-threshold equality mutants: delta == +/-min_practical_delta MUST win
    eq_xgb = select_champion_model(_wf_report(delta_pr=0.01, ci_pr=[0.002, 0.020]))
    assert eq_xgb["status"] == "XGB_WINS"
    eq_logit = select_champion_model(_wf_report(delta_pr=-0.01, ci_pr=[-0.020, -0.002]))
    assert eq_logit["status"] == "LOGIT_WINS"

    # Negative CI strictly < 0 but |delta| < min_practical_delta -> STATISTICAL_TIE
    neg_below_prac = select_champion_model(
        _wf_report(
            delta_pr=-0.005,
            ci_pr=[-0.009, -0.001],
            delta_roc=-0.01,
            xgb_f2=0.30,
            logit_f2=0.35,
        )
    )
    assert neg_below_prac["status"] == "STATISTICAL_TIE"
    assert "practical" in neg_below_prac["rationale"].lower()

    # min_practical_delta == 0.0 accepted, and delta_pr == 0.0 NEVER declares a winner
    zero_min_win = select_champion_model(
        _wf_report(delta_pr=0.002, ci_pr=[0.001, 0.004]),
        min_practical_delta=0.0,
    )
    assert zero_min_win["status"] == "XGB_WINS"
    zero_delta_tie = select_champion_model(
        _wf_report(delta_pr=0.0, ci_pr=[0.001, 0.004]),
        min_practical_delta=0.0,
    )
    assert zero_delta_tie["status"] == "STATISTICAL_TIE"
    zero_delta_neg_ci = select_champion_model(
        _wf_report(delta_pr=0.0, ci_pr=[-0.004, -0.001]),
        min_practical_delta=0.0,
    )
    assert zero_delta_neg_ci["status"] == "STATISTICAL_TIE"

    # Tie-break branch distinction & edge mutants
    assert "Secondary tie-break selects XGBoost" in tie_xgb["rationale"]
    assert "mixed or unavailable" not in tie_xgb["rationale"]
    assert "mixed or unavailable" in tie_mixed["rationale"]

    tie_roc_neg_f2_none = select_champion_model(
        _wf_report(
            delta_pr=-0.002,
            ci_pr=[-0.02, 0.02],
            delta_roc=-0.01,
            xgb_f2=None,
            logit_f2=0.30,
        )
    )
    assert tie_roc_neg_f2_none["status"] == "STATISTICAL_TIE"
    assert tie_roc_neg_f2_none["selected_model"] == "XGBoost"
    assert "mixed or unavailable" in tie_roc_neg_f2_none["rationale"]

    tie_roc_zero_f2_neg = select_champion_model(
        _wf_report(
            delta_pr=-0.002,
            ci_pr=[-0.02, 0.02],
            delta_roc=0.0,
            xgb_f2=0.25,
            logit_f2=0.35,
        )
    )
    assert tie_roc_zero_f2_neg["status"] == "STATISTICAL_TIE"
    assert tie_roc_zero_f2_neg["selected_model"] == "XGBoost"
    assert "mixed or unavailable" in tie_roc_zero_f2_neg["rationale"]


def test_attach_active_regulatory_distress_pit_causality_and_edge_cases() -> None:
    """T3.4: attach_active_regulatory_distress enforces strict PIT causality across
    FIRST_ENTRY/ESCALATION/CONTINUATION, future resolution censoring, None ledger,
    null availability fail-closed, multi-event no-dup, and parity with build_distress_targets."""
    from finintel.ml.supervised.target import (
        attach_active_regulatory_distress,
        build_distress_targets,
    )

    events_schema = {
        "issuer_id": pl.String,
        "event_date": pl.Date,
        "effective_from": pl.Date,
        "resolution_date": pl.Date,
        "event_type": pl.String,
        "event_stage": pl.String,
    }
    reg_events = pl.DataFrame(
        [
            # FIRST_ENTRY with retroactive effective_from < event_date and resolution
            {
                "issuer_id": "AAA",
                "event_date": date(2023, 5, 10),
                "effective_from": date(2023, 4, 1),
                "resolution_date": date(2024, 2, 1),
                "event_type": "CONTROL",
                "event_stage": "FIRST_ENTRY",
            },
            # Second overlapping/subsequent event for AAA (multi-event no-dup check)
            {
                "issuer_id": "AAA",
                "event_date": date(2023, 7, 1),
                "effective_from": date(2023, 7, 1),
                "resolution_date": date(2023, 12, 1),
                "event_type": "TRADING_RESTRICTION",
                "event_stage": "ESCALATION",
            },
            # Left-censored CONTINUATION event (must activate distress!)
            {
                "issuer_id": "BBB",
                "event_date": date(2022, 6, 1),
                "effective_from": date(2022, 6, 1),
                "resolution_date": None,
                "event_type": "TRADING_RESTRICTION",
                "event_stage": "CONTINUATION",
            },
            # Future resolution_date > as_of (must NOT leak resolution early!)
            {
                "issuer_id": "CCC",
                "event_date": date(2023, 3, 15),
                "effective_from": date(2023, 3, 15),
                "resolution_date": date(2025, 9, 1),
                "event_type": "CONTROL",
                "event_stage": "FIRST_ENTRY",
            },
            # Event announced strictly AFTER as_of (must be stripped by as_of)
            {
                "issuer_id": "DDD",
                "event_date": date(2025, 8, 1),
                "effective_from": date(2025, 8, 1),
                "resolution_date": None,
                "event_type": "SUSPENSION",
                "event_stage": "FIRST_ENTRY",
            },
        ],
        schema=events_schema,
    )

    frame = pl.DataFrame(
        [
            # 0: AAA between effective_from and event_date -> MUST be False (no retro leak)
            {
                "row_id": "r0",
                "issuer_id": "AAA",
                "_period_available_at": date(2023, 4, 20),
            },
            # 1: AAA on exact event_date -> True
            {
                "row_id": "r1",
                "issuer_id": "AAA",
                "_period_available_at": date(2023, 5, 10),
            },
            # 2: AAA during BOTH overlapping events -> True (single row, NO duplication!)
            {
                "row_id": "r2",
                "issuer_id": "AAA",
                "_period_available_at": date(2023, 8, 15),
            },
            # 3: AAA on exact resolution_date -> False (half-open [event_date, resolution_date))
            {
                "row_id": "r3",
                "issuer_id": "AAA",
                "_period_available_at": date(2024, 2, 1),
            },
            # 4: BBB active CONTINUATION -> True
            {
                "row_id": "r4",
                "issuer_id": "BBB",
                "_period_available_at": date(2024, 1, 30),
            },
            # 5: BBB with NULL availability -> None (fail-closed, never False!)
            {"row_id": "r5", "issuer_id": "BBB", "_period_available_at": None},
            # 6: CCC before resolution, as_of < resolution_date -> True
            {
                "row_id": "r6",
                "issuer_id": "CCC",
                "_period_available_at": date(2025, 4, 30),
            },
            # 7: CCC with a_t after future resolution_date while as_of < resolution_date -> True (no resolution lookahead!)
            {
                "row_id": "r7",
                "issuer_id": "CCC",
                "_period_available_at": date(2025, 10, 1),
            },
            # 8: DDD before future event_date (> as_of) -> False
            {
                "row_id": "r8",
                "issuer_id": "DDD",
                "_period_available_at": date(2025, 10, 1),
            },
            # 9: Healthy issuer with no events -> False
            {
                "row_id": "r9",
                "issuer_id": "ZZZ",
                "_period_available_at": date(2024, 5, 1),
            },
        ],
        schema={
            "row_id": pl.String,
            "issuer_id": pl.String,
            "_period_available_at": pl.Date,
        },
    )

    as_of = date(2025, 6, 1)
    out = attach_active_regulatory_distress(frame, reg_events, as_of=as_of)
    assert out.height == frame.height
    assert out["row_id"].to_list() == frame["row_id"].to_list()
    assert out.schema["active_regulatory_distress"] == pl.Boolean
    assert out["active_regulatory_distress"].to_list() == [
        False,  # r0: retro effective_from must not leak
        True,  # r1: exact event_date
        True,  # r2: overlapping FIRST_ENTRY + ESCALATION, no duplication
        False,  # r3: exact resolution_date -> resolved
        True,  # r4: CONTINUATION active
        None,  # r5: null availability -> None fail-closed
        True,  # r6: active before future resolution
        True,  # r7: resolution_date > as_of nulled -> still True
        False,  # r8: event_date > as_of stripped -> False
        False,  # r9: healthy issuer -> False
    ]

    # Once as_of passes CCC's resolution_date (2025-09-01), r7 becomes resolved (False)
    out_later = attach_active_regulatory_distress(
        frame, reg_events, as_of=date(2025, 12, 1)
    )
    by_id_later = dict(
        zip(
            out_later["row_id"].to_list(),
            out_later["active_regulatory_distress"].to_list(),
            strict=True,
        )
    )
    assert by_id_later["r6"] is True
    assert by_id_later["r7"] is False
    assert by_id_later["r8"] is True  # DDD event_date 2025-08-01 <= 2025-10-01 <= as_of

    # regulatory_events=None -> all None with pl.Boolean dtype (backward-compatible)
    out_none = attach_active_regulatory_distress(frame, None, as_of=as_of)
    assert out_none.height == frame.height
    assert out_none.schema["active_regulatory_distress"] == pl.Boolean
    assert out_none["active_regulatory_distress"].null_count() == frame.height

    # Pre-existing active_regulatory_distress column overwritten cleanly (no DuplicateError)
    pre_flagged = frame.with_columns(
        pl.lit(False, dtype=pl.Boolean).alias("active_regulatory_distress")
    )
    overwritten = attach_active_regulatory_distress(
        pre_flagged, reg_events, as_of=as_of
    )
    assert (
        overwritten["active_regulatory_distress"].to_list()
        == out["active_regulatory_distress"].to_list()
    )

    # Empty frame handled cleanly (preserving Boolean schema), while invalid ledger still fails closed
    empty_out = attach_active_regulatory_distress(
        frame.head(0), reg_events, as_of=as_of
    )
    assert empty_out.height == 0
    assert empty_out.schema["active_regulatory_distress"] == pl.Boolean

    bad_events = reg_events.with_columns(pl.lit("BOGUS").alias("event_stage"))
    with pytest.raises(ContractViolationError):
        attach_active_regulatory_distress(frame.head(0), bad_events, as_of=as_of)

    # Custom availability_col works identically
    renamed = frame.rename({"_period_available_at": "available_at"})
    out_custom = attach_active_regulatory_distress(
        renamed, reg_events, as_of=as_of, availability_col="available_at"
    )
    assert (
        out_custom["active_regulatory_distress"].to_list()
        == out["active_regulatory_distress"].to_list()
    )

    # F5 edge/boundary mutants: empty regulatory_events, null issuer_id,
    # event_date == as_of, resolution_date == as_of, and 1 resolved + 1 active at same a_t
    empty_reg_out = attach_active_regulatory_distress(
        frame, reg_events.head(0), as_of=as_of
    )
    assert empty_reg_out["active_regulatory_distress"].to_list() == [
        False,
        False,
        False,
        False,
        False,
        None,  # r5 has null availability -> still None
        False,
        False,
        False,
        False,
    ]

    boundary_events = pl.DataFrame(
        [
            # Event announced on exact as_of boundary
            {
                "issuer_id": "BND_EV",
                "event_date": as_of,
                "effective_from": as_of,
                "resolution_date": None,
                "event_type": "CONTROL",
                "event_stage": "FIRST_ENTRY",
            },
            # Event resolved on exact as_of boundary
            {
                "issuer_id": "BND_RES",
                "event_date": date(2024, 1, 1),
                "effective_from": date(2024, 1, 1),
                "resolution_date": as_of,
                "event_type": "CONTROL",
                "event_stage": "FIRST_ENTRY",
            },
            # Multi-event issuer: 1 resolved before a_t + 1 active at a_t -> MUST be True
            {
                "issuer_id": "MULTI",
                "event_date": date(2023, 1, 1),
                "effective_from": date(2023, 1, 1),
                "resolution_date": date(2023, 6, 1),
                "event_type": "CONTROL",
                "event_stage": "FIRST_ENTRY",
            },
            {
                "issuer_id": "MULTI",
                "event_date": date(2024, 1, 1),
                "effective_from": date(2024, 1, 1),
                "resolution_date": None,
                "event_type": "TRADING_RESTRICTION",
                "event_stage": "CONTINUATION",
            },
        ],
        schema=events_schema,
    )
    boundary_frame = pl.DataFrame(
        [
            {"issuer_id": None, "_period_available_at": as_of},
            {"issuer_id": "BND_EV", "_period_available_at": as_of},
            {"issuer_id": "BND_RES", "_period_available_at": as_of},
            {"issuer_id": "MULTI", "_period_available_at": date(2024, 6, 1)},
        ],
        schema={"issuer_id": pl.String, "_period_available_at": pl.Date},
    )
    boundary_out = attach_active_regulatory_distress(
        boundary_frame, boundary_events, as_of=as_of
    )
    assert boundary_out.height == 4
    assert boundary_out["active_regulatory_distress"].to_list() == [
        None,
        True,
        False,
        True,
    ]

    # DRY parity with build_distress_targets(..., mode="REGULATORY_DISTRESS")
    panel = pl.DataFrame(
        [
            {
                "issuer_id": iid,
                "statement_scope": "CONSOLIDATED",
                "period_type": "QUARTER",
                "fiscal_year": d.year,
                "fiscal_quarter": q,
                "period_end_date": date(d.year, q * 3, 28),
                "accounting_regime": "CORPORATE",
                "BS_TOTAL_EQUITY": 100.0,
                "parent_equity": 100.0,
                "interest_coverage": 5.0,
                "CF_OPERATING_CASH_FLOW": 10.0,
                "current_ratio": 2.0,
                "roa": 0.05,
                "_period_available_at": d,
            }
            for iid, q, d in (
                ("AAA", 1, date(2023, 4, 20)),
                ("AAA", 2, date(2023, 5, 10)),
                ("AAA", 3, date(2023, 8, 15)),
                ("AAA", 4, date(2024, 2, 1)),
                ("BBB", 1, date(2024, 1, 30)),
                ("CCC", 1, date(2025, 4, 30)),
                ("ZZZ", 1, date(2024, 5, 1)),
            )
        ]
    )
    targets = build_distress_targets(
        panel, mode="REGULATORY_DISTRESS", as_of=as_of, regulatory_events=reg_events
    )
    flagged = attach_active_regulatory_distress(targets, reg_events, as_of=as_of)
    assert (
        flagged["active_regulatory_distress"].to_list()
        == targets["already_distressed_at_t"].to_list()
    )


def test_walk_forward_records_skipped_year_reasons_when_not_strict(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """T4.3 (O9): strict_years=False records sorted non-empty skipped_year_reasons + warns;
    strict_years=True still raises; model card & WalkForwardReportItem roundtrip cleanly."""
    import logging

    from finintel.ml.supervised.train import run_expanding_walk_forward_evaluation
    from finintel.ml.tables import _format_walk_forward_for_card
    from finintel.ml.unsupervised import InsufficientModelData
    from finintel.serving.schemas import WalkForwardReportItem
    from tests.unit.test_ml08_model_card import build_ml08_real_shape_fixture

    facts, issuers, regulatory_events = build_ml08_real_shape_fixture()
    as_of = date(2026, 8, 15)

    # Deliberately unsorted test_years spanning every skip path on real data:
    # - 2027: test_start > as_of
    # - 2011: empty train fold
    # - 2021: insufficient positive issuers / untrainable fold
    # - 2025: valid evaluated year
    # - 2026: non-empty train fold, empty test fold (right-censored at as_of)
    with caplog.at_level(logging.WARNING, logger="finintel.ml.supervised.train"):
        report = run_expanding_walk_forward_evaluation(
            facts,
            issuers,
            as_of=as_of,
            test_years=(2027, 2011, 2021, 2025, 2026),
            target_mode="REGULATORY_DISTRESS",
            regulatory_events=regulatory_events,
            min_unique_positive_issuers=2,
            n_bootstrap=20,
            strict_years=False,
        )

    assert report["evaluated_years"] == [2025]
    assert report["skipped_years"] == [2011, 2021, 2026, 2027]
    assert "skipped_year_reasons" in report
    reasons = report["skipped_year_reasons"]
    assert isinstance(reasons, dict)
    assert list(reasons.keys()) == [str(y) for y in report["skipped_years"]]
    assert set(reasons.keys()) == {str(y) for y in report["skipped_years"]}
    assert all(isinstance(v, str) and v.strip() for v in reasons.values())

    assert "empty" in reasons["2011"].lower()
    assert (
        "InsufficientModelData" in reasons["2021"]
        or "ContractViolationError" in reasons["2021"]
    )
    assert "empty" in reasons["2026"].lower() and "test" in reasons["2026"].lower()
    assert "2027-01-01" in reasons["2027"] or "as_of" in reasons["2027"]

    warning_messages = [
        rec.getMessage()
        for rec in caplog.records
        if rec.levelno == logging.WARNING and rec.name == "finintel.ml.supervised.train"
    ]
    for yr in report["skipped_years"]:
        expected_prefix = f"Skipping walk-forward year {yr} (strict_years=False):"
        assert any(
            expected_prefix in msg and reasons[str(yr)] in msg
            for msg in warning_messages
        ), f"Expected warning for skipped year {yr}, got: {warning_messages}"

    # No-skip run returns empty dict
    clean_report = run_expanding_walk_forward_evaluation(
        facts,
        issuers,
        as_of=as_of,
        test_years=(2025,),
        target_mode="REGULATORY_DISTRESS",
        regulatory_events=regulatory_events,
        min_unique_positive_issuers=2,
        n_bootstrap=20,
        strict_years=True,
    )
    assert clean_report["skipped_years"] == []
    assert clean_report["skipped_year_reasons"] == {}

    # strict_years=True continues raising immediately on failed/empty/future years
    with pytest.raises((InsufficientModelData, ContractViolationError)):
        run_expanding_walk_forward_evaluation(
            facts,
            issuers,
            as_of=as_of,
            test_years=(2021,),
            target_mode="REGULATORY_DISTRESS",
            regulatory_events=regulatory_events,
            min_unique_positive_issuers=2,
            n_bootstrap=20,
            strict_years=True,
        )
    with pytest.raises((InsufficientModelData, ContractViolationError)):
        run_expanding_walk_forward_evaluation(
            facts,
            issuers,
            as_of=as_of,
            test_years=(2026,),
            target_mode="REGULATORY_DISTRESS",
            regulatory_events=regulatory_events,
            min_unique_positive_issuers=2,
            n_bootstrap=20,
            strict_years=True,
        )
    with pytest.raises(ContractViolationError):
        run_expanding_walk_forward_evaluation(
            facts,
            issuers,
            as_of=as_of,
            test_years=(2027,),
            target_mode="REGULATORY_DISTRESS",
            regulatory_events=regulatory_events,
            min_unique_positive_issuers=2,
            n_bootstrap=20,
            strict_years=True,
        )

    # _format_walk_forward_for_card & WalkForwardReportItem roundtrip + legacy default {}
    card_wf = _format_walk_forward_for_card(report)
    assert card_wf["skipped_year_reasons"] == reasons
    assert list(card_wf["skipped_year_reasons"].keys()) == [
        str(y) for y in card_wf["skipped_years"]
    ]
    parsed = WalkForwardReportItem(**card_wf)
    assert parsed.skipped_year_reasons == reasons

    raw_without_reasons = {
        k: v for k, v in report.items() if k != "skipped_year_reasons"
    }
    card_wf_legacy_raw = _format_walk_forward_for_card(raw_without_reasons)
    assert card_wf_legacy_raw["skipped_year_reasons"] == {}

    card_wf_legacy_dto = {
        k: v for k, v in card_wf.items() if k != "skipped_year_reasons"
    }
    parsed_legacy = WalkForwardReportItem(**card_wf_legacy_dto)
    assert parsed_legacy.skipped_year_reasons == {}


def test_walk_forward_strict_false_keeps_global_contract_errors_fail_closed() -> None:
    """T4.3 R14 (F1/F3): global contract/schema/PIT errors raise ContractViolationError even
    under strict_years=False; empty train fold raises under strict_years=True; duplicate
    test_years deduplicate cleanly; empty exception messages omit trailing colon."""
    from finintel.ml.supervised.train import run_expanding_walk_forward_evaluation
    from finintel.ml.unsupervised import InsufficientModelData
    from tests.unit.test_ml08_model_card import build_ml08_real_shape_fixture

    facts, issuers, regulatory_events = build_ml08_real_shape_fixture()
    as_of = date(2026, 8, 15)

    # Global contract breaches MUST fail closed even when strict_years=False
    with pytest.raises(ContractViolationError):
        run_expanding_walk_forward_evaluation(
            facts,
            issuers,
            as_of=as_of,
            test_years=(2025,),
            target_mode="TYPO_MODE",
            regulatory_events=regulatory_events,
            min_unique_positive_issuers=2,
            n_bootstrap=10,
            strict_years=False,
        )
    with pytest.raises(ContractViolationError):
        run_expanding_walk_forward_evaluation(
            facts,
            issuers,
            as_of=as_of,
            test_years=(2025,),
            target_mode="REGULATORY_DISTRESS",
            regulatory_events=None,
            min_unique_positive_issuers=2,
            n_bootstrap=10,
            strict_years=False,
        )
    with pytest.raises(ContractViolationError):
        run_expanding_walk_forward_evaluation(
            facts,
            issuers,
            as_of=as_of,
            test_years=(2025,),
            target_mode="REGULATORY_DISTRESS",
            regulatory_events=regulatory_events,
            statutory_delay_days=-1,
            min_unique_positive_issuers=2,
            n_bootstrap=10,
            strict_years=False,
        )

    # strict_years=True on empty train fold (2011) raises ContractViolationError
    with pytest.raises(ContractViolationError):
        run_expanding_walk_forward_evaluation(
            facts,
            issuers,
            as_of=as_of,
            test_years=(2011,),
            target_mode="REGULATORY_DISTRESS",
            regulatory_events=regulatory_events,
            min_unique_positive_issuers=2,
            n_bootstrap=10,
            strict_years=True,
        )

    # Duplicate test_years deduplicate without double-counting evaluated_years
    dedup_report = run_expanding_walk_forward_evaluation(
        facts,
        issuers,
        as_of=as_of,
        test_years=(2025, 2025),
        target_mode="REGULATORY_DISTRESS",
        regulatory_events=regulatory_events,
        min_unique_positive_issuers=2,
        n_bootstrap=10,
        strict_years=False,
    )
    assert dedup_report["test_years"] == [2025]
    assert dedup_report["evaluated_years"] == [2025]
    assert dedup_report["skipped_years"] == []
    assert dedup_report["skipped_year_reasons"] == {}

    # Empty exception messages must not leave a trailing colon
    from finintel.ml.supervised.train import _format_exc_reason

    assert _format_exc_reason(InsufficientModelData("")) == "InsufficientModelData"
    assert _format_exc_reason(InsufficientModelData("   ")) == "InsufficientModelData"
    assert (
        _format_exc_reason(InsufficientModelData("too few issuers"))
        == "InsufficientModelData: too few issuers"
    )


def test_format_walk_forward_for_card_normalizes_empty_eval_unsorted_and_invalid_skip_reasons() -> (
    None
):
    """T4.3 R14 (F1/F2/F3): _format_walk_forward_for_card preserves empty evaluated_years=[],
    sorts skipped_years & mixed-type skipped_year_reasons, normalizes null/blank reasons,
    rejects non-int/bool keys, and WalkForwardReportItem maps explicit null -> {}."""
    from finintel.ml.tables import _format_walk_forward_for_card
    from finintel.serving.schemas import WalkForwardReportItem

    raw_all_skipped: dict[str, Any] = {
        "test_years": [2021, 2022],
        "evaluated_years": [],
        "skipped_years": [2027, 2021, 2021],
        "skipped_year_reasons": {2027: "   ", "2021": None},
        "per_year": {},
        "yearly_summary_all_oos": {},
        "yearly_summary_true_unseen": {},
        "pooled_oos_cluster_bootstrap": {},
        "pooled_true_unseen_cluster_bootstrap": {},
    }
    card_wf = _format_walk_forward_for_card(raw_all_skipped)
    assert card_wf["test_years"] == []
    assert card_wf["skipped_years"] == [2021, 2027]
    assert list(card_wf["skipped_year_reasons"].keys()) == ["2021", "2027"]
    assert card_wf["skipped_year_reasons"] == {
        "2021": "unspecified reason",
        "2027": "unspecified reason",
    }

    for invalid_reasons in ({"bad": "x"}, {True: "x"}, {2021.5: "x"}):
        bad_raw = {**raw_all_skipped, "skipped_year_reasons": invalid_reasons}
        with pytest.raises(ContractViolationError):
            _format_walk_forward_for_card(bad_raw)

    # WalkForwardReportItem maps explicit JSON null on skipped_year_reasons -> {}
    parsed_null = WalkForwardReportItem(**{**card_wf, "skipped_year_reasons": None})
    assert parsed_null.skipped_year_reasons == {}


def test_no_src_module_cites_deleted_ml_design_docs() -> None:
    """T4.3 (B-11): zero src/finintel, tests, or scripts files cite deleted ML design docs."""
    repo_root = Path(__file__).resolve().parents[2]
    deleted_docs = (
        "LAYER_4_ANALYTICS_" + "AND_ML.md",
        "02_ML_DATASET_" + "AND_LABELING_PLAN.md",
    )
    offenders: list[str] = []
    for scan_dir in (
        repo_root / "src" / "finintel",
        repo_root / "tests",
        repo_root / "scripts",
    ):
        for py_path in sorted(scan_dir.rglob("*.py")):
            text = py_path.read_text(encoding="utf-8")
            for target in deleted_docs:
                if target in text:
                    rel = py_path.relative_to(repo_root).as_posix()
                    offenders.append(f"{rel}: {target}")
    assert offenders == [], f"Found stale deleted ML design doc references: {offenders}"


def test_adjust_prior_shift_preserves_ranking_and_reanchors_mean_prob() -> None:
    """T4.4 (Saerens et al. 2002, Eq. 2.4): exact Bayes-odds shift preserves ROC/PR-AUC
    to machine precision, re-anchors mean probability toward target_prior, stays exact
    and finite at boundaries 0.0/1.0 and NaN, and fails closed on invalid inputs."""
    import importlib

    sk_metrics = importlib.import_module("sklearn.metrics")
    average_precision_score = sk_metrics.average_precision_score
    roc_auc_score = sk_metrics.roc_auc_score

    from finintel.ml import adjust_prior_shift_probabilities

    source_prior = 0.0694
    target_prior = 0.0373
    rng = np.random.default_rng(42)
    n_samples = 12_000
    y = (rng.random(n_samples) < target_prior).astype(np.int8)
    # Known class-conditional Gaussians N(mu1, 1) vs N(mu0, 1) -> exact Bayes log-likelihood ratio.
    mu1, mu0 = 1.6, 0.0
    x = np.where(
        y == 1, rng.normal(mu1, 1.0, n_samples), rng.normal(mu0, 1.0, n_samples)
    )
    log_lr = (mu1 - mu0) * x - 0.5 * (mu1**2 - mu0**2)
    source_logit = float(np.log(source_prior / (1.0 - source_prior)))
    z_src = log_lr + source_logit
    p_raw = np.where(
        z_src >= 0.0,
        1.0 / (1.0 + np.exp(-z_src)),
        np.exp(z_src) / (1.0 + np.exp(z_src)),
    )

    p_adj = adjust_prior_shift_probabilities(
        p_raw, source_prior=source_prior, target_prior=target_prior
    )
    assert p_adj.dtype == np.float64
    assert p_adj.shape == p_raw.shape
    assert np.isfinite(p_adj).all()
    assert float(np.min(p_adj)) >= 0.0
    assert float(np.max(p_adj)) <= 1.0

    roc_raw = float(roc_auc_score(y, p_raw))
    roc_adj = float(roc_auc_score(y, p_adj))
    pr_raw = float(average_precision_score(y, p_raw))
    pr_adj = float(average_precision_score(y, p_adj))
    assert abs(roc_adj - roc_raw) < 1e-12
    assert abs(pr_adj - pr_raw) < 1e-12
    assert float(np.mean(p_adj)) < float(np.mean(p_raw))
    assert abs(float(np.mean(p_adj)) - target_prior) < 0.005

    # Exact boundaries, fixed point p == source_prior -> target_prior, strict ordering, and NaN
    edge_in = np.array(
        [0.0, 1e-12, source_prior, 1.0 - 1e-12, 1.0, np.nan], dtype=np.float64
    )
    edge_snapshot = edge_in.copy()
    edge_adj = adjust_prior_shift_probabilities(
        edge_in, source_prior=source_prior, target_prior=target_prior
    )
    assert edge_adj[0] == 0.0
    assert edge_adj[4] == 1.0
    assert np.isnan(edge_adj[5])
    assert np.isfinite(edge_adj[:5]).all()
    assert edge_adj[2] == pytest.approx(target_prior, abs=1e-12)
    assert 0.0 < edge_adj[1] < edge_adj[2] < edge_adj[3] < 1.0
    # Input array is never mutated
    assert np.array_equal(edge_in[:5], edge_snapshot[:5])

    # Empty 1-D vector returns empty float64 array
    empty_out = adjust_prior_shift_probabilities(
        [], source_prior=source_prior, target_prior=target_prior
    )
    assert empty_out.shape == (0,)
    assert empty_out.dtype == np.float64

    # Extreme subnormal priors where a == 0.0 or b == 0.0 still produce finite [0, 1] outputs
    subnormal_adj = adjust_prior_shift_probabilities(
        np.array([0.0, 0.25, 0.75, 1.0], dtype=np.float64),
        source_prior=1.0 - 1e-15,
        target_prior=1e-320,
    )
    assert np.isfinite(subnormal_adj).all()
    assert subnormal_adj[0] == 0.0
    assert subnormal_adj[3] == 1.0
    assert 0.0 <= subnormal_adj[1] <= subnormal_adj[2] <= 1.0

    # Fail-closed validation on priors
    bad_priors: list[Any] = [
        0.0,
        1.0,
        -0.1,
        1.1,
        float("nan"),
        float("inf"),
        float("-inf"),
        True,
        False,
    ]
    for bad_prior in bad_priors:
        with pytest.raises(ContractViolationError):
            adjust_prior_shift_probabilities(
                [0.2, 0.5], source_prior=bad_prior, target_prior=0.1
            )
        with pytest.raises(ContractViolationError):
            adjust_prior_shift_probabilities(
                [0.2, 0.5], source_prior=0.1, target_prior=bad_prior
            )

    # Fail-closed validation on prob
    bad_probs: list[Any] = [
        np.array([-0.01, 0.5], dtype=np.float64),
        np.array([0.5, 1.01], dtype=np.float64),
        np.array([0.5, np.inf], dtype=np.float64),
        np.array([0.5, -np.inf], dtype=np.float64),
        np.array(0.5, dtype=np.float64),
        np.array([[0.1, 0.2]], dtype=np.float64),
        np.array([True, False], dtype=bool),
        [True, 0.5],
    ]
    for bad_prob in bad_probs:
        with pytest.raises(ContractViolationError):
            adjust_prior_shift_probabilities(
                bad_prob, source_prior=source_prior, target_prior=target_prior
            )


def test_adjust_prior_shift_identity_when_priors_equal() -> None:
    """T4.4: source_prior == target_prior returns exact copy without mutating caller input."""
    from finintel.ml.supervised.train import adjust_prior_shift_probabilities

    probs = np.array(
        [0.0, 1e-12, 0.0373, 0.5, 1.0 - 1e-12, 1.0, np.nan], dtype=np.float64
    )
    before = probs.copy()
    adj = adjust_prior_shift_probabilities(
        probs, source_prior=0.0694, target_prior=0.0694
    )

    assert adj.dtype == np.float64
    assert np.max(np.abs(adj[:-1] - probs[:-1])) < 1e-12
    assert float(np.max(np.abs(adj[:-1] - probs[:-1]))) == 0.0
    assert np.isnan(adj[-1])
    assert adj is not probs
    adj[2] = 0.99
    assert probs[2] == before[2]


def test_estimate_sld_em_prior_recovers_shifted_unlabeled_prevalence() -> None:
    """T4.4 (Saerens et al. 2002, Section 2.2): strictly unlabeled EM recovers shifted target
    prior from source-calibrated posteriors alone and lowers both uniform and quantile ECE."""
    import inspect

    from finintel.ml import adjust_prior_shift_probabilities, estimate_sld_em_prior
    from finintel.ml.supervised.train import compute_calibration_ece

    # Signature contract: strictly unlabeled (never accepts labels y)
    sig_params = set(inspect.signature(estimate_sld_em_prior).parameters)
    assert sig_params == {"prob", "source_prior", "max_iter", "tol"}

    source_prior = 0.10
    true_target_prior = 0.03
    rng = np.random.default_rng(123)
    n_samples = 12_000
    y = (rng.random(n_samples) < true_target_prior).astype(np.int8)
    mu1, mu0 = 2.0, 0.0
    x = np.where(
        y == 1, rng.normal(mu1, 1.0, n_samples), rng.normal(mu0, 1.0, n_samples)
    )
    log_lr = (mu1 - mu0) * x - 0.5 * (mu1**2 - mu0**2)
    z_src = log_lr + float(np.log(source_prior / (1.0 - source_prior)))
    p_raw = np.where(
        z_src >= 0.0,
        1.0 / (1.0 + np.exp(-z_src)),
        np.exp(z_src) / (1.0 + np.exp(z_src)),
    )

    # Strictly unlabeled call: ONLY p_raw and source_prior, NEVER y!
    est_prior, p_sld = estimate_sld_em_prior(p_raw, source_prior=source_prior)
    assert isinstance(est_prior, float)
    assert abs(est_prior - true_target_prior) < 0.015

    # F6: max_iter=1 stops after a single EM step and differs meaningfully from converged EM
    est_1iter, _ = estimate_sld_em_prior(
        p_raw, source_prior=source_prior, max_iter=1, tol=0.0
    )
    assert abs(est_1iter - est_prior) > 0.005
    assert abs(est_prior - true_target_prior) < abs(est_1iter - true_target_prior)

    expected_p = adjust_prior_shift_probabilities(
        p_raw, source_prior=source_prior, target_prior=est_prior
    )
    assert np.max(np.abs(p_sld - expected_p)) < 1e-12

    ece_raw = compute_calibration_ece(y, p_raw)
    ece_sld = compute_calibration_ece(y, p_sld)
    assert ece_raw["ece_uniform"] is not None and ece_sld["ece_uniform"] is not None
    assert ece_raw["ece_quantile"] is not None and ece_sld["ece_quantile"] is not None
    assert ece_sld["ece_uniform"] < ece_raw["ece_uniform"]
    assert ece_sld["ece_quantile"] < ece_raw["ece_quantile"]

    # Boundary & NaN preservation checks
    zero_prior, zero_adj = estimate_sld_em_prior(
        np.zeros(20, dtype=np.float64), source_prior=0.10
    )
    assert 0.0 < zero_prior < 1.0
    assert np.isfinite(zero_adj).all() and np.all(zero_adj == 0.0)

    one_prior, one_adj = estimate_sld_em_prior(
        np.ones(20, dtype=np.float64), source_prior=0.10
    )
    assert 0.0 < one_prior < 1.0
    assert np.isfinite(one_adj).all() and np.all(one_adj == 1.0)

    p_with_nan = np.concatenate([[np.nan], p_raw[:200], [np.nan]])
    nan_prior, nan_adj = estimate_sld_em_prior(p_with_nan, source_prior=source_prior)
    fin_prior, fin_adj = estimate_sld_em_prior(p_raw[:200], source_prior=source_prior)
    assert nan_prior == pytest.approx(fin_prior, abs=1e-12)
    assert np.isnan(nan_adj[0]) and np.isnan(nan_adj[-1])
    assert np.max(np.abs(nan_adj[1:-1] - fin_adj)) < 1e-12

    # Fail-closed checks
    bad_sld_probs: list[Any] = [
        [],
        [np.nan, np.nan],
        [-0.05, 0.2],
        [0.2, 1.05],
        [0.2, np.inf],
        np.array([[0.1, 0.2]], dtype=np.float64),
        np.array([True, False], dtype=bool),
    ]
    for bad_prob in bad_sld_probs:
        with pytest.raises(ContractViolationError):
            estimate_sld_em_prior(bad_prob, source_prior=0.10)

    bad_max_iters: list[Any] = [0, -5, True, False, 1.5]
    for bad_max_iter in bad_max_iters:
        with pytest.raises(ContractViolationError):
            estimate_sld_em_prior([0.1, 0.2], source_prior=0.10, max_iter=bad_max_iter)

    bad_tols: list[Any] = [-1e-6, float("nan"), float("inf"), True]
    for bad_tol in bad_tols:
        with pytest.raises(ContractViolationError):
            estimate_sld_em_prior([0.1, 0.2], source_prior=0.10, tol=bad_tol)

    bad_sld_priors: list[Any] = [0.0, 1.0, -0.1, float("nan"), True]
    for bad_prior in bad_sld_priors:
        with pytest.raises(ContractViolationError):
            estimate_sld_em_prior([0.1, 0.2], source_prior=bad_prior)


def test_walk_forward_reports_prior_shift_calibration_diagnostics_pit() -> None:
    """T4.4 (GATE-ML-1): walk-forward reports strictly PIT recent-8Q prevalence, per-year
    and pooled parallel prior-shift diagnostics (raw_platt vs recent8q vs sld_em) across all
    3 models without altering existing production calibration/Model Card metrics."""
    from finintel.ml.supervised.temporal_split import (
        build_expanding_walk_forward_splits,
    )
    from finintel.ml.supervised.train import (
        _build_pooled_prior_shift_diagnostics,
        _metrics,
        _prepare_eval_fold,
        compute_calibration_ece,
        run_expanding_walk_forward_evaluation,
    )
    from tests.unit.test_ml08_model_card import build_ml08_real_shape_fixture

    facts, issuers, regulatory_events = build_ml08_real_shape_fixture()
    as_of = date(2026, 8, 15)
    model_names = ("Baseline_1_AltmanZ", "Baseline_2_Logit", "XGBoost")
    metric_fields = (
        "ece_raw_platt",
        "ece_prior_adjusted_recent8q",
        "ece_sld_em",
        "ece_quantile_raw_platt",
        "ece_quantile_prior_adjusted_recent8q",
        "ece_quantile_sld_em",
        "brier_raw_platt",
        "brier_prior_adjusted_recent8q",
        "brier_sld_em",
        "bss_raw_platt",
        "bss_prior_adjusted_recent8q",
        "bss_sld_em",
    )

    # 1. Multi-year real-shape walk-forward with both classes present in each test fold
    wf_multi = run_expanding_walk_forward_evaluation(
        facts,
        issuers,
        as_of=as_of,
        test_years=(2022, 2023),
        require_exact_filing=False,
        min_unique_positive_issuers=2,
        n_bootstrap=20,
        strict_years=False,
    )
    assert wf_multi["evaluated_years"] == [2022, 2023]
    splits_multi = build_expanding_walk_forward_splits(
        facts,
        issuers,
        test_years=(2022, 2023),
        as_of=as_of,
        require_exact_filing=False,
    )

    for yr in (2022, 2023):
        yr_block = wf_multi["per_year"][str(yr)]
        assert yr_block["test"]["positive_count"] > 0
        tr_prepared = _prepare_eval_fold(
            splits_multi[yr]["train"], target="distress_target"
        )
        cutoff = date(yr, 1, 1)
        tr_hist = tr_prepared.filter(
            (pl.col("period_end_date").cast(pl.Date) < cutoff)
            & (pl.col("_period_available_at").cast(pl.Date) < cutoff)
            & (pl.col("label_available_at").cast(pl.Date) <= cutoff)
        )
        distinct_dates = sorted(
            tr_hist["period_end_date"].cast(pl.Date).unique().to_list()
        )
        last_8q = distinct_dates[-8:]
        tr_recent = tr_hist.filter(
            pl.col("period_end_date").cast(pl.Date).is_in(last_8q)
        )
        expected_recent_prev = float(tr_recent["distress_target"].to_numpy().mean())

        assert yr_block["recent_train_prevalence"] == pytest.approx(
            expected_recent_prev, abs=1e-12
        )
        diag = yr_block["prior_shift_calibration_diagnostics"]
        win = diag["recent_8q_window"]
        assert win["quarters_count"] == len(last_8q)
        assert 1 <= win["quarters_count"] <= 8
        assert win["sample_count"] == int(tr_recent.height)
        assert win["positive_count"] == int((tr_recent["distress_target"] == 1).sum())
        assert win["window_start"] == last_8q[0].isoformat()
        assert win["window_end"] == last_8q[-1].isoformat()
        assert win["window_end"] < cutoff.isoformat()
        assert set(diag["models"].keys()) == set(model_names)

        for m in model_names:
            m_diag = diag["models"][m]
            assert m_diag["source_prior"] == pytest.approx(
                yr_block["calibration_prevalence"], abs=1e-12
            )
            assert m_diag["train_prevalence"] == pytest.approx(
                yr_block["train_prevalence"], abs=1e-12
            )
            assert m_diag["recent_train_prevalence"] == pytest.approx(
                expected_recent_prev, abs=1e-12
            )
            assert isinstance(m_diag["sld_em_estimated_prior"], float)
            assert 0.0 < m_diag["sld_em_estimated_prior"] < 1.0
            for field in metric_fields:
                assert isinstance(m_diag[field], float) and np.isfinite(
                    m_diag[field]
                ), f"per-year {yr} {m}.{field}={m_diag[field]!r}"
            for sub_key in ("raw_platt", "prior_adjusted_recent8q", "sld_em"):
                sub = m_diag[sub_key]
                assert isinstance(sub, dict)
                assert {
                    "ece_uniform",
                    "ece_quantile",
                    "brier_score",
                    "brier_skill_score",
                } <= set(sub.keys())
            # Zero change to production metrics: raw_platt equals existing test metrics exactly
            assert m_diag["ece_raw_platt"] == pytest.approx(
                yr_block["test"]["calibration_ece"][m]["ece_uniform"], abs=1e-12
            )
            assert m_diag["ece_quantile_raw_platt"] == pytest.approx(
                yr_block["test"]["calibration_ece"][m]["ece_quantile"], abs=1e-12
            )
            assert m_diag["brier_raw_platt"] == pytest.approx(
                yr_block["test"]["models"][m]["brier_score"], abs=1e-12
            )
            assert m_diag["bss_raw_platt"] == pytest.approx(
                yr_block["test"]["models"][m]["brier_skill_score"], abs=1e-12
            )

    pooled_diag = wf_multi["pooled_prior_shift_calibration_diagnostics"]
    assert set(pooled_diag.keys()) == set(model_names)
    expected_total_rows = (
        wf_multi["per_year"]["2022"]["test"]["common_sample_count"]
        + wf_multi["per_year"]["2023"]["test"]["common_sample_count"]
    )
    for m in model_names:
        p_diag = pooled_diag[m]
        assert p_diag["n_total_rows"] == expected_total_rows
        assert p_diag["n_valid_rows"] == {
            "raw_platt": expected_total_rows,
            "prior_adjusted_recent8q": expected_total_rows,
            "sld_em": expected_total_rows,
        }
        for field in metric_fields:
            assert isinstance(p_diag[field], float) and np.isfinite(p_diag[field]), (
                f"pooled {m}.{field}={p_diag[field]!r}"
            )
        assert p_diag["brier_raw_platt"] == pytest.approx(
            wf_multi["pooled_oos_cluster_bootstrap"][m]["point"]["brier_score"],
            abs=1e-12,
        )
        assert p_diag["bss_raw_platt"] == pytest.approx(
            wf_multi["pooled_oos_cluster_bootstrap"][m]["point"]["brier_skill_score"],
            abs=1e-12,
        )

    # 2. Regulatory Mode B on 2025 (real-shape fixture has single-class 2025 test fold):
    # strictly PIT recent_train_prevalence & SLD EM prior are computed, while single-class
    # ECE/Brier/BSS stay fail-closed None matching production test.calibration_ece.
    wf_reg = run_expanding_walk_forward_evaluation(
        facts,
        issuers,
        as_of=as_of,
        test_years=(2025,),
        target_mode="REGULATORY_DISTRESS",
        regulatory_events=regulatory_events,
        min_unique_positive_issuers=2,
        n_bootstrap=20,
        strict_years=False,
    )
    assert wf_reg["evaluated_years"] == [2025]
    yr2025 = wf_reg["per_year"]["2025"]
    splits_reg = build_expanding_walk_forward_splits(
        facts,
        issuers,
        test_years=(2025,),
        as_of=as_of,
        target_mode="REGULATORY_DISTRESS",
        regulatory_events=regulatory_events,
    )
    tr_reg = _prepare_eval_fold(splits_reg[2025]["train"], target="distress_target")
    tr_reg_hist = tr_reg.filter(
        (pl.col("period_end_date").cast(pl.Date) < date(2025, 1, 1))
        & (pl.col("_period_available_at").cast(pl.Date) < date(2025, 1, 1))
        & (pl.col("label_available_at").cast(pl.Date) <= date(2025, 1, 1))
    )
    reg_last_8q = sorted(
        tr_reg_hist["period_end_date"].cast(pl.Date).unique().to_list()
    )[-8:]
    expected_reg_prev = float(
        tr_reg_hist.filter(pl.col("period_end_date").cast(pl.Date).is_in(reg_last_8q))[
            "distress_target"
        ]
        .to_numpy()
        .mean()
    )
    assert yr2025["recent_train_prevalence"] == pytest.approx(
        expected_reg_prev, abs=1e-12
    )
    assert (
        yr2025["prior_shift_calibration_diagnostics"]["recent_8q_window"]["window_end"]
        < "2025-01-01"
    )
    for m in model_names:
        m_reg = yr2025["prior_shift_calibration_diagnostics"]["models"][m]
        assert 0.0 < m_reg["sld_em_estimated_prior"] < 1.0
        assert (
            m_reg["ece_raw_platt"]
            == yr2025["test"]["calibration_ece"][m]["ece_uniform"]
        )

    # 3. Partial-year degenerate recent-8Q masking aligns y, prob, and pooled_ref_vec identically
    y_part = np.array([0, 1, 0, 1, 0, 1], dtype=np.int8)
    ref_part = np.array([0.05, 0.05, 0.10, 0.10, 0.10, 0.10], dtype=np.float64)
    p_raw_part = np.array([0.04, 0.40, 0.05, 0.60, 0.08, 0.70], dtype=np.float64)
    p_r8_part = np.array([np.nan, np.nan, 0.04, 0.55, 0.06, 0.65], dtype=np.float64)
    p_sld_part = np.array([0.03, 0.35, 0.04, 0.52, 0.07, 0.62], dtype=np.float64)
    partial_diag = _build_pooled_prior_shift_diagnostics(
        y_part,
        ref_part,
        {m: p_raw_part for m in model_names},
        {m: p_r8_part for m in model_names},
        {m: p_sld_part for m in model_names},
        model_names=model_names,
    )
    xgb_part = partial_diag["XGBoost"]
    assert xgb_part["n_total_rows"] == 6
    assert xgb_part["n_valid_rows"] == {
        "raw_platt": 6,
        "prior_adjusted_recent8q": 4,
        "sld_em": 6,
    }
    expected_ece_4 = compute_calibration_ece(y_part[2:], p_r8_part[2:])
    expected_m_4 = _metrics(
        y_part[2:], p_r8_part[2:], reference_prevalence=ref_part[2:]
    )
    assert xgb_part["ece_prior_adjusted_recent8q"] == pytest.approx(
        expected_ece_4["ece_uniform"], abs=1e-12
    )
    assert xgb_part["brier_prior_adjusted_recent8q"] == pytest.approx(
        expected_m_4["brier_score"], abs=1e-12
    )
    assert xgb_part["bss_prior_adjusted_recent8q"] == pytest.approx(
        expected_m_4["brier_skill_score"], abs=1e-12
    )

    # 4. Empty pooled_y returns {}
    empty_wf = run_expanding_walk_forward_evaluation(
        facts,
        issuers,
        as_of=as_of,
        test_years=(2027,),
        target_mode="REGULATORY_DISTRESS",
        regulatory_events=regulatory_events,
        min_unique_positive_issuers=2,
        n_bootstrap=10,
        strict_years=False,
    )
    assert empty_wf["evaluated_years"] == []
    assert empty_wf["pooled_prior_shift_calibration_diagnostics"] == {}


def test_adjust_prior_shift_subnormal_underflow_negative_zero_and_validation() -> None:
    """T4.4 Fix Round 1 (F1, F3, F6): guards subnormal products (< finfo.tiny) and
    b*(1-p) underflow so normal float64 probabilities never collapse ranking or lose
    accuracy, normalizes -0.0 -> +0.0, and rejects ragged/buffer inputs with
    ContractViolationError."""
    import importlib
    import math

    expit = importlib.import_module("scipy.special").expit
    roc_auc_score = importlib.import_module("sklearn.metrics").roc_auc_score

    from finintel.ml import adjust_prior_shift_probabilities, estimate_sld_em_prior

    def _exact_expit_shift(
        p: np.ndarray[tuple[int, ...], np.dtype[np.float64]],
        pi_s: float,
        pi_t: float,
    ) -> np.ndarray[tuple[int, ...], np.dtype[np.float64]]:
        log_shift = (math.log(pi_t) - math.log1p(-pi_t)) - (
            math.log(pi_s) - math.log1p(-pi_s)
        )
        return np.asarray(expit(np.log(p) - np.log1p(-p) + log_shift), dtype=np.float64)

    # Counterexample 1: normal float64 inputs whose a*p falls into subnormal quantization
    p_rank = np.linspace(2.6e-164, 7.4e-164, 100, dtype=np.float64)
    y_rank = np.array([0] * 50 + [1] * 50, dtype=np.int8)
    adj_rank = adjust_prior_shift_probabilities(
        p_rank, source_prior=1e-200, target_prior=1e-160
    )
    exact_rank = _exact_expit_shift(p_rank, 1e-200, 1e-160)
    assert len(np.unique(adj_rank)) == 100
    assert float(roc_auc_score(y_rank, adj_rank)) == pytest.approx(1.0, abs=1e-12)
    assert float(np.max(np.abs(adj_rank - exact_rank))) < 1e-12

    # Counterexample 2: b*(1-p) underflow with 0.3333 error if unguarded
    p_uf = np.array([1.0 - 1.1102230246251565e-16], dtype=np.float64)
    adj_uf = adjust_prior_shift_probabilities(
        p_uf, source_prior=2.225e-308, target_prior=5e-324
    )
    exact_uf = _exact_expit_shift(p_uf, 2.225e-308, 5e-324)
    assert abs(float(adj_uf[0]) - float(exact_uf[0])) < 1e-12

    # Counterexample 3: subnormal a & b with 0.092 abs / >11% rel error if unguarded
    p_sub = np.array([0.9999, 0.9], dtype=np.float64)
    adj_sub = adjust_prior_shift_probabilities(
        p_sub, source_prior=1e-320, target_prior=1e-323
    )
    exact_sub = _exact_expit_shift(p_sub, 1e-320, 1e-323)
    assert float(np.max(np.abs(adj_sub - exact_sub))) < 1e-12

    # Negative zero normalizes to +0.0 for both unequal and equal priors
    for tgt in (0.0373, 0.0694):
        out_nz = adjust_prior_shift_probabilities(
            np.array([-0.0, 0.5], dtype=np.float64),
            source_prior=0.0694,
            target_prior=tgt,
        )
        assert out_nz[0] == 0.0
        assert math.copysign(1.0, float(out_nz[0])) > 0.0

    # Validation hardening: ragged sequence, bytearray, and memoryview fail closed
    bad_inputs: list[Any] = [
        [[0.1, 0.2], [0.3]],
        bytearray(b"\x00\x01"),
        memoryview(b"\x00\x01"),
    ]
    for bad in bad_inputs:
        with pytest.raises(ContractViolationError):
            adjust_prior_shift_probabilities(bad, source_prior=0.1, target_prior=0.05)
        with pytest.raises(ContractViolationError):
            estimate_sld_em_prior(bad, source_prior=0.1)


def test_recent_train_prevalence_pit_calendar_quarters_and_json_sanitization() -> None:
    """T4.4 Fix Round 1 (F4, F6): direct unit tests for _compute_recent_train_prevalence
    PIT guards, calendar-quarter bucketing (off-cycle dates never compress 8Q), float NaN
    target exclusion, n_quarters validation, ISO datetime string parsing, and strict JSON
    sanitization of non-finite recent_train_prevalence."""
    import json
    import warnings

    from finintel.ml.supervised.train import (
        _build_per_year_prior_shift_diagnostics,
        _compute_recent_train_prevalence,
    )

    cutoff = date(2025, 1, 1)

    # 1. Unpurged future rows must be strictly excluded by all three PIT guards
    unpurged = pl.DataFrame(
        {
            "period_end_date": [
                date(2023, 3, 31),  # valid, y=0
                date(2023, 6, 30),  # valid, y=1
                date(2025, 3, 31),  # period_end_date >= cutoff -> EXCLUDE
                date(2023, 9, 30),  # _period_available_at >= cutoff -> EXCLUDE
                date(2023, 12, 31),  # label_available_at > cutoff -> EXCLUDE
            ],
            "_period_available_at": [
                date(2023, 4, 30),
                date(2023, 7, 31),
                date(2024, 12, 1),
                date(2025, 1, 1),  # == cutoff -> EXCLUDE
                date(2024, 1, 31),
            ],
            "label_available_at": [
                date(2024, 4, 30),
                date(2024, 7, 31),
                date(2024, 12, 31),
                date(2024, 12, 31),
                date(2025, 1, 2),  # > cutoff -> EXCLUDE
            ],
            "distress_target": [0, 1, 1, 1, 1],
        }
    )
    prev_pit, meta_pit = _compute_recent_train_prevalence(unpurged, test_start=cutoff)
    assert prev_pit == pytest.approx(0.5, abs=1e-12)
    assert meta_pit["quarters_count"] == 2
    assert meta_pit["sample_count"] == 2
    assert meta_pit["positive_count"] == 1
    assert meta_pit["window_start"] == "2023-03-31"
    assert meta_pit["window_end"] == "2023-06-30"

    # 2. Off-cycle fiscal date inside Q1 2022 does NOT displace Q1 2021 from an 8Q window
    standard_8q = [
        date(2021, 3, 31),
        date(2021, 6, 30),
        date(2021, 9, 30),
        date(2021, 12, 31),
        date(2022, 3, 31),
        date(2022, 6, 30),
        date(2022, 9, 30),
        date(2022, 12, 31),
    ]
    off_cycle_df = pl.DataFrame(
        {
            "period_end_date": [*standard_8q, date(2022, 2, 28)],
            "_period_available_at": [date(2023, 1, 1)] * 9,
            "label_available_at": [date(2024, 1, 1)] * 9,
            "distress_target": [1, 0, 0, 0, 0, 0, 0, 0, 0],
        }
    )
    prev_oc, meta_oc = _compute_recent_train_prevalence(
        off_cycle_df, test_start=cutoff, n_quarters=8
    )
    assert meta_oc["quarters_count"] == 8
    assert meta_oc["sample_count"] == 9
    assert meta_oc["positive_count"] == 1
    assert meta_oc["window_start"] == "2021-03-31"
    assert prev_oc == pytest.approx(1.0 / 9.0, abs=1e-12)

    # 3. Float64 NaN targets are excluded cleanly with zero RuntimeWarning (never cast to 0)
    nan_target_df = pl.DataFrame(
        {
            "period_end_date": [
                date(2023, 3, 31),
                date(2023, 6, 30),
                date(2023, 9, 30),
            ],
            "_period_available_at": [
                date(2023, 4, 30),
                date(2023, 7, 31),
                date(2023, 10, 31),
            ],
            "label_available_at": [
                date(2024, 4, 30),
                date(2024, 7, 31),
                date(2024, 10, 31),
            ],
            "distress_target": pl.Series([0.0, 1.0, float("nan")], dtype=pl.Float64),
        }
    )
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        prev_nan, meta_nan = _compute_recent_train_prevalence(
            nan_target_df, test_start=cutoff
        )
    assert not [w for w in caught if issubclass(w.category, RuntimeWarning)]
    assert prev_nan == pytest.approx(0.5, abs=1e-12)
    assert meta_nan["sample_count"] == 2
    assert meta_nan["positive_count"] == 1

    # 4. ISO datetime string dates parse cleanly
    iso_df = pl.DataFrame(
        {
            "period_end_date": ["2023-03-31T00:00:00", "2023-06-30T00:00:00"],
            "_period_available_at": ["2023-04-30T00:00:00", "2023-07-31T00:00:00"],
            "label_available_at": ["2024-04-30T00:00:00", "2024-07-31T00:00:00"],
            "distress_target": [0, 1],
        }
    )
    prev_iso, meta_iso = _compute_recent_train_prevalence(iso_df, test_start=cutoff)
    assert prev_iso == pytest.approx(0.5, abs=1e-12)
    assert meta_iso["window_start"] == "2023-03-31"
    assert meta_iso["window_end"] == "2023-06-30"

    # 5. n_quarters <= 0 or bool raises ContractViolationError
    bad_nq: list[Any] = [0, -3, False, True]
    for nq in bad_nq:
        with pytest.raises(ContractViolationError):
            _compute_recent_train_prevalence(unpurged, test_start=cutoff, n_quarters=nq)

    # 6. Non-finite recent_train_prevalence & all-NaN p_raw sanitize cleanly for strict JSON
    model_names = ("Baseline_1_AltmanZ", "Baseline_2_Logit", "XGBoost")
    y_small = np.array([0, 1, 0, 1], dtype=np.int8)
    p_small = np.array([0.1, 0.8, 0.2, 0.7], dtype=np.float64)
    diag_nan, adj_r8_nan, _ = _build_per_year_prior_shift_diagnostics(
        y_small,
        {m: p_small for m in model_names},
        source_prior=0.10,
        recent_train_prevalence=float("nan"),
        recent_8q_window=meta_pit,
        model_names=model_names,
    )
    for m in model_names:
        assert diag_nan["models"][m]["recent_train_prevalence"] is None
        assert diag_nan["models"][m]["prior_adjusted_recent8q"] is None
        assert adj_r8_nan[m] is None
    assert json.dumps(diag_nan, allow_nan=False)

    diag_all_nan, adj_r8_all_nan, adj_sld_all_nan = (
        _build_per_year_prior_shift_diagnostics(
            y_small,
            {m: np.full(4, np.nan, dtype=np.float64) for m in model_names},
            source_prior=0.10,
            recent_train_prevalence=0.05,
            recent_8q_window=meta_pit,
            model_names=model_names,
        )
    )
    for m in model_names:
        assert adj_r8_all_nan[m] is None
        assert adj_sld_all_nan[m] is None
        assert diag_all_nan["models"][m]["prior_adjusted_recent8q"] is None
        assert diag_all_nan["models"][m]["sld_em"] is None


def test_walk_forward_prior_shift_uses_calibration_prevalence_and_exact_per_year_math() -> (
    None
):
    """T4.4 Fix Round 1 (Ruling R15, F2, F5, F6): verifies TrainingResult.calibration_prevalence
    equals mean(y_cal), is used as Saerens/SLD source_prior (while train_prevalence remains BSS
    climatology), per-year and concatenated pooled prior-shift diagnostics match explicit calls
    (max_iter=500) to < 1e-12 (killing no-op/swap/cross-year-peeking mutants), and full walk-
    forward report serializes under strict json.dumps(..., allow_nan=False)."""
    import json

    from finintel.ml import adjust_prior_shift_probabilities, estimate_sld_em_prior
    from finintel.ml.supervised.temporal_split import (
        build_expanding_walk_forward_splits,
    )
    from finintel.ml.supervised.train import (
        SECTOR_ADJUSTED_FEATURES,
        _metrics,
        _prepare_eval_fold,
        _score_three_models,
        compute_calibration_ece,
        run_expanding_walk_forward_evaluation,
        train_distress_model,
    )
    from tests.unit.test_ml08_model_card import build_ml08_real_shape_fixture

    facts, issuers, _ = build_ml08_real_shape_fixture()
    as_of = date(2026, 8, 15)
    test_years = (2022, 2023)
    model_names = ("Baseline_1_AltmanZ", "Baseline_2_Logit", "XGBoost")

    wf = run_expanding_walk_forward_evaluation(
        facts,
        issuers,
        as_of=as_of,
        test_years=test_years,
        require_exact_filing=False,
        min_unique_positive_issuers=2,
        n_bootstrap=20,
        strict_years=False,
    )
    # Strict JSON compliance across the full walk-forward report
    assert json.dumps(wf, allow_nan=False)

    splits = build_expanding_walk_forward_splits(
        facts,
        issuers,
        test_years=test_years,
        as_of=as_of,
        require_exact_filing=False,
    )

    exp_y_list: list[np.ndarray[tuple[int, ...], np.dtype[np.int8]]] = []
    exp_ref_list: list[np.ndarray[tuple[int, ...], np.dtype[np.float64]]] = []
    exp_r8_by_model: dict[
        str, list[np.ndarray[tuple[int, ...], np.dtype[np.float64]]]
    ] = {m: [] for m in model_names}
    exp_sld_by_model: dict[
        str, list[np.ndarray[tuple[int, ...], np.dtype[np.float64]]]
    ] = {m: [] for m in model_names}

    for yr in test_years:
        tr_df = splits[yr]["train"]
        te_df = splits[yr]["test"]
        trained = train_distress_model(
            tr_df,
            validation=None,
            features=SECTOR_ADJUSTED_FEATURES,
            min_unique_positive_issuers=2,
        )
        # Ruling R15: calibration_prevalence is strictly defined on the calibration window
        assert trained.calibration_prevalence is not None
        assert 0.0 < trained.calibration_prevalence < 1.0
        cal_dates_raw = trained.temporal_validation_windows["calibration"]
        assert isinstance(cal_dates_raw, list)
        cal_dates = sorted(date.fromisoformat(d) for d in cal_dates_raw)
        tr_cal = _prepare_eval_fold(tr_df, target="distress_target").filter(
            pl.col("period_end_date").cast(pl.Date).is_in(cal_dates)
            & pl.col("altman_z_double_prime").is_finite()
        )
        expected_cal_prev = float(tr_cal["distress_target"].to_numpy().mean())
        assert trained.calibration_prevalence == pytest.approx(
            expected_cal_prev, abs=1e-12
        )
        assert trained.calibration_prevalence != pytest.approx(
            trained.train_prevalence, abs=1e-6
        )

        yr_block = wf["per_year"][str(yr)]
        recent_prev = yr_block["recent_train_prevalence"]
        assert isinstance(recent_prev, float) and 0.0 < recent_prev < 1.0

        te_prep = _prepare_eval_fold(te_df, target="distress_target")
        y_t, alt_p, log_p, xgb_p, common = _score_three_models(
            trained, te_prep, target="distress_target"
        )
        y_c = y_t[common]
        raw_map = {
            "Baseline_1_AltmanZ": alt_p[common],
            "Baseline_2_Logit": log_p[common],
            "XGBoost": xgb_p[common],
        }
        exp_y_list.append(y_c)
        exp_ref_list.append(
            np.full(int(y_c.size), trained.train_prevalence, dtype=np.float64)
        )

        diag_models = yr_block["prior_shift_calibration_diagnostics"]["models"]
        for m in model_names:
            m_diag = diag_models[m]
            # Ruling R15: source_prior is calibration_prevalence; train_prevalence also reported
            assert m_diag["source_prior"] == pytest.approx(
                trained.calibration_prevalence, abs=1e-12
            )
            assert m_diag["train_prevalence"] == pytest.approx(
                trained.train_prevalence, abs=1e-12
            )

            p_raw = raw_map[m]
            p_r8 = adjust_prior_shift_probabilities(
                p_raw,
                source_prior=trained.calibration_prevalence,
                target_prior=recent_prev,
            )
            sld_pi, p_sld = estimate_sld_em_prior(
                p_raw, source_prior=trained.calibration_prevalence, max_iter=500
            )
            exp_r8_by_model[m].append(p_r8)
            exp_sld_by_model[m].append(p_sld)

            ece_r8 = compute_calibration_ece(y_c, p_r8)
            met_r8 = _metrics(y_c, p_r8, reference_prevalence=trained.train_prevalence)
            ece_sld = compute_calibration_ece(y_c, p_sld)
            met_sld = _metrics(
                y_c, p_sld, reference_prevalence=trained.train_prevalence
            )

            assert m_diag["sld_em_estimated_prior"] == pytest.approx(sld_pi, abs=1e-12)
            assert m_diag["ece_prior_adjusted_recent8q"] == pytest.approx(
                ece_r8["ece_uniform"], abs=1e-12
            )
            assert m_diag["ece_quantile_prior_adjusted_recent8q"] == pytest.approx(
                ece_r8["ece_quantile"], abs=1e-12
            )
            assert m_diag["brier_prior_adjusted_recent8q"] == pytest.approx(
                met_r8["brier_score"], abs=1e-12
            )
            assert m_diag["bss_prior_adjusted_recent8q"] == pytest.approx(
                met_r8["brier_skill_score"], abs=1e-12
            )
            assert m_diag["ece_sld_em"] == pytest.approx(
                ece_sld["ece_uniform"], abs=1e-12
            )
            assert m_diag["ece_quantile_sld_em"] == pytest.approx(
                ece_sld["ece_quantile"], abs=1e-12
            )
            assert m_diag["brier_sld_em"] == pytest.approx(
                met_sld["brier_score"], abs=1e-12
            )
            assert m_diag["bss_sld_em"] == pytest.approx(
                met_sld["brier_skill_score"], abs=1e-12
            )

    # Pooled exact parity: strictly concatenated per-year adjusted probabilities (zero cross-year peek)
    all_y = np.concatenate(exp_y_list)
    all_ref = np.concatenate(exp_ref_list)
    pooled_diag = wf["pooled_prior_shift_calibration_diagnostics"]
    for m in model_names:
        p_r8_pool = np.concatenate(exp_r8_by_model[m])
        p_sld_pool = np.concatenate(exp_sld_by_model[m])
        ece_r8_p = compute_calibration_ece(all_y, p_r8_pool)
        met_r8_p = _metrics(all_y, p_r8_pool, reference_prevalence=all_ref)
        ece_sld_p = compute_calibration_ece(all_y, p_sld_pool)
        met_sld_p = _metrics(all_y, p_sld_pool, reference_prevalence=all_ref)

        p_diag = pooled_diag[m]
        assert p_diag["ece_prior_adjusted_recent8q"] == pytest.approx(
            ece_r8_p["ece_uniform"], abs=1e-12
        )
        assert p_diag["ece_quantile_prior_adjusted_recent8q"] == pytest.approx(
            ece_r8_p["ece_quantile"], abs=1e-12
        )
        assert p_diag["brier_prior_adjusted_recent8q"] == pytest.approx(
            met_r8_p["brier_score"], abs=1e-12
        )
        assert p_diag["bss_prior_adjusted_recent8q"] == pytest.approx(
            met_r8_p["brier_skill_score"], abs=1e-12
        )
        assert p_diag["ece_sld_em"] == pytest.approx(
            ece_sld_p["ece_uniform"], abs=1e-12
        )
        assert p_diag["ece_quantile_sld_em"] == pytest.approx(
            ece_sld_p["ece_quantile"], abs=1e-12
        )
        assert p_diag["brier_sld_em"] == pytest.approx(
            met_sld_p["brier_score"], abs=1e-12
        )
        assert p_diag["bss_sld_em"] == pytest.approx(
            met_sld_p["brier_skill_score"], abs=1e-12
        )


def test_has_observed_feature_medians_handles_boolean_numeric_null_and_rejects_strings() -> (
    None
):
    """Pre-T3.6 hotfix: _has_observed_feature_medians supports Boolean & numeric dtypes,
    returns False for all-null / non-finite / pl.Null / missing / empty inputs, and fails
    closed with ContractViolationError on string or other non-numeric/non-boolean dtypes."""
    from decimal import Decimal

    from finintel.ml.supervised.train import _has_observed_feature_medians

    # 1. pl.Boolean mixed (True, False, None) -> True
    bool_mixed = pl.DataFrame(
        {"is_filed_late": pl.Series([True, False, None], dtype=pl.Boolean)}
    )
    assert _has_observed_feature_medians(bool_mixed, ("is_filed_late",)) is True

    # 2. pl.Boolean all-False and all-True -> True
    bool_all_false = pl.DataFrame(
        {"is_filed_late": pl.Series([False, False], dtype=pl.Boolean)}
    )
    bool_all_true = pl.DataFrame(
        {"is_filed_late": pl.Series([True, True], dtype=pl.Boolean)}
    )
    assert _has_observed_feature_medians(bool_all_false, ("is_filed_late",)) is True
    assert _has_observed_feature_medians(bool_all_true, ("is_filed_late",)) is True

    # 3. pl.Boolean all-None -> False
    bool_all_none = pl.DataFrame(
        {"is_filed_late": pl.Series([None, None], dtype=pl.Boolean)}
    )
    assert _has_observed_feature_medians(bool_all_none, ("is_filed_late",)) is False

    # 4. pl.Null column -> False
    null_col = pl.DataFrame({"x": pl.Series([None, None], dtype=pl.Null)})
    assert _has_observed_feature_medians(null_col, ("x",)) is False

    # 5. pl.String (including numeric strings like "1.0") and non-numeric dtypes -> fail closed
    for bad_frame in (
        pl.DataFrame({"x": pl.Series(["1.0", "2.5"], dtype=pl.String)}),
        pl.DataFrame({"x": pl.Series(["true", "false"], dtype=pl.String)}),
        pl.DataFrame({"x": pl.Series([date(2022, 3, 31)], dtype=pl.Date)}),
    ):
        with pytest.raises(
            ContractViolationError,
            match=r"Feature column 'x' must be numeric or boolean",
        ):
            _has_observed_feature_medians(bad_frame, ("x",))

    # 6. Numeric Float64 with only NaN / +inf / -inf / None -> False; >= 1 finite -> True
    non_finite_only = pl.DataFrame(
        {
            "x": pl.Series(
                [float("nan"), float("inf"), float("-inf"), None],
                dtype=pl.Float64,
            )
        }
    )
    assert _has_observed_feature_medians(non_finite_only, ("x",)) is False

    with_one_finite = pl.DataFrame(
        {
            "x": pl.Series(
                [float("nan"), float("inf"), float("-inf"), None, 0.0],
                dtype=pl.Float64,
            )
        }
    )
    assert _has_observed_feature_medians(with_one_finite, ("x",)) is True

    # 7. Int*, UInt*, and Decimal dtypes
    numeric_types_ok = pl.DataFrame(
        {
            "i": pl.Series([None, -3], dtype=pl.Int64),
            "u": pl.Series([None, 2], dtype=pl.UInt16),
            "d": pl.Series([None, Decimal("1.25")], dtype=pl.Decimal(10, 2)),
            "b": pl.Series([None, False], dtype=pl.Boolean),
        }
    )
    assert _has_observed_feature_medians(numeric_types_ok, ("i", "u", "d", "b")) is True

    decimal_all_null = pl.DataFrame(
        {"d": pl.Series([None, None], dtype=pl.Decimal(10, 2))}
    )
    assert _has_observed_feature_medians(decimal_all_null, ("d",)) is False

    # 8. Multi-feature tuple fails when any single feature lacks observed finite values
    mixed_multi = pl.DataFrame(
        {
            "ok_bool": pl.Series([True, False], dtype=pl.Boolean),
            "bad_float": pl.Series([float("nan"), float("inf")], dtype=pl.Float64),
            "null_bool": pl.Series([None, None], dtype=pl.Boolean),
        }
    )
    assert _has_observed_feature_medians(mixed_multi, ("ok_bool", "bad_float")) is False
    assert _has_observed_feature_medians(mixed_multi, ("ok_bool", "null_bool")) is False

    # 9. Missing column and empty frame -> False
    assert (
        _has_observed_feature_medians(bool_mixed, ("is_filed_late", "missing_col"))
        is False
    )
    empty_frame = pl.DataFrame(schema={"roa": pl.Float64, "is_filed_late": pl.Boolean})
    assert _has_observed_feature_medians(empty_frame, ("roa", "is_filed_late")) is False


def test_is_filed_late_ablation_trains_and_scores_with_boolean_feature_end_to_end() -> (
    None
):
    """Pre-T3.6 hotfix E2E: train_distress_model(..., features=IS_FILED_LATE_ABLATION_FEATURES)
    and score_distress_model(...) succeed cleanly on a synthetic PIT panel whose is_filed_late
    column has genuine pl.Boolean dtype containing True, False, and None."""
    from finintel.ml.supervised.train import (
        IS_FILED_LATE_ABLATION_FEATURES,
        NEGATIVE,
        POSITIVE,
        SECTOR_ADJUSTED_FEATURES,
        score_distress_model,
        train_distress_model,
    )

    quarter_ends = {1: (3, 31), 2: (6, 30), 3: (9, 30), 4: (12, 31)}
    rng = np.random.default_rng(2026)

    def _build_panel(years: tuple[int, ...]) -> pl.DataFrame:
        rows: list[dict[str, Any]] = []
        for year in years:
            for quarter in range(1, 5):
                month, day = quarter_ends[quarter]
                pend = date(year, month, day)
                avail = pend + timedelta(days=30)
                label_avail = pend + timedelta(days=365)
                for idx in range(12):
                    distressed = idx < 4
                    row: dict[str, Any] = {
                        "issuer_id": f"SYN{idx:02d}",
                        "statement_scope": "CONSOLIDATED",
                        "period_type": "QUARTER",
                        "fiscal_year": year,
                        "fiscal_quarter": quarter,
                        "period_end_date": pend,
                        "_period_available_at": avail,
                        "label_available_at": label_avail,
                        "accounting_regime": "CORPORATE",
                        "taxonomy_version": "VAS_TT200_2014",
                        "industry_level2": "MANUFACTURING"
                        if idx % 2 == 0
                        else "RETAIL",
                        "already_distressed_at_t": False,
                        "distress_target": 1 if distressed else 0,
                    }
                    for feat in SECTOR_ADJUSTED_FEATURES:
                        noise = float(rng.normal(0.0, 0.15))
                        if feat in NEGATIVE:
                            row[feat] = (-1.2 if distressed else 1.4) + noise
                        elif feat in POSITIVE:
                            row[feat] = (1.5 if distressed else 0.2) + noise
                        else:
                            row[feat] = 0.5 + noise
                    if idx % 4 == 0:
                        late_val: bool | None = None
                    elif distressed:
                        late_val = True
                    else:
                        late_val = idx == 5
                    row["is_filed_late"] = late_val
                    rows.append(row)
        return pl.DataFrame(rows).with_columns(
            pl.col("is_filed_late").cast(pl.Boolean),
            pl.col("distress_target").cast(pl.Int8),
        )

    train_df = _build_panel((2018, 2019, 2020, 2021))
    score_df = _build_panel((2023,)).filter(pl.col("fiscal_quarter") <= 2)

    assert train_df.schema["is_filed_late"] == pl.Boolean
    assert score_df.schema["is_filed_late"] == pl.Boolean
    assert {True, False, None} <= set(train_df["is_filed_late"].to_list())
    assert {True, False, None} <= set(score_df["is_filed_late"].to_list())

    trained = train_distress_model(
        train_df,
        validation=None,
        features=IS_FILED_LATE_ABLATION_FEATURES,
        min_unique_positive_issuers=3,
    )
    assert trained.preprocessor.features == IS_FILED_LATE_ABLATION_FEATURES
    assert "is_filed_late" in trained.features
    assert "is_filed_late_missing" in trained.features
    assert trained.oof_strategy == "PURGED_TEMPORAL_OOF"
    assert (
        trained.temporal_validation_windows["early_stopping_mode"]
        == "PURGED_TEMPORAL_EARLY_STOPPING"
    )
    stop_dates = trained.temporal_validation_windows["early_stopping"]
    stop_avail = trained.temporal_validation_windows[
        "early_stopping_labels_available_at"
    ]
    cal_dates = trained.temporal_validation_windows["calibration"]
    assert isinstance(stop_dates, list) and len(stop_dates) > 0
    assert isinstance(stop_avail, list) and len(stop_avail) > 0
    assert isinstance(cal_dates, list) and len(cal_dates) > 0
    assert max(stop_avail) <= min(cal_dates)

    scored = score_distress_model(trained, score_df)
    assert scored.height == score_df.height
    probs = scored["calibrated_distress_prob"].to_numpy()
    margins = scored["distress_risk_score"].to_numpy()
    assert np.all(np.isfinite(probs))
    assert np.all((probs > 0.0) & (probs < 1.0))
    assert np.all(np.isfinite(margins))
    assert scored["risk_tier"].null_count() == 0
    assert set(scored["risk_tier"].to_list()) <= {"R1", "R2", "R3", "R4", "R5"}

    # All-None pl.Boolean in early training quarters (2018-Q1..Q2) must be skipped by
    # _select_valid_stopping_folds without crashing and still fit cleanly on later folds.
    early_null_bool_train = train_df.with_columns(
        pl.when((pl.col("fiscal_year") == 2018) & (pl.col("fiscal_quarter") <= 2))
        .then(pl.lit(None, dtype=pl.Boolean))
        .otherwise(pl.col("is_filed_late"))
        .alias("is_filed_late")
    )
    assert early_null_bool_train.schema["is_filed_late"] == pl.Boolean
    trained_skip = train_distress_model(
        early_null_bool_train,
        validation=None,
        features=IS_FILED_LATE_ABLATION_FEATURES,
        min_unique_positive_issuers=3,
    )
    assert trained_skip.oof_strategy == "PURGED_TEMPORAL_OOF"
    assert (
        trained_skip.temporal_validation_windows["early_stopping_mode"]
        == "PURGED_TEMPORAL_EARLY_STOPPING"
    )
    skip_stop_dates = trained_skip.temporal_validation_windows["early_stopping"]
    assert isinstance(skip_stop_dates, list) and len(skip_stop_dates) > 0
    assert min(skip_stop_dates) > min(stop_dates)
    scored_skip = score_distress_model(trained_skip, score_df)
    assert scored_skip.height == score_df.height
    assert np.all(np.isfinite(scored_skip["calibrated_distress_prob"].to_numpy()))


def _build_t54_archetype_frame(
    n_per_group: int,
    *,
    seed: int,
    period_end: date = date(2022, 3, 31),
    avail_date: date | None = date(2022, 4, 25),
    include_avail_col: bool = True,
    prefix: str = "TR",
) -> pl.DataFrame:
    """Create 3 clearly separated accounting archetypes with null ICB codes for T5.4 tests."""
    from finintel.ml.unsupervised import UNSUPERVISED_FEATURE_SET

    rng = np.random.default_rng(seed)
    # 3 distinct corporate profiles:
    # 0: High profitability, strong liquidity, low leverage
    # 1: Low margin, heavy leverage, long cash conversion cycle
    # 2: Moderate profitability, high asset turnover, lean working capital
    centers: tuple[dict[str, float], ...] = (
        {
            "roa": 0.22,
            "ebit_margin": 0.30,
            "roic": 0.28,
            "current_ratio": 3.8,
            "cash_ratio": 1.8,
            "liabilities_to_assets": 0.18,
            "financial_debt_to_assets": 0.05,
            "interest_coverage": 22.0,
            "asset_turnover": 0.85,
            "cash_conversion_cycle": 35.0,
            "fcf_to_revenue": 0.18,
            "accruals_to_assets": -0.04,
            "debt_to_equity": 0.22,
        },
        {
            "roa": -0.06,
            "ebit_margin": -0.08,
            "roic": -0.05,
            "current_ratio": 0.65,
            "cash_ratio": 0.08,
            "liabilities_to_assets": 0.86,
            "financial_debt_to_assets": 0.58,
            "interest_coverage": 0.4,
            "asset_turnover": 0.35,
            "cash_conversion_cycle": 240.0,
            "fcf_to_revenue": -0.15,
            "accruals_to_assets": 0.11,
            "debt_to_equity": 5.8,
        },
        {
            "roa": 0.07,
            "ebit_margin": 0.06,
            "roic": 0.11,
            "current_ratio": 1.45,
            "cash_ratio": 0.35,
            "liabilities_to_assets": 0.52,
            "financial_debt_to_assets": 0.22,
            "interest_coverage": 6.5,
            "asset_turnover": 2.60,
            "cash_conversion_cycle": 12.0,
            "fcf_to_revenue": 0.04,
            "accruals_to_assets": 0.01,
            "debt_to_equity": 1.10,
        },
    )
    rows: list[dict[str, Any]] = []
    idx = 0
    for grp, center in enumerate(centers):
        for k in range(n_per_group):
            row: dict[str, Any] = {
                "issuer_id": f"{prefix}_{grp}_{k:02d}",
                "accounting_regime": "CORPORATE",
                "statement_scope": "CONSOLIDATED",
                "period_type": "QUARTER",
                "fiscal_year": period_end.year,
                "fiscal_quarter": (period_end.month - 1) // 3 + 1,
                "period_end_date": period_end,
                "icb_code_level2": None,
                "icb_code_level3": None,
            }
            if include_avail_col:
                row["_period_available_at"] = avail_date
            for feat in (*UNSUPERVISED_FEATURE_SET, "debt_to_equity"):
                base = center[feat]
                scale = max(abs(base) * 0.06, 0.01)
                row[feat] = float(base + rng.normal(0.0, scale))
            rows.append(row)
            idx += 1
    df = pl.DataFrame(rows).with_columns(
        pl.col("icb_code_level2").cast(pl.String),
        pl.col("icb_code_level3").cast(pl.String),
    )
    if include_avail_col:
        df = df.with_columns(pl.col("_period_available_at").cast(pl.Date))
    return df


def test_pit_cluster_peer_standardization_fits_train_only_and_populates_peer_medians() -> (
    None
):
    """T5.4 (PLAN_05): Train-only PIT accounting clustering restores non-empty peer imputation with 0% leakage."""
    from finintel.ml.supervised.temporal_split import (
        PIT_PEER_CLUSTER_COL,
        SECTOR_RAW_TO_Z,
        attach_pit_cluster_peer_features,
    )
    from finintel.ml.unsupervised import (
        UNSUPERVISED_FEATURE_SET,
        CrossSectionalPreprocessor,
    )

    assert PIT_PEER_CLUSTER_COL == "pit_peer_cluster_id"
    train_df = _build_t54_archetype_frame(
        20,
        seed=101,
        period_end=date(2022, 3, 31),
        avail_date=date(2022, 4, 20),
        prefix="TR",
    )
    test_df = _build_t54_archetype_frame(
        15,
        seed=202,
        period_end=date(2023, 3, 31),
        avail_date=date(2023, 4, 20),
        prefix="TE",
    )

    train_out, test_out = attach_pit_cluster_peer_features(
        train_df, test_df, min_cluster_peers=10
    )

    # 100% non-null pit_peer_cluster_id for corporate rows in both splits, exact order preserved.
    assert train_out.height == train_df.height
    assert test_out.height == test_df.height
    assert train_out["issuer_id"].to_list() == train_df["issuer_id"].to_list()
    assert test_out["issuer_id"].to_list() == test_df["issuer_id"].to_list()
    assert train_out.schema[PIT_PEER_CLUSTER_COL] == pl.String
    assert test_out.schema[PIT_PEER_CLUSTER_COL] == pl.String
    assert train_out[PIT_PEER_CLUSTER_COL].null_count() == 0
    assert test_out[PIT_PEER_CLUSTER_COL].null_count() == 0
    assert train_out[PIT_PEER_CLUSTER_COL].n_unique() >= 3
    for z_col in SECTOR_RAW_TO_Z.values():
        assert z_col in train_out.columns
        assert z_col in test_out.columns
        assert train_out[z_col].null_count() == 0
        assert test_out[z_col].null_count() == 0
        assert np.all(np.isfinite(train_out[z_col].to_numpy()))
        assert np.all(np.isfinite(test_out[z_col].to_numpy()))

    # Non-empty peer median table (prep._industry.height >= 3) vs 0-row dead ICB table.
    prep = CrossSectionalPreprocessor(
        UNSUPERVISED_FEATURE_SET, peer_group_col=PIT_PEER_CLUSTER_COL
    ).fit(train_out)
    assert prep._industry is not None
    assert prep._industry.height >= 3
    global_roa_med = prep._medians["roa"]
    assert global_roa_med is not None

    # A None cell in test_df is imputed with its OWN cluster's training median, not global median.
    ind_map = {
        row[PIT_PEER_CLUSTER_COL]: float(row["roa_industry_median"])
        for row in prep._industry.iter_rows(named=True)
    }
    distinct_clusters = [
        cid for cid, med in ind_map.items() if abs(med - global_roa_med) > 0.05
    ]
    assert len(distinct_clusters) >= 2
    target_cluster = distinct_clusters[0]
    probe_row = test_out.filter(pl.col(PIT_PEER_CLUSTER_COL) == target_cluster).head(1)
    assert probe_row.height == 1
    probe_with_null = probe_row.with_columns(
        pl.lit(None, dtype=pl.Float64).alias("roa")
    )
    imputed_probe = prep.impute(probe_with_null)
    assert imputed_probe["roa"][0] == pytest.approx(ind_map[target_cluster], abs=1e-9)
    assert abs(float(imputed_probe["roa"][0]) - global_roa_med) > 0.05

    # Zero leakage: drastically perturbing test_df (100x shift + sign flip) leaves
    # train_out's pit_peer_cluster_id, train_out's sector_z_*, and prep._industry bit-for-bit identical.
    perturbed_test = test_df.with_columns(
        *(
            (-100.0 * pl.col(col) + 5000.0).alias(col)
            for col in (*UNSUPERVISED_FEATURE_SET, "debt_to_equity")
        )
    )
    train_out_pert, _ = attach_pit_cluster_peer_features(
        train_df, perturbed_test, min_cluster_peers=10
    )
    prep_pert = CrossSectionalPreprocessor(
        UNSUPERVISED_FEATURE_SET, peer_group_col=PIT_PEER_CLUSTER_COL
    ).fit(train_out_pert)

    assert (
        train_out[PIT_PEER_CLUSTER_COL].to_list()
        == train_out_pert[PIT_PEER_CLUSTER_COL].to_list()
    )
    for z_col in SECTOR_RAW_TO_Z.values():
        assert np.array_equal(
            train_out[z_col].to_numpy(),
            train_out_pert[z_col].to_numpy(),
            equal_nan=True,
        )
    assert prep_pert._industry is not None
    assert prep._industry.equals(prep_pert._industry)

    # Idempotency & zero ICB dependence.
    train_rerun, test_rerun = attach_pit_cluster_peer_features(
        train_out, test_out, min_cluster_peers=10
    )
    assert (
        train_rerun[PIT_PEER_CLUSTER_COL].to_list()
        == train_out[PIT_PEER_CLUSTER_COL].to_list()
    )
    assert (
        test_rerun[PIT_PEER_CLUSTER_COL].to_list()
        == test_out[PIT_PEER_CLUSTER_COL].to_list()
    )
    for z_col in SECTOR_RAW_TO_Z.values():
        assert np.array_equal(
            train_rerun[z_col].to_numpy(), train_out[z_col].to_numpy(), equal_nan=True
        )

    icb_contaminated_train = train_df.with_columns(
        pl.Series("icb_code_level2", [f"ICB_{i % 4}" for i in range(train_df.height)])
    )
    icb_contaminated_test = test_df.with_columns(
        pl.Series(
            "icb_code_level2", [f"ICB_{(i + 2) % 4}" for i in range(test_df.height)]
        )
    )
    train_icb_out, test_icb_out = attach_pit_cluster_peer_features(
        icb_contaminated_train, icb_contaminated_test, min_cluster_peers=10
    )
    assert (
        train_icb_out[PIT_PEER_CLUSTER_COL].to_list()
        == train_out[PIT_PEER_CLUSTER_COL].to_list()
    )
    assert (
        test_icb_out[PIT_PEER_CLUSTER_COL].to_list()
        == test_out[PIT_PEER_CLUSTER_COL].to_list()
    )


def test_pit_cluster_peer_z_boundaries_iqr_zero_fallback_loo_and_non_corporate() -> (
    None
):
    """T5.4: Exact min_cluster_peers boundary, IQR<=1e-12 global fallback, B-07 LOO, static path & non-corporate."""
    from finintel.ml.supervised.temporal_split import (
        PIT_PEER_CLUSTER_COL,
        attach_pit_cluster_peer_features,
        attach_pit_sector_z_features,
    )

    def _expected_loo_z(val: float, pool: list[float]) -> float:
        arr = np.asarray(pool, dtype=np.float64)
        q25, med, q75 = np.quantile(arr, [0.25, 0.50, 0.75], method="linear")
        scale = max(float(q75 - q25) * 0.7413011, 1e-6)
        return float(np.clip((val - float(med)) / scale, -5.0, 5.0))

    from collections.abc import Sequence

    def _mk_cluster_frame(
        specs: Sequence[tuple[str, str, date | None, float]],
        *,
        include_avail: bool = True,
    ) -> pl.DataFrame:
        rows: list[dict[str, Any]] = []
        for idx, (iid, cid, avail, ebit) in enumerate(specs):
            row: dict[str, Any] = {
                "issuer_id": iid,
                "accounting_regime": "CORPORATE",
                "statement_scope": "CONSOLIDATED",
                "period_type": "QUARTER",
                "fiscal_year": 2023,
                "fiscal_quarter": 1,
                "period_end_date": date(2023, 3, 31),
                PIT_PEER_CLUSTER_COL: cid,
                "cash_conversion_cycle": 30.0 + float(idx),
                "asset_turnover": 0.5 + 0.05 * float(idx),
                "debt_to_equity": 0.4 + 0.1 * float(idx),
                "ebit_margin": ebit,
            }
            if include_avail:
                row["_period_available_at"] = avail
            rows.append(row)
        df = pl.DataFrame(rows)
        if include_avail:
            df = df.with_columns(pl.col("_period_available_at").cast(pl.Date))
        return df

    # 1. Exact min_cluster_peers=10 boundary (B-07 LOO count excludes self).
    # Cluster A peers: values near 0.50..0.59; Cluster B peers: values near -0.40..-0.29.
    d0 = date(2023, 4, 20)
    d_late = date(2023, 5, 1)
    probe_val = 0.55
    cluster_a_9_peers = [0.50 + 0.01 * i for i in range(9)]
    cluster_b_12_peers = [-0.40 + 0.01 * i for i in range(12)]
    specs_9 = (
        [("PROBE", "cluster_0", d0, probe_val)]
        + [(f"A{i}", "cluster_0", d0, v) for i, v in enumerate(cluster_a_9_peers)]
        + [(f"B{i}", "cluster_1", d0, v) for i, v in enumerate(cluster_b_12_peers)]
        # Late filer in cluster_0 arriving AFTER d0 must NOT leak into d0!
        + [("LATE_A", "cluster_0", d_late, 0.99)]
    )
    out_9 = attach_pit_sector_z_features(
        _mk_cluster_frame(specs_9), mode="PIT_ACCOUNTING_CLUSTER", min_cluster_peers=10
    )
    z_probe_9 = out_9.filter(pl.col("issuer_id") == "PROBE")["sector_z_ebit_margin"][0]
    expected_global_9 = _expected_loo_z(
        probe_val, cluster_a_9_peers + cluster_b_12_peers
    )
    assert z_probe_9 == pytest.approx(expected_global_9, abs=1e-12)

    # Add a 10th same-day peer in cluster_0 -> LOO peer count == 10 -> uses cluster_0 pool!
    cluster_a_10_peers = [*cluster_a_9_peers, 0.59]
    specs_10 = (
        [("PROBE", "cluster_0", d0, probe_val)]
        + [(f"A{i}", "cluster_0", d0, v) for i, v in enumerate(cluster_a_10_peers)]
        + [(f"B{i}", "cluster_1", d0, v) for i, v in enumerate(cluster_b_12_peers)]
        + [("LATE_A", "cluster_0", d_late, 0.99)]
    )
    out_10 = attach_pit_sector_z_features(
        _mk_cluster_frame(specs_10), mode="PIT_ACCOUNTING_CLUSTER", min_cluster_peers=10
    )
    z_probe_10 = out_10.filter(pl.col("issuer_id") == "PROBE")["sector_z_ebit_margin"][
        0
    ]
    expected_cluster_10 = _expected_loo_z(probe_val, cluster_a_10_peers)
    expected_global_10 = _expected_loo_z(
        probe_val, cluster_a_10_peers + cluster_b_12_peers
    )
    assert z_probe_10 == pytest.approx(expected_cluster_10, abs=1e-12)
    assert abs(z_probe_10 - expected_global_10) > 0.5

    # 2. Zero-spread cluster guard (IQR <= 1e-12) falls back to global cohort instead of clipping +/-5.
    zero_spread_peers = [0.10] * 11
    specs_zero_iqr = (
        [("PROBE_Z", "cluster_zero", d0, 0.11)]
        + [(f"Z{i}", "cluster_zero", d0, v) for i, v in enumerate(zero_spread_peers)]
        + [(f"B{i}", "cluster_1", d0, v) for i, v in enumerate(cluster_b_12_peers)]
    )
    out_zero_iqr = attach_pit_sector_z_features(
        _mk_cluster_frame(specs_zero_iqr),
        mode="PIT_ACCOUNTING_CLUSTER",
        min_cluster_peers=10,
    )
    z_zero = out_zero_iqr.filter(pl.col("issuer_id") == "PROBE_Z")[
        "sector_z_ebit_margin"
    ][0]
    expected_global_zero = _expected_loo_z(0.11, zero_spread_peers + cluster_b_12_peers)
    assert z_zero == pytest.approx(expected_global_zero, abs=1e-12)
    assert abs(z_zero) < 4.5  # Did NOT blow up to +5.0 via 1e-6 floor!

    # 3. Static cross-sectional frames (absent _period_available_at AND all-null _period_available_at)
    # apply the exact same LOO cluster z with < min_cluster_peers and IQR <= 1e-12 global fallbacks.
    specs_static_10 = [
        ("PROBE", "cluster_0", None, probe_val),
        *[(f"A{i}", "cluster_0", None, v) for i, v in enumerate(cluster_a_10_peers)],
        *[(f"B{i}", "cluster_1", None, v) for i, v in enumerate(cluster_b_12_peers)],
    ]
    for include_avail in (False, True):
        static_out = attach_pit_sector_z_features(
            _mk_cluster_frame(specs_static_10, include_avail=include_avail),
            mode="PIT_ACCOUNTING_CLUSTER",
            min_cluster_peers=10,
        )
        z_stat = static_out.filter(pl.col("issuer_id") == "PROBE")[
            "sector_z_ebit_margin"
        ][0]
        assert z_stat == pytest.approx(expected_cluster_10, abs=1e-12)

        static_zero = attach_pit_sector_z_features(
            _mk_cluster_frame(
                [(iid, cid, None, v) for iid, cid, _, v in specs_zero_iqr],
                include_avail=include_avail,
            ),
            mode="PIT_ACCOUNTING_CLUSTER",
            min_cluster_peers=10,
        )
        z_stat_zero = static_zero.filter(pl.col("issuer_id") == "PROBE_Z")[
            "sector_z_ebit_margin"
        ][0]
        assert z_stat_zero == pytest.approx(expected_global_zero, abs=1e-12)

    # 4. Non-corporate rows receive None cluster without crashing and preserve exact row order.
    corp_train = _build_t54_archetype_frame(12, seed=303, prefix="CT")
    corp_test = _build_t54_archetype_frame(6, seed=404, prefix="CE")
    bank_row = corp_test.head(1).with_columns(
        pl.lit("BANK_01").alias("issuer_id"),
        pl.lit("BANK").alias("accounting_regime"),
    )
    mixed_train = pl.concat([bank_row, corp_train], how="vertical")
    mixed_test = pl.concat(
        [corp_test.head(3), bank_row, corp_test.tail(3)], how="vertical"
    )
    m_tr_out, m_te_out = attach_pit_cluster_peer_features(
        mixed_train, mixed_test, min_cluster_peers=5
    )
    assert m_tr_out["issuer_id"].to_list() == mixed_train["issuer_id"].to_list()
    assert m_te_out["issuer_id"].to_list() == mixed_test["issuer_id"].to_list()
    assert m_tr_out[PIT_PEER_CLUSTER_COL][0] is None
    assert (
        m_tr_out.filter(pl.col("accounting_regime") == "CORPORATE")[
            PIT_PEER_CLUSTER_COL
        ].null_count()
        == 0
    )
    assert m_te_out[PIT_PEER_CLUSTER_COL][3] is None
    assert (
        m_te_out.filter(pl.col("accounting_regime") == "CORPORATE")[
            PIT_PEER_CLUSTER_COL
        ].null_count()
        == 0
    )

    # 5. Fail-closed validation checks.
    for bad_min in (0, -3, True, False):
        with pytest.raises(ContractViolationError):
            attach_pit_cluster_peer_features(
                corp_train, corp_test, min_cluster_peers=bad_min
            )
    with pytest.raises(ContractViolationError):
        attach_pit_sector_z_features(
            corp_train, mode="PIT_ACCOUNTING_CLUSTER", min_cluster_peers=10
        )
    bad_mode: Any = "NOT_A_MODE"
    with pytest.raises(ContractViolationError):
        attach_pit_sector_z_features(corp_train, mode=bad_mode)
    with pytest.raises(ContractViolationError):
        attach_pit_cluster_peer_features(
            corp_train.drop("roa"), corp_test, min_cluster_peers=10
        )
    with pytest.raises(ContractViolationError):
        attach_pit_cluster_peer_features(
            corp_train.drop("accounting_regime"), corp_test, min_cluster_peers=10
        )


def test_pit_two_way_split_and_walk_forward_peer_standardization_modes(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """T5.4: End-to-end 3-way peer_standardization_mode wiring across splits, training, and walk-forward."""
    import logging

    from finintel.ml.supervised.temporal_split import (
        PIT_PEER_CLUSTER_COL,
        SECTOR_RAW_TO_Z,
        build_expanding_walk_forward_splits,
        build_pit_two_way_split,
    )
    from finintel.ml.supervised.train import (
        BASE_FEATURES,
        SECTOR_ADJUSTED_FEATURES,
        run_expanding_walk_forward_evaluation,
        train_distress_model,
    )
    from finintel.ml.unsupervised import INDUSTRY, CrossSectionalPreprocessor
    from tests.unit.test_layer4_analytics import facts

    # Feature contract remains strictly untouched at 23 features.
    assert len(BASE_FEATURES) == 23
    assert len(SECTOR_ADJUSTED_FEATURES) == 23

    # Build 24 corporate issuers across 3 distinct accounting profiles & 2 ICB Level-2 industries
    # spanning 2018-Q1 .. 2023-Q4, with future industry_snapshot_date = 2026-11-19.
    def _make_issuer_facts(idx: int) -> pl.DataFrame:
        profile = idx % 3
        # Distinct operating profiles so FinancialArchetypes cleanly discovers >= 3 clusters
        # AND distinct ICB-2 profiles so STATIC_ICB_ABLATION_ONLY differs from PIT_REGIME_SYMMETRIC.
        # Scale all monetary values to realistic VND billions (1e9) so ratio guards
        # (MIN_REVENUE_DENOMINATOR_VND = 1e9, MIN_INTEREST_DENOMINATOR_VND = 1e8) pass cleanly.
        vnd = 1_000_000_000.0
        is_icb_high = idx < 12
        rev_base = (
            (320.0 if is_icb_high else 180.0) + 15.0 * profile + 2.5 * (idx % 6)
        ) * vnd
        ebit_ratio = (0.28 if is_icb_high else 0.04) + (
            0.04 if profile == 0 else (-0.06 if profile == 1 else 0.01)
        )
        assets = (1000.0 + 180.0 * profile + 30.0 * (idx % 6)) * vnd
        liab_ratio = 0.25 if profile == 0 else (0.78 if profile == 1 else 0.50)
        liab = assets * liab_ratio
        equity = assets - liab
        op_profit = rev_base * ebit_ratio
        ni = op_profit * 0.78 - (3.0 * vnd if profile == 1 else 0.0)
        template: dict[str, float | None] = {
            "BS_TOTAL_ASSETS": assets,
            "BS_TOTAL_EQUITY": equity,
            "BS_MINORITY_INTEREST": 5.0 * vnd,
            "BS_TOTAL_LIABILITIES": liab,
            "BS_CURRENT_ASSETS": assets
            * (0.52 if profile == 0 else (0.24 if profile == 1 else 0.40)),
            "BS_CURRENT_LIABILITIES": liab * 0.45,
            "BS_CASH_AND_EQUIVALENTS": assets
            * (0.20 if profile == 0 else (0.03 if profile == 1 else 0.10)),
            "BS_SHORT_TERM_BORROWINGS": liab * 0.25,
            "BS_LONG_TERM_BORROWINGS": liab * 0.30,
            "BS_RETAINED_EARNINGS": equity * 0.35,
            "BS_INVENTORIES": assets
            * (0.06 if profile == 0 else (0.14 if profile == 1 else 0.09)),
            "BS_TRADE_RECEIVABLES_ST": assets
            * (0.08 if profile == 0 else (0.22 if profile == 1 else 0.12)),
            "BS_TRADE_PAYABLES_ST": liab * 0.18,
            "BS_TANGIBLE_FIXED_ASSETS": assets * 0.32,
            "IS_NET_REVENUE": rev_base,
            "IS_COST_OF_GOODS_SOLD": rev_base * (1.0 - max(ebit_ratio + 0.12, 0.05)),
            "IS_GROSS_PROFIT": rev_base * max(ebit_ratio + 0.12, 0.05),
            "IS_OPERATING_PROFIT": op_profit,
            "IS_PROFIT_BEFORE_TAX": op_profit - 4.0 * vnd,
            "IS_INTEREST_EXPENSE": (2.0 + 4.0 * profile) * vnd,
            "IS_CURRENT_INCOME_TAX": max(op_profit * 0.18, 0.5 * vnd),
            "IS_DEFERRED_INCOME_TAX": 0.2 * vnd,
            "IS_NET_INCOME": ni,
            "IS_NET_INCOME_PARENT": ni * 0.95,
            "IS_SELLING_EXPENSES": rev_base * 0.05,
            "IS_ADMINISTRATIVE_EXPENSES": rev_base * 0.07,
            "CF_OPERATING_CASH_FLOW": ni + (12.0 - 4.0 * profile) * vnd,
            "CF_CAPITAL_EXPENDITURE": -10.0 * vnd,
            "CF_DEPRECIATION_AMORTIZATION": 9.0 * vnd,
        }
        return facts(
            {(y, q): template for y in range(2018, 2024) for q in range(1, 5)},
            issuer_id=f"T54_{idx:02d}",
        ).with_columns(
            pl.lit("EXACT_FILING").alias("published_at_basis"),
            pl.col("effective_available_at").alias("published_at"),
        )

    all_facts = pl.concat([_make_issuer_facts(i) for i in range(24)])
    issuers = pl.DataFrame(
        {
            "issuer_id": [f"T54_{i:02d}" for i in range(24)],
            "ticker": [f"T{i:02d}" for i in range(24)],
            "accounting_regime": ["CORPORATE"] * 24,
            "icb_code_level2": ["2000" if i < 12 else "3000" for i in range(24)],
            "icb_code_level3": ["201010" if i < 12 else "301010" for i in range(24)],
            "industry_snapshot_date": [date(2026, 11, 19)] * 24,
        }
    )
    # Create regulatory distress events spread across early train, calibration, and test years
    # so 2-way purged temporal OOF early-stopping + Platt calibration succeed cleanly.
    reg_rows = [
        # Early onset (labels mature by 2020-07..2021-01)
        ("T54_01", "T01", date(2020, 2, 15)),
        ("T54_04", "T04", date(2020, 6, 15)),
        ("T54_07", "T07", date(2020, 10, 15)),
        # Mid train onset (calibration window 2021)
        ("T54_10", "T10", date(2021, 5, 15)),
        ("T54_13", "T13", date(2021, 9, 15)),
        ("T54_16", "T16", date(2022, 3, 15)),
        # Test 2023 onset (distress within 365d of 2023 quarters)
        ("T54_19", "T19", date(2023, 8, 15)),
        ("T54_22", "T22", date(2023, 11, 15)),
    ]
    reg_events = pl.DataFrame(
        [
            {
                "event_id": f"EVT_{k:02d}",
                "issuer_id": iid,
                "ticker": tkr,
                "event_type": "CONTROL",
                "event_date": ev_d,
                "effective_from": ev_d,
                "resolution_date": None,
                "event_stage": "FIRST_ENTRY",
                "source_provider": "HOSE",
                "source_url": f"https://example.vn/evt/{k}",
                "raw_headline": f"{tkr}: dua co phieu vao dien kiem soat",
                "payload_sha256": f"{k:064x}",
            }
            for k, (iid, tkr, ev_d) in enumerate(reg_rows)
        ]
    ).with_columns(
        pl.col("event_date").cast(pl.Date),
        pl.col("effective_from").cast(pl.Date),
        pl.col("resolution_date").cast(pl.Date),
    )

    as_of = date(2026, 11, 22)
    test_start = date(2023, 1, 1)
    test_end = date(2024, 1, 1)

    # 1. Default peer_standardization_mode=None matches explicit PIT_REGIME_SYMMETRIC 100%.
    split_default = build_pit_two_way_split(
        all_facts,
        issuers,
        test_start=test_start,
        test_end=test_end,
        as_of=as_of,
        regulatory_events=reg_events,
    )
    split_market = build_pit_two_way_split(
        all_facts,
        issuers,
        test_start=test_start,
        test_end=test_end,
        as_of=as_of,
        regulatory_events=reg_events,
        peer_standardization_mode="PIT_REGIME_SYMMETRIC",
    )
    assert split_default["train"].equals(split_market["train"])
    assert split_default["test"].equals(split_market["test"])
    assert (
        split_default["train"]["icb_code_level2"].null_count()
        == split_default["train"].height
    )
    assert PIT_PEER_CLUSTER_COL not in split_default["train"].columns

    # 2. PIT_ACCOUNTING_CLUSTER: 100% non-null clusters, 0% future ICB leakage, non-empty _industry.
    split_cluster = build_pit_two_way_split(
        all_facts,
        issuers,
        test_start=test_start,
        test_end=test_end,
        as_of=as_of,
        regulatory_events=reg_events,
        peer_standardization_mode="PIT_ACCOUNTING_CLUSTER",
        min_cluster_peers=5,
    )
    issuers_alt_icb = issuers.with_columns(
        pl.lit("9900").alias("icb_code_level2"),
        pl.lit("991010").alias("icb_code_level3"),
    )
    split_cluster_alt = build_pit_two_way_split(
        all_facts,
        issuers_alt_icb,
        test_start=test_start,
        test_end=test_end,
        as_of=as_of,
        regulatory_events=reg_events,
        peer_standardization_mode="PIT_ACCOUNTING_CLUSTER",
        min_cluster_peers=5,
    )
    assert split_cluster["train"][PIT_PEER_CLUSTER_COL].null_count() == 0
    assert split_cluster["test"][PIT_PEER_CLUSTER_COL].null_count() == 0
    assert (
        split_cluster["train"]["icb_code_level2"].null_count()
        == split_cluster["train"].height
    )
    assert split_cluster["train"].equals(split_cluster_alt["train"])
    assert split_cluster["test"].equals(split_cluster_alt["test"])
    cluster_prep = CrossSectionalPreprocessor(
        SECTOR_ADJUSTED_FEATURES, peer_group_col=PIT_PEER_CLUSTER_COL
    ).fit(split_cluster["train"])
    assert cluster_prep._industry is not None
    assert cluster_prep._industry.height >= 3

    # train_distress_model threads peer_group_col into prep & logit_prep.
    trained_cluster = train_distress_model(
        split_cluster["train"],
        validation=None,
        features=SECTOR_ADJUSTED_FEATURES,
        peer_group_col=PIT_PEER_CLUSTER_COL,
    )
    assert trained_cluster.preprocessor.peer_group_col == PIT_PEER_CLUSTER_COL
    assert trained_cluster.preprocessor._industry is not None
    assert trained_cluster.preprocessor._industry.height >= 3
    assert trained_cluster.logit_preprocessor is not None
    assert trained_cluster.logit_preprocessor.peer_group_col == PIT_PEER_CLUSTER_COL
    assert trained_cluster.logit_preprocessor._industry is not None
    assert trained_cluster.logit_preprocessor._industry.height >= 3

    trained_default = train_distress_model(
        split_default["train"],
        validation=None,
        features=SECTOR_ADJUSTED_FEATURES,
    )
    assert trained_default.preprocessor.peer_group_col == INDUSTRY
    assert trained_default.preprocessor._industry is not None
    assert trained_default.preprocessor._industry.height == 0

    # 3. STATIC_ICB_ABLATION_ONLY logs WARNING, attaches static ICB codes, and changes sector_z_*.
    caplog.clear()
    with caplog.at_level(logging.WARNING):
        split_static_icb = build_pit_two_way_split(
            all_facts,
            issuers,
            test_start=test_start,
            test_end=test_end,
            as_of=as_of,
            regulatory_events=reg_events,
            peer_standardization_mode="STATIC_ICB_ABLATION_ONLY",
        )
    assert any(
        "STATIC_ICB_ABLATION_ONLY" in rec.message and rec.levelno == logging.WARNING
        for rec in caplog.records
    )
    assert split_static_icb["train"]["icb_code_level2"].null_count() == 0
    assert split_static_icb["test"]["icb_code_level2"].null_count() == 0
    assert set(split_static_icb["train"]["icb_code_level2"].to_list()) == {
        "2000",
        "3000",
    }
    icb_prep = CrossSectionalPreprocessor(SECTOR_ADJUSTED_FEATURES).fit(
        split_static_icb["train"]
    )
    assert icb_prep._industry is not None
    assert icb_prep._industry.height == 2
    assert any(
        not np.allclose(
            split_static_icb["train"][z_col].to_numpy(),
            split_market["train"][z_col].to_numpy(),
            atol=1e-9,
            equal_nan=True,
        )
        for z_col in SECTOR_RAW_TO_Z.values()
    )

    # 4. Walk-forward end-to-end executes cleanly under all 3 modes.
    for wf_mode in (
        "PIT_REGIME_SYMMETRIC",
        "PIT_ACCOUNTING_CLUSTER",
        "STATIC_ICB_ABLATION_ONLY",
    ):
        wf = run_expanding_walk_forward_evaluation(
            all_facts,
            issuers,
            as_of=as_of,
            test_years=(2023,),
            features=SECTOR_ADJUSTED_FEATURES,
            regulatory_events=reg_events,
            n_bootstrap=0,
            strict_years=True,
            peer_standardization_mode=wf_mode,
            min_cluster_peers=5,
        )
        assert wf["evaluated_years"] == [2023]
        assert (
            wf["per_year"]["2023"]["test"]["models"]["XGBoost"]["roc_auc"] is not None
        )

    # 5. Fail-closed on unknown peer_standardization_mode across all split/WF entrypoints.
    bad_mode: Any = "BOGUS_PEER_MODE"
    with pytest.raises(ContractViolationError):
        build_pit_two_way_split(
            all_facts,
            issuers,
            test_start=test_start,
            test_end=test_end,
            as_of=as_of,
            regulatory_events=reg_events,
            peer_standardization_mode=bad_mode,
        )
    with pytest.raises(ContractViolationError):
        build_expanding_walk_forward_splits(
            all_facts,
            issuers,
            test_years=(2023,),
            as_of=as_of,
            regulatory_events=reg_events,
            peer_standardization_mode=bad_mode,
        )
    with pytest.raises(ContractViolationError):
        run_expanding_walk_forward_evaluation(
            all_facts,
            issuers,
            as_of=date(2020, 1, 1),
            test_years=(2025,),
            regulatory_events=reg_events,
            strict_years=False,
            peer_standardization_mode=bad_mode,
        )


def test_t54_fix_round1_skip_unmatured_icb3_decimal_shuffle_inner_oof_and_explain() -> (
    None
):
    """T5.4 Fix Round 1: Pins I1 (strict_years=False skip), I2 (issuer_id cast + unique),
    I3 (explain.py contract), I4 (5 mutation blind spots), and M1-M3 (sort, Decimal, public validators)."""
    from decimal import Decimal

    from finintel.ml.supervised.explain import get_feature_display_names
    from finintel.ml.supervised.temporal_split import (
        PIT_PEER_CLUSTER_COL,
        attach_pit_cluster_peer_features,
        attach_pit_sector_z_features,
        build_pit_two_way_split,
        validate_min_cluster_peers,
        validate_peer_standardization_mode,
    )
    from finintel.ml.supervised.train import (
        BASE_FEATURES,
        SECTOR_ADJUSTED_FEATURES,
        run_expanding_walk_forward_evaluation,
        train_distress_model,
    )
    from finintel.ml.unsupervised import INDUSTRY
    from tests.unit.test_layer4_analytics import facts

    # Public validators smoke check (M3).
    assert (
        validate_peer_standardization_mode("PIT_ACCOUNTING_CLUSTER")
        == "PIT_ACCOUNTING_CLUSTER"
    )
    assert validate_min_cluster_peers(10) == 10

    # (f) I3: explain.py truthful Vietnamese labels for PIT_ACCOUNTING_CLUSTER & fail-closed on STATIC_ICB_ABLATION_ONLY.
    cluster_labels = get_feature_display_names("PIT_ACCOUNTING_CLUSTER")
    for z_col in (
        "sector_z_asset_turnover",
        "sector_z_cash_conversion_cycle",
        "sector_z_debt_to_equity",
        "sector_z_ebit_margin",
    ):
        assert "cụm đồng đẳng kế toán (PIT" in cluster_labels[z_col]
        assert "toàn thị trường" not in cluster_labels[z_col]
        assert "chuẩn hóa ngành" not in cluster_labels[z_col]
    with pytest.raises(ContractViolationError, match="STATIC_ICB_ABLATION_ONLY"):
        get_feature_display_names("STATIC_ICB_ABLATION_ONLY")

    # (e) Static cluster z path 9-peer (< min_cluster_peers) global fallback + pl.Decimal + shuffle invariance.
    def _expected_loo_z(val: float, pool: list[float]) -> float:
        arr = np.asarray(pool, dtype=np.float64)
        q25, med, q75 = np.quantile(arr, [0.25, 0.50, 0.75], method="linear")
        scale = max(float(q75 - q25) * 0.7413011, 1e-6)
        return float(np.clip((val - float(med)) / scale, -5.0, 5.0))

    probe_val = 0.55
    cluster_a_9 = [0.50 + 0.01 * i for i in range(9)]
    cluster_b_12 = [-0.40 + 0.01 * i for i in range(12)]
    static_rows_9: list[dict[str, Any]] = []
    for idx, (iid, cid, ebit) in enumerate(
        [("PROBE", "cluster_0", probe_val)]
        + [(f"A{i}", "cluster_0", v) for i, v in enumerate(cluster_a_9)]
        + [(f"B{i}", "cluster_1", v) for i, v in enumerate(cluster_b_12)]
    ):
        static_rows_9.append(
            {
                "issuer_id": iid,
                "accounting_regime": "CORPORATE",
                "statement_scope": "CONSOLIDATED",
                "period_type": "QUARTER",
                "fiscal_year": 2023,
                "fiscal_quarter": 1,
                "period_end_date": date(2023, 3, 31),
                PIT_PEER_CLUSTER_COL: cid,
                "cash_conversion_cycle": 30.0 + float(idx),
                "asset_turnover": 0.5 + 0.05 * float(idx),
                "debt_to_equity": 0.4 + 0.1 * float(idx),
                "ebit_margin": ebit,
            }
        )
    static_df_9 = pl.DataFrame(static_rows_9)
    static_out_9 = attach_pit_sector_z_features(
        static_df_9, mode="PIT_ACCOUNTING_CLUSTER", min_cluster_peers=10
    )
    expected_global_9 = _expected_loo_z(probe_val, cluster_a_9 + cluster_b_12)
    expected_cluster_9 = _expected_loo_z(probe_val, cluster_a_9)
    z_static_9 = static_out_9.filter(pl.col("issuer_id") == "PROBE")[
        "sector_z_ebit_margin"
    ][0]
    assert z_static_9 == pytest.approx(expected_global_9, abs=1e-12)
    assert abs(z_static_9 - expected_cluster_9) > 0.5

    # M2: pl.Decimal metric values produce exact same sector_z_* as Float64 (not all-None).
    decimal_df = static_df_9.with_columns(
        pl.Series(
            "ebit_margin",
            [Decimal(f"{r['ebit_margin']:.4f}") for r in static_rows_9],
            dtype=pl.Decimal(12, 4),
        ),
        pl.lit(date(2023, 4, 20)).cast(pl.Date).alias("_period_available_at"),
    )
    decimal_out = attach_pit_sector_z_features(
        decimal_df, mode="PIT_ACCOUNTING_CLUSTER", min_cluster_peers=10
    )
    assert decimal_out["sector_z_ebit_margin"].null_count() == 0
    assert decimal_out.filter(pl.col("issuer_id") == "PROBE")["sector_z_ebit_margin"][
        0
    ] == pytest.approx(expected_global_9, abs=1e-12)

    # M1: Shuffled train_df row-order invariance for pit_peer_cluster_id and sector_z_*.
    tr_base = _build_t54_archetype_frame(16, seed=707, prefix="SHF_TR")
    te_base = _build_t54_archetype_frame(10, seed=808, prefix="SHF_TE")
    tr_shuffled = tr_base.sample(fraction=1.0, shuffle=True, seed=999)
    tr_out_a, te_out_a = attach_pit_cluster_peer_features(
        tr_base, te_base, min_cluster_peers=5
    )
    tr_out_b, te_out_b = attach_pit_cluster_peer_features(
        tr_shuffled, te_base, min_cluster_peers=5
    )
    assert (
        te_out_a[PIT_PEER_CLUSTER_COL].to_list()
        == te_out_b[PIT_PEER_CLUSTER_COL].to_list()
    )
    assert tr_out_a.sort("issuer_id")[PIT_PEER_CLUSTER_COL].to_list() == (
        tr_out_b.sort("issuer_id")[PIT_PEER_CLUSTER_COL].to_list()
    )
    assert np.allclose(
        tr_out_a.sort("issuer_id")["sector_z_ebit_margin"].to_numpy(),
        tr_out_b.sort("issuer_id")["sector_z_ebit_margin"].to_numpy(),
        atol=1e-12,
        equal_nan=True,
    )

    # (a) Part 1: Direct train_distress_model inner-OOF + legacy 3-way peer_group_col wiring with injected nulls.
    # Same feature values & same sector_z_*; ONLY pit_peer_cluster_id differs from null ICB!
    quarter_ends = {1: (3, 31), 2: (6, 30), 3: (9, 30), 4: (12, 31)}
    rng = np.random.default_rng(4242)
    panel_rows: list[dict[str, Any]] = []
    for year in (2018, 2019, 2020, 2021, 2022):
        for quarter in range(1, 5):
            month, day = quarter_ends[quarter]
            pend = date(year, month, day)
            avail = pend + timedelta(days=25)
            label_avail = pend + timedelta(days=365)
            for idx in range(18):
                cluster_idx = idx % 3
                # Make roa the primary signal tied to cluster_idx, with missingness across
                # both cluster_0 (distressed, low roa) and cluster_2 (healthy, high roa),
                # so XGBoost's inner_prep AND Logit's inner_logit_prep both split/weight on roa.
                distressed = cluster_idx == 0
                row: dict[str, Any] = {
                    "issuer_id": f"M_{idx:02d}",
                    "statement_scope": "CONSOLIDATED",
                    "period_type": "QUARTER",
                    "fiscal_year": year,
                    "fiscal_quarter": quarter,
                    "period_end_date": pend,
                    "_period_available_at": avail,
                    "label_available_at": label_avail,
                    "accounting_regime": "CORPORATE",
                    "taxonomy_version": "VAS_TT200_2014",
                    "icb_code_level2": None,
                    PIT_PEER_CLUSTER_COL: f"cluster_{cluster_idx}",
                    "already_distressed_at_t": False,
                    "distress_target": 1 if distressed else 0,
                }
                for feat in SECTOR_ADJUSTED_FEATURES:
                    noise = float(rng.normal(0.0, 0.08))
                    if feat == "roa":
                        base_roa = (-0.45, 0.05, 0.55)[cluster_idx]
                        is_missing_roa = (
                            cluster_idx == 0 and (idx + quarter) % 2 == 0
                        ) or (cluster_idx == 2 and (idx + quarter) % 2 == 1)
                        row[feat] = None if is_missing_roa else base_roa + noise
                    elif feat == "current_ratio":
                        base_cr = (0.4, 2.0, 5.0)[cluster_idx]
                        row[feat] = (
                            None
                            if (cluster_idx == 2 and quarter in (1, 3))
                            else base_cr + noise
                        )
                    elif feat == "altman_z_double_prime":
                        row[feat] = (0.8 if distressed else 2.2) + float(
                            rng.normal(0.0, 1.2)
                        )
                    else:
                        row[feat] = float(rng.normal(0.0, 1.0))
                panel_rows.append(row)
    synth_panel = pl.DataFrame(panel_rows).with_columns(
        pl.col("icb_code_level2").cast(pl.String),
        pl.col("distress_target").cast(pl.Int8),
    )
    tr_synth = synth_panel.filter(pl.col("fiscal_year") <= 2020)
    va_synth = synth_panel.filter(pl.col("fiscal_year") == 2022)

    trained_icb = train_distress_model(
        tr_synth,
        validation=None,
        features=SECTOR_ADJUSTED_FEATURES,
        peer_group_col=INDUSTRY,
    )
    trained_cluster = train_distress_model(
        tr_synth,
        validation=None,
        features=SECTOR_ADJUSTED_FEATURES,
        peer_group_col=PIT_PEER_CLUSTER_COL,
    )
    assert trained_icb.preprocessor._industry is not None
    assert trained_icb.preprocessor._industry.height == 0
    assert trained_cluster.preprocessor._industry is not None
    assert trained_cluster.preprocessor._industry.height == 3
    assert trained_cluster.logit_preprocessor is not None
    assert trained_cluster.logit_preprocessor._industry is not None
    assert trained_cluster.logit_preprocessor._industry.height == 3
    # Inner OOF calibration must genuinely differ because inner_prep & inner_logit_prep
    # imputed nulls with cluster medians rather than global medians.
    assert not np.allclose(
        trained_cluster.oof_calibrated_probs,
        trained_icb.oof_calibrated_probs,
        atol=1e-9,
    )
    assert (
        abs(trained_cluster.logit_platt_slope - trained_icb.logit_platt_slope) > 1e-6
        or abs(
            trained_cluster.logit_platt_intercept - trained_icb.logit_platt_intercept
        )
        > 1e-6
    )

    # Legacy 3-way recursion must also forward peer_group_col.
    trained_3way = train_distress_model(
        tr_synth,
        validation=va_synth,
        features=SECTOR_ADJUSTED_FEATURES,
        peer_group_col=PIT_PEER_CLUSTER_COL,
    )
    assert trained_3way.preprocessor.peer_group_col == PIT_PEER_CLUSTER_COL
    assert trained_3way.preprocessor._industry is not None
    assert trained_3way.preprocessor._industry.height == 3
    assert trained_3way.logit_preprocessor is not None
    assert trained_3way.logit_preprocessor.peer_group_col == PIT_PEER_CLUSTER_COL

    # Build 24-issuer PIT facts panel (2018..2023) to test I1, I2, (b), and (c) end-to-end.
    vnd = 1_000_000_000.0

    def _make_facts_panel(
        *,
        perturb_2022: bool = False,
        inject_null_ni: bool = False,
        int_issuer_ids: bool = False,
    ) -> tuple[pl.DataFrame, pl.DataFrame, pl.DataFrame]:
        frames: list[pl.DataFrame] = []
        for idx in range(24):
            profile = idx % 3
            is_icb3_high = idx < 12
            iid_str = str(1000 + idx) if int_issuer_ids else f"R1_{idx:02d}"
            periods_map: dict[tuple[int, int | None], dict[str, float | None]] = {}
            for y in range(2018, 2024):
                for q in range(1, 5):
                    # Distinct ICB-3 margin profiles while sharing ONE ICB-2 code!
                    rev_base = (
                        (340.0 if is_icb3_high else 170.0)
                        + 18.0 * profile
                        + 2.0 * (idx % 6)
                    ) * vnd
                    ebit_ratio = (0.30 if is_icb3_high else 0.03) + (
                        0.04 if profile == 0 else (-0.05 if profile == 1 else 0.01)
                    )
                    assets = (1000.0 + 180.0 * profile + 30.0 * (idx % 6)) * vnd
                    liab_ratio = (
                        0.25 if profile == 0 else (0.78 if profile == 1 else 0.50)
                    )
                    if perturb_2022 and y == 2022 and idx < 12:
                        # Extreme perturbation ONLY on unmatured 2022 quarters (purged from pre_train!)
                        # for issuers idx < 12 so issuers idx >= 12 keep identical 2023 TTM features.
                        rev_base *= 20.0
                        ebit_ratio = -0.85 if idx % 2 == 0 else 0.90
                        liab_ratio = 0.92 if idx % 2 == 0 else 0.08
                    liab = assets * liab_ratio
                    equity = assets - liab
                    op_profit = rev_base * ebit_ratio
                    ni_val: float | None = op_profit * 0.78 - (
                        3.0 * vnd if profile == 1 else 0.0
                    )
                    if (
                        inject_null_ni
                        and idx in (0, 3, 6, 9, 12, 15, 18, 21)
                        and q == 2
                    ):
                        ni_val = None
                    periods_map[(y, q)] = {
                        "BS_TOTAL_ASSETS": assets,
                        "BS_TOTAL_EQUITY": equity,
                        "BS_MINORITY_INTEREST": 5.0 * vnd,
                        "BS_TOTAL_LIABILITIES": liab,
                        "BS_CURRENT_ASSETS": assets
                        * (0.52 if profile == 0 else (0.24 if profile == 1 else 0.40)),
                        "BS_CURRENT_LIABILITIES": liab * 0.45,
                        "BS_CASH_AND_EQUIVALENTS": assets
                        * (0.20 if profile == 0 else (0.03 if profile == 1 else 0.10)),
                        "BS_SHORT_TERM_BORROWINGS": liab * 0.25,
                        "BS_LONG_TERM_BORROWINGS": liab * 0.30,
                        "BS_RETAINED_EARNINGS": equity * 0.35,
                        "BS_INVENTORIES": assets
                        * (0.06 if profile == 0 else (0.14 if profile == 1 else 0.09)),
                        "BS_TRADE_RECEIVABLES_ST": assets
                        * (0.08 if profile == 0 else (0.22 if profile == 1 else 0.12)),
                        "BS_TRADE_PAYABLES_ST": liab * 0.18,
                        "BS_TANGIBLE_FIXED_ASSETS": assets * 0.32,
                        "IS_NET_REVENUE": rev_base,
                        "IS_COST_OF_GOODS_SOLD": rev_base
                        * (1.0 - max(ebit_ratio + 0.12, 0.05)),
                        "IS_GROSS_PROFIT": rev_base * max(ebit_ratio + 0.12, 0.05),
                        "IS_OPERATING_PROFIT": op_profit,
                        "IS_PROFIT_BEFORE_TAX": op_profit - 4.0 * vnd,
                        "IS_INTEREST_EXPENSE": (2.0 + 4.0 * profile) * vnd,
                        "IS_CURRENT_INCOME_TAX": max(op_profit * 0.18, 0.5 * vnd),
                        "IS_DEFERRED_INCOME_TAX": 0.2 * vnd,
                        "IS_NET_INCOME": ni_val,
                        "IS_NET_INCOME_PARENT": (ni_val * 0.95)
                        if ni_val is not None
                        else None,
                        "IS_SELLING_EXPENSES": rev_base * 0.05,
                        "IS_ADMINISTRATIVE_EXPENSES": rev_base * 0.07,
                        "CF_OPERATING_CASH_FLOW": (
                            (ni_val if ni_val is not None else op_profit * 0.78)
                            + (12.0 - 4.0 * profile) * vnd
                        ),
                        "CF_CAPITAL_EXPENDITURE": -10.0 * vnd,
                        "CF_DEPRECIATION_AMORTIZATION": 9.0 * vnd,
                    }
            df_i = facts(periods_map, issuer_id=iid_str).with_columns(
                pl.lit("EXACT_FILING").alias("published_at_basis"),
                pl.col("effective_available_at").alias("published_at"),
            )
            if int_issuer_ids:
                df_i = df_i.with_columns(
                    pl.lit(1000 + idx).cast(pl.Int64).alias("issuer_id")
                )
            frames.append(df_i)

        all_f = pl.concat(frames)
        # All 24 issuers share ONE icb_code_level2 ("2000") so ICB-2 equals market-wide,
        # while icb_code_level3 splits 12 vs 12 (>= 8 LOO peers each!).
        iss_ids: list[Any] = (
            [1000 + i for i in range(24)]
            if int_issuer_ids
            else [f"R1_{i:02d}" for i in range(24)]
        )
        iss_df = pl.DataFrame(
            {
                "issuer_id": iss_ids,
                "ticker": [f"R{i:02d}" for i in range(24)],
                "accounting_regime": ["CORPORATE"] * 24,
                "icb_code_level2": ["2000"] * 24,
                "icb_code_level3": [
                    "201010" if i < 12 else "201020" for i in range(24)
                ],
                "industry_snapshot_date": [date(2026, 11, 19)] * 24,
            }
        )
        reg_specs = [
            (1, date(2020, 2, 15)),
            (4, date(2020, 6, 15)),
            (7, date(2020, 10, 15)),
            (10, date(2021, 5, 15)),
            (13, date(2021, 9, 15)),
            (16, date(2022, 3, 15)),
            (19, date(2023, 8, 15)),
            (22, date(2023, 11, 15)),
        ]
        reg_df = pl.DataFrame(
            [
                {
                    "event_id": f"R1_EVT_{k:02d}",
                    "issuer_id": str(1000 + idx) if int_issuer_ids else f"R1_{idx:02d}",
                    "ticker": f"R{idx:02d}",
                    "event_type": "CONTROL",
                    "event_date": ev_d,
                    "effective_from": ev_d,
                    "resolution_date": None,
                    "event_stage": "FIRST_ENTRY",
                    "source_provider": "HOSE",
                    "source_url": f"https://example.vn/r1/{k}",
                    "raw_headline": f"R{idx:02d}: dua co phieu vao dien kiem soat",
                    "payload_sha256": f"{k + 100:064x}",
                }
                for k, (idx, ev_d) in enumerate(reg_specs)
            ]
        ).with_columns(
            pl.col("event_date").cast(pl.Date),
            pl.col("effective_from").cast(pl.Date),
            pl.col("resolution_date").cast(pl.Date),
        )
        return all_f, iss_df, reg_df

    as_of = date(2026, 11, 22)
    base_f, base_iss, base_reg = _make_facts_panel(inject_null_ni=True)
    pert_f, _, _ = _make_facts_panel(perturb_2022=True, inject_null_ni=True)

    # (b) Perturbing unmatured 2022 train_raw rows leaves train/test clusters 100% identical (proves fit_frame=pre_train).
    sp_base = build_pit_two_way_split(
        base_f,
        base_iss,
        test_start=date(2023, 1, 1),
        test_end=date(2024, 1, 1),
        as_of=as_of,
        regulatory_events=base_reg,
        peer_standardization_mode="PIT_ACCOUNTING_CLUSTER",
        min_cluster_peers=5,
    )
    sp_pert = build_pit_two_way_split(
        pert_f,
        base_iss,
        test_start=date(2023, 1, 1),
        test_end=date(2024, 1, 1),
        as_of=as_of,
        regulatory_events=base_reg,
        peer_standardization_mode="PIT_ACCOUNTING_CLUSTER",
        min_cluster_peers=5,
    )
    assert (
        sp_base["train"][PIT_PEER_CLUSTER_COL].to_list()
        == sp_pert["train"][PIT_PEER_CLUSTER_COL].to_list()
    )
    unperturbed_issuers = [f"R1_{i:02d}" for i in range(12, 24)]
    assert (
        sp_base["test"]
        .filter(pl.col("issuer_id").is_in(unperturbed_issuers))[PIT_PEER_CLUSTER_COL]
        .to_list()
        == sp_pert["test"]
        .filter(pl.col("issuer_id").is_in(unperturbed_issuers))[PIT_PEER_CLUSTER_COL]
        .to_list()
    )

    # (c) STATIC_ICB_ABLATION_ONLY uses icb_code_level3 (>= 8 LOO peers) AND handles Categorical & Int64 issuer_id.
    sp_mkt = build_pit_two_way_split(
        base_f,
        base_iss,
        test_start=date(2023, 1, 1),
        test_end=date(2024, 1, 1),
        as_of=as_of,
        regulatory_events=base_reg,
        peer_standardization_mode="PIT_REGIME_SYMMETRIC",
    )
    sp_icb3 = build_pit_two_way_split(
        base_f,
        base_iss,
        test_start=date(2023, 1, 1),
        test_end=date(2024, 1, 1),
        as_of=as_of,
        regulatory_events=base_reg,
        peer_standardization_mode="STATIC_ICB_ABLATION_ONLY",
    )
    assert sp_icb3["train"]["icb_code_level3"].null_count() == 0
    assert set(sp_icb3["train"]["icb_code_level3"].to_list()) == {"201010", "201020"}
    assert not np.allclose(
        sp_icb3["train"]["sector_z_ebit_margin"].to_numpy(),
        sp_mkt["train"]["sector_z_ebit_margin"].to_numpy(),
        atol=1e-9,
        equal_nan=True,
    )

    # I2: Categorical issuers["issuer_id"] and Int64 issuers["issuer_id"] must NOT raise SchemaError.
    cat_iss = base_iss.with_columns(pl.col("issuer_id").cast(pl.Categorical))
    sp_cat = build_pit_two_way_split(
        base_f,
        cat_iss,
        test_start=date(2023, 1, 1),
        test_end=date(2024, 1, 1),
        as_of=as_of,
        regulatory_events=base_reg,
        peer_standardization_mode="STATIC_ICB_ABLATION_ONLY",
    )
    assert sp_cat["train"]["icb_code_level3"].null_count() == 0

    int_f, int_iss, int_reg = _make_facts_panel(int_issuer_ids=True)
    assert int_iss.schema["issuer_id"] == pl.Int64
    sp_int = build_pit_two_way_split(
        int_f,
        int_iss,
        test_start=date(2023, 1, 1),
        test_end=date(2024, 1, 1),
        as_of=as_of,
        regulatory_events=int_reg,
        peer_standardization_mode="STATIC_ICB_ABLATION_ONLY",
    )
    assert sp_int["train"]["icb_code_level3"].null_count() == 0

    # (a) Part 2 + I1: strict_years=False skips empty early fold 2019 cleanly under PIT_ACCOUNTING_CLUSTER
    # and evaluates 2023, producing mode-distinct pooled OOS predictions from PIT_REGIME_SYMMETRIC.
    wf_cluster_skip = run_expanding_walk_forward_evaluation(
        base_f,
        base_iss,
        as_of=as_of,
        test_years=(2019, 2023),
        features=SECTOR_ADJUSTED_FEATURES,
        regulatory_events=base_reg,
        n_bootstrap=0,
        strict_years=False,
        peer_standardization_mode="PIT_ACCOUNTING_CLUSTER",
        min_cluster_peers=5,
        return_pooled_scores=True,
    )
    assert wf_cluster_skip["evaluated_years"] == [2023]
    assert wf_cluster_skip["skipped_years"] == [2019]
    assert "InsufficientModelData" in wf_cluster_skip["skipped_year_reasons"]["2019"]

    wf_market_skip = run_expanding_walk_forward_evaluation(
        base_f,
        base_iss,
        as_of=as_of,
        test_years=(2019, 2023),
        features=SECTOR_ADJUSTED_FEATURES,
        regulatory_events=base_reg,
        n_bootstrap=0,
        strict_years=False,
        peer_standardization_mode="PIT_REGIME_SYMMETRIC",
        return_pooled_scores=True,
    )
    assert wf_market_skip["evaluated_years"] == [2023]
    assert wf_market_skip["skipped_years"] == [2019]
    assert not np.allclose(
        wf_cluster_skip["pooled_oos_scores"]["Baseline_2_Logit"],
        wf_market_skip["pooled_oos_scores"]["Baseline_2_Logit"],
        atol=1e-9,
    )

    # Exclusive killer for effective_peer_group_col wiring inside run_expanding_walk_forward_evaluation:
    # BASE_FEATURES contains ZERO sector_z_* columns, so with null roa values and null PIT ICB,
    # PIT_ACCOUNTING_CLUSTER and PIT_REGIME_SYMMETRIC can ONLY differ if peer_group_col=PIT_PEER_CLUSTER_COL
    # is genuinely passed into train_distress_model!
    wf_cluster_base23 = run_expanding_walk_forward_evaluation(
        base_f,
        base_iss,
        as_of=as_of,
        test_years=(2023,),
        features=BASE_FEATURES,
        regulatory_events=base_reg,
        n_bootstrap=0,
        strict_years=True,
        peer_standardization_mode="PIT_ACCOUNTING_CLUSTER",
        min_cluster_peers=5,
        return_pooled_scores=True,
    )
    wf_market_base23 = run_expanding_walk_forward_evaluation(
        base_f,
        base_iss,
        as_of=as_of,
        test_years=(2023,),
        features=BASE_FEATURES,
        regulatory_events=base_reg,
        n_bootstrap=0,
        strict_years=True,
        peer_standardization_mode="PIT_REGIME_SYMMETRIC",
        return_pooled_scores=True,
    )
    assert not np.allclose(
        wf_cluster_base23["pooled_oos_scores"]["Baseline_2_Logit"],
        wf_market_base23["pooled_oos_scores"]["Baseline_2_Logit"],
        atol=1e-9,
    )
