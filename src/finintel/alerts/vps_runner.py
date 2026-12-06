"""Memory-bounded standalone VPS alert-dispatcher runner with PostgreSQL advisory lock & watermark."""

from __future__ import annotations

import argparse
import gc
import importlib
import inspect
import json
import logging
import os
import re
import signal
import tempfile
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

import duckdb
import polars as pl

from finintel.alerts._expo_push import ExpoPushAdapter
from finintel.alerts._pg_store import PostgresAlertStore
from finintel.alerts.detector import (
    DEFAULT_MERTON_DTD_THRESHOLD,
    AlertEventType,
    compute_alert_dedup_key,
    detect_snapshot_alerts,
)
from finintel.alerts.dispatcher import AlertDispatcher, DispatchSummary
from finintel.api_gateway._pg_store import PostgresApiGatewayStore
from finintel.auth._pg_store import resolve_app_pg_dsn
from finintel.config import resolve_runtime_config
from finintel.exceptions import ContractViolationError
from finintel.storage.ducklake_store import (
    DEFAULT_CATALOG_ALIAS,
    DEFAULT_POSTGRES_DSN_ENV,
    SNAPSHOT_AUDIT_TABLE,
    ensure_ducklake_attached,
    validate_sql_identifier,
)
from finintel.storage.schemas import (
    FILINGS_MANIFEST_TABLE,
    ML_SCORES_TABLE,
    RED_FLAGS_TABLE,
    REGULATORY_EVENTS_TABLE,
)

VPS_ADVISORY_LOCK_KEY = 910202501
DEFAULT_DISPATCHER_KEY = "vps_primary"
DEFAULT_POLL_INTERVAL_SECONDS = 600
DEFAULT_DUCKDB_MEMORY_LIMIT = "200MB"
DEFAULT_DUCKDB_THREADS = 1
MERTON_DTD_TABLE = "merton_dtd.parquet"

_DUCKDB_MEMORY_LIMIT_RE = re.compile(r"^\d+(KB|MB|GB|TB|KiB|MiB|GiB|TiB)$")
_CORE_TABLES: tuple[str, ...] = (
    "issuers.parquet",
    FILINGS_MANIFEST_TABLE,
    ML_SCORES_TABLE,
    RED_FLAGS_TABLE,
)
_TABLE_DESIRED_COLS: dict[str, tuple[str, ...]] = {
    "issuers.parquet": ("issuer_id", "ticker"),
    FILINGS_MANIFEST_TABLE: (
        "issuer_id",
        "statement_scope",
        "period_type",
        "period_end_date",
        "filing_id",
        "audit_status",
        "audit_opinion",
        "revision_no",
    ),
    ML_SCORES_TABLE: (
        "issuer_id",
        "statement_scope",
        "period_type",
        "period_end_date",
        "risk_tier",
        "model_role",
        "pd_display_suppressed",
        "calibrated_distress_prob",
        "filing_id",
    ),
    RED_FLAGS_TABLE: (
        "issuer_id",
        "statement_scope",
        "period_type",
        "period_end_date",
        "flag_code",
        "severity",
        "flag_title_vn",
        "filing_id",
    ),
    REGULATORY_EVENTS_TABLE: (
        "issuer_id",
        "event_date",
        "effective_from",
        "event_type",
        "event_stage",
        "source_provider",
        "source_url",
        "raw_headline",
    ),
    MERTON_DTD_TABLE: ("issuer_id", "trade_date", "merton_dtd", "dtd_flag"),
}
_EXT_PORT_CANDIDATES: dict[str, tuple[tuple[str, ...], ...]] = {
    REGULATORY_EVENTS_TABLE: (
        ("regulatory_ledger", REGULATORY_EVENTS_TABLE),
        (REGULATORY_EVENTS_TABLE,),
    ),
    MERTON_DTD_TABLE: (
        ("market_prices", MERTON_DTD_TABLE),
        ("merton_dtd", MERTON_DTD_TABLE),
        (MERTON_DTD_TABLE,),
    ),
}

logger = logging.getLogger("finintel.alerts.vps_runner")

DispatcherFactory = Callable[..., Any]
CycleStatus = Literal[
    "DISPATCHED",
    "LOCKED_BY_PEER",
    "NO_NEW_SNAPSHOT",
    "DISABLED",
    "FIRST_BOOT_WATERMARKED",
]


@dataclass(frozen=True)
class RunnerCycleResult:
    """Outcome summary of one bounded VPS alert-dispatcher poll cycle."""

    status: CycleStatus
    previous_snapshot_id: str | None = None
    snapshot_id: str | None = None
    events_count: int = 0
    summary: DispatchSummary | None = None


@dataclass(frozen=True)
class _CommittedSnapshot:
    snapshot_id: str
    ducklake_version: int | None
    snapshot_dir: Path | None = None


def _is_runner_enabled() -> bool:
    mode = os.getenv("FININTEL_ALERT_DISPATCHER_MODE", "").strip().lower()
    if mode and mode != "vps":
        return False
    raw_enabled = os.getenv("FININTEL_ALERT_DELIVERY_ENABLED", "").strip().lower()
    return raw_enabled not in {"0", "false", "no", "off"}


def _resolve_duckdb_memory_limit(explicit: str | None = None) -> str:
    candidate = (
        explicit.strip()
        if explicit is not None
        else os.getenv("FININTEL_DUCKDB_MEMORY_LIMIT", "").strip()
    )
    if not candidate:
        return DEFAULT_DUCKDB_MEMORY_LIMIT
    if _DUCKDB_MEMORY_LIMIT_RE.fullmatch(candidate) is None:
        raise ContractViolationError(
            "FININTEL_DUCKDB_MEMORY_LIMIT must match '<digits><KB|MB|GB|TB|KiB|MiB|GiB|TiB>'."
        )
    return candidate


def _resolve_duckdb_threads(explicit: int | None = None) -> int:
    if explicit is not None:
        return max(1, min(int(explicit), 64))
    raw = os.getenv("FININTEL_DUCKDB_THREADS", "").strip()
    if not raw:
        return DEFAULT_DUCKDB_THREADS
    try:
        parsed = int(raw)
    except ValueError as exc:
        raise ContractViolationError(
            "FININTEL_DUCKDB_THREADS must be an integer between 1 and 64."
        ) from exc
    return max(1, min(parsed, 64))


def _open_bounded_duckdb(
    *,
    memory_limit: str = DEFAULT_DUCKDB_MEMORY_LIMIT,
    threads: int = DEFAULT_DUCKDB_THREADS,
) -> duckdb.DuckDBPyConnection:
    con = duckdb.connect(":memory:")
    try:
        con.execute(f"SET memory_limit = '{memory_limit}';")
        con.execute(f"SET threads = {threads};")
        raw_tmp = os.getenv("FININTEL_DUCKDB_TEMP_DIR", "").strip()
        temp_dir = (
            Path(raw_tmp)
            if raw_tmp
            else Path(tempfile.gettempdir()) / "finintel_duckdb_tmp"
        )
        temp_dir.mkdir(parents=True, exist_ok=True)
        escaped_tmp = temp_dir.resolve().as_posix().replace("'", "''")
        con.execute(f"SET temp_directory = '{escaped_tmp}';")
        return con
    except BaseException:
        con.close()
        raise


def _attach_ducklake_ro(
    con: duckdb.DuckDBPyConnection,
    *,
    data_root: Path,
    ducklake_pg_dsn: str | None,
    catalog_alias: str,
) -> None:
    lakehouse_data_path = (data_root / "lakehouse" / "data").resolve()
    dsn_env = DEFAULT_POSTGRES_DSN_ENV
    prev_val = os.environ.get(dsn_env)
    swapped = False
    if ducklake_pg_dsn is not None and ducklake_pg_dsn.strip():
        os.environ[dsn_env] = ducklake_pg_dsn.strip()
        swapped = True
    try:
        ensure_ducklake_attached(
            con,
            data_path=lakehouse_data_path,
            catalog_alias=catalog_alias,
            catalog_driver="postgres",
            postgres_dsn_env=dsn_env,
            read_only=True,
        )
    finally:
        if swapped:
            if prev_val is None:
                os.environ.pop(dsn_env, None)
            else:
                os.environ[dsn_env] = prev_val


def _parse_published_at_epoch(snap_dir: Path) -> float:
    meta_path = snap_dir / "_snapshot_meta.json"
    if meta_path.is_file():
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            raw_dt = meta.get("published_at")
            if isinstance(raw_dt, str) and raw_dt.strip():
                dt = datetime.fromisoformat(raw_dt.strip().replace("Z", "+00:00"))
                return (dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt).timestamp()
        except (OSError, ValueError):
            pass
    try:
        return float(snap_dir.stat().st_mtime)
    except OSError:
        return 0.0


def _list_parquet_snapshots(data_root: Path) -> list[_CommittedSnapshot]:
    snaps_root = data_root / "published" / "snapshots"
    if not snaps_root.is_dir():
        return []
    dirs = [
        p
        for p in snaps_root.iterdir()
        if p.is_dir()
        and p.name.startswith("snap_")
        and Path(p.name).name == p.name
        and ":" not in p.name
    ]
    dirs.sort(
        key=lambda p: (
            _parse_published_at_epoch(p),
            p.stat().st_mtime_ns if p.exists() else 0,
            p.name,
        )
    )
    return [
        _CommittedSnapshot(snapshot_id=p.name, ducklake_version=None, snapshot_dir=p)
        for p in dirs
    ]


def _list_ducklake_snapshots(
    con: duckdb.DuckDBPyConnection, *, catalog_alias: str
) -> list[_CommittedSnapshot]:
    alias = validate_sql_identifier(catalog_alias, label="catalog_alias")
    try:
        rows = con.execute(
            f'SELECT snapshot_id, ducklake_version FROM "{alias}"."{SNAPSHOT_AUDIT_TABLE}" '
            "ORDER BY ducklake_version ASC"
        ).fetchall()
    except duckdb.CatalogException:
        return []
    result: list[_CommittedSnapshot] = []
    for row in rows:
        snap_id = str(row[0])
        if (
            not snap_id.startswith("snap_")
            or Path(snap_id).name != snap_id
            or ":" in snap_id
        ):
            continue
        result.append(
            _CommittedSnapshot(
                snapshot_id=snap_id, ducklake_version=int(row[1]), snapshot_dir=None
            )
        )
    return result


def _select_projected_from_relation(
    con: duckdb.DuckDBPyConnection,
    *,
    describe_sql: str,
    select_sql_template: str,
    params: list[object],
    filename: str,
) -> pl.DataFrame | None:
    try:
        desc_rows = con.execute(describe_sql, params).fetchall()
    except (duckdb.CatalogException, duckdb.BinderException):
        return None
    available = {str(r[0]) for r in desc_rows}
    desired = _TABLE_DESIRED_COLS.get(filename, ())
    selected = [c for c in desired if c in available]
    cols_sql = ", ".join(f'"{c}"' for c in selected) if selected else "*"
    return con.execute(select_sql_template.format(cols=cols_sql), params).pl()


def _read_snapshot_table(
    con: duckdb.DuckDBPyConnection,
    *,
    backend: str,
    catalog_alias: str,
    snap: _CommittedSnapshot,
    filename: str,
) -> pl.DataFrame | None:
    if backend == "ducklake":
        assert snap.ducklake_version is not None
        tbl = validate_sql_identifier(
            filename.removesuffix(".parquet"), label="table_name"
        )
        alias = validate_sql_identifier(catalog_alias, label="catalog_alias")
        rel = f'"{alias}"."{tbl}" AT (VERSION => {int(snap.ducklake_version)})'
        return _select_projected_from_relation(
            con,
            describe_sql=f"DESCRIBE SELECT * FROM {rel}",
            select_sql_template=f"SELECT {{cols}} FROM {rel}",
            params=[],
            filename=filename,
        )
    assert snap.snapshot_dir is not None
    file_path = snap.snapshot_dir / filename
    if not file_path.is_file():
        return None
    return _select_projected_from_relation(
        con,
        describe_sql="DESCRIBE SELECT * FROM read_parquet(?)",
        select_sql_template="SELECT {cols} FROM read_parquet(?)",
        params=[str(file_path.resolve())],
        filename=filename,
    )


def _resolve_extension_port_file(data_root: Path, filename: str) -> Path | None:
    for parts in _EXT_PORT_CANDIDATES.get(filename, ()):
        candidate = data_root.joinpath(*parts)
        if candidate.is_file():
            return candidate
    return None


def _load_seen_dedup_keys(conn: Any, event_type: AlertEventType) -> set[str]:
    rows = conn.execute(
        "SELECT dedup_key FROM market_alert_events WHERE event_type = %s",
        (event_type.value,),
    ).fetchall()
    return {str(r[0]) for r in rows}


def _date_iso(val: object) -> str:
    if val is None:
        return "UNKNOWN"
    if isinstance(val, datetime):
        return val.date().isoformat()
    isoformat = getattr(val, "isoformat", None)
    if callable(isoformat):
        return str(isoformat())
    return str(val).strip() or "UNKNOWN"


def _ticker_map_from_issuers(issuers_df: pl.DataFrame | None) -> dict[str, str]:
    if (
        issuers_df is None
        or "issuer_id" not in issuers_df.columns
        or "ticker" not in issuers_df.columns
    ):
        return {}
    return {
        str(r["issuer_id"]): str(r["ticker"]).strip().upper()
        for r in issuers_df.select("issuer_id", "ticker").drop_nulls().to_dicts()
    }


def _derive_prev_regulatory_from_live_port(
    curr_reg: pl.DataFrame,
    issuers_df: pl.DataFrame | None,
    seen_reg_keys: set[str],
) -> pl.DataFrame:
    ticker_by_issuer = _ticker_map_from_issuers(issuers_df)
    required = {
        "issuer_id",
        "event_date",
        "effective_from",
        "event_type",
        "event_stage",
    }
    if (
        curr_reg.is_empty()
        or not seen_reg_keys
        or not ticker_by_issuer
        or not required.issubset(curr_reg.columns)
    ):
        return curr_reg.head(0)
    keep_mask: list[bool] = []
    for row in curr_reg.to_dicts():
        ticker = ticker_by_issuer.get(str(row["issuer_id"]))
        if not ticker:
            keep_mask.append(False)
            continue
        detail = f"{row['event_type']}:{row['event_stage']}:{_date_iso(row.get('effective_from'))}"
        dkey = compute_alert_dedup_key(
            ticker,
            AlertEventType.REGULATORY_EVENT_ISSUED,
            _date_iso(row.get("event_date")),
            detail,
        )
        keep_mask.append(dkey in seen_reg_keys)
    return curr_reg.filter(pl.Series(keep_mask))


def _derive_prev_merton_from_live_port(
    curr_dtd: pl.DataFrame,
    issuers_df: pl.DataFrame | None,
    seen_dtd_keys: set[str],
) -> pl.DataFrame:
    if curr_dtd.is_empty() or not {"issuer_id", "trade_date", "merton_dtd"}.issubset(
        curr_dtd.columns
    ):
        return curr_dtd.head(0)
    valid = curr_dtd.filter(
        pl.col("merton_dtd").is_not_null() & pl.col("merton_dtd").is_finite()
    )
    if "dtd_flag" in valid.columns:
        valid = valid.filter(pl.col("dtd_flag") == "VALID")
    if valid.is_empty():
        return curr_dtd.head(0)

    max_dates = valid.group_by("issuer_id").agg(
        pl.col("trade_date").max().alias("_max_trade_date"),
        pl.col("trade_date").n_unique().alias("_n_dates"),
    )
    multi_date_prev = (
        valid.join(max_dates, on="issuer_id", how="inner")
        .filter(
            (pl.col("_n_dates") >= 2)
            & (pl.col("trade_date") < pl.col("_max_trade_date"))
        )
        .select(curr_dtd.columns)
    )
    ticker_by_issuer = _ticker_map_from_issuers(issuers_df)
    if not seen_dtd_keys or not ticker_by_issuer:
        return multi_date_prev

    single_candidates = (
        valid.join(max_dates, on="issuer_id", how="inner")
        .filter(pl.col("_n_dates") == 1)
        .select(curr_dtd.columns)
    )
    if single_candidates.is_empty():
        return multi_date_prev
    detail_code = f"DTD_BELOW_{DEFAULT_MERTON_DTD_THRESHOLD:.2f}"
    keep_single: list[bool] = []
    for row in single_candidates.to_dicts():
        ticker = ticker_by_issuer.get(str(row["issuer_id"]))
        if not ticker:
            keep_single.append(False)
            continue
        dkey = compute_alert_dedup_key(
            ticker,
            AlertEventType.MERTON_DTD_BREACH,
            _date_iso(row.get("trade_date")),
            detail_code,
        )
        keep_single.append(dkey in seen_dtd_keys)
    single_prev = single_candidates.filter(pl.Series(keep_single))
    return (
        multi_date_prev
        if single_prev.is_empty()
        else pl.concat([multi_date_prev, single_prev], how="vertical")
    )


def _read_watermark(conn: Any, *, dispatcher_key: str) -> tuple[str, int | None] | None:
    row = conn.execute(
        """
        SELECT last_snapshot_id, last_ducklake_version
        FROM alert_dispatch_watermark
        WHERE dispatcher_key = %s
        """,
        (dispatcher_key,),
    ).fetchone()
    if row is None:
        return None
    return str(row[0]), (int(row[1]) if row[1] is not None else None)


def _upsert_watermark(
    conn: Any,
    *,
    dispatcher_key: str,
    snapshot_id: str,
    ducklake_version: int | None,
) -> None:
    conn.execute(
        """
        INSERT INTO alert_dispatch_watermark (
            dispatcher_key, last_snapshot_id, last_ducklake_version, updated_at
        )
        VALUES (%s, %s, %s, NOW())
        ON CONFLICT (dispatcher_key) DO UPDATE SET
            last_snapshot_id = EXCLUDED.last_snapshot_id,
            last_ducklake_version = EXCLUDED.last_ducklake_version,
            updated_at = NOW()
        """,
        (dispatcher_key, snapshot_id, ducklake_version),
    )


def _invoke_dispatcher_factory(
    factory: DispatcherFactory | None, app_pg_dsn: str
) -> Any:
    if factory is None:
        return AlertDispatcher(
            alert_store=PostgresAlertStore(app_pg_dsn),
            b2b_webhook_store=PostgresApiGatewayStore(app_pg_dsn),
            expo_push_adapter=ExpoPushAdapter(),
        )
    if not inspect.signature(factory).parameters:
        return factory()
    return factory(app_pg_dsn)


def _load_six_tables_sequentially(
    *,
    backend: str,
    data_root: Path,
    ducklake_pg_dsn: str | None,
    catalog_alias: str,
    prev_snap: _CommittedSnapshot,
    curr_snap: _CommittedSnapshot,
    memory_limit: str,
    threads: int,
    lock_conn: Any,
) -> tuple[
    dict[str, pl.DataFrame],
    dict[str, pl.DataFrame],
    pl.DataFrame | None,
    pl.DataFrame | None,
    pl.DataFrame | None,
    pl.DataFrame | None,
]:
    prev_tables: dict[str, pl.DataFrame] = {}
    curr_tables: dict[str, pl.DataFrame] = {}
    ext_pairs: dict[str, tuple[pl.DataFrame | None, pl.DataFrame | None]] = {}

    con = _open_bounded_duckdb(memory_limit=memory_limit, threads=threads)
    try:
        if backend == "ducklake":
            _attach_ducklake_ro(
                con,
                data_root=data_root,
                ducklake_pg_dsn=ducklake_pg_dsn,
                catalog_alias=catalog_alias,
            )

        for filename in _CORE_TABLES:
            prev_df = _read_snapshot_table(
                con,
                backend=backend,
                catalog_alias=catalog_alias,
                snap=prev_snap,
                filename=filename,
            )
            if prev_df is not None:
                prev_tables[filename] = prev_df
            curr_df = _read_snapshot_table(
                con,
                backend=backend,
                catalog_alias=catalog_alias,
                snap=curr_snap,
                filename=filename,
            )
            if curr_df is not None:
                curr_tables[filename] = curr_df

        for ext_name, event_type, derive_fn in (
            (
                REGULATORY_EVENTS_TABLE,
                AlertEventType.REGULATORY_EVENT_ISSUED,
                _derive_prev_regulatory_from_live_port,
            ),
            (
                MERTON_DTD_TABLE,
                AlertEventType.MERTON_DTD_BREACH,
                _derive_prev_merton_from_live_port,
            ),
        ):
            prev_ext = _read_snapshot_table(
                con,
                backend=backend,
                catalog_alias=catalog_alias,
                snap=prev_snap,
                filename=ext_name,
            )
            curr_ext = _read_snapshot_table(
                con,
                backend=backend,
                catalog_alias=catalog_alias,
                snap=curr_snap,
                filename=ext_name,
            )
            if curr_ext is None:
                port_path = _resolve_extension_port_file(data_root, ext_name)
                if port_path is not None:
                    curr_ext = _select_projected_from_relation(
                        con,
                        describe_sql="DESCRIBE SELECT * FROM read_parquet(?)",
                        select_sql_template="SELECT {cols} FROM read_parquet(?)",
                        params=[str(port_path.resolve())],
                        filename=ext_name,
                    )
                    if curr_ext is not None and prev_ext is None:
                        seen = _load_seen_dedup_keys(lock_conn, event_type)
                        prev_ext = derive_fn(
                            curr_ext, curr_tables.get("issuers.parquet"), seen
                        )
            ext_pairs[ext_name] = (prev_ext, curr_ext)
    finally:
        con.close()

    gc.collect()
    prev_reg, curr_reg = ext_pairs[REGULATORY_EVENTS_TABLE]
    prev_dtd, curr_dtd = ext_pairs[MERTON_DTD_TABLE]
    return prev_tables, curr_tables, prev_reg, curr_reg, prev_dtd, curr_dtd


def _discover_committed_snapshots(
    *,
    backend: str,
    data_root: Path,
    ducklake_pg_dsn: str | None,
    catalog_alias: str,
    memory_limit: str,
    threads: int,
) -> list[_CommittedSnapshot]:
    if backend == "parquet":
        return _list_parquet_snapshots(data_root)
    con = _open_bounded_duckdb(memory_limit=memory_limit, threads=threads)
    try:
        _attach_ducklake_ro(
            con,
            data_root=data_root,
            ducklake_pg_dsn=ducklake_pg_dsn,
            catalog_alias=catalog_alias,
        )
        return _list_ducklake_snapshots(con, catalog_alias=catalog_alias)
    finally:
        con.close()
        gc.collect()


def run_once(
    *,
    app_pg_dsn: str,
    data_root: Path,
    ducklake_pg_dsn: str | None = None,
    storage_backend: str = "ducklake",
    catalog_alias: str = DEFAULT_CATALOG_ALIAS,
    dispatcher_key: str = DEFAULT_DISPATCHER_KEY,
    dispatcher_factory: DispatcherFactory | None = None,
) -> RunnerCycleResult:
    """Execute one advisory-locked, memory-bounded VPS alert detection & dispatch cycle."""
    cycle_id = uuid4().hex[:12]
    started = time.monotonic()
    if not _is_runner_enabled():
        logger.info(
            "vps_alert_cycle_disabled",
            extra={
                "event": "vps_alert_cycle_disabled",
                "entry_point": "vps_runner",
                "run_id": cycle_id,
            },
        )
        return RunnerCycleResult(status="DISABLED")

    normalized_backend = storage_backend.strip().lower()
    if normalized_backend not in {"ducklake", "parquet"}:
        raise ContractViolationError(
            f"Unsupported storage_backend for vps_runner: {storage_backend!r}"
        )

    memory_limit = _resolve_duckdb_memory_limit()
    threads = _resolve_duckdb_threads()
    resolved_root = data_root.resolve()

    psycopg_mod = importlib.import_module("psycopg")
    lock_conn = psycopg_mod.connect(app_pg_dsn, autocommit=True, connect_timeout=10)
    lock_acquired = False
    try:
        lock_row = lock_conn.execute(
            "SELECT pg_try_advisory_lock(%s)", (VPS_ADVISORY_LOCK_KEY,)
        ).fetchone()
        if lock_row is None or not bool(lock_row[0]):
            logger.info(
                "vps_alert_cycle_locked_by_peer",
                extra={
                    "event": "vps_alert_cycle_locked_by_peer",
                    "entry_point": "vps_runner",
                    "run_id": cycle_id,
                },
            )
            return RunnerCycleResult(status="LOCKED_BY_PEER")
        lock_acquired = True

        committed = _discover_committed_snapshots(
            backend=normalized_backend,
            data_root=resolved_root,
            ducklake_pg_dsn=ducklake_pg_dsn,
            catalog_alias=catalog_alias,
            memory_limit=memory_limit,
            threads=threads,
        )
        if not committed:
            return RunnerCycleResult(status="NO_NEW_SNAPSHOT")

        latest = committed[-1]
        watermark = _read_watermark(lock_conn, dispatcher_key=dispatcher_key)
        if watermark is None:
            _upsert_watermark(
                lock_conn,
                dispatcher_key=dispatcher_key,
                snapshot_id=latest.snapshot_id,
                ducklake_version=latest.ducklake_version,
            )
            logger.info(
                "vps_alert_cycle_first_boot_watermarked",
                extra={
                    "event": "vps_alert_cycle_first_boot_watermarked",
                    "entry_point": "vps_runner",
                    "run_id": cycle_id,
                    "snapshot_id": latest.snapshot_id,
                },
            )
            return RunnerCycleResult(
                status="FIRST_BOOT_WATERMARKED", snapshot_id=latest.snapshot_id
            )

        wm_snap_id, wm_version = watermark
        if latest.snapshot_id == wm_snap_id or (
            wm_version is not None
            and latest.ducklake_version is not None
            and latest.ducklake_version <= wm_version
        ):
            return RunnerCycleResult(
                status="NO_NEW_SNAPSHOT",
                previous_snapshot_id=wm_snap_id,
                snapshot_id=latest.snapshot_id,
            )

        prev_snap = {s.snapshot_id: s for s in committed}.get(wm_snap_id)
        if prev_snap is None:
            if len(committed) >= 2:
                prev_snap = committed[-2]
            else:
                _upsert_watermark(
                    lock_conn,
                    dispatcher_key=dispatcher_key,
                    snapshot_id=latest.snapshot_id,
                    ducklake_version=latest.ducklake_version,
                )
                return RunnerCycleResult(
                    status="FIRST_BOOT_WATERMARKED", snapshot_id=latest.snapshot_id
                )

        prev_tables, curr_tables, prev_reg, curr_reg, prev_dtd, curr_dtd = (
            _load_six_tables_sequentially(
                backend=normalized_backend,
                data_root=resolved_root,
                ducklake_pg_dsn=ducklake_pg_dsn,
                catalog_alias=catalog_alias,
                prev_snap=prev_snap,
                curr_snap=latest,
                memory_limit=memory_limit,
                threads=threads,
                lock_conn=lock_conn,
            )
        )

        events = detect_snapshot_alerts(
            prev_tables,
            curr_tables,
            snapshot_id=latest.snapshot_id,
            prev_regulatory_events=prev_reg,
            curr_regulatory_events=curr_reg,
            prev_merton_dtd=prev_dtd,
            curr_merton_dtd=curr_dtd,
        )
        del prev_tables, curr_tables, prev_reg, curr_reg, prev_dtd, curr_dtd
        gc.collect()

        dispatcher = _invoke_dispatcher_factory(dispatcher_factory, app_pg_dsn)
        summary = dispatcher.dispatch_events(events, entry_point="vps_runner")

        _upsert_watermark(
            lock_conn,
            dispatcher_key=dispatcher_key,
            snapshot_id=latest.snapshot_id,
            ducklake_version=latest.ducklake_version,
        )
        logger.info(
            "vps_alert_cycle_dispatched",
            extra={
                "event": "vps_alert_cycle_dispatched",
                "entry_point": "vps_runner",
                "run_id": cycle_id,
                "previous_snapshot_id": prev_snap.snapshot_id,
                "snapshot_id": latest.snapshot_id,
                "events_count": len(events),
                "duration_ms": round((time.monotonic() - started) * 1000.0, 2),
            },
        )
        return RunnerCycleResult(
            status="DISPATCHED",
            previous_snapshot_id=prev_snap.snapshot_id,
            snapshot_id=latest.snapshot_id,
            events_count=len(events),
            summary=summary,
        )
    finally:
        if lock_acquired:
            try:
                lock_conn.execute(
                    "SELECT pg_advisory_unlock(%s)", (VPS_ADVISORY_LOCK_KEY,)
                )
            except Exception:
                pass
        try:
            lock_conn.close()
        except Exception:
            pass


def _resolve_poll_interval(explicit: int | None = None) -> int:
    if explicit is not None:
        return max(1, int(explicit))
    raw = os.getenv("FININTEL_ALERT_POLL_INTERVAL_SECONDS", "").strip()
    if not raw:
        return DEFAULT_POLL_INTERVAL_SECONDS
    try:
        return max(1, int(raw))
    except ValueError:
        return DEFAULT_POLL_INTERVAL_SECONDS


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint for the standalone VPS alert-dispatcher service."""
    parser = argparse.ArgumentParser(
        description="FinIntel memory-bounded VPS alert-dispatcher runner."
    )
    parser.add_argument(
        "--once", action="store_true", help="Run a single poll cycle and exit."
    )
    parser.add_argument(
        "--poll-interval-seconds",
        type=int,
        default=None,
        help="Override FININTEL_ALERT_POLL_INTERVAL_SECONDS (default 600).",
    )
    args = parser.parse_args(list(argv) if argv is not None else None)

    logging.basicConfig(
        level=os.getenv("FININTEL_LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )

    app_pg_dsn = resolve_app_pg_dsn()
    if app_pg_dsn is None:
        raise ContractViolationError(
            "VPS alert-dispatcher requires FININTEL_APP_PG_DSN."
        )
    runtime_cfg = resolve_runtime_config()
    backend = "parquet" if runtime_cfg.backend == "parquet" else "ducklake"
    ducklake_pg_dsn = os.getenv(runtime_cfg.postgres_dsn_env, "").strip() or None
    interval_seconds = _resolve_poll_interval(args.poll_interval_seconds)

    if args.once:
        run_once(
            app_pg_dsn=app_pg_dsn,
            data_root=runtime_cfg.data_root,
            ducklake_pg_dsn=ducklake_pg_dsn,
            storage_backend=backend,
            catalog_alias=runtime_cfg.catalog_alias,
        )
        return 0

    stop_event = threading.Event()

    def _handle_signal(signum: int, _frame: object) -> None:
        logger.info(
            "vps_alert_runner_stopping",
            extra={"event": "vps_alert_runner_stopping", "signal": signum},
        )
        stop_event.set()

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            signal.signal(sig, _handle_signal)
        except (ValueError, OSError):
            pass

    while not stop_event.is_set():
        try:
            run_once(
                app_pg_dsn=app_pg_dsn,
                data_root=runtime_cfg.data_root,
                ducklake_pg_dsn=ducklake_pg_dsn,
                storage_backend=backend,
                catalog_alias=runtime_cfg.catalog_alias,
            )
        except Exception:
            logger.exception(
                "vps_alert_cycle_failed",
                extra={"event": "vps_alert_cycle_failed", "entry_point": "vps_runner"},
            )
        stop_event.wait(interval_seconds)
    return 0


__all__ = [
    "DEFAULT_DISPATCHER_KEY",
    "DEFAULT_DUCKDB_MEMORY_LIMIT",
    "DEFAULT_DUCKDB_THREADS",
    "DEFAULT_POLL_INTERVAL_SECONDS",
    "MERTON_DTD_TABLE",
    "VPS_ADVISORY_LOCK_KEY",
    "RunnerCycleResult",
    "main",
    "run_once",
]


if __name__ == "__main__":
    raise SystemExit(main())
