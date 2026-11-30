"""Headless read-only DuckDB query submodule (IMF WP/15/216 stress test inputs, metadata, and EOD market overlay) for Layer 5 serving.

Verified Sources:
- DuckDB Python API & Multithreading (``duckdb==1.4.2``, non-owning ``conn.cursor()``):
  https://duckdb.org/docs/stable/guides/python/multiple_threads
- DuckLake Official Documentation (time travel ``AT (VERSION => ...)``):
  https://ducklake.select/docs/stable/
- Rouen, E., So, E. C., & Wang, C. C. Y. (2021). "Core Earnings: New Data and Evidence."
  Journal of Financial Economics, Vol. 142, Issue 3, pp. 1068-1091.
- Chow, J. T. S. (2015). "Stress Testing Corporate Balance Sheets in Emerging Markets."
  IMF Working Paper WP/15/216.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from pathlib import Path
from typing import Any

import duckdb
import polars as pl

from finintel.analytics.intermediates import prepare_periods
from finintel.analytics.market_valuation import (
    build_price_risk_overlay,
    compute_pit_valuation_series,
)
from finintel.analytics.stress_fx import (
    attach_fx_debt_exposure_pit,
    load_fx_debt_exposure_from_roots,
)
from finintel.analytics.stress_test import REQUIRED_STRESS_COLUMNS
from finintel.exceptions import ContractViolationError
from finintel.ports.bonds import CORPORATE_BOND_SIGNALS_TABLE
from finintel.serving.queries._cache import (
    _MAX_QUERY_CACHE_SIZE,
    _QUERY_CACHE_LOCK,
    _STRESS_INPUTS_CACHE,
    PERIOD_TYPES,
    STATEMENT_SCOPES,
    SectorOptionDict,
    _available_table_columns,
    _evict_stale_l1b_caches_locked,
    _QueryServiceBase,
    _resolve_issuer_row,
    _select_existing_columns,
)
from finintel.serving.queries._guards import normalize_company_display_name_expr
from finintel.serving.queries._helpers import (
    build_port_candidate_roots,
    filter_broad_coverage_annual_dates,
    load_port_parquet_for_issuer,
    opt_finite_float,
    read_overlay_dtd_facts,
    read_overlay_ml_scores,
    resolve_latest_ratio_period,
)
from finintel.serving.queries import _overlay_cache as _oc
from finintel.storage.repository import ParquetRepository
from finintel.storage.schemas import (
    FILINGS_MANIFEST_TABLE,
    FINANCIAL_RATIOS_SCHEMA,
    RATIOS_TABLE,
)


class StressAndOverlayQueryMixin(_QueryServiceBase):
    """Stress-test snapshot inputs, metadata options, and PIT market price overlay."""

    def get_stress_test_snapshot_inputs(
        self,
        statement_scope: str = "CONSOLIDATED",
        period_type: str = "QUARTER",
        period_end_date: date | None = None,
        *,
        tickers: Sequence[str] | None = None,
        connection: duckdb.DuckDBPyConnection | None = None,
    ) -> pl.DataFrame:
        """Read exact required stress-test inputs and ICB Level 2 sector metadata for one period slice."""
        if statement_scope not in STATEMENT_SCOPES:
            raise ValueError(f"Unsupported statement_scope: {statement_scope!r}")
        if period_type not in PERIOD_TYPES:
            raise ValueError(f"Unsupported period_type: {period_type!r}")
        target_tickers: tuple[str, ...] | None = (
            tuple(
                dict.fromkeys(
                    t.strip().upper()
                    for t in tickers
                    if isinstance(t, str) and t.strip()
                )
            )
            if tickers is not None
            else None
        )

        def _filter_tickers(frame: pl.DataFrame) -> pl.DataFrame:
            if target_tickers is None:
                return frame
            if not target_tickers or frame.is_empty():
                return frame.clear()
            return frame.filter(pl.col("ticker").is_in(list(target_tickers)))

        with self.repository.snapshot_session(connection=connection) as pinned:
            avail_ratio_cols = _available_table_columns(
                pinned, RATIOS_TABLE, connection=connection
            )
            if avail_ratio_cols is None:
                raise ContractViolationError(
                    "Active snapshot is missing financial_ratios table."
                )
            missing_stress_cols = [
                col for col in REQUIRED_STRESS_COLUMNS if col not in avail_ratio_cols
            ]
            if missing_stress_cols:
                raise ContractViolationError(
                    "Active snapshot is missing required stress-test intermediate columns: "
                    + ", ".join(missing_stress_cols)
                    + "."
                )

            snap_key = pinned._snapshot_cache_key()
            resolved_date = period_end_date
            if resolved_date is None:
                resolved_date, has_rows = resolve_latest_ratio_period(
                    pinned,
                    statement_scope=statement_scope,
                    period_type=period_type,
                    snap_key=snap_key,
                    connection=connection,
                )
                if not has_rows:
                    return pl.DataFrame(
                        schema={
                            "issuer_id": pl.String,
                            "ticker": pl.String,
                            **{
                                col: FINANCIAL_RATIOS_SCHEMA[col]
                                for col in REQUIRED_STRESS_COLUMNS
                            },
                            "company_name_vn": pl.String,
                            "icb_code_level2": pl.String,
                            "icb_name_level2": pl.String,
                            "net_fx_debt_vnd": pl.Float64,
                        }
                    )
                if resolved_date is None:
                    raise ContractViolationError(
                        "Unable to resolve latest period_end_date for stress-test inputs."
                    )

            candidate_roots = build_port_candidate_roots(
                self.repository._source, pinned._source
            )
            fx_stamp = tuple(
                (p.stat().st_mtime_ns, p.stat().st_size)
                for r in candidate_roots
                if (p := r / "bonds" / "fx_debt_exposure.parquet").is_file()
            )
            stress_cache_key = (
                (*snap_key, statement_scope, period_type, resolved_date, fx_stamp)
                if snap_key is not None
                else None
            )
            if stress_cache_key is not None:
                with _QUERY_CACHE_LOCK:
                    _evict_stale_l1b_caches_locked(snap_key)
                    cached_inputs = _STRESS_INPUTS_CACHE.get(stress_cache_key)
                    if cached_inputs is not None:
                        _STRESS_INPUTS_CACHE.move_to_end(stress_cache_key)
                        return _filter_tickers(cached_inputs.clone())

            stress_ratio_cols = list(
                dict.fromkeys(("issuer_id", "ticker", *REQUIRED_STRESS_COLUMNS))
            )
            if "floating_debt_ratio" in avail_ratio_cols:
                stress_ratio_cols.append("floating_debt_ratio")
            ratios = pinned.read_table(
                RATIOS_TABLE,
                columns=stress_ratio_cols,
                filters={
                    "statement_scope": statement_scope,
                    "period_type": period_type,
                    "period_end_date": resolved_date,
                },
                connection=connection,
            )
            if ratios.is_empty():
                return _filter_tickers(
                    ratios.with_columns(
                        pl.lit(None, dtype=pl.String).alias("company_name_vn"),
                        pl.lit(None, dtype=pl.String).alias("icb_code_level2"),
                        pl.lit(None, dtype=pl.String).alias("icb_name_level2"),
                        pl.lit(None, dtype=pl.Float64).alias("net_fx_debt_vnd"),
                    )
                )

            issuers = pinned.read_table(
                "issuers.parquet",
                columns=[
                    "issuer_id",
                    "company_name_vn",
                    "icb_code_level2",
                    "icb_name_level2",
                ],
                filters={"issuer_id": ratios["issuer_id"].unique().to_list()},
                connection=connection,
            )
            fx_df = load_fx_debt_exposure_from_roots(
                candidate_roots,
                issuer_ids=ratios["issuer_id"].unique().to_list(),
            )
            result = (
                ratios.join(issuers, on="issuer_id", how="left")
                .pipe(
                    attach_fx_debt_exposure_pit,
                    fx_df,
                    as_of=resolved_date,
                    statement_scope=statement_scope,
                    period_type=period_type,
                )
                .with_columns(normalize_company_display_name_expr())
                .sort("ticker")
            )
            if stress_cache_key is not None:
                with _QUERY_CACHE_LOCK:
                    _evict_stale_l1b_caches_locked(snap_key)
                    _STRESS_INPUTS_CACHE[stress_cache_key] = result
                    while len(_STRESS_INPUTS_CACHE) > _MAX_QUERY_CACHE_SIZE:
                        _STRESS_INPUTS_CACHE.popitem(last=False)
            return _filter_tickers(result.clone())

    def get_meta_periods_and_sectors(
        self, *, connection: duckdb.DuckDBPyConnection | None = None
    ) -> tuple[str | None, dict[str, dict[str, list[date]]], list[SectorOptionDict]]:
        """Return available reporting dates per scope/type and ICB Level 2 sector counts."""
        available_periods: dict[str, dict[str, list[date]]] = {
            scope: {ptype: [] for ptype in PERIOD_TYPES} for scope in STATEMENT_SCOPES
        }
        with self.repository.snapshot_session(connection=connection) as pinned:
            meta = pinned.get_snapshot_metadata(connection=connection)
            raw_pub = meta.get("published_at")
            published_at = str(raw_pub) if isinstance(raw_pub, str) else None

            avail_ratio = _available_table_columns(
                pinned, RATIOS_TABLE, connection=connection
            )
            if avail_ratio and {
                "statement_scope",
                "period_type",
                "period_end_date",
            }.issubset(avail_ratio):
                has_issuer_id = "issuer_id" in avail_ratio
                period_cols = (
                    ["issuer_id", "statement_scope", "period_type", "period_end_date"]
                    if has_issuer_id
                    else ["statement_scope", "period_type", "period_end_date"]
                )
                periods_df = (
                    pinned.read_table(
                        RATIOS_TABLE,
                        columns=period_cols,
                        connection=connection,
                    )
                    .drop_nulls(["statement_scope", "period_type", "period_end_date"])
                    .filter(
                        pl.col("statement_scope").is_in(STATEMENT_SCOPES)
                        & pl.col("period_type").is_in(PERIOD_TYPES)
                    )
                )
                if not periods_df.is_empty():
                    for key_tuple, sub in periods_df.partition_by(
                        ["statement_scope", "period_type"],
                        as_dict=True,
                        maintain_order=True,
                    ).items():
                        scope = str(key_tuple[0])
                        ptype = str(key_tuple[1])
                        if (
                            scope in available_periods
                            and ptype in available_periods[scope]
                        ):
                            if ptype == "ANNUAL" and has_issuer_id:
                                counts_df = sub.group_by("period_end_date").agg(
                                    pl.col("issuer_id")
                                    .n_unique()
                                    .cast(pl.Int64)
                                    .alias("n")
                                )
                                pairs = [
                                    (pdate, int(cnt))
                                    for pdate, cnt in zip(
                                        counts_df.get_column(
                                            "period_end_date"
                                        ).to_list(),
                                        counts_df.get_column("n").to_list(),
                                        strict=True,
                                    )
                                    if isinstance(pdate, date)
                                ]
                                available_periods[scope][ptype] = (
                                    filter_broad_coverage_annual_dates(pairs)
                                )
                            else:
                                unique_dates = (
                                    sub.get_column("period_end_date")
                                    .unique()
                                    .sort(descending=True)
                                    .to_list()
                                )
                                available_periods[scope][ptype] = [
                                    pdate
                                    for pdate in unique_dates
                                    if isinstance(pdate, date)
                                ]

            avail_iss = _available_table_columns(
                pinned, "issuers.parquet", connection=connection
            )
            sectors: list[SectorOptionDict] = []
            if avail_iss and {"icb_code_level2", "icb_name_level2"}.issubset(avail_iss):
                iss_df = pinned.read_table(
                    "issuers.parquet",
                    columns=["icb_code_level2", "icb_name_level2"],
                    connection=connection,
                ).filter(pl.col("icb_code_level2").is_not_null())
                if not iss_df.is_empty():
                    grouped = (
                        iss_df.group_by("icb_code_level2")
                        .agg(
                            pl.col("icb_name_level2")
                            .drop_nulls()
                            .first()
                            .alias("icb_name_level2"),
                            pl.len().cast(pl.Int64).alias("issuer_count"),
                        )
                        .with_columns(
                            pl.col("icb_code_level2").cast(pl.String),
                            pl.when(
                                pl.col("icb_name_level2").is_not_null()
                                & (pl.col("icb_name_level2").cast(pl.String) != "")
                            )
                            .then(pl.col("icb_name_level2").cast(pl.String))
                            .otherwise(pl.col("icb_code_level2").cast(pl.String))
                            .alias("icb_name_level2"),
                        )
                        .sort(["icb_name_level2", "icb_code_level2"])
                    )
                    sectors = [
                        {
                            "icb_code_level2": str(code),
                            "icb_name_level2": str(name),
                            "issuer_count": int(cnt),
                        }
                        for code, name, cnt in zip(
                            grouped.get_column("icb_code_level2").to_list(),
                            grouped.get_column("icb_name_level2").to_list(),
                            grouped.get_column("issuer_count").to_list(),
                            strict=True,
                        )
                    ]
        return published_at, available_periods, sectors

    @staticmethod
    def _build_overlay_financial_periods(
        pinned: ParquetRepository,
        *,
        issuer_id: str,
        ticker: str,
        accounting_regime: str,
        statement_scope: str,
        prices: pl.DataFrame,
        as_of: date | None,
        connection: duckdb.DuckDBPyConnection | None,
    ) -> pl.DataFrame | None:
        avail_ratio_cols = _available_table_columns(
            pinned, RATIOS_TABLE, connection=connection
        )
        ratios = pl.DataFrame()
        if avail_ratio_cols:
            ratio_cols = _select_existing_columns(
                (
                    "issuer_id",
                    "statement_scope",
                    "period_type",
                    "period_end_date",
                    "fiscal_year",
                    "fiscal_quarter",
                    "filing_id",
                    "parent_equity",
                    "estimated_shares_outstanding",
                    "shares_source",
                ),
                avail_ratio_cols,
            )
            ratios = pinned.read_table(
                RATIOS_TABLE,
                columns=ratio_cols,
                filters={
                    "issuer_id": issuer_id,
                    "statement_scope": statement_scope,
                    "period_type": "QUARTER",
                },
                connection=connection,
            )
            if not ratios.is_empty():
                sort_ratio = [
                    col
                    for col in ("period_end_date", "filing_id")
                    if col in ratios.columns
                ]
                ratios = ratios.sort(sort_ratio).unique(
                    subset=["issuer_id", "period_end_date"], keep="last"
                )

        facts_table = "latest_facts.parquet"
        avail_fact_cols = _available_table_columns(
            pinned, facts_table, connection=connection
        )
        if not avail_fact_cols:
            facts_table = "financial_facts.parquet"
            avail_fact_cols = _available_table_columns(
                pinned, facts_table, connection=connection
            )

        facts = pl.DataFrame()
        if avail_fact_cols:
            fact_desired = (
                "issuer_id statement_scope period_type fiscal_year_start_date "
                "period_start_date period_end_date fiscal_year fiscal_quarter metric_id "
                "taxonomy_version revision_no revision_reason filing_id published_at "
                "published_at_basis effective_available_at derivation_method audit_status "
                "audit_opinion value ttm_value comparable_across_taxonomy is_filed_late "
                "source_provider source_filing_ids"
            ).split()
            fact_cols = _select_existing_columns(fact_desired, avail_fact_cols)
            facts = pinned.read_table(
                facts_table,
                columns=fact_cols,
                filters={
                    "issuer_id": issuer_id,
                    "statement_scope": statement_scope,
                    "period_type": "QUARTER",
                },
                connection=connection,
            )

        ni_ttm_df = pl.DataFrame()
        bs_debt_df = pl.DataFrame()
        period_dates_df = pl.DataFrame()
        pp_df: pl.DataFrame | None = None

        if not facts.is_empty() and "revision_reason" in facts.columns:
            facts = facts.filter(pl.col("revision_reason") != "RESTATED_REGIME_CHANGE")

        if not facts.is_empty():
            f_cols_set = set(facts.columns)
            d_cands = [
                pl.col(c).cast(pl.Date)
                for c in ("published_at", "effective_available_at")
                if c in f_cols_set
            ]
            pit_avail = (
                pl.when(pl.col("published_at_basis") == "EXACT_FILING")
                .then(pl.col("published_at").cast(pl.Date))
                .otherwise(pl.col("effective_available_at").cast(pl.Date))
                if {"published_at_basis", "published_at", "effective_available_at"}
                <= f_cols_set
                else (pl.coalesce(*d_cands) if d_cands else pl.lit(None, dtype=pl.Date))
            )
            prov_rk = (
                pl.col("source_provider").replace_strict(
                    {"fhsc": 5, "issuer": 4, "vietcap_iq": 3, "cafef_pdf": 2}, default=1
                )
                if "source_provider" in f_cols_set
                else pl.lit(1)
            )
            val_ok = (
                pl.col("value").is_not_null()
                & pl.col("value").cast(pl.Float64).is_finite()
                if "value" in f_cols_set
                else pl.lit(True)
            )
            facts = facts.with_columns(
                pit_avail.alias("_pit_avail"),
                val_ok.alias("_val_ok"),
                prov_rk.alias("_prov_rk"),
            )
            sort_fact = [
                c
                for c in (
                    "period_end_date",
                    "_pit_avail",
                    "_val_ok",
                    "_prov_rk",
                    "revision_no",
                    "filing_id",
                )
                if c in facts.columns
            ]
            sorted_facts = facts.sort(sort_fact) if sort_fact else facts
            pit_facts = (
                sorted_facts.filter(
                    pl.col("_pit_avail").is_not_null() & (pl.col("_pit_avail") <= as_of)
                )
                if as_of is not None and d_cands
                else sorted_facts
            )
            bs_debt_metrics = (
                "BS_TOTAL_ASSETS BS_TOTAL_LIABILITIES BS_SHORT_TERM_BORROWINGS "
                "BS_LONG_TERM_BORROWINGS BS_CONVERTIBLE_BONDS"
            ).split()
            bs_sub = pit_facts.filter(pl.col("metric_id").is_in(bs_debt_metrics))
            if not bs_sub.is_empty() and "value" in bs_sub.columns:
                bs_dedup = bs_sub.unique(
                    subset=["issuer_id", "period_end_date", "metric_id"], keep="last"
                )
                bs_debt_df = bs_dedup.group_by(["issuer_id", "period_end_date"]).agg(
                    *(
                        pl.col("value")
                        .cast(pl.Float64)
                        .filter(pl.col("metric_id") == m)
                        .last()
                        .alias(m)
                        for m in bs_debt_metrics
                    )
                )

            date_cols = [
                col
                for col in (
                    "issuer_id",
                    "period_end_date",
                    "published_at",
                    "effective_available_at",
                )
                if col in sorted_facts.columns
            ]
            if (
                "published_at" in date_cols or "effective_available_at" in date_cols
            ) and "period_end_date" in date_cols:
                period_dates_df = sorted_facts.select(date_cols).unique(
                    subset=["issuer_id", "period_end_date"], keep="last"
                )

            ni_rows = pit_facts.filter(pl.col("metric_id") == "IS_NET_INCOME_PARENT")
            if not ni_rows.is_empty():
                ni_dedup = ni_rows.unique(
                    subset=["issuer_id", "period_end_date"], keep="last"
                )
                has_direct_ttm = (
                    "ttm_value" in ni_dedup.columns
                    and ni_dedup["ttm_value"].drop_nulls().len() > 0
                )
                if has_direct_ttm:
                    ni_select = [
                        pl.col("issuer_id").cast(pl.String),
                        pl.col("period_end_date").cast(pl.Date),
                        pl.col("ttm_value")
                        .cast(pl.Float64)
                        .alias("IS_NET_INCOME_PARENT_TTM"),
                    ]
                    if "published_at" in ni_dedup.columns:
                        ni_select.append(
                            pl.col("published_at")
                            .cast(pl.Date)
                            .alias("_ni_published_at")
                        )
                    if "effective_available_at" in ni_dedup.columns:
                        ni_select.append(
                            pl.col("effective_available_at")
                            .cast(pl.Date)
                            .alias("_ni_effective_available_at")
                        )
                    ni_ttm_df = ni_dedup.select(ni_select)

            if ni_ttm_df.is_empty():
                required_pp_cols = {
                    "issuer_id",
                    "statement_scope",
                    "period_type",
                    "fiscal_year_start_date",
                    "period_start_date",
                    "period_end_date",
                    "fiscal_year",
                    "fiscal_quarter",
                    "metric_id",
                    "taxonomy_version",
                    "revision_no",
                    "revision_reason",
                    "filing_id",
                    "published_at",
                    "published_at_basis",
                    "effective_available_at",
                    "derivation_method",
                    "audit_status",
                    "audit_opinion",
                    "value",
                }
                if required_pp_cols <= set(facts.columns):
                    issuer_frame = pl.DataFrame(
                        {
                            "issuer_id": [issuer_id],
                            "ticker": [ticker],
                            "accounting_regime": [accounting_regime],
                        }
                    )
                    pp_raw = prepare_periods(
                        facts,
                        issuer_frame,
                        as_of=as_of or date(2099, 12, 31),
                        market_prices=prices,
                    ).filter(
                        (pl.col("statement_scope") == statement_scope)
                        & (pl.col("period_type") == "QUARTER")
                    )
                    if not pp_raw.is_empty():
                        pp_select = [
                            pl.col("issuer_id").cast(pl.String),
                            pl.col("period_end_date").cast(pl.Date),
                        ]
                        if "IS_NET_INCOME_PARENT" in pp_raw.columns:
                            pp_select.append(
                                pl.col("IS_NET_INCOME_PARENT")
                                .cast(pl.Float64)
                                .alias("IS_NET_INCOME_PARENT_TTM")
                            )
                        if "parent_equity" in pp_raw.columns:
                            pp_select.append(
                                pl.col("parent_equity")
                                .cast(pl.Float64)
                                .alias("_pp_parent_equity")
                            )
                        if "estimated_shares_outstanding" in pp_raw.columns:
                            pp_select.append(
                                pl.col("estimated_shares_outstanding")
                                .cast(pl.Float64)
                                .alias("_pp_estimated_shares")
                            )
                        if "shares_source" in pp_raw.columns:
                            pp_select.append(
                                pl.col("shares_source")
                                .cast(pl.String)
                                .alias("_pp_shares_source")
                            )
                        if "_period_available_at" in pp_raw.columns:
                            pp_select.append(
                                pl.col("_period_available_at").cast(pl.Date)
                            )
                        pp_df = pp_raw.select(pp_select).unique(
                            subset=["issuer_id", "period_end_date"], keep="last"
                        )

        if not ratios.is_empty():
            combined = ratios
        elif pp_df is not None and not pp_df.is_empty():
            combined = pp_df.with_columns(
                pl.lit(statement_scope).alias("statement_scope"),
                pl.lit("QUARTER").alias("period_type"),
            )
            if "_pp_parent_equity" in combined.columns:
                combined = combined.rename({"_pp_parent_equity": "parent_equity"})
            if "_pp_estimated_shares" in combined.columns:
                combined = combined.rename(
                    {"_pp_estimated_shares": "estimated_shares_outstanding"}
                )
            if "_pp_shares_source" in combined.columns:
                combined = combined.rename({"_pp_shares_source": "shares_source"})
        elif not period_dates_df.is_empty():
            combined = period_dates_df.with_columns(
                pl.lit(statement_scope).alias("statement_scope"),
                pl.lit("QUARTER").alias("period_type"),
            )
        else:
            return None

        if not period_dates_df.is_empty() and "published_at" not in combined.columns:
            combined = combined.join(
                period_dates_df, on=["issuer_id", "period_end_date"], how="left"
            )

        if not ni_ttm_df.is_empty():
            combined = combined.join(
                ni_ttm_df, on=["issuer_id", "period_end_date"], how="left"
            )
            if "_ni_published_at" in combined.columns:
                pub_expr = (
                    pl.coalesce("_ni_published_at", "published_at")
                    if "published_at" in combined.columns
                    else pl.col("_ni_published_at")
                )
                combined = combined.with_columns(pub_expr.alias("published_at")).drop(
                    "_ni_published_at"
                )
            if "_ni_effective_available_at" in combined.columns:
                eff_expr = (
                    pl.coalesce("_ni_effective_available_at", "effective_available_at")
                    if "effective_available_at" in combined.columns
                    else pl.col("_ni_effective_available_at")
                )
                combined = combined.with_columns(
                    eff_expr.alias("effective_available_at")
                ).drop("_ni_effective_available_at")
        elif pp_df is not None and not pp_df.is_empty() and not ratios.is_empty():
            combined = combined.join(
                pp_df, on=["issuer_id", "period_end_date"], how="left"
            )
            if "_pp_parent_equity" in combined.columns:
                eq_expr = (
                    pl.coalesce("parent_equity", "_pp_parent_equity")
                    if "parent_equity" in combined.columns
                    else pl.col("_pp_parent_equity")
                )
                combined = combined.with_columns(eq_expr.alias("parent_equity")).drop(
                    "_pp_parent_equity"
                )
            if "_pp_estimated_shares" in combined.columns:
                sh_expr = (
                    pl.coalesce("_pp_estimated_shares", "estimated_shares_outstanding")
                    if "estimated_shares_outstanding" in combined.columns
                    else pl.col("_pp_estimated_shares")
                )
                combined = combined.with_columns(
                    sh_expr.alias("estimated_shares_outstanding")
                ).drop("_pp_estimated_shares")
            if "_pp_shares_source" in combined.columns:
                ss_expr = (
                    pl.coalesce("shares_source", "_pp_shares_source")
                    if "shares_source" in combined.columns
                    else pl.col("_pp_shares_source")
                )
                combined = combined.with_columns(ss_expr.alias("shares_source")).drop(
                    "_pp_shares_source"
                )

        if (
            "published_at" not in combined.columns
            and "effective_available_at" not in combined.columns
            and "filing_id" in combined.columns
        ):
            avail_manifest_cols = _available_table_columns(
                pinned, FILINGS_MANIFEST_TABLE, connection=connection
            )
            if avail_manifest_cols:
                m_cols = _select_existing_columns(
                    ("filing_id", "published_at", "effective_available_at"),
                    avail_manifest_cols,
                )
                if "filing_id" in m_cols and (
                    "published_at" in m_cols or "effective_available_at" in m_cols
                ):
                    manifest_df = pinned.read_table(
                        FILINGS_MANIFEST_TABLE,
                        columns=m_cols,
                        filters={"issuer_id": issuer_id},
                        connection=connection,
                    ).unique(subset=["filing_id"], keep="last")
                    if not manifest_df.is_empty():
                        combined = combined.join(
                            manifest_df, on="filing_id", how="left"
                        )

        date_casts = [
            pl.col(col).cast(pl.Date).alias(col)
            for col in (
                "published_at",
                "effective_available_at",
                "_period_available_at",
                "period_end_date",
            )
            if col in combined.columns
        ]
        if date_casts:
            combined = combined.with_columns(date_casts)

        if not bs_debt_df.is_empty():
            missing_bs = [
                col for col in bs_debt_df.columns if col not in combined.columns
            ]
            if missing_bs:
                combined = combined.join(
                    bs_debt_df.select("issuer_id", "period_end_date", *missing_bs),
                    on=["issuer_id", "period_end_date"],
                    how="left",
                )

        has_any_disclosure_col = any(
            col in combined.columns
            for col in (
                "available_at",
                "published_at",
                "effective_available_at",
                "_period_available_at",
                "_amounts_available_at",
            )
        )
        return combined if has_any_disclosure_col else None

    def get_company_market_overlay(
        self,
        ticker: str,
        *,
        statement_scope: str = "CONSOLIDATED",
        as_of: date | None = None,
        port_data_root: Path | None = None,
        connection: duckdb.DuckDBPyConnection | None = None,
    ) -> dict[str, Any]:
        """Return PIT valuation series and Price & Risk Event Overlay for one company (UI-09b)."""
        if statement_scope not in STATEMENT_SCOPES:
            raise ValueError(f"Unsupported statement_scope: {statement_scope!r}")
        clean_ticker = ticker.strip().upper()
        if not clean_ticker:
            raise ValueError("Ticker must not be empty.")

        with self.repository.snapshot_session(connection=connection) as pinned:
            issuer_row = _resolve_issuer_row(
                pinned,
                clean_ticker,
                columns=("issuer_id", "ticker", "accounting_regime"),
                connection=connection,
            )
            issuer_id = str(issuer_row["issuer_id"])
            resolved_ticker = str(issuer_row["ticker"])
            accounting_regime = str(issuer_row["accounting_regime"])

            candidate_roots = build_port_candidate_roots(
                self.repository._source, pinned._source, port_data_root=port_data_root
            )
            overlay_key = _oc.build_overlay_cache_key(
                pinned._snapshot_cache_key(),
                issuer_id,
                statement_scope,
                as_of,
                candidate_roots,
            )
            if (cached := _oc.get_cached_overlay(overlay_key)) is not None:
                return cached

            prices = load_port_parquet_for_issuer(
                rel_parquet_path=Path("market_prices") / "market_prices.parquet",
                issuer_id=issuer_id,
                candidate_roots=candidate_roots,
            )
            if prices is None:
                prices = pl.DataFrame()
            if not prices.is_empty() and as_of is not None:
                prices = prices.filter(pl.col("trade_date") <= as_of)

            if prices.is_empty():
                return _oc.empty_overlay(issuer_id, resolved_ticker, as_of)

            reg_events = load_port_parquet_for_issuer(
                rel_parquet_path=Path("regulatory_ledger")
                / "regulatory_events.parquet",
                issuer_id=issuer_id,
                candidate_roots=candidate_roots,
            )
            if reg_events is not None and reg_events.is_empty():
                reg_events = None

            ml_scores = read_overlay_ml_scores(
                pinned,
                issuer_id=issuer_id,
                statement_scope=statement_scope,
                connection=connection,
            )
            dtd_facts = read_overlay_dtd_facts(
                pinned,
                issuer_id=issuer_id,
                statement_scope=statement_scope,
                connection=connection,
            )

            financial_periods = self._build_overlay_financial_periods(
                pinned,
                issuer_id=issuer_id,
                ticker=resolved_ticker,
                accounting_regime=accounting_regime,
                statement_scope=statement_scope,
                prices=prices,
                as_of=as_of,
                connection=connection,
            )

            valuation_series = (
                compute_pit_valuation_series(
                    prices,
                    financial_periods,
                    issuer_id=issuer_id,
                    statement_scope=statement_scope,
                )
                if financial_periods is not None and not financial_periods.is_empty()
                else None
            )

            payload = build_price_risk_overlay(
                prices,
                issuer_id=issuer_id,
                ml_scores=ml_scores,
                regulatory_events=reg_events,
                financial_periods=financial_periods,
                dtd_financial_data=dtd_facts,
                valuation_series=valuation_series,
                statement_scope=statement_scope,
                as_of=as_of,
            )
            price_series = payload["price_series"]
            latest_valuation = price_series[-1] if price_series else None
            result = {**payload, "latest_valuation": latest_valuation}
            _oc.set_cached_overlay(overlay_key, result)
            return result

    def get_company_bond_signals_context(
        self,
        ticker: str,
        *,
        statement_scope: str = "CONSOLIDATED",
        as_of: date | None = None,
        connection: duckdb.DuckDBPyConnection | None = None,
    ) -> tuple[str, str, float | None, date | None, dict[str, object] | None]:
        """Resolve issuer, latest cash position, and latest Port 4 bond signal row."""
        clean_ticker = ticker.strip().upper()
        with self.repository.snapshot_session(connection=connection) as pinned:
            issuer_row = _resolve_issuer_row(
                pinned,
                clean_ticker,
                columns=("issuer_id", "ticker"),
                connection=connection,
            )
            issuer_id = str(issuer_row["issuer_id"])
            resolved_ticker = str(issuer_row["ticker"])

            cash_vnd: float | None = None
            cash_period_end: date | None = None
            avail = _available_table_columns(
                pinned, RATIOS_TABLE, connection=connection
            )
            if avail and "total_cash_and_st_investments" in avail:
                cols = _select_existing_columns(
                    (
                        "period_type",
                        "period_end_date",
                        "filing_id",
                        "total_cash_and_st_investments",
                    ),
                    avail,
                )
                frame = pinned.read_table(
                    RATIOS_TABLE,
                    columns=cols,
                    filters={
                        "issuer_id": issuer_id,
                        "statement_scope": statement_scope,
                    },
                    connection=connection,
                )
                if as_of is not None and "period_end_date" in frame.columns:
                    frame = frame.filter(pl.col("period_end_date") <= as_of)
                if not frame.is_empty():
                    if "period_type" in frame.columns:
                        q_only = frame.filter(pl.col("period_type") == "QUARTER")
                        if not q_only.is_empty():
                            frame = q_only
                    sort_cols = [
                        c
                        for c in ("period_end_date", "filing_id")
                        if c in frame.columns
                    ]
                    latest = frame.sort(sort_cols).tail(1).row(0, named=True)
                    cash_vnd = opt_finite_float(
                        latest.get("total_cash_and_st_investments")
                    )
                    p_end = latest.get("period_end_date")
                    cash_period_end = p_end if isinstance(p_end, date) else None

            roots = build_port_candidate_roots(self.repository._source, pinned._source)
            bond_row: dict[str, object] | None = None
            for rel_path in (
                Path("bonds") / CORPORATE_BOND_SIGNALS_TABLE,
                Path(CORPORATE_BOND_SIGNALS_TABLE),
            ):
                bframe = load_port_parquet_for_issuer(
                    rel_parquet_path=rel_path,
                    issuer_id=issuer_id,
                    candidate_roots=roots,
                )
                if bframe is None or bframe.is_empty():
                    continue
                if as_of is not None and "as_of_date" in bframe.columns:
                    bframe = bframe.filter(pl.col("as_of_date") <= as_of)
                    if bframe.is_empty():
                        continue
                bond_row = bframe.sort("as_of_date").tail(1).row(0, named=True)
                break
        return issuer_id, resolved_ticker, cash_vnd, cash_period_end, bond_row
