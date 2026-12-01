"""Shared CLI + Dagster snapshot publication service and storage config resolver (T4.3).

Verified Sources:
    - DuckLake Official Documentation: https://ducklake.select/docs/stable/
    - Polars Parquet I/O: https://docs.pola.rs/
    - tasks/plan.md & tasks/todo.md (Phase 4 T4.3: single shared publish path)
"""

from __future__ import annotations

import importlib
import logging
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path

import polars as pl

from finintel.exceptions import ContractViolationError
from finintel.pipeline.state_store import StateStore
from finintel.storage.ducklake_store import (
    CatalogDriver,
    DuckLakeStore,
    StorageBackend,
    StorageCatalogConfig,
    StorageConfig,
    StorageRetentionConfig,
    validate_sql_identifier,
)
from finintel.storage.manifest_export import (
    build_filings_manifest_snapshot,
    build_latest_facts_table,
)
from finintel.storage.object_store import ObjectStoreConfig
from finintel.storage.schemas import FILINGS_MANIFEST_TABLE
from finintel.storage.snapshot_publisher import SnapshotPublisher, TableInput
from finintel.transform.incremental import write_transform_state

logger = logging.getLogger("finintel.transform.publish_service")


def _resolve_under(base: Path, raw_path: str) -> Path:
    candidate = Path(raw_path)
    return (candidate if candidate.is_absolute() else base / candidate).resolve()


def build_snapshot_id(run_id: str) -> str:
    """Build canonical snapshot identifier ``snap_<YYYYMMDDTHHMMSSZ>_<run_slug>``."""
    safe = re.sub(r"[^A-Za-z0-9_-]", "", run_id)[:24] or "run"
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    return f"snap_{stamp}_{safe}"


def resolve_effective_storage_config(
    raw_storage: Mapping[str, object] | None,
    *,
    config_dir: Path,
    data_root: Path,
    project_root: Path | None = None,
    backend: str | None = None,
    catalog_driver: str | None = None,
    postgres_dsn_env: str | None = None,
    lakehouse_data_path: str | None = None,
    catalog_alias: str | None = None,
    keep_snapshots: int | None = None,
    min_snapshot_age_seconds: int | None = None,
    curated_keep_runs: int | None = None,
    publish_unmapped: bool | None = None,
    override_data_path: bool | None = None,
) -> StorageConfig:
    """Resolve effective ``StorageConfig`` honoring settings, resource overrides, and env vars."""
    if raw_storage is not None and not isinstance(raw_storage, Mapping):
        raise ContractViolationError("settings.yaml 'storage' must be a mapping.")

    resolved_data_root = data_root.resolve()
    resolved_project = (
        project_root.resolve()
        if project_root is not None
        else config_dir.resolve().parent
    )
    default_data_root = (resolved_project / "data").resolve()

    effective_raw_storage: Mapping[str, object] | None = raw_storage
    if isinstance(raw_storage, Mapping) and (
        bool(os.getenv("FININTEL_DATA_ROOT", "").strip())
        or resolved_data_root != default_data_root
    ):
        rebased = dict(raw_storage)
        if rebased.get("data_path") == "../data/lakehouse/data" or bool(
            os.getenv("FININTEL_DATA_ROOT", "").strip()
        ):
            rebased.pop("data_path", None)
        effective_raw_storage = rebased

    base = StorageConfig.from_mapping(
        effective_raw_storage,
        config_dir=config_dir,
        data_root=resolved_data_root,
    )

    pg_env_override = os.getenv("FININTEL_DUCKLAKE_PG_DSN_ENV", "").strip()
    pg_env = (
        postgres_dsn_env.strip()
        if postgres_dsn_env is not None
        else (pg_env_override or base.catalog.postgres_dsn_env)
    )
    if not pg_env:
        raise ContractViolationError(
            "StorageResource.postgres_dsn_env must be non-empty."
        )

    env_driver = os.getenv("FININTEL_DUCKLAKE_CATALOG_DRIVER", "").strip().lower()
    raw_driver = (
        catalog_driver.strip().lower()
        if catalog_driver is not None
        else (env_driver or base.catalog.driver)
    )
    if raw_driver != "postgres":
        raise ContractViolationError(
            f"Only 'postgres' catalog_driver is supported, got {raw_driver!r}."
        )
    effective_driver: CatalogDriver = "postgres"

    env_backend = os.getenv("FININTEL_STORAGE_BACKEND", "").strip().lower()
    effective_backend: StorageBackend
    if backend is None:
        if env_backend:
            if env_backend not in ("ducklake", "parquet"):
                raise ContractViolationError(
                    "FININTEL_STORAGE_BACKEND must be 'ducklake' or 'parquet'."
                )
            effective_backend = "ducklake" if env_backend == "ducklake" else "parquet"
        elif isinstance(raw_storage, Mapping) and "backend" in raw_storage:
            effective_backend = base.backend
        elif os.getenv(pg_env, "").strip():
            effective_backend = "ducklake"
        else:
            effective_backend = base.backend
    elif backend in ("ducklake", "parquet"):
        effective_backend = "ducklake" if backend == "ducklake" else "parquet"
    else:
        raise ContractViolationError(
            f"StorageResource.backend must be 'ducklake' or 'parquet', got {backend!r}."
        )

    lake_data = (
        _resolve_under(resolved_project, lakehouse_data_path)
        if lakehouse_data_path is not None
        else base.data_path
    )
    alias = (
        validate_sql_identifier(catalog_alias, label="catalog_alias")
        if catalog_alias is not None
        else base.catalog_alias
    )

    keep_snaps = (
        keep_snapshots if keep_snapshots is not None else base.retention.keep_snapshots
    )
    min_age = (
        min_snapshot_age_seconds
        if min_snapshot_age_seconds is not None
        else base.retention.min_snapshot_age_seconds
    )
    curated_keep = (
        curated_keep_runs
        if curated_keep_runs is not None
        else base.retention.curated_keep_runs
    )
    if keep_snaps < 2:
        raise ContractViolationError("keep_snapshots must be >= 2.")
    if min_age < 0:
        raise ContractViolationError("min_snapshot_age_seconds must be >= 0.")
    if curated_keep < 1:
        raise ContractViolationError("curated_keep_runs must be >= 1.")

    eff_publish_unmapped = (
        publish_unmapped if publish_unmapped is not None else base.publish_unmapped
    )
    eff_override_data_path = (
        override_data_path
        if override_data_path is not None
        else base.override_data_path
    )

    env_object_store = ObjectStoreConfig.from_env()
    effective_object_store = (
        env_object_store if env_object_store.is_remote else base.object_store
    )

    return StorageConfig(
        backend=effective_backend,
        catalog=StorageCatalogConfig(
            driver=effective_driver,
            postgres_dsn_env=pg_env,
        ),
        data_path=lake_data,
        catalog_alias=alias,
        retention=StorageRetentionConfig(
            keep_snapshots=keep_snaps,
            min_snapshot_age_seconds=min_age,
            curated_keep_runs=curated_keep,
        ),
        publish_unmapped=eff_publish_unmapped,
        override_data_path=eff_override_data_path,
        object_store=effective_object_store,
    )


@dataclass(frozen=True)
class PublishResult:
    """Result metadata returned by ``PipelinePublishService.publish_tables``."""

    snapshot_id: str
    backend: str
    published_tables: tuple[str, ...]
    pub_info: dict[str, object]
    qa_synced_count: int


class PipelinePublishService:
    """Single shared publisher ensuring parity between Dagster and CLI publication."""

    def publish_tables(
        self,
        *,
        state_store: StateStore,
        data_root: Path,
        storage_config: StorageConfig,
        run_id: str,
        as_of: date,
        issuers: TableInput,
        clean_facts: pl.DataFrame,
        analytics_tables: Mapping[str, TableInput],
        quality_tables: Mapping[str, TableInput] | None = None,
        unmapped_metrics_path: Path | None = None,
        metadata: Mapping[str, object] | None = None,
        next_transform_state: Mapping[str, object] | None = None,
        transform_state_path: Path | None = None,
        snapshot_id: str | None = None,
        finish_state_run: bool = False,
        sync_ops_qa: bool = True,
        ops_pg_dsn: str | None = None,
    ) -> PublishResult:
        """Assemble serving helpers, publish atomically, persist state, and sync Ops QA."""
        latest_facts = build_latest_facts_table(clean_facts, as_of=as_of)
        filings_manifest = build_filings_manifest_snapshot(state_store, clean_facts)

        tables: dict[str, TableInput] = {
            "issuers.parquet": issuers,
            "financial_facts.parquet": clean_facts,
            "latest_facts.parquet": latest_facts,
            FILINGS_MANIFEST_TABLE: filings_manifest,
        }
        for name, tbl in analytics_tables.items():
            tables[name] = tbl
        if quality_tables:
            for name, tbl in quality_tables.items():
                tables[name] = tbl
        if (
            storage_config.publish_unmapped
            and unmapped_metrics_path is not None
            and unmapped_metrics_path.is_file()
        ):
            tables["unmapped_metrics.parquet"] = unmapped_metrics_path

        resolved_snapshot_id = snapshot_id or build_snapshot_id(run_id)
        if storage_config.backend == "ducklake":
            store = DuckLakeStore.from_config(storage_config, state_store=state_store)
            version = store.publish_snapshot(
                resolved_snapshot_id,
                tables,
                run_id=run_id,
                metadata=metadata,
            )
            pub_info: dict[str, object] = {
                "backend": "ducklake",
                "snapshot_id": resolved_snapshot_id,
                "ducklake_version": version,
            }
        else:
            publisher = SnapshotPublisher(
                data_root / "published" / "snapshots",
                state_store=state_store,
                keep_snapshots=storage_config.retention.keep_snapshots,
                min_snapshot_age_seconds=storage_config.retention.min_snapshot_age_seconds,
            )
            snapshot_dir = publisher.publish(
                resolved_snapshot_id,
                tables,
                run_id=run_id,
                metadata=metadata,
            )
            pub_info = {
                "backend": "parquet",
                "snapshot_id": resolved_snapshot_id,
                "snapshot_dir": str(snapshot_dir),
            }

        if finish_state_run:
            state_store.finish_run(run_id, "SUCCEEDED", resolved_snapshot_id)

        if next_transform_state is not None and transform_state_path is not None:
            write_transform_state(
                transform_state_path,
                next_transform_state,
                snapshot_id=resolved_snapshot_id,
            )

        qa_synced_count = 0
        if sync_ops_qa:
            try:
                qa_mod = importlib.import_module("finintel.ops.qa_service")
                qa_synced_count = int(
                    qa_mod.sync_ops_qa_queue_from_tables(
                        tables=tables, pg_dsn=ops_pg_dsn
                    )
                )
            except Exception as exc:
                logger.warning(
                    "Post-publish Ops QA queue sync skipped for snapshot %s: %s",
                    resolved_snapshot_id,
                    exc,
                )

        return PublishResult(
            snapshot_id=resolved_snapshot_id,
            backend=str(pub_info.get("backend", storage_config.backend)),
            published_tables=tuple(tables),
            pub_info=pub_info,
            qa_synced_count=qa_synced_count,
        )


__all__ = [
    "PipelinePublishService",
    "PublishResult",
    "build_snapshot_id",
    "resolve_effective_storage_config",
]
