"""Partitioned Dagster software-defined assets and lakehouse maintenance job.

Verified Sources:
    - Dagster Official Documentation — Partitions, Backfills & Concurrency Pools:
      https://docs.dagster.io/guides/build/partitions-and-backfills/
      https://docs.dagster.io/guides/limit-concurrency
    - Budiu, M. et al. (2023). "DBSP: Automatic Incremental View Maintenance." PVLDB 16(7).
"""

import hashlib
import json
import os
import re
import subprocess
from collections.abc import Iterator, Mapping, Sequence
from collections.abc import Set as AbstractSet
from datetime import UTC, date, datetime, timedelta, timezone
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Literal, cast

import dagster as dg
import polars as pl
from dagster._core.storage.tags import BACKFILL_ID_TAG
from dagster._core.types.dagster_type import resolve_dagster_type

from finintel.domain.schemas import PeriodType, StatementScope
from finintel.exceptions import (
    ContractViolationError,
    CriticalDataQualityError,
    RateLimitOrCircuitOpenError,
    TransientSourceError,
)
from finintel.serving.observability import (
    SPAN_INGEST_FETCH,
    SPAN_STORAGE_PUBLISH,
    SPAN_TRANSFORM_INCREMENTAL,
    record_wap_publish,
    trace_span,
)
from finintel.ingestion.archive import RawArchive
from finintel.ingestion.disclosure_enricher import (
    DisclosureRecord,
    DisclosureSlot,
    enrich_fhsc_manifest_disclosures,
    merge_disclosure_records,
    parse_cafef_bctc_disclosures,
    parse_vietcap_iq_disclosures,
)
from finintel.normalization.archive import (
    NORMALIZATION_METADATA,
    normalize_archive_incremental,
)
from finintel.normalization.supplement_merge import merge_vietcap_supplement_facts
from finintel.orchestration.partitions import (
    CORPORATE_TICKERS,
    FHSC_API_POOL,
    PIPELINE_WRITE_POOL as PIPELINE_WRITE_POOL,
    PUBLIC_DISCLOSURE_POOL as PUBLIC_DISCLOSURE_POOL,
)
from finintel.orchestration.resources import (
    DisclosureFetcherResource,
    FinIntelPathsResource,
    StateStoreResource,
    StorageResource,
)
from finintel.pipeline.ingest import IngestHandler
from finintel.pipeline.normalize import DEFAULT_TAXONOMY_DIR
from finintel.pipeline.runner import (
    RunRequest,
    RunStatus,
    Stage,
    StepContext,
    StepStatus,
    TriggerMode,
)
from finintel.pipeline.state_store import StateStore
from finintel.ports.market_prices import validate_market_prices
from finintel.ports.regulatory import validate_regulatory_events
from finintel.quality.io import write_quarantine_forensics
from finintel.quality.rules import QualityGateConfig
from finintel.storage.schemas import (
    AUDIT_QUARANTINE_TABLE,
    BENCHMARKS_TABLE,
    ML_SCORES_TABLE,
    MODEL_CARD_META_TABLE,
    PIT_VALUATION_MART_TABLE,
    QUALITY_SUMMARY_TABLE,
    RATIOS_TABLE,
    RED_FLAGS_TABLE,
)
from finintel.storage.snapshot_publisher import TableInput
from finintel.transform import (
    MLTransformConfig,
    load_transform_state,
    run_blocking_publish_audits,
    run_incremental_analytics_transform,
)
from finintel.transform.incremental import (
    MLFeatureSet,
    PriorShiftCalibrationMode,
    write_ml_artifact_bundle,
)
from finintel.transform.publish_service import (
    PipelinePublishService,
    build_snapshot_id,
)

VN_TZ = timezone(timedelta(hours=7))
FHSC_BACKFILL_POLICY = dg.BackfillPolicy.multi_run(max_partitions_per_run=10)
DEFAULT_MAX_PARTITIONS_PER_RUN = 4
_NOTHING_DAGSTER_TYPE: dg.DagsterType = resolve_dagster_type(dg.Nothing)
_INFLIGHT_RUN_STATUSES = (
    dg.DagsterRunStatus.QUEUED,
    dg.DagsterRunStatus.NOT_STARTED,
    dg.DagsterRunStatus.STARTING,
    dg.DagsterRunStatus.STARTED,
)
MAX_PUBLISH_RETRY_ATTEMPTS = 3
_COOLDOWN_PROVIDER_KEYS = (
    "fhsc",
    "fhsc_oapi",
    "fhsc_cooldown:api.fiinquant.vn",
    "fhsc_cooldown:open-api.fhsc.com.vn",
    "api.fiinquant.vn",
    "open-api.fhsc.com.vn",
    "vietcap_iq",
    "iq.vietcap.com.vn",
    "cafef",
    "cafef.vn",
    "s.cafef.vn",
)


class FhscIngestConfig(dg.Config):
    """Runtime options for ``raw_fhsc_filings`` (sync vs backfill early-stop control)."""

    mode: str = "sync"
    period: str | None = None
    as_of_year: int | None = None
    incremental_lookback_years: int | None = None
    infer_calendar_schedule: bool | None = None
    default_statement_scope: str | None = None


class NormalizeAssetConfig(dg.Config):
    """Runtime options for ``normalized_financial_facts``."""

    source: str = "fhsc"
    period: str | None = None
    batch_issuers: int = 50


class PublishMartsConfig(dg.Config):
    """Runtime options for ``published_financial_marts``."""

    as_of: str | None = None
    facts_path: str | None = None
    source: str = "fhsc"
    ml_enabled: bool = False
    ml_mode: str = "incremental_score"
    ml_model_dir: str | None = None
    ml_model_run_id: str | None = None
    ml_validation_start: str | None = None
    ml_test_start: str | None = None
    ml_approved_target: bool = False
    ml_feature_set: str = "sector_adjusted"
    ml_prior_shift_calibration: str = "none"
    target_mode: str = "FUNDAMENTAL_DISTRESS"
    regulatory_events_path: str | None = None
    leading_disclosure_events_path: str | None = None
    max_critical_issuer_ratio: float | None = None


_GIT_SHA_CACHE: dict[str, str | None] = {}


def _resolve_git_commit_sha(project_root: Path) -> str | None:
    """Resolve current git commit SHA from env or local repo (cached per root)."""
    env_sha = os.getenv("FININTEL_GIT_COMMIT_SHA")
    if env_sha and env_sha.strip():
        return env_sha.strip()[:40]
    key = str(project_root.resolve())
    if key in _GIT_SHA_CACHE:
        return _GIT_SHA_CACHE[key]
    resolved: str | None = None
    try:
        proc = subprocess.run(
            ["git", "rev-parse", "--short=12", "HEAD"],
            cwd=key,
            capture_output=True,
            text=True,
            timeout=2.0,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            resolved = proc.stdout.strip()[:40]
    except OSError:
        resolved = None
    _GIT_SHA_CACHE[key] = resolved
    return resolved


def _snapshot_id_for_run(run_id: str) -> str:
    safe = re.sub(r"[^A-Za-z0-9_-]", "", run_id)[:18] or "run"
    digest = hashlib.sha256(run_id.encode("utf-8")).hexdigest()[:8]
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    return f"snap_{stamp}_{safe}_{digest}"


def _allocate_pipeline_run_id(state_store: StateStore, dagster_run_id: str) -> str:
    """Return a unique ``pipeline_runs.run_id`` even when Dagster retries a step."""
    if state_store.get_run(dagster_run_id) is None:
        return dagster_run_id
    attempt = 1
    while True:
        candidate = f"{dagster_run_id}_r{attempt}"
        if state_store.get_run(candidate) is None:
            return candidate
        attempt += 1


def _load_manifest_period_end_dates(
    state: StateStore, target_tickers: Sequence[str]
) -> dict[DisclosureSlot, date]:
    if not target_tickers:
        return {}
    result: dict[DisclosureSlot, date] = {}
    try:
        rows = state.list_manifest_period_end_dates(target_tickers)
        for row in rows:
            try:
                scope = StatementScope(str(row["statement_scope"]))
                ptype = PeriodType(str(row["period_type"]))
                if scope == StatementScope.UNKNOWN or ptype == PeriodType.SEMI_ANNUAL:
                    continue
                fq_raw = row.get("fiscal_quarter")
                slot: DisclosureSlot = (
                    str(row["ticker_at_filing"]),
                    ptype,
                    int(str(row["fiscal_year"])),
                    int(str(fq_raw)) if fq_raw is not None else None,
                    scope,
                )
                result[slot] = date.fromisoformat(str(row["period_end_date"]))
            except (ValueError, TypeError):
                continue
    except Exception as exc:
        if StateStore.is_db_error(exc):
            return {}
        raise
    return result


def _is_valid_full_normalize_batch(candidate: Path, *, source: str) -> bool:
    facts = candidate / "financial_facts.parquet"
    unmapped = candidate / "unmapped_metrics.parquet"
    meta_path = candidate / NORMALIZATION_METADATA
    if not (facts.is_file() and unmapped.is_file() and meta_path.is_file()):
        return False
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return (
        isinstance(meta, dict)
        and meta.get("source") == source
        and meta.get("full_history") is True
        and isinstance(meta.get("taxonomy_sha256"), str)
        and isinstance(meta.get("issuer_filings"), dict)
    )


def _find_latest_full_normalize_batch(
    state: StateStore,
    parent: Path,
    *,
    source: str,
    exclude_run_id: str | None = None,
) -> Path | None:
    """Find newest full-history normalization batch for incremental early cutoff."""
    if not parent.is_dir():
        return None
    try:
        for run_id, _ in state.completed_normalizations(source):
            if exclude_run_id is not None and run_id == exclude_run_id:
                continue
            candidate = parent / run_id
            if _is_valid_full_normalize_batch(candidate, source=source):
                return candidate
    except Exception as exc:
        if not StateStore.is_db_error(exc):
            raise

    candidates: list[tuple[int, str, Path]] = []
    for entry in parent.iterdir():
        if (
            not entry.is_dir()
            or entry.is_symlink()
            or entry.name.startswith(".")
            or (exclude_run_id is not None and entry.name == exclude_run_id)
        ):
            continue
        if _is_valid_full_normalize_batch(entry, source=source):
            try:
                mtime_ns = entry.stat().st_mtime_ns
            except OSError:
                continue
            candidates.append((mtime_ns, entry.name, entry))
    if not candidates:
        return None
    candidates.sort(key=lambda item: (item[0], item[1]), reverse=True)
    return candidates[0][2]


def _resolve_facts_path_for_publish(
    *,
    paths: FinIntelPathsResource,
    state_store: StateStore,
    config: PublishMartsConfig,
    dagster_run_id: str,
) -> Path:
    if config.facts_path is not None:
        explicit = Path(config.facts_path)
        resolved = (
            explicit
            if explicit.is_absolute()
            else paths.resolved_project_root() / explicit
        ).resolve()
        if not resolved.is_file():
            raise ContractViolationError(
                f"Configured facts_path does not exist: {resolved}"
            )
        return resolved

    curated = paths.resolved_curated_root()
    batches_parent = curated / "financial_facts"
    same_run = batches_parent / dagster_run_id / "financial_facts.parquet"
    if same_run.is_file():
        return same_run.resolve()

    latest_batch = _find_latest_full_normalize_batch(
        state_store, batches_parent, source=config.source
    )
    if latest_batch is not None:
        return (latest_batch / "financial_facts.parquet").resolve()

    compat_fallback = curated / "financial_facts.parquet"
    if compat_fallback.is_file():
        return compat_fallback.resolve()

    raise ContractViolationError(
        "No normalized financial_facts.parquet batch is available for publication."
    )


def _resolve_as_of_date(
    config: PublishMartsConfig, settings: Mapping[str, object]
) -> date:
    if config.as_of is not None:
        try:
            return date.fromisoformat(config.as_of)
        except ValueError as exc:
            raise ContractViolationError(
                "PublishMartsConfig.as_of must be YYYY-MM-DD."
            ) from exc
    analytics_cfg = settings.get("analytics")
    if isinstance(analytics_cfg, Mapping):
        raw_as_of = analytics_cfg.get("as_of")
        if isinstance(raw_as_of, str) and raw_as_of.strip():
            try:
                return date.fromisoformat(raw_as_of.strip())
            except ValueError as exc:
                raise ContractViolationError(
                    "settings.yaml analytics.as_of must be YYYY-MM-DD."
                ) from exc
    return datetime.now(VN_TZ).date()


def _resolve_quality_config(
    config: PublishMartsConfig, settings: Mapping[str, object]
) -> QualityGateConfig:
    if config.max_critical_issuer_ratio is not None:
        return QualityGateConfig(
            max_critical_issuer_ratio=config.max_critical_issuer_ratio
        )
    quality_cfg = settings.get("quality")
    if isinstance(quality_cfg, Mapping):
        raw_ratio = quality_cfg.get("max_critical_issuer_ratio")
        if isinstance(raw_ratio, (int, float)) and not isinstance(raw_ratio, bool):
            return QualityGateConfig(max_critical_issuer_ratio=float(raw_ratio))
    return QualityGateConfig()


def _resolve_confined_regulatory_events_path(
    raw_path: str, paths: FinIntelPathsResource | None
) -> Path:
    if not raw_path.strip():
        raise ContractViolationError(
            "PublishMartsConfig.regulatory_events_path must be a nonempty relative path."
        )
    candidate = Path(raw_path)
    posix_candidate = PurePosixPath(raw_path)
    win_candidate = PureWindowsPath(raw_path)
    if (
        candidate.is_absolute()
        or candidate.drive
        or candidate.root
        or posix_candidate.is_absolute()
        or win_candidate.is_absolute()
        or bool(win_candidate.drive)
        or bool(win_candidate.root)
    ):
        raise ContractViolationError(
            "PublishMartsConfig.regulatory_events_path must be a relative path confined to the workspace."
        )
    if paths is None:
        raise ContractViolationError(
            "FinIntelPathsResource is required to resolve PublishMartsConfig.regulatory_events_path."
        )
    project_root = paths.resolved_project_root()
    data_root = paths.resolved_data_root()
    config_dir = paths.resolved_config_dir()
    allowed_roots = (project_root, data_root, config_dir)

    for base in (project_root, data_root, config_dir):
        raw_target = base / candidate
        if raw_target.is_symlink():
            raise ContractViolationError(
                "PublishMartsConfig.regulatory_events_path cannot be a symbolic link."
            )
        resolved = raw_target.resolve()
        if not any(resolved.is_relative_to(root) for root in allowed_roots):
            raise ContractViolationError(
                "PublishMartsConfig.regulatory_events_path escapes the confined workspace directory."
            )
        if resolved.is_file():
            return resolved
    raise ContractViolationError(
        "PublishMartsConfig.regulatory_events_path does not point to a readable Parquet file."
    )


def _resolve_model_artifact_dir(
    config: PublishMartsConfig, *, paths: FinIntelPathsResource | None
) -> Path | None:
    from finintel.config import resolved_ml_models_dir

    if config.ml_model_dir is not None:
        raw = config.ml_model_dir.strip()
        if not raw:
            raise ContractViolationError(
                "PublishMartsConfig.ml_model_dir must be non-empty when specified."
            )
        return resolved_ml_models_dir(
            artifact_dir=raw,
            project_root=paths.resolved_project_root() if paths else None,
        )
    if paths is not None:
        return resolved_ml_models_dir(
            metadata_dir=paths.resolved_metadata_dir(),
            project_root=paths.resolved_project_root(),
        )
    return resolved_ml_models_dir()


def _load_optional_leading_disclosure_events_from_data_root(
    data_root: Path,
) -> pl.DataFrame | None:
    """Load optional leading disclosure events Parquet from ``data_root / regulatory_ledger``."""
    reg_dir = data_root / "regulatory_ledger"
    for filename in (
        "leading_disclosure_events_685.parquet",
        "leading_disclosure_events.parquet",
    ):
        candidate = reg_dir / filename
        if candidate.is_file():
            from finintel.analytics.disclosure_signals import (
                validate_leading_disclosure_events,
            )

            try:
                raw_lde = pl.read_parquet(candidate)
            except (OSError, pl.exceptions.PolarsError) as exc:
                raise ContractViolationError(
                    f"Optional leading disclosure ledger is unreadable: {candidate}"
                ) from exc
            return validate_leading_disclosure_events(raw_lde)
    return None


def _resolve_ml_config(
    config: PublishMartsConfig, *, paths: FinIntelPathsResource | None = None
) -> MLTransformConfig:
    if config.target_mode not in ("FUNDAMENTAL_DISTRESS", "REGULATORY_DISTRESS"):
        raise ContractViolationError(
            "PublishMartsConfig.target_mode must be 'FUNDAMENTAL_DISTRESS' or 'REGULATORY_DISTRESS'."
        )
    if config.ml_mode not in ("disabled", "incremental_score", "retrain"):
        raise ContractViolationError(
            "PublishMartsConfig.ml_mode must be 'disabled', 'incremental_score', or 'retrain'."
        )
    if config.ml_feature_set not in (
        "sector_adjusted",
        "base",
        "v2_parsimonious_multimodal",
    ):
        raise ContractViolationError(
            "PublishMartsConfig.ml_feature_set must be 'sector_adjusted', 'base', "
            "or 'v2_parsimonious_multimodal'."
        )
    if config.ml_prior_shift_calibration not in ("none", "prior_adjusted_recent8q"):
        raise ContractViolationError(
            "PublishMartsConfig.ml_prior_shift_calibration must be 'none' or 'prior_adjusted_recent8q'."
        )
    effective_feature_set = cast(MLFeatureSet, config.ml_feature_set)
    effective_prior_shift = cast(
        PriorShiftCalibrationMode, config.ml_prior_shift_calibration
    )
    effective_target_mode: Literal["FUNDAMENTAL_DISTRESS", "REGULATORY_DISTRESS"] = (
        "REGULATORY_DISTRESS"
        if config.target_mode == "REGULATORY_DISTRESS"
        else "FUNDAMENTAL_DISTRESS"
    )
    effective_mode: Literal["disabled", "incremental_score", "retrain"]
    if config.ml_enabled or config.ml_mode == "retrain":
        effective_mode = "retrain"
    elif config.ml_mode == "disabled":
        effective_mode = "disabled"
    else:
        effective_mode = "incremental_score"
    artifact_dir = _resolve_model_artifact_dir(config, paths=paths)
    model_run_id = (
        config.ml_model_run_id.strip()
        if isinstance(config.ml_model_run_id, str) and config.ml_model_run_id.strip()
        else None
    )

    if effective_mode == "disabled":
        return MLTransformConfig(
            enabled=False,
            mode="disabled",
            model_artifact_dir=artifact_dir,
            model_run_id=model_run_id,
            feature_set=effective_feature_set,
            prior_shift_calibration=effective_prior_shift,
            target_mode=effective_target_mode,
        )

    regulatory_events_df: pl.DataFrame | None = None
    if config.regulatory_events_path is not None:
        reg_path = _resolve_confined_regulatory_events_path(
            config.regulatory_events_path, paths
        )
        try:
            raw_reg = pl.read_parquet(reg_path)
        except (OSError, pl.exceptions.PolarsError) as exc:
            raise ContractViolationError(
                "PublishMartsConfig.regulatory_events_path must point to a readable Parquet file."
            ) from exc
        regulatory_events_df = validate_regulatory_events(raw_reg)

    leading_disclosure_events_df: pl.DataFrame | None = None
    if effective_mode == "incremental_score":
        needs_optional_lde_autoload = True
    elif effective_mode == "retrain":
        from finintel.analytics.disclosure_signals import DISCLOSURE_SIGNAL_FEATURES
        from finintel.ml.supervised.train import resolve_feature_set

        needs_optional_lde_autoload = bool(
            set(resolve_feature_set(effective_feature_set))
            & set(DISCLOSURE_SIGNAL_FEATURES)
        )
    else:
        needs_optional_lde_autoload = False
    if config.leading_disclosure_events_path is not None:
        from finintel.analytics.disclosure_signals import (
            validate_leading_disclosure_events,
        )

        lde_path = _resolve_confined_regulatory_events_path(
            config.leading_disclosure_events_path, paths
        )
        try:
            raw_lde = pl.read_parquet(lde_path)
        except (OSError, pl.exceptions.PolarsError) as exc:
            raise ContractViolationError(
                "PublishMartsConfig.leading_disclosure_events_path must point to a readable Parquet file."
            ) from exc
        leading_disclosure_events_df = validate_leading_disclosure_events(raw_lde)
    elif paths is not None and needs_optional_lde_autoload:
        leading_disclosure_events_df = (
            _load_optional_leading_disclosure_events_from_data_root(
                paths.resolved_data_root()
            )
        )

    if effective_mode != "retrain":
        return MLTransformConfig(
            enabled=False,
            mode=effective_mode,
            model_artifact_dir=artifact_dir,
            model_run_id=model_run_id,
            feature_set=effective_feature_set,
            prior_shift_calibration=effective_prior_shift,
            target_mode=effective_target_mode,
            regulatory_events=regulatory_events_df,
            leading_disclosure_events=leading_disclosure_events_df,
        )
    val_start: date | None = None
    test_start: date | None = None
    if config.ml_validation_start is not None:
        try:
            val_start = date.fromisoformat(config.ml_validation_start)
        except ValueError as exc:
            raise ContractViolationError(
                "PublishMartsConfig.ml_validation_start must be YYYY-MM-DD."
            ) from exc
    if config.ml_test_start is not None:
        try:
            test_start = date.fromisoformat(config.ml_test_start)
        except ValueError as exc:
            raise ContractViolationError(
                "PublishMartsConfig.ml_test_start must be YYYY-MM-DD."
            ) from exc

    if effective_target_mode == "REGULATORY_DISTRESS" and regulatory_events_df is None:
        raise ContractViolationError(
            "PublishMartsConfig.regulatory_events_path is required when target_mode='REGULATORY_DISTRESS'."
        )

    return MLTransformConfig(
        enabled=True,
        mode="retrain",
        model_artifact_dir=artifact_dir,
        validation_start=val_start,
        test_start=test_start,
        approved_target=config.ml_approved_target,
        require_exact_filing=True,
        feature_set=effective_feature_set,
        prior_shift_calibration=effective_prior_shift,
        target_mode=effective_target_mode,
        regulatory_events=regulatory_events_df,
        leading_disclosure_events=leading_disclosure_events_df,
    )


def _read_optional_snapshot_table(
    repo_session: object, table_name: str
) -> pl.DataFrame | None:
    """Read a table from a pinned ParquetRepository session, returning None if absent."""
    from finintel.storage.repository import ParquetRepository

    assert isinstance(repo_session, ParquetRepository)
    try:
        return repo_session.read_table(table_name)
    except (FileNotFoundError, ContractViolationError):
        return None


@dg.asset(
    partitions_def=CORPORATE_TICKERS,
    backfill_policy=FHSC_BACKFILL_POLICY,
    pool=FHSC_API_POOL,
    dagster_type=_NOTHING_DAGSTER_TYPE,
    group_name="ingestion",
    description=(
        "Ingest immutable raw FHSC financial statements per corporate ticker partition. "
        "Op-level concurrency is bounded by fhsc_api_pool (limit=1); 0.6 req/s request-rate "
        "pacing is enforced inside FhscOapiAdapter."
    ),
)
def raw_fhsc_filings(
    context: dg.AssetExecutionContext,
    config: FhscIngestConfig,
    paths: FinIntelPathsResource,
    state: StateStoreResource,
) -> Iterator[dg.AssetMaterialization | dg.Output[None]]:
    """Ingest FHSC pages and emit a materialization per ticker before continuing."""
    if config.mode not in ("sync", "backfill"):
        raise ContractViolationError(
            f"FhscIngestConfig.mode must be 'sync' or 'backfill', got {config.mode!r}."
        )
    if (
        config.default_statement_scope is not None
        and config.default_statement_scope
        not in (
            "CONSOLIDATED",
            "SEPARATE",
        )
    ):
        raise ContractViolationError(
            "FhscIngestConfig.default_statement_scope must be 'CONSOLIDATED' or 'SEPARATE'."
        )
    state_store = state.initialize()
    settings = paths.load_settings_dict()
    raw_ingest = settings.get("ingestion")
    if raw_ingest is not None and not isinstance(raw_ingest, Mapping):
        raise ContractViolationError("settings.yaml 'ingestion' must be a mapping.")
    fhsc_settings: dict[str, object] = (
        dict(raw_ingest) if raw_ingest is not None else {}
    )
    # Disclosure enrichment executes in its own downstream asset (public_disclosure_pool).
    fhsc_settings["disclosure_enrichment"] = {"enabled": False}
    if "raw_path" not in fhsc_settings:
        fhsc_settings["raw_path"] = str(paths.resolved_raw_root())
    if config.incremental_lookback_years is not None:
        fhsc_settings["incremental_lookback_years"] = config.incremental_lookback_years
    if config.infer_calendar_schedule is not None:
        fhsc_settings["infer_calendar_schedule"] = config.infer_calendar_schedule
    if config.default_statement_scope is not None:
        fhsc_settings["default_statement_scope"] = config.default_statement_scope
    if (
        fhsc_settings.get("infer_calendar_schedule") is True
        and "issuers_path" not in fhsc_settings
    ):
        fhsc_settings["issuers_path"] = str(paths.resolved_issuers_path())

    is_backfill = config.mode == "backfill" or BACKFILL_ID_TAG in context.run.tags
    trigger_mode = TriggerMode.BACKFILL if is_backfill else TriggerMode.SCHEDULED_CRON
    active = state_store.active_snapshot()
    active_snapshot_id = str(active["snapshot_id"]) if active is not None else None

    batch_tickers = tuple(context.partition_keys)
    completed: list[str] = []

    for ticker in batch_tickers:
        request = RunRequest(
            source="fhsc",
            tickers=(ticker,),
            period=config.period,
            stage=Stage.INGEST,
            trigger_mode=trigger_mode,
        )
        step_ctx = StepContext(
            run_id=context.run.run_id,
            stage=Stage.INGEST,
            request=request,
            tickers=(ticker,),
            active_snapshot_id=active_snapshot_id,
        )
        handler = IngestHandler(
            state_store,
            paths.resolved_config_dir(),
            fhsc_settings,
            as_of_year=config.as_of_year,
        )
        try:
            with trace_span(
                SPAN_INGEST_FETCH,
                {
                    "finintel.entry_point": "dagster_asset",
                    "finintel.run_id": context.run.run_id,
                    "finintel.ticker": ticker,
                },
            ):
                outcome = handler(step_ctx)
        except RateLimitOrCircuitOpenError:
            state_store.record_ticker_sweep_batch((ticker,), failed=True)
            state_store.record_disclosure_failure(
                "fhsc_cooldown:api.fiinquant.vn",
                force_cooldown=True,
                cooldown_seconds=300.0,
                http_status=429,
                error_type="RateLimitOrCircuitOpenError",
            )
            context.log.warning(
                "FHSC rate limit or circuit breaker tripped on ticker %s after "
                "completing %d/%d partition(s) %s; aborting batch fail-fast.",
                ticker,
                len(completed),
                len(batch_tickers),
                completed,
            )
            raise
        except Exception:
            state_store.record_ticker_sweep_batch((ticker,), failed=True)
            raise

        incomplete = outcome.status == StepStatus.INCOMPLETE
        state_store.record_ticker_sweep_batch((ticker,), failed=incomplete)
        if not incomplete:
            completed.append(ticker)
        yield dg.AssetMaterialization(
            asset_key=context.asset_key,
            partition=ticker,
            metadata={
                "ticker": ticker,
                "status": str(outcome.status),
                "new_filings": outcome.new_filings,
                "upgraded_filings": outcome.upgraded_filings,
                "archive_revision": state_store.filing_manifest_revision(),
                "mode": "backfill" if is_backfill else "sync",
                "early_stop_enabled": not is_backfill,
                "issuer_id": outcome.issuer_id or "",
            },
        )

    yield dg.Output(value=None)


@dg.asset(
    deps=[raw_fhsc_filings],
    partitions_def=CORPORATE_TICKERS,
    backfill_policy=FHSC_BACKFILL_POLICY,
    pool=PUBLIC_DISCLOSURE_POOL,
    dagster_type=_NOTHING_DAGSTER_TYPE,
    group_name="ingestion",
    description=(
        "Fetch Vietcap IQ & CafeF BCTC public disclosure dates after raw_fhsc_filings "
        "completes, merge with PIT audit-tier guards, and archive SHA-256 receipts."
    ),
)
def raw_public_disclosures(
    context: dg.AssetExecutionContext,
    paths: FinIntelPathsResource,
    state: StateStoreResource,
    disclosure_fetcher: DisclosureFetcherResource,
) -> Iterator[dg.AssetMaterialization | dg.Output[None]]:
    """Enrich archived FHSC filings with verified Vietcap IQ and CafeF disclosure dates."""
    disclosure_fetcher.validate_config()
    state_store = state.initialize()
    batch_tickers = tuple(context.partition_keys)
    online_enabled = disclosure_fetcher.effective_fetch_online()
    if not online_enabled and disclosure_fetcher.raw_disclosures_dir is None:
        for ticker in batch_tickers:
            yield dg.AssetMaterialization(
                asset_key=context.asset_key,
                partition=ticker,
                metadata={
                    "ticker": ticker,
                    "status": "SKIPPED_OFFLINE",
                    "enriched_filings": 0,
                    "matched_filings": 0,
                    "upgraded_filings": 0,
                    "unchanged_filings": 0,
                    "skipped_pre_period_end": 0,
                    "attempted_fetches": 0,
                    "failed_fetches": 0,
                    "parse_errors": 0,
                },
            )
        yield dg.Output(value=None)
        return

    archive = RawArchive(paths.resolved_raw_root(), state_store)
    max_date = disclosure_fetcher.parsed_max_date()
    vietcap_records: list[DisclosureRecord] = []
    cafef_records: list[DisclosureRecord] = []
    evidence_payloads: dict[str, bytes] = {}
    config_dir = paths.resolved_config_dir()
    attempted_fetches, failed_fetches, parse_errors = 0, 0, 0

    with disclosure_fetcher.session():
        for ticker in batch_tickers:
            for label, tmpl, ext, parser, sink in (
                (
                    "Vietcap IQ",
                    disclosure_fetcher.vietcap_url_template,
                    "json",
                    parse_vietcap_iq_disclosures,
                    vietcap_records,
                ),
                (
                    "CafeF BCTC",
                    disclosure_fetcher.cafef_url_template,
                    "html",
                    parse_cafef_bctc_disclosures,
                    cafef_records,
                ),
            ):
                src_url = disclosure_fetcher.validate_url(tmpl.format(ticker=ticker))
                raw_payload: bytes | None = None
                attempted_fetches += 1
                try:
                    raw_payload = disclosure_fetcher.fetch_payload(
                        local_filename=f"{ticker}.{ext}",
                        source_url=src_url,
                        base_dir=config_dir,
                        state_store=state_store,
                    )
                except ContractViolationError:
                    raise
                except Exception as exc:
                    failed_fetches += 1
                    if disclosure_fetcher.on_error == "fail":
                        raise
                    context.log.warning(
                        "%s disclosure fetch skipped for %s (%s)",
                        label,
                        ticker,
                        type(exc).__name__,
                    )
                if raw_payload is not None:
                    try:
                        parsed = parser(
                            ticker, raw_payload, source_url=src_url, max_date=max_date
                        )
                        evidence_payloads[src_url] = raw_payload
                        sink.extend(parsed)
                    except Exception as exc:
                        parse_errors += 1
                        if disclosure_fetcher.on_error == "fail":
                            raise
                        context.log.warning(
                            "%s disclosure parse skipped for %s (%s)",
                            label,
                            ticker,
                            type(exc).__name__,
                        )

    if (
        online_enabled
        and attempted_fetches > 0
        and (failed_fetches + parse_errors) >= attempted_fetches
        and not vietcap_records
        and not cafef_records
    ):
        raise TransientSourceError(
            "All online public disclosure fetches/parses failed "
            f"({failed_fetches} fetch failures, {parse_errors} parse failures across "
            f"{attempted_fetches} attempts); refusing silent STATUTORY_LAG degradation."
        )

    period_end_dates = _load_manifest_period_end_dates(state_store, batch_tickers)
    merged = merge_disclosure_records(
        vietcap_records,
        cafef_records,
        period_end_dates=period_end_dates,
    )
    summary = enrich_fhsc_manifest_disclosures(
        archive,
        list(merged.values()),
        evidence_payloads=evidence_payloads,
        fetched_at=datetime.now(UTC),
        run_id=context.run.run_id,
        tickers=batch_tickers,
    )

    final_status = (
        "SKIPPED_OFFLINE"
        if (not online_enabled and not evidence_payloads)
        else "ENRICHED"
    )
    archive_revision = state_store.filing_manifest_revision()
    for ticker in batch_tickers:
        yield dg.AssetMaterialization(
            asset_key=context.asset_key,
            partition=ticker,
            metadata={
                "ticker": ticker,
                "status": final_status,
                "enriched_filings": summary.upgraded_filings,
                "matched_filings": summary.matched_filings,
                "upgraded_filings": summary.upgraded_filings,
                "archive_revision": archive_revision,
                "unchanged_filings": summary.unchanged_filings,
                "skipped_pre_period_end": summary.skipped_pre_period_end,
                "attempted_fetches": attempted_fetches,
                "failed_fetches": failed_fetches,
                "parse_errors": parse_errors,
            },
        )

    yield dg.Output(value=None)


@dg.asset(
    deps=[raw_fhsc_filings, raw_public_disclosures],
    pool=PIPELINE_WRITE_POOL,
    group_name="normalization",
    description=(
        "Incrementally normalize archived raw filings into an immutable "
        "curated/financial_facts/<run_id>/ batch via normalize_archive_incremental()."
    ),
)
def normalized_financial_facts(
    context: dg.AssetExecutionContext,
    config: NormalizeAssetConfig,
    paths: FinIntelPathsResource,
    state: StateStoreResource,
) -> dg.MaterializeResult[None]:
    """Normalize archived filings incrementally into ``curated/financial_facts/<run_id>/``."""
    if config.source not in ("fhsc", "file"):
        raise ContractViolationError(
            f"NormalizeAssetConfig.source must be 'fhsc' or 'file', got {config.source!r}."
        )
    state_store = state.initialize()
    settings = paths.load_settings_dict()
    raw_norm = settings.get("normalization")
    if raw_norm is not None and not isinstance(raw_norm, Mapping):
        raise ContractViolationError("settings.yaml 'normalization' must be a mapping.")
    norm_settings: Mapping[str, object] = raw_norm if raw_norm is not None else {}

    taxonomy_setting = norm_settings.get("taxonomy_dir")
    if taxonomy_setting is not None:
        if not isinstance(taxonomy_setting, str) or not taxonomy_setting.strip():
            raise ContractViolationError(
                "normalization.taxonomy_dir must be a non-empty path."
            )
        tax_dir = (paths.resolved_config_dir() / taxonomy_setting.strip()).resolve()
    elif (paths.resolved_config_dir() / "metric_definitions.yaml").is_file():
        tax_dir = paths.resolved_config_dir()
    else:
        tax_dir = DEFAULT_TAXONOMY_DIR

    filing_settings = norm_settings.get("filings", {})
    if not isinstance(filing_settings, dict) or any(
        not isinstance(key, str) for key in filing_settings
    ):
        raise ContractViolationError(
            "normalization.filings must be a mapping keyed by filing ID."
        )

    parent = paths.resolved_curated_root() / "financial_facts"
    parent.mkdir(parents=True, exist_ok=True)
    destination = parent / context.run.run_id
    previous_batch_dir = (
        _find_latest_full_normalize_batch(
            state_store,
            parent,
            source=config.source,
            exclude_run_id=context.run.run_id,
        )
        if config.period is None
        else None
    )

    git_sha = _resolve_git_commit_sha(paths.resolved_project_root())
    norm_run_id = _allocate_pipeline_run_id(state_store, context.run.run_id)
    state_store.start_run(
        norm_run_id,
        TriggerMode.SCHEDULED_CRON.value,
        {
            "source": config.source,
            "period": config.period,
            "orchestrator": "dagster",
            "dagster_run_id": context.run.run_id,
            "batch_dir": str(destination),
        },
        git_sha,
    )
    step_id = state_store.start_step(norm_run_id, Stage.NORMALIZE.value)
    try:
        result = normalize_archive_incremental(
            state_store,
            paths.resolved_raw_root(),
            tax_dir,
            destination,
            source=config.source,
            period=config.period,
            filing_settings=filing_settings,
            previous_batch_dir=previous_batch_dir,
            batch_issuers=config.batch_issuers,
        )
        state_store.finish_step(step_id, StepStatus.SUCCEEDED.value)
        state_store.finish_run(norm_run_id, RunStatus.SUCCEEDED.value)
    except BaseException:
        state_store.finish_step(step_id, "FAILED")
        state_store.finish_run(norm_run_id, RunStatus.FAILED.value)
        raise
    return dg.MaterializeResult(
        metadata={
            "batch_dir": str(destination),
            "facts_path": str(result.facts_path),
            "unmapped_path": str(result.unmapped_path),
            "facts_rows": result.facts_rows,
            "unmapped_rows": result.unmapped_rows,
            "recomputed_issuers": result.recomputed_issuers,
            "full_rebuild": result.full_rebuild,
            "taxonomy_sha256": result.taxonomy_sha256,
        }
    )


@dg.asset(
    deps=[normalized_financial_facts],
    pool=PIPELINE_WRITE_POOL,
    group_name="marts",
    description=(
        "Execute single-writer incremental analytics transform, blocking pre-publish "
        "quality/DuPont audits, and single atomic multi-table snapshot publication under "
        "PostgreSQL advisory lock + RUNNING pipeline_runs row."
    ),
)
def published_financial_marts(
    context: dg.AssetExecutionContext,
    config: PublishMartsConfig,
    paths: FinIntelPathsResource,
    state: StateStoreResource,
    storage: StorageResource,
) -> dg.MaterializeResult[None]:
    """Transform, audit, and atomically publish all financial mart tables under PostgreSQL lock."""
    if config.source not in ("fhsc", "file"):
        raise ContractViolationError(
            f"PublishMartsConfig.source must be 'fhsc' or 'file', got {config.source!r}."
        )
    settings = paths.load_settings_dict()
    as_of = _resolve_as_of_date(config, settings)
    quality_cfg = _resolve_quality_config(config, settings)
    ml_cfg = _resolve_ml_config(config, paths=paths)
    storage_cfg = storage.resolve_storage_config(paths)
    lock_timeout = storage.resolve_lock_timeout()

    git_sha = _resolve_git_commit_sha(paths.resolved_project_root())
    with state.pipeline_write_lock(timeout=lock_timeout):
        state_store = state.initialize()
        recovered = state_store.recover_interrupted_runs()
        if int(recovered.get("runs_recovered", 0)) > 0:
            context.log.warning(
                "Recovered %d interrupted RUNNING pipeline run(s) before publish.",
                int(recovered.get("runs_recovered", 0)),
            )
        pipeline_run_id = _allocate_pipeline_run_id(state_store, context.run.run_id)
        state_store.start_run(
            pipeline_run_id,
            TriggerMode.SCHEDULED_CRON.value,
            {
                "source": config.source,
                "orchestrator": "dagster",
                "dagster_run_id": context.run.run_id,
                "as_of": as_of.isoformat(),
                "ml_enabled": ml_cfg.enabled,
            },
            git_sha,
        )
        quarantine_frames: list[pl.DataFrame] = []
        try:
            facts_path = _resolve_facts_path_for_publish(
                paths=paths,
                state_store=state_store,
                config=config,
                dagster_run_id=context.run.run_id,
            )
            issuers_path = paths.resolved_issuers_path()
            if not issuers_path.is_file():
                raise ContractViolationError(
                    f"Issuers reference file does not exist: {issuers_path}"
                )

            facts_df = merge_vietcap_supplement_facts(
                pl.read_parquet(facts_path),
                curated_root=paths.resolved_curated_root(),
            )
            issuers_df = pl.read_parquet(issuers_path)

            transform_state_path = paths.resolved_transform_state_path()
            previous_state = load_transform_state(transform_state_path)
            active = state_store.active_snapshot()
            previous_snapshot_id = (
                str(active["snapshot_id"]) if active is not None else None
            )

            previous_ratios: pl.DataFrame | None = None
            previous_benchmarks: pl.DataFrame | None = None
            previous_red_flags: pl.DataFrame | None = None
            previous_ml_scores: pl.DataFrame | None = None
            previous_model_card_meta: pl.DataFrame | None = None
            market_prices_df: pl.DataFrame | None = None
            for mp_candidate in (
                paths.resolved_data_root() / "market_prices" / "market_prices.parquet",
                paths.resolved_curated_root() / "market_prices.parquet",
            ):
                if mp_candidate.is_file():
                    market_prices_df = validate_market_prices(
                        pl.read_parquet(mp_candidate)
                    )
                    break
            leading_disclosure_events_df: pl.DataFrame | None = (
                ml_cfg.leading_disclosure_events
            )

            if (
                previous_state is not None
                and previous_snapshot_id is not None
                and previous_state.get("snapshot_id") == previous_snapshot_id
            ):
                repo = storage.build_repository(paths)
                try:
                    with repo.snapshot_session() as pinned:
                        previous_ratios = _read_optional_snapshot_table(
                            pinned, RATIOS_TABLE
                        )
                        previous_benchmarks = _read_optional_snapshot_table(
                            pinned, BENCHMARKS_TABLE
                        )
                        previous_red_flags = _read_optional_snapshot_table(
                            pinned, RED_FLAGS_TABLE
                        )
                        previous_ml_scores = _read_optional_snapshot_table(
                            pinned, ML_SCORES_TABLE
                        )
                        previous_model_card_meta = _read_optional_snapshot_table(
                            pinned, MODEL_CARD_META_TABLE
                        )
                except (FileNotFoundError, ContractViolationError):
                    previous_ratios = None
                    previous_benchmarks = None
                    previous_red_flags = None
                    previous_ml_scores = None
                    previous_model_card_meta = None

            with trace_span(
                SPAN_TRANSFORM_INCREMENTAL,
                {
                    "finintel.entry_point": "dagster_asset",
                    "finintel.run_id": pipeline_run_id,
                    "finintel.as_of": as_of.isoformat(),
                },
            ):
                bundle = run_incremental_analytics_transform(
                    facts_df,
                    issuers_df,
                    as_of=as_of,
                    run_id=pipeline_run_id,
                    previous_ratios=previous_ratios,
                    previous_benchmarks=previous_benchmarks,
                    previous_red_flags=previous_red_flags,
                    previous_ml_scores=previous_ml_scores,
                    previous_model_card_meta=previous_model_card_meta,
                    previous_state=previous_state,
                    previous_snapshot_id=previous_snapshot_id,
                    state_path=transform_state_path,
                    ml_config=ml_cfg,
                    quality_config=quality_cfg,
                    on_quarantine=quarantine_frames.append,
                    market_prices=market_prices_df,
                    leading_disclosure_events=leading_disclosure_events_df,
                    persist_state=False,
                )
                updated_quality_summary = run_blocking_publish_audits(
                    bundle,
                    run_id=pipeline_run_id,
                )

            analytics_tables: dict[str, TableInput] = {
                RATIOS_TABLE: bundle.financial_ratios,
                BENCHMARKS_TABLE: bundle.industry_benchmarks,
                RED_FLAGS_TABLE: bundle.accounting_red_flags,
                ML_SCORES_TABLE: bundle.ml_scores,
            }
            if bundle.model_card_meta is not None:
                analytics_tables[MODEL_CARD_META_TABLE] = bundle.model_card_meta
            if (
                bundle.pit_valuation_mart is not None
                and not bundle.pit_valuation_mart.is_empty()
            ):
                analytics_tables[PIT_VALUATION_MART_TABLE] = bundle.pit_valuation_mart
            quality_tables: dict[str, TableInput] = {
                QUALITY_SUMMARY_TABLE: updated_quality_summary,
                AUDIT_QUARANTINE_TABLE: bundle.audit_quarantine,
            }
            snapshot_id = build_snapshot_id(pipeline_run_id)
            with trace_span(
                SPAN_STORAGE_PUBLISH,
                {
                    "finintel.entry_point": "dagster_asset",
                    "finintel.snapshot_id": snapshot_id,
                    "finintel.run_id": pipeline_run_id,
                },
            ):
                pub_result = PipelinePublishService().publish_tables(
                    state_store=state_store,
                    data_root=paths.resolved_data_root(),
                    storage_config=storage_cfg,
                    run_id=pipeline_run_id,
                    as_of=bundle.as_of,
                    issuers=bundle.issuers,
                    clean_facts=bundle.clean_facts,
                    analytics_tables=analytics_tables,
                    quality_tables=quality_tables,
                    unmapped_metrics_path=facts_path.with_name(
                        "unmapped_metrics.parquet"
                    ),
                    metadata={
                        "run_id": pipeline_run_id,
                        "dagster_run_id": context.run.run_id,
                        "git_commit_sha": git_sha,
                        "source": config.source,
                        "as_of": as_of.isoformat(),
                    },
                    next_transform_state=bundle.next_transform_state,
                    transform_state_path=transform_state_path,
                    snapshot_id=snapshot_id,
                    finish_state_run=True,
                    sync_ops_qa=True,
                )
            pub_info = pub_result.pub_info
            published_tables_count = len(pub_result.published_tables)
            record_wap_publish("published")
            if (
                bundle.ml_artifact_payload is not None
                and ml_cfg.model_artifact_dir is not None
            ):
                write_ml_artifact_bundle(
                    ml_cfg.model_artifact_dir, bundle.ml_artifact_payload
                )

            if (
                bundle.evaluation_report is not None
                or bundle.ml_run_manifest is not None
            ):
                ml_meta_dir = (
                    paths.resolved_metadata_dir() / "ml_runs" / pipeline_run_id
                )
                ml_meta_dir.mkdir(parents=True, exist_ok=True)
                if bundle.evaluation_report is not None:
                    (ml_meta_dir / "evaluation_report.json").write_text(
                        json.dumps(
                            bundle.evaluation_report,
                            ensure_ascii=False,
                            sort_keys=True,
                            default=str,
                        ),
                        encoding="utf-8",
                    )
                if bundle.ml_run_manifest is not None:
                    (ml_meta_dir / "ml_run_manifest.json").write_text(
                        json.dumps(
                            bundle.ml_run_manifest,
                            ensure_ascii=False,
                            sort_keys=True,
                            default=str,
                        ),
                        encoding="utf-8",
                    )
        except CriticalDataQualityError:
            record_wap_publish("quarantined")
            state_store.finish_run(pipeline_run_id, "FAILED")
            if quarantine_frames:
                write_quarantine_forensics(
                    paths.resolved_curated_root() / "quality" / pipeline_run_id,
                    quarantine_frames[0],
                )
            raise
        except BaseException:
            record_wap_publish("error")
            state_store.finish_run(pipeline_run_id, "FAILED")
            raise

    return dg.MaterializeResult(
        metadata={
            "snapshot_id": snapshot_id,
            "previous_snapshot_id": previous_snapshot_id or "",
            "run_id": pipeline_run_id,
            "backend": str(pub_info.get("backend", storage_cfg.backend)),
            "as_of": as_of.isoformat(),
            "full_rebuild": bundle.diff.full_rebuild,
            "benchmarks_full_rebuild": bundle.diff.benchmarks_full_rebuild,
            "dirty_issuers_count": len(bundle.diff.dirty_issuers),
            "published_tables_count": published_tables_count,
            "ratios_rows": bundle.financial_ratios.height,
            "benchmarks_rows": bundle.industry_benchmarks.height,
            "red_flags_rows": bundle.accounting_red_flags.height,
            "ml_scores_rows": bundle.ml_scores.height,
            "quality_summary_rows": updated_quality_summary.height,
            "quarantined_rows": bundle.audit_quarantine.height,
            "critical_issuer_ratio": round(bundle.critical_issuer_ratio, 6),
        }
    )


@dg.op(
    name="run_lakehouse_maintenance",
    pool=PIPELINE_WRITE_POOL,
    description=(
        "Acquire pipeline.lock before compacting/expiring DuckLake snapshots "
        "(or Parquet GC) and collecting aged curated run directories."
    ),
)
def run_lakehouse_maintenance(
    context: dg.OpExecutionContext,
    paths: FinIntelPathsResource,
    state: StateStoreResource,
    storage: StorageResource,
) -> dict[str, object]:
    """Run synchronized storage compaction/expiration and curated garbage collection."""
    state_store = state.initialize()
    report = storage.maintain(state_store=state_store, paths=paths)
    removed = report.get("removed_curated_dirs")
    removed_count = len(removed) if isinstance(removed, list) else 0
    context.log.info(
        "Lakehouse maintenance completed (backend=%s, removed_curated=%d)",
        report.get("backend"),
        removed_count,
    )
    return report


@dg.job(
    name="lakehouse_maintenance_job",
    description="Weekly DuckLake maintenance + curated GC synchronized via pipeline.lock.",
)
def lakehouse_maintenance_job() -> None:
    run_lakehouse_maintenance()


lakehouse_maintenance_schedule = dg.ScheduleDefinition(
    name="lakehouse_maintenance_schedule",
    job=lakehouse_maintenance_job,
    cron_schedule="0 3 * * 0",
    execution_timezone="Asia/Ho_Chi_Minh",
    description="Weekly Sunday 03:00 Asia/Ho_Chi_Minh lakehouse maintenance and curated GC.",
)


def is_tt96_peak_window(target_date: date) -> tuple[bool, str]:
    """Classify a calendar date against Vietnam Circular 96/2020/TT-BTC BCTC windows."""
    month, day = target_date.month, target_date.day
    if month == 1 and 1 <= day <= 30:
        return True, "TT96_Q4_FILING_WINDOW"
    if month == 3 or (month == 4 and day <= 14):
        return True, "TT96_ANNUAL_AUDITED_WINDOW"
    if (month == 4 and day >= 15) or (month == 5 and day <= 5):
        return True, "TT96_Q1_FILING_WINDOW"
    if (month == 7 and day >= 15) or month == 8:
        return True, "TT96_Q2_SEMIANNUAL_WINDOW"
    if (month == 10 and day >= 15) or (month == 11 and day <= 5):
        return True, "TT96_Q3_FILING_WINDOW"
    return False, "OFF_SEASON"


def _resolve_max_partitions_per_run(settings: Mapping[str, object]) -> int:
    orch_cfg = settings.get("orchestration")
    if isinstance(orch_cfg, Mapping):
        raw = orch_cfg.get("max_partitions_per_run")
        if type(raw) is int and 1 <= raw <= 10:
            return raw
    return DEFAULT_MAX_PARTITIONS_PER_RUN


def ensure_pipeline_write_pool(context: object) -> None:
    """Ensure ``pipeline_write_pool=1`` is persisted in Dagster event-log storage."""
    try:
        inst = getattr(context, "instance", None)
        if (
            inst is None
            or not inst.event_log_storage.supports_global_concurrency_limits
        ):
            return
        limits = {
            item.name: item.limit for item in inst.event_log_storage.get_pool_limits()
        }
        if limits.get(PIPELINE_WRITE_POOL) != 1:
            inst.event_log_storage.set_concurrency_slots(PIPELINE_WRITE_POOL, 1)
    except Exception:
        return


def select_seasonal_ingestion_batch(
    instance: dg.DagsterInstance,
    *,
    target_date: date,
    max_partitions_per_run: int = DEFAULT_MAX_PARTITIONS_PER_RUN,
    state_store: StateStore | None = None,
    exclude_tickers: AbstractSet[str] = frozenset(),
) -> tuple[str, ...]:
    """Select bounded ticker batch ordered by watermark or unmaterialized rotation."""
    if max_partitions_per_run < 1:
        return ()
    partition_keys = instance.get_dynamic_partitions(
        CORPORATE_TICKERS.name or "corporate_tickers"
    )
    all_tickers = sorted(set(partition_keys) - exclude_tickers)
    if not all_tickers:
        return ()
    if state_store is not None and state_store.table_exists("ticker_watermarks"):
        return state_store.select_tickers_by_watermark(
            all_tickers, limit=max_partitions_per_run
        )
    materialized = instance.get_materialized_partitions(raw_fhsc_filings.key)
    unmaterialized = [t for t in all_tickers if t not in materialized]
    if len(unmaterialized) >= max_partitions_per_run:
        return tuple(unmaterialized[:max_partitions_per_run])
    selected: list[str] = list(unmaterialized)
    pool = [t for t in all_tickers if t in materialized]
    remaining = max_partitions_per_run - len(selected)
    if pool and remaining > 0:
        offset = (target_date.toordinal() * max_partitions_per_run) % len(pool)
        selected.extend((pool[offset:] + pool[:offset])[:remaining])
    return tuple(selected)


fhsc_ingestion_job = dg.define_asset_job(
    name="fhsc_ingestion_job",
    selection=dg.AssetSelection.assets(raw_fhsc_filings, raw_public_disclosures),
    description="Partitioned FHSC + public disclosure ingestion.",
)

downstream_publish_job = dg.define_asset_job(
    name="downstream_publish_job",
    selection=dg.AssetSelection.assets(
        normalized_financial_facts, published_financial_marts
    ),
    description="Incremental normalization, DBSP transform, and atomic snapshot publication.",
)

quarterly_ml_retrain_job = dg.define_asset_job(
    name="quarterly_ml_retrain_job",
    selection=dg.AssetSelection.assets(published_financial_marts),
    description="Quarterly Walk-Forward ML model retraining and artifact persistence.",
)


@dg.schedule(
    name="seasonal_ingestion_schedule",
    job=fhsc_ingestion_job,
    cron_schedule=os.getenv("FININTEL_INGEST_CRON", "").strip() or "*/30 * * * *",
    execution_timezone="Asia/Ho_Chi_Minh",
    default_status=dg.DefaultScheduleStatus.RUNNING,
    description="30-min TT96-aware watermark sweep honoring PostgreSQL cooldowns and 0.6 req/s pacing.",
)
def seasonal_ingestion_schedule(
    context: dg.ScheduleEvaluationContext,
    paths: FinIntelPathsResource,
    state: StateStoreResource,
) -> dg.SkipReason | list[dg.RunRequest]:
    """Emit bounded ingestion RunRequests ordered by ``ticker_sweep_watermarks``."""
    from finintel.orchestration.definitions import _eval_seasonal_ingestion_schedule

    return _eval_seasonal_ingestion_schedule(context, paths, state)


@dg.sensor(
    name="downstream_publish_sensor",
    job=downstream_publish_job,
    minimum_interval_seconds=60,
    default_status=dg.DefaultSensorStatus.RUNNING,
    description="Triggers incremental normalization and snapshot publication with <=3 QG2 retry cap.",
)
def downstream_publish_sensor(
    context: dg.SensorEvaluationContext,
) -> dg.SkipReason | dg.RunRequest:
    """Trigger ``downstream_publish_job`` in incremental ML scoring mode on new ingestion."""
    from finintel.orchestration.definitions import _eval_downstream_publish_sensor

    return _eval_downstream_publish_sensor(context)


@dg.schedule(
    name="quarterly_ml_retrain_schedule",
    job=quarterly_ml_retrain_job,
    cron_schedule="0 2 1 1,4,7,10 *",
    execution_timezone="Asia/Ho_Chi_Minh",
    default_status=dg.DefaultScheduleStatus.RUNNING,
    description="Quarterly Walk-Forward ML retrain schedule persisting versioned artifacts.",
)
def quarterly_ml_retrain_schedule(
    context: dg.ScheduleEvaluationContext,
    paths: FinIntelPathsResource,
) -> dg.RunRequest | dg.SkipReason:
    from finintel.orchestration.definitions import _eval_quarterly_ml_retrain_schedule

    return _eval_quarterly_ml_retrain_schedule(context, paths)


@dg.asset(
    pool=PUBLIC_DISCLOSURE_POOL,
    group_name="extension_ports",
    description="Incremental Port 3 EOD prices with 5-session corporate-action split detection.",
)
def market_prices_eod_asset(
    context: dg.AssetExecutionContext,
    paths: FinIntelPathsResource,
    state: StateStoreResource,
    storage: StorageResource,
    disclosure_fetcher: DisclosureFetcherResource,
) -> dg.MaterializeResult[None]:
    """Sync Port 3 EOD market prices atomically under ``pipeline.lock``."""
    from finintel.orchestration.definitions import _exec_market_prices_eod_asset

    return _exec_market_prices_eod_asset(
        context, paths, state, storage, disclosure_fetcher
    )


@dg.asset(
    pool=PUBLIC_DISCLOSURE_POOL,
    group_name="extension_ports",
    description="Incremental Port 1 regulatory events ledger replay preserving state intervals.",
)
def regulatory_events_ledger_asset(
    context: dg.AssetExecutionContext,
    paths: FinIntelPathsResource,
    state: StateStoreResource,
    storage: StorageResource,
    disclosure_fetcher: DisclosureFetcherResource,
) -> dg.MaterializeResult[None]:
    """Replay Port 1 regulatory events from cached receipts + head pages under ``pipeline.lock``."""
    from finintel.orchestration.definitions import _exec_regulatory_events_ledger_asset

    return _exec_regulatory_events_ledger_asset(
        context, paths, state, storage, disclosure_fetcher
    )


market_prices_eod_job = dg.define_asset_job(
    name="market_prices_eod_job",
    selection=dg.AssetSelection.assets(market_prices_eod_asset),
    description="Daily 18:45 ICT (11:45 UTC) trading-day EOD market prices sync.",
)

regulatory_events_ledger_job = dg.define_asset_job(
    name="regulatory_events_ledger_job",
    selection=dg.AssetSelection.assets(regulatory_events_ledger_asset),
    description="Daily 19:15 ICT (12:15 UTC) regulatory events ledger sync.",
)

market_prices_eod_schedule = dg.ScheduleDefinition(
    name="market_prices_eod_schedule",
    job=market_prices_eod_job,
    cron_schedule="45 11 * * 1-5",
    execution_timezone="UTC",
    default_status=dg.DefaultScheduleStatus.RUNNING,
    description="Mon-Fri 11:45 UTC (18:45 ICT) Port 3 EOD market prices sync.",
)

regulatory_events_ledger_schedule = dg.ScheduleDefinition(
    name="regulatory_events_ledger_schedule",
    job=regulatory_events_ledger_job,
    cron_schedule="15 12 * * *",
    execution_timezone="UTC",
    default_status=dg.DefaultScheduleStatus.RUNNING,
    description="Daily 12:15 UTC (19:15 ICT) Port 1 regulatory events ledger sync.",
)
