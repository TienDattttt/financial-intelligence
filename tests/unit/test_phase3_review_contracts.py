"""Adversarial Phase 3 regressions over original observations and invalid-evidence scenarios."""

from dataclasses import replace
from datetime import date

import numpy as np
import polars as pl
import pytest

from finintel.exceptions import ContractViolationError
from finintel.ml.mrm_tt99 import evaluate_tt99_gate_from_psi_report
from finintel.ml.supervised.train import (
    _build_inner_oof_folds,
    compute_taxonomy_drift_psi,
    score_distress_model,
    train_distress_model,
)
from tests.real_financial import real_ml_panel, real_periods
from tests.unit.test_ml_phase3_contracts import _real_training


@pytest.mark.parametrize(
    "evidence",
    [
        {},
        {"x": {"psi": None}},
        {"x": {"psi": float("nan"), "missing_rate_delta": 0}},
        {"x": {"psi": 0.01, "missing_rate_delta": float("inf")}},
    ],
)
def test_missing_mrm_evidence_never_opens_public_pd(
    evidence: dict[str, dict[str, float | None]],
) -> None:
    gate = evaluate_tt99_gate_from_psi_report(
        {"target_rows": 200, "feature_drift": evidence}
    )
    assert gate["shadow_mode_active"] is True
    assert gate["auto_promote_allowed"] is False


def test_zero_event_evaluation_quarter_is_still_scored_oof() -> None:
    panel = real_ml_panel().filter(pl.col("distress_target").is_not_null())
    y = panel["distress_target"].to_numpy().astype(np.int8)
    last = (
        panel.group_by("period_end_date")
        .agg(pl.col("distress_target").sum().alias("positives"))
        .filter(
            (pl.col("positives") == 0) & (pl.col("period_end_date") >= date(2021, 1, 1))
        )["period_end_date"]
        .max()
    )
    assert isinstance(last, date)
    panel = panel.filter(pl.col("period_end_date") <= last)
    y = panel["distress_target"].to_numpy().astype(np.int8)
    assert panel.filter(pl.col("period_end_date") == last)["distress_target"].sum() == 0
    _, folds = _build_inner_oof_folds(panel, y, calibration=True)
    covered = set(np.concatenate([va for _, va in folds]).tolist())
    latest_indices = set(
        np.flatnonzero(
            panel["period_end_date"].to_numpy() == np.datetime64(last)
        ).tolist()
    )
    assert latest_indices.issubset(covered)


def test_missing_bond_evidence_is_unknown_debt_not_zero() -> None:
    from finintel.analytics.merton_dtd import compute_merton_dtd_series
    from tests.unit.test_merton_dtd_pit_fixes import _prices

    periods = real_periods(("FPT",)).with_columns(
        pl.lit(None, dtype=pl.Float64).alias("BS_CONVERTIBLE_BONDS")
    )
    result = compute_merton_dtd_series(_prices(), periods)
    assert result.filter(pl.col("dtd_flag") == "VALID").is_empty()
    assert result.filter(pl.col("dtd_flag") == "MISSING_DEBT_DATA").height > 0


def test_trainer_rejects_labeled_rows_with_unknown_maturity() -> None:
    panel = real_ml_panel().filter(
        (pl.col("label_available_at") <= date(2025, 1, 1))
        & (pl.col("taxonomy_version") == "VAS_TT200_2014")
        & pl.col("distress_target").is_not_null()
    )
    corrupt = panel.with_row_index("_test_index").with_columns(
        pl.when(pl.col("_test_index") == 0)
        .then(None)
        .otherwise(pl.col("label_available_at"))
        .alias("label_available_at")
    )
    with pytest.raises(ContractViolationError, match="maturity"):
        train_distress_model(corrupt)


def test_shadow_monitoring_retains_internal_score_drift_but_never_public_pd() -> None:
    trained = replace(
        _real_training(),
        tt99_mrm_gate={"verdict": "DRIFT_BREACH", "shadow_mode_active": True},
    )
    panel = real_ml_panel()
    ref = panel.filter(
        (pl.col("taxonomy_version") == "VAS_TT200_2014")
        & (pl.col("fiscal_year") >= 2024)
    )
    target = panel.filter(pl.col("taxonomy_version") == "VAS_TT99_2025")
    report = compute_taxonomy_drift_psi(
        ref, target, result=trained, features=("roa", "current_ratio")
    )
    assert report["score_drift"]["tgt_mean_pd"] is not None
    assert (
        score_distress_model(trained, target)["calibrated_distress_prob"].null_count()
        == target.height
    )


def test_mart_missing_shares_is_not_flagged_ok() -> None:
    from finintel.analytics.valuation_mart import build_pit_valuation_mart
    from tests.unit.test_merton_dtd_pit_fixes import _prices

    periods = (
        real_periods(("FPT",))
        .filter((pl.col("period_type") == "ANNUAL") & (pl.col("fiscal_year") == 2024))
        .with_columns(
            pl.lit(None, dtype=pl.Float64).alias("estimated_shares_outstanding")
        )
    )
    prices = _prices().with_columns(
        pl.lit(None, dtype=pl.Float64).alias("shares_outstanding_market")
    )
    mart = build_pit_valuation_mart(periods, prices)
    assert mart["pe_ttm"][0] is None
    assert mart["pe_flag"][0] == "MISSING_SHARES"


def test_annual_xlsx_cannot_be_declared_quarterly() -> None:
    from tests.integration.test_phase3_private_credit_live import _original_fpt_workbook
    from finintel.private_credit.vas_excel_parser import parse_vas_excel_workbook
    from finintel.private_credit._xlsx_guards import PrivateCreditValidationError

    workbook, _ = _original_fpt_workbook()
    with pytest.raises(PrivateCreditValidationError):
        parse_vas_excel_workbook(
            workbook,
            filename="actual-annual.xlsx",
            company_name="FPT",
            period_type="QUARTER",
            fiscal_year_start_month=1,
        )


def test_noncalendar_quarters_share_one_fiscal_year_and_unverified_provenance() -> None:
    from finintel.private_credit._qg1 import facts_to_canonical_polars, ParsedFactRow

    original = real_periods(("FPT",)).filter(
        pl.col("period_end_date").is_in(
            [date(2024, 9, 30), date(2024, 12, 31), date(2025, 3, 31)]
        )
        & (pl.col("period_type") == "QUARTER")
    )
    rows = [
        ParsedFactRow(
            "BALANCE_SHEET",
            "270",
            "BS_TOTAL_ASSETS",
            "Assets",
            row["period_end_date"],
            row["fiscal_year"],
            row["BS_TOTAL_ASSETS"],
        )
        for row in original.iter_rows(named=True)
    ]
    facts, _ = facts_to_canonical_polars(
        rows,
        issuer_id="PRIVATE",
        ticker="PRIVATE",
        company_name="Declared April fiscal year",
        icb_code_level2=None,
        statement_scope="CONSOLIDATED",
        taxonomy_version="VAS_TT200_2014",
        period_type="QUARTER",
        fiscal_year_start_month=4,
    )
    assert set(facts["fiscal_year"].to_list()) == {2024}
    assert facts["published_at"].null_count() == facts.height
    assert set(facts["published_at_basis"].to_list()) == {"UNKNOWN"}
    assert facts["is_filed_late"].null_count() == facts.height


def test_explicit_zero_debt_fx_exposure_preserves_cashflow() -> None:
    from finintel.analytics.ratios import calculate_ratios
    from finintel.analytics.stress_test import StressScenario, simulate_financial_stress

    inputs = (
        calculate_ratios(real_periods(("BMP", "SAB", "DPM")))
        .filter(
            (pl.col("total_debt") == 0)
            & pl.col("borrowing_cost_ttm").is_not_null()
            & pl.col("cfo_ttm").is_not_null()
            & (pl.col("net_revenue_ttm") > 0)
            & pl.col("gross_margin").is_not_null()
        )
        .head(1)
        .with_columns(pl.lit(0.0).alias("net_fx_debt_vnd"))
    )
    assert inputs.height == 1, "Archive must contain an actually debt-free issuer."
    base = simulate_financial_stress(inputs, StressScenario("base"))
    shock = simulate_financial_stress(
        inputs, StressScenario("fx", fx_depreciation_pct=0.1)
    )
    assert shock["stressed_cfo_ttm"][0] == base["stressed_cfo_ttm"][0]
