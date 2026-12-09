"""Outage guard and unchanged-frame diff helpers for incremental EOD market price sync."""

from __future__ import annotations

from dataclasses import dataclass

import polars as pl

from finintel.exceptions import TransientSourceError
from finintel.ports.market_prices import MARKET_PRICES_KEY


@dataclass(frozen=True)
class MarketPriceSyncStats:
    """Per-sync ticker health metrics for Port 3 EOD market prices."""

    attempted_tickers: int
    failed_tickers: int


def evaluate_market_price_sync_health(stats: MarketPriceSyncStats) -> None:
    """Raise ``TransientSourceError`` when >= 80% of attempted tickers failed."""
    if stats.attempted_tickers <= 0:
        return
    threshold = max(1, int(0.8 * stats.attempted_tickers))
    if stats.failed_tickers >= threshold:
        raise TransientSourceError(
            f"Market prices EOD upstream outage ({stats.failed_tickers}/"
            f"{stats.attempted_tickers} tickers failed); refusing silent stale SYNCED mark."
        )


def frames_equal_market_prices(old_df: pl.DataFrame, new_df: pl.DataFrame) -> bool:
    """Return True when two canonical market_prices DataFrames have identical contents."""
    if old_df.height != new_df.height or old_df.columns != new_df.columns:
        return False
    if old_df.is_empty():
        return True
    key_cols = list(MARKET_PRICES_KEY)
    return old_df.sort(key_cols).equals(new_df.sort(key_cols), null_equal=True)


def count_changed_market_price_rows(old_df: pl.DataFrame, new_df: pl.DataFrame) -> int:
    """Count inserted, deleted, or modified ``(issuer_id, trade_date)`` rows."""
    if frames_equal_market_prices(old_df, new_df):
        return 0
    if old_df.is_empty():
        return new_df.height
    if new_df.is_empty():
        return old_df.height
    key_cols = list(MARKET_PRICES_KEY)
    added_or_kept = new_df.join(old_df, on=key_cols, how="anti").height
    removed = old_df.join(new_df, on=key_cols, how="anti").height
    common = new_df.join(old_df, on=key_cols, how="inner", suffix="_old")
    val_cols = [c for c in new_df.columns if c not in key_cols]
    modified_exprs = [
        (
            (pl.col(c).is_null() != pl.col(f"{c}_old").is_null())
            | (
                pl.col(c).is_not_null()
                & pl.col(f"{c}_old").is_not_null()
                & (pl.col(c) != pl.col(f"{c}_old"))
            )
        )
        for c in val_cols
    ]
    modified = (
        int(common.filter(pl.any_horizontal(modified_exprs)).height)
        if modified_exprs and not common.is_empty()
        else 0
    )
    return added_or_kept + removed + modified


__all__ = [
    "MarketPriceSyncStats",
    "count_changed_market_price_rows",
    "evaluate_market_price_sync_health",
    "frames_equal_market_prices",
]
