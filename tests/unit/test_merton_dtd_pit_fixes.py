"""Real market-history regressions for debt evidence, drift, and valuation parity."""

from datetime import date, timedelta

import polars as pl
import pytest
from pathlib import Path

from finintel.analytics.merton_dtd import (
    _attach_issuer_market_stats,
    compute_merton_dtd_series,
)
from finintel.analytics.market_valuation import compute_pit_valuation_series
from finintel.analytics.valuation_mart import build_pit_valuation_mart
from finintel.analytics.ratios import calculate_ratios
from tests.real_financial import SOURCE, real_periods


def _prices() -> pl.DataFrame:
    return (
        pl.read_parquet(SOURCE / "market_prices/market_prices.parquet")
        .filter(pl.col("ticker") == "FPT")
        .sort("trade_date")
    )


def test_missing_debt_is_unknown_even_when_other_balance_lines_exist() -> None:
    periods = real_periods(("FPT",)).with_columns(
        pl.lit(None, dtype=pl.Float64).alias("BS_SHORT_TERM_BORROWINGS"),
        pl.lit(None, dtype=pl.Float64).alias("BS_LONG_TERM_BORROWINGS"),
    )
    result = compute_merton_dtd_series(_prices(), periods)
    mature = result.filter(pl.col("dtd_flag") != "INSUFFICIENT_TRADING_SESSIONS")
    assert mature.height > 100
    assert "ZERO_FINANCIAL_DEBT" not in mature["dtd_flag"].to_list()
    assert "MISSING_DEBT_DATA" in mature["dtd_flag"].to_list()
    assert mature["merton_dtd"].null_count() == mature.height


def test_drift_is_simple_trailing_return_and_requires_180_sessions() -> None:
    prices = _prices().filter(pl.col("volume") > 0).tail(252)
    stats = _attach_issuer_market_stats(prices, 0.045)
    assert not stats["_ok_sess"][178]
    trailing = prices.filter(
        pl.col("trade_date") >= prices["trade_date"][-1] - timedelta(days=365)
    )
    assert stats["_mu_t"][-1] == pytest.approx(
        trailing["close_adj"][-1] / trailing["close_adj"][0] - 1
    )


def test_time_varying_risk_free_series_is_joined_without_future_rates() -> None:
    # Declared rate sensitivity scenario; original market/financial values remain unchanged.
    prices = _prices()
    rates = pl.DataFrame(
        {
            "trade_date": [prices["trade_date"][0], prices["trade_date"][-2]],
            "risk_free_rate": [0.04, 0.05],
        }
    )
    result = compute_merton_dtd_series(
        prices, real_periods(("FPT",)), risk_free_rate=rates
    )
    assert result["risk_free_rate"][-1] == 0.05
    assert result["risk_free_rate"][-3] == 0.04


def test_pe_mart_matches_daily_series_on_identical_actual_disclosure_and_price() -> (
    None
):
    periods = calculate_ratios(real_periods(("FPT",))).with_columns(
        pl.col("_period_available_at").alias("available_at")
    )
    annual = periods.filter(pl.col("period_type") == "ANNUAL")
    mart = build_pit_valuation_mart(annual, _prices())
    series = compute_pit_valuation_series(_prices(), annual, period_type="ANNUAL")
    paired = mart.join(
        series,
        left_on=["issuer_id", "effective_trade_date", "period_end_date"],
        right_on=["issuer_id", "trade_date", "period_end_date"],
        suffix="_series",
    ).filter(pl.col("pe_ttm").is_not_null() & pl.col("pe_ttm_series").is_not_null())
    assert paired.height >= 3
    assert paired["pe_ttm"].to_list() == pytest.approx(
        paired["pe_ttm_series"].to_list(), abs=1e-6
    )


def test_screener_fallback_uses_only_observed_prices_and_disclosures(
    tmp_path: Path,
) -> None:
    from finintel.analytics.tables import build_analytics_tables
    from finintel.pipeline.state_store import StateStore
    from finintel.storage.ducklake_store import DuckLakeStore
    from finintel.storage.repository import ParquetRepository
    from finintel.serving.queries._screener_filters import (
        _compute_pit_valuation_fallback,
    )
    from tests.real_financial import AS_OF, archived_financials

    facts, issuers = archived_financials(("FPT",))
    tables = build_analytics_tables(facts, issuers, as_of=AS_OF)
    prices = _prices()
    (tmp_path / "market_prices").mkdir()
    prices.write_parquet(tmp_path / "market_prices/market_prices.parquet")
    state = StateStore(data_root=tmp_path)
    state.initialize()
    lake = DuckLakeStore(data_path=tmp_path / "lakehouse/data", state_store=state)
    cutoff = date(2025, 6, 1)
    for i, ratios in enumerate(
        (
            tables["financial_ratios.parquet"],
            tables["financial_ratios.parquet"].with_columns(
                pl.lit(None, dtype=pl.Date).alias("available_at")
            ),
        )
    ):
        run = f"pit-{i}"
        state.start_run(run, "CLI_MANUAL", {}, None)
        lake.publish_snapshot(
            f"snap_pit_{i}",
            {
                **tables,
                "financial_ratios.parquet": ratios,
                "financial_facts.parquet": facts,
                "issuers.parquet": issuers,
            },
            run_id=run,
        )
        repo = ParquetRepository(data_root=tmp_path, backend="ducklake")
        result = _compute_pit_valuation_fallback(
            repo,
            statement_scope="CONSOLIDATED",
            period_type="ANNUAL",
            period_end_date=date(2024, 12, 31),
            as_of=cutoff,
            connection=None,
        )
        if i == 0:
            assert result.height == 1
            expected = compute_pit_valuation_series(
                prices.filter(pl.col("trade_date") <= cutoff),
                real_periods(("FPT",)),
                period_type="ANNUAL",
            ).tail(1)
            assert result["pe_ttm"][0] == pytest.approx(expected["pe_ttm"][0], abs=1e-6)
            stale = _compute_pit_valuation_fallback(
                repo,
                statement_scope="CONSOLIDATED",
                period_type="ANNUAL",
                period_end_date=date(2024, 12, 31),
                as_of=date(2026, 11, 1),
                connection=None,
            )
            assert stale.is_empty() or stale["pe_ttm"].null_count() == stale.height
        else:
            assert result.is_empty(), (
                "Missing disclosure evidence must not use period end."
            )
