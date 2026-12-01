"""Stress-accounting identities on original financial inputs; no DB/HTTP substitutes."""

import polars as pl
import pytest

from finintel.analytics.ratios import calculate_ratios
from finintel.analytics.stress_test import StressScenario, simulate_financial_stress
from tests.real_financial import real_periods
from finintel.exceptions import ContractViolationError


def _inputs() -> pl.DataFrame:
    return calculate_ratios(real_periods(("FPT",))).filter(
        (pl.col("period_type") == "ANNUAL") & (pl.col("fiscal_year") == 2025)
    )


def test_fx_principal_revaluation_is_debt_and_ebt_but_not_cfo() -> None:
    # Sensitivity scenario: all actual reported debt is exposed to FX.
    inputs = _inputs().with_columns(pl.col("total_debt").alias("net_fx_debt_vnd"))
    base = simulate_financial_stress(inputs, StressScenario("base")).row(0, named=True)
    shocked = simulate_financial_stress(
        inputs, StressScenario("fx", fx_depreciation_pct=0.1)
    ).row(0, named=True)
    principal_loss = inputs["total_debt"][0] * 0.1
    assert shocked["stressed_total_debt"] - base[
        "stressed_total_debt"
    ] == pytest.approx(principal_loss)
    assert base["stressed_ebt"] - shocked["stressed_ebt"] == pytest.approx(
        principal_loss + shocked["fx_cash_interest_shock"]
    )
    assert shocked["stressed_borrowing_cost_ttm"] - base[
        "stressed_borrowing_cost_ttm"
    ] == pytest.approx(shocked["fx_cash_interest_shock"])
    assert shocked["stressed_cfo_ttm"] == pytest.approx(
        base["stressed_cfo_ttm"]
        - shocked["fx_cash_interest_shock"] * (1 - inputs["effective_tax_rate"][0])
    )


def test_repricing_uses_short_term_share_or_explicit_floating_share() -> None:
    inputs = _inputs()
    scenario = StressScenario("rates", interest_rate_shock_bps=100)
    default = simulate_financial_stress(inputs, scenario).row(0, named=True)
    assert default["stressed_borrowing_cost_ttm"] - inputs["borrowing_cost_ttm"][
        0
    ] == pytest.approx(inputs["BS_SHORT_TERM_BORROWINGS"][0] * 0.01)
    fixed = simulate_financial_stress(
        inputs,
        StressScenario("fixed", interest_rate_shock_bps=100, floating_debt_ratio=0),
    ).row(0, named=True)
    assert fixed["stressed_borrowing_cost_ttm"] == inputs["borrowing_cost_ttm"][0]
    with pytest.raises(ContractViolationError):
        StressScenario("invalid", floating_debt_ratio=1.01)


def test_missing_gross_margin_never_turns_opex_into_cogs() -> None:
    inputs = _inputs().with_columns(
        pl.lit(None, dtype=pl.Float64).alias("gross_margin")
    )
    result = simulate_financial_stress(
        inputs, StressScenario("inventory", dio_shock_days=30)
    ).row(0, named=True)
    assert result["stressed_cogs_ttm"] == inputs["cogs_ttm"][0]
    missing_cogs = inputs.with_columns(pl.lit(None, dtype=pl.Float64).alias("cogs_ttm"))
    assert (
        simulate_financial_stress(
            missing_cogs, StressScenario("inventory", dio_shock_days=30)
        )["stressed_cfo_ttm"][0]
        is None
    )
    assert (
        simulate_financial_stress(missing_cogs, StressScenario("no_inventory"))[
            "stressed_cfo_ttm"
        ][0]
        == inputs["cfo_ttm"][0]
    )
