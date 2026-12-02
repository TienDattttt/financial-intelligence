"""Local ephemeral SSD mirror for remote S3/R2 DuckLake Parquet files.

Verified Sources:
- DuckDB COPY TO Parquet & httpfs S3/R2 documentation (``duckdb==1.4.2``):
  https://duckdb.org/docs/stable/sql/statements/copy
  https://duckdb.org/docs/stable/core_extensions/httpfs/s3api

Design Notes:
- When DuckLake stores Parquet data files on remote Cloudflare R2 or S3,
  ``ParquetRepository._resolve_ducklake_table()`` previously received ``s3://``
  URIs that failed local ``os.stat()``, silently disabling the L1 Polars RAM
  cache and forcing multi-second WAN range scans on every analytical click.
- Mirroring each active snapshot's Parquet files once into an ephemeral local
  directory via the active DuckDB connection's already-authenticated ``httpfs``
  secret (zero ``boto3`` runtime dependency) restores local-SSD + L1 RAM speed
  (~5-50 ms) across remote deployments while automatically pruning prior
  snapshot directories on rollover.
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
import shutil
import tempfile
import threading
import weakref
from collections.abc import Sequence
from pathlib import Path

import duckdb

logger = logging.getLogger("finintel.storage._remote_cache")

DEFAULT_REMOTE_CACHE_SUBDIR = "finintel_remote_lake_cache"
_SAFE_SLUG_RE = re.compile(r"[^A-Za-z0-9_.-]+")
_LOCKS_GUARD = threading.Lock()
_PRUNE_LOCK = threading.Lock()


class _WeakLock:
    __slots__ = ("lock", "__weakref__")

    def __init__(self) -> None:
        self.lock = threading.Lock()


_FILE_SYNC_LOCKS: weakref.WeakValueDictionary[str, _WeakLock] = (
    weakref.WeakValueDictionary()
)


def _get_sync_lock(key: str) -> _WeakLock:
    with _LOCKS_GUARD:
        holder = _FILE_SYNC_LOCKS.get(key)
        if holder is None:
            holder = _WeakLock()
            _FILE_SYNC_LOCKS[key] = holder
        return holder


def _escape_sql_literal(value: str) -> str:
    return value.replace("'", "''")


def is_remote_parquet_uri(uri: str) -> bool:
    """Return True when ``uri`` targets remote S3 or Cloudflare R2 object storage."""
    lowered = uri.strip().lower()
    return lowered.startswith(("s3://", "r2://"))


def is_remote_local_cache_enabled() -> bool:
    """Return True unless ``FININTEL_REMOTE_LOCAL_CACHE`` explicitly disables local mirroring."""
    raw = os.environ.get("FININTEL_REMOTE_LOCAL_CACHE", "1").strip().lower()
    return raw not in {"0", "false", "no", "off"}


def resolve_remote_cache_root() -> Path:
    """Resolve the local ephemeral directory used to mirror remote Parquet files."""
    explicit = os.environ.get("FININTEL_REMOTE_LOCAL_CACHE_DIR", "").strip()
    if explicit:
        return Path(explicit).resolve()
    return (Path(tempfile.gettempdir()) / DEFAULT_REMOTE_CACHE_SUBDIR).resolve()


def _safe_slug(value: str, *, fallback: str) -> str:
    cleaned = _SAFE_SLUG_RE.sub("_", value.strip()).strip("._")
    return cleaned[:96] if cleaned else fallback


def _prune_stale_snapshot_dirs(cache_root: Path, keep_dir_name: str) -> None:
    if not cache_root.is_dir():
        return
    with _PRUNE_LOCK:
        try:
            entries = list(cache_root.iterdir())
        except OSError:
            return
        for entry in entries:
            if not entry.is_dir() or entry.name == keep_dir_name:
                continue
            try:
                shutil.rmtree(entry, ignore_errors=True)
            except OSError:
                pass


def _is_valid_local_parquet(path: Path) -> bool:
    try:
        st = path.stat()
    except OSError:
        return False
    if st.st_size < 12:
        return False
    try:
        with path.open("rb") as handle:
            return handle.read(4) == b"PAR1"
    except OSError:
        return False


def _mirror_single_uri(
    con: duckdb.DuckDBPyConnection,
    remote_uri: str,
    target_path: Path,
) -> bool:
    if "\x00" in remote_uri:
        return False
    if _is_valid_local_parquet(target_path):
        return True

    holder = _get_sync_lock(str(target_path))
    with holder.lock:
        if _is_valid_local_parquet(target_path):
            return True
        try:
            target_path.parent.mkdir(parents=True, exist_ok=True)
        except OSError:
            return False

        tmp_name = f"{target_path.name}.tmp.{os.getpid()}.{threading.get_ident()}"
        tmp_path = target_path.parent / tmp_name
        src_sql = _escape_sql_literal(remote_uri)
        dst_sql = _escape_sql_literal(tmp_path.as_posix())
        try:
            con.execute(
                f"COPY (SELECT * FROM read_parquet('{src_sql}')) "
                f"TO '{dst_sql}' (FORMAT PARQUET, COMPRESSION ZSTD)"
            )
            if not _is_valid_local_parquet(tmp_path):
                tmp_path.unlink(missing_ok=True)
                return False
            os.replace(tmp_path, target_path)
            return True
        except (duckdb.Error, OSError) as exc:
            tmp_path.unlink(missing_ok=True)
            logger.warning(
                "Remote Parquet local mirror failed (%s); falling back to live DuckLake.",
                type(exc).__name__,
            )
            return False


def mirror_remote_ducklake_files(
    con: duckdb.DuckDBPyConnection,
    file_rows: Sequence[tuple[object, ...]],
    *,
    snapshot_id: str,
    ducklake_version: int,
    filename: str,
    _allow_local_uri_for_tests: bool = False,
) -> tuple[str, ...]:
    """Mirror remote DuckLake ``s3://``/``r2://`` Parquet files to local disk once per snapshot.

    Returns a tuple of verified local file paths on success, or ``()`` when
    mirroring is disabled, unsupported (encrypted/delete files), or fails.
    """
    if not file_rows or not is_remote_local_cache_enabled():
        return ()

    remote_uris: list[str] = []
    for row in file_rows:
        if len(row) < 3 or row[0] is None or row[1] is not None or row[2] is not None:
            return ()
        uri = str(row[0]).strip()
        if not uri:
            return ()
        if not _allow_local_uri_for_tests and not is_remote_parquet_uri(uri):
            return ()
        remote_uris.append(uri)

    cache_root = resolve_remote_cache_root()
    snap_dir_name = (
        f"{_safe_slug(snapshot_id, fallback='snap')}__v{int(ducklake_version)}"
    )
    snap_dir = cache_root / snap_dir_name
    table_slug = _safe_slug(Path(filename).stem, fallback="table")

    local_paths: list[str] = []
    for idx, uri in enumerate(remote_uris):
        digest = hashlib.sha256(uri.encode("utf-8")).hexdigest()[:16]
        target = snap_dir / f"{table_slug}_{idx}_{digest}.parquet"
        if not _mirror_single_uri(con, uri, target):
            return ()
        local_paths.append(str(target))

    _prune_stale_snapshot_dirs(cache_root, snap_dir_name)
    return tuple(local_paths)


__all__ = [
    "is_remote_local_cache_enabled",
    "is_remote_parquet_uri",
    "mirror_remote_ducklake_files",
    "resolve_remote_cache_root",
]
