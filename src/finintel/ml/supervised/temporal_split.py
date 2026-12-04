"""Leakage-safe temporal splits and PIT-symmetric peer Z-scores for distress labels.

Verified Sources:
    improve_ML_docs/01_SPEC_ML_IMPROVEMENT_V1.md (Guardrail G1, PIT temporal splits).
    Shumway, T. (2001). "Forecasting Bankruptcy More Accurately: A Simple Hazard Model."
        The Journal of Business, Vol. 74, No. 1, pp. 101-124.
    Falkenstein, E., Boral, A., & Carty, L. V. (2000). "RiskCalc For Private Companies:
        Moody's Default Model." Moody's Investors Service Global Credit Research.
    Every pre-validation or pre-test training label must have become available by
    that boundary, independent of its target quarter, pre-boundary features must
    not absorb post-boundary filing restatements, and peer Z-scores must be
    computed strictly within each fold's PIT cutoff with symmetric cohort logic.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, timedelta
from typing import Literal

import numpy as np
import polars as pl

from finintel.analytics.comparisons import benchmark_ratios
from finintel.analytics.disclosure_signals import (
    DISCLOSURE_SIGNAL_FEATURES,
    attach_pit_disclosure_signals,
)
from finintel.analytics.forensic_proxies import (
    FORENSIC_PROXY_FEATURES,
    attach_pit_q4_audit_adjustment_and_fscore,
)
from finintel.analytics.intermediates import prepare_periods
from finintel.analytics.market_signals import (
    MARKET_SIGNAL_FEATURES,
    attach_pit_market_signals,
)
from finintel.analytics.merton_dtd import attach_merton_dtd_to_periods
from finintel.analytics.ratios import calculate_ratios
from finintel.exceptions import ContractViolationError
from finintel.ml.classical_scores import add_classical_scores
from finintel.ml.supervised.target import build_distress_targets, resolve_target_mode

PeerStandardizationMode = Literal["PIT_ICB", "PIT_REGIME_SYMMETRIC"]
_PIT_ICB_COVERAGE_THRESHOLD = 0.80
# B-06: Q4 statement publication + audit window under TT96 for all quarters
# < test_end. Historical test-fold features are materialized at
# min(as_of, test_end + this delay) so later-year ICB snapshots, restatements,
# and cross-provider records can never leak into a fold.
TEST_FEATURE_CUTOFF_DELAY_DAYS = 120
SECTOR_RAW_TO_Z: dict[str, str] = {
    "cash_conversion_cycle": "sector_z_cash_conversion_cycle",
    "asset_turnover": "sector_z_asset_turnover",
    "debt_to_equity": "sector_z_debt_to_equity",
    "ebit_margin": "sector_z_ebit_margin",
}
SECTOR_Z_RAW_METRICS: tuple[str, ...] = tuple(SECTOR_RAW_TO_Z.keys())


def _pit_icb_coverage(frame: pl.DataFrame) -> float:
    """Compute fraction of rows with PIT-visible ICB Level 2 or Level 3 classification."""
    if frame.is_empty():
        return 0.0
    exprs: list[pl.Expr] = []
    for col_name in ("icb_code_level2", "icb_code_level3"):
        if col_name in frame.columns:
            exprs.append(
                pl.col(col_name).is_not_null()
                & (pl.col(col_name).cast(pl.String).str.strip_chars() != "")
            )
    if not exprs:
        return 0.0
    visible = pl.any_horizontal(*exprs)
    mean_val = frame.select(visible.cast(pl.Float64).mean()).item()
    return float(mean_val) if mean_val is not None else 0.0


def resolve_peer_standardization_mode(
    train: pl.DataFrame,
    validation: pl.DataFrame | None = None,
) -> PeerStandardizationMode:
    """Select PIT_ICB when PIT-visible ICB coverage >= 80% on train (and validation if provided)."""
    train_cov = _pit_icb_coverage(train)
    if validation is None:
        return (
            "PIT_ICB"
            if train_cov >= _PIT_ICB_COVERAGE_THRESHOLD
            else "PIT_REGIME_SYMMETRIC"
        )
    valid_cov = _pit_icb_coverage(validation)
    if (
        train_cov >= _PIT_ICB_COVERAGE_THRESHOLD
        and valid_cov >= _PIT_ICB_COVERAGE_THRESHOLD
    ):
        return "PIT_ICB"
    return "PIT_REGIME_SYMMETRIC"


def _quantiles_after_removal(
    sorted_arr: np.ndarray, remove_pos: int
) -> tuple[float, float, float]:
    """Exact (q25, median, q75) of ``sorted_arr`` with the element at ``remove_pos`` dropped.

    Reproduces ``np.quantile(..., method="linear")`` on the shortened array with O(1) index
    arithmetic: the shortened array S' satisfies S'[j] = S[j] for j < remove_pos and S[j+1]
    otherwise, so each linear-interpolation quantile reads at most two neighbours. This keeps
    the per-row cost O(1) after the per-date-group sort (overall O(N log N)-ish), instead of
    re-running np.quantile over the whole pool for every row.

    Precondition: ``sorted_arr`` has at least 2 elements, so at least one element
    remains after removal; raises ``ValueError`` otherwise (quantiles of an empty
    array are undefined).
    """
    if sorted_arr.size < 2:
        raise ValueError(
            "_quantiles_after_removal requires a pool of at least 2 elements "
            f"(got {sorted_arr.size}); the shortened array would be empty and "
            "quantiles are undefined."
        )
    m = sorted_arr.size - 1
    if m == 1:
        only = float(sorted_arr[0] if remove_pos == 1 else sorted_arr[1])
        return only, only, only

    def _at(j: int) -> float:
        return float(sorted_arr[j] if j < remove_pos else sorted_arr[j + 1])

    def _q(p: float) -> float:
        pos = p * (m - 1)
        i = int(pos)
        frac = pos - i
        if frac == 0.0:
            return _at(i)
        lo = _at(i)
        return lo + frac * (_at(i + 1) - lo)

    return _q(0.25), _q(0.50), _q(0.75)


def _compute_leave_one_out_z(value: float, pool_sorted: np.ndarray) -> float | None:
    """Robust z of ``value`` against ``pool_sorted`` excluding one occurrence of ``value`` (B-07).

    ``pool_sorted`` is the sorted peer pool INCLUDING the row's own value; exactly one
    occurrence is removed (the row's own contribution) before the median/IQR are computed,
    so a same-day peer's z never depends on the row itself. Returns None when the
    leave-one-out pool is empty (lone filer: no peers at all). Raises
    ``ContractViolationError`` if ``value`` is not in the pool -- the caller contract
    requires the row to have contributed its value; silently computing the full-pool
    (self-included) z would be B-07's exact failure mode. Scale and clip match the
    pre-B-07 formula: ``max((q75 - q25) * 0.7413011, 1e-6)``, clipped to [-5, 5].
    """
    if pool_sorted.size == 0:
        return None
    pos = int(np.searchsorted(pool_sorted, value, side="left"))
    if pos < pool_sorted.size and pool_sorted[pos] == value:
        remove_pos = pos
    else:
        raise ContractViolationError(
            "_compute_leave_one_out_z: value not in pool -- caller contract "
            "violated (the row's own value must be in the pool)"
        )
    loo_size = pool_sorted.size - 1
    if loo_size == 0:
        return None
    q25, med, q75 = _quantiles_after_removal(pool_sorted, remove_pos)
    scale = max(float(q75 - q25) * 0.7413011, 1e-6)
    return float(np.clip((value - float(med)) / scale, -5.0, 5.0))


def _compute_pit_sector_z_by_availability(
    base_frame: pl.DataFrame,
    *,
    mode: PeerStandardizationMode,
) -> pl.DataFrame:
    """Compute ``sector_z_*`` using only peers with ``_period_available_at <= row._period_available_at`` (P2-10).

    B-07: within one availability date the peer pool is leave-one-out -- a row's own value is
    removed from the pool before its z is computed, so same-day peers cannot contaminate each
    other and a lone filer (empty pool) gets None instead of 0.0. Pools are kept per cohort
    partition (regime/scope/period_type/period_end_date/fiscal_year/fiscal_quarter, ~685 issuers
    per quarter) and sorted once per date group; each row's z then costs O(log P) searchsorted
    plus O(1) index arithmetic in _compute_leave_one_out_z -- never an O(N^2) scan over the
    full panel.
    """
    cohort_cols = [
        col
        for col in (
            "accounting_regime",
            "statement_scope",
            "period_type",
            "period_end_date",
            "fiscal_year",
            "fiscal_quarter",
        )
        if col in base_frame.columns
    ]
    n_rows = base_frame.height
    z_arrays: dict[str, list[float | None]] = {
        z_name: [None] * n_rows for z_name in SECTOR_RAW_TO_Z.values()
    }
    icb3_col = (
        base_frame["icb_code_level3"].cast(pl.String).to_list()
        if mode == "PIT_ICB" and "icb_code_level3" in base_frame.columns
        else [None] * n_rows
    )
    icb2_col = (
        base_frame["icb_code_level2"].cast(pl.String).to_list()
        if mode == "PIT_ICB" and "icb_code_level2" in base_frame.columns
        else [None] * n_rows
    )

    staged = base_frame.with_row_index("_row_idx")
    raw_cols = {
        raw_name: [
            float(v)
            if v is not None and isinstance(v, (int, float)) and np.isfinite(float(v))
            else None
            for v in base_frame[raw_name].to_list()
        ]
        for raw_name in SECTOR_Z_RAW_METRICS
    }

    valid_avail = staged.filter(pl.col("_period_available_at").is_not_null())
    partitions = (
        valid_avail.partition_by(cohort_cols, maintain_order=False)
        if cohort_cols
        else [valid_avail]
    )

    for sub in partitions:
        sub_sorted = sub.sort(["_period_available_at", "_row_idx"])
        dates_list = sub_sorted["_period_available_at"].to_list()
        idxs_list = sub_sorted["_row_idx"].to_list()
        m_len = len(idxs_list)
        for raw_name, z_name in SECTOR_RAW_TO_Z.items():
            vals_for_metric = raw_cols[raw_name]
            # Sorted prior pools (rows with an EARLIER availability date only).
            prior_all = np.empty(0, dtype=np.float64)
            prior_icb2: dict[str, np.ndarray] = {}
            prior_icb3: dict[str, np.ndarray] = {}
            pos = 0
            while pos < m_len:
                cur_d = dates_list[pos]
                end = pos
                while end < m_len and dates_list[end] == cur_d:
                    end += 1
                # Full pools for this date group = prior rows + today's rows.
                # The row's own value is removed per row by _compute_leave_one_out_z.
                day_vals = [
                    vals_for_metric[int(idxs_list[k])]
                    for k in range(pos, end)
                    if vals_for_metric[int(idxs_list[k])] is not None
                ]
                full_all = np.sort(
                    np.concatenate([prior_all, np.asarray(day_vals, dtype=np.float64)])
                    if day_vals
                    else prior_all
                )
                full_icb2: dict[str, np.ndarray] = {}
                full_icb3: dict[str, np.ndarray] = {}
                if mode == "PIT_ICB":
                    for col, prior, full in (
                        (icb2_col, prior_icb2, full_icb2),
                        (icb3_col, prior_icb3, full_icb3),
                    ):
                        day_by_code: dict[str, list[float]] = {}
                        for k in range(pos, end):
                            r_idx = int(idxs_list[k])
                            v = vals_for_metric[r_idx]
                            if v is None:
                                continue
                            code = col[r_idx]
                            if isinstance(code, str) and code.strip():
                                day_by_code.setdefault(code, []).append(v)
                        for code, vals in day_by_code.items():
                            base = prior.get(code, np.empty(0, dtype=np.float64))
                            full[code] = np.sort(
                                np.concatenate(
                                    [base, np.asarray(vals, dtype=np.float64)]
                                )
                            )
                for k in range(pos, end):
                    r_idx = int(idxs_list[k])
                    v = vals_for_metric[r_idx]
                    if v is None:
                        continue
                    z: float | None = None
                    if mode == "PIT_ICB":
                        c3 = icb3_col[r_idx]
                        # Thresholds apply to the LEAVE-ONE-OUT pool (peers only):
                        # the row itself does not count toward the >= 8 / >= 5 minimum.
                        if (
                            isinstance(c3, str)
                            and c3.strip()
                            and len(full_icb3.get(c3, ())) - 1 >= 8
                        ):
                            z = _compute_leave_one_out_z(v, full_icb3[c3])
                        else:
                            c2 = icb2_col[r_idx]
                            if (
                                isinstance(c2, str)
                                and c2.strip()
                                and len(full_icb2.get(c2, ())) - 1 >= 5
                            ):
                                z = _compute_leave_one_out_z(v, full_icb2[c2])
                    if z is None:
                        z = _compute_leave_one_out_z(v, full_all)
                    z_arrays[z_name][r_idx] = z
                prior_all = full_all
                # NB: update, not replace -- codes with prior rows but no rows today
                # must stay in the prior pool.
                prior_icb2.update(full_icb2)
                prior_icb3.update(full_icb3)
                pos = end

    return base_frame.with_columns(
        *(
            pl.Series(z_name, z_arrays[z_name], dtype=pl.Float64)
            for z_name in SECTOR_RAW_TO_Z.values()
        )
    )


def attach_pit_sector_z_features(
    frame: pl.DataFrame,
    *,
    mode: PeerStandardizationMode = "PIT_REGIME_SYMMETRIC",
) -> pl.DataFrame:
    """Compute the 4 sector_z_* features strictly within the provided PIT snapshot slice."""
    existing_z = [col for col in SECTOR_RAW_TO_Z.values() if col in frame.columns]
    base_frame = frame.drop(*existing_z) if existing_z else frame
    if base_frame.is_empty() or (set(SECTOR_Z_RAW_METRICS) - set(base_frame.columns)):
        return base_frame.with_columns(
            *(
                pl.lit(None, dtype=pl.Float64).alias(z_col)
                for z_col in SECTOR_RAW_TO_Z.values()
            )
        )

    if (
        "_period_available_at" in base_frame.columns
        and base_frame["_period_available_at"].null_count() < base_frame.height
        and {"accounting_regime", "statement_scope", "period_type", "period_end_date"}
        <= set(base_frame.columns)
    ):
        return _compute_pit_sector_z_by_availability(base_frame, mode=mode)

    if mode == "PIT_REGIME_SYMMETRIC":
        bench_input = base_frame.with_columns(
            pl.lit(None, dtype=pl.String).alias("icb_code_level2"),
            pl.lit(None, dtype=pl.String).alias("icb_code_level3"),
        )
    else:
        bench_input = base_frame.with_columns(
            *(
                pl.col(col_name).cast(pl.String)
                if col_name in base_frame.columns
                else pl.lit(None, dtype=pl.String).alias(col_name)
                for col_name in ("icb_code_level2", "icb_code_level3")
            )
        )

    benchmarks = benchmark_ratios(bench_input, metrics=SECTOR_Z_RAW_METRICS)
    join_keys = [
        "issuer_id",
        "accounting_regime",
        "statement_scope",
        "period_type",
        "period_end_date",
    ]
    result = base_frame
    for raw_name, z_name in SECTOR_RAW_TO_Z.items():
        metric_slice = benchmarks.filter(
            pl.col("metric_or_ratio_name") == raw_name
        ).select(
            *join_keys,
            pl.col("robust_z_score").cast(pl.Float64).alias(z_name),
        )
        result = result.join(
            metric_slice,
            on=join_keys,
            how="left",
            validate="1:1",
        )
    return result


def purged_walk_forward_split(
    samples: pl.DataFrame,
    *,
    validation_start: date,
    test_start: date,
    require_exact_filing: bool = False,
) -> dict[str, pl.DataFrame]:
    """Split by observation time and purge labels unavailable at each boundary.

    Training rows precede validation and have labels known by validation start.
    Validation rows lie before test start and have labels known by test start.
    Test rows begin at test start; their future labels may become available later.
    Null targets are excluded from all model-fitting/evaluation folds. When
    ``require_exact_filing`` is enabled (Guardrail G1), both feature and label
    provenance must come exclusively from ``EXACT_FILING`` disclosures.
    """
    required = {
        "period_end_date",
        "label_available_at",
        "distress_target",
        "_period_available_at",
    }
    if require_exact_filing:
        required.add("_exact_filing_basis")
    missing = required - set(samples.columns)
    if missing:
        raise ContractViolationError(
            f"Temporal split input is missing columns: {sorted(missing)}"
        )
    if validation_start >= test_start:
        raise ContractViolationError("Validation start must precede test start.")
    if samples.filter(
        pl.col("distress_target").is_not_null() & pl.col("label_available_at").is_null()
    ).height:
        raise ContractViolationError(
            "Labeled samples require a non-null label_available_at."
        )
    observation = pl.col("period_end_date").cast(pl.Date)
    label_time = pl.col("label_available_at").cast(pl.Date)
    feature_time = pl.col("_period_available_at").cast(pl.Date)
    labeled = pl.col("distress_target").is_not_null()
    if require_exact_filing:
        exact_guard = pl.col("_exact_filing_basis").fill_null(False)
        if "_label_exact_filing_basis" in samples.columns:
            exact_guard = exact_guard & pl.col("_label_exact_filing_basis").fill_null(
                False
            )
        labeled = labeled & exact_guard

    train = samples.filter(
        labeled
        & (observation < validation_start)
        & label_time.is_not_null()
        & (label_time <= validation_start)
        & feature_time.is_not_null()
        & (feature_time <= validation_start)
    )
    validation = samples.filter(
        labeled
        & (observation >= validation_start)
        & (observation < test_start)
        & label_time.is_not_null()
        & (label_time <= test_start)
        & feature_time.is_not_null()
        & (feature_time <= test_start)
    )
    test = samples.filter(labeled & (observation >= test_start))
    return {"train": train, "validation": validation, "test": test}


def purged_two_way_split(
    samples: pl.DataFrame,
    *,
    test_start: date,
    test_end: date | None = None,
    require_exact_filing: bool = False,
) -> dict[str, pl.DataFrame]:
    """Split into 2-way (Train_OOF -> Test) purging labels unavailable by ``test_start`` (B-02).

    Training rows precede ``test_start`` and satisfy BOTH ``_period_available_at <= test_start``
    and ``label_available_at <= test_start`` (under Mode B, symmetrically ``a_t + 365d <= test_start``
    for both ``y = 1`` and ``y = 0``). Test rows satisfy ``period_end_date >= test_start``
    (and ``< test_end`` when ``test_end`` is provided).
    """
    required = {
        "period_end_date",
        "label_available_at",
        "distress_target",
        "_period_available_at",
    }
    if require_exact_filing:
        required.add("_exact_filing_basis")
    missing = required - set(samples.columns)
    if missing:
        raise ContractViolationError(
            f"Temporal split input is missing columns: {sorted(missing)}"
        )
    if test_end is not None and test_start >= test_end:
        raise ContractViolationError("test_start must precede test_end.")
    if samples.filter(
        pl.col("distress_target").is_not_null() & pl.col("label_available_at").is_null()
    ).height:
        raise ContractViolationError(
            "Labeled samples require a non-null label_available_at."
        )
    observation = pl.col("period_end_date").cast(pl.Date)
    label_time = pl.col("label_available_at").cast(pl.Date)
    feature_time = pl.col("_period_available_at").cast(pl.Date)
    labeled = pl.col("distress_target").is_not_null()
    if require_exact_filing:
        exact_guard = pl.col("_exact_filing_basis").fill_null(False)
        if "_label_exact_filing_basis" in samples.columns:
            exact_guard = exact_guard & pl.col("_label_exact_filing_basis").fill_null(
                False
            )
        labeled = labeled & exact_guard

    train = samples.filter(
        labeled
        & (observation < test_start)
        & label_time.is_not_null()
        & (label_time <= test_start)
        & feature_time.is_not_null()
        & (feature_time <= test_start)
    )
    test_expr = labeled & (observation >= test_start)
    if test_end is not None:
        test_expr = test_expr & (observation < test_end)
    test = samples.filter(test_expr)
    return {"train": train, "test": test}


def build_pit_two_way_split(
    facts: pl.DataFrame,
    issuers: pl.DataFrame,
    *,
    test_start: date,
    as_of: date,
    test_end: date | None = None,
    require_exact_filing: bool = True,
    statement_scope: str = "CONSOLIDATED",
    taxonomy_version: str | None = "VAS_TT200_2014",
    target_mode: str | None = None,
    regulatory_events: pl.DataFrame | None = None,
    precomputed_as_of_scored: pl.DataFrame | None = None,
    statutory_delay_days: int = 0,
    market_prices: pl.DataFrame | None = None,
    leading_disclosure_events: pl.DataFrame | None = None,
    include_forensic_proxies: bool = False,
) -> dict[str, pl.DataFrame]:
    """Construct a 2-way PIT split (Train_OOF at ``test_start`` -> Test at ``as_of``) (B-02).

    B-06: test FEATURES are materialized at ``test_feature_cutoff = min(as_of, test_end + 120d)``
    when ``test_end`` is set (``as_of`` otherwise), so a historical fold never sees ICB snapshots,
    restatements, or cross-provider records published after the fold's cutoff; test LABELS still
    use ``as_of`` (12-month horizon kept). A precomputed as-of scored frame cannot be un-leaked,
    so it is ignored for the test split when ``test_end`` is set and the test features are
    re-materialized from facts at the cutoff instead.
    """
    if test_start > as_of:
        raise ContractViolationError("Test start must not exceed the PIT as_of date.")
    if test_end is not None and test_start >= test_end:
        raise ContractViolationError("test_start must precede test_end.")
    resolved_target_mode = resolve_target_mode(target_mode, regulatory_events)

    def _materialize_at(
        cutoff: date,
        *,
        label_as_of: date | None = None,
        precomputed_scored: pl.DataFrame | None = None,
    ) -> pl.DataFrame:
        """Materialize features at ``cutoff`` and labels at ``label_as_of`` (default: ``cutoff``)."""
        # F1: a precomputed frame that already ran attach_merton_dtd_to_periods has
        # forward-advanced weekend/holiday _period_available_at dates; re-materialize
        # cleanly from facts so disclosure & market signals run BEFORE Merton DTD.
        merton_without_market = (
            precomputed_scored is not None
            and market_prices is not None
            and "merton_dtd" in precomputed_scored.columns
            and not set(MARKET_SIGNAL_FEATURES).issubset(precomputed_scored.columns)
        )
        merton_without_disclosure = (
            precomputed_scored is not None
            and leading_disclosure_events is not None
            and "merton_dtd" in precomputed_scored.columns
            and not set(DISCLOSURE_SIGNAL_FEATURES).issubset(precomputed_scored.columns)
        )
        merton_without_forensic = (
            precomputed_scored is not None
            and include_forensic_proxies
            and "merton_dtd" in precomputed_scored.columns
            and not set(FORENSIC_PROXY_FEATURES).issubset(precomputed_scored.columns)
        )
        if (
            precomputed_scored is not None
            and not merton_without_market
            and not merton_without_disclosure
            and not merton_without_forensic
        ):
            scored = precomputed_scored
        else:
            periods = prepare_periods(
                facts,
                issuers,
                as_of=cutoff,
                include_ml_inputs=True,
                statutory_delay_days=statutory_delay_days,
            )
            scored = add_classical_scores(calculate_ratios(periods))
        if include_forensic_proxies and not set(FORENSIC_PROXY_FEATURES).issubset(
            scored.columns
        ):
            scored = attach_pit_q4_audit_adjustment_and_fscore(
                scored,
                facts,
                as_of=cutoff,
                statutory_delay_days=statutory_delay_days,
            )
        if leading_disclosure_events is not None and not set(
            DISCLOSURE_SIGNAL_FEATURES
        ).issubset(scored.columns):
            scored = attach_pit_disclosure_signals(
                scored,
                leading_disclosure_events,
                as_of=cutoff,
            )
        if market_prices is not None:
            if not set(MARKET_SIGNAL_FEATURES).issubset(scored.columns):
                scored = attach_pit_market_signals(
                    scored,
                    market_prices,
                    as_of=cutoff,
                )
            if "merton_dtd" not in scored.columns:
                scored = attach_merton_dtd_to_periods(
                    scored,
                    market_prices,
                    financial_facts=facts,
                    statement_scope=statement_scope,
                    as_of=cutoff,
                )
        scoped = scored.filter(pl.col("statement_scope") == statement_scope)
        if taxonomy_version is not None:
            scoped = scoped.filter(pl.col("taxonomy_version") == taxonomy_version)
        return build_distress_targets(
            scoped,
            mode=resolved_target_mode,
            as_of=label_as_of if label_as_of is not None else cutoff,
            regulatory_events=regulatory_events,
        )

    train_raw = _materialize_at(test_start)
    # B-06: test features at the cutoff (see TEST_FEATURE_CUTOFF_DELAY_DAYS) while
    # blocking ICB/overwrite records from later years (e.g. 2025-2026).
    # WF 2021: test_end=2022-01-01 -> min(as_of, 2022-05-01).
    test_feature_cutoff = (
        min(as_of, test_end + timedelta(days=TEST_FEATURE_CUTOFF_DELAY_DAYS))
        if test_end is not None
        else as_of
    )
    test_raw = _materialize_at(
        test_feature_cutoff,
        label_as_of=as_of,
        precomputed_scored=(precomputed_as_of_scored if test_end is None else None),
    )

    pre_train = purged_two_way_split(
        train_raw,
        test_start=test_start,
        test_end=test_end,
        require_exact_filing=require_exact_filing,
    )["train"]
    peer_mode = resolve_peer_standardization_mode(pre_train, None)

    train_snapshot = attach_pit_sector_z_features(train_raw, mode=peer_mode)
    test_snapshot = attach_pit_sector_z_features(test_raw, mode=peer_mode)

    train = purged_two_way_split(
        train_snapshot,
        test_start=test_start,
        test_end=test_end,
        require_exact_filing=require_exact_filing,
    )["train"]
    test = purged_two_way_split(
        test_snapshot,
        test_start=test_start,
        test_end=test_end,
        require_exact_filing=require_exact_filing,
    )["test"]
    return {"train": train, "test": test}


def build_expanding_walk_forward_splits(
    facts: pl.DataFrame,
    issuers: pl.DataFrame,
    *,
    test_years: Sequence[int] = (2021, 2022, 2023, 2024, 2025),
    as_of: date,
    require_exact_filing: bool = True,
    statement_scope: str = "CONSOLIDATED",
    taxonomy_version: str | None = "VAS_TT200_2014",
    target_mode: str | None = None,
    regulatory_events: pl.DataFrame | None = None,
    precomputed_as_of_scored: pl.DataFrame | None = None,
    statutory_delay_days: int = 0,
    market_prices: pl.DataFrame | None = None,
    leading_disclosure_events: pl.DataFrame | None = None,
    include_forensic_proxies: bool = False,
) -> dict[int, dict[str, pl.DataFrame]]:
    """Build 2-way Purged Expanding Walk-Forward PIT splits across ``test_years`` (B-02)."""
    if not test_years:
        raise ContractViolationError("test_years must be a nonempty sequence of years.")
    # B-06: every walk-forward fold has an explicit test_end, so build_pit_two_way_split
    # always re-materializes features at train/test PIT cutoffs without reading
    # precomputed_as_of_scored. Avoid running a wasted as_of prepare/market/Merton pass.
    _ = precomputed_as_of_scored
    folds: dict[int, dict[str, pl.DataFrame]] = {}
    for year in test_years:
        test_start = date(int(year), 1, 1)
        test_end = date(int(year) + 1, 1, 1)
        folds[int(year)] = build_pit_two_way_split(
            facts,
            issuers,
            test_start=test_start,
            test_end=test_end,
            as_of=as_of,
            require_exact_filing=require_exact_filing,
            statement_scope=statement_scope,
            taxonomy_version=taxonomy_version,
            target_mode=target_mode,
            regulatory_events=regulatory_events,
            precomputed_as_of_scored=None,
            statutory_delay_days=statutory_delay_days,
            market_prices=market_prices,
            leading_disclosure_events=leading_disclosure_events,
            include_forensic_proxies=include_forensic_proxies,
        )
    return folds


def build_pit_ml_splits(
    facts: pl.DataFrame,
    issuers: pl.DataFrame,
    *,
    validation_start: date | None = None,
    test_start: date,
    as_of: date,
    test_end: date | None = None,
    require_exact_filing: bool = True,
    statement_scope: str = "CONSOLIDATED",
    taxonomy_version: str | None = "VAS_TT200_2014",
    target_mode: str | None = None,
    regulatory_events: pl.DataFrame | None = None,
    precomputed_as_of_scored: pl.DataFrame | None = None,
    statutory_delay_days: int = 0,
) -> dict[str, pl.DataFrame]:
    """Construct fold-specific PIT feature/label snapshots without restatement or future-ICB leakage.

    When ``validation_start`` is ``None`` (recommended 2-way ``B-02`` mode), delegates
    to ``build_pit_two_way_split`` returning ``{"train": ..., "test": ...}``.
    When ``validation_start`` is supplied (legacy 3-way callers), materializes
    train at ``validation_start``, validation at ``test_start``, and test features at
    ``test_feature_cutoff = min(as_of, test_end + TEST_FEATURE_CUTOFF_DELAY_DAYS)``
    when ``test_end`` is set (``as_of`` otherwise) -- B-06, same as the 2-way path;
    test labels still use ``as_of`` (12-month horizon kept). With ``test_end=None``
    there is no fold boundary to cut at, so test is materialized at ``as_of``
    (documented live behavior the retrain path depends on).
    """
    if validation_start is None:
        return build_pit_two_way_split(
            facts,
            issuers,
            test_start=test_start,
            test_end=test_end,
            as_of=as_of,
            require_exact_filing=require_exact_filing,
            statement_scope=statement_scope,
            taxonomy_version=taxonomy_version,
            target_mode=target_mode,
            regulatory_events=regulatory_events,
            precomputed_as_of_scored=precomputed_as_of_scored,
            statutory_delay_days=statutory_delay_days,
        )
    if validation_start >= test_start:
        raise ContractViolationError("Validation start must precede test start.")
    if test_start > as_of:
        raise ContractViolationError("Test start must not exceed the PIT as_of date.")
    resolved_target_mode = resolve_target_mode(target_mode, regulatory_events)

    def _materialize_at(
        cutoff: date,
        *,
        label_as_of: date | None = None,
        precomputed_scored: pl.DataFrame | None = None,
    ) -> pl.DataFrame:
        """Materialize features at ``cutoff`` and labels at ``label_as_of`` (default: ``cutoff``)."""
        if precomputed_scored is not None:
            scored = precomputed_scored
        else:
            periods = prepare_periods(
                facts, issuers, as_of=cutoff, include_ml_inputs=True
            )
            scored = add_classical_scores(calculate_ratios(periods))
        scoped = scored.filter(pl.col("statement_scope") == statement_scope)
        if taxonomy_version is not None:
            scoped = scoped.filter(pl.col("taxonomy_version") == taxonomy_version)
        return build_distress_targets(
            scoped,
            mode=resolved_target_mode,
            as_of=label_as_of if label_as_of is not None else cutoff,
            regulatory_events=regulatory_events,
        )

    train_raw = _materialize_at(validation_start)
    valid_raw = _materialize_at(test_start)
    # B-06 (fix loop round 1): same per-fold test_end cutoff as the 2-way path --
    # a precomputed as-of scored frame cannot be un-leaked, so it is ignored for
    # the test split when test_end is set and test features are re-materialized
    # from facts at the cutoff instead. Labels still use as_of.
    test_feature_cutoff = (
        min(as_of, test_end + timedelta(days=TEST_FEATURE_CUTOFF_DELAY_DAYS))
        if test_end is not None
        else as_of
    )
    test_raw = _materialize_at(
        test_feature_cutoff,
        label_as_of=as_of,
        precomputed_scored=(precomputed_as_of_scored if test_end is None else None),
    )

    pre_train = purged_walk_forward_split(
        train_raw,
        validation_start=validation_start,
        test_start=test_start,
        require_exact_filing=require_exact_filing,
    )["train"]
    pre_valid = purged_walk_forward_split(
        valid_raw,
        validation_start=validation_start,
        test_start=test_start,
        require_exact_filing=require_exact_filing,
    )["validation"]
    peer_mode = resolve_peer_standardization_mode(pre_train, pre_valid)

    train_snapshot = attach_pit_sector_z_features(train_raw, mode=peer_mode)
    valid_snapshot = attach_pit_sector_z_features(valid_raw, mode=peer_mode)
    test_snapshot = attach_pit_sector_z_features(test_raw, mode=peer_mode)

    train = purged_walk_forward_split(
        train_snapshot,
        validation_start=validation_start,
        test_start=test_start,
        require_exact_filing=require_exact_filing,
    )["train"]
    validation = purged_walk_forward_split(
        valid_snapshot,
        validation_start=validation_start,
        test_start=test_start,
        require_exact_filing=require_exact_filing,
    )["validation"]
    test = purged_walk_forward_split(
        test_snapshot,
        validation_start=validation_start,
        test_start=test_start,
        require_exact_filing=require_exact_filing,
    )["test"]
    return {"train": train, "validation": validation, "test": test}
