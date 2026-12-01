"""Layer 0 thin handler publishing validated curated tables as an atomic Layer 3 snapshot.

Verified Sources:
- DuckLake Official Documentation: https://ducklake.select/docs/stable/
- Polars Parquet I/O (single-read in-memory reuse): https://docs.pola.rs/
- Internal Layer 3 contract: docs/v2_specs/04_STREAM_B1_LAYER3_DUCKLAKE_STORAGE_AND_CURATED_GC.md
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import polars as pl

from finintel.exceptions import ContractViolationError
from finintel.normalization.supplement_merge import merge_vietcap_supplement_facts
from finintel.pipeline.runner import StepContext, StepOutcome
from finintel.pipeline.state_store import StateStore
from finintel.quality.io import CLEAN_FACTS_TABLE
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
from finintel.transform.incremental import TRANSFORM_STATE_FILENAME
from finintel.transform.publish_service import (
    PipelinePublishService,
    build_snapshot_id,
    resolve_effective_storage_config,
)

_snapshot_id_for_run = build_snapshot_id


class PublishHandler:
    """Thin Layer 0 wrapper delegating atomic snapshot creation to ``PipelinePublishService``."""

    def __init__(
        self,
        state: StateStore,
        config_dir: Path,
        analytics_settings: Mapping[str, object],
        *,
        storage_settings: Mapping[str, object] | None = None,
        keep_snapshots: int = 2,
    ) -> None:
        self.state = state
        self.config_dir = config_dir
        self.analytics_settings = analytics_settings
        self.storage_settings = dict(storage_settings) if storage_settings else {}
        self.keep_snapshots = keep_snapshots

    def __call__(self, context: StepContext) -> StepOutcome:
        data_root = self.state.data_root
        curated = data_root / "curated"
        quality_dir = curated / "quality" / context.run_id
        analytics_dir = curated / "analytics" / context.run_id
        norm_dir = curated / "financial_facts" / context.run_id

        storage_config = resolve_effective_storage_config(
            self.storage_settings or None,
            config_dir=self.config_dir,
            data_root=data_root,
            project_root=self.config_dir.resolve().parent,
            keep_snapshots=(
                None if self.storage_settings else max(2, self.keep_snapshots)
            ),
        )

        facts_path = quality_dir / CLEAN_FACTS_TABLE
        if not facts_path.is_file():
            facts_path = norm_dir / "financial_facts.parquet"
        if not facts_path.is_file():
            raise ContractViolationError(
                "Publish requires clean financial_facts.parquet from QUALITY_GATE_1 or NORMALIZE."
            )

        issuers_setting = self.analytics_settings.get("issuers_path")
        issuers_path = (
            (self.config_dir / str(issuers_setting)).resolve()
            if isinstance(issuers_setting, str) and issuers_setting.strip()
            else curated / "issuers.parquet"
        )
        if not issuers_path.is_file():
            raise ContractViolationError(
                "Publish requires issuers.parquet in curated storage."
            )

        # Read clean_financial_facts.parquet exactly ONCE and merge any cached supplement.
        try:
            facts_df = merge_vietcap_supplement_facts(
                pl.read_parquet(facts_path), curated_root=curated
            )
        except (OSError, pl.exceptions.PolarsError) as exc:
            raise ContractViolationError(
                "Unable to read clean financial_facts.parquet for publication."
            ) from exc

        as_of = self._resolve_as_of(analytics_dir, context.run_id)
        analytics_tables: dict[str, TableInput] = {}
        for table_name in (
            RATIOS_TABLE,
            BENCHMARKS_TABLE,
            RED_FLAGS_TABLE,
            ML_SCORES_TABLE,
            MODEL_CARD_META_TABLE,
            PIT_VALUATION_MART_TABLE,
        ):
            candidate = analytics_dir / table_name
            if candidate.is_file():
                analytics_tables[table_name] = candidate

        quality_tables: dict[str, TableInput] = {}
        for table_name in (QUALITY_SUMMARY_TABLE, AUDIT_QUARANTINE_TABLE):
            candidate = quality_dir / table_name
            if not candidate.is_file():
                candidate = analytics_dir / table_name
            if candidate.is_file():
                quality_tables[table_name] = candidate

        next_transform_state: Mapping[str, object] | None = None
        next_state_path = analytics_dir / "_next_transform_state.json"
        if next_state_path.is_file():
            try:
                loaded_state = json.loads(next_state_path.read_text(encoding="utf-8"))
                if isinstance(loaded_state, Mapping):
                    next_transform_state = loaded_state
            except (OSError, ValueError):
                next_transform_state = None

        result = PipelinePublishService().publish_tables(
            state_store=self.state,
            data_root=data_root,
            storage_config=storage_config,
            run_id=context.run_id,
            as_of=as_of,
            issuers=issuers_path,
            clean_facts=facts_df,
            analytics_tables=analytics_tables,
            quality_tables=quality_tables,
            unmapped_metrics_path=norm_dir / "unmapped_metrics.parquet",
            metadata={
                "run_id": context.run_id,
                "source": context.request.source,
                "as_of": as_of.isoformat(),
            },
            next_transform_state=next_transform_state,
            transform_state_path=self.state.metadata_dir / TRANSFORM_STATE_FILENAME,
            finish_state_run=False,
            sync_ops_qa=True,
        )
        return StepOutcome(snapshot_id=result.snapshot_id)

    def _resolve_as_of(self, analytics_dir: Path, run_id: str) -> date:
        meta_path = analytics_dir / "_analytics_meta.json"
        if meta_path.is_file():
            try:
                content = json.loads(meta_path.read_text(encoding="utf-8"))
                raw_as_of = content.get("as_of")
                if isinstance(raw_as_of, str):
                    return date.fromisoformat(raw_as_of)
            except (OSError, ValueError):
                pass
        run = self.state.get_run(run_id)
        started = run.get("started_at") if run is not None else None
        if isinstance(started, str):
            return (
                datetime.fromisoformat(started)
                .astimezone(timezone(timedelta(hours=7)))
                .date()
            )
        return datetime.now(timezone(timedelta(hours=7))).date()
