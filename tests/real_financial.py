"""Immutable local source data for Phase 3 scientific regression tests."""

from datetime import date
from functools import lru_cache
from pathlib import Path

import polars as pl

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "data/universe_600_800"
AS_OF = date(2026, 12, 1)
VN30_CORPORATES = (
    "FPT",
    "VNM",
    "HPG",
    "GAS",
    "GVR",
    "MSN",
    "MWG",
    "PLX",
    "SAB",
    "VHM",
    "VIC",
    "VJC",
    "VRE",
)


@lru_cache(maxsize=8)
def archived_financials(
    tickers: tuple[str, ...] = VN30_CORPORATES,
) -> tuple[pl.DataFrame, pl.DataFrame]:
    facts = (
        pl.scan_parquet(
            SOURCE / "curated/financial_facts/ml03b_full/financial_facts.parquet"
        )
        .filter(pl.col("issuer_id").is_in(tickers) & (pl.col("fiscal_year") >= 2020))
        .collect()
    )
    issuers = pl.read_parquet(SOURCE / "curated/issuers.parquet").filter(
        pl.col("issuer_id").is_in(tickers)
    )
    assert facts.height > 0 and issuers.height == len(tickers), (
        "Real archive is required."
    )
    return facts, issuers


@lru_cache(maxsize=8)
def real_periods(
    tickers: tuple[str, ...] = VN30_CORPORATES, *, include_ml_inputs: bool = False
) -> pl.DataFrame:
    from finintel.analytics.intermediates import prepare_periods

    facts, issuers = archived_financials(tickers)
    return prepare_periods(
        facts, issuers, as_of=AS_OF, include_ml_inputs=include_ml_inputs
    )


@lru_cache(maxsize=1)
def real_ml_panel() -> pl.DataFrame:
    from finintel.analytics.intermediates import prepare_periods
    from finintel.analytics.ratios import calculate_ratios
    from finintel.ml.classical_scores import add_classical_scores
    from finintel.ml.supervised.target import build_distress_targets

    tickers = (
        *VN30_CORPORATES,
        "HBC",
        "HVN",
        "PVX",
        "TTF",
        "HNG",
        "POM",
        "QBS",
        "DLG",
        "NVL",
        "SMC",
        "SJF",
        "ITA",
        "OGC",
        "HAG",
        "AAM",
        "AAT",
    )
    facts = (
        pl.scan_parquet(
            SOURCE / "curated/financial_facts/ml03b_full/financial_facts.parquet"
        )
        .filter(pl.col("issuer_id").is_in(tickers) & (pl.col("fiscal_year") >= 2010))
        .collect()
    )
    issuers = pl.read_parquet(SOURCE / "curated/issuers.parquet").filter(
        pl.col("issuer_id").is_in(tickers)
    )
    periods = add_classical_scores(
        calculate_ratios(
            prepare_periods(facts, issuers, as_of=AS_OF, include_ml_inputs=True)
        )
    )
    regulatory = pl.read_parquet(SOURCE / "regulatory_ledger/regulatory_events.parquet")
    return build_distress_targets(
        periods, mode="REGULATORY_DISTRESS", as_of=AS_OF, regulatory_events=regulatory
    )
