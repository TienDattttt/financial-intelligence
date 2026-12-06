"""ANNUAL-685 walk-forward distress model covering annual-only UPCOM issuers (T5.5a).

Verified Sources:
    improve_ML_docs/plans/PLAN_05_NEW_SIGNAL_AND_COVERAGE_V2.md (Task T5.5 Sub-track A,
        Global Constraints: strict separation from QUARTER pipeline, Review Focus #5:
        symmetric 365-day purging horizon on annual frequency).
    improve_ML_docs/01_SPEC_ML_IMPROVEMENT_V1.md (GATE-ML-2, B-01, B-02, B-06, B-07, H-05).
    Shumway, T. (2001). "Forecasting Bankruptcy More Accurately: A Simple Hazard Model."
        The Journal of Business, Vol. 74, No. 1, pp. 101-124.

Architecture:
    Strictly isolated from the QUARTER pipeline: never mixes ANNUAL and QUARTER rows,
    never modifies BASE_FEATURES / SECTOR_ADJUSTED_FEATURES / target.py QUARTER branches,
    and reuses target.py, temporal_split.py, and train.py primitives DRY.
"""

from __future__ import annotations

import logging
import numbers
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

import numpy as np
import polars as pl
from numpy.typing import NDArray

from finintel.analytics.intermediates import prepare_periods
from finintel.analytics.ratios import calculate_ratios
from finintel.exceptions import ContractViolationError
from finintel.ml.classical_scores import add_classical_scores
from finintel.ml.supervised.target import (
    _active_regulatory_state_expr,
    _prepare_regulatory_events,
)
from finintel.ml.supervised.temporal_split import (
    TEST_FEATURE_CUTOFF_DELAY_DAYS,
    attach_pit_sector_z_features,
    purged_two_way_split,
    resolve_peer_standardization_mode,
)
from finintel.ml.supervised.train import (
    SECTOR_ADJUSTED_FEATURES,
    _constraints,
    _format_exc_reason,
    _prepare_eval_fold,
    _score_three_models,
    _validate_n_bootstrap,
    cluster_bootstrap_metrics,
    compute_calibration_ece,
    evaluate_distress_models,
    paired_cluster_bootstrap_delta,
    select_champion_model,
    train_distress_model,
)
from finintel.ml.unsupervised import InsufficientModelData
from finintel.storage.schemas import canonicalize_financial_facts

logger = logging.getLogger(__name__)

_QUARTER_ONLY_FEATURES: frozenset[str] = frozenset(
    {"consecutive_loss_quarters", "overdue_or_late_count_4q"}
)
ANNUAL_SECTOR_ADJUSTED_FEATURES: tuple[str, ...] = tuple(
    name for name in SECTOR_ADJUSTED_FEATURES if name not in _QUARTER_ONLY_FEATURES
)

_MODEL_NAMES: tuple[str, ...] = (
    "Baseline_1_AltmanZ",
    "Baseline_2_Logit",
    "XGBoost",
)
_PAIRED_COMPARISONS: tuple[tuple[str, str, str], ...] = (
    ("XGBoost_vs_Logit", "XGBoost", "Baseline_2_Logit"),
    ("XGBoost_vs_AltmanZ", "XGBoost", "Baseline_1_AltmanZ"),
    ("Logit_vs_AltmanZ", "Baseline_2_Logit", "Baseline_1_AltmanZ"),
)
_ANNUAL_TARGET_REQUIRED: tuple[str, ...] = (
    "issuer_id",
    "statement_scope",
    "period_type",
    "fiscal_year",
    "period_end_date",
    "accounting_regime",
    "_period_available_at",
)
_FACTS_IDENTIFY_REQUIRED: tuple[str, ...] = (
    "issuer_id",
    "period_type",
    "statement_scope",
    "period_end_date",
    "effective_available_at",
)
_ISSUERS_IDENTIFY_REQUIRED: tuple[str, ...] = (
    "issuer_id",
    "accounting_regime",
)


def _validate_strict_date(value: object, *, name: str, caller: str) -> date:
    """Validate that ``value`` is a ``datetime.date`` (rejecting ``datetime`` subclasses)."""
    if type(value) is not date:
        raise ContractViolationError(
            f"{caller} requires {name} as a datetime.date, got {type(value).__name__}."
        )
    return value


def _validate_strict_bool(value: object, *, name: str, caller: str) -> bool:
    """Validate that ``value`` is a Python ``bool`` (rejecting strings/ints)."""
    if type(value) is not bool:
        raise ContractViolationError(
            f"{caller} requires boolean {name}, got {value!r} ({type(value).__name__})."
        )
    return value


def _validate_non_bool_int(
    value: object,
    *,
    name: str,
    caller: str,
    minimum: int | None = None,
    maximum: int | None = None,
) -> int:
    """Validate that ``value`` is a non-boolean integer satisfying optional bounds."""
    if isinstance(value, (bool, np.bool_)) or not isinstance(value, numbers.Integral):
        raise ContractViolationError(
            f"{caller} requires non-bool integer {name}, got {value!r}."
        )
    ival = int(value)
    if minimum is not None and ival < minimum:
        raise ContractViolationError(
            f"{caller} requires {name} >= {minimum}, got {ival}."
        )
    if maximum is not None and ival > maximum:
        raise ContractViolationError(
            f"{caller} requires {name} <= {maximum}, got {ival}."
        )
    return ival


def _validate_nonempty_str(value: object, *, name: str, caller: str) -> str:
    """Validate a nonempty string parameter."""
    if not isinstance(value, str) or not value.strip():
        raise ContractViolationError(
            f"{caller} requires a nonempty string {name}, got {value!r}."
        )
    return value


def _validate_test_years(test_years: Sequence[int], *, caller: str) -> list[int]:
    """Validate and deduplicate ``test_years`` preserving caller order."""
    if (
        not isinstance(test_years, Sequence)
        or isinstance(test_years, (str, bytes))
        or not test_years
    ):
        raise ContractViolationError(
            f"{caller} requires test_years to be a nonempty sequence of years."
        )
    years: list[int] = []
    for raw in test_years:
        yr = _validate_non_bool_int(
            raw, name="test_year", caller=caller, minimum=1900, maximum=9998
        )
        if yr not in years:
            years.append(yr)
    return years


def _validate_features_contract(features: Sequence[str], *, caller: str) -> tuple[str, ...]:
    """Validate nonempty unique feature tuple and verify monotone constraints exist."""
    if (
        not isinstance(features, Sequence)
        or isinstance(features, (str, bytes))
        or not features
    ):
        raise ContractViolationError(
            f"{caller} requires a nonempty sequence of unique feature names."
        )
    feature_tuple = tuple(features)
    if any(not isinstance(name, str) or not name.strip() for name in feature_tuple):
        raise ContractViolationError(
            f"{caller} requires feature names to be nonempty strings."
        )
    if len(set(feature_tuple)) != len(feature_tuple):
        raise ContractViolationError(
            f"{caller} requires unique feature names without duplicates."
        )
    _constraints(feature_tuple)
    return feature_tuple


def _validate_col_dtypes(
    frame: pl.DataFrame,
    expected: dict[str, tuple[type[pl.DataType], ...]],
    *,
    frame_name: str,
    caller: str,
) -> None:
    """Fail closed when any checked column has an unexpected Polars dtype."""
    for col_name, allowed in expected.items():
        if col_name in frame.columns and frame.schema.get(col_name) not in allowed:
            raise ContractViolationError(
                f"{caller} {frame_name} column {col_name!r} has invalid dtype "
                f"{frame.schema.get(col_name)!r}."
            )


def _unique_temp_col(existing: Sequence[str], base: str) -> str:
    """Return a temporary column name guaranteed not to collide with ``existing``."""
    col_set = set(existing)
    candidate = base
    while candidate in col_set:
        candidate = f"_{candidate}"
    return candidate


def identify_annual_only_issuers(
    facts: pl.DataFrame,
    issuers: pl.DataFrame,
    *,
    as_of: date,
    statement_scope: str = "CONSOLIDATED",
    taxonomy_version: str | None = "VAS_TT200_2014",
    statutory_delay_days: int = 0,
) -> frozenset[str]:
    """Identify corporate issuers with >= 1 PIT-visible ANNUAL filing and 0 QUARTER filings.

    Strictly point-in-time: only facts with ``period_end_date <= as_of`` and effective
    availability ``<= as_of`` (aligned with ``intermediates.py``: ``published_at`` for
    ``EXACT_FILING``, ``effective_available_at + statutory_delay_days`` otherwise) are
    considered, so a future quarterly filing after ``as_of`` never retroactively
    disqualifies an issuer at ``as_of``.
    """
    caller = "identify_annual_only_issuers"
    validated_as_of = _validate_strict_date(as_of, name="as_of", caller=caller)
    validated_scope = _validate_nonempty_str(
        statement_scope, name="statement_scope", caller=caller
    )
    if taxonomy_version is not None:
        _validate_nonempty_str(
            taxonomy_version, name="taxonomy_version", caller=caller
        )
    validated_delay = _validate_non_bool_int(
        statutory_delay_days, name="statutory_delay_days", caller=caller, minimum=0
    )

    missing_issuers = set(_ISSUERS_IDENTIFY_REQUIRED) - set(issuers.columns)
    if missing_issuers:
        raise ContractViolationError(
            f"{caller} issuers frame is missing required columns: {sorted(missing_issuers)}"
        )
    _validate_col_dtypes(
        issuers,
        {"issuer_id": (pl.String, pl.Null), "accounting_regime": (pl.String, pl.Null)},
        frame_name="issuers",
        caller=caller,
    )

    required_facts = set(_FACTS_IDENTIFY_REQUIRED)
    if taxonomy_version is not None:
        required_facts.add("taxonomy_version")
    missing_facts = required_facts - set(facts.columns)
    if missing_facts:
        raise ContractViolationError(
            f"{caller} facts frame is missing required columns: {sorted(missing_facts)}"
        )
    _validate_col_dtypes(
        facts,
        {
            "issuer_id": (pl.String, pl.Null),
            "period_type": (pl.String, pl.Null),
            "statement_scope": (pl.String, pl.Null),
            "taxonomy_version": (pl.String, pl.Null),
            "period_end_date": (pl.Date, pl.Null),
            "effective_available_at": (pl.Date, pl.Null),
            "published_at": (pl.Date, pl.Null),
            "published_at_basis": (pl.String, pl.Null),
            "revision_reason": (pl.String, pl.Null),
        },
        frame_name="facts",
        caller=caller,
    )

    if issuers.is_empty() or facts.is_empty():
        return frozenset()

    issuer_id_str = pl.col("issuer_id").cast(pl.String)
    regime_str = pl.col("accounting_regime").cast(pl.String)
    corp_ids = (
        issuers.filter(
            (regime_str == "CORPORATE")
            & issuer_id_str.is_not_null()
            & (issuer_id_str.str.strip_chars() != "")
        )
        .select(issuer_id_str.alias("issuer_id"))
        .get_column("issuer_id")
        .unique()
        .to_list()
    )
    if not corp_ids:
        return frozenset()

    eff_date = pl.col("effective_available_at").cast(pl.Date)
    stat_avail = (
        eff_date.dt.offset_by(f"{validated_delay}d")
        if validated_delay > 0
        else eff_date
    )
    if {"published_at_basis", "published_at"} <= set(facts.columns):
        # Exact PIT parity with intermediates.py:273-277 (EXACT_FILING with
        # published_at=None stays null and is excluded).
        avail_expr = (
            pl.when(pl.col("published_at_basis").cast(pl.String) == "EXACT_FILING")
            .then(pl.col("published_at").cast(pl.Date))
            .otherwise(stat_avail)
        )
    else:
        avail_expr = stat_avail

    fact_issuer = pl.col("issuer_id").cast(pl.String)
    fact_period = pl.col("period_type").cast(pl.String)
    fact_pend = pl.col("period_end_date").cast(pl.Date)
    filters: list[pl.Expr] = [
        fact_issuer.is_in(corp_ids),
        pl.col("statement_scope").cast(pl.String) == validated_scope,
        fact_period.is_in(["ANNUAL", "QUARTER"]),
        fact_pend.is_not_null(),
        fact_pend <= validated_as_of,
        avail_expr.is_not_null(),
        avail_expr <= validated_as_of,
    ]
    if taxonomy_version is not None:
        filters.append(pl.col("taxonomy_version").cast(pl.String) == taxonomy_version)
    if "revision_reason" in facts.columns:
        filters.append(
            pl.col("revision_reason")
            .cast(pl.String)
            .ne("RESTATED_REGIME_CHANGE")
            .fill_null(True)
        )

    visible = facts.filter(pl.all_horizontal(*filters))
    if visible.is_empty():
        return frozenset()

    annual_ids = set(
        visible.filter(fact_period == "ANNUAL")
        .select(fact_issuer.alias("issuer_id"))
        .get_column("issuer_id")
        .drop_nulls()
        .unique()
        .to_list()
    )
    quarter_ids = set(
        visible.filter(fact_period == "QUARTER")
        .select(fact_issuer.alias("issuer_id"))
        .get_column("issuer_id")
        .drop_nulls()
        .unique()
        .to_list()
    )
    return frozenset(str(iid) for iid in (annual_ids - quarter_ids))


def build_annual_distress_targets(
    periods: pl.DataFrame,
    *,
    regulatory_events: pl.DataFrame,
    as_of: date,
) -> pl.DataFrame:
    """Build strictly isolated Mode B (FIRST_ENTRY) 365-day targets for corporate ANNUAL rows.

    Enforces:
    - Strict separation: retains only ``accounting_regime == "CORPORATE"`` and
      ``period_type == "ANNUAL"`` rows with non-null ``_period_available_at`` satisfying
      ``period_end_date <= as_of`` and ``_period_available_at <= as_of`` (0% QUARTER rows).
    - Unique ``(issuer_id, statement_scope, fiscal_year)`` keys (fail-closed).
    - Exact Mode B onset semantics reused DRY from ``target.py``:
      ``event_stage == "FIRST_ENTRY"`` in ``(a_t, a_t + 365d]``, symmetric horizon
      completeness (``horizon_end = a_t + 365d <= as_of`` for both y=1 and y=0),
      ``label_available_at = horizon_end``, PIT-causal ``already_distressed_at_t`` on
      ``[event_date, resolution_date)``, and ``_label_exact_filing_basis`` when exact
      provenance columns are present.
    """
    caller = "build_annual_distress_targets"
    validated_as_of = _validate_strict_date(as_of, name="as_of", caller=caller)
    reg_df = _prepare_regulatory_events(regulatory_events, as_of=validated_as_of)

    missing = set(_ANNUAL_TARGET_REQUIRED) - set(periods.columns)
    if missing:
        raise ContractViolationError(
            f"{caller} input is missing required columns: {sorted(missing)}"
        )
    _validate_col_dtypes(
        periods,
        {
            "issuer_id": (pl.String, pl.Null),
            "statement_scope": (pl.String, pl.Null),
            "period_type": (pl.String, pl.Null),
            "accounting_regime": (pl.String, pl.Null),
            "period_end_date": (pl.Date, pl.Null),
            "_period_available_at": (pl.Date, pl.Null),
        },
        frame_name="periods",
        caller=caller,
    )
    fy_dtype = periods.schema.get("fiscal_year")
    if fy_dtype is None or not (fy_dtype.is_integer() or fy_dtype == pl.Null):
        raise ContractViolationError(
            f"{caller} periods column 'fiscal_year' must be an integer dtype, got {fy_dtype!r}."
        )

    exact_source_col = (
        "_period_exact_filing"
        if "_period_exact_filing" in periods.columns
        else "_exact_filing_basis"
        if "_exact_filing_basis" in periods.columns
        else None
    )
    has_exact_basis = exact_source_col is not None

    base = periods.filter(
        (pl.col("accounting_regime").cast(pl.String) == "CORPORATE")
        & (pl.col("period_type").cast(pl.String) == "ANNUAL")
        & pl.col("fiscal_year").is_not_null()
        & pl.col("period_end_date").cast(pl.Date).is_not_null()
        & pl.col("_period_available_at").cast(pl.Date).is_not_null()
        & (pl.col("period_end_date").cast(pl.Date) <= validated_as_of)
        & (pl.col("_period_available_at").cast(pl.Date) <= validated_as_of)
    )
    if base.is_empty():
        empty_cols: list[pl.Expr] = [
            pl.lit(None, dtype=pl.Int8).alias("distress_target"),
            pl.lit(None, dtype=pl.Date).alias("label_available_at"),
            pl.lit(None, dtype=pl.Boolean).alias("already_distressed_at_t"),
        ]
        if has_exact_basis:
            empty_cols.append(
                pl.lit(None, dtype=pl.Boolean).alias("_label_exact_filing_basis")
            )
        return periods.head(0).with_columns(*empty_cols)

    # I1: fail closed on null or blank issuer_id / statement_scope and normalize
    # join keys to pl.String before joining reg_df and reg_agg.
    base = base.with_columns(
        pl.col("issuer_id").cast(pl.String),
        pl.col("statement_scope").cast(pl.String),
    )
    has_invalid_keys = base.select(
        (
            pl.col("issuer_id").is_null()
            | (pl.col("issuer_id").str.strip_chars() == "")
            | pl.col("statement_scope").is_null()
            | (pl.col("statement_scope").str.strip_chars() == "")
        ).any()
    ).item()
    if has_invalid_keys:
        raise ContractViolationError(
            f"{caller} requires non-null, non-blank issuer_id and statement_scope "
            "for all corporate ANNUAL rows."
        )

    duplicate_keys = base.select(
        pl.struct("issuer_id", "statement_scope", "fiscal_year").is_duplicated().any()
    ).item()
    if duplicate_keys:
        raise ContractViolationError(
            "Annual target construction requires unique (issuer_id, statement_scope, fiscal_year) rows."
        )

    first_entry_col = _unique_temp_col(base.columns, "_ann_earliest_first_entry")
    active_col = _unique_temp_col(base.columns, "_ann_active_reg_distress")
    key_cols = ["issuer_id", "statement_scope", "fiscal_year"]

    reg_agg = (
        base.select(*key_cols, "_period_available_at")
        .join(reg_df, on="issuer_id", how="inner")
        .with_columns(
            (
                (pl.col("event_stage") == "FIRST_ENTRY")
                & (pl.col("event_date") > pl.col("_period_available_at"))
                & (
                    pl.col("event_date")
                    <= (pl.col("_period_available_at") + pl.duration(days=365))
                )
            ).alias("_is_future_first_entry"),
            _active_regulatory_state_expr("_period_available_at").alias(
                "_is_active_reg_state"
            ),
        )
        .group_by(key_cols)
        .agg(
            pl.col("event_date")
            .filter(pl.col("_is_future_first_entry"))
            .min()
            .alias(first_entry_col),
            pl.col("_is_active_reg_state")
            .any()
            .fill_null(False)
            .alias(active_col),
        )
    )

    joined = base.join(reg_agg, on=key_cols, how="left", validate="1:1")
    reg_positive = pl.col(first_entry_col).is_not_null()
    horizon_end = pl.col("_period_available_at") + pl.duration(days=365)
    horizon_complete = horizon_end <= validated_as_of
    positive_verified = reg_positive & horizon_complete
    negative_verified = ~reg_positive & horizon_complete
    labeled = positive_verified | negative_verified

    output_exprs: list[pl.Expr] = [
        pl.col(active_col).fill_null(False).alias("already_distressed_at_t"),
        pl.when(positive_verified)
        .then(pl.lit(1, dtype=pl.Int8))
        .when(negative_verified)
        .then(pl.lit(0, dtype=pl.Int8))
        .otherwise(pl.lit(None, dtype=pl.Int8))
        .alias("distress_target"),
        pl.when(labeled)
        .then(horizon_end)
        .otherwise(pl.lit(None, dtype=pl.Date))
        .alias("label_available_at"),
    ]
    if has_exact_basis:
        output_exprs.append(
            pl.when(labeled)
            .then(pl.lit(True, dtype=pl.Boolean))
            .otherwise(pl.lit(None, dtype=pl.Boolean))
            .alias("_label_exact_filing_basis")
        )

    return (
        joined.with_columns(*output_exprs)
        .drop(first_entry_col, active_col)
        .sort(["issuer_id", "statement_scope", "period_end_date"])
    )


def build_annual_pit_splits(
    facts: pl.DataFrame,
    issuers: pl.DataFrame,
    regulatory_events: pl.DataFrame,
    *,
    test_years: Sequence[int] = (2021, 2022, 2023, 2024, 2025),
    as_of: date,
    require_exact_filing: bool = True,
    statement_scope: str = "CONSOLIDATED",
    taxonomy_version: str | None = "VAS_TT200_2014",
    statutory_delay_days: int = 0,
) -> dict[int, dict[str, pl.DataFrame]]:
    """Build strict 2-way PIT walk-forward splits for corporate ANNUAL filings.

    Per ``year`` (``test_start = date(year, 1, 1)``, ``test_end = date(year + 1, 1, 1)``):
    - Train features and labels are materialized strictly at ``cutoff = test_start``.
    - Test features are materialized at B-06
      ``test_feature_cutoff = min(as_of, test_end + TEST_FEATURE_CUTOFF_DELAY_DAYS)``,
      while test labels are evaluated at ``label_as_of = as_of``.
    - Only ``period_type == "ANNUAL"`` corporate rows enter the panel (0% QUARTER rows).
    - Leave-one-out PIT ``sector_z_*`` features are attached symmetrically using
      ``resolve_peer_standardization_mode(pre_train, None)``.
    - ``purged_two_way_split`` enforces symmetric 365-day purging
      (``label_available_at = a_t + 365d <= test_start``) and optional ``EXACT_FILING``.
    - Active-distress rows (``already_distressed_at_t == True``) are excluded from BOTH
      returned ``train`` and ``test`` folds.
    """
    caller = "build_annual_pit_splits"
    validated_as_of = _validate_strict_date(as_of, name="as_of", caller=caller)
    years = _validate_test_years(test_years, caller=caller)
    validated_exact = _validate_strict_bool(
        require_exact_filing, name="require_exact_filing", caller=caller
    )
    validated_scope = _validate_nonempty_str(
        statement_scope, name="statement_scope", caller=caller
    )
    if taxonomy_version is not None:
        _validate_nonempty_str(
            taxonomy_version, name="taxonomy_version", caller=caller
        )
    validated_delay = _validate_non_bool_int(
        statutory_delay_days, name="statutory_delay_days", caller=caller, minimum=0
    )
    _prepare_regulatory_events(regulatory_events, as_of=validated_as_of)

    for yr in years:
        if date(yr, 1, 1) > validated_as_of:
            raise ContractViolationError(
                "Test start must not exceed the PIT as_of date."
            )

    # Canonicalize once and isolate strictly ANNUAL facts upfront (structural defense
    # in depth against any QUARTER contamination and faster per-fold materialization).
    canonical_facts = canonicalize_financial_facts(facts)
    annual_facts = canonical_facts.filter(pl.col("period_type") == "ANNUAL")

    def _materialize_annual_at(
        cutoff: date,
        *,
        label_as_of: date | None = None,
    ) -> pl.DataFrame:
        periods = prepare_periods(
            annual_facts,
            issuers,
            as_of=cutoff,
            include_ml_inputs=True,
            statutory_delay_days=validated_delay,
            _precanonicalized=True,
        )
        scored = add_classical_scores(calculate_ratios(periods))
        scoped = scored.filter(
            (pl.col("accounting_regime") == "CORPORATE")
            & (pl.col("period_type") == "ANNUAL")
            & (pl.col("statement_scope") == validated_scope)
        )
        if taxonomy_version is not None:
            scoped = scoped.filter(pl.col("taxonomy_version") == taxonomy_version)
        return build_annual_distress_targets(
            scoped,
            regulatory_events=regulatory_events,
            as_of=label_as_of if label_as_of is not None else cutoff,
        )

    folds: dict[int, dict[str, pl.DataFrame]] = {}
    for yr in years:
        test_start = date(yr, 1, 1)
        test_end = date(yr + 1, 1, 1)
        train_raw = _materialize_annual_at(test_start)
        test_feature_cutoff = min(
            validated_as_of,
            test_end + timedelta(days=TEST_FEATURE_CUTOFF_DELAY_DAYS),
        )
        test_raw = _materialize_annual_at(
            test_feature_cutoff,
            label_as_of=validated_as_of,
        )

        pre_train = purged_two_way_split(
            train_raw,
            test_start=test_start,
            test_end=test_end,
            require_exact_filing=validated_exact,
        )["train"].filter(~pl.col("already_distressed_at_t").fill_null(False))
        peer_mode = resolve_peer_standardization_mode(pre_train, None)

        train_snapshot = attach_pit_sector_z_features(train_raw, mode=peer_mode)
        test_snapshot = attach_pit_sector_z_features(test_raw, mode=peer_mode)

        train = purged_two_way_split(
            train_snapshot,
            test_start=test_start,
            test_end=test_end,
            require_exact_filing=validated_exact,
        )["train"].filter(~pl.col("already_distressed_at_t").fill_null(False))
        test = purged_two_way_split(
            test_snapshot,
            test_start=test_start,
            test_end=test_end,
            require_exact_filing=validated_exact,
        )["test"].filter(~pl.col("already_distressed_at_t").fill_null(False))

        folds[yr] = {"train": train, "test": test}
    return folds


@dataclass
class _CohortAccumulator:
    """Pooled common-sample OOS prediction accumulator for a single issuer cohort."""

    y_parts: list[NDArray[np.int8]] = field(default_factory=list)
    issuer_parts: list[NDArray[Any]] = field(default_factory=list)
    ref_prev_parts: list[NDArray[np.float64]] = field(default_factory=list)
    score_parts: dict[str, list[NDArray[np.float64]]] = field(
        default_factory=lambda: {m: [] for m in _MODEL_NAMES}
    )
    f2_thr_parts: dict[str, list[NDArray[np.float64]]] = field(
        default_factory=lambda: {m: [] for m in _MODEL_NAMES}
    )
    total_rows: int = 0
    dropped_missing_altman: int = 0

    def append_fold(
        self,
        trained: Any,
        fold: pl.DataFrame,
    ) -> int:
        """Append common-sample OOS rows and return per-fold common-sample unique_issuers."""
        if fold.is_empty():
            return 0
        y_t, alt_p, log_p, xgb_p, common = _score_three_models(
            trained, fold, target="distress_target"
        )
        self.total_rows += int(len(y_t))
        self.dropped_missing_altman += int((~common).sum())
        if not np.any(common):
            return 0
        n_common = int(common.sum())
        common_iss = fold.get_column("issuer_id").to_numpy()[common]
        self.y_parts.append(y_t[common])
        self.issuer_parts.append(common_iss)
        self.ref_prev_parts.append(
            np.full(n_common, trained.train_prevalence, dtype=np.float64)
        )
        probs = {
            "Baseline_1_AltmanZ": alt_p[common],
            "Baseline_2_Logit": log_p[common],
            "XGBoost": xgb_p[common],
        }
        for m in _MODEL_NAMES:
            self.score_parts[m].append(probs[m])
            self.f2_thr_parts[m].append(
                np.full(n_common, trained.f2_thresholds.get(m, 0.5), dtype=np.float64)
            )
        return int(len(set(common_iss.tolist())))

    def summarize(
        self,
        *,
        n_bootstrap: int,
        seed: int,
    ) -> dict[str, Any]:
        """Compute pooled OOS metrics, cluster bootstrap CIs, ECE, paired deltas & champion."""
        if self.y_parts:
            all_y = np.concatenate(self.y_parts)
            all_iss = np.concatenate(self.issuer_parts)
            ref_vec = np.concatenate(self.ref_prev_parts)
            scores_concat = {m: np.concatenate(self.score_parts[m]) for m in _MODEL_NAMES}
            thr_concat = {m: np.concatenate(self.f2_thr_parts[m]) for m in _MODEL_NAMES}
            n_rows = int(all_y.size)
            n_positives = int((all_y == 1).sum())
            unique_issuers = int(len(set(all_iss.tolist())))
            unique_positive_issuers = int(len(set(all_iss[all_y == 1].tolist())))
            prevalence: float | None = float(all_y.mean())
            ref_prev_mean: float | None = float(np.mean(ref_vec))
        else:
            all_y = np.empty(0, dtype=np.int8)
            all_iss = np.empty(0, dtype=object)
            ref_vec = None
            scores_concat = {m: np.empty(0, dtype=np.float64) for m in _MODEL_NAMES}
            thr_concat = {m: np.empty(0, dtype=np.float64) for m in _MODEL_NAMES}
            n_rows = 0
            n_positives = 0
            unique_issuers = 0
            unique_positive_issuers = 0
            prevalence = None
            ref_prev_mean = None

        boot_by_model: dict[str, Any] = {}
        ece_by_model: dict[str, Any] = {}
        models_point: dict[str, dict[str, float | None]] = {}
        for m in _MODEL_NAMES:
            boot = cluster_bootstrap_metrics(
                all_y,
                scores_concat[m],
                all_iss,
                reference_prevalence=ref_vec,
                f2_threshold=thr_concat[m] if n_rows > 0 else 0.5,
                n_bootstrap=n_bootstrap,
                seed=seed,
            )
            boot_by_model[m] = boot
            models_point[m] = dict(boot["point"])
            ece_by_model[m] = compute_calibration_ece(all_y, scores_concat[m])

        paired: dict[str, Any] = {
            label: paired_cluster_bootstrap_delta(
                all_y,
                scores_concat[model_a],
                scores_concat[model_b],
                all_iss,
                n_bootstrap=n_bootstrap,
                seed=seed,
            )
            for label, model_a, model_b in _PAIRED_COMPARISONS
        }
        champion = select_champion_model(
            {
                "paired_oos_comparisons": paired,
                "pooled_oos_cluster_bootstrap": boot_by_model,
            }
        )
        return {
            "pooled_oos": {
                "total_sample_count": self.total_rows,
                "dropped_missing_altman_count": self.dropped_missing_altman,
                "n_rows": n_rows,
                "n_positives": n_positives,
                "unique_issuers": unique_issuers,
                "unique_positive_issuers": unique_positive_issuers,
                "prevalence": prevalence,
                "reference_train_prevalence": ref_prev_mean,
                "models": models_point,
                "cluster_bootstrap_ci95": boot_by_model,
                "calibration_ece": ece_by_model,
            },
            "paired_oos_comparisons": paired,
            "champion_selection": champion,
            "n_rows": n_rows,
            "n_positives": n_positives,
            "unique_issuers": unique_issuers,
            "unique_positive_issuers": unique_positive_issuers,
        }


def _compute_exchange_breakdown(
    issuers: pl.DataFrame, issuer_ids: frozenset[str]
) -> dict[str, int]:
    """Count issuers per exchange (sorted deterministically) when an exchange column exists."""
    if not issuer_ids or "exchange" not in issuers.columns:
        return {}
    matched = (
        issuers.filter(pl.col("issuer_id").is_in(sorted(issuer_ids)))
        .unique(subset=["issuer_id"], keep="first")
        .select(
            pl.when(
                pl.col("exchange").is_not_null()
                & (pl.col("exchange").cast(pl.String).str.strip_chars() != "")
            )
            .then(pl.col("exchange").cast(pl.String).str.strip_chars())
            .otherwise(pl.lit("UNKNOWN"))
            .alias("exchange")
        )
    )
    counts = matched.group_by("exchange").len().sort("exchange")
    return {str(r["exchange"]): int(r["len"]) for r in counts.to_dicts()}


def _evaluate_single_annual_year(
    *,
    yr: int,
    fold_pair: dict[str, pl.DataFrame],
    facts: pl.DataFrame,
    issuers: pl.DataFrame,
    as_of: date,
    features: tuple[str, ...],
    statement_scope: str,
    taxonomy_version: str | None,
    min_unique_positive_issuers: int,
    n_bootstrap: int,
    seed: int,
    strict_years: bool,
    statutory_delay_days: int,
    all_acc: _CohortAccumulator,
    ao_acc: _CohortAccumulator,
) -> tuple[str | None, dict[str, Any] | None, dict[str, Any] | None, frozenset[str]]:
    """Train and evaluate one walk-forward year across all-issuers and PIT annual-only slices."""
    tr_df = fold_pair["train"]
    te_df = fold_pair["test"]

    empty_reason: str | None = None
    if tr_df.is_empty() and te_df.is_empty():
        empty_reason = "empty train and test folds"
    elif tr_df.is_empty():
        empty_reason = "empty train fold"
    elif te_df.is_empty():
        empty_reason = "empty test fold"

    if not strict_years:
        if empty_reason is not None:
            return empty_reason, None, None, frozenset()
        if tr_df.get_column("distress_target").drop_nulls().n_unique() < 2:
            return (
                "Train fold requires both distress target classes.",
                None,
                None,
                frozenset(),
            )
        try:
            trained = train_distress_model(
                tr_df,
                validation=None,
                features=features,
                min_unique_positive_issuers=min_unique_positive_issuers,
            )
        except InsufficientModelData as exc:
            return _format_exc_reason(exc), None, None, frozenset()
    else:
        if tr_df.is_empty():
            raise ContractViolationError(
                f"ANNUAL-685 walk-forward train fold for year {yr} is empty."
            )
        if te_df.is_empty():
            raise InsufficientModelData(
                f"ANNUAL-685 walk-forward test fold for year {yr} is empty."
            )
        trained = train_distress_model(
            tr_df,
            validation=None,
            features=features,
            min_unique_positive_issuers=min_unique_positive_issuers,
        )

    tr_prepared = _prepare_eval_fold(tr_df, target="distress_target")
    te_prepared = _prepare_eval_fold(te_df, target="distress_target")

    # Ruling R19: strictly PIT per-fold annual-only cohort at the fold's own B-06
    # test_feature_cutoff (zero future graduation lookahead).
    test_feature_cutoff = min(
        as_of,
        date(yr + 1, 1, 1) + timedelta(days=TEST_FEATURE_CUTOFF_DELAY_DAYS),
    )
    pit_ao_ids = identify_annual_only_issuers(
        facts,
        issuers,
        as_of=test_feature_cutoff,
        statement_scope=statement_scope,
        taxonomy_version=taxonomy_version,
        statutory_delay_days=statutory_delay_days,
    )
    pit_ao_sorted = sorted(pit_ao_ids)
    te_annual_only = (
        te_prepared.filter(pl.col("issuer_id").is_in(pit_ao_sorted))
        if pit_ao_sorted
        else te_prepared.head(0)
    )

    test_eval = evaluate_distress_models(
        trained,
        te_prepared,
        evaluation_role="OUT_OF_SAMPLE_ANNUAL_ALL_ISSUERS",
        n_bootstrap=n_bootstrap,
        seed=seed,
    )
    ao_eval = evaluate_distress_models(
        trained,
        te_annual_only,
        evaluation_role="OUT_OF_SAMPLE_ANNUAL_ONLY_ISSUERS",
        n_bootstrap=n_bootstrap,
        seed=seed,
    )

    all_common_unique_issuers = all_acc.append_fold(trained, te_prepared)
    ao_common_unique_issuers = ao_acc.append_fold(trained, te_annual_only)

    all_year_entry: dict[str, Any] = {
        "train_rows": int(tr_prepared.height),
        "train_positive_rows": int((tr_prepared["distress_target"] == 1).sum()),
        "train_unique_issuers": int(tr_prepared["issuer_id"].n_unique()),
        "train_unique_positive_issuers": int(
            tr_prepared.filter(pl.col("distress_target") == 1)[
                "issuer_id"
            ].n_unique()
        ),
        "train_prevalence": trained.train_prevalence,
        "oof_strategy": trained.oof_strategy,
        "temporal_validation_windows": dict(trained.temporal_validation_windows),
        "best_n_estimators": trained.best_n_estimators,
        "scale_pos_weight": trained.scale_pos_weight,
        "min_child_weight": trained.min_child_weight,
        "platt_slope": trained.platt_slope,
        "platt_intercept": trained.platt_intercept,
        "total_rows": test_eval["total_sample_count"],
        "n_rows": test_eval["common_sample_count"],
        "n_positives": test_eval["positive_count"],
        "unique_issuers": all_common_unique_issuers,
        "unique_positive_issuers": test_eval["unique_positive_issuers"],
        "test": test_eval,
    }
    ao_year_entry: dict[str, Any] = {
        "pit_cutoff": test_feature_cutoff.isoformat(),
        "pit_annual_only_issuer_count": len(pit_ao_ids),
        "total_rows": ao_eval["total_sample_count"],
        "n_rows": ao_eval["common_sample_count"],
        "n_positives": ao_eval["positive_count"],
        "unique_issuers": ao_common_unique_issuers,
        "unique_positive_issuers": ao_eval["unique_positive_issuers"],
        "test": ao_eval,
    }
    return None, all_year_entry, ao_year_entry, pit_ao_ids


def evaluate_annual_walk_forward(
    facts: pl.DataFrame,
    issuers: pl.DataFrame,
    regulatory_events: pl.DataFrame,
    *,
    test_years: Sequence[int] = (2021, 2022, 2023, 2024, 2025),
    as_of: date,
    features: tuple[str, ...] = ANNUAL_SECTOR_ADJUSTED_FEATURES,
    require_exact_filing: bool = True,
    statement_scope: str = "CONSOLIDATED",
    taxonomy_version: str | None = "VAS_TT200_2014",
    min_unique_positive_issuers: int = 3,
    n_bootstrap: int = 1000,
    seed: int = 42,
    strict_years: bool = False,
    statutory_delay_days: int = 0,
) -> dict[str, Any]:
    """Run 2-way purged walk-forward on corporate ANNUAL filings, reporting all & annual-only cohorts.

    Reuses ``train_distress_model``, ``evaluate_distress_models``,
    ``cluster_bootstrap_metrics``, ``paired_cluster_bootstrap_delta``,
    ``compute_calibration_ece``, and ``select_champion_model`` DRY from ``train.py``.
    Under Ruling R14 (``strict_years=False``), skips future years (``date(y, 1, 1) > as_of``),
    empty train/test folds, single-class train folds, and ``InsufficientModelData`` in
    ``train_distress_model`` while NEVER swallowing global ``ContractViolationError``.
    Under Ruling R19, each test year's ``annual_only_issuers`` slice is determined strictly
    PIT at that fold's own B-06 ``test_feature_cutoff`` (eliminating graduation lookahead),
    while ``issuer_count`` and ``exchange_breakdown`` report terminal ``as_of`` live-universe
    coverage alongside ``pit_union_issuer_count`` across evaluated folds.
    """
    caller = "evaluate_annual_walk_forward"
    validated_as_of = _validate_strict_date(as_of, name="as_of", caller=caller)
    requested_years = _validate_test_years(test_years, caller=caller)
    validated_features = _validate_features_contract(features, caller=caller)
    validated_exact = _validate_strict_bool(
        require_exact_filing, name="require_exact_filing", caller=caller
    )
    validated_strict_years = _validate_strict_bool(
        strict_years, name="strict_years", caller=caller
    )
    validated_scope = _validate_nonempty_str(
        statement_scope, name="statement_scope", caller=caller
    )
    if taxonomy_version is not None:
        _validate_nonempty_str(
            taxonomy_version, name="taxonomy_version", caller=caller
        )
    validated_min_pos = _validate_non_bool_int(
        min_unique_positive_issuers,
        name="min_unique_positive_issuers",
        caller=caller,
        minimum=1,
    )
    validated_n_boot = _validate_n_bootstrap(n_bootstrap, caller=caller)
    validated_seed = _validate_non_bool_int(seed, name="seed", caller=caller)
    validated_delay = _validate_non_bool_int(
        statutory_delay_days, name="statutory_delay_days", caller=caller, minimum=0
    )

    # Global contract checks fail closed upfront regardless of strict_years (Ruling R14).
    _prepare_regulatory_events(regulatory_events, as_of=validated_as_of)
    terminal_annual_only_ids = identify_annual_only_issuers(
        facts,
        issuers,
        as_of=validated_as_of,
        statement_scope=validated_scope,
        taxonomy_version=taxonomy_version,
        statutory_delay_days=validated_delay,
    )
    terminal_annual_only_sorted = sorted(terminal_annual_only_ids)
    exchange_breakdown = _compute_exchange_breakdown(issuers, terminal_annual_only_ids)

    skipped_years: list[int] = []
    skipped_year_reasons: dict[str, str] = {}

    def _record_skip(year: int, reason: str) -> None:
        key = str(year)
        if key in skipped_year_reasons:
            return
        clean = reason.strip() or "unspecified reason"
        skipped_years.append(year)
        skipped_year_reasons[key] = clean
        logger.warning(
            "Skipping ANNUAL-685 walk-forward year %d (strict_years=False): %s",
            year,
            clean,
        )

    if validated_strict_years:
        candidate_years = requested_years
    else:
        candidate_years = []
        for yr in requested_years:
            if date(yr, 1, 1) <= validated_as_of:
                candidate_years.append(yr)
            else:
                _record_skip(
                    yr,
                    f"test year start {date(yr, 1, 1).isoformat()} exceeds PIT as_of {validated_as_of.isoformat()}",
                )

    splits_by_year = (
        build_annual_pit_splits(
            facts,
            issuers,
            regulatory_events,
            test_years=candidate_years,
            as_of=validated_as_of,
            require_exact_filing=validated_exact,
            statement_scope=validated_scope,
            taxonomy_version=taxonomy_version,
            statutory_delay_days=validated_delay,
        )
        if candidate_years
        else {}
    )

    evaluated_years: list[int] = []
    all_per_year: dict[str, Any] = {}
    ao_per_year: dict[str, Any] = {}
    pit_union_ao_ids: set[str] = set()
    all_acc = _CohortAccumulator()
    ao_acc = _CohortAccumulator()

    for yr in candidate_years:
        skip_reason, all_entry, ao_entry, pit_ao_ids = _evaluate_single_annual_year(
            yr=yr,
            fold_pair=splits_by_year[yr],
            facts=facts,
            issuers=issuers,
            as_of=validated_as_of,
            features=validated_features,
            statement_scope=validated_scope,
            taxonomy_version=taxonomy_version,
            min_unique_positive_issuers=validated_min_pos,
            n_bootstrap=validated_n_boot,
            seed=validated_seed,
            strict_years=validated_strict_years,
            statutory_delay_days=validated_delay,
            all_acc=all_acc,
            ao_acc=ao_acc,
        )
        if skip_reason is not None:
            _record_skip(yr, skip_reason)
            continue
        assert all_entry is not None and ao_entry is not None
        evaluated_years.append(yr)
        pit_union_ao_ids.update(pit_ao_ids)
        all_per_year[str(yr)] = all_entry
        ao_per_year[str(yr)] = ao_entry

    all_summary = all_acc.summarize(n_bootstrap=validated_n_boot, seed=validated_seed)
    ao_summary = ao_acc.summarize(n_bootstrap=validated_n_boot, seed=validated_seed)

    ordered_skipped = sorted(set(skipped_years))
    ordered_reasons = {str(y): skipped_year_reasons[str(y)] for y in ordered_skipped}
    pit_union_frozen = frozenset(pit_union_ao_ids)

    return {
        "model_track": "ANNUAL-685",
        "as_of": validated_as_of.isoformat(),
        "statement_scope": validated_scope,
        "taxonomy_version": taxonomy_version,
        "require_exact_filing": validated_exact,
        "statutory_delay_days": validated_delay,
        "features": list(validated_features),
        "test_years": requested_years,
        "evaluated_years": evaluated_years,
        "skipped_years": ordered_skipped,
        "skipped_year_reasons": ordered_reasons,
        "annual_only_issuer_ids": terminal_annual_only_sorted,
        "all_issuers": {
            "per_year": all_per_year,
            **all_summary,
        },
        "annual_only_issuers": {
            "cohort_definition": "PIT_PER_FOLD_AT_TEST_FEATURE_CUTOFF",
            "issuer_count": len(terminal_annual_only_ids),
            "terminal_as_of_issuer_count": len(terminal_annual_only_ids),
            "pit_union_issuer_count": len(pit_union_frozen),
            "pit_union_exchange_breakdown": _compute_exchange_breakdown(
                issuers, pit_union_frozen
            ),
            "evaluated_issuer_count": ao_summary["unique_issuers"],
            "exchange_breakdown": exchange_breakdown,
            "per_year": ao_per_year,
            **ao_summary,
        },
    }
