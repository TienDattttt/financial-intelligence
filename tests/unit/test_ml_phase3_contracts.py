"""Temporal/censoring/MRM regression tests on archived financial and regulatory observations."""

from datetime import date
from pathlib import Path

import numpy as np
import polars as pl
import pytest

from finintel.exceptions import ContractViolationError
from finintel.ml.supervised.target import build_distress_targets
from finintel.ml.supervised.train import (
    _build_inner_oof_folds,
    MarginPlattCalibrator,
    TrainingResult,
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
