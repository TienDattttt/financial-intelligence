"""Bounded DuckDB runtime limits shared by DuckLake read/write connections."""

from __future__ import annotations

import os
import re
import tempfile
from pathlib import Path

import duckdb

from finintel.exceptions import ContractViolationError

_DUCKDB_MEMORY_LIMIT_RE = re.compile(r"^\d+(KB|MB|GB|TB|KiB|MiB|GiB|TiB)$")


def apply_duckdb_runtime_limits(connection: duckdb.DuckDBPyConnection) -> None:
    """Apply bounded thread, memory, and temp-spill settings from environment variables."""
    raw_threads = os.getenv("FININTEL_DUCKDB_THREADS", "").strip()
    if raw_threads:
        try:
            threads = int(raw_threads)
        except ValueError as exc:
            raise ContractViolationError(
                "FININTEL_DUCKDB_THREADS must be an integer between 1 and 64."
            ) from exc
        if threads < 1 or threads > 64:
            raise ContractViolationError(
                "FININTEL_DUCKDB_THREADS must be between 1 and 64."
            )
        connection.execute(f"SET threads = {threads};")

    raw_mem = os.getenv("FININTEL_DUCKDB_MEMORY_LIMIT", "").strip()
    if raw_mem:
        if _DUCKDB_MEMORY_LIMIT_RE.fullmatch(raw_mem) is None:
            raise ContractViolationError(
                "FININTEL_DUCKDB_MEMORY_LIMIT must match '<digits><KB|MB|GB|TB|KiB|MiB|GiB|TiB>'."
            )
        connection.execute(f"SET memory_limit = '{raw_mem}';")

    raw_tmp = os.getenv("FININTEL_DUCKDB_TEMP_DIR", "").strip()
    if raw_tmp:
        temp_dir = Path(raw_tmp)
        temp_dir.mkdir(parents=True, exist_ok=True)
        escaped_tmp = temp_dir.resolve().as_posix().replace("'", "''")
        connection.execute(f"SET temp_directory = '{escaped_tmp}';")
    elif raw_mem:
        current_tmp_row = connection.execute(
            "SELECT current_setting('temp_directory')"
        ).fetchone()
        current_tmp = (
            str(current_tmp_row[0]).strip()
            if current_tmp_row is not None and current_tmp_row[0] is not None
            else ""
        )
        if not current_tmp or current_tmp == ".tmp":
            temp_dir = Path(tempfile.gettempdir()) / "finintel_duckdb_tmp"
            temp_dir.mkdir(parents=True, exist_ok=True)
            escaped_tmp = temp_dir.resolve().as_posix().replace("'", "''")
            connection.execute(f"SET temp_directory = '{escaped_tmp}';")
