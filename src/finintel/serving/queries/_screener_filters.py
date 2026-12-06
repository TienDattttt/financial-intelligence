"""Extended V3 multi-criteria screener filters, sort fields, and PIT valuation join helpers.

Verified Sources:
- spec/v3/SPEC-v3-valuation-mart-and-screener.md (§5.1, §5.2)
- Polars Expressions & Null-Safe Filtering:
  https://docs.pola.rs/api/python/stable/reference/expressions/index.html
- Circular 96/2020/TT-BTC (PIT valuation alignment via pit_valuation_mart)
"""

from __future__ import annotations

import math
import threading
from dataclasses import dataclass, replace
from datetime import date
from pathlib import Path
from typing import Any, cast

import duckdb
import polars as pl

from finintel.analytics.market_valuation import compute_pit_valuation_series
from finintel.storage.repository import ParquetRepository
from finintel.storage.schemas import (
    ML_SCORES_SCHEMA,
    PIT_VALUATION_MART_TABLE,
    RATIOS_TABLE,
)

_PIT_FALLBACK_LOCK = threading.Lock()
_PIT_FALLBACK_CACHE: dict[tuple[object, ...], pl.DataFrame] = {}
_MAX_PIT_FALLBACK_CACHE = 16

ML_SCREENER_DESIRED: tuple[str, ...] = (
    "issuer_id",
    "filing_id",
    "altman_z_double_prime",
    "altman_em_score",
    "altman_zone",
    "piotroski_f_score",
    "beneish_m8_score",
    "beneish_flag",
    "cluster_id",
    "cluster_archetype_name",
    "anomaly_flag",
    "distress_risk_score",
    "calibrated_distress_prob",
    "active_regulatory_distress",
    "risk_tier",
    "risk_market_percentile",
    "market_base_rate",
    "relative_risk_lift",
    "model_role",
    "model_version",
)
ML_SCREENER_JOIN_SCHEMA = pl.Schema(
    {
        name: ML_SCORES_SCHEMA[name]
        for name in ML_SCREENER_DESIRED
        if name != "filing_id"
    }
)

SCREENER_SORT_FIELDS: tuple[str, ...] = (
    "ticker",
    "calibrated_distress_prob",
    "altman_z_double_prime",
    "piotroski_f_score",
    "beneish_m8_score",
    "red_flag_count",
    "roe_total",
    "roe_parent",
    "roa",
    "eps_ttm_estimated",
    "liabilities_to_assets",
    "debt_to_equity",
    "ebit_margin",
    "interest_coverage",
    "cfo_ttm",
    "ocf_to_total_liabilities",
    "revenue_growth_yoy",
    "pe_ttm",
    "pb_ratio",
    "market_cap_vnd",
)

SCREENER_SCHEMA = pl.Schema(
    {
        "issuer_id": pl.String,
        "ticker": pl.String,
        "company_name_vn": pl.String,
        "exchange": pl.String,
        "accounting_regime": pl.String,
        "icb_code_level2": pl.String,
        "icb_name_level2": pl.String,
        "icb_code_level3": pl.String,
        "icb_name_level3": pl.String,
        "statement_scope": pl.String,
        "period_type": pl.String,
        "period_end_date": pl.Date,
        "taxonomy_version": pl.String,
        "roe_total": pl.Float64,
        "roe_total_flag": pl.String,
        "roe_parent": pl.Float64,
        "roa": pl.Float64,
        "eps_ttm_estimated": pl.Float64,
        "ebit_margin": pl.Float64,
        "liabilities_to_assets": pl.Float64,
        "debt_to_equity": pl.Float64,
        "interest_coverage": pl.Float64,
        "cfo_ttm": pl.Float64,
        "fcf_ttm": pl.Float64,
        "ocf_to_total_liabilities": pl.Float64,
        "revenue_growth_yoy": pl.Float64,
        "accruals_to_assets": pl.Float64,
        "core_operating_margin": pl.Float64,
        "non_core_distortion_to_assets": pl.Float64,
        "core_to_ebt_ratio": pl.Float64,
        "market_cap_vnd": pl.Float64,
        "pe_ttm": pl.Float64,
        "pb_ratio": pl.Float64,
        "pe_flag": pl.String,
        "pb_flag": pl.String,
        "red_flag_count": pl.Int64,
        "critical_red_flag_count": pl.Int64,
        "altman_z_double_prime": pl.Float64,
        "altman_em_score": pl.Float64,
        "altman_zone": pl.String,
        "piotroski_f_score": pl.Int8,
        "beneish_m8_score": pl.Float64,
        "beneish_flag": pl.String,
        "cluster_id": pl.Int32,
        "cluster_archetype_name": pl.String,
        "anomaly_flag": pl.String,
        "distress_risk_score": pl.Float64,
        "calibrated_distress_prob": pl.Float64,
        "active_regulatory_distress": pl.Boolean,
        "risk_tier": pl.String,
        "risk_market_percentile": pl.Float64,
        "market_base_rate": pl.Float64,
        "relative_risk_lift": pl.Float64,
        "model_role": pl.String,
        "model_version": pl.String,
    }
)

PIT_VALUATION_JOIN_COLS: tuple[str, ...] = (
    "issuer_id",
    "market_cap_vnd",
    "pe_ttm",
    "pb_ratio",
    "pe_flag",
    "pb_flag",
)

PIT_VALUATION_EMPTY_SCHEMA = pl.Schema(
    {
        "issuer_id": pl.String,
        "market_cap_vnd": pl.Float64,
        "pe_ttm": pl.Float64,
        "pb_ratio": pl.Float64,
        "pe_flag": pl.String,
        "pb_flag": pl.String,
    }
)

_RANGE_COLUMN_MAP: tuple[tuple[str, str, str, float], ...] = (
    ("roe_parent", "min_roe_parent", "max_roe_parent", 1.0),
    ("roa", "min_roa", "max_roa", 1.0),
    (
        "eps_ttm_estimated",
        "min_eps_ttm_estimated",
        "max_eps_ttm_estimated",
        1.0,
    ),
    (
        "liabilities_to_assets",
        "min_liabilities_to_assets",
        "max_liabilities_to_assets",
        1.0,
    ),
    ("debt_to_equity", "min_debt_to_equity", "max_debt_to_equity", 1.0),
    ("cfo_ttm", "min_cfo_ttm", "max_cfo_ttm", 1.0),
    (
        "ocf_to_total_liabilities",
        "min_ocf_to_total_liabilities",
        "max_ocf_to_total_liabilities",
        1.0,
    ),
    (
        "revenue_growth_yoy",
        "min_revenue_growth_yoy",
        "max_revenue_growth_yoy",
        1.0,
    ),
    ("pe_ttm", "min_pe_ttm", "max_pe_ttm", 1.0),
    ("pb_ratio", "min_pb_ratio", "max_pb_ratio", 1.0),
    (
        "market_cap_vnd",
        "min_market_cap_bn_vnd",
        "max_market_cap_bn_vnd",
        1_000_000_000.0,
    ),
)


@dataclass(frozen=True, slots=True)
class ScreenerExtraFilters:
    """Typed container for V3 multi-criteria financial, valuation, cluster, and outlier filters."""

    cluster_id: int | None = None
    anomaly_flag: bool | None = None
    as_of: date | None = None
    min_roe_parent: float | None = None
    max_roe_parent: float | None = None
    min_roa: float | None = None
    max_roa: float | None = None
    min_eps_ttm_estimated: float | None = None
    max_eps_ttm_estimated: float | None = None
    min_liabilities_to_assets: float | None = None
    max_liabilities_to_assets: float | None = None
    min_debt_to_equity: float | None = None
    max_debt_to_equity: float | None = None
    min_cfo_ttm: float | None = None
    max_cfo_ttm: float | None = None
    min_ocf_to_total_liabilities: float | None = None
    max_ocf_to_total_liabilities: float | None = None
    min_revenue_growth_yoy: float | None = None
    max_revenue_growth_yoy: float | None = None
    min_pe_ttm: float | None = None
    max_pe_ttm: float | None = None
    min_pb_ratio: float | None = None
    max_pb_ratio: float | None = None
    min_market_cap_bn_vnd: float | None = None
    max_market_cap_bn_vnd: float | None = None

    def cache_tuple(self) -> tuple[object, ...]:
        return (
            self.cluster_id,
            self.anomaly_flag,
            self.as_of,
            *(getattr(self, min_attr) for _, min_attr, _, _ in _RANGE_COLUMN_MAP),
            *(getattr(self, max_attr) for _, _, max_attr, _ in _RANGE_COLUMN_MAP),
        )

    def to_cache_dict(self) -> dict[str, object]:
        out: dict[str, object] = {}
        if self.as_of is not None:
            out["as_of"] = self.as_of.isoformat()
        if self.cluster_id is not None:
            out["cluster_id"] = self.cluster_id
        if self.anomaly_flag is not None:
            out["anomaly_flag"] = self.anomaly_flag
        for _, min_attr, max_attr, _ in _RANGE_COLUMN_MAP:
            min_v = getattr(self, min_attr)
            max_v = getattr(self, max_attr)
            if min_v is not None:
                out[min_attr] = float(min_v)
            if max_v is not None:
                out[max_attr] = float(max_v)
        return out


def extract_extended_filters(
    extra_filters: ScreenerExtraFilters | None,
    kwargs: dict[str, object],
) -> ScreenerExtraFilters:
    """Merge explicit ``ScreenerExtraFilters`` with optional keyword args cleanly."""
    base = extra_filters if extra_filters is not None else ScreenerExtraFilters()
    if not kwargs:
        return base
    allowed = set(ScreenerExtraFilters.__dataclass_fields__)
    unknown = sorted(set(kwargs) - allowed)
    if unknown:
        raise TypeError(f"Unexpected screener filter argument(s): {', '.join(unknown)}")
    return replace(base, **cast(dict[str, Any], kwargs))


def validate_extended_filters(ext: ScreenerExtraFilters) -> None:
    """Validate cluster_id, anomaly_flag, and all numeric range bounds."""
    if ext.as_of is not None and not isinstance(ext.as_of, date):
        raise ValueError("as_of must be a date.")
    if ext.cluster_id is not None and (
        isinstance(ext.cluster_id, bool)
        or not isinstance(ext.cluster_id, int)
        or ext.cluster_id < 0
    ):
        raise ValueError("cluster_id must be a non-negative integer.")
    if ext.anomaly_flag is not None and not isinstance(ext.anomaly_flag, bool):
        raise ValueError("anomaly_flag must be a boolean.")
    for _, min_attr, max_attr, _ in _RANGE_COLUMN_MAP:
        for attr in (min_attr, max_attr):
            val = getattr(ext, attr)
            if val is not None and (
                isinstance(val, bool)
                or not isinstance(val, (int, float))
                or not math.isfinite(float(val))
            ):
                raise ValueError(f"{attr} must be a finite numeric value.")


def resolve_pit_screener_period_date(
    pinned: ParquetRepository,
    *,
    period_end_date: date | None,
    statement_scope: str,
    period_type: str,
    snap_key: tuple[object, ...] | None,
    connection: duckdb.DuckDBPyConnection | None,
    as_of: date | None = None,
) -> date | None:
    from finintel.serving.queries._helpers import (
        compute_broad_annual_coverage,
        resolve_latest_ratio_period,
    )

    if period_end_date is not None:
        return period_end_date
    if as_of is not None:
        columns = pinned.get_table_columns(RATIOS_TABLE, connection=connection)
        if columns is None or "available_at" not in columns:
            return None
        periods = pinned.read_table(
            RATIOS_TABLE,
            columns=["issuer_id", "period_end_date", "available_at"],
            filters={"statement_scope": statement_scope, "period_type": period_type},
            connection=connection,
        )
        known = periods.filter(
            (pl.col("available_at") <= as_of) & (pl.col("period_end_date") <= as_of)
        )
        if period_type == "ANNUAL":
            broad_dates, _ = compute_broad_annual_coverage(known)
            return broad_dates[0] if broad_dates else None
        latest = known["period_end_date"].max()
        return latest if isinstance(latest, date) else None
    resolved_date, _ = resolve_latest_ratio_period(
        pinned,
        statement_scope=statement_scope,
        period_type=period_type,
        snap_key=snap_key,
        connection=connection,
    )
    return resolved_date


def _find_market_prices_parquet(pinned: ParquetRepository) -> Path | None:
    """Locate Extension Port 3 ``market_prices.parquet`` relative to snapshot root."""
    from finintel.serving.queries._helpers import build_port_candidate_roots

    src = getattr(pinned, "_source", None)
    if not isinstance(src, Path):
        return None
    for root in build_port_candidate_roots(src, src):
        candidate = root / "market_prices" / "market_prices.parquet"
        if candidate.is_file():
            return candidate
    return None


def _compute_pit_valuation_fallback(
    pinned: ParquetRepository,
    *,
    statement_scope: str,
    period_type: str,
    period_end_date: date,
    connection: duckdb.DuckDBPyConnection | None,
    as_of: date | None = None,
) -> pl.DataFrame:
    """Compute latest PIT valuation per issuer via Analytics when ``pit_valuation_mart`` is absent."""
    prices_path = _find_market_prices_parquet(pinned)
    cutoff = as_of or period_end_date
    if prices_path is None:
        return pl.DataFrame(schema=PIT_VALUATION_EMPTY_SCHEMA)

    try:
        st = prices_path.stat()
        prices_stamp = (str(prices_path), st.st_mtime_ns, st.st_size)
    except OSError:
        return pl.DataFrame(schema=PIT_VALUATION_EMPTY_SCHEMA)

    snap_key = pinned._snapshot_cache_key()
    cache_key = (
        snap_key,
        statement_scope,
        period_type,
        period_end_date,
        cutoff,
        prices_stamp,
    )
    if snap_key is not None:
        with _PIT_FALLBACK_LOCK:
            cached = _PIT_FALLBACK_CACHE.get(cache_key)
            if cached is not None:
                return cached

    try:
        latest_prices = (
            pl.scan_parquet(prices_path)
            .filter(pl.col("trade_date") <= cutoff)
            .sort(["issuer_id", "trade_date"])
            .collect()
        )
    except Exception:
        return pl.DataFrame(schema=PIT_VALUATION_EMPTY_SCHEMA)

    if latest_prices.is_empty():
        return pl.DataFrame(schema=PIT_VALUATION_EMPTY_SCHEMA)

    try:
        raw_ratio_cols = pinned.get_table_columns(RATIOS_TABLE, connection=connection)
    except FileNotFoundError:
        return pl.DataFrame(schema=PIT_VALUATION_EMPTY_SCHEMA)
    if not raw_ratio_cols:
        return pl.DataFrame(schema=PIT_VALUATION_EMPTY_SCHEMA)
    ratio_cols = set(raw_ratio_cols)

    wanted = [
        c
        for c in (
            "issuer_id",
            "statement_scope",
            "period_type",
            "period_end_date",
            "parent_equity",
            "estimated_shares_outstanding",
            "shares_source",
            "eps_ttm_estimated",
            "published_at",
            "effective_available_at",
            "available_at",
            "net_income_parent_ttm",
        )
        if c in ratio_cols
    ]
    if "issuer_id" not in wanted or "period_end_date" not in wanted:
        return pl.DataFrame(schema=PIT_VALUATION_EMPTY_SCHEMA)

    periods = pinned.read_table(
        RATIOS_TABLE,
        columns=wanted,
        filters={
            "statement_scope": statement_scope,
            "period_type": period_type,
            "period_end_date": period_end_date,
        },
        connection=connection,
    )
    if periods.is_empty():
        return pl.DataFrame(schema=PIT_VALUATION_EMPTY_SCHEMA)

    if not {"available_at", "published_at", "effective_available_at"}.intersection(
        periods.columns
    ):
        return pl.DataFrame(schema=PIT_VALUATION_EMPTY_SCHEMA)
    dates = [
        pl.col(name).cast(pl.Date)
        for name in ("available_at", "effective_available_at", "published_at")
        if name in periods.columns
    ]
    periods = periods.filter(pl.coalesce(*dates) <= cutoff)
    if periods.is_empty():
        return pl.DataFrame(schema=PIT_VALUATION_EMPTY_SCHEMA)

    try:
        val_series = compute_pit_valuation_series(
            latest_prices,
            periods,
            statement_scope=statement_scope,
            period_type=period_type,
        )
    except Exception:
        return pl.DataFrame(schema=PIT_VALUATION_EMPTY_SCHEMA)

    if val_series.is_empty():
        return pl.DataFrame(schema=PIT_VALUATION_EMPTY_SCHEMA)

    avail = [c for c in PIT_VALUATION_JOIN_COLS if c in val_series.columns]
    if "issuer_id" not in avail or len(avail) <= 1:
        return pl.DataFrame(schema=PIT_VALUATION_EMPTY_SCHEMA)

    result = (
        val_series.sort(["issuer_id", "trade_date"])
        .unique(subset=["issuer_id"], keep="last")
        .select(avail)
    )
    if snap_key is not None:
        with _PIT_FALLBACK_LOCK:
            if len(_PIT_FALLBACK_CACHE) >= _MAX_PIT_FALLBACK_CACHE:
                _PIT_FALLBACK_CACHE.clear()
            _PIT_FALLBACK_CACHE[cache_key] = result
    return result


def read_pit_valuation_slice(
    pinned: ParquetRepository,
    *,
    avail_mart_cols: set[str] | None,
    statement_scope: str,
    period_type: str,
    period_end_date: date,
    issuer_ids: list[str] | None,
    connection: duckdb.DuckDBPyConnection | None,
    as_of: date | None = None,
) -> pl.DataFrame:
    """Read PIT valuation columns for one period slice, falling back to EOD prices if mart is absent."""
    if not avail_mart_cols:
        fallback = _compute_pit_valuation_fallback(
            pinned,
            statement_scope=statement_scope,
            period_type=period_type,
            period_end_date=period_end_date,
            connection=connection,
            as_of=as_of,
        )
        if issuer_ids and not fallback.is_empty():
            return fallback.filter(pl.col("issuer_id").is_in(issuer_ids))
        return fallback
    cols = [c for c in PIT_VALUATION_JOIN_COLS if c in avail_mart_cols]
    if "issuer_id" not in cols or len(cols) <= 1:
        return pl.DataFrame(schema=PIT_VALUATION_EMPTY_SCHEMA)
    flt: dict[str, object] = {
        "statement_scope": statement_scope,
        "period_type": period_type,
        "period_end_date": period_end_date,
    }
    if issuer_ids:
        flt["issuer_id"] = issuer_ids
    read_cols = (
        list(dict.fromkeys([*cols, "effective_trade_date"]))
        if "effective_trade_date" in avail_mart_cols
        else cols
    )
    mart = pinned.read_table(
        PIT_VALUATION_MART_TABLE,
        columns=read_cols,
        filters=flt,
        connection=connection,
    )
    if mart.is_empty():
        return pl.DataFrame(schema=PIT_VALUATION_EMPTY_SCHEMA)
    if "effective_trade_date" not in mart.columns:
        return pl.DataFrame(schema=PIT_VALUATION_EMPTY_SCHEMA)
    return (
        mart.filter(pl.col("effective_trade_date") <= (as_of or period_end_date))
        .select(cols)
        .unique(subset=["issuer_id"], keep="last")
    )


def apply_extended_screener_filters(
    joined: pl.DataFrame, ext: ScreenerExtraFilters
) -> pl.DataFrame:
    """Apply cluster, anomaly, financial, and PIT valuation range filters without zero-filling."""
    if ext.cluster_id is not None:
        joined = joined.filter(
            pl.col("cluster_id").is_not_null()
            & (pl.col("cluster_id") == ext.cluster_id)
        )
    if ext.anomaly_flag is True:
        joined = joined.filter(
            pl.col("anomaly_flag").is_not_null()
            & (pl.col("anomaly_flag").cast(pl.String).str.strip_chars() != "")
        )
    elif ext.anomaly_flag is False:
        joined = joined.filter(
            pl.col("anomaly_flag").is_null()
            | (pl.col("anomaly_flag").cast(pl.String).str.strip_chars() == "")
        )

    for col_name, min_attr, max_attr, scale in _RANGE_COLUMN_MAP:
        min_v = getattr(ext, min_attr)
        max_v = getattr(ext, max_attr)
        if min_v is None and max_v is None:
            continue
        if col_name not in joined.columns:
            return joined.head(0)
        col_expr = pl.col(col_name).cast(pl.Float64)
        cond = col_expr.is_not_null() & col_expr.is_finite()
        if min_v is not None:
            cond = cond & (col_expr >= float(min_v) * scale)
        if max_v is not None:
            cond = cond & (col_expr <= float(max_v) * scale)
        joined = joined.filter(cond)
    return joined
