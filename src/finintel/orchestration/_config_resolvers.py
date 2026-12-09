"""Runtime settings and ML/quality configuration resolvers for Dagster orchestration."""

from __future__ import annotations

import json
import os
from collections.abc import Mapping
from datetime import date, datetime, timedelta, timezone
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import TYPE_CHECKING, Literal, cast

import polars as pl

from finintel.config import (
    DEFAULT_SETTINGS_PATH,
    load_settings_mapping,
    resolved_ml_models_dir,
)
from finintel.exceptions import ContractViolationError
from finintel.ports.regulatory import validate_regulatory_events
from finintel.quality.rules import QualityGateConfig
from finintel.transform import MLTransformConfig
from finintel.transform.incremental import MLFeatureSet, PriorShiftCalibrationMode

if TYPE_CHECKING:
    from finintel.orchestration.assets import PublishMartsConfig
    from finintel.orchestration.resources import FinIntelPathsResource

VN_TZ = timezone(timedelta(hours=7))
DEFAULT_ML_RETRAIN_CRON = "0 2 1 1,4,7,10 *"


def resolve_orchestration_env_name(
    settings: Mapping[str, object] | None,
    key: str,
    default: str,
) -> str:
    """Resolve an environment-variable name from ``settings['orchestration'][key]``."""
    if isinstance(settings, Mapping):
        orch = settings.get("orchestration")
        if isinstance(orch, Mapping):
            raw = orch.get(key)
            if isinstance(raw, str) and raw.strip():
                return raw.strip()
    return default


def resolve_configured_ml_retrain_cron(
    settings: Mapping[str, object] | None = None,
) -> str:
    """Resolve quarterly ML retrain cron expression from env, settings.yaml, or default."""
    env_cron = os.getenv("FININTEL_ML_RETRAIN_CRON", "").strip()
    if env_cron:
        return env_cron
    loaded = (
        settings
        if settings is not None
        else load_settings_mapping(DEFAULT_SETTINGS_PATH)
    )
    orch = loaded.get("orchestration")
    if isinstance(orch, Mapping):
        raw_cron = orch.get("ml_retrain_cron")
        if isinstance(raw_cron, str) and raw_cron.strip():
            return raw_cron.strip()
    return DEFAULT_ML_RETRAIN_CRON


def resolve_configured_universe_tickers_path(paths: FinIntelPathsResource) -> Path:
    """Resolve ``orchestration.universe_tickers_path`` relative to ``paths.resolved_config_dir()``."""
    settings = paths.load_settings_dict()
    orch = settings.get("orchestration")
    raw_rel: object = None
    if isinstance(orch, Mapping):
        raw_rel = orch.get("universe_tickers_path")
    rel = (
        raw_rel.strip()
        if isinstance(raw_rel, str) and raw_rel.strip()
        else "universe_tickers.yaml"
    )
    candidate = Path(rel)
    return (
        candidate
        if candidate.is_absolute()
        else paths.resolved_config_dir() / candidate
    ).resolve()


def resolve_effective_ml_artifact_dir(
    paths: FinIntelPathsResource | None,
    *,
    explicit_dir: str | None = None,
) -> Path:
    """Resolve ML artifact directory: explicit > FININTEL_ML_ARTIFACT_DIR > settings.yaml > metadata/ml_models."""
    project_root = paths.resolved_project_root() if paths is not None else None
    if explicit_dir is not None:
        raw = explicit_dir.strip()
        if not raw:
            raise ContractViolationError(
                "PublishMartsConfig.ml_model_dir must be non-empty when specified."
            )
        return resolved_ml_models_dir(artifact_dir=raw, project_root=project_root)

    env_dir = os.getenv("FININTEL_ML_ARTIFACT_DIR", "").strip()
    if env_dir:
        return resolved_ml_models_dir(artifact_dir=env_dir, project_root=project_root)

    settings = (
        paths.load_settings_dict()
        if paths is not None
        else load_settings_mapping(DEFAULT_SETTINGS_PATH)
    )
    orch = settings.get("orchestration")
    if isinstance(orch, Mapping):
        raw_cfg = orch.get("ml_artifact_dir")
        if isinstance(raw_cfg, str) and raw_cfg.strip():
            trimmed = raw_cfg.strip()
            if paths is not None:
                default_data_root = (paths.resolved_project_root() / "data").resolve()
                if (
                    trimmed == "../data/metadata/ml_models"
                    and paths.resolved_data_root() != default_data_root
                ):
                    return (paths.resolved_metadata_dir() / "ml_models").resolve()
            cfg_base = (
                paths.resolved_config_dir()
                if paths is not None
                else DEFAULT_SETTINGS_PATH.parent
            )
            cand = Path(trimmed)
            return (cand if cand.is_absolute() else cfg_base / cand).resolve()

    if paths is not None:
        return resolved_ml_models_dir(
            metadata_dir=paths.resolved_metadata_dir(),
            project_root=paths.resolved_project_root(),
        )
    return resolved_ml_models_dir()


def parse_bctc_feed_entries(raw_bytes: bytes) -> list[tuple[str, date]]:
    """Parse ticker + publication date pairs from a JSON BCTC disclosure feed."""
    try:
        decoded = json.loads(raw_bytes.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return []
    items_obj: object = decoded
    if isinstance(decoded, Mapping):
        items_obj = decoded.get("data") or decoded.get("items") or []
        if isinstance(items_obj, Mapping):
            items_obj = items_obj.get("items") or items_obj.get("results") or []
    if not isinstance(items_obj, list):
        return []
    parsed: list[tuple[str, date]] = []
    seen: set[tuple[str, date]] = set()
    for entry in items_obj:
        if not isinstance(entry, Mapping):
            continue
        raw_ticker = (
            entry.get("ticker") or entry.get("symbol") or entry.get("organCode") or ""
        )
        raw_date = (
            entry.get("publicDate")
            or entry.get("published_at")
            or entry.get("pub_date")
            or ""
        )
        if not isinstance(raw_ticker, str) or not isinstance(raw_date, str):
            continue
        ticker = raw_ticker.strip().upper()
        date_prefix = raw_date.strip()[:10]
        if not ticker or len(date_prefix) != 10:
            continue
        try:
            pub_date = date.fromisoformat(date_prefix)
        except ValueError:
            continue
        pair = (ticker, pub_date)
        if pair not in seen:
            seen.add(pair)
            parsed.append(pair)
    return parsed


def normalize_retrain_reg_path(
    raw_value: object, paths: FinIntelPathsResource, target_mode: str
) -> str | None:
    """Normalize configured regulatory_events_path to a confined relative POSIX path."""
    if isinstance(raw_value, str) and raw_value.strip():
        text = raw_value.strip()
        cand = Path(text)
        if (
            cand.is_absolute()
            or PurePosixPath(text).is_absolute()
            or PureWindowsPath(text).is_absolute()
        ):
            resolved = cand.resolve()
            for base in (
                paths.resolved_data_root(),
                paths.resolved_project_root(),
                paths.resolved_config_dir(),
            ):
                if resolved.is_relative_to(base):
                    return resolved.relative_to(base).as_posix()
        return text.replace("\\", "/")
    if target_mode == "REGULATORY_DISTRESS":
        return "regulatory_ledger/regulatory_events.parquet"
    return None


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
    return resolve_effective_ml_artifact_dir(paths, explicit_dir=config.ml_model_dir)


def load_freshest_leading_disclosure_events_from_data_root(
    data_root: Path,
) -> pl.DataFrame | None:
    """Load freshest optional leading disclosure events Parquet by mtime from ``data_root / regulatory_ledger``."""
    reg_dir = data_root / "regulatory_ledger"
    existing: list[tuple[int, bool, Path]] = []
    for filename in (
        "leading_disclosure_events.parquet",
        "leading_disclosure_events_685.parquet",
    ):
        candidate = reg_dir / filename
        if candidate.is_file():
            try:
                mtime_ns = candidate.stat().st_mtime_ns
            except OSError:
                continue
            existing.append(
                (mtime_ns, filename == "leading_disclosure_events.parquet", candidate)
            )
    if not existing:
        return None
    existing.sort(key=lambda item: (item[0], item[1]), reverse=True)
    chosen = existing[0][2]
    from finintel.analytics.disclosure_signals import (
        validate_leading_disclosure_events,
    )

    try:
        raw_lde = pl.read_parquet(chosen)
    except (OSError, pl.exceptions.PolarsError) as exc:
        raise ContractViolationError(
            f"Optional leading disclosure ledger is unreadable: {chosen}"
        ) from exc
    return validate_leading_disclosure_events(raw_lde)


def _load_optional_leading_disclosure_events_from_data_root(
    data_root: Path,
) -> pl.DataFrame | None:
    return load_freshest_leading_disclosure_events_from_data_root(data_root)


def load_optional_regulatory_events_from_data_root(
    data_root: Path,
) -> pl.DataFrame | None:
    """Load optional ``regulatory_ledger/regulatory_events.parquet`` when present on disk."""
    candidate = data_root / "regulatory_ledger" / "regulatory_events.parquet"
    if not candidate.is_file():
        return None
    try:
        raw_reg = pl.read_parquet(candidate)
    except (OSError, pl.exceptions.PolarsError) as exc:
        raise ContractViolationError(
            f"Optional regulatory events ledger is unreadable: {candidate}"
        ) from exc
    return validate_regulatory_events(raw_reg)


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
    elif effective_mode == "incremental_score" and paths is not None:
        regulatory_events_df = load_optional_regulatory_events_from_data_root(
            paths.resolved_data_root()
        )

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
