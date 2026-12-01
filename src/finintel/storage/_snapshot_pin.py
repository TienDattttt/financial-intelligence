"""Retained snapshot pinning helpers for Parquet and DuckLake repositories.

Verified Sources:
- DuckLake Official Documentation (time travel ``AT (VERSION => ...)``, ``ducklake_snapshots``):
  https://ducklake.select/docs/stable/
- DuckDB Python API & Concurrency Guide (thread-safe non-owning ``conn.cursor()``):
  https://duckdb.org/docs/stable/clients/python/overview
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import TYPE_CHECKING

import duckdb

from finintel.exceptions import ContractViolationError
from finintel.storage.ducklake_store import (
    SNAPSHOT_AUDIT_TABLE,
    ensure_ducklake_attached,
)
from finintel.storage.object_store import ObjectStoreConfig

if TYPE_CHECKING:
    from finintel.storage.repository import ParquetRepository

_PINNED_SNAPSHOT_ID_RE = re.compile(r"^snap_[A-Za-z0-9_.-]{1,128}$")


def normalize_pinned_snapshot_id(raw: str | None) -> str | None:
    """Validate and normalize an untrusted ``X-Pin-Snapshot-ID`` header value."""
    if raw is None or not isinstance(raw, str):
        return None
    cleaned = raw.strip()
    if not cleaned:
        return None
    if ".." in cleaned or "/" in cleaned or "\\" in cleaned or ":" in cleaned:
        return None
    if not _PINNED_SNAPSHOT_ID_RE.fullmatch(cleaned):
        return None
    return cleaned


def _parse_audit_metadata_json(raw_json: str | None) -> tuple[str | None, str | None]:
    if not raw_json:
        return None, None
    try:
        parsed = json.loads(raw_json)
    except ValueError:
        return None, None
    if not isinstance(parsed, dict):
        return None, None
    raw_run = parsed.get("dagster_run_id") or parsed.get("run_id")
    raw_sha = parsed.get("git_commit_sha")
    run_id = raw_run.strip() if isinstance(raw_run, str) and raw_run.strip() else None
    git_sha = raw_sha.strip() if isinstance(raw_sha, str) and raw_sha.strip() else None
    return run_id, git_sha


def _pin_ducklake_snapshot(
    repo: ParquetRepository,
    clean_id: str,
    *,
    lake_data: Path,
    connection: duckdb.DuckDBPyConnection | None = None,
) -> ParquetRepository | None:
    from finintel.storage.repository import ParquetRepository as RepoCls
    from finintel.storage.repository import _DuckLakeBinding

    try:
        active_binding = repo._discover_ducklake_binding(connection=connection)
    except (duckdb.Error, ContractViolationError, OSError):
        active_binding = None

    active_conn = connection if connection is not None else repo._session_connection
    if active_binding is not None and active_binding.snapshot_id == clean_id:
        return RepoCls(
            repo._source,
            lakehouse_data_path=active_binding.data_path,
            catalog_alias=active_binding.catalog_alias,
            catalog_driver=repo._catalog_driver,
            postgres_dsn_env=repo._postgres_dsn_env,
            backend="ducklake",
            _lock_held=repo._lock_held,
            _pinned_binding=active_binding,
            _session_connection=active_conn,
            _already_resolved=True,
            _is_explicit_pin=False,
        )

    owns_conn = active_conn is None
    con = duckdb.connect(":memory:") if active_conn is None else active_conn
    try:
        object_store = ObjectStoreConfig.from_env()
        if object_store.is_remote:
            object_store.attach_remote_ducklake(
                con,
                catalog_alias=repo._catalog_alias,
                catalog_driver=repo._catalog_driver,
                postgres_dsn_env=repo._postgres_dsn_env,
                read_only=True,
            )
        else:
            ensure_ducklake_attached(
                con,
                data_path=lake_data,
                catalog_alias=repo._catalog_alias,
                catalog_driver=repo._catalog_driver,
                postgres_dsn_env=repo._postgres_dsn_env,
                read_only=True,
            )

        audit_meta_json: str | None = None
        try:
            row_ext = con.execute(
                f"""
                SELECT ducklake_version, published_at, metadata_json
                FROM "{repo._catalog_alias}"."{SNAPSHOT_AUDIT_TABLE}"
                WHERE snapshot_id = ?
                ORDER BY ducklake_version DESC
                LIMIT 1
                """,
                [clean_id],
            ).fetchone()
            if row_ext is None:
                return None
            audit_version = int(row_ext[0])
            published_at = str(row_ext[1]) if row_ext[1] is not None else None
            audit_meta_json = str(row_ext[2]) if row_ext[2] is not None else None
        except duckdb.BinderException:
            row = con.execute(
                f"""
                SELECT ducklake_version, published_at
                FROM "{repo._catalog_alias}"."{SNAPSHOT_AUDIT_TABLE}"
                WHERE snapshot_id = ?
                ORDER BY ducklake_version DESC
                LIMIT 1
                """,
                [clean_id],
            ).fetchone()
            if row is None:
                return None
            audit_version = int(row[0])
            published_at = str(row[1]) if row[1] is not None else None

        retained_row = con.execute(
            f"SELECT 1 FROM ducklake_snapshots('{repo._catalog_alias}') "
            "WHERE snapshot_id = ? LIMIT 1",
            [audit_version],
        ).fetchone()
        if retained_row is None:
            return None
    except (duckdb.Error, ContractViolationError, OSError):
        return None
    finally:
        if owns_conn:
            con.close()

    run_id, git_sha = _parse_audit_metadata_json(audit_meta_json)
    binding = _DuckLakeBinding(
        data_path=lake_data,
        catalog_alias=repo._catalog_alias,
        snapshot_id=clean_id,
        ducklake_version=audit_version,
        published_at=published_at,
        dagster_run_id=run_id,
        git_commit_sha=git_sha,
    )
    return RepoCls(
        repo._source,
        lakehouse_data_path=lake_data,
        catalog_alias=repo._catalog_alias,
        catalog_driver=repo._catalog_driver,
        postgres_dsn_env=repo._postgres_dsn_env,
        backend="ducklake",
        _lock_held=repo._lock_held,
        _pinned_binding=binding,
        _session_connection=active_conn,
        _already_resolved=True,
        _is_explicit_pin=True,
    )


def pin_repository_snapshot(
    repo: ParquetRepository,
    snapshot_id: str,
    *,
    connection: duckdb.DuckDBPyConnection | None = None,
) -> ParquetRepository | None:
    """Resolve a retained snapshot (DuckLake or Parquet) or return ``None`` if unavailable."""
    clean_id = normalize_pinned_snapshot_id(snapshot_id)
    if clean_id is None:
        return None

    from finintel.storage.repository import ParquetRepository as RepoCls

    lake_data = repo._find_ducklake_catalog() if repo._backend != "parquet" else None
    if lake_data is not None and os.environ.get(repo._postgres_dsn_env, "").strip():
        return _pin_ducklake_snapshot(
            repo, clean_id, lake_data=lake_data, connection=connection
        )

    source = repo._source
    if source.name.startswith("snap_"):
        if source.name == clean_id and source.is_dir():
            return repo
        return None

    snapshots = repo._find_snapshot_root(source) if repo._is_directory else None
    if snapshots is None or not snapshots.is_dir():
        return None

    snapshots_root = snapshots.resolve()
    candidate = (snapshots_root / clean_id).resolve()
    if candidate.parent != snapshots_root or not candidate.is_dir():
        return None
    if not (
        (candidate / "_snapshot_meta.json").is_file()
        or (candidate / "financial_facts.parquet").is_file()
    ):
        return None

    try:
        active_id = repo.snapshot_id
    except (ContractViolationError, OSError):
        active_id = None
    return RepoCls(
        candidate,
        backend="parquet",
        _lock_held=repo._lock_held,
        _session_connection=connection or repo._session_connection,
        _is_explicit_pin=(active_id != clean_id),
    )


__all__ = ["normalize_pinned_snapshot_id", "pin_repository_snapshot"]
