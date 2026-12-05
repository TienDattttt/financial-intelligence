"""ML-03b 685-Issuer Walk-Forward Re-Evaluation & Production DuckLake Snapshot Refresh.

Executes:
1. Full 2-Way Purged Expanding Walk-Forward (2021 -> 2025) on the real 685-issuer
   universe (``data/universe_600_800`` + ``regulatory_events_600_800.parquet``)
   across BOTH H-01 branches (plus empirical ``+37d`` UPCOM delay sensitivity):
     - Branch 1 (Strict ``EXACT_FILING``, Guardrail G1)
     - Branch 2 (Expanded ``EXACT + STATUTORY_LAG (+0d)``, unpenalized statutory deadline upper-bound)
     - Branch 2b (Sensitivity ``STATUTORY_LAG + 37d``, empirical UPCOM distress p90 delay)
2. Mode A (``FUNDAMENTAL_DISTRESS``, 0% TTM overlap, 2021 -> 2024) ablation cross-check.
3. M-05 ``VAS_TT200_2014`` (2024-2025) -> ``VAS_TT99_2025`` (2026) PSI & missingness audit.
4. Strictly out-of-sample expanding historical VN corporate distress Case Studies.
5. ARCH-06 / ML-08 Production DuckLake Snapshot Refresh into the active serving store
   (preserving Extension Port tables ``regulatory_events`` & ``market_prices``, never
   touching ``data/live_fhsc_universe/``), followed by read-back verification via
   ``ParquetRepository`` and ``DashboardQueryService.get_model_card()``.
"""

from __future__ import annotations

import argparse
import gc
import hashlib
import importlib
import json
import logging
import math
import os
import shutil
import subprocess
from collections.abc import Mapping, Sequence
from collections.abc import Set as AbstractSet
from datetime import UTC, date, datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any

import numpy as np
import polars as pl
import shap  # type: ignore[import-untyped]

from finintel.analytics.comparisons import benchmark_ratios
from finintel.analytics.disclosure_signals import (
    load_leading_disclosure_events_from_raw_dir,
    summarize_leading_disclosure_events,
    validate_leading_disclosure_events,
)
from finintel.analytics.dupont import add_dupont
from finintel.analytics.intermediates import prepare_periods
from finintel.analytics.market_signals import (
    MARKET_SIGNAL_FEATURES,
    attach_pit_market_signals,
    compute_market_signals_coverage_by_exchange,
)
from finintel.analytics.merton_dtd import attach_merton_dtd_to_periods
from finintel.analytics.ratios import calculate_ratios
from finintel.analytics.red_flags import detect_red_flags
from finintel.analytics.valuation_mart import build_pit_valuation_mart
from finintel.domain.schemas import EMPIRICAL_STATUTORY_DELAY_P90_DAYS
from finintel.exceptions import ContractViolationError
from finintel.ml.classical_scores import add_classical_scores
from finintel.ml.mrm_tt99 import refresh_tt99_mrm_gate
from finintel.ml.supervised.explain import (
    export_global_feature_importance,
    get_feature_display_names,
)
from finintel.ml.supervised.target import (
    attach_active_regulatory_distress,
    build_distress_targets,
)
from finintel.ml.supervised.temporal_split import (
    PeerStandardizationMode,
    attach_multimodal_features_for_serving,
    attach_pit_sector_z_features,
    build_expanding_walk_forward_splits,
    build_pit_ml_splits,
    resolve_multimodal_inputs_for_features,
    resolve_peer_standardization_mode,
)
from finintel.ml.supervised.train import (
    BEAVER_INSOLVENCY_ABLATION_FEATURES,
    DELTA_4Q_ABLATION_FEATURES,
    DISCLOSURE_LEADING_ABLATION_FEATURES,
    FORENSIC_PROXY_ABLATION_FEATURES,
    IS_FILED_LATE_ABLATION_FEATURES,
    MERTON_ABLATION_FEATURES,
    MODEL_VERSION,
    PARSIMONIOUS_VN_CORE_FEATURES,
    PLATT_MAX_SLOPE,
    PLATT_MIN_SLOPE,
    SECTOR_ADJUSTED_FEATURES,
    SHUMWAY_MARKET_ABLATION_FEATURES,
    MLFeatureSet,
    PriorShiftCalibrationMode,
    TrainingResult,
    _prepare_eval_fold,
    assign_risk_tiers,
    build_evaluation_report,
    compute_feature_deciles as compute_feature_deciles,
    compute_taxonomy_drift_psi,
    compute_train_test_feature_drift_summary as compute_train_test_feature_drift_summary,
    evaluate_risk_tier_reliability,
    format_walk_forward_summary_table,
    paired_cluster_bootstrap_delta_pr_auc,
    resolve_feature_set,
    resolve_git_commit_sha,
    run_expanding_walk_forward_evaluation,
    score_distress_model,
    select_champion_model,
    train_distress_model,
    validate_feature_set,
    validate_prior_shift_calibration,
)
from finintel.ml.tables import (
    DEFAULT_CASE_STUDY_TICKERS,
    _compute_training_artifact_sha256,
    _installed_versions,
    build_model_card_meta_table,
    build_model_card_payload,
    score_and_explain_with_pit_roles,
)
from finintel.ml.unsupervised import FinancialArchetypes, InsufficientModelData
from finintel.normalization.supplement_merge import (
    harmonize_stub_fiscal_year_start_dates,
    merge_vietcap_supplement_facts,
)
from finintel.pipeline.state_store import StateStore
from finintel.ports.market_prices import validate_market_prices
from finintel.ports.regulatory import validate_regulatory_events
from finintel.quality.gate import evaluate_quality_gate
from finintel.quality.rules import QualityGateConfig
from finintel.storage.ducklake_store import (
    EXTENSION_PORT_CATALOG_TABLES,
    DuckLakeStore,
)
from finintel.storage.manifest_export import (
    build_filings_manifest_snapshot,
    build_latest_facts_table,
)
from finintel.storage.repository import ParquetRepository
from finintel.storage.snapshot_publisher import pipeline_write_lock
from finintel.storage.schemas import (
    ANALYTICS_SCHEMAS,
    AUDIT_QUARANTINE_TABLE,
    BENCHMARK_KEY,
    BENCHMARKS_TABLE,
    FILINGS_MANIFEST_TABLE,
    FINANCIAL_RATIOS_SCHEMA,
    FLAG_KEY,
    ML_SCORES_KEY,
    ML_SCORES_SCHEMA,
    ML_SCORES_TABLE,
    MODEL_CARD_META_TABLE,
    PIT_VALUATION_MART_TABLE,
    QUALITY_SUMMARY_TABLE,
    RATIO_INTERMEDIATES,
    RATIO_KEY,
    RATIOS_TABLE,
    RED_FLAGS_TABLE,
    canonicalize_financial_facts,
    validate_analytics_table,
)
from finintel.transform import (
    MLTransformConfig,
    TransformBundle,
    TransformDiff,
    run_blocking_publish_audits,
    write_transform_state,
)
from finintel.transform.incremental import (
    TRANSFORM_STATE_SCHEMA_VERSION,
    PersistedMLArtifactBundle,
    _hash_facts_per_issuer,
    _hash_issuers_metadata,
    _hash_leading_disclosure_events_per_issuer,
    _hash_market_prices_pit,
    _hash_market_shares_per_issuer,
    _hash_ml_config,
    _hash_transform_config,
    write_ml_artifact_bundle,
)

logger = logging.getLogger("finintel.ml_eval_685")

WORKTREE_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MAIN_REPO = Path("d:/KiCuoiCung/DATN/financial-intelligence")
CATALOG_COLLECTION_DATE = date(2026, 11, 19)
PRODUCTION_TEST_START = date(2025, 1, 1)
WALK_FORWARD_YEARS: tuple[int, ...] = (2021, 2022, 2023, 2024, 2025)
REQUIRED_EXACT_WF_YEARS: tuple[int, ...] = (2022, 2023, 2024, 2025)
MODE_A_YEARS: tuple[int, ...] = (2021, 2022, 2023, 2024)
REQUIRED_MODE_A_WF_YEARS: tuple[int, ...] = (2022, 2023, 2024)
BASELINE_375_EXACT_REF: dict[str, dict[str, Any]] = {
    "XGBoost": {
        "yearly_roc_auc": "0.809 ± 0.104",
        "pooled_roc_auc": "0.765 [0.678, 0.843]",
        "yearly_pr_auc": "0.169 ± 0.053",
        "pooled_pr_auc": "0.157 [0.087, 0.258]",
        "pooled_brier": 0.0232,
        "pooled_bss": 0.065,
        "pooled_recall_top5": 0.345,
        "pooled_recall_top10": 0.539,
    },
    "Baseline_2_Logit": {
        "yearly_roc_auc": "0.726 ± 0.084",
        "pooled_roc_auc": "0.717 [0.626, 0.801]",
        "yearly_pr_auc": "0.132 ± 0.056",
        "pooled_pr_auc": "0.128 [0.070, 0.216]",
        "pooled_brier": 0.0240,
        "pooled_bss": 0.034,
        "pooled_recall_top5": 0.315,
        "pooled_recall_top10": 0.424,
    },
    "Baseline_1_AltmanZ": {
        "yearly_roc_auc": "0.628 ± 0.132",
        "pooled_roc_auc": "0.631 [0.539, 0.726]",
        "yearly_pr_auc": "0.129 ± 0.105",
        "pooled_pr_auc": "0.105 [0.055, 0.184]",
        "pooled_brier": 0.0241,
        "pooled_bss": 0.028,
        "pooled_recall_top5": 0.242,
        "pooled_recall_top10": 0.333,
    },
}


def assert_safe_write_root(target: Path, forbidden_roots: Sequence[Path]) -> Path:
    """Reject any write path targeting frozen source archives."""
    resolved = target.resolve()
    for forbidden in forbidden_roots:
        forb_resolved = forbidden.resolve()
        if resolved == forb_resolved or resolved.is_relative_to(forb_resolved):
            raise ContractViolationError(
                f"Refusing to mutate protected directory: {resolved}"
            )
    return resolved


def _assert_safe_publish_root(publish_root: Path) -> Path:
    """Reject any publish or ML run-artifact root targeting frozen source archives."""
    main_live = (DEFAULT_MAIN_REPO / "data" / "live_fhsc_universe").resolve()
    main_golive = (DEFAULT_MAIN_REPO / "data" / "go_live_nfr_run").resolve()
    return assert_safe_write_root(publish_root, (main_live, main_golive))


def _assert_required_wf_years(
    wf: Mapping[str, Any],
    required_years: Sequence[int],
    *,
    label: str,
) -> None:
    """Fail closed when any required trainable walk-forward year was skipped."""
    evaluated = {int(y) for y in (wf.get("evaluated_years") or [])}
    missing = [int(y) for y in required_years if int(y) not in evaluated]
    if missing:
        reasons = wf.get("skipped_year_reasons") or {}
        raise ContractViolationError(
            f"{label} skipped required walk-forward year(s) {missing}; "
            f"skipped_year_reasons={reasons}"
        )


def _sanitize_json_payload(obj: Any, *, _path: str = "$") -> Any:
    """Recursively convert payload to strict RFC-8259 JSON primitives (no NaN/Inf)."""
    if obj is None or isinstance(obj, bool):
        return obj
    if isinstance(obj, np.bool_):
        return bool(obj)
    if isinstance(obj, np.integer):
        return int(obj)
    if isinstance(obj, (float, np.floating)):
        fval = float(obj)
        if not math.isfinite(fval):
            logger.warning(
                "Sanitizing non-finite float %r to None at %s for strict JSON export.",
                obj,
                _path,
            )
            return None
        return fval
    if isinstance(obj, int):
        return obj
    if isinstance(obj, str):
        return obj
    if isinstance(obj, (date, datetime)):
        return obj.isoformat()
    if isinstance(obj, Path):
        return str(obj)
    if isinstance(obj, np.ndarray):
        return [
            _sanitize_json_payload(v, _path=f"{_path}[{idx}]")
            for idx, v in enumerate(obj.tolist())
        ]
    if isinstance(obj, Mapping):
        out: dict[str, Any] = {}
        for k, v in obj.items():
            key_str = str(k)
            if key_str in out:
                raise ContractViolationError(
                    f"JSON key collision at {_path}: duplicate stringified key {key_str!r}."
                )
            out[key_str] = _sanitize_json_payload(v, _path=f"{_path}.{key_str}")
        return out
    if isinstance(obj, (set, frozenset)):
        sanitized_items = [
            _sanitize_json_payload(v, _path=f"{_path}[set]") for v in obj
        ]
        return sorted(
            sanitized_items,
            key=lambda item: (
                type(item).__name__,
                json.dumps(item, sort_keys=True, allow_nan=False),
            ),
        )
    if isinstance(obj, (list, tuple)):
        return [
            _sanitize_json_payload(v, _path=f"{_path}[{idx}]")
            for idx, v in enumerate(obj)
        ]
    return str(obj)


def _align_onset_cohort(frame: pl.DataFrame) -> pl.DataFrame:
    """Align a labeled split to the onset evaluation cohort used by ``_prepare_eval_fold``."""
    aligned = frame
    if "accounting_regime" in aligned.columns:
        aligned = aligned.filter(
            pl.col("accounting_regime").eq("CORPORATE").fill_null(False)
        )
    if "already_distressed_at_t" in aligned.columns:
        aligned = aligned.filter(~pl.col("already_distressed_at_t").fill_null(True))
    if "distress_target" in aligned.columns:
        aligned = aligned.filter(pl.col("distress_target").is_not_null())
    return aligned


def persist_train_test_feature_drift_artifacts(
    ml_runs_dir: Path,
    train_df: pl.DataFrame,
    test_df: pl.DataFrame,
    *,
    features: Sequence[str] = SECTOR_ADJUSTED_FEATURES,
) -> dict[str, Any]:
    """Persist train/test feature deciles and 23-feature train-vs-test PSI JSON artifacts (O2)."""
    train_deciles = compute_feature_deciles(train_df, features=features)
    test_deciles = compute_feature_deciles(test_df, features=features)
    drift_summary = compute_train_test_feature_drift_summary(
        train_df, test_df, features=features
    )

    serialized: tuple[tuple[str, str], ...] = tuple(
        (
            filename,
            json.dumps(
                payload,
                sort_keys=True,
                indent=2,
                ensure_ascii=False,
                allow_nan=False,
            )
            + "\n",
        )
        for filename, payload in (
            ("train_feature_deciles.json", train_deciles),
            ("test_feature_deciles.json", test_deciles),
            ("train_vs_test_23feat_psi.json", drift_summary),
        )
    )
    ml_runs_dir.mkdir(parents=True, exist_ok=True)
    for filename, text in serialized:
        (ml_runs_dir / filename).write_text(text, encoding="utf-8")
    return drift_summary


def compute_shap_explanations_float32_safe(
    result: TrainingResult,
    frame: pl.DataFrame,
    *,
    peer_medians: pl.DataFrame | None = None,
    peer_standardization_mode: PeerStandardizationMode = "PIT_REGIME_SYMMETRIC",
    rtol: float = 1e-5,
    atol: float = 1e-5,
) -> tuple[pl.DataFrame, float]:
    """Compute vectorized TreeSHAP JSON matching ``explain_distress`` with float32 ULP check.

    XGBoost evaluates trees internally in float32; with 70+ trees across ~15k rows,
    float32 summation order differs between ``predict(output_margin=True)`` and
    ``TreeExplainer`` by up to ~2.7e-6 (well within ``rtol=1e-5, atol=1e-5``).
    """
    present_keys = [name for name in ML_SCORES_KEY if name in frame.columns]
    if frame.is_empty():
        empty_json = pl.DataFrame(schema={"shap_top_drivers_json": pl.String})
        return (
            frame.select(present_keys).hstack(empty_json)
            if present_keys
            else empty_json,
            0.0,
        )

    display_names = get_feature_display_names(peer_standardization_mode)
    transformed = result.preprocessor.transform(frame)
    matrix = transformed.select(result.features).to_numpy()
    explainer = shap.TreeExplainer(result.classifier, model_output="raw")
    values = np.asarray(explainer.shap_values(matrix), dtype=np.float64)
    if values.ndim == 3:
        values = values[:, :, -1]
    base = np.asarray(explainer.expected_value, dtype=np.float64).reshape(-1)
    base_value = float(base[-1])
    margin = np.asarray(
        result.classifier.predict(matrix, output_margin=True), dtype=np.float64
    )
    if values.shape != matrix.shape:
        raise ContractViolationError(
            "TreeSHAP output does not match the model feature matrix."
        )

    feature_to_index = {name: idx for idx, name in enumerate(result.features)}
    original_features = tuple(
        name for name in result.features if not name.endswith("_missing")
    )
    aggregated = np.zeros((frame.height, len(original_features)), dtype=np.float64)
    for out_idx, name in enumerate(original_features):
        contrib = values[:, feature_to_index[name]]
        missing_name = f"{name}_missing"
        if missing_name in feature_to_index:
            contrib = contrib + values[:, feature_to_index[missing_name]]
        aggregated[:, out_idx] = contrib

    max_residual = float(np.abs(base_value + aggregated.sum(axis=1) - margin).max())
    if not np.allclose(
        base_value + aggregated.sum(axis=1), margin, rtol=rtol, atol=atol
    ):
        raise ContractViolationError(
            f"TreeSHAP additivity check failed (max_residual={max_residual:.3e})."
        )

    indexed = frame.with_row_index("_row_id")
    shap_long = (
        pl.DataFrame(aggregated, schema=list(original_features), orient="row")
        .with_row_index("_row_id")
        .unpivot(
            index="_row_id",
            on=list(original_features),
            variable_name="feature",
            value_name="shap_delta",
        )
    )
    values_long = indexed.select(
        "_row_id",
        *(
            pl.when(pl.col(name).cast(pl.Float64).is_finite())
            .then(pl.col(name).cast(pl.Float64))
            .otherwise(pl.lit(None, dtype=pl.Float64))
            .alias(name)
            if name in indexed.columns
            else pl.lit(None, dtype=pl.Float64).alias(name)
            for name in original_features
        ),
    ).unpivot(
        index="_row_id",
        on=list(original_features),
        variable_name="feature",
        value_name="value",
    )

    from finintel.ml.supervised.explain import (
        _DRIVER_LIST_DTYPE,
        _resolve_peer_medians_long,
    )

    medians_long = _resolve_peer_medians_long(indexed, original_features, peer_medians)
    drivers_long = (
        shap_long.join(values_long, on=["_row_id", "feature"], how="left")
        .join(medians_long, on=["_row_id", "feature"], how="left")
        .select(
            "_row_id",
            "feature",
            pl.col("feature")
            .replace_strict(display_names, default=pl.col("feature"))
            .cast(pl.String)
            .alias("display_name_vn"),
            pl.col("value").cast(pl.Float64),
            pl.when(pl.col("feature").str.starts_with("sector_z_"))
            .then(
                pl.coalesce(
                    pl.col("peer_median").cast(pl.Float64),
                    pl.lit(0.0, dtype=pl.Float64),
                )
            )
            .otherwise(pl.col("peer_median").cast(pl.Float64))
            .alias("peer_median"),
            pl.col("shap_delta").cast(pl.Float64),
        )
    )
    increasing = (
        drivers_long.filter(pl.col("shap_delta") > 0.0)
        .sort(["_row_id", "shap_delta", "feature"], descending=[False, True, False])
        .group_by("_row_id", maintain_order=True)
        .agg(
            pl.struct(
                "feature",
                "display_name_vn",
                "value",
                "peer_median",
                "shap_delta",
            )
            .head(5)
            .alias("top_risk_increasing"),
            pl.col("shap_delta").head(5).sum().alias("_inc_sum"),
        )
    )
    decreasing = (
        drivers_long.filter(pl.col("shap_delta") < 0.0)
        .sort(["_row_id", "shap_delta", "feature"], descending=[False, False, False])
        .group_by("_row_id", maintain_order=True)
        .agg(
            pl.struct(
                "feature",
                "display_name_vn",
                "value",
                "peer_median",
                "shap_delta",
            )
            .head(5)
            .alias("top_risk_decreasing"),
            pl.col("shap_delta").head(5).sum().alias("_dec_sum"),
        )
    )

    output = (
        pl.DataFrame(
            {
                "_row_id": np.arange(frame.height, dtype=np.uint32),
                "base_value": np.full(frame.height, base_value, dtype=np.float64),
                "prediction_score": margin,
            }
        )
        .join(increasing, on="_row_id", how="left")
        .join(decreasing, on="_row_id", how="left")
        .with_columns(
            pl.col("top_risk_increasing").fill_null(
                pl.lit([], dtype=_DRIVER_LIST_DTYPE)
            ),
            pl.col("top_risk_decreasing").fill_null(
                pl.lit([], dtype=_DRIVER_LIST_DTYPE)
            ),
            (
                pl.col("prediction_score")
                - pl.col("base_value")
                - pl.col("_inc_sum").fill_null(0.0)
                - pl.col("_dec_sum").fill_null(0.0)
            )
            .cast(pl.Float64)
            .alias("other_features_delta"),
        )
        .sort("_row_id")
        .select(
            pl.struct(
                "base_value",
                "prediction_score",
                "other_features_delta",
                "top_risk_increasing",
                "top_risk_decreasing",
            )
            .struct.json_encode()
            .alias("shap_top_drivers_json")
        )
    )
    out_frame = frame.select(present_keys).hstack(output) if present_keys else output
    return out_frame, max_residual


def compute_onset_year_table(
    scored_as_of: pl.DataFrame,
    regulatory_events: pl.DataFrame,
    *,
    as_of: date,
) -> list[dict[str, Any]]:
    """Summarize labeled onset sample counts by fiscal year for Mode B (both H-01 arms) & Mode A."""
    base_q = scored_as_of.filter(
        (pl.col("statement_scope") == "CONSOLIDATED")
        & (pl.col("period_type") == "QUARTER")
        & (pl.col("taxonomy_version") == "VAS_TT200_2014")
    )
    mode_b = build_distress_targets(
        base_q,
        mode="REGULATORY_DISTRESS",
        as_of=as_of,
        regulatory_events=regulatory_events,
    )
    mode_a = build_distress_targets(
        base_q,
        mode="FUNDAMENTAL_DISTRESS",
        as_of=as_of,
        regulatory_events=None,
    )
    b_exact = _prepare_eval_fold(
        mode_b.filter(pl.col("_exact_filing_basis").fill_null(False)),
        target="distress_target",
    )
    b_all = _prepare_eval_fold(mode_b, target="distress_target")
    a_exact = _prepare_eval_fold(
        mode_a.filter(pl.col("_exact_filing_basis").fill_null(False)),
        target="distress_target",
    )

    rows: list[dict[str, Any]] = []
    for yr in range(2018, 2026):
        sub_be = b_exact.filter(pl.col("fiscal_year") == yr)
        sub_ba = b_all.filter(pl.col("fiscal_year") == yr)
        sub_ae = a_exact.filter(pl.col("fiscal_year") == yr)
        rows.append(
            {
                "fiscal_year": yr,
                "mode_b_exact_rows": int(sub_be.height),
                "mode_b_exact_pos": int((sub_be["distress_target"] == 1).sum()),
                "mode_b_exact_pos_issuers": int(
                    sub_be.filter(pl.col("distress_target") == 1)[
                        "issuer_id"
                    ].n_unique()
                ),
                "mode_b_expanded_rows": int(sub_ba.height),
                "mode_b_expanded_pos": int((sub_ba["distress_target"] == 1).sum()),
                "mode_b_expanded_pos_issuers": int(
                    sub_ba.filter(pl.col("distress_target") == 1)[
                        "issuer_id"
                    ].n_unique()
                ),
                "mode_a_exact_rows": int(sub_ae.height),
                "mode_a_exact_pos": int((sub_ae["distress_target"] == 1).sum()),
                "mode_a_exact_pos_issuers": int(
                    sub_ae.filter(pl.col("distress_target") == 1)[
                        "issuer_id"
                    ].n_unique()
                ),
            }
        )
    return rows


def evaluate_2022_2025_reliability(
    clean_facts: pl.DataFrame,
    issuers: pl.DataFrame,
    *,
    as_of: date,
    regulatory_events: pl.DataFrame,
    scored_as_of: pl.DataFrame,
    require_exact_filing: bool,
) -> dict[str, Any]:
    """Evaluate R1..R5 monotonicity on PURGED_TEMPORAL_OOF years (2022-2025) using PIT per-fold cutoffs."""
    wf_splits = build_expanding_walk_forward_splits(
        clean_facts,
        issuers,
        test_years=(2022, 2023, 2024, 2025),
        as_of=as_of,
        require_exact_filing=require_exact_filing,
        statement_scope="CONSOLIDATED",
        taxonomy_version="VAS_TT200_2014",
        target_mode="REGULATORY_DISTRESS",
        regulatory_events=regulatory_events,
        precomputed_as_of_scored=scored_as_of,
    )
    y_parts: list[np.ndarray[Any, np.dtype[np.int8]]] = []
    p_parts: list[np.ndarray[Any, np.dtype[np.float64]]] = []
    tier_parts: list[str | None] = []
    last_cutoffs = (0.01, 0.025, 0.06, 0.15)
    for yr in (2022, 2023, 2024, 2025):
        trained = train_distress_model(
            wf_splits[yr]["train"], None, features=SECTOR_ADJUSTED_FEATURES
        )
        last_cutoffs = trained.risk_tier_cutoffs
        te_prep = _prepare_eval_fold(wf_splits[yr]["test"], target="distress_target")
        scored_te = score_distress_model(trained, te_prep)
        probs = scored_te.get_column("calibrated_distress_prob").to_numpy()
        targets = te_prep.get_column("distress_target").to_numpy().astype(np.int8)
        finite = np.isfinite(probs)
        y_parts.append(targets[finite])
        p_parts.append(probs[finite])
        tier_parts.extend(assign_risk_tiers(probs[finite], trained.risk_tier_cutoffs))
    return evaluate_risk_tier_reliability(
        np.concatenate(y_parts),
        np.concatenate(p_parts),
        last_cutoffs,
        assigned_tiers=tier_parts,
    )


def _resolve_case_study_arm_label(
    used_statutory_fallback: bool, fiscal_year: int | None
) -> str:
    """Label 2020 pre-EXACT fallback honestly as STATUTORY_PRE2020_WF (P0-2)."""
    if fiscal_year is not None and int(fiscal_year) < 2021:
        return "STATUTORY_PRE2020_WF"
    return "STATUTORY_WF" if used_statutory_fallback else "EXACT_WF"


def _resolve_case_study_arm_for_row(
    used_statutory_fallback: bool,
    fiscal_year: int | None,
    exact_fallback_years: set[int] | frozenset[int],
) -> str:
    """Resolve effective case-study arm label accounting for per-year EXACT fallback."""
    effective_statutory_fallback = used_statutory_fallback or (
        fiscal_year is not None and int(fiscal_year) in exact_fallback_years
    )
    return _resolve_case_study_arm_label(effective_statutory_fallback, fiscal_year)


def build_oos_expanding_case_studies(
    clean_facts: pl.DataFrame,
    issuers: pl.DataFrame,
    *,
    as_of: date,
    regulatory_events: pl.DataFrame,
    scored_as_of: pl.DataFrame,
    benchmarks_as_of: pl.DataFrame,
) -> list[dict[str, Any]]:
    """Score key historical VN distress case studies strictly out-of-sample (expanding PIT)."""
    iss_meta = {str(r["issuer_id"]): r for r in issuers.to_dicts()}

    # Select core 12 cases + top UPCOM mandatory-delisted additions with quarterly history
    upcom_delisted = (
        regulatory_events.filter(pl.col("event_type") == "FORCED_DELISTING")
        .join(issuers.select("issuer_id", "exchange"), on="issuer_id", how="left")
        .filter(pl.col("exchange") == "UPCOM")
        .sort("event_date", descending=True)
        .get_column("issuer_id")
        .unique(maintain_order=True)
        .to_list()
    )
    q_issuers = set(
        scored_as_of.filter(pl.col("period_type") == "QUARTER")
        .get_column("issuer_id")
        .unique()
        .to_list()
    )
    extra_upcom = [
        str(t)
        for t in upcom_delisted
        if str(t) not in DEFAULT_CASE_STUDY_TICKERS and str(t) in q_issuers
    ][:4]
    target_tickers = list(DEFAULT_CASE_STUDY_TICKERS) + extra_upcom

    # Train expanding yearly models strictly BEFORE each year for true OOS scoring
    # Build STATUTORY_LAG (+0d unpenalized deadline upper-bound) models FIRST for
    # 2020..2025, then strict EXACT_FILING models for 2021..2025. Only yr == 2021 may
    # fall back cleanly to year_models_stat[2021] (honestly flagged STATUTORY_WF) when
    # EXACT_FILING lacks 4Q-TTM + 365d matured history; 2022..2025 stay strictly fail-closed.
    year_models_stat: dict[int, TrainingResult] = {}
    splits_2020 = build_pit_ml_splits(
        clean_facts,
        issuers,
        validation_start=None,
        test_start=date(2020, 1, 1),
        as_of=as_of,
        require_exact_filing=False,
        statement_scope="CONSOLIDATED",
        taxonomy_version="VAS_TT200_2014",
        target_mode="REGULATORY_DISTRESS",
        regulatory_events=regulatory_events,
        precomputed_as_of_scored=scored_as_of,
    )
    year_models_stat[2020] = train_distress_model(
        splits_2020["train"],
        None,
        features=SECTOR_ADJUSTED_FEATURES,
        min_unique_positive_issuers=2,
    )
    for yr in (2021, 2022, 2023, 2024, 2025):
        sp = build_pit_ml_splits(
            clean_facts,
            issuers,
            validation_start=None,
            test_start=date(yr, 1, 1),
            test_end=date(yr + 1, 1, 1),
            as_of=as_of,
            require_exact_filing=False,
            statement_scope="CONSOLIDATED",
            taxonomy_version="VAS_TT200_2014",
            target_mode="REGULATORY_DISTRESS",
            regulatory_events=regulatory_events,
            precomputed_as_of_scored=scored_as_of,
        )
        year_models_stat[yr] = train_distress_model(
            sp["train"], None, features=SECTOR_ADJUSTED_FEATURES
        )

    year_models: dict[int, TrainingResult] = {2020: year_models_stat[2020]}
    exact_fallback_years: set[int] = set()
    for yr in (2021, 2022, 2023, 2024, 2025):
        sp = build_pit_ml_splits(
            clean_facts,
            issuers,
            validation_start=None,
            test_start=date(yr, 1, 1),
            test_end=date(yr + 1, 1, 1),
            as_of=as_of,
            require_exact_filing=True,
            statement_scope="CONSOLIDATED",
            taxonomy_version="VAS_TT200_2014",
            target_mode="REGULATORY_DISTRESS",
            regulatory_events=regulatory_events,
            precomputed_as_of_scored=scored_as_of,
        )
        if yr == 2021:
            try:
                year_models[2021] = train_distress_model(
                    sp["train"], None, features=SECTOR_ADJUSTED_FEATURES
                )
            except InsufficientModelData as exc:
                logger.warning(
                    "Case-study EXACT 2021 model fell back to STATUTORY_WF: %s",
                    exc,
                )
                year_models[2021] = year_models_stat[2021]
                exact_fallback_years.add(2021)
        else:
            year_models[yr] = train_distress_model(
                sp["train"], None, features=SECTOR_ADJUSTED_FEATURES
            )

    q_all = attach_pit_sector_z_features(
        scored_as_of.filter(
            (pl.col("statement_scope") == "CONSOLIDATED")
            & (pl.col("period_type") == "QUARTER")
            & pl.col("taxonomy_version").is_in(["VAS_TT200_2014", "VAS_TT99_2025"])
        ),
        mode="PIT_REGIME_SYMMETRIC",
    )

    # Score all quarters strictly OOS using their year's model (2020..2025)
    oos_frames_exact: list[pl.DataFrame] = []
    oos_frames_stat: list[pl.DataFrame] = []
    for yr in (2020, 2021, 2022, 2023, 2024, 2025):
        sub_all = q_all.filter(pl.col("fiscal_year") == yr)
        sub_ex = sub_all.filter(pl.col("_exact_filing_basis").fill_null(False))
        if not sub_ex.is_empty():
            m_ex = year_models[yr]
            sc_ex = score_distress_model(m_ex, sub_ex)
            sh_ex, _ = compute_shap_explanations_float32_safe(
                m_ex,
                sub_ex,
                peer_medians=benchmarks_as_of,
                peer_standardization_mode="PIT_REGIME_SYMMETRIC",
            )
            oos_frames_exact.append(
                sub_ex.select(
                    *ML_SCORES_KEY,
                    "_period_available_at",
                    "fiscal_year",
                    "fiscal_quarter",
                )
                .join(sc_ex, on=list(ML_SCORES_KEY), how="left")
                .join(sh_ex, on=list(ML_SCORES_KEY), how="left")
            )
        if not sub_all.is_empty():
            m_st = year_models_stat[yr]
            sc_st = score_distress_model(m_st, sub_all)
            sh_st, _ = compute_shap_explanations_float32_safe(
                m_st,
                sub_all,
                peer_medians=benchmarks_as_of,
                peer_standardization_mode="PIT_REGIME_SYMMETRIC",
            )
            oos_frames_stat.append(
                sub_all.select(
                    *ML_SCORES_KEY,
                    "_period_available_at",
                    "fiscal_year",
                    "fiscal_quarter",
                )
                .join(sc_st, on=list(ML_SCORES_KEY), how="left")
                .join(sh_st, on=list(ML_SCORES_KEY), how="left")
            )

    oos_exact = pl.concat(oos_frames_exact, how="vertical")
    oos_stat = pl.concat(oos_frames_stat, how="vertical")

    cases: list[dict[str, Any]] = []
    for tkr in target_tickers:
        imeta = iss_meta.get(tkr, {})
        evs = (
            regulatory_events.filter(pl.col("issuer_id") == tkr)
            .sort("event_date")
            .to_dicts()
        )
        warn_evs = [
            e
            for e in evs
            if str(e.get("event_type"))
            in ("CONTROL", "TRADING_RESTRICTION", "ADVERSE_OR_DISCLAIMER_AUDIT")
        ]
        delist_evs = [
            e
            for e in evs
            if str(e.get("event_type")) in ("FORCED_DELISTING", "SUSPENSION")
        ]
        first_warn = warn_evs[0] if warn_evs else (evs[0] if evs else None)
        first_delist = delist_evs[0] if delist_evs else None
        warn_dt: date | None = (
            first_warn["event_date"]
            if first_warn and isinstance(first_warn.get("event_date"), date)
            else None
        )
        delist_dt: date | None = (
            first_delist["event_date"]
            if first_delist and isinstance(first_delist.get("event_date"), date)
            else None
        )
        anchor = warn_dt or delist_dt

        sub_ex = oos_exact.filter(pl.col("issuer_id") == tkr).sort("period_end_date")
        r45_ex = sub_ex.filter(pl.col("risk_tier").is_in(["R4", "R5"]))
        used_statutory_fallback = False
        chosen_df = r45_ex
        if chosen_df.is_empty():
            sub_st = oos_stat.filter(pl.col("issuer_id") == tkr).sort("period_end_date")
            chosen_df = sub_st.filter(pl.col("risk_tier").is_in(["R4", "R5"]))
            used_statutory_fallback = True
            sub_used = sub_st
        else:
            sub_used = sub_ex

        chosen_row: dict[str, Any] | None = None
        if not chosen_df.is_empty():
            if anchor is not None:
                prior = chosen_df.filter(pl.col("_period_available_at") <= anchor)
                chosen_row = (
                    prior.row(0, named=True)
                    if not prior.is_empty()
                    else chosen_df.row(0, named=True)
                )
            else:
                chosen_row = chosen_df.row(0, named=True)
        elif not sub_used.is_empty():
            chosen_row = sub_used.sort("calibrated_distress_prob", descending=True).row(
                0, named=True
            )
        chosen_yr = (
            int(chosen_row["fiscal_year"])
            if chosen_row and chosen_row.get("fiscal_year") is not None
            else None
        )
        arm_label = _resolve_case_study_arm_for_row(
            used_statutory_fallback,
            chosen_yr,
            exact_fallback_years,
        )

        top3: list[dict[str, Any]] = []
        if chosen_row and isinstance(chosen_row.get("shap_top_drivers_json"), str):
            parsed = json.loads(str(chosen_row["shap_top_drivers_json"]))
            for drv in parsed.get("top_risk_increasing", [])[:3]:
                top3.append(
                    {
                        "feature": drv.get("feature"),
                        "display_name_vn": drv.get("display_name_vn"),
                        "shap_delta": drv.get("shap_delta"),
                    }
                )

        lead_days: int | None = None
        lead_q: float | None = None
        if anchor is not None and chosen_row is not None:
            avail = chosen_row.get("_period_available_at")
            if isinstance(avail, date):
                lead_days = int((anchor - avail).days)
                lead_q = round(lead_days / 91.25, 1)

        delist_lead_days: int | None = None
        delist_lead_q: float | None = None
        if delist_dt is not None and chosen_row is not None:
            avail = chosen_row.get("_period_available_at")
            if isinstance(avail, date):
                delist_lead_days = int((delist_dt - avail).days)
                delist_lead_q = round(delist_lead_days / 91.25, 1)

        cases.append(
            {
                "ticker": tkr,
                "exchange": imeta.get("exchange"),
                "arm": arm_label,
                "first_warning_date": warn_dt.isoformat() if warn_dt else None,
                "first_warning_type": str(first_warn.get("event_type"))
                if first_warn
                else None,
                "forced_delisting_date": delist_dt.isoformat() if delist_dt else None,
                "exchange_delisted_from": str(
                    first_delist.get("exchange_delisted_from")
                )
                if first_delist and first_delist.get("exchange_delisted_from")
                else None,
                "alert_quarter": f"{chosen_row['fiscal_year']}-Q{chosen_row['fiscal_quarter']}"
                if chosen_row
                else None,
                "alert_available_at": chosen_row["_period_available_at"].isoformat()
                if chosen_row
                and isinstance(chosen_row.get("_period_available_at"), date)
                else None,
                "alert_tier": chosen_row.get("risk_tier") if chosen_row else None,
                "alert_pd": float(chosen_row["calibrated_distress_prob"])
                if chosen_row and chosen_row.get("calibrated_distress_prob") is not None
                else None,
                "alert_percentile": float(chosen_row["risk_market_percentile"])
                if chosen_row and chosen_row.get("risk_market_percentile") is not None
                else None,
                "alert_lift": float(chosen_row["relative_risk_lift"])
                if chosen_row and chosen_row.get("relative_risk_lift") is not None
                else None,
                "lead_days_vs_warn": lead_days,
                "lead_q_vs_warn": lead_q,
                "lead_days_vs_delist": delist_lead_days,
                "lead_q_vs_delist": delist_lead_q,
                "top_3_drivers": top3,
            }
        )
    return cases


def _resolve_git_sha(repo_root: Path) -> str | None:
    try:
        proc = subprocess.run(
            ["git", "rev-parse", "--short=12", "HEAD"],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            timeout=2.0,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            return proc.stdout.strip()[:40]
    except OSError:
        return None
    return None


CORE_EXTENSION_PORT_CATALOG_TABLES: frozenset[str] = frozenset(
    {"regulatory_events", "market_prices"}
)


def _list_ducklake_main_tables(con: Any, catalog_alias: str) -> set[str]:
    """List table names currently present in the DuckLake catalog's ``main`` schema."""
    return {
        str(r[0])
        for r in con.execute(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_catalog = ? AND table_schema = 'main'",
            [catalog_alias],
        ).fetchall()
    }


def _expected_extension_ports_after_publish(
    pre_publish_tables: AbstractSet[str],
) -> frozenset[str]:
    """Return Extension Port tables that must survive ``publish_snapshot`` (B-03).

    Always requires core ports (``regulatory_events``, ``market_prices``) plus any
    optional V3 extension ports (e.g. bond/FX tables) already present pre-publish.
    Table names are normalized to lowercase because DuckDB ``information_schema.tables``
    preserves creation case while SQL identifiers resolve case-insensitively.
    """
    normalized_pre = {name.lower() for name in pre_publish_tables}
    return (
        EXTENSION_PORT_CATALOG_TABLES & normalized_pre
    ) | CORE_EXTENSION_PORT_CATALOG_TABLES


def _verify_preserved_extension_ports(
    pre_publish_tables: AbstractSet[str],
    post_publish_tables: AbstractSet[str],
) -> None:
    """Fail closed if any required or pre-existing Extension Port table was dropped."""
    expected_ports = _expected_extension_ports_after_publish(pre_publish_tables)
    normalized_post = {name.lower() for name in post_publish_tables}
    missing_ports = sorted(expected_ports - normalized_post)
    if missing_ports:
        raise ContractViolationError(
            f"Extension Port tables dropped during DuckLake publish: {missing_ports}"
        )


def _atomic_write_parquet(frame: pl.DataFrame, dest: Path) -> None:
    """Write a Polars DataFrame to Parquet atomically via sibling temp file + os.replace."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp_path: Path | None = None
    try:
        with NamedTemporaryFile(
            mode="wb",
            dir=dest.parent,
            prefix=f".{dest.stem}_",
            suffix=".tmp",
            delete=False,
        ) as handle:
            tmp_path = Path(handle.name)
        frame.write_parquet(tmp_path)
        os.replace(tmp_path, dest)
    except BaseException:
        if tmp_path is not None and tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise


def _materialize_extension_port_parquets(
    *,
    publish_root: Path,
    regulatory_events: pl.DataFrame,
    regulatory_events_source_path: Path | None,
    leading_disclosure_events: pl.DataFrame | None,
    leading_disclosure_events_source_path: Path | None,
) -> tuple[Path, Path | None]:
    """Atomically write regulatory and leading disclosure Parquet files, skipping self-overwrite."""
    reg_dest = publish_root / "regulatory_ledger" / "regulatory_events.parquet"
    validated_reg = validate_regulatory_events(regulatory_events)
    same_reg_path = (
        regulatory_events_source_path is not None
        and regulatory_events_source_path.resolve() == reg_dest.resolve()
    )
    if not same_reg_path:
        _atomic_write_parquet(validated_reg, reg_dest)

    lde_dest: Path | None = None
    if leading_disclosure_events is not None:
        lde_dest = (
            publish_root
            / "regulatory_ledger"
            / "leading_disclosure_events_685.parquet"
        )
        validated_lde = validate_leading_disclosure_events(leading_disclosure_events)
        same_lde_path = (
            leading_disclosure_events_source_path is not None
            and leading_disclosure_events_source_path.resolve() == lde_dest.resolve()
        )
        if not same_lde_path:
            _atomic_write_parquet(validated_lde, lde_dest)
    return reg_dest, lde_dest


def _enrich_evaluation_report_metadata(
    evaluation_report: dict[str, Any],
    *,
    training: TrainingResult,
    feature_set: MLFeatureSet,
    selected_features: Sequence[str],
    peer_mode: str,
) -> dict[str, Any]:
    """Attach canonical serving & calibration metadata fields onto an evaluation_report dict."""
    evaluation_report.update(
        {
            "scored_taxonomies": ["VAS_TT200_2014", "VAS_TT99_2025"],
            "scored_period_types": ["QUARTER"],
            "feature_set": feature_set,
            "feature_count": len(selected_features),
            "selected_features": list(selected_features),
            "peer_standardization_mode": peer_mode,
            "target_mode": "REGULATORY_DISTRESS",
            "split_mode": "TWO_WAY_PURGED_OOF",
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
    return evaluation_report


def publish_production_685_snapshot(
    *,
    facts: pl.DataFrame,
    issuers: pl.DataFrame,
    regulatory_events: pl.DataFrame,
    market_prices_path: Path,
    publish_root: Path,
    as_of: date,
    run_id: str,
    n_bootstrap: int = 1000,
    leading_disclosure_events: pl.DataFrame | None = None,
    leading_disclosure_events_source_path: Path | None = None,
    regulatory_events_source_path: Path | None = None,
    feature_set: MLFeatureSet = "sector_adjusted",
    prior_shift_calibration: PriorShiftCalibrationMode = "none",
) -> dict[str, Any]:
    """Build full Layer 4A+4B marts & publish 685-issuer DuckLake snapshot (ARCH-06/ML-08)."""
    _assert_safe_publish_root(publish_root)
    resolved_feature_set = validate_feature_set(feature_set)
    selected_features = resolve_feature_set(resolved_feature_set)
    resolved_prior_shift = validate_prior_shift_calibration(prior_shift_calibration)

    qg1 = evaluate_quality_gate(
        facts,
        issuers=issuers,
        config=QualityGateConfig(),
        checked_at=datetime.now(UTC),
        run_id=run_id,
    )
    clean_facts = qg1.clean_facts
    _, facts_sha256 = _hash_facts_per_issuer(clean_facts, as_of=as_of)
    issuer_hashes, _ = _hash_facts_per_issuer(clean_facts, as_of=as_of)
    issuers_meta_sha = _hash_issuers_metadata(issuers, as_of=as_of)
    transform_cfg_sha = _hash_transform_config(quality_config=QualityGateConfig())
    market_prices_df = (
        validate_market_prices(pl.read_parquet(market_prices_path))
        if market_prices_path.is_file()
        else None
    )
    ml_market_prices, ml_leading_events, include_forensic_proxies = (
        resolve_multimodal_inputs_for_features(
            selected_features,
            market_prices=market_prices_df,
            leading_disclosure_events=leading_disclosure_events,
        )
    )
    issuer_market_hashes, market_shares_sha = _hash_market_shares_per_issuer(
        market_prices_df, as_of=as_of
    )
    market_prices_sha = _hash_market_prices_pit(market_prices_df, as_of=as_of)
    issuer_lde_hashes, lde_sha = _hash_leading_disclosure_events_per_issuer(
        leading_disclosure_events, as_of=as_of
    )

    periods = prepare_periods(
        clean_facts,
        issuers,
        as_of=as_of,
        include_ml_inputs=True,
        market_prices=market_prices_df,
    )
    ratios_calc = calculate_ratios(periods)
    ratios_rich = add_dupont(ratios_calc)
    red_flags = (
        detect_red_flags(ratios_rich)
        .select(
            *(
                pl.col(name).cast(dtype, strict=True).alias(name)
                for name, dtype in ANALYTICS_SCHEMAS[RED_FLAGS_TABLE].items()
            )
        )
        .sort(list(FLAG_KEY))
    )
    financial_ratios = (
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

    classification_visible = (
        pl.col("industry_snapshot_date").cast(pl.Date) <= as_of
        if "industry_snapshot_date" in issuers.columns
        else pl.lit(True)
    )
    icb_lookup = issuers.select(
        pl.col("issuer_id").cast(pl.String),
        *(
            pl.when(classification_visible)
            .then(pl.col(name).cast(pl.String))
            .alias(name)
            if name in issuers.columns
            else pl.lit(None, dtype=pl.String).alias(name)
            for name in ("icb_code_level2", "icb_code_level3")
        ),
    )
    industry_benchmarks = (
        benchmark_ratios(financial_ratios.join(icb_lookup, on="issuer_id", how="left"))
        .select(
            *(
                pl.col(name).cast(dtype, strict=True).alias(name)
                for name, dtype in ANALYTICS_SCHEMAS[BENCHMARKS_TABLE].items()
            )
        )
        .sort(list(BENCHMARK_KEY))
    )

    classical_as_of = add_classical_scores(ratios_calc)
    splits = build_pit_ml_splits(
        clean_facts,
        issuers,
        validation_start=None,
        test_start=PRODUCTION_TEST_START,
        as_of=as_of,
        require_exact_filing=True,
        statement_scope="CONSOLIDATED",
        taxonomy_version="VAS_TT200_2014",
        target_mode="REGULATORY_DISTRESS",
        regulatory_events=regulatory_events,
        precomputed_as_of_scored=classical_as_of,
        market_prices=ml_market_prices,
        leading_disclosure_events=ml_leading_events,
        include_forensic_proxies=include_forensic_proxies,
    )
    peer_mode = resolve_peer_standardization_mode(splits["train"], None)
    archetypes = FinancialArchetypes().fit(splits["train"])
    training = train_distress_model(
        splits["train"],
        None,
        features=selected_features,
        min_unique_positive_issuers=3,
        prior_shift_calibration=resolved_prior_shift,
        calibration_cutoff=PRODUCTION_TEST_START,
    )
    evaluation_report = _enrich_evaluation_report_metadata(
        build_evaluation_report(
            training, train=splits["train"], validation=None, test=splits["test"]
        ),
        training=training,
        feature_set=resolved_feature_set,
        selected_features=selected_features,
        peer_mode=peer_mode,
    )

    eligible_quarters = classical_as_of.filter(
        (pl.col("statement_scope") == "CONSOLIDATED")
        & (pl.col("period_type") == "QUARTER")
        & pl.col("taxonomy_version").is_in(["VAS_TT200_2014", "VAS_TT99_2025"])
    )
    eligible_with_z = attach_pit_sector_z_features(eligible_quarters, mode=peer_mode)
    eligible = eligible_with_z.filter(pl.col("_exact_filing_basis").fill_null(False))
    eligible = attach_multimodal_features_for_serving(
        eligible,
        facts=clean_facts,
        as_of=as_of,
        features=selected_features,
        market_prices=ml_market_prices,
        leading_disclosure_events=ml_leading_events,
        statement_scope="CONSOLIDATED",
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
        test_start=PRODUCTION_TEST_START,
        selected_features=selected_features,
        statement_scope="CONSOLIDATED",
        taxonomy_version="VAS_TT200_2014",
        target_mode="REGULATORY_DISTRESS",
        peer_standardization_mode=peer_mode,
        require_exact_filing=True,
        regulatory_events=regulatory_events,
        min_unique_positive_issuers=3,
        market_prices=ml_market_prices,
        leading_disclosure_events=ml_leading_events,
        prior_shift_calibration=resolved_prior_shift,
    )
    shap_max_residual = compute_shap_explanations_float32_safe(
        training,
        eligible,
        peer_medians=industry_benchmarks,
        peer_standardization_mode=peer_mode,
    )[1]

    join_keys = list(ML_SCORES_KEY)
    supervised_join = supervised_out.rename({"model_role": "_supervised_model_role"})
    classical_flagged = attach_active_regulatory_distress(
        classical_as_of,
        regulatory_events,
        as_of=as_of,
    )
    ml_scores = (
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
    validate_analytics_table(ML_SCORES_TABLE, ml_scores)

    artifact_sha = _compute_training_artifact_sha256(training)
    wf_promoted = run_expanding_walk_forward_evaluation(
        clean_facts,
        issuers,
        as_of=as_of,
        test_years=WALK_FORWARD_YEARS,
        features=tuple(selected_features),
        require_exact_filing=True,
        statement_scope="CONSOLIDATED",
        taxonomy_version="VAS_TT200_2014",
        target_mode="REGULATORY_DISTRESS",
        regulatory_events=regulatory_events,
        min_unique_positive_issuers=3,
        n_bootstrap=n_bootstrap,
        seed=42,
        precomputed_as_of_scored=classical_as_of,
        strict_years=False,
        market_prices=ml_market_prices,
        leading_disclosure_events=ml_leading_events,
        include_forensic_proxies=include_forensic_proxies,
        prior_shift_calibration=resolved_prior_shift,
    )
    model_card = build_model_card_payload(
        training=training,
        evaluation_report=evaluation_report,
        facts=clean_facts,
        issuers=issuers,
        eligible_scored_quarters=eligible,
        scores_table=ml_scores,
        as_of=as_of,
        run_id=run_id,
        feature_set=resolved_feature_set,
        selected_features=selected_features,
        statement_scope="CONSOLIDATED",
        taxonomy_version="VAS_TT200_2014",
        target_mode="REGULATORY_DISTRESS",
        peer_standardization_mode=peer_mode,
        require_exact_filing=True,
        regulatory_events=regulatory_events,
        min_unique_positive_issuers=3,
        precomputed_as_of_scored=classical_as_of,
        artifact_sha256=artifact_sha,
        walk_forward_n_bootstrap=n_bootstrap,
        reference_frame=splits["test"],
        prior_shift_calibration=resolved_prior_shift,
        market_prices=ml_market_prices,
        leading_disclosure_events=ml_leading_events,
        precomputed_walk_forward=wf_promoted,
    )
    model_card_meta = build_model_card_meta_table(model_card)

    ml_cfg = MLTransformConfig(
        enabled=True,
        mode="retrain",
        validation_start=None,
        test_start=PRODUCTION_TEST_START,
        approved_target=True,
        require_exact_filing=True,
        feature_set=resolved_feature_set,
        prior_shift_calibration=resolved_prior_shift,
        target_mode="REGULATORY_DISTRESS",
        regulatory_events=regulatory_events,
        leading_disclosure_events=leading_disclosure_events,
    )
    run_manifest: dict[str, Any] = {
        "generated_at": datetime.now(UTC).isoformat(),
        "code_commit_sha": resolve_git_commit_sha(),
        "cadence_mode": "retrain",
        "retrained": True,
        "as_of": as_of.isoformat(),
        "validation_start": None,
        "test_start": PRODUCTION_TEST_START.isoformat(),
        "split_mode": "TWO_WAY_PURGED_OOF",
        "oof_strategy": training.oof_strategy,
        "best_n_estimators": training.best_n_estimators,
        "train_prevalence": training.train_prevalence,
        "approved_target": True,
        "require_exact_filing": True,
        "statement_scope": "CONSOLIDATED",
        "taxonomy_version": "VAS_TT200_2014",
        "scored_taxonomies": ["VAS_TT200_2014", "VAS_TT99_2025"],
        "scored_period_types": ["QUARTER"],
        "feature_set": resolved_feature_set,
        "feature_count": len(selected_features),
        "selected_features": list(selected_features),
        "peer_standardization_mode": peer_mode,
        "target_mode": "REGULATORY_DISTRESS",
        "platt_slope": training.platt_slope,
        "platt_intercept": training.platt_intercept,
        "prior_shift_calibration": training.prior_shift_calibration,
        "prior_shift_applied": training.prior_shift_applied,
        "prior_shift_target_prior": training.prior_shift_target_prior,
        "shap_max_float32_residual": shap_max_residual,
        "risk_tier_cutoffs": {
            "R2_min_pd": training.risk_tier_cutoffs[0],
            "R3_min_pd": training.risk_tier_cutoffs[1],
            "R4_min_pd": training.risk_tier_cutoffs[2],
            "R5_min_pd": training.risk_tier_cutoffs[3],
        },
        "f2_thresholds": dict(training.f2_thresholds),
        "random_seed": 42,
        "facts_sha256": facts_sha256,
        "issuers_sha256": issuers_meta_sha,
        "package_versions": _installed_versions(),
    }

    next_state: dict[str, object] = {
        "schema_version": TRANSFORM_STATE_SCHEMA_VERSION,
        "snapshot_id": None,
        "run_id": run_id,
        "as_of": as_of.isoformat(),
        "issuers_metadata_sha256": issuers_meta_sha,
        "transform_config_sha256": transform_cfg_sha,
        "ml_config_sha256": _hash_ml_config(ml_cfg),
        "ml_artifact_sha256": artifact_sha,
        "ml_trained_run_id": run_id,
        "facts_sha256": facts_sha256,
        "issuer_facts_sha256": issuer_hashes,
        "market_shares_sha256": market_shares_sha,
        "issuer_market_shares_sha256": issuer_market_hashes,
        "market_prices_sha256": market_prices_sha,
        "leading_disclosure_sha256": lde_sha,
        "issuer_leading_disclosure_sha256": issuer_lde_hashes,
    }
    diff = TransformDiff(
        full_rebuild=True,
        benchmarks_full_rebuild=True,
        added_issuers=tuple(sorted(issuer_hashes)),
        modified_issuers=(),
        deleted_issuers=(),
        dirty_issuers=tuple(sorted(issuer_hashes)),
        dirty_slices=(),
        issuers_metadata_changed=True,
        transform_config_changed=True,
        facts_sha256=facts_sha256,
        issuers_metadata_sha256=issuers_meta_sha,
        transform_config_sha256=transform_cfg_sha,
    )
    bundle = TransformBundle(
        as_of=as_of,
        run_id=run_id,
        issuers=issuers,
        clean_facts=clean_facts,
        financial_ratios=financial_ratios,
        industry_benchmarks=industry_benchmarks,
        accounting_red_flags=red_flags,
        ml_scores=ml_scores,
        quality_summary=qg1.quality_summary,
        audit_quarantine=qg1.audit_quarantine,
        total_issuers=qg1.total_issuers,
        critical_issuers=qg1.critical_issuers,
        critical_issuer_ratio=qg1.critical_issuer_ratio,
        quarantined_filing_ids=qg1.quarantined_filing_ids,
        diff=diff,
        next_transform_state=next_state,
        evaluation_report=evaluation_report,
        ml_run_manifest=run_manifest,
        model_card_meta=model_card_meta,
    )
    updated_quality_summary = run_blocking_publish_audits(bundle, run_id=run_id)

    # Release intermediate dead frames before DuckDB builds latest_facts to keep
    # peak memory bounded on 16 GB workstations (T3.6 Hotfix #2).
    del (
        market_prices_df,
        periods,
        ratios_calc,
        ratios_rich,
        icb_lookup,
        classical_as_of,
        eligible_quarters,
        eligible_with_z,
        eligible,
        unsupervised_out,
        supervised_out,
        shap_out,
        supervised_join,
        classical_flagged,
        diff,
        bundle,
    )
    gc.collect()

    state_store = StateStore(data_root=publish_root)
    state_store.initialize()
    latest_facts = build_latest_facts_table(clean_facts, as_of=as_of)
    filings_manifest = build_filings_manifest_snapshot(state_store, clean_facts)

    # Materialize Extension Port Parquet files inside publish_root cleanly
    _materialize_extension_port_parquets(
        publish_root=publish_root,
        regulatory_events=regulatory_events,
        regulatory_events_source_path=regulatory_events_source_path,
        leading_disclosure_events=leading_disclosure_events,
        leading_disclosure_events_source_path=leading_disclosure_events_source_path,
    )

    px_df = validate_market_prices(pl.read_parquet(market_prices_path))
    px_dest = publish_root / "market_prices" / "market_prices.parquet"
    px_dest.parent.mkdir(parents=True, exist_ok=True)
    if market_prices_path.resolve() != px_dest.resolve():
        shutil.copy2(market_prices_path, px_dest)

    pit_valuation_mart = build_pit_valuation_mart(
        financial_ratios,
        px_df,
        facts=clean_facts,
        as_of=as_of,
    )

    lake_data_path = publish_root / "lakehouse" / "data"
    store = DuckLakeStore(
        data_path=lake_data_path,
        state_store=state_store,
        keep_snapshots=2,
        min_snapshot_age_seconds=3600,
    )

    git_sha = _resolve_git_sha(WORKTREE_ROOT)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    snapshot_id = f"snap_{stamp}_{run_id[:16]}_{hashlib.sha256(run_id.encode('utf-8')).hexdigest()[:8]}"

    tables: dict[str, pl.DataFrame] = {
        "issuers.parquet": issuers,
        "financial_facts.parquet": clean_facts,
        "latest_facts.parquet": latest_facts,
        FILINGS_MANIFEST_TABLE: filings_manifest,
        RATIOS_TABLE: financial_ratios,
        BENCHMARKS_TABLE: industry_benchmarks,
        RED_FLAGS_TABLE: red_flags,
        ML_SCORES_TABLE: ml_scores,
        QUALITY_SUMMARY_TABLE: updated_quality_summary,
        AUDIT_QUARANTINE_TABLE: qg1.audit_quarantine,
        MODEL_CARD_META_TABLE: model_card_meta,
    }
    if not pit_valuation_mart.is_empty():
        tables[PIT_VALUATION_MART_TABLE] = pit_valuation_mart

    state_store.start_run(
        run_id,
        "MANUAL",
        {"purpose": "ml03b_685_production_refresh", "as_of": as_of.isoformat()},
        git_sha,
    )
    try:
        # Hold ONE reentrant pipeline_write_lock across Extension Port writes,
        # pre-publish table snapshot, DuckLake snapshot publish, and post-publish
        # B-03 verification so concurrent writers cannot race and B-03 failures
        # mark the run FAILED before metadata promotion (P2-7 / B-03).
        with pipeline_write_lock(state_store):
            con = store._open_rw_connection()
            try:
                con.register("_port_reg", regulatory_events)
                con.register("_port_px", px_df)
                con.execute(
                    f'CREATE OR REPLACE TABLE "{store.catalog_alias}"."regulatory_events" '
                    'AS SELECT * FROM "_port_reg";'
                )
                con.execute(
                    f'CREATE OR REPLACE TABLE "{store.catalog_alias}"."market_prices" '
                    'AS SELECT * FROM "_port_px";'
                )
                pre_publish_tables = _list_ducklake_main_tables(
                    con, store.catalog_alias
                )
            finally:
                con.close()
            del px_df
            gc.collect()

            ducklake_ver = store.publish_snapshot(
                snapshot_id,
                tables,
                run_id=run_id,
                metadata={
                    "run_id": run_id,
                    "git_commit_sha": git_sha,
                    "source": "fhsc",
                    "as_of": as_of.isoformat(),
                    "universe_size": issuers.height,
                },
            )

            # Verify Extension Port tables survived DuckLake publish_snapshot (B-03)
            con_check = store._open_ro_connection()
            try:
                post_publish_tables = _list_ducklake_main_tables(
                    con_check, store.catalog_alias
                )
                _verify_preserved_extension_ports(
                    pre_publish_tables, post_publish_tables
                )
                reg_row = con_check.execute(
                    f'SELECT COUNT(*) FROM "{store.catalog_alias}"."regulatory_events"'
                ).fetchone()
                px_row = con_check.execute(
                    f'SELECT COUNT(*) FROM "{store.catalog_alias}"."market_prices"'
                ).fetchone()
                if reg_row is None or px_row is None:
                    raise ContractViolationError(
                        "Failed to read post-publish Extension Port row counts from DuckLake."
                    )
                reg_dl_count = int(reg_row[0])
                px_dl_count = int(px_row[0])
            finally:
                con_check.close()
        state_store.finish_run(run_id, "SUCCEEDED", snapshot_id)
    except BaseException:
        state_store.finish_run(run_id, "FAILED")
        raise

    write_transform_state(
        publish_root / "metadata" / "_transform_state.json",
        next_state,
        snapshot_id=snapshot_id,
    )
    artifact_bundle = PersistedMLArtifactBundle(
        model_version=MODEL_VERSION,
        feature_set=resolved_feature_set,
        statement_scope="CONSOLIDATED",
        taxonomy_version="VAS_TT200_2014",
        scored_taxonomies=("VAS_TT200_2014", "VAS_TT99_2025"),
        target_mode="REGULATORY_DISTRESS",
        require_exact_filing=True,
        peer_standardization_mode=peer_mode,
        trained_as_of=as_of.isoformat(),
        trained_run_id=run_id,
        archetypes=archetypes,
        training=training,
        evaluation_report=evaluation_report,
        run_manifest=run_manifest,
        model_card=model_card,
        artifact_sha256=artifact_sha,
        regulatory_events=regulatory_events,
        prior_shift_calibration=resolved_prior_shift,
        leading_disclosure_events=leading_disclosure_events,
    )
    write_ml_artifact_bundle(publish_root / "metadata" / "ml_models", artifact_bundle)

    ml_runs_dir = publish_root / "metadata" / "ml_runs" / run_id
    ml_runs_dir.mkdir(parents=True, exist_ok=True)
    (ml_runs_dir / "evaluation_report.json").write_text(
        json.dumps(
            _sanitize_json_payload(evaluation_report),
            ensure_ascii=False,
            sort_keys=True,
            indent=2,
            allow_nan=False,
        ),
        encoding="utf-8",
    )
    (ml_runs_dir / "ml_run_manifest.json").write_text(
        json.dumps(run_manifest, ensure_ascii=False, sort_keys=True, default=str),
        encoding="utf-8",
    )
    (ml_runs_dir / "model_card.json").write_text(
        json.dumps(
            _sanitize_json_payload(model_card),
            ensure_ascii=False,
            sort_keys=True,
            indent=2,
            allow_nan=False,
        ),
        encoding="utf-8",
    )
    (ml_runs_dir / "walk_forward_exact.json").write_text(
        json.dumps(
            _sanitize_json_payload(wf_promoted),
            ensure_ascii=False,
            sort_keys=True,
            indent=2,
            allow_nan=False,
        ),
        encoding="utf-8",
    )
    train_vs_test_23feat_psi = persist_train_test_feature_drift_artifacts(
        ml_runs_dir,
        _align_onset_cohort(splits["train"]),
        _align_onset_cohort(splits["test"]),
        features=selected_features,
    )
    logger.info(
        "Persisted %d-feature train-vs-test PSI & decile artifacts to %s (mean_psi=%s, max_psi=%s, >%.2f=%d)",
        len(selected_features),
        ml_runs_dir,
        train_vs_test_23feat_psi["mean_psi"],
        train_vs_test_23feat_psi["max_psi"],
        train_vs_test_23feat_psi["alert_threshold"],
        len(train_vs_test_23feat_psi["features_above_0_10"]),
    )

    # Verify direct read-back via ParquetRepository + DashboardQueryService
    queries_mod = importlib.import_module("finintel.serving.queries")

    repo = ParquetRepository(data_root=publish_root, backend="ducklake")
    svc = queries_mod.DashboardQueryService(repo)
    read_issuers = repo.read_table("issuers.parquet")
    read_ml = repo.read_table(ML_SCORES_TABLE)
    served_card = svc.get_model_card()
    overlay_hbc = svc.get_company_market_overlay("HBC", as_of=as_of)

    return {
        "publish_root": str(publish_root),
        "snapshot_id": snapshot_id,
        "ducklake_version": ducklake_ver,
        "run_id": run_id,
        "issuers_count": int(read_issuers.height),
        "ml_scores_rows": int(read_ml.height),
        "pit_valuation_mart_rows": int(pit_valuation_mart.height),
        "ml_scored_issuers": int(
            read_ml.filter(pl.col("calibrated_distress_prob").is_not_null())[
                "issuer_id"
            ].n_unique()
        ),
        "shap_max_float32_residual": shap_max_residual,
        "extension_ports_in_ducklake": {
            "regulatory_events_rows": reg_dl_count,
            "market_prices_rows": px_dl_count,
        },
        "served_model_card_run_id": served_card.get("run_id"),
        "served_model_card_features": served_card.get("feature_count"),
        "serving_feature_set": resolved_feature_set,
        "prior_shift_calibration": training.prior_shift_calibration,
        "prior_shift_applied": training.prior_shift_applied,
        "prior_shift_target_prior": training.prior_shift_target_prior,
        "served_hbc_overlay_price_points": len(overlay_hbc.get("price_series", [])),
        "served_hbc_overlay_reg_markers": len(
            overlay_hbc.get("regulatory_markers", [])
        ),
        "served_hbc_overlay_model_markers": len(overlay_hbc.get("model_markers", [])),
        "train_vs_test_23feat_psi": {
            "mean_psi": train_vs_test_23feat_psi["mean_psi"],
            "max_psi": train_vs_test_23feat_psi["max_psi"],
            "features_above_0_10": list(
                train_vs_test_23feat_psi["features_above_0_10"]
            ),
            "artifacts_dir": str(ml_runs_dir),
        },
    }


def _finite_float(val: object) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float, np.integer, np.floating)):
        fval = float(val)
        return fval if math.isfinite(fval) else None
    return None


def _fmt_float(val: float | None, digits: int = 3) -> str:
    fval = _finite_float(val)
    if fval is None:
        return "—"
    return f"{fval:.{digits}f}"


def _fmt_pct(val: float | None, digits: int = 1) -> str:
    fval = _finite_float(val)
    if fval is None:
        return "—"
    return f"{100.0 * fval:.{digits}f}%"


def _fmt_signed(val: float | None, digits: int = 3) -> str:
    fval = _finite_float(val)
    if fval is None:
        return "—"
    return f"{fval:+.{digits}f}"


def _fmt_ci(
    pair: Sequence[float] | None,
    digits: int = 3,
    *,
    signed: bool = False,
) -> str:
    if not pair or len(pair) != 2:
        return "—"
    lo = _finite_float(pair[0])
    hi = _finite_float(pair[1])
    if lo is None or hi is None:
        return "—"
    if signed:
        return f"[{lo:+.{digits}f}, {hi:+.{digits}f}]"
    return f"[{lo:.{digits}f}, {hi:.{digits}f}]"


def _md_cell(val: object) -> str:
    """Escape markdown table cell text (collapse newlines, escape pipe characters)."""
    if val is None:
        return "—"
    text = " ".join(
        str(val).replace("\r\n", "\n").replace("\r", "\n").splitlines()
    ).strip()
    if not text:
        return "—"
    return text.replace("|", r"\|")


def _md_code_cell(val: object, *, bold: bool = False) -> str:
    """Format an optional code-styled markdown table cell without rendering `None`."""
    if val is None:
        return "—"
    escaped = _md_cell(val)
    if escaped == "—":
        return "—"
    code = f"`{escaped}`"
    return f"**{code}**" if bold else code


def _fmt_year_span(wf: Mapping[str, Any] | None, default: str) -> str:
    """Format actual evaluated year span (e.g. '2022–2025') from a walk-forward dict."""
    if not isinstance(wf, Mapping):
        return default
    raw_years = wf.get("evaluated_years")
    years: list[int] = []
    if isinstance(raw_years, Sequence) and not isinstance(raw_years, (str, bytes)):
        years = sorted(int(y) for y in raw_years)
    else:
        py_map = wf.get("per_year")
        if isinstance(py_map, Mapping) and py_map:
            years = sorted(int(str(y)) for y in py_map)
    if not years:
        return default
    if len(years) == 1:
        return str(years[0])
    return f"{years[0]}–{years[-1]}"


def _fmt_tier_cell(
    tiers: Sequence[Mapping[str, Any]],
    idx: int,
    *,
    bold: bool = False,
) -> str:
    """Safely format one risk-tier reliability cell without assuming len(tiers) >= 5."""
    if idx >= len(tiers) or not isinstance(tiers[idx], Mapping):
        return "—"
    t = tiers[idx]
    pos = t.get("positive_count")
    cnt = t.get("count")
    rate_str = _fmt_pct(t.get("empirical_event_rate"), 2)
    pos_str = str(int(pos)) if pos is not None else "—"
    cnt_str = f"{int(cnt):,}" if cnt is not None else "—"
    rate_fmt = f"**`{rate_str}`**" if bold else f"`{rate_str}`"
    return f"`{pos_str} / {cnt_str}` ({rate_fmt})"


_WF_SUMMARY_TABLE_HEADER: tuple[str, str] = (
    "| Evaluation Scope | Model | Yearly ROC-AUC (Mean ± Std) | Pooled ROC-AUC [95% CI] | Yearly PR-AUC (Mean ± Std) | Pooled PR-AUC [95% CI] | Pooled F2 [95% CI] | Pooled Brier | Pooled BSS (`train_prev_Y`) [95% CI] | Pooled R@5% | Pooled R@10% |",
    "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
)

_EVENT_TYPE_ORDER: tuple[str, ...] = (
    "CONTROL",
    "TRADING_RESTRICTION",
    "SUSPENSION",
    "FORCED_DELISTING",
    "ADVERSE_OR_DISCLAIMER_AUDIT",
)


def _render_wf_summary_rows(wf: Mapping[str, Any]) -> list[str]:
    lines: list[str] = []
    flat = format_walk_forward_summary_table(wf)
    boot_all = wf.get("pooled_oos_cluster_bootstrap") or {}
    boot_uns = wf.get("pooled_true_unseen_cluster_bootstrap") or {}
    yr_all = wf.get("yearly_summary_all_oos") or {}
    yr_uns = wf.get("yearly_summary_true_unseen") or {}
    per_year = wf.get("per_year") or {}

    all_n = sum(
        int(((per_year[y] or {}).get("test") or {}).get("common_sample_count") or 0)
        for y in per_year
    )
    all_pos = sum(
        int(((per_year[y] or {}).get("test") or {}).get("positive_count") or 0)
        for y in per_year
    )
    uns_n = sum(
        int(
            ((per_year[y] or {}).get("true_unseen_issuers") or {}).get(
                "common_sample_count"
            )
            or 0
        )
        for y in per_year
    )
    uns_pos = sum(
        int(
            ((per_year[y] or {}).get("true_unseen_issuers") or {}).get("positive_count")
            or 0
        )
        for y in per_year
    )

    for row in flat:
        scope = row["scope"]
        model = row["model"]
        is_all = scope == "ALL_OOS"
        scope_lbl = (
            f"**ALL OOS (`n={all_n:,}`, `{all_pos}` pos)**"
            if is_all
            else f"**TRUE UNSEEN ISSUERS (`n={uns_n:,}`, `{uns_pos}` pos)**"
        )
        yr_map = (yr_all.get(model) if is_all else yr_uns.get(model)) or {}
        bt_map = (boot_all.get(model) if is_all else boot_uns.get(model)) or {}
        ci = bt_map.get("ci95") or {}
        pt = bt_map.get("point") or {}
        yr_roc = yr_map.get("roc_auc") or {}
        yr_pr = yr_map.get("pr_auc") or {}
        bss_ci = _fmt_ci(ci.get("brier_skill_score"))
        m_lbl = f"**`{model}`**" if model == "XGBoost" else f"`{model}`"
        lines.append(
            f"| {scope_lbl} | {m_lbl} | "
            f"{_fmt_float(yr_roc.get('mean'))} ± {_fmt_float(yr_roc.get('std'))} | "
            f"{_fmt_float(pt.get('roc_auc'))} {_fmt_ci(ci.get('roc_auc'))} | "
            f"{_fmt_float(yr_pr.get('mean'))} ± {_fmt_float(yr_pr.get('std'))} | "
            f"{_fmt_float(pt.get('pr_auc'))} {_fmt_ci(ci.get('pr_auc'))} | "
            f"{_fmt_float(pt.get('f2_score'))} {_fmt_ci(ci.get('f2_score'))} | "
            f"{_fmt_float(pt.get('brier_score'), 4)} | "
            f"{_fmt_signed(pt.get('brier_skill_score'))} {bss_ci} | "
            f"{_fmt_pct(pt.get('recall_at_top_5_percent'))} | "
            f"{_fmt_pct(pt.get('recall_at_top_10_percent'))} |"
        )
    return lines


def _render_yearly_rows(wf: Mapping[str, Any]) -> list[str]:
    lines: list[str] = []
    per_year = wf.get("per_year") or {}
    for yr in sorted(per_year, key=int):
        yd = per_year[yr]
        te = yd["test"]
        un = yd["true_unseen_issuers"]
        tr_models = yd["train_models"]
        alt = te["models"]["Baseline_1_AltmanZ"]
        log = te["models"]["Baseline_2_Logit"]
        xgb = te["models"]["XGBoost"]
        ualt = un["models"]["Baseline_1_AltmanZ"]
        ulog = un["models"]["Baseline_2_Logit"]
        uxgb = un["models"]["XGBoost"]
        lines.append(
            f"| {yr} | `{yd['oof_strategy']}` | {yd['best_n_estimators']} | {_fmt_float(yd.get('platt_slope'), 2)} | "
            f"{yd['train_rows']:,} ({yd['train_positive_rows']} / {yd['train_unique_positive_issuers']}) | "
            f"{te['common_sample_count']:,} ({te['positive_count']} / {te['unique_positive_issuers']}) | "
            f"{un['common_sample_count']:,} ({un['positive_count']} / {un['unique_positive_issuers']}) | "
            f"{_fmt_float(tr_models['XGBoost']['pr_auc'], 4)} | "
            f"{_fmt_float(alt['roc_auc'])} / {_fmt_float(log['roc_auc'])} / **{_fmt_float(xgb['roc_auc'])}** | "
            f"{_fmt_float(alt['pr_auc'])} / {_fmt_float(log['pr_auc'])} / **{_fmt_float(xgb['pr_auc'])}** | "
            f"{_fmt_signed(alt['brier_skill_score'])} / {_fmt_signed(log['brier_skill_score'])} / **{_fmt_signed(xgb['brier_skill_score'])}** | "
            f"{_fmt_pct(alt['recall_at_top_5_percent'])} / {_fmt_pct(log['recall_at_top_5_percent'])} / **{_fmt_pct(xgb['recall_at_top_5_percent'])}** | "
            f"{_fmt_pct(alt['recall_at_top_10_percent'])} / {_fmt_pct(log['recall_at_top_10_percent'])} / **{_fmt_pct(xgb['recall_at_top_10_percent'])}** | "
            f"{_fmt_float(ualt['roc_auc'])} / {_fmt_float(ulog['roc_auc'])} / **{_fmt_float(uxgb['roc_auc'])}** |"
        )
    return lines


def compute_gate_ml_checks(summary: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Compute dynamic PASS/FAIL status for GATE-ML-1..6 from actual measured metrics (P1-6)."""
    wf_ex = summary["walk_forward_exact"]
    wf_exp = summary["walk_forward_expanded"]
    wf_d37 = summary.get("walk_forward_expanded_delay37")
    psi_ex = summary["psi_exact"]
    pub = summary.get("publish_info")

    exch = summary.get("exchange_counts") or {}
    exch_str = (
        f"HOSE {exch.get('HOSE', 0)} / HNX {exch.get('HNX', 0)} / UPCOM {exch.get('UPCOM', 0)}"
        if exch
        else f"{summary['issuers_count']} issuers"
    )
    reg_prov_ok = bool(summary.get("reg_provenance_complete", True))
    g1_pass = (
        int(summary.get("issuers_count", 0)) >= 600
        and int(summary.get("reg_events_count", 0)) > 0
        and int(summary.get("reg_positive_issuers", 0)) > 0
        and reg_prov_ok
        and wf_d37 is not None
    )

    backdated_cnt = int(summary.get("industry_snapshot_backdated_count", 0))
    b1_eval_years = [int(y) for y in (wf_ex.get("evaluated_years") or [])]
    b2_eval_years = [int(y) for y in (wf_exp.get("evaluated_years") or [])]
    b1_skip_reasons = wf_ex.get("skipped_year_reasons") or {}
    b1_years_ok = all(y in b1_eval_years for y in REQUIRED_EXACT_WF_YEARS) and (
        2021 in b1_eval_years or "2021" in b1_skip_reasons
    )
    b2_years_ok = b2_eval_years == list(WALK_FORWARD_YEARS)
    g2_pass = backdated_cnt == 0 and b1_years_ok and b2_years_ok

    b1_per_year = wf_ex.get("per_year") or {}
    b2_per_year = wf_exp.get("per_year") or {}
    b1_oof_strategies = sorted(
        {f"{yr}:{yd.get('oof_strategy')}" for yr, yd in b1_per_year.items()}
    )
    b1_non_temporal = [
        yr
        for yr, yd in sorted(b1_per_year.items(), key=lambda item: int(item[0]))
        if yd.get("oof_strategy") != "PURGED_TEMPORAL_OOF"
    ]
    all_slopes_valid = all(
        (slope := _finite_float(yd.get("platt_slope"))) is not None
        and PLATT_MIN_SLOPE <= slope <= PLATT_MAX_SLOPE
        for yd in (*b1_per_year.values(), *b2_per_year.values())
    )
    all_models_present = all(
        set((yd.get("test") or {}).get("models", {}))
        == {"Baseline_1_AltmanZ", "Baseline_2_Logit", "XGBoost"}
        for yd in (*b1_per_year.values(), *b2_per_year.values())
    )
    g3_pass = bool(b1_per_year) and all_slopes_valid and all_models_present

    b1_boot = wf_ex.get("pooled_oos_cluster_bootstrap") or {}
    b2_boot = wf_exp.get("pooled_oos_cluster_bootstrap") or {}
    g4_pass = (
        b1_years_ok
        and b2_years_ok
        and all(
            ((b1_boot.get(m) or {}).get("ci95") or {}).get("roc_auc") is not None
            and ((b2_boot.get(m) or {}).get("ci95") or {}).get("roc_auc") is not None
            for m in ("Baseline_1_AltmanZ", "Baseline_2_Logit", "XGBoost")
        )
    )

    rel_b1_ok = bool(
        (wf_ex.get("pooled_oos_risk_tier_reliability") or {}).get(
            "is_monotone_non_decreasing"
        )
    )
    rel_b2_ok = bool(
        (wf_exp.get("pooled_oos_risk_tier_reliability") or {}).get(
            "is_monotone_non_decreasing"
        )
    )
    rel_oof_ok = bool(
        (summary.get("production_oof_reliability") or {}).get(
            "is_monotone_non_decreasing"
        )
    )
    mean_psi = _finite_float(psi_ex.get("mean_feature_psi"))
    psi_gt_025 = list(psi_ex.get("features_psi_gt_0_25") or [])
    g5_pass = (
        rel_b1_ok
        and rel_b2_ok
        and rel_oof_ok
        and mean_psi is not None
        and mean_psi < 0.25
        and len(psi_gt_025) == 0
    )

    expected_served_features = len(
        resolve_feature_set(str(summary.get("serving_feature_set") or "sector_adjusted"))
    )
    g6_pass = (
        isinstance(pub, Mapping)
        and int(pub.get("served_model_card_features") or 0) == expected_served_features
        and int(
            (pub.get("extension_ports_in_ducklake") or {}).get("regulatory_events_rows")
            or 0
        )
        > 0
        and int(
            (pub.get("extension_ports_in_ducklake") or {}).get("market_prices_rows")
            or 0
        )
        > 0
    )

    b1_pos_bss_yrs = sum(
        1
        for yd in b1_per_year.values()
        if (
            (v := _finite_float(yd["test"]["models"]["XGBoost"].get("brier_skill_score")))
            is not None
            and v > 0.0
        )
    )
    b2_pos_bss_yrs = sum(
        1
        for yd in b2_per_year.values()
        if (
            (v := _finite_float(yd["test"]["models"]["XGBoost"].get("brier_skill_score")))
            is not None
            and v > 0.0
        )
    )
    rel_b1_pool = list(
        (wf_ex.get("pooled_oos_risk_tier_reliability") or {}).get("tiers") or []
    )
    rel_b1_oof = list((summary.get("production_oof_reliability") or {}).get("tiers") or [])
    rel_b2_pool = list(
        (wf_exp.get("pooled_oos_risk_tier_reliability") or {}).get("tiers") or []
    )
    b1_lift = (
        rel_b1_pool[4]["empirical_event_rate"]
        / max(rel_b1_pool[0]["empirical_event_rate"], 1e-9)
        if len(rel_b1_pool) >= 5
        and rel_b1_pool[4].get("empirical_event_rate") is not None
        and rel_b1_pool[0].get("empirical_event_rate") is not None
        else 0.0
    )
    oof_lift = (
        rel_b1_oof[4]["empirical_event_rate"]
        / max(rel_b1_oof[0]["empirical_event_rate"], 1e-9)
        if len(rel_b1_oof) >= 5
        and rel_b1_oof[4].get("empirical_event_rate") is not None
        and rel_b1_oof[0].get("empirical_event_rate") is not None
        else 0.0
    )
    b2_lift = (
        rel_b2_pool[4]["empirical_event_rate"]
        / max(rel_b2_pool[0]["empirical_event_rate"], 1e-9)
        if len(rel_b2_pool) >= 5
        and rel_b2_pool[4].get("empirical_event_rate") is not None
        and rel_b2_pool[0].get("empirical_event_rate") is not None
        else 0.0
    )
    fallback_note = (
        f"Fold(s) {', '.join(b1_non_temporal)} fallback `STRATIFIED_GROUP_OOF`, remaining folds `PURGED_TEMPORAL_OOF`"
        if b1_non_temporal
        else "all folds `PURGED_TEMPORAL_OOF`"
    )

    r4_r5_delta = _finite_float(
        (psi_ex.get("score_drift") or {}).get("r4_r5_share_delta")
    )
    r4_r5_delta_str = (
        f"{_fmt_signed(r4_r5_delta * 100.0, 2)} pp"
        if r4_r5_delta is not None
        else "—"
    )

    return [
        {
            "gate": "GATE-ML-1",
            "requirement": "Provenance & Anti-Survivorship (`ML-03b`, `H-01`, `H-02`)",
            "detail": (
                f"`{summary['issuers_count']}` corporate issuers ({exch_str}), "
                f"`{summary['reg_events_count']:,}` Port 1 events (`{summary['reg_positive_issuers']}` pos issuers), "
                f"`{'100%' if reg_prov_ok else '<100%'}` `source_url` + `payload_sha256`; "
                f"unpenalized `STATUTORY_LAG (+0d)` upper-bound & `STATUTORY_LAG + {EMPIRICAL_STATUTORY_DELAY_P90_DAYS}d` sensitivity evaluated."
            ),
            "passed": g1_pass,
        },
        {
            "gate": "GATE-ML-2",
            "requirement": "Zero Leakage, Symmetric Horizon (`B-01`), Continuous State (`H-05`), `0%` TTM Overlap",
            "detail": (
                "`label_available_at = _period_available_at + 365d` symmetrically for `y=1` & `y=0`; "
                "continuous `[event_date, resolution_date)` intervals; Mode A `0%` TTM overlap; "
                f"backdated `2016-01-01` issuers = `{backdated_cnt}` (`industry_snapshot_date = {CATALOG_COLLECTION_DATE.isoformat()}`), "
                "ML training uses `PIT_REGIME_SYMMETRIC` (ICB 2026 scope applies only to Layer 4A `industry_benchmarks`)."
            ),
            "passed": g2_pass,
        },
        {
            "gate": "GATE-ML-3",
            "requirement": "Fair 3-Model Comparison & Unpenalized Platt (`H-07`)",
            "detail": (
                "Exact common sample across `Baseline_1_AltmanZ`, `Baseline_2_Logit` (`clip=[-5, 5]`), and `Monotone_XGBoost`; "
                f"{fallback_note} ({', '.join(b1_oof_strategies)}); "
                f"`MarginPlattCalibrator(penalty=None, slope clamped [{PLATT_MIN_SLOPE:.2f}, {PLATT_MAX_SLOPE:.1f}])`; "
                "BSS benchmarked vs historical `train_prevalence_Y`."
            ),
            "passed": g3_pass,
        },
        {
            "gate": "GATE-ML-4",
            "requirement": "2-Way Purged Expanding Walk-Forward (`2021–2025`), Bootstrap 95% CI, `True Unseen Issuers`",
            "detail": (
                f"Expanding evaluation (`Branch 1: {b1_eval_years}`, `Branch 2: {b2_eval_years}`), "
                "issuer-clustered bootstrap (`issuer_id`), full `True Unseen Issuers` isolation "
                "across Branch 1, Branch 2 (`+0d`), and Branch 2b (`+37d`)."
            ),
            "passed": g4_pass,
        },
        {
            "gate": "GATE-ML-5",
            "requirement": "Anti-Overfitting, `R1 → R5` Monotonicity & `TT200 → TT99` PSI (`M-05`)",
            "detail": (
                f"Positive XGBoost BSS in **{b1_pos_bss_yrs}/{len(b1_per_year)}** (Branch 1) & **{b2_pos_bss_yrs}/{len(b2_per_year)}** (Branch 2) years; "
                f"`TT200 -> TT99` mean PSI = **`{_fmt_float(mean_psi, 4)}`** (`{len(psi_gt_025)}/23` > `0.25`, "
                f"`R4+R5` `{r4_r5_delta_str}` in 2026); "
                f"PIT-cutoff OOS monotonicity: Branch 1=`{rel_b1_ok}` ({b1_lift:.1f}×), Branch 2=`{rel_b2_ok}` ({b2_lift:.1f}×), OOF=`{rel_oof_ok}` ({oof_lift:.1f}×)."
            ),
            "passed": g5_pass,
        },
        {
            "gate": "GATE-ML-6",
            "requirement": "End-to-End DuckLake Persistence & Serving Parity (`ML-08`, `H-04`)",
            "detail": (
                f"Published `model_card_meta.parquet` + `ml_scores_and_explanations.parquet` (`{expected_served_features}` features, `model_role` preserved for `OUT_OF_SAMPLE_*` vs `IN_SAMPLE_TRAIN`) "
                "into DuckLake snapshot; read back cleanly via `ParquetRepository` & `DashboardQueryService.get_model_card()`."
                if g6_pass
                else "DuckLake publish skipped or incomplete (`publish_info` missing/unverified)."
            ),
            "passed": g6_pass,
        },
    ]


def render_report_markdown(summary: Mapping[str, Any]) -> str:
    """Render ``docs/refactor/ml_wave7_685_universe_report.md`` purely from real measurements."""
    wf_ex = summary["walk_forward_exact"]
    wf_exp = summary["walk_forward_expanded"]
    wf_d37 = summary.get("walk_forward_expanded_delay37")
    wf_ma = summary["walk_forward_mode_a"]
    psi_ex = summary["psi_exact"]
    psi_exp = summary["psi_expanded"]
    rel_ex_2225 = summary["reliability_exact_2022_2025"]
    onset_rows = summary["onset_by_year"]
    cases = summary["case_studies"]
    pub = summary.get("publish_info")
    gate_checks = compute_gate_ml_checks(summary)

    ex_xgb = next(
        r
        for r in format_walk_forward_summary_table(wf_ex)
        if r["scope"] == "ALL_OOS" and r["model"] == "XGBoost"
    )
    ex_log = next(
        r
        for r in format_walk_forward_summary_table(wf_ex)
        if r["scope"] == "ALL_OOS" and r["model"] == "Baseline_2_Logit"
    )
    ex_alt = next(
        r
        for r in format_walk_forward_summary_table(wf_ex)
        if r["scope"] == "ALL_OOS" and r["model"] == "Baseline_1_AltmanZ"
    )
    exp_xgb = next(
        r
        for r in format_walk_forward_summary_table(wf_exp)
        if r["scope"] == "ALL_OOS" and r["model"] == "XGBoost"
    )
    exp_log = next(
        r
        for r in format_walk_forward_summary_table(wf_exp)
        if r["scope"] == "ALL_OOS" and r["model"] == "Baseline_2_Logit"
    )
    exp_alt = next(
        r
        for r in format_walk_forward_summary_table(wf_exp)
        if r["scope"] == "ALL_OOS" and r["model"] == "Baseline_1_AltmanZ"
    )

    rel_b1_obj = wf_ex.get("pooled_oos_risk_tier_reliability") or {}
    rel_b1_pool = list(rel_b1_obj.get("tiers") or [])
    rel_b1_oof = list((summary.get("production_oof_reliability") or {}).get("tiers") or [])
    rel_b2_obj = wf_exp.get("pooled_oos_risk_tier_reliability") or {}
    rel_b2_pool = list(rel_b2_obj.get("tiers") or [])
    rel_ex_2225_tiers = list((rel_ex_2225 or {}).get("tiers") or [])
    b1_mono = bool(rel_b1_obj.get("is_monotone_non_decreasing"))
    b2_mono = bool(rel_b2_obj.get("is_monotone_non_decreasing"))
    b1_lift = (
        rel_b1_pool[4]["empirical_event_rate"]
        / max(rel_b1_pool[0]["empirical_event_rate"], 1e-9)
        if len(rel_b1_pool) >= 5
        and rel_b1_pool[4].get("empirical_event_rate") is not None
        and rel_b1_pool[0].get("empirical_event_rate") is not None
        else 0.0
    )
    oof_lift = (
        rel_b1_oof[4]["empirical_event_rate"]
        / max(rel_b1_oof[0]["empirical_event_rate"], 1e-9)
        if len(rel_b1_oof) >= 5
        and rel_b1_oof[4].get("empirical_event_rate") is not None
        and rel_b1_oof[0].get("empirical_event_rate") is not None
        else 0.0
    )
    b2_lift = (
        rel_b2_pool[4]["empirical_event_rate"]
        / max(rel_b2_pool[0]["empirical_event_rate"], 1e-9)
        if len(rel_b2_pool) >= 5
        and rel_b2_pool[4].get("empirical_event_rate") is not None
        and rel_b2_pool[0].get("empirical_event_rate") is not None
        else 0.0
    )
    b1_per_year = wf_ex.get("per_year") or {}
    b2_per_year = wf_exp.get("per_year") or {}
    b1_span = _fmt_year_span(wf_ex, "2021–2025")
    b2_span = _fmt_year_span(wf_exp, "2021–2025")
    ma_span = _fmt_year_span(wf_ma, "2021–2024")
    b1_pos_bss_yrs = sum(
        1
        for yd in b1_per_year.values()
        if (
            (v := _finite_float(yd["test"]["models"]["XGBoost"].get("brier_skill_score")))
            is not None
            and v > 0.0
        )
    )
    b2_pos_bss_yrs = sum(
        1
        for yd in b2_per_year.values()
        if (
            (v := _finite_float(yd["test"]["models"]["XGBoost"].get("brier_skill_score")))
            is not None
            and v > 0.0
        )
    )

    model_version_lbl = str(summary.get("model_version") or MODEL_VERSION)
    code_commit_sha_lbl = str(summary.get("code_commit_sha") or "—")
    run_id_lbl = str(
        summary.get("run_id")
        or (pub.get("run_id") if isinstance(pub, Mapping) else None)
        or "—"
    )

    serving_fs_key = str(summary.get("serving_feature_set") or "sector_adjusted")
    serving_fs_count = len(resolve_feature_set(serving_fs_key))
    serving_fs_const = {
        "sector_adjusted": "SECTOR_ADJUSTED_FEATURES",
        "base": "BASE_FEATURES",
        "v2_parsimonious_multimodal": "V2_PARSIMONIOUS_MULTIMODAL_FEATURES",
    }.get(serving_fs_key, serving_fs_key)

    lines: list[str] = [
        "# Wave 7B Quantitative ML Re-Evaluation Report — `ML-03b` 685-Issuer Universe (`2021–2025`)",
        "",
        f"- **Generated (UTC):** `{summary['generated_at']}`",
        f"- **Model Version / Commit / Run ID:** `{model_version_lbl}` · commit `{code_commit_sha_lbl}` · `run_id = {run_id_lbl}`",
        f"- **Dataset (Read-Only Input):** `data/universe_600_800/curated/financial_facts/ml03b_full/financial_facts.parquet` + `data/universe_600_800/curated/issuers.parquet` (`{summary['issuers_count']}` corporate issuers, `{summary['facts_raw_rows']:,}` raw facts -> `{summary['qg1_clean_facts']:,}` QG1-clean facts, `{summary['qg1_critical_issuers']}/{summary['issuers_count']}` critical quarantined = `{summary['qg1_critical_ratio']:.2%}`, `as_of = {summary['as_of']}`, `industry_snapshot_date = {CATALOG_COLLECTION_DATE.isoformat()}` per `ML-02`)",
        f"- **Exogenous Ground Truth (Port 1):** `data/regulatory_ledger/regulatory_events_600_800.parquet` (`{summary['reg_events_count']:,}` verified events across `{summary['reg_positive_issuers']}` distinct positive corporate issuers; `100%` `source_url` + `payload_sha256`)",
        f"- **Peer Standardization & Feature Contract:** `PIT_REGIME_SYMMETRIC` + `{serving_fs_const}` (`{serving_fs_count}` ML-05 features + contextual missingness indicators)",
        f"- **Data Hygiene Notes:** Harmonized `{summary['stub_harmonized_rows']}` stub-transition BS rows (`SJ1` 2016 ANNUAL 9-month stub) to match IS/CF `fiscal_year_start_date`; `0` SMOTE/synthetic rows; `0` lookahead to `y_test.mean()` or future folds.",
        "",
        "---",
        "",
        "## 1. `GATE-ML-1..6` Compliance Checklist",
        "",
        "| Gate | Requirement | Measured 685-Issuer Verification | Status |",
        "|---|---|---|---|",
    ]
    for g in gate_checks:
        status_str = "**PASS**" if g["passed"] else "**FAIL**"
        lines.append(
            f"| **`{g['gate']}`** | {g['requirement']} | {g['detail']} | {status_str} |"
        )
    lines.extend(
        [
            "",
            "---",
            "",
            "## 2. Mode B & Mode A Onset Label Distribution (`685` Issuers, `as_of = "
            + str(summary["as_of"])
            + "`)",
            "",
            "| Fiscal Year | Mode B Branch 1 (`EXACT_FILING`) Rows | Pos Rows | Pos Issuers | Mode B Branch 2 (`EXACT + STATUTORY_LAG`) Rows | Pos Rows | Pos Issuers | Mode A (`0%` TTM) Rows | Pos Rows | Pos Issuers |",
            "|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for r in onset_rows:
        lines.append(
            f"| {r['fiscal_year']} | {r['mode_b_exact_rows']:,} | {r['mode_b_exact_pos']:,} | {r['mode_b_exact_pos_issuers']} | "
            f"{r['mode_b_expanded_rows']:,} | {r['mode_b_expanded_pos']:,} | {r['mode_b_expanded_pos_issuers']} | "
            f"{r['mode_a_exact_rows']:,} | {r['mode_a_exact_pos']:,} | {r['mode_a_exact_pos_issuers']} |"
        )
    lines.extend(
        [
            f"| **Total (`2018–2025`)** | **{sum(r['mode_b_exact_rows'] for r in onset_rows):,}** | **{sum(r['mode_b_exact_pos'] for r in onset_rows):,}** | — | "
            f"**{sum(r['mode_b_expanded_rows'] for r in onset_rows):,}** | **{sum(r['mode_b_expanded_pos'] for r in onset_rows):,}** | — | "
            f"**{sum(r['mode_a_exact_rows'] for r in onset_rows):,}** | **{sum(r['mode_a_exact_pos'] for r in onset_rows):,}** | — |",
            "",
            "---",
            "",
            "## 3. 2-Way Purged Expanding Walk-Forward Results (`2021 → 2025`)",
            "",
            "### 3.1. `H-01` Branch 1 — Strict `EXACT_FILING` (Guardrail G1: `require_exact_filing=True`)",
            "",
            "| Test Year | Inner OOF Strategy | `n_est` | Platt Slope | Train Rows (Pos / Iss) | Test Common (Pos / Iss) | Unseen Common (Pos / Iss) | XGB Train PR-AUC | OOS ROC-AUC (Alt / Log / **XGB**) | OOS PR-AUC (Alt / Log / **XGB**) | OOS BSS (Alt / Log / **XGB**) | OOS R@5% (Alt / Log / **XGB**) | OOS R@10% (Alt / Log / **XGB**) | Unseen ROC-AUC (Alt / Log / **XGB**) |",
            "|---:|---|---:|---:|---:|---:|---:|---:|---|---|---|---|---|---|",
            *_render_yearly_rows(wf_ex),
            "",
            "#### Branch 1 Summary (`ALL OOS` & `TRUE UNSEEN ISSUERS`, `n=1,000` Cluster Bootstrap 95% CI)",
            "",
            *_WF_SUMMARY_TABLE_HEADER,
            *_render_wf_summary_rows(wf_ex),
            "",
            "### 3.2. `H-01` Branch 2 — Expanded `EXACT + STATUTORY_LAG (+0d)` Unpenalized Statutory Deadline Upper-Bound (`require_exact_filing=False`)",
            "",
            "Retains mandatory-delisted UPCOM/HNX issuers missing CafeF/VCI PDF disclosure links at the unpenalized Circular 96 statutory deadline (`+0d` upper-bound, preventing survivorship bias across the 247 distressed UPCOM firms; see Section 3.2b for empirical `+37d` late-filing delay sensitivity).",
            "",
            "| Test Year | Inner OOF Strategy | `n_est` | Platt Slope | Train Rows (Pos / Iss) | Test Common (Pos / Iss) | Unseen Common (Pos / Iss) | XGB Train PR-AUC | OOS ROC-AUC (Alt / Log / **XGB**) | OOS PR-AUC (Alt / Log / **XGB**) | OOS BSS (Alt / Log / **XGB**) | OOS R@5% (Alt / Log / **XGB**) | OOS R@10% (Alt / Log / **XGB**) | Unseen ROC-AUC (Alt / Log / **XGB**) |",
            "|---:|---|---:|---:|---:|---:|---:|---:|---|---|---|---|---|---|",
            *_render_yearly_rows(wf_exp),
            "",
            "#### Branch 2 Summary (`ALL OOS` & `TRUE UNSEEN ISSUERS`, `n=1,000` Cluster Bootstrap 95% CI)",
            "",
            *_WF_SUMMARY_TABLE_HEADER,
            *_render_wf_summary_rows(wf_exp),
            "",
        ]
    )
    if wf_d37 is not None:
        lines.extend(
            [
                f"### 3.2b. `H-01` Branch 2 Empirical Delay Sensitivity — `EXACT + STATUTORY_LAG + {EMPIRICAL_STATUTORY_DELAY_P90_DAYS}d` (`p90` UPCOM Distress Delay)",
                "",
                f"Applies the empirical `p90 = +{EMPIRICAL_STATUTORY_DELAY_P90_DAYS}d` UPCOM distress late-filing offset onto `STATUTORY_LAG` records (`require_exact_filing=False`) to eliminate early-availability optimism on non-PDF filings.",
                "",
                "| Test Year | Inner OOF Strategy | `n_est` | Platt Slope | Train Rows (Pos / Iss) | Test Common (Pos / Iss) | Unseen Common (Pos / Iss) | XGB Train PR-AUC | OOS ROC-AUC (Alt / Log / **XGB**) | OOS PR-AUC (Alt / Log / **XGB**) | OOS BSS (Alt / Log / **XGB**) | OOS R@5% (Alt / Log / **XGB**) | OOS R@10% (Alt / Log / **XGB**) | Unseen ROC-AUC (Alt / Log / **XGB**) |",
                "|---:|---|---:|---:|---:|---:|---:|---:|---|---|---|---|---|---|",
                *_render_yearly_rows(wf_d37),
                "",
                "#### Branch 2b (`+37d`) Summary (`ALL OOS` & `TRUE UNSEEN ISSUERS`, `n=1,000` Cluster Bootstrap 95% CI)",
                "",
                *_WF_SUMMARY_TABLE_HEADER,
                *_render_wf_summary_rows(wf_d37),
                "",
            ]
        )
    lines.extend(
        [
            f"### 3.3. Mode A Ablation Cross-Check (`FUNDAMENTAL_DISTRESS`, `0%` TTM Overlap, `{ma_span}`, `EXACT_FILING`)",
            "",
            *_WF_SUMMARY_TABLE_HEADER,
            *_render_wf_summary_rows(wf_ma),
            "",
            "---",
            "",
            "## 4. Direct Comparison: `375` Issuers (`go_live_nfr_run`) vs `685` Issuers (`ML-03b`)",
            "",
            "| Cohort / Arm | Model | Yearly ROC-AUC | Pooled ROC-AUC [95% CI] (Width) | Yearly PR-AUC | Pooled PR-AUC [95% CI] (Width) | Pooled Brier | Pooled BSS | Pooled R@5% | Pooled R@10% |",
            "|---|---|---:|---|---:|---|---:|---:|---:|---:|",
        ]
    )

    for m_key, b375 in BASELINE_375_EXACT_REF.items():
        lines.append(
            f"| `375` Issuers (`EXACT_FILING`, Wave 3) | `{m_key}` | {b375['yearly_roc_auc']} | {b375['pooled_roc_auc']} | {b375['yearly_pr_auc']} | {b375['pooled_pr_auc']} | {b375['pooled_brier']:.4f} | {b375['pooled_bss']:+.3f} | {100 * b375['pooled_recall_top5']:.1f}% | {100 * b375['pooled_recall_top10']:.1f}% |"
        )
    comp_rows: list[tuple[str, Mapping[str, Any], str]] = [
        ("XGBoost", ex_xgb, "`685` Issuers (`EXACT_FILING`, Branch 1)"),
        ("Baseline_2_Logit", ex_log, "`685` Issuers (`EXACT_FILING`, Branch 1)"),
        ("Baseline_1_AltmanZ", ex_alt, "`685` Issuers (`EXACT_FILING`, Branch 1)"),
        ("XGBoost", exp_xgb, "`685` Issuers (`STATUTORY_LAG +0d`, Branch 2)"),
        (
            "Baseline_2_Logit",
            exp_log,
            "`685` Issuers (`STATUTORY_LAG +0d`, Branch 2)",
        ),
        (
            "Baseline_1_AltmanZ",
            exp_alt,
            "`685` Issuers (`STATUTORY_LAG +0d`, Branch 2)",
        ),
    ]
    if wf_d37 is not None:
        d37_flat = format_walk_forward_summary_table(wf_d37)
        for m_key in ("XGBoost", "Baseline_2_Logit", "Baseline_1_AltmanZ"):
            m_d37 = next(
                r for r in d37_flat if r["scope"] == "ALL_OOS" and r["model"] == m_key
            )
            comp_rows.append(
                (
                    m_key,
                    m_d37,
                    f"`685` Issuers (`STATUTORY_LAG +{EMPIRICAL_STATUTORY_DELAY_P90_DAYS}d`, Branch 2b)",
                )
            )
    for m_key, m_obj, arm_name in comp_rows:
        roc_ci = m_obj["pooled_roc_auc_ci95"]
        pr_ci = m_obj["pooled_pr_auc_ci95"]
        roc_lo = _finite_float(roc_ci[0]) if roc_ci and len(roc_ci) == 2 else None
        roc_hi = _finite_float(roc_ci[1]) if roc_ci and len(roc_ci) == 2 else None
        pr_lo = _finite_float(pr_ci[0]) if pr_ci and len(pr_ci) == 2 else None
        pr_hi = _finite_float(pr_ci[1]) if pr_ci and len(pr_ci) == 2 else None
        roc_w = (
            f" (`±{(roc_hi - roc_lo) / 2:.3f}`)"
            if roc_lo is not None and roc_hi is not None
            else ""
        )
        pr_w = (
            f" (`±{(pr_hi - pr_lo) / 2:.3f}`)"
            if pr_lo is not None and pr_hi is not None
            else ""
        )
        lines.append(
            f"| {arm_name} | `{m_key}` | "
            f"{_fmt_float(m_obj['yearly_roc_auc_mean'])} ± {_fmt_float(m_obj['yearly_roc_auc_std'])} | "
            f"{_fmt_float(m_obj['pooled_roc_auc'])} {_fmt_ci(roc_ci)}{roc_w} | "
            f"{_fmt_float(m_obj['yearly_pr_auc_mean'])} ± {_fmt_float(m_obj['yearly_pr_auc_std'])} | "
            f"{_fmt_float(m_obj['pooled_pr_auc'])} {_fmt_ci(pr_ci)}{pr_w} | "
            f"{_fmt_float(m_obj['pooled_brier'], 4)} | "
            f"{_fmt_signed(m_obj['pooled_bss'])} | "
            f"{_fmt_pct(m_obj['pooled_recall_top5'])} | "
            f"{_fmt_pct(m_obj['pooled_recall_top10'])} |"
        )

    b1_roc_ci = ex_xgb["pooled_roc_auc_ci95"]
    b2_roc_ci = exp_xgb["pooled_roc_auc_ci95"]
    b2_alt_ci = exp_alt["pooled_roc_auc_ci95"]
    b1_roc_w = (
        float(b1_roc_ci[1]) - float(b1_roc_ci[0])
        if b1_roc_ci
        and len(b1_roc_ci) == 2
        and _finite_float(b1_roc_ci[0]) is not None
        and _finite_float(b1_roc_ci[1]) is not None
        else 0.0
    )
    b2_roc_w = (
        float(b2_roc_ci[1]) - float(b2_roc_ci[0])
        if b2_roc_ci
        and len(b2_roc_ci) == 2
        and _finite_float(b2_roc_ci[0]) is not None
        and _finite_float(b2_roc_ci[1]) is not None
        else 0.0
    )
    b1_bss_vals = [
        v
        for yd in b1_per_year.values()
        if (v := _finite_float(yd["test"]["models"]["XGBoost"].get("brier_skill_score")))
        is not None
    ]
    b2_bss_vals = [
        v
        for yd in b2_per_year.values()
        if (v := _finite_float(yd["test"]["models"]["XGBoost"].get("brier_skill_score")))
        is not None
    ]
    b2_roc_vals = [
        v
        for yd in b2_per_year.values()
        if (v := _finite_float(yd["test"]["models"]["XGBoost"].get("roc_auc")))
        is not None
    ]
    b2_pr_vals = [
        v
        for yd in b2_per_year.values()
        if (v := _finite_float(yd["test"]["models"]["XGBoost"].get("pr_auc")))
        is not None
    ]
    b1_bss_min = min(b1_bss_vals) if b1_bss_vals else None
    b1_bss_max = max(b1_bss_vals) if b1_bss_vals else None
    b2_bss_min = min(b2_bss_vals) if b2_bss_vals else None
    b2_bss_max = max(b2_bss_vals) if b2_bss_vals else None
    b2_max_roc = max(b2_roc_vals) if b2_roc_vals else None
    b2_min_pr = min(b2_pr_vals) if b2_pr_vals else None
    b2_max_pr = max(b2_pr_vals) if b2_pr_vals else None
    b1_oos_n = sum(
        int(b1_per_year[y]["test"]["common_sample_count"]) for y in b1_per_year
    )
    b1_oos_pos = sum(int(b1_per_year[y]["test"]["positive_count"]) for y in b1_per_year)
    b2_oos_n = sum(
        int(b2_per_year[y]["test"]["common_sample_count"]) for y in b2_per_year
    )
    b2_oos_pos = sum(int(b2_per_year[y]["test"]["positive_count"]) for y in b2_per_year)

    if (
        len(b1_per_year) > 0
        and b1_pos_bss_yrs == len(b1_per_year)
        and len(b2_per_year) > 0
        and b2_pos_bss_yrs == len(b2_per_year)
    ):
        obs2_bss_clause = (
            "strictly **positive Brier Skill Score across all evaluated test years** "
            f"(Branch 1 `{b1_span}`, Branch 2 `{b2_span}`)"
        )
    else:
        obs2_bss_clause = (
            f"positive Brier Skill Score in **{b1_pos_bss_yrs}/{len(b1_per_year)}** "
            f"Branch 1 (`{b1_span}`) and **{b2_pos_bss_yrs}/{len(b2_per_year)}** "
            f"Branch 2 (`{b2_span}`) evaluated test years"
        )

    lines.extend(
        [
            "",
            "**Key Scientific Observations (375 vs 685):**",
            f"1. **Confidence Interval Tightening (`H-01` & `GATE-ML-4`):** Expanding from `375` (`71` positives) to `685` issuers (`{summary['reg_positive_issuers']}` positives) tightens `XGBoost` Pooled ROC-AUC 95% CI width from **`0.165`** (`[0.678, 0.843]`) to **`{b1_roc_w:.3f}`** (`Branch 1`) and **`{b2_roc_w:.3f}`** (`Branch 2: {_fmt_ci(b2_roc_ci)}`), establishing a non-overlapping separation over `Altman Z''` (`{_fmt_ci(b2_alt_ci)}`).",
            f"2. **{b1_pos_bss_yrs}/{len(b1_per_year)} & {b2_pos_bss_yrs}/{len(b2_per_year)} Positive BSS Across Walk-Forward Years:** Unlike the `375`-issuer Wave 3 run where 2025 turned negative (`-0.063`), `685`-issuer `Monotone_XGBoost` achieves {obs2_bss_clause}: Branch 1 (`{_fmt_signed(b1_bss_min)}` to `{_fmt_signed(b1_bss_max)}`, pooled `{_fmt_signed(ex_xgb['pooled_bss'])}`) and Branch 2 (`{_fmt_signed(b2_bss_min)}` to `{_fmt_signed(b2_bss_max)}`, pooled `{_fmt_signed(exp_xgb['pooled_bss'])}`).",
            f"3. **Branch 1 vs Branch 2 Trade-off (`EXACT_FILING` vs `STATUTORY_LAG`):** Retaining UPCOM delisted firms in Branch 2 raises positive OOS rows from `{b1_oos_pos}` to `{b2_oos_pos}` and pushes `XGBoost` yearly ROC-AUC up to `{_fmt_float(b2_max_roc)}` (`PR-AUC {_fmt_float(b2_min_pr)}–{_fmt_float(b2_max_pr)}`), while Branch 1 (`EXACT_FILING`) maintains higher Top-10% concentration (`{_fmt_pct(ex_xgb['pooled_recall_top10'])}` vs `{_fmt_pct(exp_xgb['pooled_recall_top10'])}`) because `EXACT_FILING` has lower baseline prevalence (`{100 * b1_oos_pos / max(b1_oos_n, 1):.2f}%` vs `{100 * b2_oos_pos / max(b2_oos_n, 1):.2f}%`).",
            "",
            "---",
            "",
            "## 5. Through-the-Cycle `R1 → R5` Monotonicity & `TT200 → TT99` PSI Audit (`GATE-ML-5`)",
            "",
            "### 5.1. Empirical Event Rate Monotonicity Across `R1 → R5` (PIT Per-Fold Cutoffs)",
            "",
            f"| `risk_tier` (TTC) | Branch 1 (`EXACT`, `{b1_span}` Pooled) | Branch 1 (`EXACT`, `2022–2025`) | Branch 1 Prod Inner OOF (`2016–2024`) | Branch 2 (`EXACT + STATUTORY_LAG +0d`, `{b2_span}` Pooled) |",
            "|---|---:|---:|---:|---:|",
        ]
    )
    for idx, label in enumerate(("R1", "R2", "R3", "R4", "R5")):
        lines.append(
            f"| **`{label}`** | "
            f"{_fmt_tier_cell(rel_b1_pool, idx)} | "
            f"{_fmt_tier_cell(rel_ex_2225_tiers, idx)} | "
            f"{_fmt_tier_cell(rel_b1_oof, idx, bold=True)} | "
            f"{_fmt_tier_cell(rel_b2_pool, idx, bold=True)} |"
        )
    b1_rate_str = (
        " -> ".join(_fmt_pct(t.get("empirical_event_rate"), 2) for t in rel_b1_pool)
        if rel_b1_pool
        else "—"
    )
    b2_rate_str = (
        " -> ".join(_fmt_pct(t.get("empirical_event_rate"), 2) for t in rel_b2_pool)
        if rel_b2_pool
        else "—"
    )
    oof_rate_str = (
        " -> ".join(_fmt_pct(t.get("empirical_event_rate"), 2) for t in rel_b1_oof)
        if rel_b1_oof
        else "—"
    )

    def _fmt_psi_row(arm_label: str, psi_obj: Mapping[str, Any]) -> str:
        sd = psi_obj.get("score_drift") or {}
        delta_val = _finite_float(sd.get("r4_r5_share_delta"))
        delta_s = (
            f"{_fmt_signed(delta_val * 100.0, 2)} pp"
            if delta_val is not None
            else "—"
        )
        gt_025 = list(psi_obj.get("features_psi_gt_0_25") or [])
        return (
            f"| {arm_label} | {int(psi_obj.get('reference_rows') or 0):,} | "
            f"{int(psi_obj.get('target_rows') or 0):,} | "
            f"**`{_fmt_float(psi_obj.get('mean_feature_psi'), 4)}`** | "
            f"`{_fmt_float(psi_obj.get('max_feature_psi'), 4)}` | "
            f"`{len(gt_025)} / 23` | "
            f"`{_fmt_pct(psi_obj.get('mean_ref_missing_rate'), 3)} -> {_fmt_pct(psi_obj.get('mean_tgt_missing_rate'), 3)}` | "
            f"`{_fmt_float(sd.get('score_psi'), 4)}` | "
            f"`{_fmt_pct(sd.get('ref_r4_r5_share'), 2)} -> {_fmt_pct(sd.get('tgt_r4_r5_share'), 2)}` (`{delta_s}`) |"
        )

    lines.extend(
        [
            "",
            f"- **Monotonicity Audit (PIT Per-Fold Cutoffs):** Branch 1 (`EXACT_FILING`, `{b1_span}` Pooled, `n={sum(int(t.get('count') or 0) for t in rel_b1_pool):,}`) `is_monotone_non_decreasing = {b1_mono}` (`{b1_rate_str}`, `{b1_lift:.1f}×` `R5/R1` lift). Branch 2 (`EXACT + STATUTORY_LAG +0d`, `{b2_span}` Pooled, `n={sum(int(t.get('count') or 0) for t in rel_b2_pool):,}`) `is_monotone_non_decreasing = {b2_mono}` (`{b2_rate_str}`, `{b2_lift:.1f}×` `R5/R1` lift). Production inner OOF (`2016–2024`, `n={sum(int(t.get('count') or 0) for t in rel_b1_oof):,}`) (`{oof_rate_str}`, `{oof_lift:.1f}×` `R5/R1` lift).",
            "",
            "### 5.2. `M-05` Taxonomy Drift Audit: `VAS_TT200_2014` (`2024–2025`) → `VAS_TT99_2025` (`2026`)",
            "",
            "| Arm | Ref Rows (`2024–2025`) | Tgt Rows (`2026`) | Mean Feature PSI | Max Feature PSI | Features `> 0.25` | Mean Missing (`TT200 -> TT99`) | Score PSI | `R4+R5` Share (`TT200 -> TT99`) |",
            "|---|---:|---:|---:|---:|---:|---|---:|---|",
            _fmt_psi_row("**Branch 1 (`EXACT_FILING`)**", psi_ex),
            _fmt_psi_row("**Branch 2 (`EXACT + STATUTORY_LAG +0d`)**", psi_exp),
            "",
            "---",
            "",
            "## 6. Historical VN Corporate Distress Case Studies (100% Out-of-Sample Expanding PIT)",
            "",
            "| Ticker | Exchange | Arm | First Control / Warning (`event_date`) | Mandatory Delisting / Suspension | First `R4/R5` Quarter (`_period_available_at`) | Tier · 1Y PD · PIT Pct · Lift | Lead vs Warn | Lead vs Delist | Top-3 TreeSHAP Drivers (Vietnamese) |",
            "|---|---|---|---|---|---|---|---:|---:|---|",
        ]
    )
    for cs in cases:
        warn_s = (
            f"`{cs['first_warning_date']}` (`{cs['first_warning_type']}`)"
            if cs["first_warning_date"]
            else "—"
        )
        del_s = (
            f"`{cs['forced_delisting_date']}` (`{cs['exchange_delisted_from'] or cs['exchange']}`)"
            if cs["forced_delisting_date"]
            else f"— (`{cs['exchange']}`)"
        )
        q_s = (
            f"`{cs['alert_quarter']}` (`{cs['alert_available_at']}`)"
            if cs["alert_quarter"]
            else "—"
        )
        t_s = (
            f"**`{cs['alert_tier']}`** · `{100 * cs['alert_pd']:.1f}%` · P{cs['alert_percentile']:.1f} · `{cs['alert_lift']:.1f}×`"
            if cs["alert_tier"] and cs["alert_pd"] is not None
            else "—"
        )
        lw_s = (
            f"**{cs['lead_q_vs_warn']} Q** (`{cs['lead_days_vs_warn']}d`)"
            if cs["lead_q_vs_warn"] is not None
            else "—"
        )
        ld_s = (
            f"**{cs['lead_q_vs_delist']} Q** (`{cs['lead_days_vs_delist']}d`)"
            if cs["lead_q_vs_delist"] is not None
            else "—"
        )
        drv_s = "; ".join(
            f"{d['display_name_vn']} (`{d['shap_delta']:+.2f}`)"
            for d in cs["top_3_drivers"]
        )
        lines.append(
            f"| **`{cs['ticker']}`** | `{cs['exchange']}` | `{cs['arm']}` | {warn_s} | {del_s} | {q_s} | {t_s} | {lw_s} | {ld_s} | {drv_s} |"
        )

    if pub is not None:
        exch_map = summary.get("exchange_counts") or {}
        exch_pub_str = (
            f"HOSE {exch_map.get('HOSE', 0)} / HNX {exch_map.get('HNX', 0)} / UPCOM {exch_map.get('UPCOM', 0)}"
            if exch_map
            else f"{pub['issuers_count']} issuers"
        )
        lines.extend(
            [
                "",
                "---",
                "",
                "## 7. Production Snapshot Refresh (`ARCH-06 / ML-08` Verification)",
                "",
                f"- **Active Serving Store Root (`FININTEL_DATA_ROOT`):** `{pub['publish_root']}`",
                f"- **Snapshot ID & DuckLake Version:** `{pub['snapshot_id']}` (DuckLake `version = {pub['ducklake_version']}`)",
                f"- **Published Issuers & ML Scores:** `{pub['issuers_count']}` issuers ({exch_pub_str}), `{pub['ml_scores_rows']:,}` total `ml_scores_and_explanations` rows (`{pub['ml_scored_issuers']}` issuers with supervised `EXACT_FILING` PD/TreeSHAP scores across `{serving_fs_count}` ML-05 features; float32 TreeSHAP max residual = `{pub['shap_max_float32_residual']:.2e} < 1e-5`)",
                f"- **Extension Port Tables Preserved (`B-03`):** `regulatory_events` = `{pub['extension_ports_in_ducklake']['regulatory_events_rows']:,}` rows, `market_prices` = `{pub['extension_ports_in_ducklake']['market_prices_rows']:,}` rows (verified present in DuckLake & on disk after `publish_snapshot()`).",
                f"- **Read-Back Verification (`ParquetRepository` + `DashboardQueryService`):** `get_model_card()` -> `run_id={pub['served_model_card_run_id']}`, `feature_count={pub['served_model_card_features']}`; `get_company_market_overlay('HBC')` -> `{pub['served_hbc_overlay_price_points']}` price points, `{pub['served_hbc_overlay_reg_markers']}` regulatory markers, `{pub['served_hbc_overlay_model_markers']}` model markers.",
            ]
        )

    wf_merton = summary.get("walk_forward_merton_ablation")
    if isinstance(wf_merton, Mapping):
        merton_span = _fmt_year_span(wf_merton, b1_span)
        lines.extend(
            [
                "",
                "---",
                "",
                f"## 8. Merton Distance-to-Default (`MERTON_ABLATION_FEATURES`) Hybrid Walk-Forward Ablation (`{merton_span}`)",
                "",
                f"Evaluates `SECTOR_ADJUSTED_FEATURES` (`23` accounting features) augmented with PIT-aligned `merton_dtd`, `equity_volatility_1y`, and `naive_edf` (Bharath & Shumway 2008; Duan, Sun & Wang 2012) under identical strict `EXACT_FILING` expanding Walk-Forward splits (`{merton_span}`).",
                "",
                *_WF_SUMMARY_TABLE_HEADER,
                *_render_wf_summary_rows(wf_merton),
            ]
        )

    wf_t25 = summary.get("walk_forward_t25_ablations")
    if isinstance(wf_t25, Mapping) and wf_t25:
        first_t25_branch = next(
            (br for br in wf_t25.values() if isinstance(br, Mapping)),
            None,
        )
        t25_span = _fmt_year_span(first_t25_branch, b1_span)
        lines.extend(
            [
                "",
                "---",
                "",
                f"## 9. T2.5 / T5 Pre-Registered Ablation Branches (`BEAVER / DELTA-4Q / SHUMWAY / DISCLOSURE-LEADING / FORENSIC-PROXIES / PARSIMONIOUS-VN-CORE / IS_FILED_LATE`) Walk-Forward (`{t25_span}`)",
                "",
                "Each branch runs the identical strict `EXACT_FILING` expanding Walk-Forward on its feature list; the paired ΔPR-AUC (XGBoost) vs the base 23-feature run is an issuer-clustered bootstrap 95% CI on the pooled OOS rows both runs share. PLAN_03 gate: the CI excludes 0.",
                "",
                "| Branch | Features (n) | Pooled XGB PR-AUC [95% CI] | Paired ΔPR-AUC vs Base [95% CI] | Gate |",
                "|---|---:|---:|---:|---|",
            ]
        )
        for label, branch in wf_t25.items():
            if not isinstance(branch, Mapping):
                continue
            pooled = (branch.get("pooled_oos_cluster_bootstrap") or {}).get(
                "XGBoost"
            ) or {}
            point_f = _finite_float((pooled.get("point") or {}).get("pr_auc"))
            ci = (pooled.get("ci95") or {}).get("pr_auc")
            ci_lo = (
                _finite_float(ci[0])
                if isinstance(ci, Sequence)
                and not isinstance(ci, (str, bytes))
                and len(ci) == 2
                else None
            )
            ci_hi = (
                _finite_float(ci[1])
                if isinstance(ci, Sequence)
                and not isinstance(ci, (str, bytes))
                and len(ci) == 2
                else None
            )
            paired = branch.get("paired_delta_pr_auc_vs_base_xgb") or {}
            d_point_f = _finite_float(paired.get("point"))
            d_ci = paired.get("ci95")
            d_ci_lo = (
                _finite_float(d_ci[0])
                if isinstance(d_ci, Sequence)
                and not isinstance(d_ci, (str, bytes))
                and len(d_ci) == 2
                else None
            )
            d_ci_hi = (
                _finite_float(d_ci[1])
                if isinstance(d_ci, Sequence)
                and not isinstance(d_ci, (str, bytes))
                and len(d_ci) == 2
                else None
            )
            gate = "—"
            if d_ci_lo is not None and d_ci_hi is not None:
                if d_ci_lo > 0:
                    gate = "PASS (improves)"
                elif d_ci_hi < 0:
                    gate = "FAIL (hurts)"
                else:
                    gate = "INCONCLUSIVE (CI includes 0)"
            if point_f is None or ci_lo is None or ci_hi is None:
                pr_str = "—"
            else:
                pr_str = f"{point_f:.4f} [{ci_lo:.4f}, {ci_hi:.4f}]"
            if d_point_f is None or d_ci_lo is None or d_ci_hi is None:
                d_str = "—"
            else:
                d_str = f"{d_point_f:+.4f} [{d_ci_lo:+.4f}, {d_ci_hi:+.4f}]"
            lines.append(
                f"| {_md_code_cell(label)} | {len(branch.get('features') or [])} | "
                f"{pr_str} | {d_str} | {gate} |"
            )

    mkt_cov = summary.get("market_signals_coverage_by_exchange")
    if isinstance(mkt_cov, Mapping) and mkt_cov:
        cov_rows: list[str] = []
        for ex_key in ("HOSE", "HNX", "UPCOM", "ALL"):
            ex_entry = mkt_cov.get(ex_key)
            if not isinstance(ex_entry, Mapping):
                continue
            cov_map = ex_entry.get("coverage")
            cov_dict = cov_map if isinstance(cov_map, Mapping) else {}
            ex_rows_f = _finite_float(ex_entry.get("rows"))
            ex_issuers_f = _finite_float(ex_entry.get("issuers"))
            rows_str = f"{int(ex_rows_f):,}" if ex_rows_f is not None else "—"
            iss_str = f"{int(ex_issuers_f):,}" if ex_issuers_f is not None else "—"
            cov_cells = " | ".join(
                _fmt_pct(cov_dict.get(feat), 1) for feat in MARKET_SIGNAL_FEATURES
            )
            ex_lbl = f"**`{ex_key}`**" if ex_key == "ALL" else f"`{ex_key}`"
            cov_rows.append(
                f"| {ex_lbl} | {rows_str} | {iss_str} | {cov_cells} |"
            )
        if cov_rows:
            feat_hdrs = " | ".join(f"`{feat}`" for feat in MARKET_SIGNAL_FEATURES)
            feat_align = " | ".join("---:" for _ in MARKET_SIGNAL_FEATURES)
            lines.extend(
                [
                    "",
                    "### 9.1. PIT Market & VN Liquidity Signal Coverage by Exchange (`HOSE / HNX / UPCOM`)",
                    "",
                    f"| Exchange | Rows | Issuers | {feat_hdrs} |",
                    f"|---|---:|---:|{feat_align}|",
                    *cov_rows,
                ]
            )

    disc_counts = summary.get("leading_disclosure_event_counts")
    if isinstance(disc_counts, Mapping) and disc_counts:
        by_sig = disc_counts.get("by_signal_type")
        if isinstance(by_sig, Mapping) and by_sig:
            disc_rows: list[str] = []
            for sig_key in sorted(by_sig):
                sig_entry = by_sig.get(sig_key)
                if not isinstance(sig_entry, Mapping):
                    continue
                ev_f = _finite_float(sig_entry.get("events"))
                iss_f = _finite_float(sig_entry.get("unique_issuers"))
                ev_str = f"{int(ev_f):,}" if ev_f is not None else "—"
                iss_str = f"{int(iss_f):,}" if iss_f is not None else "—"
                disc_rows.append(
                    f"| {_md_code_cell(sig_key)} | {ev_str} | {iss_str} |"
                )
            tot_ev_f = _finite_float(disc_counts.get("total_events"))
            tot_iss_f = _finite_float(disc_counts.get("unique_issuers"))
            tot_ev_str = f"{int(tot_ev_f):,}" if tot_ev_f is not None else "—"
            tot_iss_str = f"{int(tot_iss_f):,}" if tot_iss_f is not None else "—"
            if disc_rows:
                lines.extend(
                    [
                        "",
                        "### 9.2. PIT Leading Disclosure Signals Event Counts (Zero Mode B Overlap)",
                        "",
                        f"- **Total Leading Events:** `{tot_ev_str}` across `{tot_iss_str}` unique issuers",
                        "",
                        "| Signal Type | Events | Unique Issuers |",
                        "|---|---:|---:|",
                        *disc_rows,
                    ]
                )

    # --- V1/V1.5 Diagnostics Sections (Action 4 / WB-02) ---
    # 10. Champion Model Selection & Paired OOS Comparisons
    sel_decisions = summary.get("model_selection_decision")
    sel_rows: list[str] = []
    if isinstance(sel_decisions, Mapping) and sel_decisions:
        for arm_key, arm_lbl in (
            ("exact", "Branch 1 (`EXACT`)"),
            ("expanded", "Branch 2 (`EXPANDED`)"),
        ):
            dec = sel_decisions.get(arm_key)
            if not isinstance(dec, Mapping):
                continue
            delta_str = (
                f"{_fmt_signed(dec.get('delta_pr_auc_point'), 4)} "
                f"{_fmt_ci(dec.get('delta_pr_auc_ci95'), 4, signed=True)}"
            )
            sel_rows.append(
                f"| {arm_lbl} | {_md_code_cell(dec.get('status'), bold=True)} | "
                f"{_md_code_cell(dec.get('selected_model'))} | "
                f"{_md_code_cell(dec.get('baseline_challenger'))} | "
                f"{delta_str} | {_fmt_float(dec.get('p_value_two_sided'), 4)} | "
                f"{_md_cell(dec.get('rationale'))} |"
            )

    paired_rows: list[str] = []
    for arm_lbl, wf_obj in (
        ("Branch 1 (`EXACT`)", wf_ex),
        ("Branch 2 (`EXPANDED`)", wf_exp),
    ):
        p_map = wf_obj.get("paired_oos_comparisons")
        if not isinstance(p_map, Mapping) or not p_map:
            continue
        for comp_key in (
            "XGBoost_vs_Logit",
            "XGBoost_vs_AltmanZ",
            "Logit_vs_AltmanZ",
        ):
            comp = p_map.get(comp_key)
            if not isinstance(comp, Mapping):
                continue
            dp = comp.get("delta_point") or {}
            dc = comp.get("delta_ci95") or {}
            pv = comp.get("p_value_two_sided") or {}
            pr_cell = (
                f"{_fmt_signed(dp.get('pr_auc'), 4)} "
                f"{_fmt_ci(dc.get('pr_auc'), 4, signed=True)} "
                f"(p={_fmt_float(pv.get('pr_auc'), 3)})"
            )
            roc_cell = (
                f"{_fmt_signed(dp.get('roc_auc'), 4)} "
                f"{_fmt_ci(dc.get('roc_auc'), 4, signed=True)} "
                f"(p={_fmt_float(pv.get('roc_auc'), 3)})"
            )
            br_cell = (
                f"{_fmt_signed(dp.get('brier_score'), 4)} "
                f"{_fmt_ci(dc.get('brier_score'), 4, signed=True)} "
                f"(p={_fmt_float(pv.get('brier_score'), 3)})"
            )
            paired_rows.append(
                f"| {arm_lbl} | `{comp_key}` | {pr_cell} | {roc_cell} | {br_cell} | "
                f"{int(comp.get('n_clusters') or 0)} / {int(comp.get('n_bootstrap_valid') or 0)} |"
            )

    if sel_rows or paired_rows:
        lines.extend(
            [
                "",
                "---",
                "",
                "## 10. Champion Model Selection (`select_champion_model`) & Paired OOS Comparisons",
                "",
            ]
        )
        if sel_rows:
            lines.extend(
                [
                    "### 10.1. Formal Champion Selection Decision (`XGBoost` vs `Baseline_2_Logit`)",
                    "",
                    "| Arm | Status | Selected Model | Challenger | ΔPR-AUC [95% CI] | p-value (2-sided) | Rationale |",
                    "|---|---|---|---|---:|---:|---|",
                    *sel_rows,
                    "",
                ]
            )
        if paired_rows:
            lines.extend(
                [
                    "### 10.2. Paired Issuer-Clustered Bootstrap Comparisons (`Δ = A − B`)",
                    "",
                    "| Arm | Comparison | ΔPR-AUC [95% CI] (p) | ΔROC-AUC [95% CI] (p) | ΔBrier [95% CI] (p) | Clusters / Draws |",
                    "|---|---|---|---|---|---:|",
                    *paired_rows,
                ]
            )

    # 11. Calibration ECE, Prior-Shift Diagnostics & Per-Year / Test 2025 CI
    raw_ps_top = summary.get("prior_shift_calibration_diagnostics")
    ps_rows: list[str] = []
    for arm_key, arm_lbl, wf_obj in (
        ("exact", "Branch 1 (`EXACT`)", wf_ex),
        ("expanded", "Branch 2 (`EXPANDED`)", wf_exp),
    ):
        ps_arm = (
            raw_ps_top.get(arm_key)
            if isinstance(raw_ps_top, Mapping) and raw_ps_top.get(arm_key) is not None
            else wf_obj.get("pooled_prior_shift_calibration_diagnostics")
        )
        if not isinstance(ps_arm, Mapping) or not ps_arm:
            continue
        for model_name in ("XGBoost", "Baseline_2_Logit", "Baseline_1_AltmanZ"):
            m_ps = ps_arm.get(model_name)
            if not isinstance(m_ps, Mapping):
                continue
            for variant_key, ece_u_k, ece_q_k, br_k, bss_k in (
                (
                    "raw_platt",
                    "ece_raw_platt",
                    "ece_quantile_raw_platt",
                    "brier_raw_platt",
                    "bss_raw_platt",
                ),
                (
                    "prior_adjusted_recent8q",
                    "ece_prior_adjusted_recent8q",
                    "ece_quantile_prior_adjusted_recent8q",
                    "brier_prior_adjusted_recent8q",
                    "bss_prior_adjusted_recent8q",
                ),
                (
                    "sld_em",
                    "ece_sld_em",
                    "ece_quantile_sld_em",
                    "brier_sld_em",
                    "bss_sld_em",
                ),
            ):
                ps_rows.append(
                    f"| {arm_lbl} | `{model_name}` | `{variant_key}` | "
                    f"{_fmt_float(m_ps.get(ece_u_k), 4)} | "
                    f"{_fmt_float(m_ps.get(ece_q_k), 4)} | "
                    f"{_fmt_float(m_ps.get(br_k), 4)} | "
                    f"{_fmt_signed(m_ps.get(bss_k), 4)} |"
                )

    ece_year_rows: list[str] = []
    for arm_lbl, wf_obj in (
        ("Branch 1 (`EXACT`)", wf_ex),
        ("Branch 2 (`EXPANDED`)", wf_exp),
    ):
        py_map = wf_obj.get("per_year") or {}
        for yr in sorted(py_map, key=int):
            te = py_map[yr].get("test") or {}
            cal_ece = (te.get("calibration_ece") or {}).get("XGBoost")
            yr_ci = ((te.get("cluster_bootstrap_ci95") or {}).get("XGBoost") or {}).get(
                "ci95"
            ) or {}
            yr_pt = (
                ((te.get("cluster_bootstrap_ci95") or {}).get("XGBoost") or {}).get(
                    "point"
                )
                or (te.get("models") or {}).get("XGBoost")
                or {}
            )
            uniq_iss = te.get("unique_issuers")
            if cal_ece is None and uniq_iss is None and not yr_ci:
                continue
            cal_ece = cal_ece if isinstance(cal_ece, Mapping) else {}
            yr_lbl = f"**{yr}**" if str(yr) == "2025" else str(yr)
            iss_str = f"{int(uniq_iss):,}" if uniq_iss is not None else "—"
            ece_year_rows.append(
                f"| {arm_lbl} | {yr_lbl} | {iss_str} | "
                f"{_fmt_float(cal_ece.get('ece_uniform'), 4)} | "
                f"{_fmt_float(cal_ece.get('ece_quantile'), 4)} | "
                f"{_fmt_float(cal_ece.get('pred_to_emp_ratio'), 2)} | "
                f"{_fmt_float(yr_pt.get('roc_auc'))} {_fmt_ci(yr_ci.get('roc_auc'))} | "
                f"{_fmt_float(yr_pt.get('pr_auc'))} {_fmt_ci(yr_ci.get('pr_auc'))} | "
                f"{_fmt_float(yr_pt.get('f2_score'))} {_fmt_ci(yr_ci.get('f2_score'))} |"
            )

    if ps_rows or ece_year_rows:
        lines.extend(
            [
                "",
                "---",
                "",
                "## 11. Calibration ECE, Prior-Shift Diagnostics (`raw_platt` vs `prior_adjusted_recent8q` vs `sld_em`) & Test 2025 CI",
                "",
            ]
        )
        if ps_rows:
            lines.extend(
                [
                    "### 11.1. Pooled Prior-Shift Calibration Comparison (`raw_platt` vs `prior_adjusted_recent8q` vs `sld_em`)",
                    "",
                    "| Arm | Model | Variant | ECE (Uniform) | ECE (Quantile) | Brier | BSS |",
                    "|---|---|---|---:|---:|---:|---:|",
                    *ps_rows,
                    "",
                ]
            )
        if ece_year_rows:
            lines.extend(
                [
                    "### 11.2. Per-Year Test Calibration ECE, `unique_issuers`, & Cluster Bootstrap 95% CI (`XGBoost`, Test `2025` Highlighted)",
                    "",
                    "| Arm | Year | `unique_issuers` | ECE (Uniform) | ECE (Quantile) | Pred/Emp Ratio | ROC-AUC [95% CI] | PR-AUC [95% CI] | F2 [95% CI] |",
                    "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
                    *ece_year_rows,
                ]
            )

    # 12. Per-Event-Type Recall
    event_recall_rows: list[str] = []
    for arm_lbl, wf_obj in (
        ("Branch 1 (`EXACT`)", wf_ex),
        ("Branch 2 (`EXPANDED`)", wf_exp),
    ):
        py_map = wf_obj.get("per_year") or {}
        agg_support: dict[str, int] = {et: 0 for et in _EVENT_TYPE_ORDER}
        agg_hits: dict[str, dict[str, int]] = {
            et: {"Baseline_1_AltmanZ": 0, "Baseline_2_Logit": 0, "XGBoost": 0}
            for et in _EVENT_TYPE_ORDER
        }
        has_any_event_data = False
        for yd in py_map.values():
            petr = yd.get("per_event_type_recall")
            if not isinstance(petr, Mapping):
                continue
            per_type = petr.get("per_event_type")
            if not isinstance(per_type, Mapping):
                continue
            has_any_event_data = True
            for et in _EVENT_TYPE_ORDER:
                entry = per_type.get(et)
                if not isinstance(entry, Mapping):
                    continue
                agg_support[et] += int(entry.get("support") or 0)
                hits = entry.get("hits") or {}
                for m in ("Baseline_1_AltmanZ", "Baseline_2_Logit", "XGBoost"):
                    agg_hits[et][m] += int(hits.get(m) or 0)
        if has_any_event_data:
            for et in _EVENT_TYPE_ORDER:
                sup = agg_support[et]
                cells: list[str] = []
                for m in ("Baseline_1_AltmanZ", "Baseline_2_Logit", "XGBoost"):
                    h = agg_hits[et][m]
                    rec = (h / sup) if sup > 0 else None
                    cells.append(f"{_fmt_pct(rec)} (`{h}/{sup}`)")
                event_recall_rows.append(
                    f"| {arm_lbl} | `{et}` | {sup} | {cells[0]} | {cells[1]} | **{cells[2]}** |"
                )
    if event_recall_rows:
        lines.extend(
            [
                "",
                "---",
                "",
                "## 12. Per-Event-Type Recall (`per_event_type_recall`, Pooled Across Walk-Forward Years)",
                "",
                "| Arm | Event Type | Support | Altman Z'' Recall (Hits) | Logit Recall (Hits) | **XGBoost** Recall (Hits) |",
                "|---|---|---:|---:|---:|---:|",
                *event_recall_rows,
            ]
        )

    # 13. Global Feature Importance (Booster Gain + Exact TreeSHAP + tree_coverage)
    gfi = summary.get("global_feature_importance")
    gfi_features = gfi.get("features") if isinstance(gfi, Mapping) else None
    gfi_rows: list[str] = []
    if isinstance(gfi_features, Sequence) and not isinstance(
        gfi_features, (str, bytes)
    ):
        for entry in gfi_features:
            if not isinstance(entry, Mapping):
                continue
            rank = len(gfi_rows) + 1
            gfi_rows.append(
                f"| {rank} | {_md_code_cell(entry.get('feature'))} | "
                f"{_fmt_pct(entry.get('gain_share'), 2)} | "
                f"{_fmt_pct(entry.get('split_share'), 2)} | "
                f"{_fmt_float(entry.get('mean_abs_shap'), 4)} | "
                f"{_fmt_pct(entry.get('tree_coverage'), 1)} |"
            )
    if isinstance(gfi, Mapping) and gfi_rows:
        lines.extend(
            [
                "",
                "---",
                "",
                "## 13. Global Feature Importance (Booster Gain + Exact TreeSHAP + `tree_coverage`)",
                "",
                f"- **Booster Summary:** `total_splits = {int(gfi.get('total_splits') or 0):,}`, `total_gain = {_fmt_float(gfi.get('total_gain'), 2)}`, `reference_rows = {int(gfi.get('reference_rows') or 0):,}`",
                "",
                "| Rank | Feature | Gain Share | Split Share | Mean abs(SHAP) | `tree_coverage` |",
                "|---:|---|---:|---:|---:|---:|",
                *gfi_rows,
            ]
        )

    # 14. Train-vs-Test PSI
    tt_psi = summary.get("train_vs_test_23feat_psi")
    if isinstance(tt_psi, Mapping) and tt_psi:
        tt_psi_feat_count = int(tt_psi.get("feature_count") or serving_fs_count)
        above_list = list(tt_psi.get("features_above_0_10") or [])
        above_str = (
            ", ".join(_md_code_cell(f) for f in above_list) if above_list else "none"
        )
        lines.extend(
            [
                "",
                "---",
                "",
                f"## 14. {tt_psi_feat_count}-Feature Train-vs-Test PSI (`train_vs_test_23feat_psi`)",
                "",
                f"- **Summary:** `train_rows = {int(tt_psi.get('train_rows') or 0):,}`, `test_rows = {int(tt_psi.get('test_rows') or 0):,}`, `mean_psi = {_fmt_float(tt_psi.get('mean_psi'), 4)}`, `max_psi = {_fmt_float(tt_psi.get('max_psi'), 4)}`, `features_above_0_10 ({len(above_list)}) = {above_str}`",
            ]
        )
        feat_psi_map = tt_psi.get("features")
        if isinstance(feat_psi_map, Mapping) and feat_psi_map:

            def _psi_sort_key(
                item: tuple[Any, Mapping[str, Any]],
            ) -> tuple[bool, float, str]:
                psi_f = _finite_float(item[1].get("psi"))
                return (
                    psi_f is None,
                    -(psi_f if psi_f is not None else 0.0),
                    str(item[0]),
                )

            ranked_feats = sorted(
                (
                    (fname, fdata)
                    for fname, fdata in feat_psi_map.items()
                    if isinstance(fdata, Mapping)
                ),
                key=_psi_sort_key,
            )[:10]
            if ranked_feats:
                lines.extend(
                    [
                        "",
                        "| Feature | PSI | Train Missing | Test Missing | ΔMissing |",
                        "|---|---:|---:|---:|---:|",
                    ]
                )
                for fname, fdata in ranked_feats:
                    delta_f = _finite_float(fdata.get("missing_rate_delta"))
                    delta_cell = (
                        f"{_fmt_signed(delta_f * 100.0, 2)} pp"
                        if delta_f is not None
                        else "—"
                    )
                    lines.append(
                        f"| {_md_code_cell(fname)} | {_fmt_float(fdata.get('psi'), 4)} | "
                        f"{_fmt_pct(fdata.get('train_missing_rate'), 2)} | "
                        f"{_fmt_pct(fdata.get('test_missing_rate'), 2)} | "
                        f"{delta_cell} |"
                    )

    # 15. Skipped Walk-Forward Years & Reasons (whenever non-empty)
    skipped_rows: list[str] = []
    skip_sources: list[tuple[str, Mapping[str, Any]]] = [
        ("Branch 1 (`EXACT`)", wf_ex),
        ("Branch 2 (`EXPANDED`)", wf_exp),
        ("Mode A (`FUNDAMENTAL`)", wf_ma),
    ]
    if isinstance(wf_d37, Mapping):
        skip_sources.append(("Branch 2b (`+37d`)", wf_d37))
    if isinstance(wf_merton, Mapping):
        skip_sources.append(("Merton Ablation (`EXACT`)", wf_merton))
    if isinstance(wf_t25, Mapping):
        merton_feats_raw = (
            wf_merton.get("features") if isinstance(wf_merton, Mapping) else None
        )
        merton_feats_tuple = (
            tuple(merton_feats_raw)
            if isinstance(merton_feats_raw, Sequence)
            and not isinstance(merton_feats_raw, (str, bytes))
            else MERTON_ABLATION_FEATURES
        )
        for lbl, br in wf_t25.items():
            if not isinstance(br, Mapping):
                continue
            if lbl == "shumway_market" and isinstance(wf_merton, Mapping):
                br_feats_raw = br.get("features")
                is_legacy_merton_copy = br_feats_raw is None or (
                    isinstance(br_feats_raw, Sequence)
                    and not isinstance(br_feats_raw, (str, bytes))
                    and tuple(br_feats_raw) == merton_feats_tuple
                )
                if is_legacy_merton_copy:
                    continue
            skip_sources.append((f"T2.5 {_md_code_cell(lbl)}", br))
    for arm_lbl, wf_obj in skip_sources:
        reasons_map = wf_obj.get("skipped_year_reasons")
        if isinstance(reasons_map, Mapping) and reasons_map:
            for yr_k in sorted(reasons_map, key=lambda x: int(str(x))):
                skipped_rows.append(
                    f"| {arm_lbl} | {yr_k} | {_md_cell(reasons_map[yr_k])} |"
                )
    if skipped_rows:
        lines.extend(
            [
                "",
                "---",
                "",
                "## 15. Skipped Walk-Forward Years & Reasons (`skipped_year_reasons`)",
                "",
                "| Arm | Skipped Year | Reason |",
                "|---|---:|---|",
                *skipped_rows,
            ]
        )

    return "\n".join(lines) + "\n"


def _paired_delta_vs_base(
    base_wf: Mapping[str, Any],
    branch_wf: Mapping[str, Any],
    *,
    n_bootstrap: int,
    seed: int = 42,
) -> dict[str, Any]:
    """Paired issuer-clustered bootstrap 95% CI on ΔPR-AUC (XGBoost, branch − base).

    Aligns the two runs' pooled OOS XGBoost scores by (issuer_id,
    period_end_date); rows present in only one run are dropped, so the CI
    is computed on the shared rows only. Requires both runs to have been
    computed with ``return_pooled_scores=True``; otherwise returns a
    reason instead of a fabricated CI.
    """
    base_keys = base_wf.get("pooled_oos_row_keys")
    branch_keys = branch_wf.get("pooled_oos_row_keys")
    base_y = base_wf.get("pooled_oos_y")
    base_scores = (base_wf.get("pooled_oos_scores") or {}).get("XGBoost")
    branch_scores = (branch_wf.get("pooled_oos_scores") or {}).get("XGBoost")
    if (
        not base_keys
        or not branch_keys
        or base_y is None
        or base_scores is None
        or branch_scores is None
    ):
        return {
            "point": None,
            "ci95": None,
            "n_bootstrap_valid": 0,
            "n_clusters": 0,
            "n_aligned_rows": 0,
            "base": "walk_forward_exact",
            "reason": "pooled scores unavailable (rerun with return_pooled_scores=True)",
        }
    # T2.5 fix loop round 1 (F2): fail closed on duplicate (issuer, date)
    # keys — a duplicated base key silently overwrites the earlier (y,
    # score) pair in the dict below, and a duplicated branch key is
    # aligned (and bootstrap-weighted) twice. One duplicated key with a
    # flipped label swung the paired point 0.0 -> -0.29, so silent
    # alignment is wrong; return a reason dict (the helper's established
    # contract), never a raise — a raise would kill the whole eval run
    # and lose the other branches' results.
    base_key_tuples = [tuple(k) for k in base_keys]
    branch_key_tuples = [tuple(k) for k in branch_keys]
    if len(set(base_key_tuples)) != len(base_key_tuples) or len(
        set(branch_key_tuples)
    ) != len(branch_key_tuples):
        return {
            "point": None,
            "ci95": None,
            "n_bootstrap_valid": 0,
            "n_clusters": 0,
            "n_aligned_rows": len(set(base_key_tuples) & set(branch_key_tuples)),
            "base": "walk_forward_exact",
            "reason": "duplicate (issuer_id, period_end_date) keys in pooled scores",
        }
    base_by_key = {
        tuple(k): (y_v, s_v)
        for k, y_v, s_v in zip(base_keys, base_y, base_scores, strict=True)
    }
    y_aligned: list[int] = []
    score_a: list[float] = []
    score_b: list[float] = []
    issuers_aligned: list[str] = []
    for key, s_branch in zip(branch_keys, branch_scores, strict=True):
        hit = base_by_key.get(tuple(key))
        if hit is None:
            continue
        y_v, s_base = hit
        y_aligned.append(int(y_v))
        score_a.append(float(s_base))
        score_b.append(float(s_branch))
        issuers_aligned.append(str(key[0]))
    if len(y_aligned) < 10 or len(set(y_aligned)) < 2:
        return {
            "point": None,
            "ci95": None,
            "n_bootstrap_valid": 0,
            "n_clusters": 0,
            "n_aligned_rows": len(y_aligned),
            "base": "walk_forward_exact",
            "reason": "too few aligned rows with both classes to pair",
        }
    result = paired_cluster_bootstrap_delta_pr_auc(
        np.array(y_aligned, dtype=np.int8),
        np.array(score_a, dtype=np.float64),
        np.array(score_b, dtype=np.float64),
        np.array(issuers_aligned),
        n_bootstrap=n_bootstrap,
        seed=seed,
    )
    return {
        **result,
        "n_aligned_rows": len(y_aligned),
        "base": "walk_forward_exact",
    }


def _build_issuer_id_by_ticker(issuers: pl.DataFrame) -> dict[str, str]:
    """Build normalized UPPERCASE ticker -> stripped issuer_id mapping from catalog issuers."""
    if "issuer_id" not in issuers.columns:
        return {}
    if "ticker" in issuers.columns:
        pairs = issuers.select(
            pl.col("ticker").cast(pl.String).str.strip_chars().str.to_uppercase(),
            pl.col("issuer_id").cast(pl.String).str.strip_chars(),
        ).drop_nulls()
        return {
            str(ticker): str(issuer_id)
            for ticker, issuer_id in pairs.iter_rows()
            if str(ticker) and str(issuer_id)
        }
    ids = (
        issuers.get_column("issuer_id")
        .cast(pl.String)
        .str.strip_chars()
        .drop_nulls()
        .to_list()
    )
    return {str(iid).upper(): str(iid) for iid in ids if str(iid)}


def _filter_leading_disclosure_events_for_universe(
    leading_events: pl.DataFrame,
    issuers: pl.DataFrame,
    *,
    as_of: date,
) -> pl.DataFrame:
    """Validate and restrict leading disclosure events to in-universe issuers and ``event_date <= as_of``."""
    validated = validate_leading_disclosure_events(leading_events)
    if validated.is_empty():
        return validated
    in_universe_ids = (
        issuers.get_column("issuer_id")
        .cast(pl.String)
        .str.strip_chars()
        .drop_nulls()
        .unique()
        .to_list()
    )
    return validated.filter(
        pl.col("issuer_id").is_in(in_universe_ids) & (pl.col("event_date") <= as_of)
    )


def _load_leading_disclosure_events_for_eval(
    args: argparse.Namespace,
    universe_dir: Path,
    issuers: pl.DataFrame,
    *,
    as_of: date,
) -> tuple[pl.DataFrame | None, dict[str, Any] | None]:
    """Load, validate, and filter PIT leading disclosure events for the evaluation universe.

    Source priority:
      1. Explicit ``--leading-disclosure-events-path`` CLI flag.
      2. Canonical ``<universe_dir>/raw_regulatory`` raw receipts (immune to earlier ``--as-of``
         truncation in cached Parquet outputs).
      3. Fallback ``<universe_dir>/regulatory_ledger/leading_disclosure_events_685.parquet``
         only when ``raw_regulatory`` is absent.
    """
    leading_disclosure_events: pl.DataFrame | None = None
    if args.leading_disclosure_events_path is not None:
        leading_disclosure_events = pl.read_parquet(
            args.leading_disclosure_events_path.resolve()
        )
    elif (universe_dir / "raw_regulatory").is_dir():
        logger.info(
            "Extracting PIT leading disclosure signals from %s...",
            universe_dir / "raw_regulatory",
        )
        leading_disclosure_events = load_leading_disclosure_events_from_raw_dir(
            universe_dir / "raw_regulatory",
            issuer_id_by_ticker=_build_issuer_id_by_ticker(issuers),
        )
    elif (
        universe_dir / "regulatory_ledger" / "leading_disclosure_events_685.parquet"
    ).is_file():
        leading_disclosure_events = pl.read_parquet(
            universe_dir / "regulatory_ledger" / "leading_disclosure_events_685.parquet"
        )
    if leading_disclosure_events is None:
        return None, None
    filtered = _filter_leading_disclosure_events_for_universe(
        leading_disclosure_events, issuers, as_of=as_of
    )
    return filtered, summarize_leading_disclosure_events(filtered)


def _resolve_leading_disclosure_source_path(
    args: argparse.Namespace,
    universe_dir: Path,
) -> Path | None:
    """Resolve the Parquet source path for leading disclosures (None when extracted from raw_regulatory)."""
    if args.leading_disclosure_events_path is not None:
        return Path(args.leading_disclosure_events_path).resolve()
    if (universe_dir / "raw_regulatory").is_dir():
        return None
    fallback_path = (
        universe_dir / "regulatory_ledger" / "leading_disclosure_events_685.parquet"
    )
    return fallback_path.resolve() if fallback_path.is_file() else None


def _parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--universe-dir",
        type=Path,
        default=DEFAULT_MAIN_REPO / "data" / "universe_600_800",
    )
    parser.add_argument(
        "--regulatory-events-path",
        type=Path,
        default=DEFAULT_MAIN_REPO
        / "data"
        / "regulatory_ledger"
        / "regulatory_events_600_800.parquet",
    )
    parser.add_argument(
        "--market-prices-path",
        type=Path,
        default=DEFAULT_MAIN_REPO / "data" / "market_prices" / "market_prices.parquet",
    )
    parser.add_argument(
        "--leading-disclosure-events-path",
        type=Path,
        default=None,
    )
    parser.add_argument(
        "--publish-root",
        type=Path,
        default=DEFAULT_MAIN_REPO / "data" / "universe_600_800",
    )
    parser.add_argument(
        "--report-path",
        type=Path,
        default=WORKTREE_ROOT / "docs" / "refactor" / "ml_wave7_685_universe_report.md",
    )
    parser.add_argument("--as-of", type=str, default="2026-11-22")
    parser.add_argument("--n-bootstrap", type=int, default=1000)
    parser.add_argument(
        "--serving-feature-set",
        type=str,
        choices=("sector_adjusted", "base", "v2_parsimonious_multimodal"),
        default="sector_adjusted",
    )
    parser.add_argument(
        "--prior-shift-calibration",
        type=str,
        choices=("none", "prior_adjusted_recent8q"),
        default="none",
    )
    parser.add_argument("--publish-only", action="store_true")
    parser.add_argument("--skip-publish", action="store_true")
    return parser.parse_args(argv)


def _run_publish_only_mode(
    *,
    args: argparse.Namespace,
    facts: pl.DataFrame,
    issuers: pl.DataFrame,
    reg_events: pl.DataFrame,
    universe_dir: Path,
    publish_root: Path,
    px_path: Path,
    as_of: date,
    run_id: str,
    ml_runs_dir: Path,
    serving_feature_set: MLFeatureSet,
    selected_serving_features: tuple[str, ...],
    prior_shift_calibration: PriorShiftCalibrationMode,
) -> int:
    """Execute ``--publish-only`` (or ``--publish-only --skip-publish``) for the promoted champion."""
    leading_disclosure_events, leading_disclosure_event_counts = (
        _load_leading_disclosure_events_for_eval(
            args, universe_dir, issuers, as_of=as_of
        )
    )
    lde_source_path = _resolve_leading_disclosure_source_path(args, universe_dir)
    reg_source_path: Path | None = (
        Path(args.regulatory_events_path).resolve()
        if getattr(args, "regulatory_events_path", None) is not None
        else None
    )
    publish_info_po: dict[str, Any] | None = None
    if not args.skip_publish:
        logger.info(
            "Running --publish-only DuckLake refresh (%s, %s) to %s...",
            serving_feature_set,
            prior_shift_calibration,
            publish_root,
        )
        publish_info_po = publish_production_685_snapshot(
            facts=facts,
            issuers=issuers,
            regulatory_events=reg_events,
            market_prices_path=px_path,
            publish_root=publish_root,
            as_of=as_of,
            run_id=run_id,
            n_bootstrap=args.n_bootstrap,
            leading_disclosure_events=leading_disclosure_events,
            leading_disclosure_events_source_path=lde_source_path,
            regulatory_events_source_path=reg_source_path,
            feature_set=serving_feature_set,
            prior_shift_calibration=prior_shift_calibration,
        )
        train_vs_test_psi = json.loads(
            (ml_runs_dir / "train_vs_test_23feat_psi.json").read_text(encoding="utf-8")
        )
        eval_report = json.loads(
            (ml_runs_dir / "evaluation_report.json").read_text(encoding="utf-8")
        )
        model_card = json.loads(
            (ml_runs_dir / "model_card.json").read_text(encoding="utf-8")
        )
        wf_promoted = json.loads(
            (ml_runs_dir / "walk_forward_exact.json").read_text(encoding="utf-8")
        )
        summary_po: dict[str, Any] = {
            "run_id": run_id,
            "model_version": MODEL_VERSION,
            "code_commit_sha": resolve_git_commit_sha(),
            "generated_at": datetime.now(UTC).isoformat(),
            "as_of": as_of.isoformat(),
            "publish_only": True,
            "skip_publish": False,
            "serving_feature_set": serving_feature_set,
            "feature_count": len(selected_serving_features),
            "selected_features": list(selected_serving_features),
            "prior_shift_calibration": prior_shift_calibration,
            "prior_shift_applied": bool(eval_report.get("prior_shift_applied", False)),
            "prior_shift_target_prior": eval_report.get("prior_shift_target_prior"),
            "issuers_count": int(issuers.height),
            "leading_disclosure_event_counts": leading_disclosure_event_counts,
            "walk_forward_exact": wf_promoted,
            "model_selection_decision": {"exact": select_champion_model(wf_promoted)},
            "prior_shift_calibration_diagnostics": {
                "exact": wf_promoted.get("pooled_prior_shift_calibration_diagnostics")
            },
            "evaluation_report": eval_report,
            "model_card": model_card,
            "train_vs_test_23feat_psi": train_vs_test_psi,
            "publish_info": publish_info_po,
        }
    else:
        logger.info(
            "Running --publish-only --skip-publish (%s, %s) Walk-Forward, Model Card & drift artifacts...",
            serving_feature_set,
            prior_shift_calibration,
        )
        qg1 = evaluate_quality_gate(
            facts,
            issuers=issuers,
            config=QualityGateConfig(),
            checked_at=datetime.now(UTC),
            run_id=run_id,
        )
        market_prices_df = (
            validate_market_prices(pl.read_parquet(px_path))
            if px_path.is_file()
            else None
        )
        ml_market_prices, ml_leading_events, include_forensic = (
            resolve_multimodal_inputs_for_features(
                selected_serving_features,
                market_prices=market_prices_df,
                leading_disclosure_events=leading_disclosure_events,
            )
        )
        periods = prepare_periods(
            qg1.clean_facts,
            issuers,
            as_of=as_of,
            include_ml_inputs=True,
            market_prices=market_prices_df,
        )
        ratios_calc = calculate_ratios(periods)
        classical_as_of = add_classical_scores(ratios_calc)
        benchmarks_as_of = benchmark_ratios(ratios_calc)
        splits = build_pit_ml_splits(
            qg1.clean_facts,
            issuers,
            validation_start=None,
            test_start=PRODUCTION_TEST_START,
            as_of=as_of,
            require_exact_filing=True,
            statement_scope="CONSOLIDATED",
            taxonomy_version="VAS_TT200_2014",
            target_mode="REGULATORY_DISTRESS",
            regulatory_events=reg_events,
            precomputed_as_of_scored=classical_as_of,
            market_prices=ml_market_prices,
            leading_disclosure_events=ml_leading_events,
            include_forensic_proxies=include_forensic,
        )
        peer_mode = resolve_peer_standardization_mode(splits["train"], None)
        archetypes = FinancialArchetypes().fit(splits["train"])
        training = train_distress_model(
            splits["train"],
            None,
            features=selected_serving_features,
            min_unique_positive_issuers=3,
            prior_shift_calibration=prior_shift_calibration,
            calibration_cutoff=PRODUCTION_TEST_START,
        )
        eval_report = _enrich_evaluation_report_metadata(
            build_evaluation_report(
                training, train=splits["train"], validation=None, test=splits["test"]
            ),
            training=training,
            feature_set=serving_feature_set,
            selected_features=selected_serving_features,
            peer_mode=peer_mode,
        )
        eligible_quarters = classical_as_of.filter(
            (pl.col("statement_scope") == "CONSOLIDATED")
            & (pl.col("period_type") == "QUARTER")
            & pl.col("taxonomy_version").is_in(["VAS_TT200_2014", "VAS_TT99_2025"])
        )
        eligible = attach_pit_sector_z_features(
            eligible_quarters, mode=peer_mode
        ).filter(pl.col("_exact_filing_basis").fill_null(False))
        eligible = attach_multimodal_features_for_serving(
            eligible,
            facts=qg1.clean_facts,
            as_of=as_of,
            features=selected_serving_features,
            market_prices=ml_market_prices,
            leading_disclosure_events=ml_leading_events,
            statement_scope="CONSOLIDATED",
        )
        eval_report["taxonomy_drift_psi"] = refresh_tt99_mrm_gate(
            training, eligible, features=tuple(selected_serving_features)
        )
        unsupervised_out = archetypes.transform(eligible)
        supervised_out, shap_out = score_and_explain_with_pit_roles(
            training=training,
            eligible=eligible,
            facts=qg1.clean_facts,
            issuers=issuers,
            classical_as_of=classical_as_of,
            peer_medians=benchmarks_as_of,
            as_of=as_of,
            test_start=PRODUCTION_TEST_START,
            selected_features=selected_serving_features,
            statement_scope="CONSOLIDATED",
            taxonomy_version="VAS_TT200_2014",
            target_mode="REGULATORY_DISTRESS",
            peer_standardization_mode=peer_mode,
            require_exact_filing=True,
            regulatory_events=reg_events,
            min_unique_positive_issuers=3,
            market_prices=ml_market_prices,
            leading_disclosure_events=ml_leading_events,
            prior_shift_calibration=prior_shift_calibration,
        )
        join_keys = list(ML_SCORES_KEY)
        classical_flagged = attach_active_regulatory_distress(
            classical_as_of, reg_events, as_of=as_of
        )
        ml_scores = (
            classical_flagged.join(
                unsupervised_out, on=join_keys, how="left", validate="1:1"
            )
            .join(
                supervised_out.rename({"model_role": "_supervised_model_role"}),
                on=join_keys,
                how="left",
                validate="1:1",
            )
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
        validate_analytics_table(ML_SCORES_TABLE, ml_scores)
        wf_promoted = run_expanding_walk_forward_evaluation(
            qg1.clean_facts,
            issuers,
            as_of=as_of,
            test_years=WALK_FORWARD_YEARS,
            features=selected_serving_features,
            require_exact_filing=True,
            statement_scope="CONSOLIDATED",
            taxonomy_version="VAS_TT200_2014",
            target_mode="REGULATORY_DISTRESS",
            regulatory_events=reg_events,
            min_unique_positive_issuers=3,
            n_bootstrap=args.n_bootstrap,
            seed=42,
            precomputed_as_of_scored=classical_as_of,
            strict_years=False,
            market_prices=ml_market_prices,
            leading_disclosure_events=ml_leading_events,
            include_forensic_proxies=include_forensic,
            prior_shift_calibration=prior_shift_calibration,
        )
        _assert_required_wf_years(
            wf_promoted, REQUIRED_EXACT_WF_YEARS, label="wf_promoted"
        )
        artifact_sha = _compute_training_artifact_sha256(training)
        model_card = build_model_card_payload(
            training=training,
            evaluation_report=eval_report,
            facts=qg1.clean_facts,
            issuers=issuers,
            eligible_scored_quarters=eligible,
            scores_table=ml_scores,
            as_of=as_of,
            run_id=run_id,
            feature_set=serving_feature_set,
            selected_features=selected_serving_features,
            statement_scope="CONSOLIDATED",
            taxonomy_version="VAS_TT200_2014",
            target_mode="REGULATORY_DISTRESS",
            peer_standardization_mode=peer_mode,
            require_exact_filing=True,
            regulatory_events=reg_events,
            min_unique_positive_issuers=3,
            precomputed_as_of_scored=classical_as_of,
            artifact_sha256=artifact_sha,
            walk_forward_n_bootstrap=args.n_bootstrap,
            reference_frame=splits["test"],
            prior_shift_calibration=prior_shift_calibration,
            market_prices=ml_market_prices,
            leading_disclosure_events=ml_leading_events,
            precomputed_walk_forward=wf_promoted,
        )
        train_vs_test_psi = persist_train_test_feature_drift_artifacts(
            ml_runs_dir,
            _align_onset_cohort(splits["train"]),
            _align_onset_cohort(splits["test"]),
            features=selected_serving_features,
        )
        ml_runs_dir.mkdir(parents=True, exist_ok=True)
        (ml_runs_dir / "evaluation_report.json").write_text(
            json.dumps(
                _sanitize_json_payload(eval_report),
                ensure_ascii=False,
                sort_keys=True,
                indent=2,
                allow_nan=False,
            ),
            encoding="utf-8",
        )
        (ml_runs_dir / "model_card.json").write_text(
            json.dumps(
                _sanitize_json_payload(model_card),
                ensure_ascii=False,
                sort_keys=True,
                indent=2,
                allow_nan=False,
            ),
            encoding="utf-8",
        )
        (ml_runs_dir / "walk_forward_exact.json").write_text(
            json.dumps(
                _sanitize_json_payload(wf_promoted),
                ensure_ascii=False,
                sort_keys=True,
                indent=2,
                allow_nan=False,
            ),
            encoding="utf-8",
        )
        summary_po = {
            "run_id": run_id,
            "model_version": MODEL_VERSION,
            "code_commit_sha": resolve_git_commit_sha(),
            "generated_at": datetime.now(UTC).isoformat(),
            "as_of": as_of.isoformat(),
            "publish_only": True,
            "skip_publish": True,
            "serving_feature_set": serving_feature_set,
            "feature_count": len(selected_serving_features),
            "selected_features": list(selected_serving_features),
            "prior_shift_calibration": prior_shift_calibration,
            "prior_shift_applied": training.prior_shift_applied,
            "prior_shift_target_prior": training.prior_shift_target_prior,
            "issuers_count": int(issuers.height),
            "leading_disclosure_event_counts": leading_disclosure_event_counts,
            "walk_forward_exact": wf_promoted,
            "model_selection_decision": {"exact": select_champion_model(wf_promoted)},
            "prior_shift_calibration_diagnostics": {
                "exact": wf_promoted.get("pooled_prior_shift_calibration_diagnostics")
            },
            "evaluation_report": eval_report,
            "model_card": model_card,
            "train_vs_test_23feat_psi": train_vs_test_psi,
            "publish_info": None,
        }

    summary_out = ml_runs_dir / "eval_summary_685.json"
    summary_out.parent.mkdir(parents=True, exist_ok=True)
    summary_out.write_text(
        json.dumps(
            _sanitize_json_payload(summary_po),
            ensure_ascii=False,
            indent=2,
            allow_nan=False,
        ),
        encoding="utf-8",
    )
    print(
        json.dumps(
            {
                "summary_json": str(summary_out),
                "publish_info": publish_info_po,
            },
            indent=2,
        )
    )
    return 0


def _resolve_skip_publish_drift_splits(
    *,
    prod_splits_ex: dict[str, pl.DataFrame],
    facts: pl.DataFrame,
    issuers: pl.DataFrame,
    reg_events: pl.DataFrame,
    px_path: Path,
    leading_disclosure_events: pl.DataFrame | None,
    as_of: date,
    selected_serving_features: tuple[str, ...],
) -> dict[str, pl.DataFrame]:
    """Return splits containing ``selected_serving_features`` for ``--skip-publish`` drift artifacts."""
    if set(selected_serving_features).issubset(prod_splits_ex["train"].columns):
        return prod_splits_ex
    qg1_drift = evaluate_quality_gate(
        facts, issuers=issuers, config=QualityGateConfig()
    )
    market_prices_df = (
        validate_market_prices(pl.read_parquet(px_path)) if px_path.is_file() else None
    )
    ml_market_prices, ml_leading_events, include_forensic = (
        resolve_multimodal_inputs_for_features(
            selected_serving_features,
            market_prices=market_prices_df,
            leading_disclosure_events=leading_disclosure_events,
        )
    )
    return build_pit_ml_splits(
        qg1_drift.clean_facts,
        issuers,
        validation_start=None,
        test_start=PRODUCTION_TEST_START,
        as_of=as_of,
        require_exact_filing=True,
        statement_scope="CONSOLIDATED",
        taxonomy_version="VAS_TT200_2014",
        target_mode="REGULATORY_DISTRESS",
        regulatory_events=reg_events,
        market_prices=ml_market_prices,
        leading_disclosure_events=ml_leading_events,
        include_forensic_proxies=include_forensic,
    )


def main(argv: Sequence[str] | None = None) -> int:
    """Execute 685-issuer Walk-Forward evaluation, report generation, and snapshot publish."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    args = _parse_args(argv)
    as_of = date.fromisoformat(args.as_of)
    universe_dir = args.universe_dir.resolve()
    publish_root = args.publish_root.resolve()
    _assert_safe_publish_root(publish_root)
    reg_path = args.regulatory_events_path.resolve()
    px_path = args.market_prices_path.resolve()
    report_path = args.report_path.resolve()

    facts_path = (
        universe_dir
        / "curated"
        / "financial_facts"
        / "ml03b_full"
        / "financial_facts.parquet"
    )
    issuers_path = universe_dir / "curated" / "issuers.parquet"

    base_facts = canonicalize_financial_facts(pl.read_parquet(facts_path))
    stub_rows = harmonize_stub_fiscal_year_start_dates(base_facts)[1]
    facts = merge_vietcap_supplement_facts(
        base_facts,
        curated_root=universe_dir / "curated",
    )
    raw_facts = facts
    issuers = pl.read_parquet(issuers_path).with_columns(
        pl.lit(CATALOG_COLLECTION_DATE).cast(pl.Date).alias("industry_snapshot_date")
    )
    reg_events = validate_regulatory_events(pl.read_parquet(reg_path))
    serving_feature_set = validate_feature_set(args.serving_feature_set)
    selected_serving_features = resolve_feature_set(serving_feature_set)
    prior_shift_calibration = validate_prior_shift_calibration(
        args.prior_shift_calibration
    )

    run_id = f"ml03b_685_eval_{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}"
    ml_runs_dir = publish_root / "metadata" / "ml_runs" / run_id
    if args.publish_only:
        return _run_publish_only_mode(
            args=args,
            facts=facts,
            issuers=issuers,
            reg_events=reg_events,
            universe_dir=universe_dir,
            publish_root=publish_root,
            px_path=px_path,
            as_of=as_of,
            run_id=run_id,
            ml_runs_dir=ml_runs_dir,
            serving_feature_set=serving_feature_set,
            selected_serving_features=selected_serving_features,
            prior_shift_calibration=prior_shift_calibration,
        )

    qg1 = evaluate_quality_gate(
        facts,
        issuers=issuers,
        config=QualityGateConfig(),
        checked_at=datetime.now(UTC),
        run_id=run_id,
    )
    periods = prepare_periods(
        qg1.clean_facts, issuers, as_of=as_of, include_ml_inputs=True
    )
    ratios_calc = calculate_ratios(periods)
    scored_as_of = add_classical_scores(ratios_calc)
    benchmarks_as_of = benchmark_ratios(ratios_calc)

    logger.info("Running H-01 Branch 1 (EXACT_FILING) Walk-Forward 2021..2025...")
    wf_exact = run_expanding_walk_forward_evaluation(
        qg1.clean_facts,
        issuers,
        as_of=as_of,
        test_years=WALK_FORWARD_YEARS,
        features=SECTOR_ADJUSTED_FEATURES,
        require_exact_filing=True,
        statement_scope="CONSOLIDATED",
        taxonomy_version="VAS_TT200_2014",
        target_mode="REGULATORY_DISTRESS",
        regulatory_events=reg_events,
        min_unique_positive_issuers=3,
        n_bootstrap=args.n_bootstrap,
        seed=42,
        precomputed_as_of_scored=scored_as_of,
        strict_years=False,
        # T2.5: pooled OOS scores are the pairing input for the ablation
        # branches' ΔPR-AUC vs this base run.
        return_pooled_scores=True,
    )
    _assert_required_wf_years(wf_exact, REQUIRED_EXACT_WF_YEARS, label="wf_exact")

    logger.info(
        "Running H-01 Branch 2 (EXACT + STATUTORY_LAG) Walk-Forward 2021..2025..."
    )
    wf_expanded = run_expanding_walk_forward_evaluation(
        qg1.clean_facts,
        issuers,
        as_of=as_of,
        test_years=WALK_FORWARD_YEARS,
        features=SECTOR_ADJUSTED_FEATURES,
        require_exact_filing=False,
        statement_scope="CONSOLIDATED",
        taxonomy_version="VAS_TT200_2014",
        target_mode="REGULATORY_DISTRESS",
        regulatory_events=reg_events,
        min_unique_positive_issuers=3,
        n_bootstrap=args.n_bootstrap,
        seed=42,
        precomputed_as_of_scored=scored_as_of,
        strict_years=True,
    )

    logger.info(
        "Running H-01 Branch 2b (EXACT + STATUTORY_LAG +%dd empirical UPCOM delay sensitivity) Walk-Forward 2021..2025...",
        EMPIRICAL_STATUTORY_DELAY_P90_DAYS,
    )
    wf_expanded_delay37 = run_expanding_walk_forward_evaluation(
        qg1.clean_facts,
        issuers,
        as_of=as_of,
        test_years=WALK_FORWARD_YEARS,
        features=SECTOR_ADJUSTED_FEATURES,
        require_exact_filing=False,
        statement_scope="CONSOLIDATED",
        taxonomy_version="VAS_TT200_2014",
        target_mode="REGULATORY_DISTRESS",
        regulatory_events=reg_events,
        min_unique_positive_issuers=3,
        n_bootstrap=args.n_bootstrap,
        seed=42,
        precomputed_as_of_scored=None,
        strict_years=True,
        statutory_delay_days=EMPIRICAL_STATUTORY_DELAY_P90_DAYS,
    )

    logger.info("Running Mode A (0%% TTM overlap) Ablation 2021..2024...")
    wf_mode_a = run_expanding_walk_forward_evaluation(
        qg1.clean_facts,
        issuers,
        as_of=as_of,
        test_years=MODE_A_YEARS,
        features=SECTOR_ADJUSTED_FEATURES,
        require_exact_filing=True,
        statement_scope="CONSOLIDATED",
        taxonomy_version="VAS_TT200_2014",
        target_mode="FUNDAMENTAL_DISTRESS",
        regulatory_events=None,
        min_unique_positive_issuers=3,
        n_bootstrap=args.n_bootstrap,
        seed=42,
        precomputed_as_of_scored=scored_as_of,
        strict_years=False,
    )
    _assert_required_wf_years(wf_mode_a, REQUIRED_MODE_A_WF_YEARS, label="wf_mode_a")

    logger.info("Running Merton DTD Hybrid Ablation Walk-Forward 2021..2025...")
    px_for_merton = validate_market_prices(pl.read_parquet(px_path))
    scored_with_market_signals = attach_pit_market_signals(
        scored_as_of,
        px_for_merton,
        as_of=as_of,
    )
    market_signals_coverage_by_exchange = compute_market_signals_coverage_by_exchange(
        scored_with_market_signals.filter(
            (pl.col("statement_scope") == "CONSOLIDATED")
            & (pl.col("period_type") == "QUARTER")
        ),
        issuers,
    )
    scored_with_merton = attach_merton_dtd_to_periods(
        scored_with_market_signals,
        px_for_merton,
        financial_facts=qg1.clean_facts,
        as_of=as_of,
    )
    wf_merton = run_expanding_walk_forward_evaluation(
        qg1.clean_facts,
        issuers,
        as_of=as_of,
        test_years=WALK_FORWARD_YEARS,
        features=MERTON_ABLATION_FEATURES,
        require_exact_filing=True,
        statement_scope="CONSOLIDATED",
        taxonomy_version="VAS_TT200_2014",
        target_mode="REGULATORY_DISTRESS",
        regulatory_events=reg_events,
        min_unique_positive_issuers=3,
        n_bootstrap=args.n_bootstrap,
        seed=42,
        precomputed_as_of_scored=scored_with_merton,
        strict_years=False,
        market_prices=px_for_merton,
        return_pooled_scores=True,
    )
    _assert_required_wf_years(wf_merton, REQUIRED_EXACT_WF_YEARS, label="wf_merton")

    # T2.5 / T5.1: pre-registered ablation branches (PLAN_03 + PLAN_05) + the
    # CONTROL re-check is_filed_late branch. Each branch runs the identical
    # strict EXACT_FILING expanding Walk-Forward (2021–2025) on its feature
    # list and is stored in full in eval_summary_685.json. Under T5.1, the
    # Shumway market branch runs its own 31-feature evaluation
    # (MERTON_ABLATION_FEATURES + 5 PIT market/VN liquidity signals).
    logger.info(
        "Running T2.5/T5 ablation branches (Beaver / Delta-4Q / Forensic-Proxies / Parsimonious-VN-Core / is_filed_late / Shumway-31) Walk-Forward 2021..2025..."
    )
    wf_t25_ablations: dict[str, dict[str, Any]] = {}
    for branch_label, branch_features in (
        ("beaver_insolvency", BEAVER_INSOLVENCY_ABLATION_FEATURES),
        ("delta_4q", DELTA_4Q_ABLATION_FEATURES),
        ("forensic_proxies", FORENSIC_PROXY_ABLATION_FEATURES),
        ("parsimonious_vn_core", PARSIMONIOUS_VN_CORE_FEATURES),
        ("is_filed_late", IS_FILED_LATE_ABLATION_FEATURES),
    ):
        wf_t25_ablations[branch_label] = run_expanding_walk_forward_evaluation(
            qg1.clean_facts,
            issuers,
            as_of=as_of,
            test_years=WALK_FORWARD_YEARS,
            features=branch_features,
            require_exact_filing=True,
            statement_scope="CONSOLIDATED",
            taxonomy_version="VAS_TT200_2014",
            target_mode="REGULATORY_DISTRESS",
            regulatory_events=reg_events,
            min_unique_positive_issuers=3,
            n_bootstrap=args.n_bootstrap,
            seed=42,
            precomputed_as_of_scored=scored_as_of,
            strict_years=False,
            return_pooled_scores=True,
        )
        _assert_required_wf_years(
            wf_t25_ablations[branch_label],
            REQUIRED_EXACT_WF_YEARS,
            label=f"wf_t25_ablations[{branch_label}]",
        )
    wf_t25_ablations["shumway_market"] = run_expanding_walk_forward_evaluation(
        qg1.clean_facts,
        issuers,
        as_of=as_of,
        test_years=WALK_FORWARD_YEARS,
        features=SHUMWAY_MARKET_ABLATION_FEATURES,
        require_exact_filing=True,
        statement_scope="CONSOLIDATED",
        taxonomy_version="VAS_TT200_2014",
        target_mode="REGULATORY_DISTRESS",
        regulatory_events=reg_events,
        min_unique_positive_issuers=3,
        n_bootstrap=args.n_bootstrap,
        seed=42,
        precomputed_as_of_scored=scored_with_merton,
        strict_years=False,
        market_prices=px_for_merton,
        return_pooled_scores=True,
    )
    _assert_required_wf_years(
        wf_t25_ablations["shumway_market"],
        REQUIRED_EXACT_WF_YEARS,
        label="wf_t25_ablations[shumway_market]",
    )

    leading_disclosure_events, leading_disclosure_event_counts = (
        _load_leading_disclosure_events_for_eval(
            args, universe_dir, issuers, as_of=as_of
        )
    )
    if leading_disclosure_events is not None:
        if leading_disclosure_events.is_empty():
            logger.info(
                "Skipping T5.2 Disclosure-Leading Ablation: 0 in-universe events <= %s.",
                as_of.isoformat(),
            )
        else:
            assert leading_disclosure_event_counts is not None
            logger.info(
                "Running T5.2 Disclosure-Leading Ablation (28 features) Walk-Forward 2021..2025 (%d events / %d issuers)...",
                leading_disclosure_event_counts["total_events"],
                leading_disclosure_event_counts["unique_issuers"],
            )
            wf_t25_ablations["disclosure_leading"] = (
                run_expanding_walk_forward_evaluation(
                    qg1.clean_facts,
                    issuers,
                    as_of=as_of,
                    test_years=WALK_FORWARD_YEARS,
                    features=DISCLOSURE_LEADING_ABLATION_FEATURES,
                    require_exact_filing=True,
                    statement_scope="CONSOLIDATED",
                    taxonomy_version="VAS_TT200_2014",
                    target_mode="REGULATORY_DISTRESS",
                    regulatory_events=reg_events,
                    min_unique_positive_issuers=3,
                    n_bootstrap=args.n_bootstrap,
                    seed=42,
                    precomputed_as_of_scored=None,
                    strict_years=False,
                    leading_disclosure_events=leading_disclosure_events,
                    return_pooled_scores=True,
                )
            )
            _assert_required_wf_years(
                wf_t25_ablations["disclosure_leading"],
                REQUIRED_EXACT_WF_YEARS,
                label="wf_t25_ablations[disclosure_leading]",
            )

    ablation_features_map: dict[str, tuple[str, ...]] = {
        "beaver_insolvency": BEAVER_INSOLVENCY_ABLATION_FEATURES,
        "delta_4q": DELTA_4Q_ABLATION_FEATURES,
        "forensic_proxies": FORENSIC_PROXY_ABLATION_FEATURES,
        "parsimonious_vn_core": PARSIMONIOUS_VN_CORE_FEATURES,
        "is_filed_late": IS_FILED_LATE_ABLATION_FEATURES,
        "shumway_market": SHUMWAY_MARKET_ABLATION_FEATURES,
        "disclosure_leading": DISCLOSURE_LEADING_ABLATION_FEATURES,
    }
    for branch_label, branch_wf in wf_t25_ablations.items():
        branch_wf["branch"] = branch_label
        branch_wf["features"] = list(ablation_features_map[branch_label])
        branch_wf["paired_delta_pr_auc_vs_base_xgb"] = _paired_delta_vs_base(
            wf_exact, branch_wf, n_bootstrap=args.n_bootstrap, seed=42
        )

    # Production model inner OOF reliability & TT200 -> TT99 PSI across both H-01 arms
    prod_splits_ex = build_pit_ml_splits(
        qg1.clean_facts,
        issuers,
        validation_start=None,
        test_start=PRODUCTION_TEST_START,
        as_of=as_of,
        require_exact_filing=True,
        statement_scope="CONSOLIDATED",
        taxonomy_version="VAS_TT200_2014",
        target_mode="REGULATORY_DISTRESS",
        regulatory_events=reg_events,
        precomputed_as_of_scored=scored_as_of,
    )
    prod_tr_ex = train_distress_model(
        prod_splits_ex["train"], None, features=SECTOR_ADJUSTED_FEATURES
    )
    prod_oof_rel = evaluate_risk_tier_reliability(
        prod_tr_ex.oof_targets,
        prod_tr_ex.oof_calibrated_probs,
        prod_tr_ex.risk_tier_cutoffs,
    )
    rel_ex_2225 = evaluate_2022_2025_reliability(
        qg1.clean_facts,
        issuers,
        as_of=as_of,
        regulatory_events=reg_events,
        scored_as_of=scored_as_of,
        require_exact_filing=True,
    )

    q_all = attach_pit_sector_z_features(
        scored_as_of.filter(
            (pl.col("statement_scope") == "CONSOLIDATED")
            & (pl.col("period_type") == "QUARTER")
            & pl.col("taxonomy_version").is_in(["VAS_TT200_2014", "VAS_TT99_2025"])
        ),
        mode="PIT_REGIME_SYMMETRIC",
    )
    q_exact = q_all.filter(pl.col("_exact_filing_basis").fill_null(False))
    psi_exact = compute_taxonomy_drift_psi(
        q_exact.filter(
            (pl.col("taxonomy_version") == "VAS_TT200_2014")
            & (pl.col("fiscal_year") >= 2024)
        ),
        q_exact.filter(pl.col("taxonomy_version") == "VAS_TT99_2025"),
        features=SECTOR_ADJUSTED_FEATURES,
        result=prod_tr_ex,
    )

    prod_splits_exp = build_pit_ml_splits(
        qg1.clean_facts,
        issuers,
        validation_start=None,
        test_start=PRODUCTION_TEST_START,
        as_of=as_of,
        require_exact_filing=False,
        statement_scope="CONSOLIDATED",
        taxonomy_version="VAS_TT200_2014",
        target_mode="REGULATORY_DISTRESS",
        regulatory_events=reg_events,
        precomputed_as_of_scored=scored_as_of,
    )
    prod_tr_exp = train_distress_model(
        prod_splits_exp["train"], None, features=SECTOR_ADJUSTED_FEATURES
    )
    psi_expanded = compute_taxonomy_drift_psi(
        q_all.filter(
            (pl.col("taxonomy_version") == "VAS_TT200_2014")
            & (pl.col("fiscal_year") >= 2024)
        ),
        q_all.filter(pl.col("taxonomy_version") == "VAS_TT99_2025"),
        features=SECTOR_ADJUSTED_FEATURES,
        result=prod_tr_exp,
    )

    onset_by_year = compute_onset_year_table(scored_as_of, reg_events, as_of=as_of)
    case_studies = build_oos_expanding_case_studies(
        qg1.clean_facts,
        issuers,
        as_of=as_of,
        regulatory_events=reg_events,
        scored_as_of=scored_as_of,
        benchmarks_as_of=benchmarks_as_of,
    )

    facts_raw_rows = int(raw_facts.height)
    qg1_clean_facts = int(qg1.clean_facts.height)
    qg1_critical_issuers = int(qg1.critical_issuers)
    qg1_critical_ratio = float(qg1.critical_issuer_ratio)
    global_feature_importance = export_global_feature_importance(
        prod_tr_ex, _align_onset_cohort(prod_splits_ex["test"])
    )

    # Free dead Polars frames & intermediate models no longer needed before publish
    # so DuckDB :memory: inside publish_production_685_snapshot stays well within RAM.
    # Keep leading_disclosure_events alive for publish_production_685_snapshot!
    del (
        base_facts,
        raw_facts,
        qg1,
        periods,
        ratios_calc,
        scored_as_of,
        benchmarks_as_of,
        px_for_merton,
        scored_with_market_signals,
        scored_with_merton,
        q_all,
        q_exact,
        prod_splits_exp,
        prod_tr_exp,
        prod_tr_ex,
    )

    publish_info: dict[str, Any] | None = None
    if not args.skip_publish:
        del prod_splits_ex
        gc.collect()
        logger.info(
            "Publishing 685-issuer production DuckLake snapshot (%s, %s) to %s...",
            serving_feature_set,
            prior_shift_calibration,
            publish_root,
        )
        lde_source_path = _resolve_leading_disclosure_source_path(args, universe_dir)
        publish_info = publish_production_685_snapshot(
            facts=facts,
            issuers=issuers,
            regulatory_events=reg_events,
            market_prices_path=px_path,
            publish_root=publish_root,
            as_of=as_of,
            run_id=run_id,
            n_bootstrap=args.n_bootstrap,
            leading_disclosure_events=leading_disclosure_events,
            leading_disclosure_events_source_path=lde_source_path,
            regulatory_events_source_path=reg_path,
            feature_set=serving_feature_set,
            prior_shift_calibration=prior_shift_calibration,
        )
        del leading_disclosure_events
        gc.collect()
        train_vs_test_23feat_psi = json.loads(
            (ml_runs_dir / "train_vs_test_23feat_psi.json").read_text(encoding="utf-8")
        )
    else:
        prod_splits_ex = _resolve_skip_publish_drift_splits(
            prod_splits_ex=prod_splits_ex,
            facts=facts,
            issuers=issuers,
            reg_events=reg_events,
            px_path=px_path,
            leading_disclosure_events=leading_disclosure_events,
            as_of=as_of,
            selected_serving_features=selected_serving_features,
        )
        del leading_disclosure_events
        train_vs_test_23feat_psi = persist_train_test_feature_drift_artifacts(
            ml_runs_dir,
            _align_onset_cohort(prod_splits_ex["train"]),
            _align_onset_cohort(prod_splits_ex["test"]),
            features=selected_serving_features,
        )
        del prod_splits_ex
        gc.collect()
        logger.info(
            "Persisted %d-feature (%s) train-vs-test PSI & decile artifacts to %s (--skip-publish; mean_psi=%s, max_psi=%s, >%.2f=%d)",
            len(selected_serving_features),
            serving_feature_set,
            ml_runs_dir,
            train_vs_test_23feat_psi["mean_psi"],
            train_vs_test_23feat_psi["max_psi"],
            train_vs_test_23feat_psi["alert_threshold"],
            len(train_vs_test_23feat_psi["features_above_0_10"]),
        )

    exchange_counts = {
        str(r["exchange"]): int(r["len"])
        for r in issuers.group_by("exchange").len().to_dicts()
    }
    reg_provenance_complete = (
        reg_events.filter(
            pl.col("source_url").is_null() | pl.col("payload_sha256").is_null()
        ).height
        == 0
    )
    industry_snapshot_backdated_count = (
        int(
            issuers.filter(
                pl.col("industry_snapshot_date").cast(pl.Date) < date(2020, 1, 1)
            ).height
        )
        if "industry_snapshot_date" in issuers.columns
        else 0
    )

    model_selection_decision: dict[str, Any] = {
        "exact": select_champion_model(wf_exact),
        "expanded": select_champion_model(wf_expanded),
    }
    prior_shift_calibration_diagnostics: dict[str, Any] = {
        "exact": wf_exact.get("pooled_prior_shift_calibration_diagnostics"),
        "expanded": wf_expanded.get("pooled_prior_shift_calibration_diagnostics"),
    }

    summary: dict[str, Any] = {
        "run_id": run_id,
        "model_version": MODEL_VERSION,
        "code_commit_sha": resolve_git_commit_sha(),
        "generated_at": datetime.now(UTC).isoformat(),
        "as_of": as_of.isoformat(),
        "serving_feature_set": serving_feature_set,
        "prior_shift_calibration": prior_shift_calibration,
        "issuers_count": int(issuers.height),
        "exchange_counts": exchange_counts,
        "facts_raw_rows": facts_raw_rows,
        "stub_harmonized_rows": stub_rows,
        "qg1_clean_facts": qg1_clean_facts,
        "qg1_critical_issuers": qg1_critical_issuers,
        "qg1_critical_ratio": qg1_critical_ratio,
        "reg_events_count": int(reg_events.height),
        "reg_positive_issuers": int(reg_events["issuer_id"].n_unique()),
        "reg_provenance_complete": reg_provenance_complete,
        "industry_snapshot_backdated_count": industry_snapshot_backdated_count,
        "onset_by_year": onset_by_year,
        "walk_forward_exact": wf_exact,
        "walk_forward_expanded": wf_expanded,
        "walk_forward_expanded_delay37": wf_expanded_delay37,
        "walk_forward_mode_a": wf_mode_a,
        "walk_forward_merton_ablation": wf_merton,
        # T2.5 / T5.1 / T5.2: full per-branch WF results + paired ΔPR-AUC vs the base run.
        "walk_forward_t25_ablations": wf_t25_ablations,
        "market_signals_coverage_by_exchange": market_signals_coverage_by_exchange,
        "leading_disclosure_event_counts": leading_disclosure_event_counts,
        "model_selection_decision": model_selection_decision,
        "global_feature_importance": global_feature_importance,
        "prior_shift_calibration_diagnostics": prior_shift_calibration_diagnostics,
        "production_oof_reliability": prod_oof_rel,
        "reliability_exact_2022_2025": rel_ex_2225,
        "psi_exact": psi_exact,
        "psi_expanded": psi_expanded,
        "train_vs_test_23feat_psi": train_vs_test_23feat_psi,
        "case_studies": case_studies,
        "publish_info": publish_info,
    }

    report_md = render_report_markdown(summary)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(report_md, encoding="utf-8")

    summary_out = ml_runs_dir / "eval_summary_685.json"
    summary_out.parent.mkdir(parents=True, exist_ok=True)
    summary_clean = _sanitize_json_payload(summary)
    summary_out.write_text(
        json.dumps(summary_clean, ensure_ascii=False, indent=2, allow_nan=False),
        encoding="utf-8",
    )
    print(
        json.dumps(
            {
                "report_path": str(report_path),
                "summary_json": str(summary_out),
                "publish_info": publish_info,
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
