"""Dagster asset, job, and schedule for the isolated ANNUAL-685 ML scoring track (A9)."""

from datetime import date, datetime
import json
import os
from pathlib import Path

import dagster as dg
import polars as pl

from finintel.exceptions import ContractViolationError
from finintel.normalization.supplement_merge import merge_vietcap_supplement_facts
from finintel.orchestration._config_resolvers import resolve_effective_ml_artifact_dir
from finintel.orchestration.assets import VN_TZ
from finintel.orchestration.orphan_pipelines import _resolve_primary_facts
from finintel.orchestration.partitions import PIPELINE_WRITE_POOL
from finintel.orchestration.resources import (
    FinIntelPathsResource,
    StateStoreResource,
    StorageResource,
)
from finintel.ports.regulatory import validate_regulatory_events

ANNUAL_ML_SCORES_FILENAME = "annual_ml_scores.parquet"


class AnnualMlConfig(dg.Config):
    """Runtime options for ``annual_only_ml_scores_asset``."""

    as_of: str | None = None
    test_year: int | None = None
    walk_forward_n_bootstrap: int = 200


def _atomic_write_json(payload: dict[str, object], target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".json.tmp")
    tmp.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True),
        encoding="utf-8",
    )
    os.replace(tmp, target)


def _atomic_write_parquet(df: pl.DataFrame, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".parquet.tmp")
    df.write_parquet(tmp)
    os.replace(tmp, target)


@dg.asset(
    pool=PIPELINE_WRITE_POOL,
    group_name="marts",
    description="Isolated ANNUAL-685 walk-forward distress model scoring annual-only corporate issuers.",
)
def annual_only_ml_scores_asset(
    context: dg.AssetExecutionContext,
    config: AnnualMlConfig,
    paths: FinIntelPathsResource,
    state: StateStoreResource,
    storage: StorageResource,
) -> dg.MaterializeResult[None]:
    """Train and persist ``curated/annual_ml_scores.parquet`` without altering QUARTER marts."""
    data_root = paths.resolved_data_root()
    issuers_path = paths.resolved_issuers_path()
    reg_path = data_root / "regulatory_ledger" / "regulatory_events.parquet"
    if not issuers_path.is_file() or not reg_path.is_file():
        return dg.MaterializeResult(metadata={"status": "SKIPPED_NO_INPUT", "rows": 0})
    primary_facts = _resolve_primary_facts(paths, storage)
    if primary_facts is None or primary_facts.is_empty():
        return dg.MaterializeResult(metadata={"status": "SKIPPED_NO_INPUT", "rows": 0})

    as_of_date = (
        date.fromisoformat(config.as_of)
        if config.as_of is not None
        else datetime.now(VN_TZ).date()
    )
    issuers_df = pl.read_parquet(issuers_path)
    reg_df = validate_regulatory_events(pl.read_parquet(reg_path))
    merged_facts = merge_vietcap_supplement_facts(
        primary_facts, curated_root=paths.resolved_curated_root()
    )

    from finintel.ml.supervised.annual_scoring import build_annual_only_ml_artifacts
    from finintel.ml.unsupervised import InsufficientModelData

    try:
        artifacts = build_annual_only_ml_artifacts(
            merged_facts,
            issuers_df,
            reg_df,
            as_of=as_of_date,
            test_year=config.test_year,
            walk_forward_n_bootstrap=config.walk_forward_n_bootstrap,
            run_id=getattr(getattr(context, "run", None), "run_id", None),
        )
    except (InsufficientModelData, ContractViolationError) as exc:
        context.log.warning("ANNUAL-685 scoring skipped due to data volume: %s", exc)
        return dg.MaterializeResult(
            metadata={"status": "SKIPPED_INSUFFICIENT_DATA", "rows": 0}
        )

    scores_out = paths.resolved_curated_root() / ANNUAL_ML_SCORES_FILENAME
    annual_art_dir = resolve_effective_ml_artifact_dir(paths) / "annual_685"
    with state.pipeline_write_lock(timeout=storage.resolve_lock_timeout()):
        _atomic_write_parquet(artifacts.scores_table, scores_out)
        _atomic_write_json(
            artifacts.walk_forward_report,
            annual_art_dir / "annual_evaluation_report.json",
        )
        _atomic_write_json(
            artifacts.run_manifest,
            annual_art_dir / "_annual_ml_run_manifest.json",
        )
    return dg.MaterializeResult(
        metadata={
            "status": "SCORED",
            "rows": artifacts.scores_table.height,
            "annual_only_issuers": len(artifacts.annual_only_issuer_ids),
            "output_path": str(scores_out),
        }
    )


annual_ml_retrain_job = dg.define_asset_job(
    name="annual_ml_retrain_job",
    selection=dg.AssetSelection.assets(annual_only_ml_scores_asset),
    description="Quarterly isolated ANNUAL-685 walk-forward model retrain and annual-only scoring.",
)

annual_ml_retrain_schedule = dg.ScheduleDefinition(
    name="annual_ml_retrain_schedule",
    job=annual_ml_retrain_job,
    cron_schedule="30 2 1 1,4,7,10 *",
    execution_timezone="Asia/Ho_Chi_Minh",
    default_status=dg.DefaultScheduleStatus.RUNNING,
    description="Quarterly 02:30 ICT isolated ANNUAL-685 retrain for annual-only issuers.",
)
