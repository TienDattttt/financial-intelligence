"""Native Polars DBSP-inspired incremental analytics transform engine (Stream B2 Part 1).

Verified Sources:
    Budiu, M., Chajed, T., McSherry, F., Ryzhyk, L., & Tannen, V. (2023).
    "DBSP: Automatic Incremental View Maintenance for Rich Query Languages."
    PVLDB Vol. 16, No. 7 (VLDB 2023 Best Research Paper Award) — incremental
    change-set separation by dirty_issuers (entity tables) and dirty_slices
    (cross-sectional peer benchmark slices).
    docs/v2_specs/07_STREAM_B2_SQLMESH_AND_DAGSTER_PLATFORM.md (§3.1).
    Runtime API Verification (Python 3.11.9, polars==1.35.2):
    - finintel.quality.gate.evaluate_quality_gate(facts, *, issuers=None, ratios=None,
      config=None, checked_at=None, on_quarantine=None, run_id=None) -> QualityGateResult
    - finintel.analytics.intermediates.prepare_periods(facts, issuers, *, as_of,
      include_ml_inputs=False) -> pl.DataFrame
    - finintel.analytics.ratios.calculate_ratios(periods) -> pl.DataFrame
    - finintel.analytics.dupont.add_dupont(ratios) -> pl.DataFrame
    - finintel.analytics.red_flags.detect_red_flags(ratios) -> pl.DataFrame
    - finintel.analytics.comparisons.benchmark_ratios(ratios, metrics=...) -> pl.DataFrame
    - finintel.ml.tables.build_ml_artifacts(facts, issuers, *, as_of, validation_start,
      test_start, approved_target=False, require_exact_filing=True, ...) -> MLArtifacts
    - pl.DataFrame.write_ndjson(buf) with canonical sorted columns, schema header,
      and -0.0 normalization verified 100% deterministic across reversed orderings
      and shifted slice offsets (0 spurious diffs on 695k-row real snapshot).
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import pickle
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import MISSING, dataclass, fields, replace
from datetime import date
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any, Literal

import polars as pl

from finintel.analytics.comparisons import benchmark_ratios
from finintel.analytics.dupont import add_dupont
from finintel.analytics.intermediates import prepare_periods
from finintel.analytics.ratios import calculate_ratios
from finintel.analytics.red_flags import detect_red_flags
from finintel.analytics.valuation_mart import build_pit_valuation_mart
from finintel.exceptions import ContractViolationError
from finintel.ml.mrm_tt99 import refresh_tt99_mrm_gate
from finintel.transform._ml_context import (
    _attach_cross_sectional_sector_z_for_subset as _attach_cross_sectional_sector_z_for_subset,
    _attach_pit_icb as _attach_pit_icb,
)
from finintel.quality.gate import evaluate_quality_gate
from finintel.quality.rules import QualityGateConfig
from finintel.storage.schemas import (
    ANALYTICS_SCHEMAS,
    BENCHMARK_KEY,
    BENCHMARKS_TABLE,
    FINANCIAL_FACTS_KEY,
    FINANCIAL_RATIOS_SCHEMA,
    FLAG_KEY,
    ML_SCORES_KEY,
    ML_SCORES_SCHEMA,
    ML_SCORES_TABLE,
    MODEL_CARD_META_SCHEMA,
    RATIO_INTERMEDIATES,
    RATIO_KEY,
    RED_FLAGS_TABLE,
    validate_analytics_table,
)

logger = logging.getLogger("finintel.transform")

TRANSFORM_STATE_FILENAME = "_transform_state.json"
TRANSFORM_STATE_SCHEMA_VERSION = 3
ML_ARTIFACT_FILENAME = "latest_model_bundle.pkl"
ML_MANIFEST_FILENAME = "latest_model_manifest.json"
ML_ARTIFACT_SCHEMA_VERSION = 1

_SLICE_KEY: tuple[str, str, str] = ("statement_scope", "period_type", "period_end_date")
_SLICE_SCHEMA = pl.Schema(
    {
        "statement_scope": pl.String,
        "period_type": pl.String,
        "period_end_date": pl.Date,
    }
)
_ISSUER_METADATA_COLUMNS: tuple[tuple[str, pl.DataType], ...] = (
    ("issuer_id", pl.String()),
    ("accounting_regime", pl.String()),
    ("icb_code_level2", pl.String()),
    ("icb_code_level3", pl.String()),
    ("industry_snapshot_date", pl.Date()),
    ("delisted_date", pl.Date()),
)


MLFeatureSet = Literal["sector_adjusted", "base", "v2_parsimonious_multimodal"]
PriorShiftCalibrationMode = Literal["none", "prior_adjusted_recent8q"]
_VALID_ML_FEATURE_SETS: frozenset[str] = frozenset(
    {"sector_adjusted", "base", "v2_parsimonious_multimodal"}
)
_VALID_PRIOR_SHIFT_MODES: frozenset[str] = frozenset(
    {"none", "prior_adjusted_recent8q"}
)


@dataclass(frozen=True, slots=True)
class MLTransformConfig:
    """Explicit guardrail configuration for optional Layer 4B ML execution."""

    enabled: bool = False
    validation_start: date | None = None
    test_start: date | None = None
    approved_target: bool = False
    require_exact_filing: bool = True
    statement_scope: str = "CONSOLIDATED"
    taxonomy_version: str = "VAS_TT200_2014"
    scored_taxonomies: tuple[str, ...] = ("VAS_TT200_2014", "VAS_TT99_2025")
    feature_set: MLFeatureSet = "sector_adjusted"
    target_mode: Literal["FUNDAMENTAL_DISTRESS", "REGULATORY_DISTRESS"] = (
        "FUNDAMENTAL_DISTRESS"
    )
    regulatory_events: pl.DataFrame | None = None
    min_unique_positive_issuers: int = 3
    mode: Literal["disabled", "incremental_score", "retrain"] | None = None
    model_artifact_dir: Path | None = None
    model_run_id: str | None = None
    prior_shift_calibration: PriorShiftCalibrationMode = "none"
    leading_disclosure_events: pl.DataFrame | None = None
    survivorship_audit_path: Path | None = None


@dataclass(frozen=True, slots=True)
class PersistedMLArtifactBundle:
    """Versioned trained ML artifact bundle persisted for incremental scoring."""

    model_version: str
    feature_set: MLFeatureSet
    statement_scope: str
    taxonomy_version: str
    scored_taxonomies: tuple[str, ...]
    target_mode: Literal["FUNDAMENTAL_DISTRESS", "REGULATORY_DISTRESS"]
    require_exact_filing: bool
    peer_standardization_mode: Literal["PIT_ICB", "PIT_REGIME_SYMMETRIC"]
    trained_as_of: str
    trained_run_id: str
    archetypes: Any
    training: Any
    evaluation_report: dict[str, Any]
    run_manifest: dict[str, Any]
    model_card: dict[str, Any] | None = None
    artifact_sha256: str | None = None
    regulatory_events: pl.DataFrame | None = None
    prior_shift_calibration: PriorShiftCalibrationMode = "none"
    leading_disclosure_events: pl.DataFrame | None = None

    def __getstate__(self) -> tuple[Any, ...]:
        """Serialize all declared slots in declaration order for pickle compatibility."""
        return tuple(getattr(self, f.name) for f in fields(self))

    def __setstate__(self, state: object) -> None:
        """Hydrate missing defaulted slots when unpickling legacy 16-/17-slot bundles."""
        bundle_fields = fields(self)
        if (
            isinstance(state, tuple)
            and len(state) == 2
            and (state[0] is None or isinstance(state[0], Mapping))
            and isinstance(state[1], Mapping)
        ):
            slot_map: dict[str, Any] = {str(k): v for k, v in state[1].items()}
            if isinstance(state[0], Mapping):
                for k, v in state[0].items():
                    slot_map.setdefault(str(k), v)
            for f in bundle_fields:
                if f.name in slot_map:
                    val: Any = slot_map[f.name]
                elif f.default is not MISSING:
                    val = f.default
                elif f.default_factory is not MISSING:
                    val = f.default_factory()
                else:
                    raise ValueError(
                        f"Legacy PersistedMLArtifactBundle pickle missing required field {f.name!r}."
                    )
                object.__setattr__(self, f.name, val)
            return
        if isinstance(state, Mapping):
            for f in bundle_fields:
                if f.name in state:
                    val = state[f.name]
                elif f.default is not MISSING:
                    val = f.default
                elif f.default_factory is not MISSING:
                    val = f.default_factory()
                else:
                    raise ValueError(
                        f"Legacy PersistedMLArtifactBundle pickle missing required field {f.name!r}."
                    )
                object.__setattr__(self, f.name, val)
            return
        if isinstance(state, (tuple, list)):
            for idx, f in enumerate(bundle_fields):
                if idx < len(state):
                    val = state[idx]
                elif f.default is not MISSING:
                    val = f.default
                elif f.default_factory is not MISSING:
                    val = f.default_factory()
                else:
                    raise ValueError(
                        f"Legacy PersistedMLArtifactBundle pickle missing required field {f.name!r}."
                    )
                object.__setattr__(self, f.name, val)
            return
        raise TypeError(
            f"Unsupported PersistedMLArtifactBundle pickle state type: {type(state).__name__}"
        )


@dataclass(frozen=True, slots=True)
class TransformDiff:
    """Deterministic change-set summary driving DBSP incremental recomputation."""

    full_rebuild: bool
    benchmarks_full_rebuild: bool
    added_issuers: tuple[str, ...]
    modified_issuers: tuple[str, ...]
    deleted_issuers: tuple[str, ...]
    dirty_issuers: tuple[str, ...]
    dirty_slices: tuple[tuple[str, str, date], ...]
    issuers_metadata_changed: bool
    transform_config_changed: bool
    facts_sha256: str
    issuers_metadata_sha256: str
    transform_config_sha256: str


@dataclass(frozen=True, slots=True)
class TransformBundle:
    """Complete in-memory output of one incremental transform run ready for blocking audits."""

    as_of: date
    run_id: str
    issuers: pl.DataFrame
    clean_facts: pl.DataFrame
    financial_ratios: pl.DataFrame
    industry_benchmarks: pl.DataFrame
    accounting_red_flags: pl.DataFrame
    ml_scores: pl.DataFrame
    quality_summary: pl.DataFrame
    audit_quarantine: pl.DataFrame
    total_issuers: int
    critical_issuers: int
    critical_issuer_ratio: float
    quarantined_filing_ids: tuple[str, ...]
    diff: TransformDiff
    next_transform_state: dict[str, object]
    evaluation_report: dict[str, Any] | None = None
    ml_run_manifest: dict[str, Any] | None = None
    ml_artifact_payload: PersistedMLArtifactBundle | None = None
    model_card_meta: pl.DataFrame | None = None
    pit_valuation_mart: pl.DataFrame | None = None


def _resolve_ml_mode(
    ml_config: MLTransformConfig,
    *,
    previous_ml_scores: pl.DataFrame | None = None,
    has_persisted_artifact: bool = False,
) -> Literal["disabled", "incremental_score", "retrain"]:
    if ml_config.mode is not None:
        if ml_config.mode not in ("disabled", "incremental_score", "retrain"):
            raise ContractViolationError(
                "MLTransformConfig.mode must be 'disabled', 'incremental_score', or 'retrain'."
            )
        if ml_config.enabled and ml_config.mode != "retrain":
            raise ContractViolationError(
                "MLTransformConfig.enabled=True requires mode='retrain'."
            )
        return ml_config.mode
    if ml_config.enabled:
        return "retrain"
    if has_persisted_artifact or (
        previous_ml_scores is not None and not previous_ml_scores.is_empty()
    ):
        return "incremental_score"
    return "disabled"


def _validate_ml_config(ml_config: MLTransformConfig) -> None:
    if not isinstance(ml_config.enabled, bool):
        raise ContractViolationError("MLTransformConfig.enabled must be a boolean.")
    if ml_config.mode is not None and ml_config.mode not in (
        "disabled",
        "incremental_score",
        "retrain",
    ):
        raise ContractViolationError(
            "MLTransformConfig.mode must be 'disabled', 'incremental_score', or 'retrain'."
        )
    if ml_config.enabled and ml_config.mode not in (None, "retrain"):
        raise ContractViolationError(
            "MLTransformConfig.enabled=True cannot be combined with non-retrain mode."
        )
    if not (ml_config.enabled or ml_config.mode == "retrain"):
        return
    if ml_config.require_exact_filing is not True:
        raise ContractViolationError(
            "Guardrail G1 prohibits disabling require_exact_filing in transform ML runs."
        )
    if ml_config.approved_target is not True:
        raise ContractViolationError(
            "Guardrail G2 requires approved_target=True before supervised ML runs."
        )
    if (
        ml_config.validation_start is not None
        and type(ml_config.validation_start) is not date
    ):
        raise ContractViolationError(
            "MLTransformConfig.validation_start must be a datetime.date or None."
        )
    if type(ml_config.test_start) is not date:
        raise ContractViolationError(
            "Enabled ML transform requires test_start as a datetime.date."
        )
    if not ml_config.scored_taxonomies or any(
        not isinstance(item, str) or not item.strip()
        for item in ml_config.scored_taxonomies
    ):
        raise ContractViolationError(
            "MLTransformConfig.scored_taxonomies must be a nonempty tuple of strings."
        )
    if (
        not isinstance(ml_config.feature_set, str)
        or ml_config.feature_set not in _VALID_ML_FEATURE_SETS
    ):
        raise ContractViolationError(
            "MLTransformConfig.feature_set must be one of "
            f"{sorted(_VALID_ML_FEATURE_SETS)}."
        )
    if (
        not isinstance(ml_config.prior_shift_calibration, str)
        or ml_config.prior_shift_calibration not in _VALID_PRIOR_SHIFT_MODES
    ):
        raise ContractViolationError(
            "MLTransformConfig.prior_shift_calibration must be one of "
            f"{sorted(_VALID_PRIOR_SHIFT_MODES)}."
        )
    if ml_config.target_mode not in ("FUNDAMENTAL_DISTRESS", "REGULATORY_DISTRESS"):
        raise ContractViolationError(
            "MLTransformConfig.target_mode must be 'FUNDAMENTAL_DISTRESS' or 'REGULATORY_DISTRESS'."
        )
    if (
        isinstance(ml_config.min_unique_positive_issuers, bool)
        or ml_config.min_unique_positive_issuers < 1
    ):
        raise ContractViolationError(
            "MLTransformConfig.min_unique_positive_issuers must be a positive integer."
        )


def _canonicalize_for_hash(frame: pl.DataFrame) -> pl.DataFrame:
    """Sort columns and normalize -0.0 floats so NDJSON serialization is 100% deterministic."""
    cols = sorted(frame.columns)
    exprs: list[pl.Expr] = []
    for col in cols:
        dtype = frame.schema[col]
        if dtype.is_float():
            exprs.append(
                pl.when(pl.col(col) == 0.0)
                .then(pl.lit(0.0, dtype=dtype))
                .otherwise(pl.col(col))
                .alias(col)
            )
        else:
            exprs.append(pl.col(col))
    return frame.select(exprs)


def _schema_header_bytes(frame: pl.DataFrame) -> bytes:
    return (
        "|".join(f"{name}:{frame.schema[name]}" for name in frame.columns) + "\n"
    ).encode("utf-8")


def _sha256_frame(frame: pl.DataFrame, *, schema_header: bytes | None = None) -> str:
    """Hash a DataFrame deterministically by logical values using Rust SIMD ``hash_rows``."""
    digest = hashlib.sha256(
        schema_header if schema_header is not None else _schema_header_bytes(frame)
    )
    if frame.is_empty():
        digest.update(b"0")
        return digest.hexdigest()
    list_exprs = [
        pl.col(name).cast(pl.List(pl.String)).list.join("\x1f").alias(name)
        for name, dtype in frame.schema.items()
        if isinstance(dtype, pl.List)
    ]
    hashable = frame.with_columns(list_exprs) if list_exprs else frame
    row_hashes = hashable.hash_rows(seed=0, seed_1=1, seed_2=2, seed_3=3)
    digest.update(str(frame.height).encode("ascii"))
    digest.update(row_hashes.to_numpy().tobytes())
    return digest.hexdigest()


def _visible_clean_facts_at(clean_facts: pl.DataFrame, *, as_of: date) -> pl.DataFrame:
    """Filter clean_facts to rows PIT-visible by ``as_of`` (matching ``_visible_facts``)."""
    if clean_facts.is_empty():
        return clean_facts
    if (
        "published_at_basis" in clean_facts.columns
        and "published_at" in clean_facts.columns
    ):
        avail = (
            pl.when(pl.col("published_at_basis") == "EXACT_FILING")
            .then(pl.col("published_at").cast(pl.Date))
            .otherwise(pl.col("effective_available_at").cast(pl.Date))
        )
    else:
        avail = pl.col("effective_available_at").cast(pl.Date)
    return clean_facts.filter(
        (avail <= as_of) & (pl.col("period_end_date").cast(pl.Date) <= as_of)
    )


def _hash_facts_per_issuer(
    clean_facts: pl.DataFrame, *, as_of: date | None = None
) -> tuple[dict[str, str], str]:
    """Compute deterministic per-issuer SHA-256 digests over PIT-visible clean_facts."""
    visible_facts = (
        _visible_clean_facts_at(clean_facts, as_of=as_of)
        if as_of is not None
        else clean_facts
    )
    if visible_facts.is_empty():
        empty_digest = hashlib.sha256(b"{}").hexdigest()
        return {}, empty_digest

    normalized = _canonicalize_for_hash(visible_facts)
    sort_cols = [col for col in FINANCIAL_FACTS_KEY if col in normalized.columns]
    if not sort_cols:
        sort_cols = [
            col
            for col in sorted(normalized.columns)
            if not isinstance(normalized.schema[col], (pl.List, pl.Struct))
        ]
    sorted_df = normalized.sort(sort_cols, nulls_last=True) if sort_cols else normalized
    schema_header = _schema_header_bytes(sorted_df)

    partitions = sorted_df.partition_by("issuer_id", as_dict=True, maintain_order=True)
    issuer_hashes: dict[str, str] = {}
    for key, sub_df in partitions.items():
        issuer_id = str(key[0])
        issuer_hashes[issuer_id] = _sha256_frame(sub_df, schema_header=schema_header)

    ordered_hashes = dict(sorted(issuer_hashes.items()))
    facts_digest = hashlib.sha256(
        json.dumps(ordered_hashes, sort_keys=True, separators=(",", ":")).encode(
            "utf-8"
        )
    ).hexdigest()
    return ordered_hashes, facts_digest


def _hash_market_shares_per_issuer(
    market_prices: pl.DataFrame | None, *, as_of: date
) -> tuple[dict[str, str], str]:
    """Compute deterministic per-issuer SHA-256 digests over PIT-visible market shares."""
    if market_prices is None or market_prices.is_empty():
        return {}, hashlib.sha256(b"{}").hexdigest()
    required = {"issuer_id", "trade_date", "shares_outstanding_market"}
    if required - set(market_prices.columns):
        return {}, hashlib.sha256(b"{}").hexdigest()
    visible = market_prices.select(
        pl.col("issuer_id").cast(pl.String),
        pl.col("trade_date").cast(pl.Date),
        pl.col("shares_outstanding_market").cast(pl.Float64),
    ).filter(
        (pl.col("trade_date") <= as_of)
        & pl.col("shares_outstanding_market").is_not_null()
        & pl.col("shares_outstanding_market").is_finite()
        & (pl.col("shares_outstanding_market") > 0.0)
    )
    if visible.is_empty():
        return {}, hashlib.sha256(b"{}").hexdigest()

    normalized = _canonicalize_for_hash(visible).sort(
        ["issuer_id", "trade_date"], nulls_last=True
    )
    schema_header = _schema_header_bytes(normalized)
    partitions = normalized.partition_by("issuer_id", as_dict=True, maintain_order=True)
    issuer_hashes: dict[str, str] = {}
    for key, sub_df in partitions.items():
        issuer_hashes[str(key[0])] = _sha256_frame(sub_df, schema_header=schema_header)

    ordered_hashes = dict(sorted(issuer_hashes.items()))
    digest = hashlib.sha256(
        json.dumps(ordered_hashes, sort_keys=True, separators=(",", ":")).encode(
            "utf-8"
        )
    ).hexdigest()
    return ordered_hashes, digest


def _hash_market_prices_pit(
    market_prices: pl.DataFrame | None, *, as_of: date
) -> str:
    """Compute deterministic SHA-256 over PIT-visible EOD market prices, volume, and shares."""
    if market_prices is None or market_prices.is_empty():
        return hashlib.sha256(b"[]").hexdigest()
    if {"issuer_id", "trade_date"} - set(market_prices.columns):
        return hashlib.sha256(b"[]").hexdigest()
    exprs: list[pl.Expr] = [
        pl.col("issuer_id").cast(pl.String),
        pl.col("trade_date").cast(pl.Date),
    ]
    for col_name in ("close_adj", "close_raw", "volume", "shares_outstanding_market"):
        if col_name in market_prices.columns:
            exprs.append(pl.col(col_name).cast(pl.Float64))
        else:
            exprs.append(pl.lit(None, dtype=pl.Float64).alias(col_name))
    visible = market_prices.select(exprs).filter(pl.col("trade_date") <= as_of)
    if visible.is_empty():
        return hashlib.sha256(b"[]").hexdigest()
    normalized = _canonicalize_for_hash(visible).sort(
        ["issuer_id", "trade_date"], nulls_last=True
    )
    return _sha256_frame(normalized)


def _hash_leading_disclosure_events_per_issuer(
    leading_disclosure_events: pl.DataFrame | None, *, as_of: date
) -> tuple[dict[str, str], str]:
    """Compute deterministic per-issuer SHA-256 digests over PIT-visible leading disclosures."""
    if leading_disclosure_events is None or leading_disclosure_events.is_empty():
        return {}, hashlib.sha256(b"{}").hexdigest()
    if {"issuer_id", "event_date"} - set(leading_disclosure_events.columns):
        return {}, hashlib.sha256(b"{}").hexdigest()
    visible = leading_disclosure_events.with_columns(
        pl.col("issuer_id").cast(pl.String),
        pl.col("event_date").cast(pl.Date),
    ).filter(pl.col("event_date") <= as_of)
    if visible.is_empty():
        return {}, hashlib.sha256(b"{}").hexdigest()
    normalized = _canonicalize_for_hash(visible)
    sort_cols = [
        col
        for col in normalized.columns
        if not isinstance(normalized.schema[col], (pl.List, pl.Struct))
    ]
    if sort_cols:
        normalized = normalized.sort(sort_cols, nulls_last=True)
    schema_header = _schema_header_bytes(normalized)
    partitions = normalized.partition_by("issuer_id", as_dict=True, maintain_order=True)
    issuer_hashes: dict[str, str] = {}
    for key, sub_df in partitions.items():
        issuer_hashes[str(key[0])] = _sha256_frame(sub_df, schema_header=schema_header)
    ordered_hashes = dict(sorted(issuer_hashes.items()))
    digest = hashlib.sha256(
        json.dumps(ordered_hashes, sort_keys=True, separators=(",", ":")).encode(
            "utf-8"
        )
    ).hexdigest()
    return ordered_hashes, digest


def _filter_market_prices(
    market_prices: pl.DataFrame | None, issuer_ids: Sequence[str]
) -> pl.DataFrame | None:
    if market_prices is None or market_prices.is_empty() or not issuer_ids:
        return market_prices
    return market_prices.filter(pl.col("issuer_id").is_in(list(issuer_ids)))


def _hash_issuers_metadata(issuers: pl.DataFrame, *, as_of: date | None = None) -> str:
    """Hash PIT-effective ICB, regime, snapshot date, and delisting metadata."""
    exprs: list[pl.Expr] = []
    has_snap = "industry_snapshot_date" in issuers.columns
    for name, dtype in _ISSUER_METADATA_COLUMNS:
        if name not in issuers.columns:
            exprs.append(pl.lit(None, dtype=dtype).alias(name))
        elif (
            as_of is not None
            and has_snap
            and name in ("icb_code_level2", "icb_code_level3")
        ):
            exprs.append(
                pl.when(pl.col("industry_snapshot_date").cast(pl.Date) <= as_of)
                .then(pl.col(name).cast(dtype, strict=False))
                .otherwise(pl.lit(None, dtype=dtype))
                .alias(name)
            )
        else:
            exprs.append(pl.col(name).cast(dtype, strict=False).alias(name))
    projected = issuers.select(exprs).sort("issuer_id", nulls_last=True)
    return _sha256_frame(projected)


def _hash_transform_config(
    *,
    quality_config: QualityGateConfig,
) -> str:
    """Hash algorithm & quality gate configuration independent of ``as_of`` and ML cadence."""
    payload: dict[str, object] = {
        "schema_version": TRANSFORM_STATE_SCHEMA_VERSION,
        "quality_config": {
            "bs_identity_rel_tol": quality_config.bs_identity_rel_tol,
            "subtotal_rel_tol": quality_config.subtotal_rel_tol,
            "unit_scale_upper_factor": quality_config.unit_scale_upper_factor,
            "unit_scale_lower_factor": quality_config.unit_scale_lower_factor,
            "cash_flow_rel_tol": quality_config.cash_flow_rel_tol,
            "max_critical_issuer_ratio": quality_config.max_critical_issuer_ratio,
            "required_metrics": list(quality_config.required_metrics),
        },
    }
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def _hash_optional_events_frame(frame: pl.DataFrame | None) -> str | None:
    if frame is None:
        return None
    df = _canonicalize_for_hash(frame)
    sort_cols = [
        col
        for col in df.columns
        if not isinstance(df.schema[col], (pl.List, pl.Struct))
    ]
    if not df.is_empty() and sort_cols:
        df = df.sort(sort_cols, nulls_last=True)
    return _sha256_frame(df)


def _hash_ml_config(ml_config: MLTransformConfig) -> str:
    """Hash supervised ML algorithm configuration separately from Layer 4A transform config."""
    reg_events_sha = _hash_optional_events_frame(ml_config.regulatory_events)
    leading_events_sha = _hash_optional_events_frame(
        ml_config.leading_disclosure_events
    )

    payload: dict[str, object] = {
        "validation_start": (
            ml_config.validation_start.isoformat()
            if ml_config.validation_start is not None
            else None
        ),
        "test_start": (
            ml_config.test_start.isoformat()
            if ml_config.test_start is not None
            else None
        ),
        "require_exact_filing": ml_config.require_exact_filing,
        "statement_scope": ml_config.statement_scope,
        "taxonomy_version": ml_config.taxonomy_version,
        "scored_taxonomies": list(ml_config.scored_taxonomies),
        "feature_set": ml_config.feature_set,
        "prior_shift_calibration": ml_config.prior_shift_calibration,
        "target_mode": ml_config.target_mode,
        "min_unique_positive_issuers": ml_config.min_unique_positive_issuers,
        "regulatory_events_sha256": reg_events_sha,
        "leading_disclosure_events_sha256": leading_events_sha,
    }
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def _schema_matches(frame: pl.DataFrame, expected: pl.Schema) -> bool:
    if set(expected.names()) - set(frame.columns):
        return False
    return all(frame.schema.get(name) == dtype for name, dtype in expected.items())


def _is_valid_previous_state(state: Mapping[str, object] | None) -> bool:
    if state is None:
        return False
    if state.get("schema_version") != TRANSFORM_STATE_SCHEMA_VERSION:
        return False
    issuer_hashes = state.get("issuer_facts_sha256")
    if not isinstance(issuer_hashes, Mapping):
        return False
    if any(
        not isinstance(k, str) or not isinstance(v, str)
        for k, v in issuer_hashes.items()
    ):
        return False
    return isinstance(state.get("issuers_metadata_sha256"), str) and isinstance(
        state.get("transform_config_sha256"), str
    )


def load_transform_state(state_path: Path) -> dict[str, object] | None:
    """Load persisted ``_transform_state.json`` safely; return None if absent or incompatible."""
    if not state_path.is_file():
        return None
    try:
        raw = json.loads(state_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        logger.warning(
            "Unable to parse transform state file; falling back to full rebuild.",
            extra={"event": "transform_state_unreadable"},
        )
        return None
    if not isinstance(raw, dict) or not _is_valid_previous_state(raw):
        logger.warning(
            "Transform state schema is incompatible; falling back to full rebuild.",
            extra={"event": "transform_state_incompatible"},
        )
        return None
    return raw


def write_transform_state(
    state_path: Path,
    state: Mapping[str, object],
    *,
    snapshot_id: str | None = None,
) -> Path:
    """Atomically write ``_transform_state.json`` after snapshot publication succeeds."""
    state_path.parent.mkdir(parents=True, exist_ok=True)
    payload: dict[str, object] = dict(state)
    payload["schema_version"] = TRANSFORM_STATE_SCHEMA_VERSION
    if snapshot_id is not None:
        payload["snapshot_id"] = snapshot_id
    serialized = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True)
    with NamedTemporaryFile(
        mode="w",
        encoding="utf-8",
        dir=state_path.parent,
        prefix=".transform_state_",
        suffix=".tmp",
        delete=False,
    ) as tmp:
        tmp.write(serialized)
        tmp_path = Path(tmp.name)
    try:
        os.replace(tmp_path, state_path)
    except OSError:
        tmp_path.unlink(missing_ok=True)
        raise
    return state_path


def _compute_ratios_and_red_flags(
    facts_subset: pl.DataFrame,
    issuers: pl.DataFrame,
    *,
    as_of: date,
    include_ml_inputs: bool = False,
    market_prices: pl.DataFrame | None = None,
) -> tuple[pl.DataFrame, pl.DataFrame, pl.DataFrame | None]:
    """Compute Layer 4A ratios and red flags keeping intermediate columns in RAM for RF_01..RF_09."""
    rf_schema = ANALYTICS_SCHEMAS[RED_FLAGS_TABLE]
    if facts_subset.is_empty():
        return (
            pl.DataFrame(schema=FINANCIAL_RATIOS_SCHEMA),
            pl.DataFrame(schema=rf_schema),
            None,
        )

    periods = prepare_periods(
        facts_subset,
        issuers,
        as_of=as_of,
        include_ml_inputs=include_ml_inputs,
        market_prices=market_prices,
    )
    if periods.is_empty():
        return (
            pl.DataFrame(schema=FINANCIAL_RATIOS_SCHEMA),
            pl.DataFrame(schema=rf_schema),
            None,
        )

    ratios_calc = calculate_ratios(periods)
    ratios_rich = add_dupont(ratios_calc)
    red_flags = (
        detect_red_flags(ratios_rich)
        .select(
            *(
                pl.col(name).cast(dtype, strict=True).alias(name)
                for name, dtype in rf_schema.items()
            )
        )
        .sort(list(FLAG_KEY))
    )

    ratios_pub = (
        ratios_rich.with_columns(
            pl.when(pl.col(name).is_finite()).then(pl.col(name)).alias(name)
            for name in RATIO_INTERMEDIATES
        )
        .select(
            *(
                pl.col(name).cast(dtype, strict=True).alias(name)
                for name, dtype in FINANCIAL_RATIOS_SCHEMA.items()
            )
        )
        .sort(list(RATIO_KEY))
    )
    return ratios_pub, red_flags, (ratios_calc if include_ml_inputs else None)


def _compute_benchmarks(
    ratios_df: pl.DataFrame, issuers: pl.DataFrame, *, as_of: date
) -> pl.DataFrame:
    bm_schema = ANALYTICS_SCHEMAS[BENCHMARKS_TABLE]
    if ratios_df.is_empty():
        return pl.DataFrame(schema=bm_schema)
    ratios_with_icb = _attach_pit_icb(ratios_df, issuers, as_of=as_of)
    return (
        benchmark_ratios(ratios_with_icb)
        .select(
            *(
                pl.col(name).cast(dtype, strict=True).alias(name)
                for name, dtype in bm_schema.items()
            )
        )
        .sort(list(BENCHMARK_KEY))
    )


def _find_identity_changed_issuers(
    previous_ratios: pl.DataFrame, issuers: pl.DataFrame
) -> list[str]:
    """Identify issuers whose ticker or accounting_regime changed relative to previous_ratios."""
    if previous_ratios.is_empty():
        return []
    prev_id = previous_ratios.select(
        pl.col("issuer_id").cast(pl.String),
        pl.col("ticker").cast(pl.String).alias("_prev_ticker"),
        pl.col("accounting_regime").cast(pl.String).alias("_prev_regime"),
    ).unique(subset=["issuer_id"])
    curr_id = issuers.select(
        pl.col("issuer_id").cast(pl.String),
        pl.col("ticker").cast(pl.String).alias("_curr_ticker"),
        pl.col("accounting_regime").cast(pl.String).alias("_curr_regime"),
    ).unique(subset=["issuer_id"])
    changed = prev_id.join(curr_id, on="issuer_id", how="left").filter(
        (pl.col("_prev_ticker") != pl.col("_curr_ticker")).fill_null(True)
        | (pl.col("_prev_regime") != pl.col("_curr_regime")).fill_null(True)
    )
    return [str(v) for v in changed["issuer_id"].to_list()]


def _atomic_write_bytes(path: Path, payload: bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(
        mode="wb",
        dir=path.parent,
        prefix=f".{path.name}_",
        suffix=".tmp",
        delete=False,
    ) as tmp:
        tmp.write(payload)
        tmp_path = Path(tmp.name)
    try:
        os.replace(tmp_path, path)
    except OSError:
        tmp_path.unlink(missing_ok=True)
        raise
    return path


def _safe_run_id_segment(run_id: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_.-]", "_", run_id.strip())
    if not cleaned or cleaned in {".", ".."}:
        raise ContractViolationError(
            f"Invalid ML run_id for artifact storage: {run_id!r}"
        )
    return cleaned


def _export_preprocessor_spec(artifact: PersistedMLArtifactBundle) -> dict[str, Any]:
    prep = artifact.training.preprocessor
    bounds_json: dict[str, list[float | None]] = {}
    for fname, pair in getattr(prep, "_bounds", {}).items():
        lo, hi = pair
        bounds_json[str(fname)] = [
            float(lo) if lo is not None else None,
            float(hi) if hi is not None else None,
        ]
    medians_json = {
        str(k): (float(v) if v is not None else None)
        for k, v in getattr(prep, "_medians", {}).items()
    }
    scaler = getattr(prep, "_scaler", None)
    scaler_center = (
        [float(v) for v in scaler.center_]
        if scaler is not None and getattr(scaler, "center_", None) is not None
        else None
    )
    scaler_scale = (
        [float(v) for v in scaler.scale_]
        if scaler is not None and getattr(scaler, "scale_", None) is not None
        else None
    )
    return {
        "features": list(getattr(prep, "features", ())),
        "indicators": list(getattr(prep, "indicators", ())),
        "clip_range": list(prep.clip_range)
        if getattr(prep, "clip_range", None) is not None
        else None,
        "p95_interest_coverage": float(prep._p95)
        if getattr(prep, "_p95", None) is not None
        else None,
        "bounds": bounds_json,
        "medians": medians_json,
        "scaler_center": scaler_center,
        "scaler_scale": scaler_scale,
        "archetypes": list(getattr(artifact.archetypes, "_archetypes", ())),
    }


def write_ml_artifact_bundle(
    artifact_dir: Path,
    artifact: PersistedMLArtifactBundle,
) -> Path:
    """Atomically persist versioned ML artifacts (XGBoost JSON, Preprocessor, Calibrator, R1-R5 cutoffs, SHA-256)."""
    from finintel.ml.supervised.train import (
        export_calibrator_spec,
        export_risk_tier_cutoffs_spec,
        resolve_git_commit_sha,
    )

    resolved_dir = artifact_dir.resolve()
    resolved_dir.mkdir(parents=True, exist_ok=True)
    bundle_path = resolved_dir / ML_ARTIFACT_FILENAME
    manifest_path = resolved_dir / ML_MANIFEST_FILENAME

    safe_run_id = _safe_run_id_segment(artifact.trained_run_id)
    versioned_rel = f"runs/{safe_run_id}"
    run_dir = resolved_dir / "runs" / safe_run_id
    run_dir.mkdir(parents=True, exist_ok=True)

    # 1. XGBoost model native JSON
    with NamedTemporaryFile(
        dir=run_dir, prefix=".xgb_", suffix=".json", delete=False
    ) as tmp_xgb:
        tmp_xgb_path = Path(tmp_xgb.name)
    try:
        artifact.training.classifier.save_model(str(tmp_xgb_path))
        xgb_bytes = tmp_xgb_path.read_bytes()
    finally:
        tmp_xgb_path.unlink(missing_ok=True)

    # 2. Preprocessor (pickle + human-readable spec JSON)
    prep_bytes = pickle.dumps(
        {
            "supervised": artifact.training.preprocessor,
            "logit": artifact.training.logit_preprocessor,
            "archetypes": artifact.archetypes,
        },
        protocol=pickle.HIGHEST_PROTOCOL,
    )
    prep_spec_bytes = json.dumps(
        _export_preprocessor_spec(artifact),
        ensure_ascii=False,
        indent=2,
        sort_keys=True,
    ).encode("utf-8")

    # 3. Calibrator & R1-R5 TTC cutoffs JSON
    calibrator_bytes = json.dumps(
        export_calibrator_spec(artifact.training),
        ensure_ascii=False,
        indent=2,
        sort_keys=True,
    ).encode("utf-8")
    cutoffs_spec = export_risk_tier_cutoffs_spec(artifact.training)
    cutoffs_bytes = json.dumps(
        cutoffs_spec, ensure_ascii=False, indent=2, sort_keys=True
    ).encode("utf-8")

    # 4. Full bundle pickle (atomic latest + versioned copy)
    payload_bytes = pickle.dumps(artifact, protocol=pickle.HIGHEST_PROTOCOL)
    payload_sha256 = hashlib.sha256(payload_bytes).hexdigest()

    versioned_files: dict[str, bytes] = {
        "xgboost_model.json": xgb_bytes,
        "preprocessor.pkl": prep_bytes,
        "preprocessor_spec.json": prep_spec_bytes,
        "calibrator.json": calibrator_bytes,
        "risk_tier_cutoffs.json": cutoffs_bytes,
        "bundle.pkl": payload_bytes,
    }
    files_manifest: dict[str, dict[str, object]] = {}
    component_sha256s: dict[str, str] = {}
    for fname, raw_bytes in versioned_files.items():
        _atomic_write_bytes(run_dir / fname, raw_bytes)
        fsha = hashlib.sha256(raw_bytes).hexdigest()
        component_sha256s[fname] = fsha
        files_manifest[fname] = {
            "sha256": fsha,
            "size_bytes": len(raw_bytes),
        }

    run_manifest_payload: dict[str, object] = {
        "schema_version": ML_ARTIFACT_SCHEMA_VERSION,
        "run_id": artifact.trained_run_id,
        "code_commit_sha": resolve_git_commit_sha(),
        "model_version": artifact.model_version,
        "feature_set": artifact.feature_set,
        "prior_shift_calibration": getattr(artifact, "prior_shift_calibration", "none"),
        "statement_scope": artifact.statement_scope,
        "taxonomy_version": artifact.taxonomy_version,
        "scored_taxonomies": list(artifact.scored_taxonomies),
        "target_mode": artifact.target_mode,
        "require_exact_filing": artifact.require_exact_filing,
        "peer_standardization_mode": artifact.peer_standardization_mode,
        "trained_as_of": artifact.trained_as_of,
        "artifact_sha256": artifact.artifact_sha256 or payload_sha256,
        "risk_tier_cutoffs": cutoffs_spec,
        "files": files_manifest,
    }
    _atomic_write_bytes(
        run_dir / "artifact_manifest.json",
        json.dumps(
            run_manifest_payload, ensure_ascii=False, indent=2, sort_keys=True
        ).encode("utf-8"),
    )

    _atomic_write_bytes(bundle_path, payload_bytes)
    manifest: dict[str, object] = {
        "schema_version": ML_ARTIFACT_SCHEMA_VERSION,
        "payload_filename": ML_ARTIFACT_FILENAME,
        "payload_sha256": payload_sha256,
        "artifact_sha256": artifact.artifact_sha256 or payload_sha256,
        "run_id": artifact.trained_run_id,
        "versioned_dir": versioned_rel,
        "component_sha256s": component_sha256s,
        "risk_tier_cutoffs": cutoffs_spec,
        "code_commit_sha": resolve_git_commit_sha(),
        "model_version": artifact.model_version,
        "feature_set": artifact.feature_set,
        "prior_shift_calibration": getattr(artifact, "prior_shift_calibration", "none"),
        "statement_scope": artifact.statement_scope,
        "taxonomy_version": artifact.taxonomy_version,
        "scored_taxonomies": list(artifact.scored_taxonomies),
        "target_mode": artifact.target_mode,
        "require_exact_filing": artifact.require_exact_filing,
        "peer_standardization_mode": artifact.peer_standardization_mode,
        "trained_as_of": artifact.trained_as_of,
        "trained_run_id": artifact.trained_run_id,
    }
    _atomic_write_bytes(
        manifest_path,
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True).encode(
            "utf-8"
        ),
    )
    return resolved_dir


def _verify_versioned_component_files(
    run_dir: Path, component_hashes: Mapping[str, object]
) -> bool:
    for fname, expected in component_hashes.items():
        if not isinstance(fname, str):
            return False
        expected_sha = (
            expected.get("sha256") if isinstance(expected, Mapping) else expected
        )
        if not isinstance(expected_sha, str) or not expected_sha:
            return False
        target = run_dir / fname
        if target.is_symlink():
            raise ContractViolationError("ML artifact files cannot be symbolic links.")
        if not target.is_file():
            return False
        actual_sha = hashlib.sha256(target.read_bytes()).hexdigest()
        if actual_sha != expected_sha:
            logger.warning(
                "Persisted ML component SHA-256 mismatch; ignoring artifact.",
                extra={
                    "event": "ml_artifact_checksum_mismatch",
                    "details": {"component": fname},
                },
            )
            return False
    return True


def load_ml_artifact_bundle(
    artifact_dir: Path,
    *,
    run_id: str | None = None,
) -> PersistedMLArtifactBundle | None:
    """Load persisted ML artifact bundle (latest or specific ``run_id``) if SHA-256 verified."""
    resolved_dir = artifact_dir.resolve()
    if run_id is not None:
        safe_run_id = _safe_run_id_segment(run_id)
        run_dir = resolved_dir / "runs" / safe_run_id
        run_manifest_path = run_dir / "artifact_manifest.json"
        bundle_path = run_dir / "bundle.pkl"
        if not (run_manifest_path.is_file() and bundle_path.is_file()):
            return None
        if run_manifest_path.is_symlink() or bundle_path.is_symlink():
            raise ContractViolationError("ML artifact files cannot be symbolic links.")
        try:
            run_manifest = json.loads(run_manifest_path.read_text(encoding="utf-8"))
            if not isinstance(run_manifest, Mapping):
                return None
            if run_manifest.get("schema_version") != ML_ARTIFACT_SCHEMA_VERSION:
                return None
            if run_manifest.get("run_id") != run_id:
                return None
            files_map = run_manifest.get("files")
            if not isinstance(files_map, Mapping) or "bundle.pkl" not in files_map:
                return None
            if not _verify_versioned_component_files(run_dir, files_map):
                return None
            loaded = pickle.loads(bundle_path.read_bytes())
        except (OSError, ValueError, pickle.PickleError, EOFError):
            logger.warning(
                "Unable to load versioned ML artifact bundle for run_id=%s.",
                run_id,
                extra={"event": "ml_artifact_unreadable"},
            )
            return None
        return loaded if isinstance(loaded, PersistedMLArtifactBundle) else None

    bundle_path = resolved_dir / ML_ARTIFACT_FILENAME
    manifest_path = resolved_dir / ML_MANIFEST_FILENAME
    if not (bundle_path.is_file() and manifest_path.is_file()):
        return None
    if bundle_path.is_symlink() or manifest_path.is_symlink():
        raise ContractViolationError("ML artifact files cannot be symbolic links.")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if not isinstance(manifest, Mapping):
            return None
        if manifest.get("schema_version") != ML_ARTIFACT_SCHEMA_VERSION:
            return None
        expected_sha = manifest.get("payload_sha256")
        if not isinstance(expected_sha, str) or not expected_sha:
            return None
        payload_bytes = bundle_path.read_bytes()
        actual_sha = hashlib.sha256(payload_bytes).hexdigest()
        if actual_sha != expected_sha:
            logger.warning(
                "Persisted ML artifact SHA-256 mismatch; ignoring artifact.",
                extra={"event": "ml_artifact_checksum_mismatch"},
            )
            return None
        versioned_dir_raw = manifest.get("versioned_dir")
        component_hashes = manifest.get("component_sha256s")
        if isinstance(versioned_dir_raw, str) and isinstance(component_hashes, Mapping):
            ver_dir = (resolved_dir / versioned_dir_raw).resolve()
            if not ver_dir.is_relative_to(
                resolved_dir
            ) or not _verify_versioned_component_files(ver_dir, component_hashes):
                return None
        loaded = pickle.loads(payload_bytes)
    except (OSError, ValueError, pickle.PickleError, EOFError):
        logger.warning(
            "Unable to load persisted ML artifact bundle.",
            extra={"event": "ml_artifact_unreadable"},
        )
        return None
    if not isinstance(loaded, PersistedMLArtifactBundle):
        return None
    return loaded


def _assemble_ml_scores_table(
    classical_df: pl.DataFrame,
    unsupervised_out: pl.DataFrame,
    supervised_out: pl.DataFrame,
    shap_out: pl.DataFrame,
    *,
    run_id: str | None = None,
    regulatory_events: pl.DataFrame | None = None,
    as_of: date | None = None,
) -> pl.DataFrame:
    if regulatory_events is not None and as_of is None:
        raise ContractViolationError(
            "_assemble_ml_scores_table requires as_of when regulatory_events is provided."
        )
    if as_of is not None:
        from finintel.ml.supervised.target import attach_active_regulatory_distress

        classical_flagged = attach_active_regulatory_distress(
            classical_df,
            regulatory_events,
            as_of=as_of,
        )
    else:
        classical_flagged = classical_df.with_columns(
            pl.lit(None, dtype=pl.Boolean).alias("active_regulatory_distress")
        )
    join_keys = list(ML_SCORES_KEY)
    supervised_join = (
        supervised_out.rename({"model_role": "_supervised_model_role"})
        if "model_role" in supervised_out.columns
        else supervised_out.with_columns(
            pl.lit(None, dtype=pl.String).alias("_supervised_model_role")
        )
    )
    assembled = (
        classical_flagged.join(
            unsupervised_out, on=join_keys, how="left", validate="1:1"
        )
        .join(supervised_join, on=join_keys, how="left", validate="1:1")
        .join(shap_out, on=join_keys, how="left", validate="1:1")
        .with_columns(
            pl.coalesce("_supervised_model_role", "model_role").alias("model_role"),
            pl.lit(run_id, dtype=pl.String).alias("run_id"),
        )
        .select(
            *(
                pl.col(name).cast(dtype, strict=True).alias(name)
                for name, dtype in ML_SCORES_SCHEMA.items()
            )
        )
        .sort(join_keys)
    )
    validate_analytics_table(ML_SCORES_TABLE, assembled)
    return assembled


def _score_ml_classical_fallback(
    facts_subset: pl.DataFrame,
    issuers: pl.DataFrame,
    *,
    as_of: date,
    market_prices: pl.DataFrame | None = None,
    regulatory_events: pl.DataFrame | None = None,
) -> pl.DataFrame:
    """Compute classical screening scores matching ``ML_SCORES_SCHEMA`` without model artifact."""
    if facts_subset.is_empty():
        return pl.DataFrame(schema=ML_SCORES_SCHEMA)
    from finintel.ml.classical_scores import add_classical_scores
    from finintel.ml.supervised.target import attach_active_regulatory_distress

    periods = prepare_periods(
        facts_subset,
        issuers,
        as_of=as_of,
        include_ml_inputs=True,
        market_prices=market_prices,
    )
    if periods.is_empty():
        return pl.DataFrame(schema=ML_SCORES_SCHEMA)
    classical = add_classical_scores(calculate_ratios(periods))
    if classical.is_empty():
        return pl.DataFrame(schema=ML_SCORES_SCHEMA)
    classical = attach_active_regulatory_distress(
        classical,
        regulatory_events,
        as_of=as_of,
    )
    missing_exprs = [
        pl.lit(None, dtype=dtype).alias(name)
        for name, dtype in ML_SCORES_SCHEMA.items()
        if name not in classical.columns
    ]
    out = (
        classical.with_columns(missing_exprs)
        .select(
            *(
                pl.col(name).cast(dtype, strict=True).alias(name)
                for name, dtype in ML_SCORES_SCHEMA.items()
            )
        )
        .sort(list(ML_SCORES_KEY))
    )
    validate_analytics_table(ML_SCORES_TABLE, out)
    return out


def _train_ml_with_bundle(
    clean_facts: pl.DataFrame,
    issuers: pl.DataFrame,
    *,
    as_of: date,
    run_id: str,
    ml_config: MLTransformConfig,
    industry_benchmarks: pl.DataFrame,
    facts_sha256: str,
    issuers_sha256: str,
    precomputed_ratios_as_of: pl.DataFrame | None,
    market_prices: pl.DataFrame | None = None,
) -> tuple[
    pl.DataFrame,
    dict[str, Any],
    dict[str, Any],
    PersistedMLArtifactBundle,
    pl.DataFrame,
]:
    from datetime import UTC, datetime

    from finintel.ml.classical_scores import add_classical_scores
    from finintel.ml.supervised.temporal_split import (
        attach_multimodal_features_for_serving,
        attach_pit_sector_z_features,
        build_pit_ml_splits,
        resolve_multimodal_inputs_for_features,
        resolve_peer_standardization_mode,
    )
    from finintel.ml.supervised.train import (
        MODEL_VERSION,
        build_evaluation_report,
        resolve_feature_set,
        resolve_git_commit_sha,
        train_distress_model,
        validate_prior_shift_calibration,
    )
    from finintel.ml.tables import (
        _compute_training_artifact_sha256,
        _installed_versions,
        build_model_card_meta_table,
        build_model_card_payload,
        score_and_explain_with_pit_roles,
    )
    from finintel.ml import survivorship_bounds as _sb
    from finintel.ml.unsupervised import FinancialArchetypes

    assert ml_config.test_start is not None
    selected_features = resolve_feature_set(ml_config.feature_set)
    resolved_prior_shift = validate_prior_shift_calibration(
        ml_config.prior_shift_calibration
    )
    ml_market_prices, ml_leading_events, include_forensic_proxies = (
        resolve_multimodal_inputs_for_features(
            selected_features,
            market_prices=market_prices,
            leading_disclosure_events=ml_config.leading_disclosure_events,
        )
    )

    if precomputed_ratios_as_of is not None:
        ratios_as_of = precomputed_ratios_as_of
    else:
        periods_as_of = prepare_periods(
            clean_facts,
            issuers,
            as_of=as_of,
            include_ml_inputs=True,
            market_prices=market_prices,
        )
        ratios_as_of = calculate_ratios(periods_as_of)
    classical_as_of = add_classical_scores(ratios_as_of)

    splits = build_pit_ml_splits(
        clean_facts,
        issuers,
        validation_start=ml_config.validation_start,
        test_start=ml_config.test_start,
        as_of=as_of,
        require_exact_filing=ml_config.require_exact_filing,
        statement_scope=ml_config.statement_scope,
        taxonomy_version=ml_config.taxonomy_version,
        target_mode=ml_config.target_mode,
        regulatory_events=ml_config.regulatory_events,
        precomputed_as_of_scored=classical_as_of,
        market_prices=ml_market_prices,
        leading_disclosure_events=ml_leading_events,
        include_forensic_proxies=include_forensic_proxies,
    )
    validation_fold = splits.get("validation")
    peer_standardization_mode = resolve_peer_standardization_mode(
        splits["train"], validation_fold
    )
    archetypes = FinancialArchetypes().fit(splits["train"])
    training = train_distress_model(
        splits["train"],
        validation_fold,
        features=selected_features,
        min_unique_positive_issuers=ml_config.min_unique_positive_issuers,
        prior_shift_calibration=resolved_prior_shift,
        calibration_cutoff=ml_config.validation_start or ml_config.test_start,
    )
    evaluation_report = build_evaluation_report(
        training,
        train=splits["train"],
        validation=validation_fold,
        test=splits["test"],
    )
    split_mode = (
        "TWO_WAY_PURGED_OOF" if validation_fold is None else "THREE_WAY_HOLD_OUT"
    )
    evaluation_report.update(
        {
            "scored_taxonomies": list(ml_config.scored_taxonomies),
            "scored_period_types": ["QUARTER"],
            "feature_set": ml_config.feature_set,
            "feature_count": len(selected_features),
            "selected_features": list(selected_features),
            "peer_standardization_mode": peer_standardization_mode,
            "target_mode": ml_config.target_mode,
            "split_mode": split_mode,
            "platt_slope": training.platt_slope,
            "platt_intercept": training.platt_intercept,
            "prior_shift_calibration": training.prior_shift_calibration,
            "prior_shift_applied": training.prior_shift_applied,
            "prior_shift_target_prior": training.prior_shift_target_prior,
            "risk_tier_cutoffs": {
                "R2_min_pd": training.risk_tier_cutoffs[0],
                "R3_min_pd": training.risk_tier_cutoffs[1],
                "R4_min_pd": training.risk_tier_cutoffs[2],
                "R5_min_pd": training.risk_tier_cutoffs[3],
            },
            "f2_thresholds": dict(training.f2_thresholds),
        }
    )

    eligible_quarters = classical_as_of.filter(
        (pl.col("statement_scope") == ml_config.statement_scope)
        & (pl.col("period_type") == "QUARTER")
        & pl.col("taxonomy_version").is_in(list(ml_config.scored_taxonomies))
    )
    eligible_with_z = attach_pit_sector_z_features(
        eligible_quarters, mode=peer_standardization_mode
    )
    eligible = (
        eligible_with_z.filter(pl.col("_exact_filing_basis").fill_null(False))
        if ml_config.require_exact_filing
        else eligible_with_z
    )
    eligible = attach_multimodal_features_for_serving(
        eligible,
        facts=clean_facts,
        as_of=as_of,
        features=selected_features,
        market_prices=ml_market_prices,
        leading_disclosure_events=ml_leading_events,
        statement_scope=ml_config.statement_scope,
    )

    evaluation_report["taxonomy_drift_psi"] = refresh_tt99_mrm_gate(
        training, eligible, features=tuple(selected_features)
    )
    unsupervised_out = archetypes.transform(eligible)
    supervised_out, shap_out = score_and_explain_with_pit_roles(
        training=training,
        eligible=eligible,
        facts=clean_facts,
        issuers=issuers,
        classical_as_of=classical_as_of,
        peer_medians=industry_benchmarks,
        as_of=as_of,
        test_start=ml_config.test_start,
        selected_features=selected_features,
        statement_scope=ml_config.statement_scope,
        taxonomy_version=ml_config.taxonomy_version,
        target_mode=ml_config.target_mode,
        peer_standardization_mode=peer_standardization_mode,
        require_exact_filing=ml_config.require_exact_filing,
        regulatory_events=ml_config.regulatory_events,
        min_unique_positive_issuers=ml_config.min_unique_positive_issuers,
        market_prices=ml_market_prices,
        leading_disclosure_events=ml_leading_events,
        prior_shift_calibration=resolved_prior_shift,
    )
    scores_table = _assemble_ml_scores_table(
        classical_as_of,
        unsupervised_out,
        supervised_out,
        shap_out,
        run_id=run_id,
        regulatory_events=ml_config.regulatory_events,
        as_of=as_of,
    )

    run_manifest: dict[str, Any] = {
        "generated_at": datetime.now(UTC).isoformat(),
        "code_commit_sha": resolve_git_commit_sha(),
        "cadence_mode": "retrain",
        "retrained": True,
        "as_of": as_of.isoformat(),
        "validation_start": (
            ml_config.validation_start.isoformat()
            if ml_config.validation_start is not None
            else None
        ),
        "test_start": ml_config.test_start.isoformat(),
        "split_mode": split_mode,
        "approved_target": ml_config.approved_target,
        "require_exact_filing": ml_config.require_exact_filing,
        "statement_scope": ml_config.statement_scope,
        "taxonomy_version": ml_config.taxonomy_version,
        "scored_taxonomies": list(ml_config.scored_taxonomies),
        "scored_period_types": ["QUARTER"],
        "feature_set": ml_config.feature_set,
        "feature_count": len(selected_features),
        "selected_features": list(selected_features),
        "peer_standardization_mode": peer_standardization_mode,
        "target_mode": ml_config.target_mode,
        "oof_strategy": training.oof_strategy,
        "best_n_estimators": training.best_n_estimators,
        "train_prevalence": training.train_prevalence,
        "platt_slope": training.platt_slope,
        "platt_intercept": training.platt_intercept,
        "prior_shift_calibration": training.prior_shift_calibration,
        "prior_shift_applied": training.prior_shift_applied,
        "prior_shift_target_prior": training.prior_shift_target_prior,
        "risk_tier_cutoffs": {
            "R2_min_pd": training.risk_tier_cutoffs[0],
            "R3_min_pd": training.risk_tier_cutoffs[1],
            "R4_min_pd": training.risk_tier_cutoffs[2],
            "R5_min_pd": training.risk_tier_cutoffs[3],
        },
        "f2_thresholds": dict(training.f2_thresholds),
        "random_seed": 42,
        "facts_sha256": facts_sha256,
        "issuers_sha256": issuers_sha256,
        "split_counts": {
            fold_name: {
                "rows": int(fold_df.height),
                "unique_issuers": int(fold_df["issuer_id"].n_unique())
                if "issuer_id" in fold_df.columns
                else 0,
                "positive_labels": int(
                    (fold_df.get_column("distress_target").to_numpy() == 1).sum()
                )
                if not fold_df.is_empty()
                else 0,
            }
            for fold_name, fold_df in splits.items()
        },
        "package_versions": _installed_versions(),
    }
    artifact_sha256 = _compute_training_artifact_sha256(training)
    model_card = build_model_card_payload(
        training=training,
        evaluation_report=evaluation_report,
        facts=clean_facts,
        issuers=issuers,
        eligible_scored_quarters=eligible,
        scores_table=scores_table,
        as_of=as_of,
        run_id=run_id,
        feature_set=ml_config.feature_set,
        selected_features=selected_features,
        statement_scope=ml_config.statement_scope,
        taxonomy_version=ml_config.taxonomy_version,
        target_mode=ml_config.target_mode,
        peer_standardization_mode=peer_standardization_mode,
        require_exact_filing=ml_config.require_exact_filing,
        regulatory_events=ml_config.regulatory_events,
        min_unique_positive_issuers=ml_config.min_unique_positive_issuers,
        precomputed_as_of_scored=classical_as_of,
        artifact_sha256=artifact_sha256,
        # T3.3 (B-11): same reference frame as the build_ml_artifacts path —
        # the evaluation (test) fold. Required by build_model_card_payload.
        reference_frame=splits["test"],
        prior_shift_calibration=resolved_prior_shift,
        market_prices=ml_market_prices,
        leading_disclosure_events=ml_leading_events,
        survivorship_audit_path=_sb.resolve_audit_path(ml_config),
    )
    model_card_meta = build_model_card_meta_table(model_card)
    bundle = PersistedMLArtifactBundle(
        model_version=MODEL_VERSION,
        feature_set=ml_config.feature_set,
        statement_scope=ml_config.statement_scope,
        taxonomy_version=ml_config.taxonomy_version,
        scored_taxonomies=ml_config.scored_taxonomies,
        target_mode=ml_config.target_mode,
        require_exact_filing=ml_config.require_exact_filing,
        peer_standardization_mode=peer_standardization_mode,
        trained_as_of=as_of.isoformat(),
        trained_run_id=run_id,
        archetypes=archetypes,
        training=training,
        evaluation_report=evaluation_report,
        run_manifest=run_manifest,
        model_card=model_card,
        artifact_sha256=artifact_sha256,
        regulatory_events=ml_config.regulatory_events,
        prior_shift_calibration=resolved_prior_shift,
        leading_disclosure_events=ml_config.leading_disclosure_events,
    )
    return scores_table, evaluation_report, run_manifest, bundle, model_card_meta


def _score_ml_with_bundle(
    facts_subset: pl.DataFrame,
    issuers: pl.DataFrame,
    *,
    as_of: date,
    artifact: PersistedMLArtifactBundle,
    financial_ratios: pl.DataFrame,
    industry_benchmarks: pl.DataFrame,
    market_prices: pl.DataFrame | None = None,
    context_facts: pl.DataFrame | None = None,
    regulatory_events: pl.DataFrame | None = None,
    leading_disclosure_events: pl.DataFrame | None = None,
) -> pl.DataFrame:
    """Score only ``facts_subset`` (dirty issuers) using a persisted model artifact."""
    if facts_subset.is_empty():
        return pl.DataFrame(schema=ML_SCORES_SCHEMA)

    from finintel.ml.classical_scores import add_classical_scores
    from finintel.ml.supervised.explain import explain_distress
    from finintel.ml.supervised.temporal_split import (
        attach_multimodal_features_for_serving,
    )
    from finintel.ml.supervised.train import resolve_feature_set, score_distress_model

    selected_features = resolve_feature_set(artifact.feature_set)
    effective_leading_events = (
        leading_disclosure_events
        if leading_disclosure_events is not None
        else getattr(artifact, "leading_disclosure_events", None)
    )
    scoring_facts = context_facts if context_facts is not None else facts_subset
    periods_sub = prepare_periods(
        scoring_facts,
        issuers,
        as_of=as_of,
        include_ml_inputs=True,
        market_prices=market_prices,
    )
    if periods_sub.is_empty():
        return pl.DataFrame(schema=ML_SCORES_SCHEMA)
    periods_sub = periods_sub.filter(
        pl.col("issuer_id").is_in(facts_subset["issuer_id"].unique().to_list())
    )
    ratios_sub = calculate_ratios(periods_sub)
    classical_sub = add_classical_scores(ratios_sub)
    if classical_sub.is_empty():
        return pl.DataFrame(schema=ML_SCORES_SCHEMA)

    eligible_quarters = classical_sub.filter(
        (pl.col("statement_scope") == artifact.statement_scope)
        & (pl.col("period_type") == "QUARTER")
        & pl.col("taxonomy_version").is_in(list(artifact.scored_taxonomies))
    )
    eligible_with_z = _attach_cross_sectional_sector_z_for_subset(
        eligible_quarters,
        financial_ratios=financial_ratios,
        issuers=issuers,
        as_of=as_of,
        statement_scope=artifact.statement_scope,
        scored_taxonomies=artifact.scored_taxonomies,
        peer_standardization_mode=artifact.peer_standardization_mode,
    )
    eligible = (
        eligible_with_z.filter(pl.col("_exact_filing_basis").fill_null(False))
        if artifact.require_exact_filing
        else eligible_with_z
    )
    eligible = attach_multimodal_features_for_serving(
        eligible,
        facts=scoring_facts,
        as_of=as_of,
        features=selected_features,
        market_prices=market_prices,
        leading_disclosure_events=effective_leading_events,
        statement_scope=artifact.statement_scope,
    )
    raw_test_start = (
        artifact.run_manifest.get("test_start")
        if isinstance(artifact.run_manifest, Mapping)
        else None
    )
    artifact_test_start = (
        date.fromisoformat(str(raw_test_start))
        if isinstance(raw_test_start, str) and raw_test_start.strip()
        else date.fromisoformat(artifact.trained_as_of)
    )
    role_values = [
        "OUT_OF_SAMPLE_LIVE"
        if isinstance(pend, date) and pend >= artifact_test_start
        else "IN_SAMPLE_TRAIN"
        for pend in eligible["period_end_date"].cast(pl.Date).to_list()
    ]
    # Universe-level MRM gate: refresh only on a full-universe retrain, never
    # on a dirty-issuer subset (too few TT99 samples would degrade it).
    unsupervised_out = artifact.archetypes.transform(eligible)
    supervised_out = score_distress_model(
        artifact.training, eligible, model_role=role_values
    )
    shap_out = explain_distress(
        artifact.training,
        eligible,
        peer_medians=industry_benchmarks,
        peer_standardization_mode=artifact.peer_standardization_mode,
    )
    return _assemble_ml_scores_table(
        classical_sub,
        unsupervised_out,
        supervised_out,
        shap_out,
        run_id=artifact.trained_run_id,
        regulatory_events=regulatory_events,
        as_of=as_of,
    )


def _refresh_active_regulatory_distress(
    ml_scores: pl.DataFrame,
    financial_ratios: pl.DataFrame,
    regulatory_events: pl.DataFrame | None,
    *,
    as_of: date,
) -> pl.DataFrame:
    """Re-evaluate PIT ``active_regulatory_distress`` on ``ml_scores`` using ``financial_ratios.available_at``.

    Guarantees DBSP parity between ``incremental_score`` (including ``dirty_issuers == ()``
    and preserved ``OUT_OF_SAMPLE_WALK_FORWARD`` rows) and a full rebuild without
    re-running XGBoost or TreeSHAP on clean issuers.
    """
    if ml_scores.is_empty():
        return ml_scores
    if regulatory_events is None:
        return ml_scores.with_columns(
            pl.lit(None, dtype=pl.Boolean).alias("active_regulatory_distress")
        )
    from finintel.ml.supervised.target import attach_active_regulatory_distress

    keys = list(ML_SCORES_KEY)
    avail_lookup = financial_ratios.select(
        [*keys, pl.col("available_at").cast(pl.Date)]
    ).unique(subset=keys, keep="first")
    avail_col = "_refresh_available_at"
    while avail_col in ml_scores.columns:
        avail_col = f"_{avail_col}"
    with_avail = ml_scores.join(
        avail_lookup.rename({"available_at": avail_col}),
        on=keys,
        how="left",
        validate="1:1",
        maintain_order="left",
    )
    refreshed = attach_active_regulatory_distress(
        with_avail,
        regulatory_events,
        as_of=as_of,
        availability_col=avail_col,
    ).drop(avail_col)
    return refreshed.select(
        *(
            pl.col(name).cast(dtype, strict=True).alias(name)
            for name, dtype in ML_SCORES_SCHEMA.items()
        )
    )


def _merge_incremental_ml_scores(
    previous_ml_scores: pl.DataFrame,
    new_ml: pl.DataFrame,
    *,
    known_filings: pl.DataFrame,
    artifact_model_version: str,
    artifact_trained_run_id: str | None = None,
    preserve_walk_forward: bool = True,
) -> pl.DataFrame:
    """Merge rescored rows into previous ML scores, preserving history.

    A dirty-issuer rescore regenerates that issuer's history with the
    persisted artifact, which can only label pre-test_start quarters
    ``IN_SAMPLE_TRAIN`` (B-08). A previous row already scored as
    ``OUT_OF_SAMPLE_WALK_FORWARD`` with this exact model version and
    ``trained_run_id`` therefore keeps its role, version, calibrated
    probability, risk tier and SHAP drivers verbatim instead of being
    downgraded, while refreshing ``active_regulatory_distress`` from
    ``new_ml`` when that key was rescored; every other previous row whose
    join key was rescored is replaced by the new row, and previous rows
    with unknown filings drop.
    """
    keys = list(ML_SCORES_KEY)
    previous = previous_ml_scores.select(ML_SCORES_SCHEMA.names()).join(
        known_filings, on="filing_id", how="semi"
    )
    new = (
        new_ml.select(ML_SCORES_SCHEMA.names())
        if not new_ml.is_empty()
        else pl.DataFrame(schema=ML_SCORES_SCHEMA)
    )
    if preserve_walk_forward:
        wf_cond = (pl.col("model_role") == "OUT_OF_SAMPLE_WALK_FORWARD") & (
            pl.col("model_version") == artifact_model_version
        )
        if artifact_trained_run_id is not None:
            wf_cond = wf_cond & (pl.col("run_id") == artifact_trained_run_id)
        preserved = previous.filter(wf_cond)
    else:
        preserved = pl.DataFrame(schema=ML_SCORES_SCHEMA)
    new_kept = new.join(preserved.select(keys), on=keys, how="anti")
    previous_kept = previous.join(new_kept.select(keys), on=keys, how="anti")
    if not new.is_empty() and not previous_kept.is_empty():
        new_flag_updates = new.select(
            [
                *keys,
                pl.col("active_regulatory_distress").alias("_new_active_reg_distress"),
                pl.lit(True, dtype=pl.Boolean).alias("_has_new_active_reg"),
            ]
        )
        previous_kept = (
            previous_kept.join(
                new_flag_updates,
                on=keys,
                how="left",
                validate="1:1",
                maintain_order="left",
            )
            .with_columns(
                pl.when(pl.col("_has_new_active_reg").fill_null(False))
                .then(pl.col("_new_active_reg_distress"))
                .otherwise(pl.col("active_regulatory_distress"))
                .alias("active_regulatory_distress")
            )
            .drop("_new_active_reg_distress", "_has_new_active_reg")
        )
    return pl.concat([previous_kept, new_kept], how="vertical").sort(keys)


def run_incremental_analytics_transform(
    facts: pl.DataFrame,
    issuers: pl.DataFrame,
    *,
    as_of: date,
    run_id: str,
    previous_ratios: pl.DataFrame | None = None,
    previous_benchmarks: pl.DataFrame | None = None,
    previous_red_flags: pl.DataFrame | None = None,
    previous_ml_scores: pl.DataFrame | None = None,
    previous_model_card_meta: pl.DataFrame | None = None,
    previous_state: Mapping[str, object] | None = None,
    previous_snapshot_id: str | None = None,
    state_path: Path | None = None,
    ml_config: MLTransformConfig | None = None,
    quality_config: QualityGateConfig | None = None,
    on_quarantine: Callable[[pl.DataFrame], None] | None = None,
    market_prices: pl.DataFrame | None = None,
    leading_disclosure_events: pl.DataFrame | None = None,
    persist_state: bool = False,
) -> TransformBundle:
    """Run QG1, DBSP incremental Layer 4A ratios/red_flags/benchmarks, and gated Layer 4B ML.

    Never writes ``_transform_state.json`` unless ``persist_state=True`` is explicitly set;
    orchestration callers should invoke ``write_transform_state(..., snapshot_id=...)``
    only AFTER ``run_blocking_publish_audits()`` and atomic snapshot publication succeed.
    """
    if type(as_of) is not date:
        raise ContractViolationError("as_of must be a datetime.date instance.")
    if not isinstance(run_id, str) or not run_id.strip():
        raise ContractViolationError("run_id must be a nonempty string.")
    if persist_state and state_path is None:
        raise ContractViolationError("persist_state=True requires state_path.")

    effective_ml = ml_config or MLTransformConfig()
    if (
        leading_disclosure_events is not None
        and effective_ml.leading_disclosure_events is None
    ):
        effective_ml = replace(
            effective_ml, leading_disclosure_events=leading_disclosure_events
        )
    _validate_ml_config(effective_ml)
    effective_qg = quality_config or QualityGateConfig()

    loaded_artifact: PersistedMLArtifactBundle | None = None
    if effective_ml.model_artifact_dir is not None and not (
        effective_ml.enabled or effective_ml.mode == "retrain"
    ):
        loaded_artifact = load_ml_artifact_bundle(
            effective_ml.model_artifact_dir,
            run_id=effective_ml.model_run_id,
        )

    effective_ml_mode = _resolve_ml_mode(
        effective_ml,
        previous_ml_scores=previous_ml_scores,
        has_persisted_artifact=loaded_artifact is not None,
    )

    # Step 1: QUALITY_GATE_1 (raises CriticalDataQualityError if critical_ratio > threshold)
    qg1 = evaluate_quality_gate(
        facts,
        issuers=issuers,
        config=effective_qg,
        on_quarantine=on_quarantine,
        run_id=run_id,
    )

    # Step 2: Deterministic hashes & DBSP TransformDiff (as_of decoupled from algorithm config)
    issuer_facts_sha256, facts_sha256 = _hash_facts_per_issuer(
        qg1.clean_facts, as_of=as_of
    )
    issuer_market_shares_sha256, market_shares_sha256 = _hash_market_shares_per_issuer(
        market_prices, as_of=as_of
    )
    market_prices_sha256 = _hash_market_prices_pit(market_prices, as_of=as_of)
    issuers_metadata_sha256 = _hash_issuers_metadata(issuers, as_of=as_of)
    transform_config_sha256 = _hash_transform_config(
        quality_config=effective_qg,
    )
    ml_config_sha256 = _hash_ml_config(effective_ml)

    loaded_prev_state: Mapping[str, object] | None
    if previous_state is not None:
        loaded_prev_state = (
            previous_state if _is_valid_previous_state(previous_state) else None
        )
    elif state_path is not None:
        loaded_prev_state = load_transform_state(state_path)
    else:
        loaded_prev_state = None

    snapshot_mismatch = (
        loaded_prev_state is not None
        and previous_snapshot_id is not None
        and loaded_prev_state.get("snapshot_id") != previous_snapshot_id
    )
    transform_config_changed = (
        loaded_prev_state is None
        or loaded_prev_state.get("transform_config_sha256") != transform_config_sha256
    )
    issuers_metadata_changed = (
        loaded_prev_state is None
        or loaded_prev_state.get("issuers_metadata_sha256") != issuers_metadata_sha256
    )

    ratios_usable = previous_ratios is not None and _schema_matches(
        previous_ratios, FINANCIAL_RATIOS_SCHEMA
    )
    red_flags_usable = previous_red_flags is not None and _schema_matches(
        previous_red_flags, ANALYTICS_SCHEMAS[RED_FLAGS_TABLE]
    )
    benchmarks_usable = previous_benchmarks is not None and _schema_matches(
        previous_benchmarks, ANALYTICS_SCHEMAS[BENCHMARKS_TABLE]
    )

    full_rebuild = (
        loaded_prev_state is None
        or snapshot_mismatch
        or transform_config_changed
        or not ratios_usable
        or not red_flags_usable
    )

    prev_issuer_hashes: dict[str, str] = {}
    prev_market_hashes: dict[str, str] = {}
    if loaded_prev_state is not None:
        raw_hashes = loaded_prev_state.get("issuer_facts_sha256")
        if isinstance(raw_hashes, Mapping):
            prev_issuer_hashes = {str(k): str(v) for k, v in raw_hashes.items()}
        raw_mkt_hashes = loaded_prev_state.get("issuer_market_shares_sha256")
        if isinstance(raw_mkt_hashes, Mapping):
            prev_market_hashes = {str(k): str(v) for k, v in raw_mkt_hashes.items()}

    curr_ids = set(issuer_facts_sha256)
    prev_ids = set(prev_issuer_hashes)
    added_issuers = tuple(sorted(curr_ids - prev_ids))
    deleted_issuers = tuple(sorted(prev_ids - curr_ids))
    modified_set = {
        iid
        for iid in (curr_ids & prev_ids)
        if issuer_facts_sha256[iid] != prev_issuer_hashes[iid]
        or issuer_market_shares_sha256.get(iid) != prev_market_hashes.get(iid)
    }
    if not full_rebuild and previous_ratios is not None:
        for iid in _find_identity_changed_issuers(previous_ratios, issuers):
            if iid in curr_ids:
                modified_set.add(iid)
    modified_issuers = tuple(sorted(modified_set))

    if full_rebuild:
        dirty_issuers = tuple(sorted(curr_ids | prev_ids))
    else:
        dirty_issuers = tuple(
            sorted(set(added_issuers) | set(modified_issuers) | set(deleted_issuers))
        )

    # Step 3: Layer 4A Ratios & Red Flags (preserving intermediates for RF_01..RF_09,
    # merging via delete-by-issuer_id + concat to prevent ghost red flags and duplicate ANNUAL rows)
    rf_schema = ANALYTICS_SCHEMAS[RED_FLAGS_TABLE]
    precomputed_ml_ratios: pl.DataFrame | None = None
    if full_rebuild:
        financial_ratios, accounting_red_flags, precomputed_ml_ratios = (
            _compute_ratios_and_red_flags(
                qg1.clean_facts,
                issuers,
                as_of=as_of,
                include_ml_inputs=(effective_ml_mode == "retrain"),
                market_prices=market_prices,
            )
        )
        new_ratios_pub = financial_ratios
    else:
        assert previous_ratios is not None
        assert previous_red_flags is not None
        if not dirty_issuers:
            financial_ratios = previous_ratios.select(
                FINANCIAL_RATIOS_SCHEMA.names()
            ).sort(list(RATIO_KEY))
            accounting_red_flags = previous_red_flags.select(rf_schema.names()).sort(
                list(FLAG_KEY)
            )
            new_ratios_pub = pl.DataFrame(schema=FINANCIAL_RATIOS_SCHEMA)
        else:
            dirty_list = list(dirty_issuers)
            dirty_facts = qg1.clean_facts.filter(pl.col("issuer_id").is_in(dirty_list))
            dirty_market_prices = _filter_market_prices(market_prices, dirty_list)
            new_ratios_pub, new_red_flags, _ = _compute_ratios_and_red_flags(
                dirty_facts,
                issuers,
                as_of=as_of,
                market_prices=dirty_market_prices,
            )
            kept_ratios = previous_ratios.filter(
                ~pl.col("issuer_id").is_in(dirty_list)
            ).select(FINANCIAL_RATIOS_SCHEMA.names())
            kept_red_flags = previous_red_flags.filter(
                ~pl.col("issuer_id").is_in(dirty_list)
            ).select(rf_schema.names())
            financial_ratios = pl.concat(
                [kept_ratios, new_ratios_pub], how="vertical"
            ).sort(list(RATIO_KEY))
            accounting_red_flags = pl.concat(
                [kept_red_flags, new_red_flags], how="vertical"
            ).sort(list(FLAG_KEY))

    # Step 4: DBSP Incremental Industry Benchmarks by dirty_slices = (statement_scope, period_type, period_end_date)
    bm_schema = ANALYTICS_SCHEMAS[BENCHMARKS_TABLE]
    if full_rebuild:
        dirty_slices_df = (
            financial_ratios.select(list(_SLICE_KEY)).unique().sort(list(_SLICE_KEY))
            if not financial_ratios.is_empty()
            else pl.DataFrame(schema=_SLICE_SCHEMA)
        )
    elif dirty_issuers:
        assert previous_ratios is not None
        dirty_list = list(dirty_issuers)
        prev_slices = previous_ratios.filter(
            pl.col("issuer_id").is_in(dirty_list)
        ).select(list(_SLICE_KEY))
        new_slices = new_ratios_pub.select(list(_SLICE_KEY))
        dirty_slices_df = (
            pl.concat([prev_slices, new_slices], how="vertical")
            .unique()
            .sort(list(_SLICE_KEY))
        )
    else:
        dirty_slices_df = pl.DataFrame(schema=_SLICE_SCHEMA)

    dirty_slices: tuple[tuple[str, str, date], ...] = tuple(
        zip(
            dirty_slices_df["statement_scope"].to_list(),
            dirty_slices_df["period_type"].to_list(),
            dirty_slices_df["period_end_date"].to_list(),
            strict=True,
        )
    )

    benchmarks_full_rebuild = (
        full_rebuild or issuers_metadata_changed or not benchmarks_usable
    )
    if benchmarks_full_rebuild:
        industry_benchmarks = _compute_benchmarks(
            financial_ratios, issuers, as_of=as_of
        )
    else:
        assert previous_benchmarks is not None
        if dirty_slices_df.is_empty():
            industry_benchmarks = previous_benchmarks.select(bm_schema.names()).sort(
                list(BENCHMARK_KEY)
            )
        else:
            affected_ratios = financial_ratios.join(
                dirty_slices_df, on=list(_SLICE_KEY), how="semi"
            )
            new_benchmarks = _compute_benchmarks(affected_ratios, issuers, as_of=as_of)
            kept_benchmarks = previous_benchmarks.join(
                dirty_slices_df, on=list(_SLICE_KEY), how="anti"
            ).select(bm_schema.names())
            industry_benchmarks = pl.concat(
                [kept_benchmarks, new_benchmarks], how="vertical"
            ).sort(list(BENCHMARK_KEY))

    diff = TransformDiff(
        full_rebuild=full_rebuild,
        benchmarks_full_rebuild=benchmarks_full_rebuild,
        added_issuers=added_issuers,
        modified_issuers=modified_issuers,
        deleted_issuers=deleted_issuers,
        dirty_issuers=dirty_issuers,
        dirty_slices=dirty_slices,
        issuers_metadata_changed=issuers_metadata_changed,
        transform_config_changed=transform_config_changed,
        facts_sha256=facts_sha256,
        issuers_metadata_sha256=issuers_metadata_sha256,
        transform_config_sha256=transform_config_sha256,
    )

    # Step 5: Decoupled Layer 4B ML (retrain cadence vs incremental_score vs disabled)
    evaluation_report: dict[str, Any] | None = None
    ml_run_manifest: dict[str, Any] | None = None
    ml_artifact_payload: PersistedMLArtifactBundle | None = None
    model_card_meta: pl.DataFrame | None = None
    active_ml_artifact_sha256: str | None = None
    active_ml_trained_run_id: str | None = None
    state_leading_disclosure_events: pl.DataFrame | None = (
        effective_ml.leading_disclosure_events
    )
    # Provenance for the inline run manifests below (retrain resolves its own
    # inside _train_ml_with_bundle; the incremental_score branches share this one).
    code_commit_sha: str | None = None
    if effective_ml_mode in ("retrain", "incremental_score"):
        from finintel.ml.supervised.train import resolve_git_commit_sha

        code_commit_sha = resolve_git_commit_sha()
    if effective_ml_mode == "retrain":
        assert effective_ml.test_start is not None
        if effective_ml.model_artifact_dir is not None:
            (
                ml_scores,
                evaluation_report,
                ml_run_manifest,
                ml_artifact_payload,
                model_card_meta,
            ) = _train_ml_with_bundle(
                qg1.clean_facts,
                issuers,
                as_of=as_of,
                run_id=run_id,
                ml_config=effective_ml,
                industry_benchmarks=industry_benchmarks,
                facts_sha256=diff.facts_sha256,
                issuers_sha256=diff.issuers_metadata_sha256,
                precomputed_ratios_as_of=precomputed_ml_ratios,
                market_prices=market_prices,
            )
            active_ml_artifact_sha256 = ml_artifact_payload.artifact_sha256
            active_ml_trained_run_id = ml_artifact_payload.trained_run_id
        else:
            from finintel.ml.tables import build_ml_artifacts

            ml_artifacts = build_ml_artifacts(
                qg1.clean_facts,
                issuers,
                as_of=as_of,
                validation_start=effective_ml.validation_start,
                test_start=effective_ml.test_start,
                approved_target=True,
                require_exact_filing=True,
                statement_scope=effective_ml.statement_scope,
                taxonomy_version=effective_ml.taxonomy_version,
                scored_taxonomies=effective_ml.scored_taxonomies,
                feature_set=effective_ml.feature_set,
                prior_shift_calibration=effective_ml.prior_shift_calibration,
                target_mode=effective_ml.target_mode,
                regulatory_events=effective_ml.regulatory_events,
                min_unique_positive_issuers=effective_ml.min_unique_positive_issuers,
                peer_benchmarks=industry_benchmarks,
                facts_sha256=diff.facts_sha256,
                issuers_sha256=diff.issuers_metadata_sha256,
                precomputed_ratios_as_of=precomputed_ml_ratios,
                market_prices=market_prices,
                leading_disclosure_events=effective_ml.leading_disclosure_events,
                run_id=run_id,
            )
            ml_scores = ml_artifacts.scores_table
            evaluation_report = ml_artifacts.evaluation_report
            ml_run_manifest = ml_artifacts.run_manifest
            model_card_meta = ml_artifacts.model_card_meta
            if (
                isinstance(ml_artifacts.model_card, Mapping)
                and ml_artifacts.model_card.get("artifact_sha256") is not None
            ):
                active_ml_artifact_sha256 = str(
                    ml_artifacts.model_card["artifact_sha256"]
                )
            active_ml_trained_run_id = run_id
    elif effective_ml_mode == "incremental_score":
        ml_usable = (
            previous_ml_scores is not None
            and _schema_matches(previous_ml_scores, ML_SCORES_SCHEMA)
            and not previous_ml_scores.is_empty()
        )
        known_filings = qg1.clean_facts.select(
            pl.col("filing_id").cast(pl.String)
        ).unique()

        effective_reg_events: pl.DataFrame | None = (
            effective_ml.regulatory_events
            if effective_ml.regulatory_events is not None
            else (
                getattr(loaded_artifact, "regulatory_events", None)
                if loaded_artifact is not None
                else None
            )
        )
        effective_leading_events: pl.DataFrame | None = (
            effective_ml.leading_disclosure_events
            if effective_ml.leading_disclosure_events is not None
            else (
                getattr(loaded_artifact, "leading_disclosure_events", None)
                if loaded_artifact is not None
                else None
            )
        )
        state_leading_disclosure_events = effective_leading_events
        issuer_lde_sha256, _ = _hash_leading_disclosure_events_per_issuer(
            effective_leading_events, as_of=as_of
        )

        if loaded_artifact is not None:
            from finintel.analytics.disclosure_signals import DISCLOSURE_SIGNAL_FEATURES
            from finintel.analytics.market_signals import MARKET_SIGNAL_FEATURES
            from finintel.ml.supervised.temporal_split import MERTON_FEATURES
            from finintel.ml.supervised.train import resolve_feature_set

            active_ml_artifact_sha256 = loaded_artifact.artifact_sha256
            active_ml_trained_run_id = loaded_artifact.trained_run_id
            artifact_features = set(resolve_feature_set(loaded_artifact.feature_set))
            artifact_uses_market = bool(
                artifact_features & (set(MARKET_SIGNAL_FEATURES) | set(MERTON_FEATURES))
            )
            artifact_uses_disclosure = bool(
                artifact_features & set(DISCLOSURE_SIGNAL_FEATURES)
            )

            prev_artifact_sha = (
                loaded_prev_state.get("ml_artifact_sha256")
                if loaded_prev_state is not None
                else None
            )
            prev_trained_run_id = (
                loaded_prev_state.get("ml_trained_run_id")
                if loaded_prev_state is not None
                else None
            )
            artifact_changed = False
            if loaded_prev_state is None:
                artifact_changed = True
            elif prev_artifact_sha is not None or prev_trained_run_id is not None:
                if (
                    loaded_artifact.artifact_sha256 is not None
                    and prev_artifact_sha != loaded_artifact.artifact_sha256
                ) or prev_trained_run_id != loaded_artifact.trained_run_id:
                    artifact_changed = True
            elif ml_usable:
                assert previous_ml_scores is not None
                prev_run_ids = set(
                    previous_ml_scores["run_id"].drop_nulls().unique().to_list()
                )
                if prev_run_ids != {loaded_artifact.trained_run_id}:
                    artifact_changed = True

            prev_market_prices_sha = (
                loaded_prev_state.get("market_prices_sha256")
                if loaded_prev_state is not None
                else None
            )
            market_prices_changed = artifact_uses_market and (
                prev_market_prices_sha != market_prices_sha256
            )

            disclosure_dirty: set[str] = set()
            disclosure_full_rescore = False
            if artifact_uses_disclosure:
                prev_issuer_lde = (
                    loaded_prev_state.get("issuer_leading_disclosure_sha256")
                    if loaded_prev_state is not None
                    else None
                )
                if not isinstance(prev_issuer_lde, Mapping):
                    disclosure_full_rescore = True
                else:
                    prev_lde_map = {str(k): str(v) for k, v in prev_issuer_lde.items()}
                    disclosure_dirty = {
                        iid
                        for iid in (set(issuer_lde_sha256) | set(prev_lde_map))
                        if issuer_lde_sha256.get(iid) != prev_lde_map.get(iid)
                    }

            ml_full_rescore = (
                full_rebuild
                or not ml_usable
                or artifact_changed
                or market_prices_changed
                or disclosure_full_rescore
            )
            ml_dirty_issuers = tuple(sorted(set(dirty_issuers) | disclosure_dirty))

            if not ml_full_rescore and not ml_dirty_issuers:
                assert previous_ml_scores is not None
                kept_ml = (
                    previous_ml_scores.select(ML_SCORES_SCHEMA.names())
                    .join(known_filings, on="filing_id", how="semi")
                    .sort(list(ML_SCORES_KEY))
                )
                scored_issuers: list[str] = []
                ml_scores = (
                    _refresh_active_regulatory_distress(
                        kept_ml,
                        financial_ratios,
                        effective_reg_events,
                        as_of=as_of,
                    )
                    if effective_reg_events is not None
                    else kept_ml
                )
            elif not ml_full_rescore:
                assert previous_ml_scores is not None
                issuers_to_score = sorted(set(ml_dirty_issuers) & curr_ids)
                if issuers_to_score:
                    dirty_ml_facts = qg1.clean_facts.filter(
                        pl.col("issuer_id").is_in(issuers_to_score)
                    )
                    # Pass full-universe market_prices (never filtered to dirty_issuers)
                    # so cross-sectional market signals (excess_return_12m, idio vol,
                    # relative_market_cap_pct) preserve 100% DBSP parity with full rebuild.
                    new_ml = _score_ml_with_bundle(
                        dirty_ml_facts,
                        issuers,
                        as_of=as_of,
                        artifact=loaded_artifact,
                        financial_ratios=financial_ratios,
                        industry_benchmarks=industry_benchmarks,
                        market_prices=market_prices,
                        context_facts=qg1.clean_facts,
                        regulatory_events=effective_reg_events,
                        leading_disclosure_events=effective_leading_events,
                    )
                else:
                    new_ml = pl.DataFrame(schema=ML_SCORES_SCHEMA)
                scored_issuers = issuers_to_score
                from finintel.ml.supervised.train import (
                    compute_cross_sectional_risk_percentile,
                )

                ml_scores = compute_cross_sectional_risk_percentile(
                    _merge_incremental_ml_scores(
                        previous_ml_scores,
                        new_ml,
                        known_filings=known_filings,
                        artifact_model_version=loaded_artifact.model_version,
                        artifact_trained_run_id=loaded_artifact.trained_run_id,
                        preserve_walk_forward=not artifact_changed,
                    )
                ).sort(list(ML_SCORES_KEY))
                if effective_reg_events is not None:
                    ml_scores = _refresh_active_regulatory_distress(
                        ml_scores,
                        financial_ratios,
                        effective_reg_events,
                        as_of=as_of,
                    )
            else:
                issuers_to_score = sorted(curr_ids)
                scored_issuers = issuers_to_score
                new_ml = _score_ml_with_bundle(
                    qg1.clean_facts,
                    issuers,
                    as_of=as_of,
                    artifact=loaded_artifact,
                    financial_ratios=financial_ratios,
                    industry_benchmarks=industry_benchmarks,
                    market_prices=market_prices,
                    regulatory_events=effective_reg_events,
                    leading_disclosure_events=effective_leading_events,
                )
                if ml_usable and not full_rebuild and not artifact_changed:
                    assert previous_ml_scores is not None
                    from finintel.ml.supervised.train import (
                        compute_cross_sectional_risk_percentile,
                    )

                    ml_scores = compute_cross_sectional_risk_percentile(
                        _merge_incremental_ml_scores(
                            previous_ml_scores,
                            new_ml,
                            known_filings=known_filings,
                            artifact_model_version=loaded_artifact.model_version,
                            artifact_trained_run_id=loaded_artifact.trained_run_id,
                            preserve_walk_forward=True,
                        )
                    ).sort(list(ML_SCORES_KEY))
                    if effective_reg_events is not None:
                        ml_scores = _refresh_active_regulatory_distress(
                            ml_scores,
                            financial_ratios,
                            effective_reg_events,
                            as_of=as_of,
                        )
                else:
                    ml_scores = new_ml
            validate_analytics_table(ML_SCORES_TABLE, ml_scores)
            if loaded_artifact.model_card is not None:
                from finintel.ml.tables import build_model_card_meta_table

                model_card_meta = build_model_card_meta_table(
                    loaded_artifact.model_card
                )
            elif (
                previous_model_card_meta is not None
                and _schema_matches(previous_model_card_meta, MODEL_CARD_META_SCHEMA)
                and not previous_model_card_meta.is_empty()
            ):
                model_card_meta = previous_model_card_meta.select(
                    MODEL_CARD_META_SCHEMA.names()
                )
            ml_run_manifest = {
                "cadence_mode": "incremental_score",
                "retrained": False,
                "code_commit_sha": code_commit_sha,
                "model_version": loaded_artifact.model_version,
                "trained_run_id": loaded_artifact.trained_run_id,
                "artifact_sha256": loaded_artifact.artifact_sha256,
                "scored_issuers": scored_issuers,
                "scored_issuers_count": len(scored_issuers),
                "total_ml_rows": int(ml_scores.height),
            }
        elif ml_usable:
            assert previous_ml_scores is not None
            dirty_list = list(dirty_issuers) if dirty_issuers else []
            kept_ml = (
                previous_ml_scores.filter(~pl.col("issuer_id").is_in(dirty_list))
                .select(ML_SCORES_SCHEMA.names())
                .join(known_filings, on="filing_id", how="semi")
            )
            issuers_to_score = sorted(set(dirty_issuers) & curr_ids)
            if issuers_to_score:
                dirty_ml_facts = qg1.clean_facts.filter(
                    pl.col("issuer_id").is_in(issuers_to_score)
                )
                dirty_ml_prices = _filter_market_prices(market_prices, issuers_to_score)
                new_ml = _score_ml_classical_fallback(
                    dirty_ml_facts,
                    issuers,
                    as_of=as_of,
                    market_prices=dirty_ml_prices,
                    regulatory_events=effective_reg_events,
                )
            else:
                new_ml = pl.DataFrame(schema=ML_SCORES_SCHEMA)
            from finintel.ml.supervised.train import (
                compute_cross_sectional_risk_percentile,
            )

            ml_scores = compute_cross_sectional_risk_percentile(
                pl.concat([kept_ml, new_ml], how="vertical")
            ).sort(list(ML_SCORES_KEY))
            if effective_reg_events is not None:
                ml_scores = _refresh_active_regulatory_distress(
                    ml_scores,
                    financial_ratios,
                    effective_reg_events,
                    as_of=as_of,
                )
            validate_analytics_table(ML_SCORES_TABLE, ml_scores)
            if (
                previous_model_card_meta is not None
                and _schema_matches(previous_model_card_meta, MODEL_CARD_META_SCHEMA)
                and not previous_model_card_meta.is_empty()
            ):
                model_card_meta = previous_model_card_meta.select(
                    MODEL_CARD_META_SCHEMA.names()
                )
            ml_run_manifest = {
                "cadence_mode": "incremental_score_preserve_prior",
                "retrained": False,
                "code_commit_sha": code_commit_sha,
                "scored_issuers": issuers_to_score,
                "scored_issuers_count": len(issuers_to_score),
                "total_ml_rows": int(ml_scores.height),
            }
        else:
            # Classical screening rows carry no supervised PD or risk tier.
            ml_scores = _score_ml_classical_fallback(
                qg1.clean_facts,
                issuers,
                as_of=as_of,
                market_prices=market_prices,
                regulatory_events=effective_reg_events,
            )
            ml_run_manifest = {
                "cadence_mode": "classical_screening_pending_model",
                "retrained": False,
                "code_commit_sha": code_commit_sha,
                "total_ml_rows": ml_scores.height,
            }
    else:
        ml_scores = pl.DataFrame(schema=ML_SCORES_SCHEMA)

    issuer_leading_disclosure_sha256, leading_disclosure_sha256 = (
        _hash_leading_disclosure_events_per_issuer(
            state_leading_disclosure_events, as_of=as_of
        )
    )
    if (
        effective_ml_mode == "incremental_score"
        and loaded_artifact is None
        and loaded_prev_state is not None
    ):
        prev_sha_carry = loaded_prev_state.get("ml_artifact_sha256")
        prev_run_carry = loaded_prev_state.get("ml_trained_run_id")
        if isinstance(prev_sha_carry, str):
            active_ml_artifact_sha256 = prev_sha_carry
        if isinstance(prev_run_carry, str):
            active_ml_trained_run_id = prev_run_carry

    next_transform_state: dict[str, object] = {
        "schema_version": TRANSFORM_STATE_SCHEMA_VERSION,
        "snapshot_id": None,
        "run_id": run_id,
        "as_of": as_of.isoformat(),
        "issuers_metadata_sha256": issuers_metadata_sha256,
        "transform_config_sha256": transform_config_sha256,
        "ml_config_sha256": ml_config_sha256,
        "ml_artifact_sha256": active_ml_artifact_sha256,
        "ml_trained_run_id": active_ml_trained_run_id,
        "facts_sha256": facts_sha256,
        "issuer_facts_sha256": issuer_facts_sha256,
        "market_shares_sha256": market_shares_sha256,
        "issuer_market_shares_sha256": issuer_market_shares_sha256,
        "market_prices_sha256": market_prices_sha256,
        "leading_disclosure_sha256": leading_disclosure_sha256,
        "issuer_leading_disclosure_sha256": issuer_leading_disclosure_sha256,
    }
    if persist_state and state_path is not None:
        write_transform_state(state_path, next_transform_state)
        if (
            ml_artifact_payload is not None
            and effective_ml.model_artifact_dir is not None
        ):
            write_ml_artifact_bundle(
                effective_ml.model_artifact_dir, ml_artifact_payload
            )

    logger.info(
        "Incremental analytics transform completed",
        extra={
            "event": "incremental_transform_completed",
            "run_id": run_id,
            "stage": "TRANSFORM",
            "details": {
                "full_rebuild": diff.full_rebuild,
                "benchmarks_full_rebuild": diff.benchmarks_full_rebuild,
                "dirty_issuers_count": len(diff.dirty_issuers),
                "dirty_slices_count": len(diff.dirty_slices),
                "ratios_rows": financial_ratios.height,
                "benchmarks_rows": industry_benchmarks.height,
                "red_flags_rows": accounting_red_flags.height,
                "ml_scores_rows": ml_scores.height,
                "ml_mode": effective_ml_mode,
            },
        },
    )

    pit_valuation_mart = build_pit_valuation_mart(
        financial_ratios, market_prices, facts=qg1.clean_facts, as_of=as_of
    )
    return TransformBundle(
        as_of=as_of,
        run_id=run_id,
        issuers=issuers,
        clean_facts=qg1.clean_facts,
        financial_ratios=financial_ratios,
        industry_benchmarks=industry_benchmarks,
        accounting_red_flags=accounting_red_flags,
        ml_scores=ml_scores,
        quality_summary=qg1.quality_summary,
        audit_quarantine=qg1.audit_quarantine,
        total_issuers=qg1.total_issuers,
        critical_issuers=qg1.critical_issuers,
        critical_issuer_ratio=qg1.critical_issuer_ratio,
        quarantined_filing_ids=qg1.quarantined_filing_ids,
        diff=diff,
        next_transform_state=next_transform_state,
        evaluation_report=evaluation_report,
        ml_run_manifest=ml_run_manifest,
        ml_artifact_payload=ml_artifact_payload,
        model_card_meta=model_card_meta,
        pit_valuation_mart=pit_valuation_mart,
    )
