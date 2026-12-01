"""Atomic immutable snapshot publication, physical layout, PG/in-process RWLock, and bounded GC.

Verified Sources:
- DuckDB Parquet Tips (row_group_size & sorted zone maps):
  https://duckdb.org/docs/stable/data/parquet/tips
- PostgreSQL Official Documentation — Advisory Locks (shared & exclusive locks):
  https://www.postgresql.org/docs/16/explicit-locking.html#ADVISORY-LOCKS
- Moerkotte, G. (1998). Small Materialized Aggregates (VLDB 1998).
- Zeng, X. et al. (2023). An Empirical Evaluation of Columnar Storage Formats (PVLDB 17(2)).
- Michael, M. M. (2004) & Hart, T. E. et al. (2007) — two-phase deferred reclamation.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import threading
import time
from collections.abc import Iterator, Mapping
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TypeAlias
from uuid import uuid4

import polars as pl

from finintel.exceptions import ContractViolationError
from finintel.pipeline.state_store import (
    PipelineLockTimeoutError,
    PostgresStateStore,
    StateStore,
)
from finintel.storage.schemas import (
    ANALYTICS_SCHEMAS,
    AUDIT_QUARANTINE_TABLE,
    BENCHMARKS_TABLE,
    FILINGS_MANIFEST_TABLE,
    ISSUERS_SCHEMA,
    ML_SCORES_TABLE,
    MODEL_CARD_META_TABLE,
    OPTIONAL_ANALYTICS_SCHEMAS,
    PIT_VALUATION_MART_TABLE,
    QUALITY_SUMMARY_TABLE,
    RATIOS_TABLE,
    RED_FLAGS_TABLE,
    UNMAPPED_METRICS_SCHEMA,
    canonicalize_financial_facts,
    canonicalize_table,
    validate_analytics_table,
)

logger = logging.getLogger("finintel.storage")
TableInput: TypeAlias = pl.DataFrame | Path
_ALLOW_EMPTY_TABLES = frozenset(OPTIONAL_ANALYTICS_SCHEMAS) | {
    "unmapped_metrics.parquet"
}
DEFAULT_PIPELINE_LOCK_TIMEOUT = 30.0
_RW_LOCKS_GUARD = threading.Lock()
_RW_LOCKS: dict[Path, _InProcessRWLock] = {}
_STAGE_LOCKS: dict[Path, threading.Lock] = {}


class _InProcessRWLock:
    """Thread-safe reader-writer lock for standalone local Parquet directories."""

    def __init__(self) -> None:
        self._cond = threading.Condition()
        self._readers = 0
        self._writer = False

    def acquire_read(self, timeout: float = -1) -> None:
        deadline = None if timeout < 0 else time.monotonic() + timeout
        with self._cond:
            while self._writer:
                remaining = None if deadline is None else deadline - time.monotonic()
                if remaining is not None and remaining <= 0:
                    raise PipelineLockTimeoutError(
                        "Timed out waiting for snapshot read lock."
                    )
                self._cond.wait(timeout=remaining)
            self._readers += 1

    def release_read(self) -> None:
        with self._cond:
            self._readers = max(0, self._readers - 1)
            if self._readers == 0:
                self._cond.notify_all()

    def acquire_write(self, timeout: float = -1) -> None:
        deadline = None if timeout < 0 else time.monotonic() + timeout
        with self._cond:
            while self._writer or self._readers > 0:
                remaining = None if deadline is None else deadline - time.monotonic()
                if remaining is not None and remaining <= 0:
                    raise PipelineLockTimeoutError(
                        "Timed out waiting for snapshot write lock."
                    )
                self._cond.wait(timeout=remaining)
            self._writer = True

    def release_write(self) -> None:
        with self._cond:
            self._writer = False
            self._cond.notify_all()


def _in_process_rw_lock(root: Path) -> _InProcessRWLock:
    resolved = root.resolve()
    with _RW_LOCKS_GUARD:
        lock = _RW_LOCKS.get(resolved)
        if lock is None:
            lock = _InProcessRWLock()
            _RW_LOCKS[resolved] = lock
        return lock


def _stage_mutex(root: Path) -> threading.Lock:
    resolved = root.resolve()
    with _RW_LOCKS_GUARD:
        lock = _STAGE_LOCKS.get(resolved)
        if lock is None:
            lock = threading.Lock()
            _STAGE_LOCKS[resolved] = lock
        return lock


def _has_pg_state_dsn() -> bool:
    return bool(
        os.getenv("FININTEL_STATE_PG_DSN", "").strip()
        or os.getenv("FININTEL_APP_PG_DSN", "").strip()
    )


@dataclass(frozen=True)
class TablePhysicalLayout:
    """Physical sort order and Parquet row-group sizing for one Layer 3 table."""

    sort_by: tuple[str, ...]
    row_group_size: int


TABLE_PHYSICAL_LAYOUT: Mapping[str, TablePhysicalLayout] = {
    "financial_facts.parquet": TablePhysicalLayout(
        sort_by=(
            "issuer_id",
            "statement_scope",
            "period_type",
            "period_end_date",
            "metric_id",
        ),
        row_group_size=25_000,
    ),
    "latest_facts.parquet": TablePhysicalLayout(
        sort_by=(
            "issuer_id",
            "statement_scope",
            "period_type",
            "period_end_date",
            "metric_id",
        ),
        row_group_size=25_000,
    ),
    RATIOS_TABLE: TablePhysicalLayout(
        sort_by=(
            "issuer_id",
            "statement_scope",
            "period_type",
            "period_end_date",
        ),
        row_group_size=2_000,
    ),
    BENCHMARKS_TABLE: TablePhysicalLayout(
        sort_by=(
            "statement_scope",
            "period_type",
            "metric_or_ratio_name",
            "period_end_date",
            "peer_group_level",
            "icb_code_used",
            "issuer_id",
        ),
        row_group_size=25_000,
    ),
    RED_FLAGS_TABLE: TablePhysicalLayout(
        sort_by=("issuer_id", "period_end_date"),
        row_group_size=2_000,
    ),
    ML_SCORES_TABLE: TablePhysicalLayout(
        sort_by=("issuer_id", "period_end_date"),
        row_group_size=2_000,
    ),
    QUALITY_SUMMARY_TABLE: TablePhysicalLayout(
        sort_by=("issuer_id", "period_end_date"),
        row_group_size=2_000,
    ),
    AUDIT_QUARANTINE_TABLE: TablePhysicalLayout(
        sort_by=("issuer_id", "period_end_date"),
        row_group_size=2_000,
    ),
    FILINGS_MANIFEST_TABLE: TablePhysicalLayout(
        sort_by=("filing_id",),
        row_group_size=25_000,
    ),
    MODEL_CARD_META_TABLE: TablePhysicalLayout(
        sort_by=("model_card_id",),
        row_group_size=100,
    ),
    PIT_VALUATION_MART_TABLE: TablePhysicalLayout(
        sort_by=("issuer_id", "statement_scope", "period_type", "period_end_date"),
        row_group_size=10_000,
    ),
    "issuers.parquet": TablePhysicalLayout(
        sort_by=("ticker", "issuer_id"),
        row_group_size=5_000,
    ),
    "unmapped_metrics.parquet": TablePhysicalLayout(
        sort_by=("issuer_id", "period_end_date"),
        row_group_size=25_000,
    ),
}

KNOWN_TABLES: frozenset[str] = frozenset(TABLE_PHYSICAL_LAYOUT)
KNOWN_CATALOG_TABLES: frozenset[str] = frozenset(
    name.removesuffix(".parquet") for name in KNOWN_TABLES
)


def sort_table_for_storage(filename: str, frame: pl.DataFrame) -> pl.DataFrame:
    """Physically sort a Layer 3 table according to ``TABLE_PHYSICAL_LAYOUT``."""
    layout = TABLE_PHYSICAL_LAYOUT.get(filename)
    if layout is None or frame.height <= 1:
        return frame
    sort_cols = [col for col in layout.sort_by if col in frame.columns]
    if not sort_cols:
        return frame
    return frame.sort(sort_cols, nulls_last=True)


def row_group_size_for_table(filename: str) -> int:
    """Return the configured Parquet row group size for a Layer 3 table."""
    layout = TABLE_PHYSICAL_LAYOUT.get(filename)
    return layout.row_group_size if layout is not None else 25_000


def prepare_storage_table(filename: str, table: pl.DataFrame) -> pl.DataFrame:
    """Canonicalize and validate a Layer 3 table against its storage contract."""
    if filename in {"financial_facts.parquet", "latest_facts.parquet"}:
        return canonicalize_financial_facts(table)
    if filename == "issuers.parquet":
        return canonicalize_table(table, ISSUERS_SCHEMA)
    if filename == "unmapped_metrics.parquet":
        return canonicalize_table(table, UNMAPPED_METRICS_SCHEMA)
    if filename in ANALYTICS_SCHEMAS:
        validate_analytics_table(filename, table)
    return table


@contextmanager
def snapshot_read_lock(
    root: Path, *, state_store: StateStore | None = None, timeout: float = -1
) -> Iterator[None]:
    """Acquire a shared snapshot read lock via PostgreSQL advisory lock or local RWLock."""
    resolved = root.resolve()
    local_rw = _in_process_rw_lock(resolved)
    local_rw.acquire_read(timeout=timeout)
    try:
        if state_store is not None or _has_pg_state_dsn():
            store = state_store or PostgresStateStore(data_root=resolved)
            with store.advisory_lock(
                f"snapshot:{resolved.as_posix()}", timeout=timeout, shared=True
            ):
                yield
        else:
            yield
    finally:
        local_rw.release_read()


@contextmanager
def snapshot_write_lock(
    root: Path, *, state_store: StateStore | None = None, timeout: float = -1
) -> Iterator[None]:
    """Acquire an exclusive snapshot write lock via PostgreSQL advisory lock or local RWLock."""
    resolved = root.resolve()
    local_rw = _in_process_rw_lock(resolved)
    local_rw.acquire_write(timeout=timeout)
    try:
        if state_store is not None or _has_pg_state_dsn():
            store = state_store or PostgresStateStore(data_root=resolved)
            with store.advisory_lock(
                f"snapshot:{resolved.as_posix()}", timeout=timeout, shared=False
            ):
                yield
        else:
            yield
    finally:
        local_rw.release_write()


@contextmanager
def pipeline_write_lock(
    lock_target: StateStore | Path | None = None,
    *,
    timeout: float = DEFAULT_PIPELINE_LOCK_TIMEOUT,
) -> Iterator[None]:
    """Serialize all storage writers (publish, maintain, rollback, curated_gc) via PostgreSQL."""
    if isinstance(lock_target, StateStore):
        with lock_target.advisory_lock("pipeline_write", timeout=timeout):
            yield
        return
    data_root = lock_target.parent if isinstance(lock_target, Path) else None
    store = PostgresStateStore(data_root=data_root)
    with store.advisory_lock("pipeline_write", timeout=timeout):
        yield


class SnapshotPublisher:
    """Stage a complete sorted Parquet snapshot, atomically activate it, then retain N."""

    def __init__(
        self,
        snapshots_root: Path,
        *,
        state_store: StateStore | None = None,
        keep_snapshots: int = 2,
        min_snapshot_age_seconds: int = 0,
    ) -> None:
        if type(keep_snapshots) is not int or keep_snapshots < 2:
            raise ValueError("At least two snapshots are required for rollback safety.")
        if type(min_snapshot_age_seconds) is not int or min_snapshot_age_seconds < 0:
            raise ValueError("min_snapshot_age_seconds must be a non-negative integer.")
        self.root = snapshots_root.resolve()
        self.state_store = state_store
        self.keep_snapshots = keep_snapshots
        self.min_snapshot_age_seconds = min_snapshot_age_seconds
        self._stage_lock = _stage_mutex(self.root)

    def publish(
        self,
        snapshot_id: str,
        tables: Mapping[str, TableInput],
        run_id: str | None = None,
        metadata: Mapping[str, object] | None = None,
    ) -> Path:
        """Publish sorted Parquet tables under ``snap_<id>`` and return its directory."""

        self._validate_snapshot_id(snapshot_id)
        if not tables:
            raise ValueError("A snapshot must contain at least one Parquet table.")
        if self.state_store is not None and run_id is None:
            raise ValueError("run_id is required when publishing with a StateStore.")
        self.root.mkdir(parents=True, exist_ok=True)
        writer_ctx = (
            pipeline_write_lock(self.state_store)
            if self.state_store is not None
            else nullcontext()
        )
        with writer_ctx, self._stage_lock:
            staging = self.root / f"_tmp_{snapshot_id}"
            shutil.rmtree(staging, ignore_errors=True)
            staging.mkdir()
            try:
                for filename, table in tables.items():
                    self._write_table(staging, filename, table)
                enriched_meta = dict(metadata) if metadata is not None else {}
                if run_id is not None:
                    enriched_meta.setdefault("run_id", run_id)
                    if self.state_store is not None and (
                        enriched_meta.get("git_commit_sha") is None
                        or enriched_meta.get("dagster_run_id") is None
                    ):
                        run_row = self.state_store.get_run(run_id)
                        if run_row is not None:
                            if enriched_meta.get(
                                "git_commit_sha"
                            ) is None and isinstance(
                                run_row.get("git_commit_sha"), str
                            ):
                                enriched_meta["git_commit_sha"] = run_row[
                                    "git_commit_sha"
                                ]
                            raw_args = run_row.get("cli_args_json")
                            if enriched_meta.get(
                                "dagster_run_id"
                            ) is None and isinstance(raw_args, str):
                                try:
                                    parsed_args = json.loads(raw_args)
                                except ValueError:
                                    parsed_args = None
                                if isinstance(parsed_args, dict) and isinstance(
                                    parsed_args.get("dagster_run_id"), str
                                ):
                                    enriched_meta["dagster_run_id"] = parsed_args[
                                        "dagster_run_id"
                                    ]
                meta = {
                    **enriched_meta,
                    "snapshot_id": snapshot_id,
                    "published_at": datetime.now(UTC).isoformat(),
                    "files": sorted(tables),
                }
                (staging / "_snapshot_meta.json").write_text(
                    json.dumps(meta, ensure_ascii=False, sort_keys=True, default=str),
                    encoding="utf-8",
                )
                self._verify(staging, tables)
                with snapshot_write_lock(self.root, state_store=self.state_store):
                    self._remove_staging_directories(preserve=staging)
                    destination = self.root / snapshot_id
                    if destination.exists():
                        if (
                            self.state_store is not None
                            and snapshot_id
                            not in self.state_store.published_snapshot_ids()
                        ):
                            self._remove_snapshot(destination)
                        if destination.exists():
                            raise FileExistsError(destination)
                    os.replace(staging, destination)
                    if self.state_store is not None and run_id is not None:
                        try:
                            self.state_store.publish_snapshot(run_id, snapshot_id)
                        except BaseException:
                            if not self._is_snapshot_committed(snapshot_id):
                                shutil.rmtree(destination, ignore_errors=True)
                            raise
                    self._collect_garbage_unlocked()
                    return destination
            except BaseException:
                shutil.rmtree(staging, ignore_errors=True)
                raise

    publish_snapshot = publish

    def _is_snapshot_committed(self, snapshot_id: str) -> bool:
        if self.state_store is None:
            return False
        try:
            active = self.state_store.active_snapshot()
            if active is not None and str(active.get("snapshot_id")) == snapshot_id:
                return True
            return snapshot_id in self.state_store.published_snapshot_ids()
        except Exception:
            return True

    def collect_garbage(self) -> None:
        """Delete abandoned staging directories and aged snapshots beyond retention."""

        self.root.mkdir(parents=True, exist_ok=True)
        writer_ctx = (
            pipeline_write_lock(self.state_store)
            if self.state_store is not None
            else nullcontext()
        )
        with writer_ctx, snapshot_write_lock(self.root, state_store=self.state_store):
            self._collect_garbage_unlocked()

    def _collect_garbage_unlocked(self) -> None:
        """Run garbage collection while the caller holds the exclusive snapshot lock."""

        self._remove_staging_directories()
        snapshots = {
            path.name: path
            for path in self.root.iterdir()
            if path.is_dir() and path.name.startswith("snap_")
        }
        if self.state_store is None:
            ordered_ids = sorted(
                snapshots,
                key=lambda snapshot_id: (
                    snapshots[snapshot_id].stat().st_mtime_ns,
                    snapshot_id,
                ),
                reverse=True,
            )
            keep = set(ordered_ids[: self.keep_snapshots])
        else:
            ordered_ids = list(
                dict.fromkeys(
                    snapshot_id
                    for snapshot_id in self.state_store.published_snapshot_ids()
                    if snapshot_id in snapshots
                )
            )
            keep = set(ordered_ids[: self.keep_snapshots])
            active = self.state_store.active_snapshot()
            if active is not None and active.get("snapshot_id") is not None:
                keep.add(str(active["snapshot_id"]))

        now = time.time()
        for snapshot_id, path in snapshots.items():
            if snapshot_id in keep:
                continue
            if self.min_snapshot_age_seconds > 0:
                try:
                    age_seconds = now - path.stat().st_mtime
                except OSError:
                    continue
                if age_seconds < self.min_snapshot_age_seconds:
                    continue
            self._remove_snapshot(path)

    @staticmethod
    def _remove_snapshot(path: Path) -> bool:
        """Atomically quarantine then remove a directory, deferring safely on Windows locks."""
        quarantined = path.parent / f"_tmp_gc_{path.name}_{uuid4().hex[:8]}"
        try:
            os.replace(path, quarantined)
        except OSError:
            # On Windows, renaming a directory with an open file handle raises
            # PermissionError before any file is unlinked, keeping the snapshot
            # intact and its mtime unchanged until the next GC cycle.
            logger.warning(
                "Deferred removal of locked snapshot directory",
                extra={
                    "event": "snapshot_gc_deferred",
                    "details": {"snapshot": path.name},
                },
            )
            return False
        try:
            shutil.rmtree(quarantined)
        except OSError:
            logger.warning(
                "Incomplete cleanup of quarantined snapshot directory",
                extra={
                    "event": "snapshot_gc_incomplete",
                    "details": {"snapshot": path.name},
                },
            )
        return True

    def _write_table(self, staging: Path, filename: str, table: TableInput) -> None:
        if (
            Path(filename).name != filename
            or ":" in filename
            or not filename.endswith(".parquet")
        ):
            raise ValueError(f"Snapshot table must be a Parquet filename: {filename}")
        destination = staging / filename
        if isinstance(table, pl.DataFrame):
            table_frame = table
        else:
            source = table.resolve()
            if not source.is_file():
                raise FileNotFoundError(source)
            try:
                table_frame = pl.read_parquet(source)
            except (OSError, pl.exceptions.PolarsError) as exc:
                raise ContractViolationError(
                    f"Unable to read Parquet table {filename}."
                ) from exc

        table_frame = self._prepare_table(filename, table_frame)
        if table_frame.is_empty() and filename not in _ALLOW_EMPTY_TABLES:
            raise ValueError(f"Snapshot table is empty: {filename}")

        sorted_frame = sort_table_for_storage(filename, table_frame)
        sorted_frame.write_parquet(
            destination,
            row_group_size=row_group_size_for_table(filename),
        )

    @staticmethod
    def _prepare_table(filename: str, table: pl.DataFrame) -> pl.DataFrame:
        return prepare_storage_table(filename, table)

    def _verify(self, staging: Path, tables: Mapping[str, TableInput]) -> None:
        for filename in tables:
            path = staging / filename
            if not path.is_file():
                raise OSError(f"Snapshot table was not written: {filename}")
            try:
                row_count = int(pl.scan_parquet(path).select(pl.len()).collect().item())
            except (OSError, pl.exceptions.PolarsError) as exc:
                raise ContractViolationError(
                    f"Staged Parquet table is unreadable: {filename}."
                ) from exc
            if row_count <= 0 and filename not in _ALLOW_EMPTY_TABLES:
                raise ValueError(f"Snapshot table is empty: {filename}")
        if not (staging / "_snapshot_meta.json").is_file():
            raise OSError("Snapshot metadata was not written.")

    garbage_collect = collect_garbage

    def _remove_staging_directories(self, *, preserve: Path | None = None) -> None:
        if not self.root.exists():
            return
        for path in self.root.iterdir():
            if (
                path.is_dir()
                and path.name.startswith("_tmp_")
                and (preserve is None or path.resolve() != preserve.resolve())
            ):
                shutil.rmtree(path, ignore_errors=True)

    @staticmethod
    def _validate_snapshot_id(snapshot_id: str) -> None:
        if (
            not snapshot_id.startswith("snap_")
            or Path(snapshot_id).name != snapshot_id
            or ":" in snapshot_id
        ):
            raise ValueError(
                "snapshot_id must be a path-safe value beginning with 'snap_'."
            )
