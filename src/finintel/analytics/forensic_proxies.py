"""Point-in-time (PIT) forensic accounting proxies: Q4 audit gap & Dechow F-Score (Task T5.3).

Verified Sources:
    - Dechow, P. M., Ge, W., Larson, C. R., & Sloan, R. G. (2011). "Predicting Material
      Accounting Misstatements." Contemporary Accounting Research, 28(1), 17-82
      (Table 7 Panel A Model 1 coefficients and unconditional misstatement probability 0.0037).
    - Richardson, S. A., Sloan, R. G., Soliman, M. T., & Tuna, I. (2005). "Accrual reliability,
      earnings persistence and stock prices." Journal of Accounting and Economics, 39(3),
      437-485 (RSST total accruals balance-sheet identity).
    - Circular 96/2020/TT-BTC (Articles 10 & 14 — quarterly unaudited vs annual audited
      disclosure lags on HOSE, HNX, and UPCOM).
    - ``improve_ML_docs/plans/PLAN_05_NEW_SIGNAL_AND_COVERAGE_V2.md`` (Task T5.3 & Review Focus #3).

Strict PIT Causality Invariants:
    1. ``q4_audit_ni_downward_gap_to_assets`` ONLY reads ``ANNUAL`` net-income and asset
       facts with ``effective_available_at <= _period_available_at`` (and ``<= as_of`` when
       provided) and ``ann_end <= period_end_date``, pairing against strictly pre-audit
       quarterly filings (``effective_available_at < first_ann_avail``, excluding
       ``DERIVED_ANNUAL_MINUS_9M_AUDITED_MIX`` and post-audit ``AUDITED`` quarters).
    2. ``dechow_f_score_proxy`` resolves every current (``t``), 1-year-prior (``t-4``),
       2-year-prior (``t-8``), and trailing-4-quarter flow input strictly from revisions
       visible at ``<= _period_available_at`` (and ``<= as_of`` when provided), with zero
       lookahead from post-``a_t`` restatements or regime-change restatements.
"""

from __future__ import annotations

import math
from bisect import bisect_left
from collections.abc import Sequence
from datetime import date
from typing import Any

import polars as pl

from finintel.analytics.intermediates import ALIASES
from finintel.analytics.restatements import DERIVED_Q4_MIX
from finintel.exceptions import ContractViolationError
from finintel.normalization.periods import DEFAULT_PROVIDER_PRIORITY

FORENSIC_PROXY_FEATURES: tuple[str, ...] = (
    "q4_audit_ni_downward_gap_to_assets",
    "dechow_f_score_proxy",
)

MIN_AVG_ASSETS_VND: float = 1_000_000_000.0
MIN_CASH_SALES_DENOM_VND: float = 1_000_000_000.0
DECHOW_UNCONDITIONAL_PROB: float = 0.0037
Q4_AUDIT_GAP_STALENESS_MAX_DAYS: int = 540
CH_CS_CLIP_ABS: float = 5.0
_SIGMOID_PV_CLAMP: float = 700.0
_NI_ROUNDING_TOLERANCE_VND: float = 1.0

DECHOW_MODEL1_COEFFS: dict[str, float] = {
    "intercept": -7.893,
    "rsst_acc": 0.790,
    "ch_rec": 2.518,
    "ch_inv": 1.191,
    "soft_assets": 1.979,
    "ch_cs": 0.171,
    "ch_roa": -0.932,
    "issue": 1.029,
}

# Canonical metric IDs consumed by T5.3 forensic proxies.
_M_ASSETS = "BS_TOTAL_ASSETS"
_M_CASH = "BS_CASH_AND_EQUIVALENTS"
_M_LIAB = "BS_TOTAL_LIABILITIES"
_M_CUR_ASSETS = "BS_CURRENT_ASSETS"
_M_REC_TRADE = "BS_TRADE_RECEIVABLES_ST"
_M_REC_ST = "BS_SHORT_TERM_RECEIVABLES"
_M_INV = "BS_INVENTORIES"
_M_PPE_FIXED = "BS_FIXED_ASSETS"
_M_PPE_TANG = "BS_TANGIBLE_FIXED_ASSETS"
_M_SHARES = "BS_ORDINARY_SHARES_CAPITAL"
_M_LT_DEBT = "BS_LONG_TERM_BORROWINGS"
_M_REV = "IS_NET_REVENUE"
_M_NI = "IS_NET_INCOME"
_M_CF_EQ = "CF_EQUITY_ISSUANCE_PROCEEDS"
_M_CF_DEBT = "CF_PROCEEDS_FROM_BORROWINGS"

_STOCK_METRICS: tuple[str, ...] = (
    _M_ASSETS,
    _M_CASH,
    _M_LIAB,
    _M_CUR_ASSETS,
    _M_REC_TRADE,
    _M_REC_ST,
    _M_INV,
    _M_PPE_FIXED,
    _M_PPE_TANG,
    _M_SHARES,
    _M_LT_DEBT,
)
_FLOW_METRICS: tuple[str, ...] = (
    _M_REV,
    _M_NI,
    _M_CF_EQ,
    _M_CF_DEBT,
)
_ALL_FORENSIC_METRICS: tuple[str, ...] = (*_STOCK_METRICS, *_FLOW_METRICS)
_FORENSIC_RAW_METRICS: tuple[str, ...] = (
    *_ALL_FORENSIC_METRICS,
    *(raw for raw, canon in ALIASES.items() if canon in _ALL_FORENSIC_METRICS),
)

_REQUIRED_PERIOD_COLS: frozenset[str] = frozenset(
    {"issuer_id", "statement_scope", "period_type", "period_end_date"}
)
_REQUIRED_FACT_COLS: frozenset[str] = frozenset(
    {
        "issuer_id",
        "statement_scope",
        "period_type",
        "period_end_date",
        "metric_id",
        "value",
        "effective_available_at",
    }
)

# Single-observation slots store a direct (avail_day, value) 2-tuple (fast path for >98%
# of real rows); multi-observation slots store a chronologically sorted list of 2-tuples.
_Timeline = tuple[int, float] | list[tuple[int, float]]


def _with_null_forensic_cols(frame: pl.DataFrame) -> pl.DataFrame:
    """Attach both forensic proxy columns initialized to null Float64."""
    return frame.with_columns(
        *(pl.lit(None, dtype=pl.Float64).alias(col) for col in FORENSIC_PROXY_FEATURES)
    )


def _lookup_pit(timeline: _Timeline | None, avail_day: int) -> float | None:
    """Return latest resolved value in ``timeline`` with ``obs_avail <= avail_day``."""
    if timeline is None:
        return None
    if isinstance(timeline, tuple):
        av0, v0 = timeline
        return v0 if av0 <= avail_day else None
    for av, val in reversed(timeline):
        if av <= avail_day:
            return val
    return None


def _build_slot_timelines(
    frame: pl.DataFrame,
    key_cols: Sequence[str],
    *,
    prefer_audited: bool = False,
) -> dict[tuple[Any, ...], _Timeline]:
    """Build exact chronological PIT state timelines per ``key_cols`` slot.

    Single-observation slots (>98% on real panels) fast-path directly into ``(avail_day, val)``
    2-tuples via columnar list extraction. Multi-observation slots replay chronologically by
    ascending ``_avail_day`` while respecting provider priority (``_prov_rank`` smaller wins,
    optionally preferring ``_is_audited`` first) and within-provider revision order so
    lower-priority late providers never overwrite higher-priority facts.
    """
    if frame.is_empty():
        return {}

    key_list = list(key_cols)
    is_dup = frame.select(key_list).is_duplicated()
    singles = frame.filter(~is_dup)
    multis = frame.filter(is_dup)

    timelines: dict[tuple[Any, ...], _Timeline] = {}
    if not singles.is_empty():
        key_lists = [singles.get_column(col).to_list() for col in key_list]
        av_list = singles.get_column("_avail_day").to_list()
        val_list = singles.get_column("value").to_list()
        for key, av_day, val in zip(
            zip(*key_lists, strict=True), av_list, val_list, strict=True
        ):
            timelines[key] = (av_day, val)

    if not multis.is_empty():
        n_keys = len(key_list)
        ordered = multis.sort(
            [*key_list, "_avail_day", "_rev_no", "_filing_id"]
        ).select(
            *key_list,
            "_avail_day",
            "_prov_rank",
            "_is_audited",
            "value",
        )
        cur_key: tuple[Any, ...] | None = None
        cur_rows: list[tuple[int, int, bool, float]] = []

        def _flush(
            slot_key: tuple[Any, ...], slot_rows: list[tuple[int, int, bool, float]]
        ) -> None:
            # Map prov_rank -> (is_audited, value) updated chronologically per distinct avail_day.
            by_provider: dict[int, tuple[bool, float]] = {}
            out_entries: list[tuple[int, float]] = []
            idx = 0
            total = len(slot_rows)
            while idx < total:
                day = slot_rows[idx][0]
                while idx < total and slot_rows[idx][0] == day:
                    _, p_rank, is_aud, val = slot_rows[idx]
                    prev = by_provider.get(p_rank)
                    if prev is None or not prefer_audited or is_aud or not prev[0]:
                        by_provider[p_rank] = (is_aud, val)
                    idx += 1
                best_rank = min(
                    by_provider.keys(),
                    key=lambda rk: (
                        0 if (prefer_audited and by_provider[rk][0]) else 1,
                        rk,
                    ),
                )
                chosen_val = by_provider[best_rank][1]
                if not out_entries or out_entries[-1][1] != chosen_val:
                    out_entries.append((day, chosen_val))
            if len(out_entries) == 1:
                timelines[slot_key] = out_entries[0]
            elif out_entries:
                timelines[slot_key] = out_entries

        for row in ordered.iter_rows():
            key = row[:n_keys]
            item = (
                int(row[n_keys]),
                int(row[n_keys + 1]),
                bool(row[n_keys + 2]),
                float(row[n_keys + 3]),
            )
            if cur_key is None:
                cur_key = key
                cur_rows = [item]
            elif key == cur_key:
                cur_rows.append(item)
            else:
                _flush(cur_key, cur_rows)
                cur_key = key
                cur_rows = [item]
        if cur_key is not None:
            _flush(cur_key, cur_rows)

    return timelines


def _prepare_clean_forensic_facts(
    facts: pl.DataFrame,
    issuer_ids: list[str],
    *,
    as_of: date | None,
    statutory_delay_days: int,
) -> pl.DataFrame:
    """Validate, canonicalize, and strictly PIT-filter the 15 forensic metric facts."""
    missing = _REQUIRED_FACT_COLS - set(facts.columns)
    if missing:
        raise ContractViolationError(
            f"facts is missing required columns for forensic proxies: {sorted(missing)}"
        )

    try:
        # Early predicate pushdown: drop ~75% of unrelated metrics and non-Q/A rows
        # BEFORE evaluating any date casts or enrichment expressions.
        pre_filtered = facts.filter(
            pl.col("metric_id").cast(pl.String).is_in(_FORENSIC_RAW_METRICS)
            & pl.col("period_type")
            .cast(pl.String)
            .str.strip_chars()
            .is_in(["QUARTER", "ANNUAL"])
        )
        if pre_filtered.is_empty():
            return pl.DataFrame(
                schema={
                    "issuer_id": pl.String,
                    "statement_scope": pl.String,
                    "period_type": pl.String,
                    "metric_id": pl.String,
                    "value": pl.Float64,
                    "_avail_day": pl.Int64,
                    "_end_day": pl.Int64,
                    "_fy_start_day": pl.Int64,
                    "_fq": pl.Int32,
                    "_period_days": pl.Int32,
                    "_tax": pl.String,
                    "_prov_rank": pl.Int32,
                    "_rev_no": pl.Int64,
                    "_filing_id": pl.String,
                    "_audit_status": pl.String,
                    "_is_audited": pl.Boolean,
                    "_derivation_method": pl.String,
                }
            )

        stat_avail = (
            pl.col("effective_available_at")
            .cast(pl.Date)
            .dt.offset_by(f"{statutory_delay_days}d")
            if statutory_delay_days > 0
            else pl.col("effective_available_at").cast(pl.Date)
        )
        if (
            "published_at_basis" in pre_filtered.columns
            and "published_at" in pre_filtered.columns
        ):
            avail_expr = (
                pl.when(
                    (pl.col("published_at_basis").cast(pl.String) == "EXACT_FILING")
                    & pl.col("published_at").is_not_null()
                )
                .then(pl.col("published_at").cast(pl.Date))
                .otherwise(stat_avail)
            )
        else:
            avail_expr = stat_avail

        period_end_expr = pl.col("period_end_date").cast(pl.Date)
        if (
            "period_days" in pre_filtered.columns
            and "period_start_date" in pre_filtered.columns
        ):
            derived_days = (
                (period_end_expr - pl.col("period_start_date").cast(pl.Date)).dt.total_days()
                + 1
            ).cast(pl.Int32)
            period_days_expr = pl.coalesce(
                pl.col("period_days").cast(pl.Int32), derived_days
            )
        elif "period_days" in pre_filtered.columns:
            period_days_expr = pl.col("period_days").cast(pl.Int32)
        elif "period_start_date" in pre_filtered.columns:
            period_days_expr = (
                (period_end_expr - pl.col("period_start_date").cast(pl.Date)).dt.total_days()
                + 1
            ).cast(pl.Int32)
        else:
            period_days_expr = pl.lit(None, dtype=pl.Int32)

        if "fiscal_year_start_date" in pre_filtered.columns:
            fy_fallback = (
                pl.date(pl.col("fiscal_year").cast(pl.Int32), 1, 1)
                if "fiscal_year" in pre_filtered.columns
                else pl.date(period_end_expr.dt.year(), 1, 1)
            )
            fy_start_expr = pl.coalesce(
                pl.col("fiscal_year_start_date").cast(pl.Date), fy_fallback
            )
        elif "fiscal_year" in pre_filtered.columns:
            fy_start_expr = pl.date(pl.col("fiscal_year").cast(pl.Int32), 1, 1)
        else:
            fy_start_expr = pl.date(period_end_expr.dt.year(), 1, 1)

        fq_expr = (
            pl.col("fiscal_quarter").cast(pl.Int32)
            if "fiscal_quarter" in pre_filtered.columns
            else (
                (((period_end_expr.dt.month() - fy_start_expr.dt.month()) % 12) // 3) + 1
            ).cast(pl.Int32)
        )
        tax_expr = (
            pl.col("taxonomy_version").cast(pl.String).fill_null("DEFAULT")
            if "taxonomy_version" in pre_filtered.columns
            else pl.lit("DEFAULT", dtype=pl.String)
        )
        prov_rank_expr = (
            pl.col("source_provider")
            .cast(pl.String)
            .replace_strict(DEFAULT_PROVIDER_PRIORITY, default=99, return_dtype=pl.Int32)
            if "source_provider" in pre_filtered.columns
            else pl.lit(99, dtype=pl.Int32)
        )
        rev_no_expr = (
            pl.col("revision_no").cast(pl.Int64).fill_null(0)
            if "revision_no" in pre_filtered.columns
            else pl.lit(0, dtype=pl.Int64)
        )
        filing_id_expr = (
            pl.col("filing_id").cast(pl.String).fill_null("")
            if "filing_id" in pre_filtered.columns
            else pl.lit("", dtype=pl.String)
        )
        audit_expr = (
            pl.col("audit_status").cast(pl.String).fill_null("")
            if "audit_status" in pre_filtered.columns
            else pl.lit("", dtype=pl.String)
        )
        deriv_expr = (
            pl.col("derivation_method").cast(pl.String).fill_null("")
            if "derivation_method" in pre_filtered.columns
            else pl.lit("", dtype=pl.String)
        )
        rev_reason_ok = (
            pl.col("revision_reason").cast(pl.String).fill_null("")
            != "RESTATED_REGIME_CHANGE"
            if "revision_reason" in pre_filtered.columns
            else pl.lit(True)
        )

        metric_expr = pl.col("metric_id").cast(pl.String).replace(ALIASES)
        iss_expr = pl.col("issuer_id").cast(pl.String).str.strip_chars()
        scope_expr = pl.col("statement_scope").cast(pl.String).str.strip_chars()
        ptype_expr = pl.col("period_type").cast(pl.String).str.strip_chars()
        val_expr = pl.col("value").cast(pl.Float64)

        filtered = (
            pre_filtered.with_columns(
                iss_expr.alias("issuer_id"),
                scope_expr.alias("statement_scope"),
                ptype_expr.alias("period_type"),
                metric_expr.alias("metric_id"),
                period_end_expr.alias("period_end_date"),
                avail_expr.alias("_avail_date"),
                val_expr.alias("value"),
                period_days_expr.alias("_period_days"),
                fy_start_expr.alias("_fy_start"),
                fq_expr.alias("_fq"),
                tax_expr.alias("_tax"),
                prov_rank_expr.alias("_prov_rank"),
                rev_no_expr.alias("_rev_no"),
                filing_id_expr.alias("_filing_id"),
                audit_expr.alias("_audit_status"),
                (audit_expr == "AUDITED").alias("_is_audited"),
                deriv_expr.alias("_derivation_method"),
            )
            .filter(
                pl.col("issuer_id").is_in(issuer_ids)
                & rev_reason_ok
                & pl.col("_avail_date").is_not_null()
                & pl.col("period_end_date").is_not_null()
                & pl.col("value").is_not_null()
                & pl.col("value").is_finite()
            )
        )
        if as_of is not None:
            filtered = filtered.filter(
                (pl.col("_avail_date") <= as_of)
                & (pl.col("period_end_date") <= as_of)
            )
        return filtered.with_columns(
            pl.col("_avail_date").to_physical().cast(pl.Int64).alias("_avail_day"),
            pl.col("period_end_date").to_physical().cast(pl.Int64).alias("_end_day"),
            pl.col("_fy_start").to_physical().cast(pl.Int64).alias("_fy_start_day"),
        ).select(
            "issuer_id",
            "statement_scope",
            "period_type",
            "metric_id",
            "value",
            "_avail_day",
            "_end_day",
            "_fy_start_day",
            "_fq",
            "_period_days",
            "_tax",
            "_prov_rank",
            "_rev_no",
            "_filing_id",
            "_audit_status",
            "_is_audited",
            "_derivation_method",
        )
    except pl.exceptions.PolarsError as exc:
        raise ContractViolationError(
            f"facts failed schema coercion for forensic proxies: {exc}"
        ) from exc


def _find_closest_date_in_window(
    sorted_days: list[int],
    target_lo: int,
    target_hi: int,
    ideal: int,
) -> int | None:
    """Binary-search ``sorted_days`` for the date inside ``[target_lo, target_hi]`` closest to ``ideal``."""
    pos = bisect_left(sorted_days, target_lo)
    n = len(sorted_days)
    best: int | None = None
    best_dist = 10**9
    while pos < n and sorted_days[pos] <= target_hi:
        cand = sorted_days[pos]
        dist = abs(cand - ideal)
        if dist < best_dist:
            best_dist = dist
            best = cand
        pos += 1
    return best


def _compute_q4_audit_gap_values(
    periods: pl.DataFrame,
    clean_facts: pl.DataFrame,
    *,
    available_date_col: str,
) -> list[float | None]:
    """Compute strictly PIT ``q4_audit_ni_downward_gap_to_assets`` for every row of ``periods``."""
    n_rows = periods.height
    out: list[float | None] = [None] * n_rows
    ni_facts = clean_facts.filter(pl.col("metric_id") == _M_NI)
    if ni_facts.is_empty():
        return out

    annual_raw = ni_facts.filter(
        (pl.col("period_type") == "ANNUAL")
        & (pl.col("_audit_status") != "UNAUDITED")
        & (
            pl.col("_period_days").is_null()
            | pl.col("_period_days").is_between(350, 380)
        )
    )
    if annual_raw.is_empty():
        return out

    fy_key = ["issuer_id", "statement_scope", "_fy_start_day", "_tax"]
    first_audit = annual_raw.group_by(fy_key, maintain_order=False).agg(
        pl.col("_avail_day").min().alias("_first_ann_avail_day")
    )

    # Pre-audit 4-quarter NI sum strictly BEFORE _first_ann_avail_day (excluding derived Q4 & audited Q).
    pre_audit_q = (
        ni_facts.filter(
            (pl.col("period_type") == "QUARTER")
            & (pl.col("_audit_status") != "AUDITED")
            & (pl.col("_derivation_method") != DERIVED_Q4_MIX)
            & pl.col("_fq").is_in([1, 2, 3, 4])
            & (
                pl.col("_period_days").is_null()
                | pl.col("_period_days").is_between(80, 100)
            )
        )
        .join(first_audit, on=fy_key, how="inner")
        .filter(pl.col("_avail_day") < pl.col("_first_ann_avail_day"))
    )

    four_q_map: dict[tuple[str, str, int, str], tuple[float, int]] = {}
    if not pre_audit_q.is_empty():
        # Coalesce per-provider latest revision first, then highest-priority provider (_prov_rank asc).
        q_coalesced = (
            pre_audit_q.sort(
                [*fy_key, "_fq", "_prov_rank", "_avail_day", "_rev_no", "_filing_id"]
            )
            .unique(subset=[*fy_key, "_fq", "_prov_rank"], keep="last", maintain_order=False)
            .sort(
                [*fy_key, "_fq", "_prov_rank", "_avail_day", "_rev_no", "_filing_id"],
                descending=[False, False, False, False, False, False, True, True, True],
            )
            .unique(subset=[*fy_key, "_fq"], keep="first", maintain_order=False)
        )
        q_summary = (
            q_coalesced.group_by(fy_key, maintain_order=False)
            .agg(
                pl.col("_fq").n_unique().alias("_q_cnt"),
                pl.col("_period_days").is_null().any().alias("_any_null_days"),
                pl.col("_period_days").sum().alias("_q_days_sum"),
                pl.col("_end_day").filter(pl.col("_fq") == 4).last().alias("_q4_end_day"),
                pl.col("value").sum().alias("_sum_4q_ni"),
            )
            .filter(
                (pl.col("_q_cnt") == 4)
                & pl.col("_q4_end_day").is_not_null()
                & (
                    pl.col("_any_null_days")
                    | pl.col("_q_days_sum").is_between(350, 380)
                )
            )
        )
        for iss, scope, fy_s, tax, q4_end, sum_4q in q_summary.select(
            "issuer_id",
            "statement_scope",
            "_fy_start_day",
            "_tax",
            "_q4_end_day",
            "_sum_4q_ni",
        ).iter_rows():
            four_q_map[(str(iss), str(scope), int(fy_s), str(tax))] = (
                float(sum_4q),
                int(q4_end),
            )

    # Build PIT BS_TOTAL_ASSETS timelines (preferring ANNUAL over QUARTER at same end_day).
    assets_facts = clean_facts.filter(
        (pl.col("metric_id") == _M_ASSETS) & (pl.col("value") > 0.0)
    )
    assets_ann_tl = _build_slot_timelines(
        assets_facts.filter(pl.col("period_type") == "ANNUAL"),
        ("issuer_id", "statement_scope", "_tax", "_end_day"),
        prefer_audited=True,
    )
    assets_q_tl = _build_slot_timelines(
        assets_facts.filter(pl.col("period_type") == "QUARTER"),
        ("issuer_id", "statement_scope", "_tax", "_end_day"),
        prefer_audited=False,
    )
    assets_dates_by_key: dict[tuple[str, str, str], list[int]] = {}
    for iss, scope, tax, end_d in set(assets_ann_tl.keys()) | set(assets_q_tl.keys()):
        assets_dates_by_key.setdefault((str(iss), str(scope), str(tax)), []).append(
            int(end_d)
        )
    for dlist in assets_dates_by_key.values():
        dlist.sort()

    def _lookup_assets(
        iss: str, scope: str, tax: str, end_d: int, avail_d: int
    ) -> float | None:
        v = _lookup_pit(assets_ann_tl.get((iss, scope, tax, end_d)), avail_d)
        if v is not None:
            return v
        return _lookup_pit(assets_q_tl.get((iss, scope, tax, end_d)), avail_d)

    # Build chronological PIT revisions for each ANNUAL fiscal year (preferring AUDITED, then provider rank).
    ann_timelines = _build_slot_timelines(
        annual_raw,
        ("issuer_id", "statement_scope", "_fy_start_day", "_tax", "_end_day"),
        prefer_audited=True,
    )

    # Group annual records by (issuer_id, statement_scope): list of (ann_end_day, ann_avail_day, tax, gap_or_none)
    records_by_issuer_scope: dict[
        tuple[str, str], list[tuple[int, int, str, float | None]]
    ] = {}
    for (iss_raw, scope_raw, fy_s_raw, tax_raw, ann_end_raw), timeline in ann_timelines.items():
        iss = str(iss_raw)
        scope = str(scope_raw)
        fy_s = int(fy_s_raw)
        tax = str(tax_raw)
        ann_end = int(ann_end_raw)
        q4_info = four_q_map.get((iss, scope, fy_s, tax))
        has_valid_4q = q4_info is not None and q4_info[1] == ann_end
        asset_dates = assets_dates_by_key.get((iss, scope, tax), [])
        prev_end = (
            _find_closest_date_in_window(
                asset_dates, ann_end - 380, ann_end - 350, ann_end - 365
            )
            if asset_dates
            else None
        )
        bucket = records_by_issuer_scope.setdefault((iss, scope), [])
        tl_entries = [timeline] if isinstance(timeline, tuple) else timeline
        for ann_avail, ann_ni in tl_entries:
            gap: float | None = None
            if has_valid_4q and q4_info is not None:
                a_cur = _lookup_assets(iss, scope, tax, ann_end, ann_avail)
                if a_cur is not None and math.isfinite(a_cur) and a_cur > 0.0:
                    a_prev = (
                        _lookup_assets(iss, scope, tax, prev_end, ann_avail)
                        if prev_end is not None
                        else None
                    )
                    avg_assets = (
                        0.5 * (a_cur + a_prev)
                        if (a_prev is not None and math.isfinite(a_prev) and a_prev > 0.0)
                        else a_cur
                    )
                    if math.isfinite(avg_assets) and avg_assets >= MIN_AVG_ASSETS_VND:
                        diff_vnd = q4_info[0] - ann_ni
                        raw_gap = diff_vnd / avg_assets
                        if math.isfinite(raw_gap):
                            gap = (
                                raw_gap
                                if (diff_vnd > _NI_ROUNDING_TOLERANCE_VND and raw_gap > 0.0)
                                else 0.0
                            )
            bucket.append((ann_end, ann_avail, tax, gap))

    has_tax_col = "taxonomy_version" in periods.columns
    period_select = periods.select(
        pl.col("issuer_id").cast(pl.String).str.strip_chars().alias("_iss"),
        pl.col("statement_scope").cast(pl.String).str.strip_chars().alias("_scope"),
        pl.col("period_end_date").cast(pl.Date).to_physical().cast(pl.Int64).alias("_end_d"),
        pl.col(available_date_col).cast(pl.Date).to_physical().cast(pl.Int64).alias("_avail_d"),
        (
            pl.col("taxonomy_version").cast(pl.String).fill_null("DEFAULT")
            if has_tax_col
            else pl.lit("DEFAULT", dtype=pl.String)
        ).alias("_tax"),
    )

    for idx, (iss, scope, end_d, avail_d, row_tax) in enumerate(period_select.iter_rows()):
        if iss is None or scope is None or end_d is None or avail_d is None:
            continue
        recs = records_by_issuer_scope.get((str(iss), str(scope)))
        if not recs:
            continue
        best_rank: tuple[int, int, int] | None = None
        best_gap: float | None = None
        r_tax = str(row_tax) if row_tax is not None else "DEFAULT"
        for ann_end, ann_avail, rec_tax, gap in recs:
            if ann_avail > avail_d or ann_end > end_d:
                continue
            if avail_d - ann_avail > Q4_AUDIT_GAP_STALENESS_MAX_DAYS:
                continue
            cand_rank = (ann_end, ann_avail, 1 if rec_tax == r_tax else 0)
            if best_rank is None or cand_rank > best_rank:
                best_rank = cand_rank
                best_gap = gap
        if best_rank is not None:
            out[idx] = best_gap

    return out


def _stable_dechow_f_score(
    *,
    rsst_acc: float,
    ch_rec: float,
    ch_inv: float,
    soft_assets: float,
    ch_cs: float,
    ch_roa: float,
    issue: float,
) -> float | None:
    """Evaluate exact Dechow et al. (2011) Model 1 F-Score using overflow-safe sigmoid."""
    c = DECHOW_MODEL1_COEFFS
    pv = (
        c["intercept"]
        + c["rsst_acc"] * rsst_acc
        + c["ch_rec"] * ch_rec
        + c["ch_inv"] * ch_inv
        + c["soft_assets"] * soft_assets
        + c["ch_cs"] * ch_cs
        + c["ch_roa"] * ch_roa
        + c["issue"] * issue
    )
    if not math.isfinite(pv):
        return None
    if pv > _SIGMOID_PV_CLAMP:
        pv = _SIGMOID_PV_CLAMP
    elif pv < -_SIGMOID_PV_CLAMP:
        pv = -_SIGMOID_PV_CLAMP
    if pv >= 0.0:
        prob = 1.0 / (1.0 + math.exp(-pv))
    else:
        exp_pv = math.exp(pv)
        prob = exp_pv / (1.0 + exp_pv)
    f_score = prob / DECHOW_UNCONDITIONAL_PROB
    return f_score if (math.isfinite(f_score) and f_score > 0.0) else None


def _compute_dechow_f_score_values(
    periods: pl.DataFrame,
    clean_facts: pl.DataFrame,
    *,
    available_date_col: str,
) -> list[float | None]:
    """Compute strictly PIT ``dechow_f_score_proxy`` (Dechow 2011 Model 1) for every row."""
    n_rows = periods.height
    out: list[float | None] = [None] * n_rows
    if clean_facts.is_empty():
        return out

    stock_facts = clean_facts.filter(pl.col("metric_id").is_in(_STOCK_METRICS))
    flow_facts = clean_facts.filter(
        pl.col("metric_id").is_in(_FLOW_METRICS)
        & (
            (
                (pl.col("period_type") == "QUARTER")
                & (
                    pl.col("_period_days").is_null()
                    | pl.col("_period_days").is_between(80, 100)
                )
            )
            | (
                (pl.col("period_type") == "ANNUAL")
                & (
                    pl.col("_period_days").is_null()
                    | pl.col("_period_days").is_between(350, 380)
                )
            )
        )
    )
    if stock_facts.is_empty() or flow_facts.is_empty():
        return out

    stock_tl = _build_slot_timelines(
        stock_facts,
        ("issuer_id", "statement_scope", "period_type", "_end_day", "metric_id"),
        prefer_audited=False,
    )
    flow_tl = _build_slot_timelines(
        flow_facts,
        ("issuer_id", "statement_scope", "period_type", "_end_day", "metric_id"),
        prefer_audited=False,
    )

    # Sorted unique period_end_days per (issuer_id, statement_scope, period_type)
    stock_dates: dict[tuple[str, str, str], set[int]] = {}
    for iss, scope, ptype, end_d, _ in stock_tl:
        stock_dates.setdefault((str(iss), str(scope), str(ptype)), set()).add(int(end_d))
    flow_dates: dict[tuple[str, str, str], set[int]] = {}
    for iss, scope, ptype, end_d, _ in flow_tl:
        flow_dates.setdefault((str(iss), str(scope), str(ptype)), set()).add(int(end_d))

    all_series_keys = set(stock_dates.keys()) | set(flow_dates.keys())
    dates_by_series: dict[tuple[str, str, str], list[int]] = {
        k: sorted(stock_dates.get(k, set()) | flow_dates.get(k, set()))
        for k in all_series_keys
    }
    flow_dates_by_series: dict[tuple[str, str, str], list[int]] = {
        k: sorted(v) for k, v in flow_dates.items()
    }

    def _get_stock(
        iss: str, scope: str, ptype: str, end_d: int, metric: str, avail_d: int
    ) -> float | None:
        val = _lookup_pit(stock_tl.get((iss, scope, ptype, end_d, metric)), avail_d)
        if val is None and ptype == "QUARTER":
            val = _lookup_pit(
                stock_tl.get((iss, scope, "ANNUAL", end_d, metric)), avail_d
            )
        return val

    def _get_nonneg_stock(
        iss: str, scope: str, ptype: str, end_d: int, metric: str, avail_d: int
    ) -> float | None:
        v = _get_stock(iss, scope, ptype, end_d, metric, avail_d)
        return v if (v is not None and math.isfinite(v) and v >= 0.0) else None

    def _get_rec(
        iss: str, scope: str, ptype: str, end_d: int, avail_d: int
    ) -> float | None:
        v = _get_nonneg_stock(iss, scope, ptype, end_d, _M_REC_TRADE, avail_d)
        if v is not None:
            return v
        return _get_nonneg_stock(iss, scope, ptype, end_d, _M_REC_ST, avail_d)

    def _get_inv(
        iss: str, scope: str, ptype: str, end_d: int, avail_d: int
    ) -> float | None:
        raw_inv = _get_stock(iss, scope, ptype, end_d, _M_INV, avail_d)
        if raw_inv is not None:
            return raw_inv if (math.isfinite(raw_inv) and raw_inv >= 0.0) else None
        ca = _get_nonneg_stock(iss, scope, ptype, end_d, _M_CUR_ASSETS, avail_d)
        return 0.0 if ca is not None else None

    def _get_ppe(
        iss: str, scope: str, ptype: str, end_d: int, avail_d: int
    ) -> float | None:
        v = _get_nonneg_stock(iss, scope, ptype, end_d, _M_PPE_FIXED, avail_d)
        if v is not None:
            return v
        return _get_nonneg_stock(iss, scope, ptype, end_d, _M_PPE_TANG, avail_d)

    def _get_four_quarter_ends(
        q_dates: list[int], end_d: int
    ) -> tuple[int, int, int, int] | None:
        q1 = _find_closest_date_in_window(q_dates, end_d - 100, end_d - 80, end_d - 91)
        if q1 is None:
            return None
        q2 = _find_closest_date_in_window(q_dates, q1 - 100, q1 - 80, q1 - 91)
        if q2 is None:
            return None
        q3 = _find_closest_date_in_window(q_dates, q2 - 100, q2 - 80, q2 - 91)
        if q3 is None:
            return None
        if not (260 <= (end_d - q3) <= 290):
            return None
        return (end_d, q1, q2, q3)

    def _get_flow_ttm(
        iss: str,
        scope: str,
        ptype: str,
        end_d: int,
        metric: str,
        avail_d: int,
        q_window: tuple[int, int, int, int] | None,
    ) -> float | None:
        if ptype == "ANNUAL":
            return _lookup_pit(flow_tl.get((iss, scope, "ANNUAL", end_d, metric)), avail_d)
        if q_window is None:
            return None
        total = 0.0
        for qd in q_window:
            qv = _lookup_pit(flow_tl.get((iss, scope, "QUARTER", qd, metric)), avail_d)
            if qv is None or not math.isfinite(qv):
                return None
            total += qv
        return total if math.isfinite(total) else None

    period_select = periods.select(
        pl.col("issuer_id").cast(pl.String).str.strip_chars().alias("_iss"),
        pl.col("statement_scope").cast(pl.String).str.strip_chars().alias("_scope"),
        pl.col("period_type").cast(pl.String).str.strip_chars().alias("_ptype"),
        pl.col("period_end_date").cast(pl.Date).to_physical().cast(pl.Int64).alias("_end_d"),
        pl.col(available_date_col).cast(pl.Date).to_physical().cast(pl.Int64).alias("_avail_d"),
    )

    for idx, (iss_raw, scope_raw, ptype_raw, end_d, avail_d) in enumerate(
        period_select.iter_rows()
    ):
        if (
            iss_raw is None
            or scope_raw is None
            or ptype_raw is None
            or end_d is None
            or avail_d is None
        ):
            continue
        iss = str(iss_raw)
        scope = str(scope_raw)
        ptype = str(ptype_raw)
        if ptype not in ("QUARTER", "ANNUAL"):
            continue
        series_dates = dates_by_series.get((iss, scope, ptype))
        if not series_dates:
            continue
        prev_d = _find_closest_date_in_window(
            series_dates, end_d - 380, end_d - 350, end_d - 365
        )
        if prev_d is None:
            continue
        prev2_d = _find_closest_date_in_window(
            series_dates, prev_d - 380, prev_d - 350, prev_d - 365
        )

        # Core balance-sheet stocks strictly PIT <= avail_d
        assets_t = _get_stock(iss, scope, ptype, end_d, _M_ASSETS, avail_d)
        assets_p = _get_stock(iss, scope, ptype, prev_d, _M_ASSETS, avail_d)
        if (
            assets_t is None
            or assets_p is None
            or not (math.isfinite(assets_t) and math.isfinite(assets_p))
            or assets_t <= 0.0
            or assets_p <= 0.0
        ):
            continue
        avg_assets_t = 0.5 * (assets_t + assets_p)
        if not (math.isfinite(avg_assets_t) and avg_assets_t >= MIN_AVG_ASSETS_VND):
            continue

        cash_t = _get_nonneg_stock(iss, scope, ptype, end_d, _M_CASH, avail_d)
        cash_p = _get_nonneg_stock(iss, scope, ptype, prev_d, _M_CASH, avail_d)
        liab_t = _get_nonneg_stock(iss, scope, ptype, end_d, _M_LIAB, avail_d)
        liab_p = _get_nonneg_stock(iss, scope, ptype, prev_d, _M_LIAB, avail_d)
        rec_t = _get_rec(iss, scope, ptype, end_d, avail_d)
        rec_p = _get_rec(iss, scope, ptype, prev_d, avail_d)
        inv_t = _get_inv(iss, scope, ptype, end_d, avail_d)
        inv_p = _get_inv(iss, scope, ptype, prev_d, avail_d)
        ppe_t = _get_ppe(iss, scope, ptype, end_d, avail_d)
        if (
            cash_t is None
            or cash_p is None
            or liab_t is None
            or liab_p is None
            or rec_t is None
            or rec_p is None
            or inv_t is None
            or inv_p is None
            or ppe_t is None
        ):
            continue

        # Prior average assets for ch_roa (fallback to assets_{t-4} if t-8 unavailable)
        assets_p2 = (
            _get_stock(iss, scope, ptype, prev2_d, _M_ASSETS, avail_d)
            if prev2_d is not None
            else None
        )
        avg_assets_p = (
            0.5 * (assets_p + assets_p2)
            if (assets_p2 is not None and math.isfinite(assets_p2) and assets_p2 > 0.0)
            else assets_p
        )
        if not (math.isfinite(avg_assets_p) and avg_assets_p >= MIN_AVG_ASSETS_VND):
            continue

        # Trailing 4Q TTM (or ANNUAL) flows strictly PIT <= avail_d
        q_win_t: tuple[int, int, int, int] | None = None
        q_win_p: tuple[int, int, int, int] | None = None
        if ptype == "QUARTER":
            f_dates = flow_dates_by_series.get((iss, scope, "QUARTER"))
            if not f_dates:
                continue
            q_win_t = _get_four_quarter_ends(f_dates, end_d)
            q_win_p = _get_four_quarter_ends(f_dates, prev_d)
            if q_win_t is None or q_win_p is None:
                continue

        rev_t = _get_flow_ttm(iss, scope, ptype, end_d, _M_REV, avail_d, q_win_t)
        rev_p = _get_flow_ttm(iss, scope, ptype, prev_d, _M_REV, avail_d, q_win_p)
        ni_t = _get_flow_ttm(iss, scope, ptype, end_d, _M_NI, avail_d, q_win_t)
        ni_p = _get_flow_ttm(iss, scope, ptype, prev_d, _M_NI, avail_d, q_win_p)
        if rev_t is None or rev_p is None or ni_t is None or ni_p is None:
            continue

        # 7 Dechow et al. (2011) Model 1 components
        rsst_acc = ((assets_t - cash_t - liab_t) - (assets_p - cash_p - liab_p)) / avg_assets_t
        ch_rec = (rec_t - rec_p) / avg_assets_t
        ch_inv = (inv_t - inv_p) / avg_assets_t
        soft_assets = (assets_t - ppe_t - cash_t) / assets_t

        rec_p2 = (
            _get_rec(iss, scope, ptype, prev2_d, avail_d)
            if prev2_d is not None
            else None
        )
        cash_sales_t = rev_t - (rec_t - rec_p)
        cash_sales_p = rev_p - (rec_p - rec_p2) if rec_p2 is not None else rev_p
        if (
            not (math.isfinite(cash_sales_t) and math.isfinite(cash_sales_p))
            or abs(cash_sales_p) < MIN_CASH_SALES_DENOM_VND
        ):
            continue
        ch_cs_raw = (cash_sales_t - cash_sales_p) / abs(cash_sales_p)
        if not math.isfinite(ch_cs_raw):
            continue
        ch_cs = max(-CH_CS_CLIP_ABS, min(CH_CS_CLIP_ABS, ch_cs_raw))

        ch_roa = (ni_t / avg_assets_t) - (ni_p / avg_assets_p)

        if not (
            math.isfinite(rsst_acc)
            and math.isfinite(ch_rec)
            and math.isfinite(ch_inv)
            and math.isfinite(soft_assets)
            and math.isfinite(ch_roa)
        ):
            continue

        # ISSUE = 1 if firm issued equity or long-term debt during the trailing year
        shares_t = _get_nonneg_stock(iss, scope, ptype, end_d, _M_SHARES, avail_d)
        shares_p = _get_nonneg_stock(iss, scope, ptype, prev_d, _M_SHARES, avail_d)
        lt_debt_t = _get_nonneg_stock(iss, scope, ptype, end_d, _M_LT_DEBT, avail_d)
        lt_debt_p = _get_nonneg_stock(iss, scope, ptype, prev_d, _M_LT_DEBT, avail_d)
        cf_eq_t = _get_flow_ttm(iss, scope, ptype, end_d, _M_CF_EQ, avail_d, q_win_t)
        cf_debt_t = _get_flow_ttm(iss, scope, ptype, end_d, _M_CF_DEBT, avail_d, q_win_t)

        issued = (
            (
                shares_t is not None
                and shares_p is not None
                and shares_t > shares_p * 1.001
            )
            or (cf_eq_t is not None and math.isfinite(cf_eq_t) and cf_eq_t > 0.0)
            or (cf_debt_t is not None and math.isfinite(cf_debt_t) and cf_debt_t > 0.0)
            or (
                lt_debt_t is not None
                and lt_debt_p is not None
                and lt_debt_t > lt_debt_p * 1.05
            )
        )
        issue = 1.0 if issued else 0.0

        out[idx] = _stable_dechow_f_score(
            rsst_acc=rsst_acc,
            ch_rec=ch_rec,
            ch_inv=ch_inv,
            soft_assets=soft_assets,
            ch_cs=ch_cs,
            ch_roa=ch_roa,
            issue=issue,
        )

    return out


def attach_pit_q4_audit_adjustment_and_fscore(
    periods: pl.DataFrame,
    facts: pl.DataFrame,
    *,
    as_of: date | None = None,
    available_date_col: str = "_period_available_at",
    statutory_delay_days: int = 0,
) -> pl.DataFrame:
    """Attach strictly PIT ``q4_audit_ni_downward_gap_to_assets`` & ``dechow_f_score_proxy``.

    - Raises ``ContractViolationError`` if ``distress_target`` is already present (must precede
      ``build_distress_targets``), if required columns are missing, or if ``statutory_delay_days < 0``.
    - Filters ``facts`` strictly to ``effective_available_at <= as_of`` (and ``period_end_date <= as_of``)
      when ``as_of`` is provided, and excludes ``revision_reason == "RESTATED_REGIME_CHANGE"``.
    - Idempotent: drops pre-existing ``FORENSIC_PROXY_FEATURES`` columns before re-attaching.
    - Preserves exact input row count, row order, and all caller columns with zero ``NaN``/``±inf``.
    """
    if "distress_target" in periods.columns:
        raise ContractViolationError(
            "attach_pit_q4_audit_adjustment_and_fscore must precede build_distress_targets."
        )
    if statutory_delay_days < 0:
        raise ContractViolationError("statutory_delay_days must be non-negative.")

    required_p = _REQUIRED_PERIOD_COLS | {available_date_col}
    missing_p = required_p - set(periods.columns)
    if missing_p:
        raise ContractViolationError(
            f"periods is missing required columns for forensic proxies: {sorted(missing_p)}"
        )

    base = periods.drop(*(c for c in FORENSIC_PROXY_FEATURES if c in periods.columns))
    if base.is_empty():
        return _with_null_forensic_cols(base)
    if facts.is_empty():
        return _with_null_forensic_cols(base)

    issuer_ids = (
        base.select(pl.col("issuer_id").cast(pl.String).str.strip_chars())
        .drop_nulls()
        .unique()
        .get_column("issuer_id")
        .to_list()
    )
    if not issuer_ids:
        return _with_null_forensic_cols(base)

    clean_facts = _prepare_clean_forensic_facts(
        facts,
        issuer_ids,
        as_of=as_of,
        statutory_delay_days=statutory_delay_days,
    )
    if clean_facts.is_empty():
        return _with_null_forensic_cols(base)

    q4_gap_vals = _compute_q4_audit_gap_values(
        base, clean_facts, available_date_col=available_date_col
    )
    dechow_vals = _compute_dechow_f_score_values(
        base, clean_facts, available_date_col=available_date_col
    )

    return base.with_columns(
        pl.Series(
            "q4_audit_ni_downward_gap_to_assets", q4_gap_vals, dtype=pl.Float64
        ),
        pl.Series("dechow_f_score_proxy", dechow_vals, dtype=pl.Float64),
    ).with_columns(
        *(
            pl.when(pl.col(col).is_finite())
            .then(pl.col(col))
            .otherwise(pl.lit(None, dtype=pl.Float64))
            .alias(col)
            for col in FORENSIC_PROXY_FEATURES
        )
    )


__all__ = [
    "CH_CS_CLIP_ABS",
    "DECHOW_MODEL1_COEFFS",
    "DECHOW_UNCONDITIONAL_PROB",
    "FORENSIC_PROXY_FEATURES",
    "MIN_AVG_ASSETS_VND",
    "MIN_CASH_SALES_DENOM_VND",
    "Q4_AUDIT_GAP_STALENESS_MAX_DAYS",
    "attach_pit_q4_audit_adjustment_and_fscore",
]
