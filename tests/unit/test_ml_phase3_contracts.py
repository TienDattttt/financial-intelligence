"""Temporal/censoring/MRM regression tests on archived financial and regulatory observations."""

from datetime import date, timedelta
from pathlib import Path

import numpy as np
import polars as pl
import pytest

from finintel.exceptions import ContractViolationError
from finintel.ml.supervised.target import build_distress_targets
from finintel.ml.supervised.train import (
    SECTOR_ADJUSTED_FEATURES,
    XGB_MIN_ESTIMATORS,
    _build_inner_oof_folds,
    MarginPlattCalibrator,
    TrainingResult,
    train_distress_model,
)
from finintel.ml.unsupervised import InsufficientModelData
from tests.real_financial import AS_OF, SOURCE, real_ml_panel, real_periods
from finintel.analytics.ratios import calculate_ratios
from functools import lru_cache


@lru_cache(maxsize=1)
def _real_training() -> TrainingResult:
    from finintel.ml.supervised.train import train_distress_model

    panel = real_ml_panel().filter(
        (pl.col("label_available_at") <= date(2025, 1, 1))
        & (pl.col("taxonomy_version") == "VAS_TT200_2014")
        & pl.col("distress_target").is_not_null()
    )
    print(
        "Actual training rows/positives/positive issuers:",
        panel.height,
        panel.filter(pl.col("distress_target") == 1).height,
        panel.filter(pl.col("distress_target") == 1)["issuer_id"].n_unique(),
    )
    return train_distress_model(panel)


def test_actual_training_separates_early_stop_and_calibration_windows() -> None:
    trained = _real_training()
    assert trained.oof_strategy == "PURGED_TEMPORAL_OOF"
    stopping = set(trained.temporal_validation_windows["early_stopping"])
    calibration = set(trained.temporal_validation_windows["calibration"])
    assert stopping and calibration and stopping.isdisjoint(calibration)
    assert max(stopping) < min(calibration)
    assert max(
        trained.temporal_validation_windows["early_stopping_labels_available_at"]
    ) <= min(calibration)
    assert np.isfinite(trained.oof_calibrated_probs).all()


def test_sparse_actual_holdout_is_evaluation_only() -> None:
    from finintel.ml.supervised.train import (
        train_distress_model,
        evaluate_distress_models,
    )

    panel = real_ml_panel().filter(
        (pl.col("taxonomy_version") == "VAS_TT200_2014")
        & pl.col("distress_target").is_not_null()
    )
    train = panel.filter(pl.col("label_available_at") <= date(2025, 1, 1))
    holdout = panel.filter(pl.col("period_end_date") >= date(2025, 1, 1))
    actual = holdout.filter(~pl.col("already_distressed_at_t"))
    assert actual.filter(pl.col("distress_target") == 1).height == 1
    trained = train_distress_model(train, holdout)
    reference = _real_training()
    assert trained.temporal_validation_windows == reference.temporal_validation_windows
    assert trained.platt_slope == reference.platt_slope
    assert trained.platt_intercept == reference.platt_intercept
    expected = evaluate_distress_models(reference, holdout)["models"]
    assert trained.validation_metrics == expected


def test_tt99_drift_breach_suppresses_published_probability(tmp_path: Path) -> None:
    from finintel.ml.supervised.train import score_distress_model
    from finintel.pipeline.state_store import StateStore
    from finintel.storage.ducklake_store import DuckLakeStore
    from finintel.storage.repository import ParquetRepository

    trained = _real_training()
    from dataclasses import replace

    trained = replace(
        trained, tt99_mrm_gate={"verdict": "DRIFT_BREACH", "shadow_mode_active": True}
    )
    tt99 = real_ml_panel().filter(pl.col("taxonomy_version") == "VAS_TT99_2025")
    assert tt99.height > 0
    scores = score_distress_model(trained, tt99)
    assert scores["pd_display_suppressed"].all()
    assert scores["calibrated_distress_prob"].null_count() == scores.height
    # The exact scored public projection is persisted to the real DuckLake.
    state = StateStore(data_root=tmp_path)
    state.initialize()
    state.start_run("mrm-public", "CLI_MANUAL", {}, None)
    from finintel.storage.schemas import ML_SCORES_SCHEMA
    from tests.real_financial import archived_financials
    from finintel.analytics.tables import build_analytics_tables

    facts, issuers = archived_financials()
    public = tt99.join(
        scores,
        on=[
            "issuer_id",
            "statement_scope",
            "period_type",
            "period_end_date",
            "filing_id",
        ],
        suffix="_scored",
    ).select(
        pl.col(name).cast(dtype)
        if name in scores.columns or name in tt99.columns
        else pl.lit(None, dtype=dtype).alias(name)
        for name, dtype in ML_SCORES_SCHEMA.items()
    )
    lake = DuckLakeStore(data_path=tmp_path / "lakehouse/data", state_store=state)
    lake.publish_snapshot(
        "snap_mrm_public",
        {
            **build_analytics_tables(facts, issuers, as_of=AS_OF),
            "issuers.parquet": issuers,
            "financial_facts.parquet": facts,
            "ml_scores_and_explanations.parquet": public,
        },
        run_id="mrm-public",
    )
    published = ParquetRepository(data_root=tmp_path, backend="ducklake").read_table(
        "ml_scores_and_explanations.parquet"
    )
    assert published["pd_display_suppressed"].all()
    assert published["calibrated_distress_prob"].null_count() == published.height


def test_temporal_history_cannot_fall_back_to_random_cv() -> None:
    panel = real_ml_panel().filter(pl.col("distress_target").is_not_null())
    latest = panel.filter(pl.col("period_end_date") == panel["period_end_date"].max())
    with pytest.raises(InsufficientModelData, match="temporal"):
        _build_inner_oof_folds(
            latest, latest["distress_target"].to_numpy().astype(np.int8)
        )


def test_real_mode_a_positive_survives_filings_stopping_before_t_plus_four() -> None:
    history = calculate_ratios(real_periods(("HVN",)))
    quarters = history.filter(pl.col("period_type") == "QUARTER").sort(
        "period_end_date"
    )
    bad = quarters.filter(pl.col("BS_TOTAL_EQUITY") <= 0)
    first_bad = bad["period_end_date"][0]
    truncated = quarters.filter(pl.col("period_end_date") <= first_bad)
    labeled = build_distress_targets(
        truncated, mode="FUNDAMENTAL_DISTRESS", as_of=AS_OF
    )
    prior = (
        labeled.filter(pl.col("period_end_date") < first_bad).tail(1).row(0, named=True)
    )
    assert prior["distress_target"] == 1
    assert prior["label_available_at"] == bad["_period_available_at"][0]


def test_mode_b_requires_explicit_observation_cutoff() -> None:
    with pytest.raises(ContractViolationError, match="as_of"):
        build_distress_targets(
            real_ml_panel(),
            mode="REGULATORY_DISTRESS",
            regulatory_events=pl.read_parquet(
                SOURCE / "regulatory_ledger/regulatory_events.parquet"
            ),
        )


def test_calibrator_cross_fits_only_on_purged_temporal_predecessors() -> None:
    panel = (
        real_ml_panel()
        .filter(
            pl.col("distress_target").is_not_null()
            & pl.col("altman_z_double_prime").is_finite()
        )
        .sort("period_end_date")
    )
    y = panel["distress_target"].to_numpy().astype(np.int8)
    margins = -panel["altman_z_double_prime"].to_numpy()
    strategy, folds = _build_inner_oof_folds(panel, y)
    assert strategy == "PURGED_TEMPORAL_OOF"
    for tr, va in folds:
        assert (
            panel[tr.tolist()]["label_available_at"].max()
            <= panel[va.tolist()]["period_end_date"].min()
        )
    cal = MarginPlattCalibrator(None).fit_margins(margins, y, temporal_frame=panel)
    first_valid = np.flatnonzero(np.isfinite(cal.oof_probabilities)).min()
    assert first_valid > 0
    assert np.isnan(cal.oof_probabilities[:first_valid]).all()


def test_actual_oos_three_model_comparison_and_tier_audit() -> None:
    import json
    from finintel.ml.supervised.train import (
        evaluate_distress_models,
        evaluate_risk_tier_reliability,
    )

    trained = _real_training()
    evaluation = real_ml_panel().filter(
        (pl.col("period_end_date") >= date(2025, 1, 1))
        & pl.col("distress_target").is_not_null()
        & (pl.col("taxonomy_version") == "VAS_TT200_2014")
    )
    report = evaluate_distress_models(trained, evaluation)
    assert set(report["models"]) == {
        "Baseline_1_AltmanZ",
        "Baseline_2_Logit",
        "XGBoost",
    }
    print("Actual OOS comparison:", json.dumps(report, default=str))
    prior = (
        pl.read_parquet(SOURCE / "regulatory_ledger/regulatory_events.parquet")
        .filter(pl.col("event_date") < date(2025, 1, 1))["issuer_id"]
        .unique()
        .to_list()
    )
    unseen = evaluate_distress_models(
        trained,
        evaluation.filter(~pl.col("issuer_id").is_in(prior)),
        evaluation_role="TRUE_UNSEEN_ISSUERS",
    )
    print("Actual true-unseen comparison:", json.dumps(unseen, default=str))
    reliability = evaluate_risk_tier_reliability(
        trained.oof_targets, trained.oof_calibrated_probs, trained.risk_tier_cutoffs
    )
    print("Actual tier reliability:", json.dumps(reliability, default=str))

# --- T0.1: P0 all-null early stopping block (Fold 0 FY2018) -------------------

# Plausible per-feature (base, distressed-delta, jitter-scale) triples. Values are
# deterministic synthetic fixtures, varied per issuer and quarter, with distressed
# issuers shifted toward weaker ratios. They only exercise the stopping-fold
# selection path; no real-data claim is made from them.
_T0_1_FEATURE_PROFILE: dict[str, tuple[float, float, float]] = {
    "accruals_to_assets": (0.02, 0.03, 0.01),
    "altman_z_double_prime": (2.5, -1.7, 0.2),
    "cash_ratio": (0.8, -0.5, 0.1),
    "consecutive_loss_quarters": (0.0, 2.0, 0.5),
    "cross_sectional_asset_size_pct": (50.0, -10.0, 5.0),
    "current_ratio": (2.0, -1.1, 0.2),
    "fcf_to_revenue": (0.05, -0.08, 0.02),
    "financial_debt_to_assets": (0.4, 0.25, 0.05),
    "interest_coverage": (3.0, -2.5, 0.3),
    "liabilities_to_assets": (0.5, 0.3, 0.05),
    "net_debt_to_ebitda": (2.0, 2.0, 0.3),
    "ocf_to_current_liabilities": (0.3, -0.25, 0.05),
    "overdue_or_late_count_4q": (0.0, 1.0, 0.5),
    "piotroski_f_score": (5.0, -3.0, 1.0),
    "quick_ratio": (1.2, -0.7, 0.1),
    "revenue_growth_yoy": (0.08, -0.15, 0.05),
    "roa": (0.04, -0.10, 0.01),
    "roe_parent": (0.08, -0.16, 0.02),
    "roic": (0.06, -0.11, 0.01),
    "sector_z_asset_turnover": (0.0, -0.8, 0.2),
    "sector_z_cash_conversion_cycle": (0.0, 0.8, 0.2),
    "sector_z_debt_to_equity": (0.0, 0.8, 0.2),
    "sector_z_ebit_margin": (0.0, -0.8, 0.2),
}


def _make_temporal_training_frame_with_early_null_block(
    *,
    early_null_features: tuple[str, ...] = ("roa", "roic", "interest_coverage"),
    n_early_dates: int = 2,
    n_valid_dates: int = 10,
) -> pl.DataFrame:
    """Build a real Polars panel with an early all-null feature block.

    Quarterly period ends from 2018-03-31, eight issuers per quarter, three
    distressed issuers at every date (both classes in every validation block).
    The first ``n_early_dates`` quarters have ``early_null_features`` set to
    ``None`` on every row, reproducing the HEAD P0 crash where the earliest
    inner block (FY2018) has all-null TTM ratios. ``label_available_at`` is
    ``period_end_date + 365d`` (GATE-ML-2 symmetric censoring) and
    ``_period_available_at`` is ``period_end_date + 45d``.
    """
    quarter_ends = {1: (3, 31), 2: (6, 30), 3: (9, 30), 4: (12, 31)}
    period_ends: list[date] = []
    for year in range(2018, 2024):
        for quarter in range(1, 5):
            month, day = quarter_ends[quarter]
            period_ends.append(date(year, month, day))
    period_ends = period_ends[: n_early_dates + n_valid_dates]
    issuers = ("AAA", "BBB", "CCC", "DDD", "EEE", "FFF", "GGG", "HHH")
    rows: list[dict[str, object]] = []
    for date_idx, period_end in enumerate(period_ends):
        for issuer_idx, issuer_id in enumerate(issuers):
            distressed = issuer_idx < 3
            row: dict[str, object] = {
                "issuer_id": issuer_id,
                "statement_scope": "CONSOLIDATED",
                "taxonomy_version": "VAS_TT200_2014",
                "accounting_regime": "CORPORATE",
                "icb_code_level2": "1000" if issuer_idx % 2 == 0 else "2000",
                "period_end_date": period_end,
                "_period_available_at": period_end + timedelta(days=45),
                "label_available_at": period_end + timedelta(days=365),
                "distress_target": 1 if distressed else 0,
            }
            for name, (base, pos_delta, jitter_scale) in _T0_1_FEATURE_PROFILE.items():
                if date_idx < n_early_dates and name in early_null_features:
                    row[name] = None
                else:
                    jitter = ((issuer_idx * 7 + date_idx * 3) % 9 - 4) * jitter_scale
                    value = base + (pos_delta if distressed else 0.0) + jitter
                    row[name] = value
            rows.append(row)
    # Infer the schema from every row: a long leading all-null block (e.g. a
    # feature observed only on the final period) must not make Polars infer a
    # Null dtype from the first 100 rows and then reject the first float.
    return pl.DataFrame(rows, infer_schema_length=len(rows))


def test_stopping_fold_skips_early_all_null_feature_block_without_random_fallback() -> None:
    """Reproduces HEAD P0 crash where earliest inner block (FY2018) has all-null TTM ratios."""
    train = _make_temporal_training_frame_with_early_null_block(
        early_null_features=("roa", "roic", "interest_coverage"),
        n_early_dates=2,
        # 24 quarterly dates (2018-2023) per the brief note, not 12: the
        # downstream Platt calibration rebuilds inner OOF folds on the
        # calibration window alone, which needs >= 4 unique dates spanning
        # > 1y of label maturity. With 12 dates the calibration window holds
        # only 2 dates and MarginPlattCalibrator.fit_margins raises
        # InsufficientModelData before any assertion can run.
        n_valid_dates=22,
    )
    result = train_distress_model(
        train,
        validation=None,
        features=SECTOR_ADJUSTED_FEATURES,
        min_unique_positive_issuers=2,
    )
    assert result.oof_strategy == "PURGED_TEMPORAL_OOF"
    assert result.best_n_estimators >= XGB_MIN_ESTIMATORS
    assert result.temporal_validation_windows["early_stop_fold_count"] == 1
    assert result.temporal_validation_windows["calibration_fold_count"] >= 1


def test_preprocessor_raises_when_feature_missing_from_full_train() -> None:
    """Guard: full-train preprocessor fit raises when a feature is missing everywhere.

    This test guards ``CrossSectionalPreprocessor.fit`` on the full frame, NOT
    the stopping-fold selector: ``roa`` is ``None`` on every row, so ``fit``
    raises before stopping-fold selection is ever reached. It passes on both
    sides of the T0.1 fix and must not be mistaken for a selector test.
    """
    train = _make_temporal_training_frame_with_early_null_block(
        early_null_features=("roa",),
        n_early_dates=12,
        n_valid_dates=0,
    )
    with pytest.raises(InsufficientModelData):
        train_distress_model(
            train,
            validation=None,
            features=SECTOR_ADJUSTED_FEATURES,
            min_unique_positive_issuers=2,
        )


def test_stopping_fold_raises_when_no_valid_stopping_fold_exists() -> None:
    """Fail-closed: selector's empty-selection raise is exercised, not the fit raise.

    ``roa`` is observed ONLY on the final period's rows (2023-12-31), so the
    full-train preprocessor fit succeeds (medians exist), but no inner fold's
    training block ever contains the final period -- ``tr`` blocks only hold
    rows strictly before each ``va`` block -- so every fold fails condition
    (2) and ``_select_valid_stopping_folds`` returns ``[]``. The caller must
    then raise exactly ``"No temporal early-stopping window with both
    classes."`` (``train.py:1086``), discriminated from the old
    ``"No valid purged temporal early-stopping window."`` message.
    """
    train = _make_temporal_training_frame_with_early_null_block(
        early_null_features=("roa",),
        n_early_dates=23,
        n_valid_dates=1,
    )
    with pytest.raises(
        InsufficientModelData, match="No temporal early-stopping window"
    ):
        train_distress_model(
            train,
            validation=None,
            features=SECTOR_ADJUSTED_FEATURES,
            min_unique_positive_issuers=2,
        )


def test_stopping_fold_filters_late_filing_outlier_without_lookahead() -> None:
    """Ruling R16 Part 1: single late-filing outlier must not poison stop_label_cutoff or leak."""
    from finintel.ml.supervised.train import _select_valid_stopping_folds

    # 11 quarterly dates (2018-Q1..2020-Q3) with realistic Mode B maturity
    # label_available_at = _period_available_at + 365d (= period_end_date + 410d).
    # fold[0] (2019-06-30) normally matures 2020-08-13 <= 2020-09-30 (leaving 2020-Q3
    # as post-maturity calibration fold), while 2019-09-30 matures 2020-11-13 > 2020-09-30.
    # Push ONE row in 2019-06-30 +12 months late (2021-08-13 > 2020-09-30), poisoning
    # max(label_available_at) across every later fold.
    base = _make_temporal_training_frame_with_early_null_block(
        early_null_features=(),
        n_early_dates=0,
        n_valid_dates=11,
    ).with_columns(
        (pl.col("_period_available_at") + pl.duration(days=365)).alias(
            "label_available_at"
        )
    )
    poisoned = base.with_columns(
        pl.when(
            (pl.col("period_end_date") == date(2019, 6, 30))
            & (pl.col("issuer_id") == "HHH")
        )
        .then(pl.lit(date(2021, 8, 13)))
        .otherwise(pl.col("label_available_at"))
        .alias("label_available_at")
    )
    y_train = poisoned["distress_target"].to_numpy().astype(np.int8)
    oof_strategy, inner_folds = _build_inner_oof_folds(poisoned, y_train)
    assert oof_strategy == "PURGED_TEMPORAL_OOF"

    selected = _select_valid_stopping_folds(
        poisoned,
        y_train,
        inner_folds,
        features=SECTOR_ADJUSTED_FEATURES,
    )
    assert len(selected) == 1
    _, stop_va_idx = selected[0]
    stop_frame = poisoned[stop_va_idx.tolist()]
    assert stop_frame["period_end_date"].unique().to_list() == [date(2019, 6, 30)]
    # The poisoned outlier HHH on 2019-06-30 must be excluded from the stopping eval_set.
    assert stop_frame.filter(pl.col("issuer_id") == "HHH").height == 0
    stop_cutoff = stop_frame["label_available_at"].max()
    assert isinstance(stop_cutoff, date)
    later_cal_folds = [
        (tr, va)
        for tr, va in inner_folds
        if poisoned[va.tolist()].filter(pl.col("period_end_date") < stop_cutoff).height
        == 0
    ]
    assert len(later_cal_folds) >= 1
    earliest_cal_date = min(
        poisoned[va.tolist()]["period_end_date"].min() for _, va in later_cal_folds
    )
    assert isinstance(earliest_cal_date, date)
    assert stop_cutoff <= earliest_cal_date

    trained = train_distress_model(
        poisoned,
        validation=None,
        features=SECTOR_ADJUSTED_FEATURES,
        min_unique_positive_issuers=2,
    )
    assert trained.oof_strategy == "PURGED_TEMPORAL_OOF"
    assert trained.temporal_validation_windows["early_stop_fold_count"] == 1
    assert trained.temporal_validation_windows["early_stopping"] == ["2019-06-30"]
    assert trained.temporal_validation_windows["calibration_fold_count"] >= 1
    assert (
        trained.temporal_validation_windows["early_stopping_mode"]
        == "PURGED_TEMPORAL_EARLY_STOPPING"
    )
    stop_avail = trained.temporal_validation_windows[
        "early_stopping_labels_available_at"
    ]
    cal_dates = trained.temporal_validation_windows["calibration"]
    assert isinstance(stop_avail, list) and isinstance(cal_dates, list)
    assert max(stop_avail) <= min(cal_dates)
    assert np.isfinite(trained.oof_calibrated_probs).all()


def test_short_calibration_window_already_purged_oof_platt_and_standalone_fail_closed() -> None:
    """Ruling R16 Part 2: default fit_margins stays fail-closed; already_purged_oof=True calibrates short 2Q windows."""
    from finintel.ml.supervised.train import PLATT_MAX_SLOPE, PLATT_MIN_SLOPE

    short_2q = _make_temporal_training_frame_with_early_null_block(
        early_null_features=(),
        n_early_dates=0,
        n_valid_dates=2,
    )
    y_short = short_2q["distress_target"].to_numpy().astype(np.int8)
    margins = np.where(y_short == 1, 1.4, -1.6) + np.linspace(
        -0.25, 0.25, num=y_short.size, dtype=np.float64
    )

    # Default standalone caller (already_purged_oof=False) MUST fail closed on 2Q window.
    with pytest.raises(InsufficientModelData, match="temporal"):
        MarginPlattCalibrator(None).fit_margins(
            margins, y_short, temporal_frame=short_2q
        )
    with pytest.raises(InsufficientModelData, match="temporal"):
        MarginPlattCalibrator(None).fit_margins(
            margins, y_short, temporal_frame=short_2q, already_purged_oof=False
        )

    # Already-365d-purged OOF margins calibrate cleanly without redundant nested purge.
    cal = MarginPlattCalibrator(None).fit_margins(
        margins, y_short, temporal_frame=short_2q, already_purged_oof=True
    )
    assert PLATT_MIN_SLOPE <= cal.slope <= PLATT_MAX_SLOPE
    assert np.isfinite(cal.intercept)
    assert cal.oof_probabilities.shape == (y_short.size,)
    assert np.isfinite(cal.oof_probabilities).all()
    assert bool(np.all((cal.oof_probabilities > 0.0) & (cal.oof_probabilities < 1.0)))


def test_short_history_uses_fixed_baseline_trees_without_tuning_when_purged_oof_exists() -> None:
    """Ruling R16 Part 3: EXACT-2022-shaped short history skips Pass 1 tuning cleanly with fixed 60 trees."""
    from finintel.ml.supervised.train import XGB_DEFAULT_N_ESTIMATORS

    # 11 quarterly dates (2018-Q1..2020-Q3) with 3 leading all-null TTM quarters
    # (2018-Q1..Q3): only 2020-Q1..Q3 folds have observed feature medians in `tr`,
    # and 2020-Q1 + 365d = 2021-Q1 > 2020-Q3 so no stopping fold can leave a
    # post-maturity calibration fold, while 3 valid 365d-purged OOF folds exist.
    short_history = _make_temporal_training_frame_with_early_null_block(
        early_null_features=("roa", "roic", "interest_coverage"),
        n_early_dates=3,
        n_valid_dates=8,
    ).with_columns(
        (pl.col("_period_available_at") + pl.duration(days=365)).alias(
            "label_available_at"
        )
    )
    result = train_distress_model(
        short_history,
        validation=None,
        features=SECTOR_ADJUSTED_FEATURES,
        min_unique_positive_issuers=2,
    )
    assert XGB_DEFAULT_N_ESTIMATORS == 60
    assert result.oof_strategy == "PURGED_TEMPORAL_OOF"
    assert result.best_n_estimators == 60
    assert result.temporal_validation_windows["early_stop_fold_count"] == 0
    assert result.temporal_validation_windows["early_stopping"] == []
    assert result.temporal_validation_windows["early_stopping_labels_available_at"] == []
    assert (
        result.temporal_validation_windows["early_stopping_mode"]
        == "FIXED_BASELINE_NO_TUNING"
    )
    cal_count = result.temporal_validation_windows["calibration_fold_count"]
    assert isinstance(cal_count, int) and cal_count == 3
    assert result.temporal_validation_windows["calibration"] == [
        "2020-03-31",
        "2020-06-30",
        "2020-09-30",
    ]
    assert np.isfinite(result.oof_calibrated_probs).all()
    assert result.oof_calibrated_probs.size > 0

