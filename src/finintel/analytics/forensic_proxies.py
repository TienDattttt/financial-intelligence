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
    1. ``q4_audit_ni_downward_gap_to_assets`` ONLY reads audited ``ANNUAL`` net-income facts
       (``audit_status in {"AUDITED", ""}``) with ``effective_available_at <= _period_available_at``
       (and ``<= as_of`` when provided), ``ann_end <= period_end_date``, and staleness bounded
       against both ``first_ann_avail`` and ``ann_end`` (``<= 540d``). Pre-audit 4-quarter sums
       match the 4 contiguous trailing quarters ending within ``[ann_end - 15d, ann_end]``
       (supporting both calendar and non-calendar fiscal years), strictly visible before
       ``first_ann_avail`` and excluding ``DERIVED_ANNUAL_MINUS_9M_AUDITED_MIX`` and ``AUDITED``
       quarters. Denominator assets resolve PIT at the target period's ``_period_available_at``.
    2. ``dechow_f_score_proxy`` resolves every current (``t``), 1-year-prior (``t-4``),
       2-year-prior (``t-8``), and trailing-4-quarter flow input strictly from revisions
       visible at ``<= _period_available_at`` (and ``<= as_of`` when provided), isolating
       taxonomies unless ``comparable_across_taxonomy=True``, preserving same-provider null
       tombstones, prioritizing ``REPORTED_DIRECTLY`` over derived Q4 flows, enforcing
       consistent receivables metric pairs, and following Ruling R17 for VAS ``ISSUE``
       (equity issuance or long-term debt increase only; excluding ST working-capital rollovers).
"""

from __future__ import annotations

import math
from bisect import bisect_left
from collections.abc import Callable, Mapping, Sequence
from datetime import date
from types import MappingProxyType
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

DECHOW_MODEL1_COEFFS: Mapping[str, float] = MappingProxyType(
    {
        "intercept": -7.893,
        "rsst_acc": 0.790,
        "ch_rec": 2.518,
        "ch_inv": 1.191,
        "soft_assets": 1.979,
        "ch_cs": 0.171,
        "ch_roa": -0.932,
        "issue": 1.029,
    }
)

# Canonical metric IDs consumed by T5.3 forensic proxies (Ruling R17 drops CF_PROCEEDS_FROM_BORROWINGS).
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
)
_ALL_FORENSIC_METRICS: tuple[str, ...] = (*_STOCK_METRICS, *_FLOW_METRICS)
_FORENSIC_RAW_METRICS: tuple[str, ...] = (
    *_ALL_FORENSIC_METRICS,
    *(raw for raw, canon in ALIASES.items() if canon in _ALL_FORENSIC_METRICS),
)

_DERIV_PRIORITY: dict[str, int] = {
    "REPORTED_DIRECTLY": 0,
    "": 0,
    "DERIVED_YTD_DIFF": 1,
    DERIVED_Q4_MIX: 2,
}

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

_CLEAN_FACTS_SCHEMA: dict[str, pl.DataType] = {
    "issuer_id": pl.String(),
    "statement_scope": pl.String(),
    "period_type": pl.String(),
    "metric_id": pl.String(),
    "value": pl.Float64(),
    "_avail_day": pl.Int64(),
    "_end_day": pl.Int64(),
    "_fy_start_day": pl.Int64(),
    "_period_days": pl.Int32(),
    "_tax": pl.String(),
    "_prov_rank": pl.Int32(),
    "_deriv_prio": pl.Int32(),
    "_rev_no": pl.Int64(),
    "_filing_id": pl.String(),
    "_audit_status": pl.String(),
    "_is_audited": pl.Boolean(),
    "_derivation_method": pl.String(),
    "_comparable": pl.Boolean(),
}

# Single-observation slots store a direct (avail_day, value, comparable) 3-tuple (fast path for
# >98% of real rows); multi-observation slots store a chronologically sorted list of
# (avail_day, value_or_none_tombstone, comparable) 3-tuples.
_TimelineEntry = tuple[int, float | None, bool]
_Timeline = tuple[int, float, bool] | list[_TimelineEntry]


def _with_null_forensic_cols(frame: pl.DataFrame) -> pl.DataFrame:
    """Attach both forensic proxy columns initialized to null Float64."""
    return frame.with_columns(
        *(pl.lit(None, dtype=pl.Float64).alias(col) for col in FORENSIC_PROXY_FEATURES)
    )


def _lookup_pit_entry(
    timeline: _Timeline | None, avail_day: int
) -> tuple[float, bool] | None:
    """Return ``(value, comparable)`` for latest revision ``<= avail_day``; tombstones return ``None``."""
    if timeline is None:
        return None
    if isinstance(timeline, tuple):
        av0, v0, comp0 = timeline
        return (v0, comp0) if av0 <= avail_day else None
    for av, val, comp in reversed(timeline):
        if av <= avail_day:
            return None if val is None else (val, comp)
    return None


def _lookup_pit(timeline: _Timeline | None, avail_day: int) -> float | None:
    """Return latest non-retracted value in ``timeline`` with ``obs_avail <= avail_day``."""
    entry = _lookup_pit_entry(timeline, avail_day)
    return entry[0] if entry is not None else None


def _replay_slot_revisions(
    slot_rows: list[tuple[int, int, int, bool, float | None, bool]],
    *,
    prefer_audited: bool,
    prefer_direct_derivation: bool,
) -> _Timeline | None:
    """Replay chronologically sorted observations for one slot preserving tombstones and priorities."""
    # Map (prov_rank) -> {deriv_prio: (is_audited, value_or_none, comparable)}.
    by_provider: dict[int, dict[int, tuple[bool, float | None, bool]]] = {}
    # Providers where direct derivation (d_prio == 0) has held a non-null value (I1).
    direct_seen_non_null: set[int] = set()
    out_entries: list[_TimelineEntry] = []
    idx = 0
    total = len(slot_rows)

    while idx < total:
        day = slot_rows[idx][0]
        while idx < total and slot_rows[idx][0] == day:
            _, p_rank, d_prio, is_aud, val, comp = slot_rows[idx]
            eff_d = d_prio if prefer_direct_derivation else 0
            prov_map = by_provider.setdefault(p_rank, {})
            prev = prov_map.get(eff_d)
            # I2: never let an UNAUDITED/UNKNOWN null erase an AUDITED non-null when prefer_audited=True.
            if (
                prev is None
                or not prefer_audited
                or is_aud
                or not prev[0]
                or prev[1] is None
            ):
                prov_map[eff_d] = (is_aud, val, comp)
                if prefer_direct_derivation and eff_d == 0 and val is not None:
                    direct_seen_non_null.add(p_rank)
            idx += 1

        # Resolve each provider's current state (direct derivation supersedes derived methods),
        # then coalesce across providers (non-null beats null, then audited, derivation, provider).
        best_rank_key: tuple[int, int, int] | None = None
        chosen_val: float | None = None
        chosen_comp = False

        for p_rank, prov_map in by_provider.items():
            # Within one provider, direct derivation (d_prio == 0) governs when it holds a non-null
            # value OR explicitly retracted a prior non-null direct value (I1). An initial missing
            # REPORTED_DIRECTLY=None never blocks a valid DERIVED_* fallback from the same provider.
            if (
                prefer_direct_derivation
                and 0 in prov_map
                and (prov_map[0][1] is not None or p_rank in direct_seen_non_null)
            ):
                eff_d = 0
                is_aud, val, comp = prov_map[0]
            else:
                non_null_ds = [d for d, rec in prov_map.items() if rec[1] is not None]
                if not non_null_ds:
                    continue
                eff_d = min(non_null_ds)
                is_aud, val, comp = prov_map[eff_d]
            if val is None:
                continue
            cand_rank = (
                0 if (prefer_audited and is_aud) else 1,
                eff_d if prefer_direct_derivation else 0,
                p_rank,
            )
            if best_rank_key is None or cand_rank < best_rank_key:
                best_rank_key = cand_rank
                chosen_val = val
                chosen_comp = comp

        if not out_entries:
            if chosen_val is not None:
                out_entries.append((day, chosen_val, chosen_comp))
        elif out_entries[-1][1] != chosen_val or out_entries[-1][2] != chosen_comp:
            out_entries.append((day, chosen_val, chosen_comp))

    if not out_entries:
        return None
    if len(out_entries) == 1:
        av0, v0, c0 = out_entries[0]
        return (av0, v0, c0) if v0 is not None else None
    return out_entries


def _build_slot_timelines(
    frame: pl.DataFrame,
    key_cols: Sequence[str],
    *,
    prefer_audited: bool = False,
    prefer_direct_derivation: bool = False,
) -> dict[tuple[Any, ...], _Timeline]:
    """Build exact chronological PIT state timelines per ``key_cols`` slot.

    Single-observation slots (>98% on real panels) fast-path into ``(avail_day, val, comp)``
    3-tuples via columnar list extraction. Multi-observation slots replay chronologically
    preserving provider priority, derivation-method priority, and same-provider null tombstones.
    """
    if frame.is_empty():
        return {}

    key_list = list(key_cols)
    is_dup = frame.select(key_list).is_duplicated()
    singles = frame.filter(~is_dup & pl.col("value").is_not_null())
    multis = frame.filter(is_dup)

    timelines: dict[tuple[Any, ...], _Timeline] = {}
    if not singles.is_empty():
        key_lists = [singles.get_column(col).to_list() for col in key_list]
        av_list = singles.get_column("_avail_day").to_list()
        val_list = singles.get_column("value").to_list()
        comp_list = singles.get_column("_comparable").to_list()
        for key, av_day, val, comp in zip(
            zip(*key_lists, strict=True), av_list, val_list, comp_list, strict=True
        ):
            timelines[key] = (av_day, val, bool(comp))

    if not multis.is_empty():
        n_keys = len(key_list)
        ordered = multis.sort(
            [*key_list, "_avail_day", "_rev_no", "_filing_id"],
            maintain_order=True,
        ).select(
            *key_list,
            "_avail_day",
            "_prov_rank",
            "_deriv_prio",
            "_is_audited",
            "value",
            "_comparable",
        )
        cur_key: tuple[Any, ...] | None = None
        cur_rows: list[tuple[int, int, int, bool, float | None, bool]] = []

        for row in ordered.iter_rows():
            key = row[:n_keys]
            raw_v = row[n_keys + 4]
            item = (
                int(row[n_keys]),
                int(row[n_keys + 1]),
                int(row[n_keys + 2]),
                bool(row[n_keys + 3]),
                float(raw_v) if raw_v is not None else None,
                bool(row[n_keys + 5]),
            )
            if cur_key is None:
                cur_key = key
                cur_rows = [item]
            elif key == cur_key:
                cur_rows.append(item)
            else:
                replayed = _replay_slot_revisions(
                    cur_rows,
                    prefer_audited=prefer_audited,
                    prefer_direct_derivation=prefer_direct_derivation,
                )
                if replayed is not None:
                    timelines[cur_key] = replayed
                cur_key = key
                cur_rows = [item]
        if cur_key is not None:
            replayed = _replay_slot_revisions(
                cur_rows,
                prefer_audited=prefer_audited,
                prefer_direct_derivation=prefer_direct_derivation,
            )
            if replayed is not None:
                timelines[cur_key] = replayed

    return timelines


def _prepare_clean_forensic_facts(
    facts: pl.DataFrame,
    issuer_ids: list[str],
    *,
    as_of: date | None,
    statutory_delay_days: int,
) -> pl.DataFrame:
    """Validate, canonicalize, and strictly PIT-filter the forensic metric facts."""
    missing = _REQUIRED_FACT_COLS - set(facts.columns)
    if missing:
        raise ContractViolationError(
            f"facts is missing required columns for forensic proxies: {sorted(missing)}"
        )

    try:
        # Early predicate pushdown: drop ~75% of unrelated metrics and non-Q/A rows first.
        pre_filtered = facts.filter(
            pl.col("metric_id").cast(pl.String).is_in(_FORENSIC_RAW_METRICS)
            & pl.col("period_type")
            .cast(pl.String)
            .str.strip_chars()
            .is_in(["QUARTER", "ANNUAL"])
        )
        if pre_filtered.is_empty():
            return pl.DataFrame(schema=_CLEAN_FACTS_SCHEMA)

        cols = set(pre_filtered.columns)
        stat_avail = (
            pl.col("effective_available_at")
            .cast(pl.Date)
            .dt.offset_by(f"{statutory_delay_days}d")
            if statutory_delay_days > 0
            else pl.col("effective_available_at").cast(pl.Date)
        )
        avail_expr = (
            pl.when(
                (pl.col("published_at_basis").cast(pl.String) == "EXACT_FILING")
                & pl.col("published_at").is_not_null()
            )
            .then(pl.col("published_at").cast(pl.Date))
            .otherwise(stat_avail)
            if ("published_at_basis" in cols and "published_at" in cols)
            else stat_avail
        )

        period_end_expr = pl.col("period_end_date").cast(pl.Date)
        if "period_days" in cols and "period_start_date" in cols:
            derived_days = (
                (period_end_expr - pl.col("period_start_date").cast(pl.Date)).dt.total_days()
                + 1
            ).cast(pl.Int32)
            period_days_expr = pl.coalesce(pl.col("period_days").cast(pl.Int32), derived_days)
        elif "period_days" in cols:
            period_days_expr = pl.col("period_days").cast(pl.Int32)
        elif "period_start_date" in cols:
            period_days_expr = (
                (period_end_expr - pl.col("period_start_date").cast(pl.Date)).dt.total_days()
                + 1
            ).cast(pl.Int32)
        else:
            period_days_expr = pl.lit(None, dtype=pl.Int32)

        # C3: always coalesce down to period_end_date Jan-1 so dual-null fy_start/fiscal_year never crashes.
        fy_year_fallback = pl.date(period_end_expr.dt.year(), 1, 1)
        fy_candidates: list[pl.Expr] = []
        if "fiscal_year_start_date" in cols:
            fy_candidates.append(pl.col("fiscal_year_start_date").cast(pl.Date))
        if "fiscal_year" in cols:
            fy_candidates.append(pl.date(pl.col("fiscal_year").cast(pl.Int32), 1, 1))
        fy_candidates.append(fy_year_fallback)
        fy_start_expr = pl.coalesce(*fy_candidates)

        tax_expr = (
            pl.col("taxonomy_version").cast(pl.String).fill_null("DEFAULT")
            if "taxonomy_version" in cols
            else pl.lit("DEFAULT", dtype=pl.String)
        )
        prov_rank_expr = (
            pl.col("source_provider")
            .cast(pl.String)
            .replace_strict(DEFAULT_PROVIDER_PRIORITY, default=99, return_dtype=pl.Int32)
            if "source_provider" in cols
            else pl.lit(99, dtype=pl.Int32)
        )
        rev_no_expr = (
            pl.col("revision_no").cast(pl.Int64).fill_null(0)
            if "revision_no" in cols
            else pl.lit(0, dtype=pl.Int64)
        )
        filing_id_expr = (
            pl.col("filing_id").cast(pl.String).fill_null("")
            if "filing_id" in cols
            else pl.lit("", dtype=pl.String)
        )
        audit_expr = (
            pl.col("audit_status").cast(pl.String).fill_null("")
            if "audit_status" in cols
            else pl.lit("", dtype=pl.String)
        )
        deriv_expr = (
            pl.col("derivation_method").cast(pl.String).fill_null("")
            if "derivation_method" in cols
            else pl.lit("", dtype=pl.String)
        )
        deriv_prio_expr = deriv_expr.replace_strict(
            _DERIV_PRIORITY, default=3, return_dtype=pl.Int32
        )
        comp_expr = (
            pl.col("comparable_across_taxonomy").cast(pl.Boolean).fill_null(False)
            if "comparable_across_taxonomy" in cols
            else pl.lit(False, dtype=pl.Boolean)
        )
        rev_reason_ok = (
            pl.col("revision_reason").cast(pl.String).fill_null("") != "RESTATED_REGIME_CHANGE"
            if "revision_reason" in cols
            else pl.lit(True)
        )

        # Preserve null values (and turn non-finite NaN/inf into null tombstones) for replay (I4).
        val_raw = pl.col("value").cast(pl.Float64)
        val_clean = (
            pl.when(val_raw.is_not_null() & val_raw.is_finite())
            .then(val_raw)
            .otherwise(pl.lit(None, dtype=pl.Float64))
        )

        filtered = (
            pre_filtered.with_columns(
                pl.col("issuer_id").cast(pl.String).str.strip_chars().alias("issuer_id"),
                pl.col("statement_scope")
                .cast(pl.String)
                .str.strip_chars()
                .alias("statement_scope"),
                pl.col("period_type")
                .cast(pl.String)
                .str.strip_chars()
                .alias("period_type"),
                pl.col("metric_id").cast(pl.String).replace(ALIASES).alias("metric_id"),
                period_end_expr.alias("period_end_date"),
                avail_expr.alias("_avail_date"),
                val_clean.alias("value"),
                period_days_expr.alias("_period_days"),
                fy_start_expr.alias("_fy_start"),
                tax_expr.alias("_tax"),
                prov_rank_expr.alias("_prov_rank"),
                deriv_prio_expr.alias("_deriv_prio"),
                rev_no_expr.alias("_rev_no"),
                filing_id_expr.alias("_filing_id"),
                audit_expr.alias("_audit_status"),
                (audit_expr == "AUDITED").alias("_is_audited"),
                deriv_expr.alias("_derivation_method"),
                comp_expr.alias("_comparable"),
            )
            .filter(
                pl.col("issuer_id").is_in(issuer_ids)
                & pl.col("statement_scope").is_not_null()
                & (pl.col("statement_scope") != "")
                & rev_reason_ok
                & pl.col("_avail_date").is_not_null()
                & pl.col("period_end_date").is_not_null()
                & pl.col("_fy_start").is_not_null()
            )
        )
        if as_of is not None:
            filtered = filtered.filter(
                (pl.col("_avail_date") <= as_of) & (pl.col("period_end_date") <= as_of)
            )
        return filtered.with_columns(
            pl.col("_avail_date").to_physical().cast(pl.Int64).alias("_avail_day"),
            pl.col("period_end_date").to_physical().cast(pl.Int64).alias("_end_day"),
            pl.col("_fy_start").to_physical().cast(pl.Int64).alias("_fy_start_day"),
        ).select(*_CLEAN_FACTS_SCHEMA.keys())
    except pl.exceptions.PolarsError as exc:
        raise ContractViolationError(
            f"facts failed schema coercion for forensic proxies: {exc}"
        ) from exc


def _extract_period_keys(
    periods: pl.DataFrame, *, available_date_col: str
) -> list[tuple[str | None, str | None, str | None, int | None, int | None, str | None]]:
    """Cast and extract period key tuples, wrapping any Polars cast error in ``ContractViolationError`` (M1)."""
    has_tax_col = "taxonomy_version" in periods.columns
    if has_tax_col:
        tax_stripped = pl.col("taxonomy_version").cast(pl.String).str.strip_chars()
        tax_expr = (
            pl.when(tax_stripped != "")
            .then(tax_stripped)
            .otherwise(pl.lit(None, dtype=pl.String))
        )
    else:
        tax_expr = pl.lit(None, dtype=pl.String)
    try:
        projected = periods.select(
            pl.col("issuer_id").cast(pl.String).str.strip_chars().alias("_iss"),
            pl.col("statement_scope").cast(pl.String).str.strip_chars().alias("_scope"),
            pl.col("period_type").cast(pl.String).str.strip_chars().alias("_ptype"),
            pl.col("period_end_date")
            .cast(pl.Date)
            .to_physical()
            .cast(pl.Int64)
            .alias("_end_d"),
            pl.col(available_date_col)
            .cast(pl.Date)
            .to_physical()
            .cast(pl.Int64)
            .alias("_avail_d"),
            tax_expr.alias("_tax"),
        )
    except pl.exceptions.PolarsError as exc:
        raise ContractViolationError(
            f"periods failed schema coercion for forensic proxies: {exc}"
        ) from exc

    return [
        (
            str(iss) if iss is not None else None,
            str(scope) if scope is not None else None,
            str(ptype) if ptype is not None else None,
            int(end_d) if end_d is not None else None,
            int(avail_d) if avail_d is not None else None,
            str(tax) if tax is not None else None,
        )
        for iss, scope, ptype, end_d, avail_d, tax in projected.iter_rows()
    ]


def _lookup_pit_days(
    entries: list[tuple[int, int]] | None, cutoff: int
) -> int | None:
    """Return latest non-null quarter ``period_days`` observed at ``<= cutoff`` (C1 PIT)."""
    if not entries:
        return None
    for av, pd_v in reversed(entries):
        if av <= cutoff:
            return pd_v
    return None


def _find_closest_visible_date(
    sorted_days: list[int],
    target_lo: int,
    target_hi: int,
    ideal: int,
    is_visible: Callable[[int], bool],
) -> int | None:
    """Binary-search ``sorted_days`` in ``[target_lo, target_hi]`` for the closest PIT-visible date (C1)."""
    pos = bisect_left(sorted_days, target_lo)
    n = len(sorted_days)
    best: int | None = None
    best_dist = 10**9
    while pos < n and sorted_days[pos] <= target_hi:
        cand = sorted_days[pos]
        dist = abs(cand - ideal)
        if dist < best_dist and is_visible(cand):
            best_dist = dist
            best = cand
        pos += 1
    return best


def _match_four_pre_audit_quarters(
    q_dates: list[int],
    q_tl: dict[tuple[Any, ...], _Timeline],
    q_days_by_slot: dict[tuple[str, str, str, int], list[tuple[int, int]]],
    *,
    iss: str,
    scope: str,
    tax: str,
    ann_end: int,
    pre_audit_cutoff: int,
) -> float | None:
    """Match 4 contiguous pre-audit quarters ending near ``ann_end`` for calendar & non-calendar FYs (I2)."""
    if not q_dates:
        return None

    def _q_val(end_d: int) -> float | None:
        return _lookup_pit(q_tl.get((iss, scope, tax, end_d)), pre_audit_cutoff)

    def _is_vis(end_d: int) -> bool:
        return _q_val(end_d) is not None

    q0 = _find_closest_visible_date(q_dates, ann_end - 15, ann_end, ann_end, _is_vis)
    if q0 is None:
        return None
    q1 = _find_closest_visible_date(q_dates, q0 - 120, q0 - 60, q0 - 91, _is_vis)
    if q1 is None:
        return None
    q2 = _find_closest_visible_date(q_dates, q1 - 120, q1 - 60, q1 - 91, _is_vis)
    if q2 is None:
        return None
    q3 = _find_closest_visible_date(q_dates, q2 - 120, q2 - 60, q2 - 91, _is_vis)
    if q3 is None:
        return None
    if q3 <= ann_end - 375 or not (250 <= (q0 - q3) <= 300):
        return None

    q_ends = (q0, q1, q2, q3)
    if len(set(q_ends)) != 4:
        return None

    days_list = [
        _lookup_pit_days(q_days_by_slot.get((iss, scope, tax, qd)), pre_audit_cutoff)
        for qd in q_ends
    ]
    if all(d is not None for d in days_list):
        total_days = sum(d for d in days_list if d is not None)
        if not (350 <= total_days <= 380):
            return None

    total_ni = 0.0
    for qd in q_ends:
        v = _q_val(qd)
        if v is None or not math.isfinite(v):
            return None
        total_ni += v
    return total_ni if math.isfinite(total_ni) else None


def _compute_q4_audit_gap_values(
    period_rows: list[tuple[str | None, str | None, str | None, int | None, int | None, str | None]],
    clean_facts: pl.DataFrame,
) -> list[float | None]:
    """Compute strictly PIT ``q4_audit_ni_downward_gap_to_assets`` for every period row."""
    out: list[float | None] = [None] * len(period_rows)
    ni_facts = clean_facts.filter(pl.col("metric_id") == _M_NI)
    if ni_facts.is_empty():
        return out

    # I1: accept ONLY explicitly AUDITED annuals (or empty audit_status when synthetic facts omit it).
    annual_raw = ni_facts.filter(
        (pl.col("period_type") == "ANNUAL")
        & pl.col("_audit_status").is_in(["AUDITED", ""])
        & (
            pl.col("_period_days").is_null()
            | pl.col("_period_days").is_between(350, 380)
        )
    )
    if annual_raw.is_empty():
        return out

    # Pre-audit quarter NI timelines keyed by (iss, scope, tax, end_day) — ignores calendar fy_start (I2).
    pre_audit_q_raw = ni_facts.filter(
        (pl.col("period_type") == "QUARTER")
        & (pl.col("_audit_status") != "AUDITED")
        & (pl.col("_derivation_method") != DERIVED_Q4_MIX)
        & (
            pl.col("_period_days").is_null()
            | pl.col("_period_days").is_between(80, 100)
        )
    )
    q_tl = _build_slot_timelines(
        pre_audit_q_raw,
        ("issuer_id", "statement_scope", "_tax", "_end_day"),
        prefer_audited=False,
        prefer_direct_derivation=True,
    )
    q_dates_by_key: dict[tuple[str, str, str], list[int]] = {}
    for iss_k, scope_k, tax_k, end_d_k in q_tl:
        q_dates_by_key.setdefault((str(iss_k), str(scope_k), str(tax_k)), []).append(
            int(end_d_k)
        )
    for dlist in q_dates_by_key.values():
        dlist.sort()

    # C1 PIT: keep sorted (avail_day, period_days) per slot so period_days resolves strictly <= pre_audit_cutoff.
    q_days_by_slot: dict[tuple[str, str, str, int], list[tuple[int, int]]] = {}
    if not pre_audit_q_raw.is_empty():
        q_days_df = (
            pre_audit_q_raw.filter(pl.col("_period_days").is_not_null())
            .group_by(
                ["issuer_id", "statement_scope", "_tax", "_end_day", "_avail_day"],
                maintain_order=False,
            )
            .agg(pl.col("_period_days").max().alias("_pd"))
            .sort("_avail_day")
        )
        for iss_d, scope_d, tax_d, end_d, av_d, pd_v in q_days_df.iter_rows():
            q_days_by_slot.setdefault(
                (str(iss_d), str(scope_d), str(tax_d), int(end_d)), []
            ).append((int(av_d), int(pd_v)))

    # First annual availability per (iss, scope, tax, ann_end) among non-null annual filings (I3b).
    first_ann_df = (
        annual_raw.filter(pl.col("value").is_not_null())
        .group_by(["issuer_id", "statement_scope", "_tax", "_end_day"], maintain_order=False)
        .agg(pl.col("_avail_day").min().alias("_first_ann_avail"))
    )
    first_ann_map: dict[tuple[str, str, str, int], int] = {
        (str(i), str(s), str(t), int(e)): int(av)
        for i, s, t, e, av in first_ann_df.iter_rows()
    }

    ann_timelines = _build_slot_timelines(
        annual_raw,
        ("issuer_id", "statement_scope", "_tax", "_end_day"),
        prefer_audited=True,
        prefer_direct_derivation=True,
    )

    # Build annual revision records grouped by (issuer_id, statement_scope):
    # (ann_end, first_ann_avail, ann_avail, tax, ann_ni_or_none, sum_4q_ni_or_none)
    records_by_issuer_scope: dict[
        tuple[str, str],
        list[tuple[int, int, int, str, float | None, float | None]],
    ] = {}
    for (iss_raw, scope_raw, tax_raw, ann_end_raw), timeline in ann_timelines.items():
        iss = str(iss_raw)
        scope = str(scope_raw)
        tax = str(tax_raw)
        ann_end = int(ann_end_raw)
        first_ann_avail = first_ann_map.get((iss, scope, tax, ann_end))
        if first_ann_avail is None:
            continue
        sum_4q = _match_four_pre_audit_quarters(
            q_dates_by_key.get((iss, scope, tax), []),
            q_tl,
            q_days_by_slot,
            iss=iss,
            scope=scope,
            tax=tax,
            ann_end=ann_end,
            pre_audit_cutoff=first_ann_avail - 1,
        )
        bucket = records_by_issuer_scope.setdefault((iss, scope), [])
        tl_entries: Sequence[_TimelineEntry] = (
            [timeline] if isinstance(timeline, tuple) else timeline
        )
        for ann_avail, ann_ni, _ in tl_entries:
            bucket.append((ann_end, first_ann_avail, ann_avail, tax, ann_ni, sum_4q))

    # Build PIT BS_TOTAL_ASSETS timelines (preferring ANNUAL over QUARTER at same end_day).
    assets_facts = clean_facts.filter(
        (pl.col("metric_id") == _M_ASSETS)
        & (pl.col("value").is_null() | (pl.col("value") > 0.0))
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
    assets_taxes_by_is: dict[tuple[str, str], set[str]] = {}
    for iss_a, scope_a, tax_a, end_a in set(assets_ann_tl.keys()) | set(assets_q_tl.keys()):
        is_key = (str(iss_a), str(scope_a))
        t_str = str(tax_a)
        assets_dates_by_key.setdefault((*is_key, t_str), []).append(int(end_a))
        assets_taxes_by_is.setdefault(is_key, set()).add(t_str)
    for dlist in assets_dates_by_key.values():
        dlist.sort()
    assets_taxes_sorted = {k: sorted(v) for k, v in assets_taxes_by_is.items()}

    def _lookup_assets_entry(
        iss: str, scope: str, tax: str, end_d: int, avail_d: int
    ) -> tuple[float, bool] | None:
        entry = _lookup_pit_entry(assets_ann_tl.get((iss, scope, tax, end_d)), avail_d)
        if entry is not None and entry[0] > 0.0:
            return entry
        entry_q = _lookup_pit_entry(assets_q_tl.get((iss, scope, tax, end_d)), avail_d)
        return entry_q if (entry_q is not None and entry_q[0] > 0.0) else None

    def _resolve_avg_assets_at(
        iss: str, scope: str, tax: str, ann_end: int, avail_d: int
    ) -> float | None:
        cur_entry = _lookup_assets_entry(iss, scope, tax, ann_end, avail_d)
        if cur_entry is None or not math.isfinite(cur_entry[0]):
            return None
        a_cur, cur_comp = cur_entry
        same_dates = assets_dates_by_key.get((iss, scope, tax), [])
        prev_end = _find_closest_visible_date(
            same_dates,
            ann_end - 380,
            ann_end - 350,
            ann_end - 365,
            lambda d: _lookup_assets_entry(iss, scope, tax, d, avail_d) is not None,
        )
        a_prev: float | None = None
        if prev_end is not None:
            pe = _lookup_assets_entry(iss, scope, tax, prev_end, avail_d)
            if pe is not None:
                a_prev = pe[0]
        elif cur_comp:
            for other_tax in assets_taxes_sorted.get((iss, scope), ()):
                if other_tax == tax:
                    continue
                o_dates = assets_dates_by_key.get((iss, scope, other_tax), [])

                def _other_tax_vis(d: int, ot: str = other_tax) -> bool:
                    entry = _lookup_assets_entry(iss, scope, ot, d, avail_d)
                    return entry is not None and entry[1]

                cand_d = _find_closest_visible_date(
                    o_dates,
                    ann_end - 380,
                    ann_end - 350,
                    ann_end - 365,
                    _other_tax_vis,
                )
                if cand_d is not None:
                    pe = _lookup_assets_entry(iss, scope, other_tax, cand_d, avail_d)
                    if pe is not None and pe[1]:
                        a_prev = pe[0]
                        break
        avg_assets = (
            0.5 * (a_cur + a_prev)
            if (a_prev is not None and math.isfinite(a_prev) and a_prev > 0.0)
            else a_cur
        )
        return (
            avg_assets
            if (math.isfinite(avg_assets) and avg_assets >= MIN_AVG_ASSETS_VND)
            else None
        )

    for idx, (row_iss, row_scope, _, end_d, avail_d, r_tax) in enumerate(period_rows):
        if row_iss is None or row_scope is None or end_d is None or avail_d is None:
            continue
        recs = records_by_issuer_scope.get((row_iss, row_scope))
        if not recs:
            continue
        best_rank: tuple[int, int, int, str] | None = None
        best_rec: tuple[int, str, float | None, float | None] | None = None
        for ann_end, first_ann_avail, ann_avail, rec_tax, ann_ni, sum_4q in recs:
            if ann_avail > avail_d or ann_end > end_d:
                continue
            # I3b: enforce staleness against BOTH first_ann_avail and ann_end.
            if (
                avail_d - first_ann_avail > Q4_AUDIT_GAP_STALENESS_MAX_DAYS
                or end_d - ann_end > Q4_AUDIT_GAP_STALENESS_MAX_DAYS
            ):
                continue
            # C2: taxonomy match strictly outranks ann_avail; rec_tax breaks ties deterministically.
            cand_rank = (
                ann_end,
                1 if (r_tax is not None and rec_tax == r_tax) else 0,
                ann_avail,
                rec_tax,
            )
            if best_rank is None or cand_rank > best_rank:
                best_rank = cand_rank
                best_rec = (ann_end, rec_tax, ann_ni, sum_4q)

        if best_rec is None:
            continue
        w_ann_end, w_tax, w_ann_ni, w_sum_4q = best_rec
        if w_ann_ni is None or w_sum_4q is None:
            continue
        # I3a: resolve denominator assets PIT at row avail_d (<= a_t), never frozen at ann_avail.
        avg_assets = _resolve_avg_assets_at(row_iss, row_scope, w_tax, w_ann_end, avail_d)
        if avg_assets is None:
            continue
        diff_vnd = w_sum_4q - w_ann_ni
        raw_gap = diff_vnd / avg_assets
        if math.isfinite(raw_gap):
            out[idx] = (
                raw_gap
                if (diff_vnd > _NI_ROUNDING_TOLERANCE_VND and raw_gap > 0.0)
                else 0.0
            )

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


class _DechowPitStore:
    """Taxonomy-isolated, PIT-visible fact store powering ``dechow_f_score_proxy``."""

    def __init__(self, clean_facts: pl.DataFrame) -> None:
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
        self.stock_tl = _build_slot_timelines(
            stock_facts,
            ("issuer_id", "statement_scope", "period_type", "_tax", "_end_day", "metric_id"),
            prefer_audited=False,
            prefer_direct_derivation=False,
        )
        self.flow_tl = _build_slot_timelines(
            flow_facts,
            ("issuer_id", "statement_scope", "period_type", "_tax", "_end_day", "metric_id"),
            prefer_audited=False,
            prefer_direct_derivation=True,
        )

        taxes_map: dict[tuple[str, str, str], set[str]] = {}
        stock_dates: dict[tuple[str, str, str], set[int]] = {}
        flow_dates: dict[tuple[str, str, str], set[int]] = {}
        for iss, scope, ptype, tax, end_d, _ in self.stock_tl:
            s_key = (str(iss), str(scope), str(ptype))
            taxes_map.setdefault(s_key, set()).add(str(tax))
            stock_dates.setdefault(s_key, set()).add(int(end_d))
        for iss, scope, ptype, tax, end_d, _ in self.flow_tl:
            s_key = (str(iss), str(scope), str(ptype))
            taxes_map.setdefault(s_key, set()).add(str(tax))
            flow_dates.setdefault(s_key, set()).add(int(end_d))

        self.taxes_by_series: dict[tuple[str, str, str], list[str]] = {
            k: sorted(v) for k, v in taxes_map.items()
        }
        self.stock_dates_by_series: dict[tuple[str, str, str], list[int]] = {
            k: sorted(v) for k, v in stock_dates.items()
        }
        self.flow_dates_by_series: dict[tuple[str, str, str], list[int]] = {
            k: sorted(v) for k, v in flow_dates.items()
        }

    def is_empty(self) -> bool:
        return not self.stock_tl or not self.flow_tl

    def resolve_row_taxonomy(
        self,
        iss: str,
        scope: str,
        ptype: str,
        end_d: int,
        avail_d: int,
        explicit_tax: str | None,
    ) -> str | None:
        """Resolve exact taxonomy for a period row (falls back to visible taxonomy when unset or null)."""
        if explicit_tax is not None:
            return explicit_tax
        taxes = self.taxes_by_series.get((iss, scope, ptype))
        if not taxes:
            return None
        if "DEFAULT" in taxes and self._stock_entry_same_tax(
            iss, scope, ptype, "DEFAULT", end_d, _M_ASSETS, avail_d
        ) is not None:
            return "DEFAULT"
        for tax in reversed(taxes):
            if (
                self._stock_entry_same_tax(iss, scope, ptype, tax, end_d, _M_ASSETS, avail_d)
                is not None
            ):
                return tax
        return taxes[-1]

    def _stock_entry_same_tax(
        self,
        iss: str,
        scope: str,
        ptype: str,
        tax: str,
        end_d: int,
        metric: str,
        avail_d: int,
    ) -> tuple[float, bool] | None:
        entry = _lookup_pit_entry(
            self.stock_tl.get((iss, scope, ptype, tax, end_d, metric)), avail_d
        )
        if entry is None and ptype == "QUARTER":
            entry = _lookup_pit_entry(
                self.stock_tl.get((iss, scope, "ANNUAL", tax, end_d, metric)), avail_d
            )
        return entry

    def get_stock_entry(
        self,
        iss: str,
        scope: str,
        ptype: str,
        tax: str,
        end_d: int,
        metric: str,
        avail_d: int,
        *,
        allow_cross_tax: bool = False,
        cur_comparable: bool = False,
    ) -> tuple[float, bool] | None:
        """Look up stock fact strictly within ``tax`` (bridging only when both sides are comparable)."""
        entry = self._stock_entry_same_tax(iss, scope, ptype, tax, end_d, metric, avail_d)
        if entry is not None or not (allow_cross_tax and cur_comparable):
            return entry
        for other_tax in self.taxes_by_series.get((iss, scope, ptype), ()):
            if other_tax == tax:
                continue
            cand = self._stock_entry_same_tax(
                iss, scope, ptype, other_tax, end_d, metric, avail_d
            )
            if cand is not None and cand[1]:
                return cand
        return None

    def get_nonneg_stock(
        self,
        iss: str,
        scope: str,
        ptype: str,
        tax: str,
        end_d: int,
        metric: str,
        avail_d: int,
        *,
        allow_cross_tax: bool = False,
        cur_comparable: bool = False,
    ) -> tuple[float, bool] | None:
        entry = self.get_stock_entry(
            iss,
            scope,
            ptype,
            tax,
            end_d,
            metric,
            avail_d,
            allow_cross_tax=allow_cross_tax,
            cur_comparable=cur_comparable,
        )
        if entry is None or not math.isfinite(entry[0]) or entry[0] < 0.0:
            return None
        return entry

    def get_flow_entry(
        self,
        iss: str,
        scope: str,
        ptype: str,
        tax: str,
        end_d: int,
        metric: str,
        avail_d: int,
        *,
        allow_cross_tax: bool = False,
        cur_comparable: bool = False,
    ) -> tuple[float, bool] | None:
        """Look up flow fact strictly within ``tax`` (bridging only when both sides are comparable)."""
        entry = _lookup_pit_entry(
            self.flow_tl.get((iss, scope, ptype, tax, end_d, metric)), avail_d
        )
        if entry is not None or not (allow_cross_tax and cur_comparable):
            return entry
        for other_tax in self.taxes_by_series.get((iss, scope, ptype), ()):
            if other_tax == tax:
                continue
            cand = _lookup_pit_entry(
                self.flow_tl.get((iss, scope, ptype, other_tax, end_d, metric)), avail_d
            )
            if cand is not None and cand[1]:
                return cand
        return None

    def get_inventory_pair(
        self,
        iss: str,
        scope: str,
        ptype: str,
        tax: str,
        end_d: int,
        prev_d: int,
        avail_d: int,
    ) -> tuple[float, float] | None:
        """Resolve inventory at ``t`` and ``t-4`` (service-firm 0.0 fallback when current assets valid)."""
        inv_t_raw = self.get_stock_entry(iss, scope, ptype, tax, end_d, _M_INV, avail_d)
        if inv_t_raw is not None:
            if not math.isfinite(inv_t_raw[0]) or inv_t_raw[0] < 0.0:
                return None
            inv_t, inv_t_comp = inv_t_raw
        else:
            ca_t = self.get_nonneg_stock(iss, scope, ptype, tax, end_d, _M_CUR_ASSETS, avail_d)
            if ca_t is None:
                return None
            inv_t, inv_t_comp = 0.0, ca_t[1]

        inv_p_raw = self.get_stock_entry(
            iss,
            scope,
            ptype,
            tax,
            prev_d,
            _M_INV,
            avail_d,
            allow_cross_tax=True,
            cur_comparable=inv_t_comp,
        )
        if inv_p_raw is not None:
            if not math.isfinite(inv_p_raw[0]) or inv_p_raw[0] < 0.0:
                return None
            inv_p = inv_p_raw[0]
        else:
            ca_p = self.get_nonneg_stock(
                iss,
                scope,
                ptype,
                tax,
                prev_d,
                _M_CUR_ASSETS,
                avail_d,
                allow_cross_tax=True,
                cur_comparable=inv_t_comp,
            )
            if ca_p is None:
                return None
            inv_p = 0.0
        return (inv_t, inv_p)

    def get_consistent_receivables(
        self,
        iss: str,
        scope: str,
        ptype: str,
        tax: str,
        end_d: int,
        prev_d: int,
        stock_dates: list[int],
        avail_d: int,
    ) -> tuple[float, float, float | None] | None:
        """Resolve a consistent receivables metric across ``(t, t-4, optional t-8)`` (I5)."""
        for metric in (_M_REC_TRADE, _M_REC_ST):
            rec_t_e = self.get_nonneg_stock(iss, scope, ptype, tax, end_d, metric, avail_d)
            if rec_t_e is None:
                continue
            rec_t, rec_t_comp = rec_t_e
            rec_p_e = self.get_nonneg_stock(
                iss,
                scope,
                ptype,
                tax,
                prev_d,
                metric,
                avail_d,
                allow_cross_tax=True,
                cur_comparable=rec_t_comp,
            )
            if rec_p_e is None:
                continue
            rec_p, rec_p_comp = rec_p_e
            # C1: find closest visible t-8 date for the SAME receivables metric only.
            def _rec_p2_vis(d: int, m: str = metric, rc: bool = rec_p_comp) -> bool:
                return (
                    self.get_nonneg_stock(
                        iss,
                        scope,
                        ptype,
                        tax,
                        d,
                        m,
                        avail_d,
                        allow_cross_tax=True,
                        cur_comparable=rc,
                    )
                    is not None
                )

            prev2_d = _find_closest_visible_date(
                stock_dates,
                prev_d - 380,
                prev_d - 350,
                prev_d - 365,
                _rec_p2_vis,
            )
            rec_p2: float | None = None
            if prev2_d is not None:
                p2_e = self.get_nonneg_stock(
                    iss,
                    scope,
                    ptype,
                    tax,
                    prev2_d,
                    metric,
                    avail_d,
                    allow_cross_tax=True,
                    cur_comparable=rec_p_comp,
                )
                if p2_e is not None:
                    rec_p2 = p2_e[0]
            return (rec_t, rec_p, rec_p2)
        return None

    def get_flow_ttm(
        self,
        iss: str,
        scope: str,
        ptype: str,
        tax: str,
        end_d: int,
        metric: str,
        avail_d: int,
        *,
        allow_cross_tax_anchor: bool = False,
        anchor_comparable: bool = False,
    ) -> tuple[float, bool] | None:
        """Compute PIT-visible 4Q TTM (or direct ANNUAL) sum with zero future-date shadowing (C1)."""
        anchor = self.get_flow_entry(
            iss,
            scope,
            ptype,
            tax,
            end_d,
            metric,
            avail_d,
            allow_cross_tax=allow_cross_tax_anchor,
            cur_comparable=anchor_comparable,
        )
        if anchor is None or not math.isfinite(anchor[0]):
            return None
        anchor_val, cur_comp = anchor
        if ptype == "ANNUAL":
            return (anchor_val, cur_comp)

        f_dates = self.flow_dates_by_series.get((iss, scope, "QUARTER"))
        if not f_dates:
            return None

        def _q_entry(qd: int) -> tuple[float, bool] | None:
            return self.get_flow_entry(
                iss,
                scope,
                "QUARTER",
                tax,
                qd,
                metric,
                avail_d,
                allow_cross_tax=True,
                cur_comparable=cur_comp,
            )

        def _is_vis(qd: int) -> bool:
            e = _q_entry(qd)
            return e is not None and math.isfinite(e[0])

        q1 = _find_closest_visible_date(f_dates, end_d - 100, end_d - 80, end_d - 91, _is_vis)
        if q1 is None:
            return None
        q2 = _find_closest_visible_date(f_dates, q1 - 100, q1 - 80, q1 - 91, _is_vis)
        if q2 is None:
            return None
        q3 = _find_closest_visible_date(f_dates, q2 - 100, q2 - 80, q2 - 91, _is_vis)
        if q3 is None or not (260 <= (end_d - q3) <= 290):
            return None

        total = anchor_val
        all_comp = cur_comp
        for qd in (q1, q2, q3):
            qe = _q_entry(qd)
            if qe is None or not math.isfinite(qe[0]):
                return None
            total += qe[0]
            all_comp = all_comp and qe[1]
        return (total, all_comp) if math.isfinite(total) else None

    def compute_row(
        self,
        iss: str,
        scope: str,
        ptype: str,
        end_d: int,
        avail_d: int,
        explicit_tax: str | None,
    ) -> float | None:
        """Compute strictly PIT ``dechow_f_score_proxy`` for one period row."""
        row_tax = self.resolve_row_taxonomy(
            iss, scope, ptype, end_d, avail_d, explicit_tax
        )
        if row_tax is None:
            return None

        assets_t_e = self.get_stock_entry(iss, scope, ptype, row_tax, end_d, _M_ASSETS, avail_d)
        if assets_t_e is None or not math.isfinite(assets_t_e[0]) or assets_t_e[0] <= 0.0:
            return None
        assets_t, assets_t_comp = assets_t_e

        stock_dates = self.stock_dates_by_series.get((iss, scope, ptype))
        if not stock_dates:
            return None
        # C1: only consider prior-year dates with visible positive BS_TOTAL_ASSETS.
        prev_d = _find_closest_visible_date(
            stock_dates,
            end_d - 380,
            end_d - 350,
            end_d - 365,
            lambda d: (
                (
                    e := self.get_stock_entry(
                        iss,
                        scope,
                        ptype,
                        row_tax,
                        d,
                        _M_ASSETS,
                        avail_d,
                        allow_cross_tax=True,
                        cur_comparable=assets_t_comp,
                    )
                )
                is not None
                and math.isfinite(e[0])
                and e[0] > 0.0
            ),
        )
        if prev_d is None:
            return None
        assets_p_e = self.get_stock_entry(
            iss,
            scope,
            ptype,
            row_tax,
            prev_d,
            _M_ASSETS,
            avail_d,
            allow_cross_tax=True,
            cur_comparable=assets_t_comp,
        )
        if assets_p_e is None or not math.isfinite(assets_p_e[0]) or assets_p_e[0] <= 0.0:
            return None
        assets_p, assets_p_comp = assets_p_e

        avg_assets_t = 0.5 * (assets_t + assets_p)
        if not (math.isfinite(avg_assets_t) and avg_assets_t >= MIN_AVG_ASSETS_VND):
            return None

        # Core stocks at t and t-4
        cash_t_e = self.get_nonneg_stock(iss, scope, ptype, row_tax, end_d, _M_CASH, avail_d)
        liab_t_e = self.get_nonneg_stock(iss, scope, ptype, row_tax, end_d, _M_LIAB, avail_d)
        ppe_t_e = self.get_nonneg_stock(
            iss, scope, ptype, row_tax, end_d, _M_PPE_FIXED, avail_d
        ) or self.get_nonneg_stock(iss, scope, ptype, row_tax, end_d, _M_PPE_TANG, avail_d)
        if cash_t_e is None or liab_t_e is None or ppe_t_e is None:
            return None
        cash_t, cash_t_comp = cash_t_e
        liab_t, liab_t_comp = liab_t_e
        ppe_t = ppe_t_e[0]

        cash_p_e = self.get_nonneg_stock(
            iss,
            scope,
            ptype,
            row_tax,
            prev_d,
            _M_CASH,
            avail_d,
            allow_cross_tax=True,
            cur_comparable=cash_t_comp,
        )
        liab_p_e = self.get_nonneg_stock(
            iss,
            scope,
            ptype,
            row_tax,
            prev_d,
            _M_LIAB,
            avail_d,
            allow_cross_tax=True,
            cur_comparable=liab_t_comp,
        )
        inv_pair = self.get_inventory_pair(iss, scope, ptype, row_tax, end_d, prev_d, avail_d)
        rec_triple = self.get_consistent_receivables(
            iss, scope, ptype, row_tax, end_d, prev_d, stock_dates, avail_d
        )
        if cash_p_e is None or liab_p_e is None or inv_pair is None or rec_triple is None:
            return None
        cash_p = cash_p_e[0]
        liab_p = liab_p_e[0]
        inv_t, inv_p = inv_pair
        rec_t, rec_p, rec_p2 = rec_triple

        # M2: reject corrupt BS where ppe + cash > assets (soft_assets < 0)
        soft_assets = (assets_t - ppe_t - cash_t) / assets_t
        if not math.isfinite(soft_assets) or soft_assets < 0.0:
            return None

        # Prior average assets for ch_roa (C1: only visible positive t-8 assets)
        prev2_assets_d = _find_closest_visible_date(
            stock_dates,
            prev_d - 380,
            prev_d - 350,
            prev_d - 365,
            lambda d: (
                (
                    e := self.get_stock_entry(
                        iss,
                        scope,
                        ptype,
                        row_tax,
                        d,
                        _M_ASSETS,
                        avail_d,
                        allow_cross_tax=True,
                        cur_comparable=assets_p_comp,
                    )
                )
                is not None
                and math.isfinite(e[0])
                and e[0] > 0.0
            ),
        )
        assets_p2: float | None = None
        if prev2_assets_d is not None:
            p2_e = self.get_stock_entry(
                iss,
                scope,
                ptype,
                row_tax,
                prev2_assets_d,
                _M_ASSETS,
                avail_d,
                allow_cross_tax=True,
                cur_comparable=assets_p_comp,
            )
            if p2_e is not None and math.isfinite(p2_e[0]) and p2_e[0] > 0.0:
                assets_p2 = p2_e[0]
        avg_assets_p = 0.5 * (assets_p + assets_p2) if assets_p2 is not None else assets_p
        if not (math.isfinite(avg_assets_p) and avg_assets_p >= MIN_AVG_ASSETS_VND):
            return None

        # Flows (TTM for QUARTER, direct for ANNUAL) strictly PIT <= avail_d
        rev_t_e = self.get_flow_ttm(iss, scope, ptype, row_tax, end_d, _M_REV, avail_d)
        ni_t_e = self.get_flow_ttm(iss, scope, ptype, row_tax, end_d, _M_NI, avail_d)
        if rev_t_e is None or ni_t_e is None:
            return None
        rev_t, rev_t_comp = rev_t_e
        ni_t, ni_t_comp = ni_t_e

        rev_p_e = self.get_flow_ttm(
            iss,
            scope,
            ptype,
            row_tax,
            prev_d,
            _M_REV,
            avail_d,
            allow_cross_tax_anchor=True,
            anchor_comparable=rev_t_comp,
        )
        ni_p_e = self.get_flow_ttm(
            iss,
            scope,
            ptype,
            row_tax,
            prev_d,
            _M_NI,
            avail_d,
            allow_cross_tax_anchor=True,
            anchor_comparable=ni_t_comp,
        )
        if rev_p_e is None or ni_p_e is None:
            return None
        rev_p = rev_p_e[0]
        ni_p = ni_p_e[0]

        # 6 core Dechow et al. (2011) Model 1 continuous components
        rsst_acc = ((assets_t - cash_t - liab_t) - (assets_p - cash_p - liab_p)) / avg_assets_t
        ch_rec = (rec_t - rec_p) / avg_assets_t
        ch_inv = (inv_t - inv_p) / avg_assets_t

        cash_sales_t = rev_t - (rec_t - rec_p)
        cash_sales_p = rev_p - (rec_p - rec_p2) if rec_p2 is not None else rev_p
        if (
            not (math.isfinite(cash_sales_t) and math.isfinite(cash_sales_p))
            or abs(cash_sales_p) < MIN_CASH_SALES_DENOM_VND
        ):
            return None
        ch_cs_raw = (cash_sales_t - cash_sales_p) / abs(cash_sales_p)
        if not math.isfinite(ch_cs_raw):
            return None
        ch_cs = max(-CH_CS_CLIP_ABS, min(CH_CS_CLIP_ABS, ch_cs_raw))
        ch_roa = (ni_t / avg_assets_t) - (ni_p / avg_assets_p)

        if not (
            math.isfinite(rsst_acc)
            and math.isfinite(ch_rec)
            and math.isfinite(ch_inv)
            and math.isfinite(ch_roa)
        ):
            return None

        # I6 (Ruling R17): ISSUE = 1 on equity issuance or long-term debt increase only.
        # VAS B03-DN Code 33 (CF_PROCEEDS_FROM_BORROWINGS) is excluded (ST working-capital rollovers).
        shares_t_e = self.get_nonneg_stock(iss, scope, ptype, row_tax, end_d, _M_SHARES, avail_d)
        shares_p_e = (
            self.get_nonneg_stock(
                iss,
                scope,
                ptype,
                row_tax,
                prev_d,
                _M_SHARES,
                avail_d,
                allow_cross_tax=True,
                cur_comparable=shares_t_e[1],
            )
            if shares_t_e is not None
            else None
        )
        lt_debt_t_e = self.get_nonneg_stock(iss, scope, ptype, row_tax, end_d, _M_LT_DEBT, avail_d)
        lt_debt_p_e = (
            self.get_nonneg_stock(
                iss,
                scope,
                ptype,
                row_tax,
                prev_d,
                _M_LT_DEBT,
                avail_d,
                allow_cross_tax=True,
                cur_comparable=lt_debt_t_e[1],
            )
            if lt_debt_t_e is not None
            else None
        )
        cf_eq_e = self.get_flow_ttm(iss, scope, ptype, row_tax, end_d, _M_CF_EQ, avail_d)

        issued = (
            (
                shares_t_e is not None
                and shares_p_e is not None
                and shares_t_e[0] > shares_p_e[0] * 1.001
            )
            or (cf_eq_e is not None and math.isfinite(cf_eq_e[0]) and cf_eq_e[0] > 0.0)
            or (
                lt_debt_t_e is not None
                and lt_debt_p_e is not None
                and lt_debt_t_e[0] > lt_debt_p_e[0] * 1.05
            )
        )
        issue = 1.0 if issued else 0.0

        return _stable_dechow_f_score(
            rsst_acc=rsst_acc,
            ch_rec=ch_rec,
            ch_inv=ch_inv,
            soft_assets=soft_assets,
            ch_cs=ch_cs,
            ch_roa=ch_roa,
            issue=issue,
        )


def _compute_dechow_f_score_values(
    period_rows: list[tuple[str | None, str | None, str | None, int | None, int | None, str | None]],
    clean_facts: pl.DataFrame,
) -> list[float | None]:
    """Compute strictly PIT ``dechow_f_score_proxy`` (Dechow 2011 Model 1) for every row."""
    out: list[float | None] = [None] * len(period_rows)
    if clean_facts.is_empty():
        return out
    store = _DechowPitStore(clean_facts)
    if store.is_empty():
        return out

    for idx, (iss, scope, ptype, end_d, avail_d, r_tax) in enumerate(period_rows):
        if (
            iss is None
            or scope is None
            or ptype not in ("QUARTER", "ANNUAL")
            or end_d is None
            or avail_d is None
        ):
            continue
        out[idx] = store.compute_row(iss, scope, ptype, end_d, avail_d, r_tax)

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
      ``build_distress_targets``), if required columns are missing or fail schema coercion, or
      if ``statutory_delay_days < 0``.
    - Filters ``facts`` strictly to ``effective_available_at <= as_of`` (and
      ``period_end_date <= as_of``) when ``as_of`` is provided, excluding
      ``revision_reason == "RESTATED_REGIME_CHANGE"``.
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

    # Validate & extract period keys up front so malformed period dates always fail closed (M1).
    period_rows = _extract_period_keys(base, available_date_col=available_date_col)
    issuer_ids = sorted({r[0] for r in period_rows if r[0]})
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

    q4_gap_vals = _compute_q4_audit_gap_values(period_rows, clean_facts)
    dechow_vals = _compute_dechow_f_score_values(period_rows, clean_facts)

    return base.with_columns(
        pl.Series("q4_audit_ni_downward_gap_to_assets", q4_gap_vals, dtype=pl.Float64),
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
