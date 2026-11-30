"""VAS regressions against unchanged FHSC values, including blank zero-line encoding."""

import polars as pl
import pytest
from pathlib import Path

from finintel.analytics.intermediates import (
    CURRENT_TAX,
    DEFERRED_TAX,
    EQUITY,
    NCI,
    TRADE_RECEIVABLES,
    prepare_periods,
)
from finintel.analytics.ratios import calculate_ratios
from tests.real_financial import AS_OF, archived_financials, real_periods


def test_vn30_invested_capital_reconciles_every_valid_row() -> None:
    periods = real_periods()
    valid = periods.filter(
        pl.all_horizontal(
            pl.col(n).is_not_null() for n in ("invested_capital", "net_debt", EQUITY)
        )
    )
    assert valid.height > 100
    residual = valid.select(
        (pl.col("invested_capital") - (pl.col("net_debt") + pl.col(EQUITY))).abs().max()
    ).item()
    print(f"VN30 capital identity: rows={valid.height}, max_residual={residual}")
    assert residual < 1e-6


def test_blank_vas_zero_lines_preserve_parent_equity_tax_and_ratios() -> None:
    facts, issuers = archived_financials()
    # VAS permits blank zero lines. Remove only originally reported exact zeros;
    # no financial value or disclosure date is manufactured.
    blank_ids = (NCI, DEFERRED_TAX, TRADE_RECEIVABLES)
    zeros = facts.filter(pl.col("metric_id").is_in(blank_ids) & (pl.col("value") == 0))
    assert zeros.height > 0
    blank = facts.filter(
        ~(pl.col("metric_id").is_in(blank_ids) & (pl.col("value") == 0))
    )
    before = calculate_ratios(real_periods())
    after = calculate_ratios(prepare_periods(blank, issuers, as_of=AS_OF))
    keys = ["issuer_id", "period_type", "period_end_date", "statement_scope"]
    paired = after.join(before, on=keys, suffix="_reported")
    for name in (
        "parent_equity",
        "effective_tax_rate",
        "nopat_ttm",
        "roe_parent",
        "roic",
        "quick_ratio",
    ):
        valid = paired.filter(pl.col(f"{name}_reported").is_not_null())
        assert valid.height > 0
        assert valid[name].null_count() == 0, name
        assert valid[name].to_list() == pytest.approx(
            valid[f"{name}_reported"].to_list()
        ), name
    missing_tax = facts.filter(pl.col("metric_id") != CURRENT_TAX)
    tax_periods = prepare_periods(missing_tax, issuers, as_of=AS_OF)
    assert (
        tax_periods.filter(pl.col("IS_PROFIT_BEFORE_TAX") > 0)[
            "effective_tax_rate"
        ].null_count()
        > 0
    )


def test_real_recapitalization_uses_current_equity_for_leverage() -> None:
    periods = real_periods(("HVN",))
    recap = calculate_ratios(periods).filter(
        (pl.col(EQUITY) > 0)
        & (pl.col(f"{EQUITY}_prior") <= 0)
        & pl.col("total_debt").is_not_null()
    )
    assert recap.height > 0, "Archive must contain actual HVN recapitalization."
    for row in recap.iter_rows(named=True):
        assert row["debt_to_equity"] == pytest.approx(row["total_debt"] / row[EQUITY])
        assert row["net_debt_to_equity"] == pytest.approx(row["net_debt"] / row[EQUITY])
        assert row["roe_total"] is None


def test_tt99_legacy_borrowing_cost_fallback_has_explicit_flag() -> None:
    from finintel.analytics.intermediates import _aggregates

    # Exercise a schema transition on unchanged historical amounts, without
    # presenting the transition scenario as an actual TT99 filing.
    periods = (
        real_periods(("FPT",))
        .filter(pl.col("IS_INTEREST_EXPENSE").is_not_null())
        .with_columns(
            pl.lit("VAS_TT99_2025").alias("taxonomy_version"),
            pl.lit(None, dtype=pl.Float64).alias("IS_BORROWING_COSTS"),
        )
    )
    assert periods.height > 0
    assert set(_aggregates(periods)["borrowing_cost_flag"].to_list()) == {
        "MIXED_REGIME_BORROWING_COST"
    }


def test_golden_vn30_snapshot_on_live_postgres_ducklake(tmp_path: Path) -> None:
    from finintel.analytics.tables import build_analytics_tables
    from finintel.pipeline.state_store import StateStore
    from finintel.storage.ducklake_store import (
        DuckLakeStore,
        read_postgres_active_snapshot,
    )
    from finintel.storage.repository import ParquetRepository

    facts, issuers = archived_financials()
    tables = build_analytics_tables(facts, issuers, as_of=AS_OF)
    ratios = tables["financial_ratios.parquet"]
    assert ratios.filter(pl.col("roic").is_not_null()).height > 100
    state = StateStore(data_root=tmp_path)
    state.initialize()
    state.start_run("phase3-vas", "CLI_MANUAL", {}, None)
    lake = DuckLakeStore(data_path=tmp_path / "lakehouse/data", state_store=state)
    version = lake.publish_snapshot(
        "snap_phase3_vas",
        {**tables, "financial_facts.parquet": facts, "issuers.parquet": issuers},
        run_id="phase3-vas",
    )
    pointer = read_postgres_active_snapshot(
        postgres_dsn_env=lake.postgres_dsn_env, catalog_alias=lake.catalog_alias
    )
    assert pointer is not None and pointer.ducklake_version == version
    repository = ParquetRepository(
        data_root=tmp_path, backend="ducklake", lakehouse_data_path=lake.data_path
    )
    published = repository.read_table("financial_ratios.parquet").sort(
        "issuer_id", "period_type", "period_end_date"
    )
    assert published.equals(ratios.sort("issuer_id", "period_type", "period_end_date"))
    print(
        f"Golden snapshot: issuers={issuers.height}, facts={facts.height}, ratios={published.height}, version={version}"
    )
