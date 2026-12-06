"""Point-in-time (PIT) Shumway/Campbell market & Vietnam liquidity signals (Task T5.1).

Verified Sources:
    - Shumway, T. (2001). "Forecasting Bankruptcy More Accurately: A Simple Hazard Model."
      The Journal of Business, Vol. 74, No. 1, pp. 101-124.
    - Campbell, J. Y., Hilscher, J., & Szilagyi, J. (2008). "In Search of Distress Risk."
      The Journal of Finance, Vol. 63, No. 6, pp. 2899-2939.
    - Polars DataFrame.rolling / join_asof documentation:
      https://docs.pola.rs/api/python/stable/reference/dataframe/api/polars.DataFrame.join_asof.html

All 5 daily signals are strictly PIT-causal (``trade_date <= _period_available_at`` and
``trade_date <= as_of`` when provided), vectorized in Polars without Python row loops,
and fail-closed against post-target attachment and non-finite outputs.
"""

from __future__ import annotations

import math
from datetime import date
from typing import Any

import polars as pl

from finintel.exceptions import ContractViolationError
from finintel.ports.market_prices import validate_market_prices

MARKET_SIGNAL_FEATURES: tuple[str, ...] = (
    "excess_return_12m",
    "idiosyncratic_volatility_1y",
    "drawdown_from_52w_high",
    "zero_volume_day_ratio_6m",
    "relative_market_cap_pct",
)
MIN_IDIO_VOL_SESSIONS: int = 60
MAX_RETURN_GAP_DAYS: int = 15
MARKET_RETURN_CLIP_ABS: float = 0.50
DEFAULT_STALENESS_TOLERANCE: str = "30d"
TRAILING_1Y_CALENDAR_DAYS: int = 365
TRAILING_6M_CALENDAR_DAYS: int = 180
MIN_EXCESS_RETURN_SPAN_DAYS: int = 180
MAX_TRAILING_SESSIONS: int = 252

_SQRT_252: float = math.sqrt(252.0)
_EXCHANGE_ORDER: tuple[str, ...] = ("HOSE", "HNX", "UPCOM")
MARKET_SIGNALS_SERIES_SCHEMA = pl.Schema(
    {"issuer_id": pl.String, "ticker": pl.String, "trade_date": pl.Date}
    | dict.fromkeys(MARKET_SIGNAL_FEATURES, pl.Float64)
)


def _with_null_market_signal_cols(frame: pl.DataFrame) -> pl.DataFrame:
    """Attach all 5 market signal columns initialized to null Float64."""
    return frame.with_columns(
        *(pl.lit(None, dtype=pl.Float64).alias(col) for col in MARKET_SIGNAL_FEATURES)
    )


def _positive_finite(col_name: str) -> pl.Expr:
    col = pl.col(col_name).cast(pl.Float64)
    return (
        pl.when(col.is_not_null() & col.is_finite() & (col > 0.0))
        .then(col)
        .otherwise(None)
    )


def _non_negative_finite(col_name: str) -> pl.Expr:
    col = pl.col(col_name).cast(pl.Float64)
    return (
        pl.when(col.is_not_null() & col.is_finite() & (col >= 0.0))
        .then(col)
        .otherwise(None)
    )


def _compute_daily_returns_and_market_index(prices: pl.DataFrame) -> pl.DataFrame:
    """Compute sanitized daily stock returns, cross-sectional median market return, and cumulative market index."""
    sanitized = prices.with_columns(
        _positive_finite("close_adj").alias("_px_adj"),
        _positive_finite("close_raw").alias("_px_raw"),
        _non_negative_finite("volume").alias("_vol"),
        _positive_finite("shares_outstanding_market").alias("_shares"),
    )
    with_rets = (
        sanitized.with_columns(
            pl.col("_px_adj").shift(1).over("issuer_id").alias("_prev_px"),
            (pl.col("trade_date") - pl.col("trade_date").shift(1).over("issuer_id"))
            .dt.total_days()
            .alias("_gap_days"),
        )
        .with_columns(
            pl.when(
                pl.col("_px_adj").is_not_null()
                & pl.col("_prev_px").is_not_null()
                & (pl.col("_gap_days") > 0)
                & (pl.col("_gap_days") <= MAX_RETURN_GAP_DAYS)
            )
            .then(pl.col("_px_adj") / pl.col("_prev_px") - 1.0)
            .otherwise(None)
            .alias("_ret_raw")
        )
        .with_columns(
            pl.when(pl.col("_ret_raw").is_not_null() & pl.col("_ret_raw").is_finite())
            .then(pl.col("_ret_raw"))
            .otherwise(None)
            .alias("_ret")
        )
    )

    ret_clip_ok = pl.col("_ret").is_not_null() & (
        pl.col("_ret").abs() <= MARKET_RETURN_CLIP_ABS
    )
    mkt_daily = (
        with_rets.group_by("trade_date", maintain_order=False)
        .agg(
            pl.when(ret_clip_ok & pl.col("_vol").is_not_null() & (pl.col("_vol") > 0.0))
            .then(pl.col("_ret"))
            .otherwise(None)
            .median()
            .alias("_mkt_ret_pos"),
            pl.when(ret_clip_ok)
            .then(pl.col("_ret"))
            .otherwise(None)
            .median()
            .alias("_mkt_ret_any"),
        )
        .sort("trade_date")
        .with_columns(
            pl.coalesce(
                pl.col("_mkt_ret_pos"),
                pl.col("_mkt_ret_any"),
                pl.lit(0.0, dtype=pl.Float64),
            ).alias("_mkt_ret")
        )
        .with_columns((1.0 + pl.col("_mkt_ret")).cum_prod().alias("_mkt_idx"))
        .select("trade_date", "_mkt_ret", "_mkt_idx")
    )

    return (
        with_rets.join(mkt_daily, on="trade_date", how="left")
        .sort(["issuer_id", "trade_date"])
        .with_columns(
            pl.when(
                pl.col("_ret").is_not_null()
                & pl.col("_mkt_ret").is_not_null()
                & pl.col("_mkt_ret").is_finite()
            )
            .then(pl.col("_ret") - pl.col("_mkt_ret"))
            .otherwise(None)
            .alias("_excess_ret")
        )
        .with_columns(
            pl.when(
                pl.col("_excess_ret").is_not_null() & pl.col("_excess_ret").is_finite()
            )
            .then(pl.col("_excess_ret"))
            .otherwise(None)
            .alias("_excess_ret")
        )
    )


def _attach_rolling_and_cross_sectional_signals(frame: pl.DataFrame) -> pl.DataFrame:
    """Compute all 5 PIT daily market & liquidity signals via vectorized Polars windows."""
    prepared = frame.with_columns(
        (pl.col("trade_date") - pl.duration(days=TRAILING_1Y_CALENDAR_DAYS)).alias(
            "_cutoff_1y"
        ),
        pl.col("_vol").is_not_null().cast(pl.UInt32).alias("_vol_ok"),
        (pl.col("_vol") == 0.0).fill_null(False).cast(pl.UInt32).alias("_vol_zero"),
    )

    r365 = prepared.rolling(
        index_column="trade_date",
        period=f"{TRAILING_1Y_CALENDAR_DAYS}d",
        group_by="issuer_id",
        closed="both",
    ).agg(
        pl.col("_excess_ret").std(ddof=1).alias("_std_365"),
        pl.col("_excess_ret").count().alias("_cnt_e_365"),
        pl.col("_px_adj").max().alias("_max_52w"),
        pl.col("_px_adj").count().alias("_cnt_px_365"),
    )

    joined = (
        prepared.join(r365, on=["issuer_id", "trade_date"], how="left", validate="1:1")
        .sort(["issuer_id", "trade_date"])
        .with_columns(
            pl.col("_vol_ok")
            .rolling_sum_by(
                "trade_date",
                window_size=f"{TRAILING_6M_CALENDAR_DAYS}d",
                closed="both",
            )
            .over("issuer_id")
            .alias("_n_vol_6m"),
            pl.col("_vol_zero")
            .rolling_sum_by(
                "trade_date",
                window_size=f"{TRAILING_6M_CALENDAR_DAYS}d",
                closed="both",
            )
            .over("issuer_id")
            .alias("_n_zero_6m"),
        )
    )

    valid_e = (
        joined.filter(pl.col("_excess_ret").is_not_null())
        .select("issuer_id", "trade_date", "_excess_ret")
        .with_columns(
            pl.col("_excess_ret")
            .rolling_std(
                window_size=MAX_TRAILING_SESSIONS,
                min_samples=MIN_IDIO_VOL_SESSIONS,
                ddof=1,
            )
            .over("issuer_id")
            .alias("_std_252")
        )
        .select("issuer_id", "trade_date", "_std_252")
    )
    if valid_e.is_empty():
        joined = joined.with_columns(pl.lit(None, dtype=pl.Float64).alias("_std_252"))
    else:
        joined = joined.join_asof(
            valid_e,
            on="trade_date",
            by="issuer_id",
            strategy="backward",
            check_sortedness=False,
        )

    valid_px = joined.filter(pl.col("_px_adj").is_not_null()).select(
        "issuer_id",
        pl.col("trade_date").alias("_base_date"),
        pl.col("_px_adj").alias("_base_px"),
        pl.col("_mkt_idx").alias("_base_mkt_idx"),
    )
    if valid_px.is_empty():
        joined = joined.with_columns(
            pl.lit(None, dtype=pl.Date).alias("_base_date"),
            pl.lit(None, dtype=pl.Float64).alias("_base_px"),
            pl.lit(None, dtype=pl.Float64).alias("_base_mkt_idx"),
        )
    else:
        joined = joined.join_asof(
            valid_px,
            left_on="_cutoff_1y",
            right_on="_base_date",
            by="issuer_id",
            strategy="forward",
            tolerance=f"{TRAILING_1Y_CALENDAR_DAYS}d",
            check_sortedness=False,
        )

    # Cross-sectional market cap rank on each trade_date (strictly same-day, zero lookahead)
    mcap_raw = pl.col("_px_raw") * pl.col("_shares")
    joined = joined.with_columns(
        pl.when(
            pl.col("_px_raw").is_not_null()
            & pl.col("_shares").is_not_null()
            & mcap_raw.is_finite()
            & (mcap_raw > 0.0)
        )
        .then(mcap_raw)
        .otherwise(None)
        .alias("_mcap")
    ).with_columns(
        pl.col("_mcap").count().over("trade_date").alias("_n_mcap"),
        pl.col("_mcap").rank(method="average").over("trade_date").alias("_rank_mcap"),
    )

    span_days = (pl.col("trade_date") - pl.col("_base_date")).dt.total_days()
    raw_excess_12m = (pl.col("_px_adj") / pl.col("_base_px") - 1.0) - (
        pl.col("_mkt_idx") / pl.col("_base_mkt_idx") - 1.0
    )
    excess_12m_ok = (
        pl.col("_px_adj").is_not_null()
        & pl.col("_base_date").is_not_null()
        & (pl.col("_base_date") <= pl.col("trade_date"))
        & (span_days >= MIN_EXCESS_RETURN_SPAN_DAYS)
        & (pl.col("_cnt_px_365") >= MIN_IDIO_VOL_SESSIONS)
        & pl.col("_base_px").is_not_null()
        & (pl.col("_base_px") > 0.0)
        & pl.col("_mkt_idx").is_not_null()
        & pl.col("_mkt_idx").is_finite()
        & (pl.col("_mkt_idx") > 0.0)
        & pl.col("_base_mkt_idx").is_not_null()
        & pl.col("_base_mkt_idx").is_finite()
        & (pl.col("_base_mkt_idx") > 0.0)
        & raw_excess_12m.is_finite()
    )

    raw_std = (
        pl.when(pl.col("_cnt_e_365") < MIN_IDIO_VOL_SESSIONS)
        .then(None)
        .when(pl.col("_cnt_e_365") <= MAX_TRAILING_SESSIONS)
        .then(pl.col("_std_365"))
        .otherwise(pl.col("_std_252"))
    )
    scaled_std = _SQRT_252 * raw_std

    raw_dd = (pl.col("_max_52w") - pl.col("_px_adj")) / pl.col("_max_52w")

    return joined.select(
        pl.col("issuer_id").cast(pl.String),
        pl.col("ticker").cast(pl.String),
        pl.col("trade_date").cast(pl.Date),
        pl.when(excess_12m_ok)
        .then(raw_excess_12m)
        .otherwise(None)
        .cast(pl.Float64)
        .alias("excess_return_12m"),
        pl.when(
            raw_std.is_not_null()
            & raw_std.is_finite()
            & (raw_std >= 0.0)
            & scaled_std.is_finite()
        )
        .then(scaled_std)
        .otherwise(None)
        .cast(pl.Float64)
        .alias("idiosyncratic_volatility_1y"),
        pl.when(
            pl.col("_px_adj").is_not_null()
            & pl.col("_max_52w").is_not_null()
            & (pl.col("_max_52w") > 0.0)
            & raw_dd.is_finite()
        )
        .then(raw_dd.clip(0.0, 1.0))
        .otherwise(None)
        .cast(pl.Float64)
        .alias("drawdown_from_52w_high"),
        pl.when(pl.col("_n_vol_6m") > 0)
        .then(
            (
                pl.col("_n_zero_6m").cast(pl.Float64)
                / pl.col("_n_vol_6m").cast(pl.Float64)
            ).clip(0.0, 1.0)
        )
        .otherwise(None)
        .cast(pl.Float64)
        .alias("zero_volume_day_ratio_6m"),
        pl.when(pl.col("_mcap").is_null())
        .then(None)
        .when(pl.col("_n_mcap") == 1)
        .then(pl.lit(50.0, dtype=pl.Float64))
        .when(pl.col("_n_mcap") >= 2)
        .then(
            (100.0 * (pl.col("_rank_mcap") - 1.0) / (pl.col("_n_mcap") - 1.0)).clip(
                0.0, 100.0
            )
        )
        .otherwise(None)
        .cast(pl.Float64)
        .alias("relative_market_cap_pct"),
    ).sort(["issuer_id", "trade_date"])


def compute_pit_market_signals_series(
    market_prices: pl.DataFrame,
    *,
    as_of: date | None = None,
) -> pl.DataFrame:
    """Compute strictly PIT-causal daily Shumway/Campbell market & VN liquidity signals.

    Filters ``trade_date <= as_of`` when provided, sorts deterministically on
    ``(issuer_id, trade_date)``, builds a self-contained causal daily market median index,
    and emits 5 ``Float64`` features (never ``NaN`` or ``±inf``).
    """
    prices = validate_market_prices(market_prices)
    if as_of is not None:
        prices = prices.filter(pl.col("trade_date") <= as_of)
    if prices.is_empty():
        return pl.DataFrame(schema=MARKET_SIGNALS_SERIES_SCHEMA)

    # validate_market_prices already enforces unique (issuer_id, trade_date) keys.
    sorted_prices = prices.sort(["issuer_id", "trade_date"], maintain_order=True)
    enriched = _compute_daily_returns_and_market_index(sorted_prices)
    return _attach_rolling_and_cross_sectional_signals(enriched)


def attach_pit_market_signals(
    periods: pl.DataFrame,
    market_prices: pl.DataFrame,
    *,
    as_of: date | None = None,
    available_date_col: str = "_period_available_at",
    staleness_tolerance: str = DEFAULT_STALENESS_TOLERANCE,
) -> pl.DataFrame:
    """Backward-align PIT daily market & liquidity signals onto periods (``trade_date <= a_t``).

    Never mutates ``available_date_col``, never looks forward onto ``a_t + 1``, preserves
    exact input row count and order, and is idempotent when re-invoked.
    """
    if "distress_target" in periods.columns:
        raise ContractViolationError(
            "attach_pit_market_signals must precede build_distress_targets."
        )
    if "issuer_id" not in periods.columns or available_date_col not in periods.columns:
        raise ContractViolationError(
            f"Periods table must contain 'issuer_id' and {available_date_col!r} for PIT market signals."
        )

    base = periods.drop(*(c for c in MARKET_SIGNAL_FEATURES if c in periods.columns))
    if base.is_empty() or market_prices.is_empty():
        return _with_null_market_signal_cols(base)

    indexed = base.with_row_index("__mkt_sig_row_idx")
    valid_ev = indexed.filter(pl.col(available_date_col).is_not_null()).select(
        "__mkt_sig_row_idx",
        pl.col("issuer_id").cast(pl.String),
        pl.col(available_date_col).cast(pl.Date).alias("__mkt_sig_avail_dt"),
    )
    if valid_ev.is_empty():
        return _with_null_market_signal_cols(base)

    signals_daily = compute_pit_market_signals_series(market_prices, as_of=as_of)
    if signals_daily.is_empty():
        return _with_null_market_signal_cols(base)

    aligned = (
        valid_ev.sort(["issuer_id", "__mkt_sig_avail_dt"])
        .join_asof(
            signals_daily.select("issuer_id", "trade_date", *MARKET_SIGNAL_FEATURES),
            left_on="__mkt_sig_avail_dt",
            right_on="trade_date",
            by="issuer_id",
            strategy="backward",
            tolerance=staleness_tolerance,
            check_sortedness=False,
        )
        .select("__mkt_sig_row_idx", *MARKET_SIGNAL_FEATURES)
    )
    return (
        indexed.join(aligned, on="__mkt_sig_row_idx", how="left", validate="1:1")
        .sort("__mkt_sig_row_idx")
        .drop("__mkt_sig_row_idx")
    )


def compute_market_signals_coverage_by_exchange(
    periods_with_signals: pl.DataFrame,
    issuers: pl.DataFrame,
) -> dict[str, Any]:
    """Compute per-exchange (HOSE / HNX / UPCOM / ALL) row counts and non-null signal coverage rates."""
    if "issuer_id" not in periods_with_signals.columns:
        raise ContractViolationError(
            "periods_with_signals must contain 'issuer_id' for exchange coverage reporting."
        )
    if not {"issuer_id", "exchange"} <= set(issuers.columns):
        raise ContractViolationError(
            "issuers table must contain 'issuer_id' and 'exchange' for exchange coverage reporting."
        )

    exchange_col = "__mkt_sig_exchange_norm"
    issuer_ex = issuers.select(
        pl.col("issuer_id").cast(pl.String),
        pl.col("exchange")
        .cast(pl.String)
        .str.strip_chars()
        .str.to_uppercase()
        .alias(exchange_col),
    ).unique(subset=["issuer_id"], keep="last", maintain_order=True)
    left = (
        periods_with_signals.drop(exchange_col)
        if exchange_col in periods_with_signals.columns
        else periods_with_signals
    )
    joined = left.with_columns(pl.col("issuer_id").cast(pl.String)).join(
        issuer_ex, on="issuer_id", how="left"
    )

    def _summarize(sub: pl.DataFrame) -> dict[str, Any]:
        n_rows = int(sub.height)
        n_issuers = int(sub["issuer_id"].drop_nulls().n_unique()) if n_rows > 0 else 0
        coverage: dict[str, float] = {}
        for feat in MARKET_SIGNAL_FEATURES:
            if n_rows == 0 or feat not in sub.columns:
                coverage[feat] = 0.0
            else:
                col_f = pl.col(feat).cast(pl.Float64)
                valid_cnt = int(
                    sub.select((col_f.is_not_null() & col_f.is_finite()).sum()).item()
                    or 0
                )
                coverage[feat] = float(valid_cnt / n_rows)
        return {
            "rows": n_rows,
            "issuers": n_issuers,
            "coverage": coverage,
        }

    result: dict[str, Any] = {}
    for ex in _EXCHANGE_ORDER:
        result[ex] = _summarize(joined.filter(pl.col(exchange_col) == ex))
    result["ALL"] = _summarize(joined)
    return result


__all__ = [
    "DEFAULT_STALENESS_TOLERANCE",
    "MARKET_RETURN_CLIP_ABS",
    "MARKET_SIGNALS_SERIES_SCHEMA",
    "MARKET_SIGNAL_FEATURES",
    "MAX_RETURN_GAP_DAYS",
    "MAX_TRAILING_SESSIONS",
    "MIN_EXCESS_RETURN_SPAN_DAYS",
    "MIN_IDIO_VOL_SESSIONS",
    "TRAILING_1Y_CALENDAR_DAYS",
    "TRAILING_6M_CALENDAR_DAYS",
    "attach_pit_market_signals",
    "compute_market_signals_coverage_by_exchange",
    "compute_pit_market_signals_series",
]
