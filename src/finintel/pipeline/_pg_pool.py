"""PostgreSQL connection pooling, advisory-lock coordination, and host pacing."""

from __future__ import annotations

import atexit
import importlib
import math
import os
import queue
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from finintel.exceptions import ContractViolationError
from finintel.pipeline._state_ddl import validate_schema_name

DEFAULT_STATE_SCHEMA = "pipeline_state"
DEFAULT_STATE_DSN_ENV = "FININTEL_APP_PG_DSN"
DEFAULT_PG_CONNECT_TIMEOUT = 5

_POOL_GUARD = threading.Lock()
_POOLS: dict[tuple[str, str], _PgConnectionPool] = {}
_THREAD_ADVISORY_LOCKS = threading.local()


class PipelineLockTimeoutError(TimeoutError):
    """Raised when a PostgreSQL advisory lock cannot be acquired before timeout."""


def _import_psycopg() -> Any:
    """Lazy-import ``psycopg`` so core CI ``mvp-checks`` stays dependency-light."""
    try:
        return importlib.import_module("psycopg")
    except ImportError as exc:
        raise ContractViolationError(
            "psycopg is required for PostgreSQL state persistence; "
            "install the 'platform' dependency group."
        ) from exc


def _import_psycopg_rows() -> Any:
    try:
        return importlib.import_module("psycopg.rows")
    except ImportError as exc:
        raise ContractViolationError(
            "psycopg.rows is required for PostgreSQL state persistence."
        ) from exc


def _resolve_state_pg_dsn(
    explicit: str | None = None, *, dsn_env: str = DEFAULT_STATE_DSN_ENV
) -> str:
    raw = (
        explicit.strip()
        if explicit is not None and explicit.strip()
        else (
            os.getenv("FININTEL_STATE_PG_DSN", "").strip()
            or os.getenv(dsn_env, "").strip()
            or os.getenv(DEFAULT_STATE_DSN_ENV, "").strip()
        )
    )
    if not raw:
        raise ContractViolationError(
            f"PostgreSQL DSN is required for PostgresStateStore "
            f"(set FININTEL_STATE_PG_DSN or {dsn_env})."
        )
    if "connect_timeout=" not in raw and "://" in raw:
        sep = "&" if "?" in raw else "?"
        raw = f"{raw}{sep}connect_timeout={DEFAULT_PG_CONNECT_TIMEOUT}"
    return raw


def _resolve_data_root(data_root: Path | None) -> Path:
    if data_root is not None:
        return data_root.resolve()
    env_root = os.getenv("FININTEL_DATA_ROOT", "").strip()
    if env_root:
        return Path(env_root).resolve()
    return (Path(__file__).resolve().parents[3] / "data").resolve()


class _PgConnectionPool:
    """Thread-safe bounded pool of psycopg connections pinned to a state schema."""

    def __init__(self, dsn: str, schema: str, *, max_size: int = 8) -> None:
        self._dsn = dsn
        self._schema = validate_schema_name(schema)
        self._max_size = max(1, int(max_size))
        self._idle: queue.LifoQueue[Any] = queue.LifoQueue(maxsize=self._max_size)

    def _new_connection(self) -> Any:
        psycopg_mod = _import_psycopg()
        conn = psycopg_mod.connect(self._dsn)
        with conn.cursor() as cur:
            cur.execute(f'SET search_path TO "{self._schema}", public')
        conn.commit()
        return conn

    def acquire(self) -> Any:
        while True:
            try:
                conn = self._idle.get_nowait()
            except queue.Empty:
                return self._new_connection()
            if getattr(conn, "closed", True):
                continue
            return conn

    def release(self, conn: Any) -> None:
        if getattr(conn, "closed", True):
            return
        try:
            if getattr(getattr(conn, "info", None), "transaction_status", 0) != 0:
                conn.rollback()
            self._idle.put_nowait(conn)
        except Exception:
            try:
                conn.close()
            except Exception:
                pass

    def close_all(self) -> None:
        while True:
            try:
                conn = self._idle.get_nowait()
            except queue.Empty:
                break
            try:
                conn.close()
            except Exception:
                pass


def _get_pool(dsn: str, schema: str, *, max_size: int = 8) -> _PgConnectionPool:
    key = (dsn, schema)
    with _POOL_GUARD:
        pool = _POOLS.get(key)
        if pool is None:
            pool = _PgConnectionPool(dsn, schema, max_size=max_size)
            _POOLS[key] = pool
        return pool


def close_all_pools() -> None:
    """Close all idle pooled PostgreSQL state connections."""
    with _POOL_GUARD:
        pools = list(_POOLS.values())
        _POOLS.clear()
    for pool in pools:
        pool.close_all()


atexit.register(close_all_pools)


def _thread_lock_depths() -> dict[tuple[str, str, int], list[int]]:
    depths: dict[tuple[str, str, int], list[int]] | None = getattr(
        _THREAD_ADVISORY_LOCKS, "depths", None
    )
    if depths is None:
        depths = {}
        _THREAD_ADVISORY_LOCKS.depths = depths
    return depths


def reserve_host_pacing_slot(
    store: Any,
    host: str,
    *,
    min_interval_seconds: float,
    jitter_seconds: float = 0.0,
    sleeper: Callable[[float], None] | None = None,
    now_fn: Callable[[], float] | None = None,
) -> float:
    """Reserve the next polite request slot for ``host`` atomically via PostgreSQL."""
    normalized_host = host.strip().lower()
    if not normalized_host:
        raise ValueError("host must be a non-empty hostname.")
    if (
        isinstance(min_interval_seconds, bool)
        or not math.isfinite(min_interval_seconds)
        or min_interval_seconds < 0.0
    ):
        raise ValueError("min_interval_seconds must be a finite non-negative float.")
    if (
        isinstance(jitter_seconds, bool)
        or not math.isfinite(jitter_seconds)
        or jitter_seconds < 0.0
    ):
        raise ValueError("jitter_seconds must be a finite non-negative float.")

    if not store.table_exists("provider_rate_limits"):
        store.initialize()

    clock = now_fn if now_fn is not None else time.time
    sleep_fn = sleeper if sleeper is not None else time.sleep
    interval = float(min_interval_seconds) + float(jitter_seconds)
    now_epoch = float(clock())

    with store.connection(dict_rows=False) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO provider_rate_limits (host, next_allowed_at_epoch) "
                "VALUES (%s, %s) ON CONFLICT (host) DO NOTHING",
                (normalized_host, now_epoch),
            )
            cur.execute(
                "SELECT next_allowed_at_epoch FROM provider_rate_limits "
                "WHERE host = %s FOR UPDATE",
                (normalized_host,),
            )
            row = cur.fetchone()
            earliest = float(row[0]) if row is not None else now_epoch
            scheduled_at = max(now_epoch, earliest)
            cur.execute(
                "UPDATE provider_rate_limits SET next_allowed_at_epoch = %s WHERE host = %s",
                (scheduled_at + interval, normalized_host),
            )

    wait_seconds = max(0.0, scheduled_at - float(clock()))
    if wait_seconds > 0.0:
        sleep_fn(wait_seconds)
    return wait_seconds
