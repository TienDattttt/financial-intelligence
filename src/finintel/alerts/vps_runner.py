"""Memory-bounded standalone VPS alert-dispatcher runner with PostgreSQL advisory lock & watermark."""

from __future__ import annotations

import argparse
import gc
import importlib
import inspect
import logging
import os
import signal
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

from finintel.alerts._expo_push import ExpoPushAdapter
from finintel.alerts._pg_store import PostgresAlertStore
from finintel.alerts._vps_maintenance import run_vps_periodic_maintenance
from finintel.alerts._vps_snapshot_loader import (
    DEFAULT_DUCKDB_MEMORY_LIMIT,
    DEFAULT_DUCKDB_THREADS,
    EXT_BASELINE_KEY,
    MERTON_DTD_TABLE,
    CommittedSnapshot,
    discover_committed_snapshots,
    load_extension_port_baseline_from_disk,
    load_six_tables_sequentially,
    resolve_duckdb_memory_limit,
    resolve_duckdb_threads,
)
from finintel.alerts.detector import detect_snapshot_alerts
from finintel.alerts.dispatcher import AlertDispatcher, DispatchSummary
from finintel.api_gateway._pg_store import PostgresApiGatewayStore
from finintel.auth._pg_store import resolve_app_pg_dsn
from finintel.config import resolve_runtime_config
from finintel.exceptions import ContractViolationError
from finintel.storage.ducklake_store import DEFAULT_CATALOG_ALIAS

VPS_ADVISORY_LOCK_KEY = 910202501
DEFAULT_DISPATCHER_KEY = "vps_primary"
DEFAULT_POLL_INTERVAL_SECONDS = 600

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


def _is_runner_enabled() -> bool:
    mode = os.getenv("FININTEL_ALERT_DISPATCHER_MODE", "").strip().lower()
    if mode and mode != "vps":
        return False
    raw_enabled = os.getenv("FININTEL_ALERT_DELIVERY_ENABLED", "").strip().lower()
    return raw_enabled not in {"0", "false", "no", "off"}


def _read_watermark(conn: Any, *, key: str) -> tuple[str, int | None] | None:
    row = conn.execute(
        """
        SELECT last_snapshot_id, last_ducklake_version
        FROM alert_dispatch_watermark
        WHERE dispatcher_key = %s
        """,
        (key,),
    ).fetchone()
    if row is None:
        return None
    return str(row[0]), (int(row[1]) if row[1] is not None else None)


def _upsert_watermarks_atomic(
    conn: Any,
    *,
    dispatcher_key: str,
    snapshot_id: str,
    ducklake_version: int | None,
    ext_baseline_json: str,
    enqueue_agent_alerts: bool = False,
) -> None:
    sql = """
        INSERT INTO alert_dispatch_watermark (
            dispatcher_key, last_snapshot_id, last_ducklake_version, updated_at
        )
        VALUES (%s, %s, %s, NOW())
        ON CONFLICT (dispatcher_key) DO UPDATE SET
            last_snapshot_id = EXCLUDED.last_snapshot_id,
            last_ducklake_version = EXCLUDED.last_ducklake_version,
            updated_at = NOW()
    """
    with conn.transaction():
        conn.execute(sql, (dispatcher_key, snapshot_id, ducklake_version))
        conn.execute(sql, (EXT_BASELINE_KEY, ext_baseline_json, ducklake_version))
        if enqueue_agent_alerts:
            from finintel.agents.alert_enqueue import (
                enqueue_alert_investigations_in_tx,
            )

            enqueue_alert_investigations_in_tx(conn, snapshot_id=snapshot_id)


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


def _seed_first_boot_watermarks(
    lock_conn: Any,
    *,
    dispatcher_key: str,
    backend: str,
    data_root: Path,
    ducklake_pg_dsn: str | None,
    catalog_alias: str,
    latest: CommittedSnapshot,
    memory_limit: str,
    threads: int,
    cycle_id: str,
    event_name: str,
) -> RunnerCycleResult:
    ext_baseline_json = load_extension_port_baseline_from_disk(
        backend=backend,
        data_root=data_root,
        ducklake_pg_dsn=ducklake_pg_dsn,
        catalog_alias=catalog_alias,
        snap=latest,
        memory_limit=memory_limit,
        threads=threads,
    )
    _upsert_watermarks_atomic(
        lock_conn,
        dispatcher_key=dispatcher_key,
        snapshot_id=latest.snapshot_id,
        ducklake_version=latest.ducklake_version,
        ext_baseline_json=ext_baseline_json,
    )
    logger.info(
        event_name,
        extra={
            "event": event_name,
            "entry_point": "vps_runner",
            "run_id": cycle_id,
            "snapshot_id": latest.snapshot_id,
        },
    )
    return RunnerCycleResult(
        status="FIRST_BOOT_WATERMARKED", snapshot_id=latest.snapshot_id
    )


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

    memory_limit = resolve_duckdb_memory_limit()
    threads = resolve_duckdb_threads()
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
        try:
            run_vps_periodic_maintenance(
                app_pg_dsn=app_pg_dsn,
                data_root=resolved_root,
            )
        except Exception:
            logger.warning(
                "vps_periodic_maintenance_failed",
                extra={"event": "vps_periodic_maintenance_failed", "run_id": cycle_id},
            )

        committed = discover_committed_snapshots(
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
        watermark = _read_watermark(lock_conn, key=dispatcher_key)
        if watermark is None:
            return _seed_first_boot_watermarks(
                lock_conn,
                dispatcher_key=dispatcher_key,
                backend=normalized_backend,
                data_root=resolved_root,
                ducklake_pg_dsn=ducklake_pg_dsn,
                catalog_alias=catalog_alias,
                latest=latest,
                memory_limit=memory_limit,
                threads=threads,
                cycle_id=cycle_id,
                event_name="vps_alert_cycle_first_boot_watermarked",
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
                logger.warning(
                    "vps_alert_watermark_snapshot_expired",
                    extra={
                        "event": "vps_alert_watermark_snapshot_expired",
                        "entry_point": "vps_runner",
                        "run_id": cycle_id,
                        "watermark_snapshot_id": wm_snap_id,
                        "fallback_previous_snapshot_id": prev_snap.snapshot_id,
                    },
                )
            else:
                return _seed_first_boot_watermarks(
                    lock_conn,
                    dispatcher_key=dispatcher_key,
                    backend=normalized_backend,
                    data_root=resolved_root,
                    ducklake_pg_dsn=ducklake_pg_dsn,
                    catalog_alias=catalog_alias,
                    latest=latest,
                    memory_limit=memory_limit,
                    threads=threads,
                    cycle_id=cycle_id,
                    event_name="vps_alert_watermark_snapshot_expired_reseeded",
                )

        ext_baseline_row = _read_watermark(lock_conn, key=EXT_BASELINE_KEY)
        ext_baseline_json = (
            ext_baseline_row[0] if ext_baseline_row is not None else None
        )
        if ext_baseline_json is None:
            logger.warning(
                "vps_alert_ext_baseline_missing",
                extra={
                    "event": "vps_alert_ext_baseline_missing",
                    "entry_point": "vps_runner",
                    "run_id": cycle_id,
                },
            )

        loaded = load_six_tables_sequentially(
            backend=normalized_backend,
            data_root=resolved_root,
            ducklake_pg_dsn=ducklake_pg_dsn,
            catalog_alias=catalog_alias,
            prev_snap=prev_snap,
            curr_snap=latest,
            memory_limit=memory_limit,
            threads=threads,
            ext_baseline_json=ext_baseline_json,
        )
        next_ext_baseline_json = loaded.next_ext_baseline_json
        curr_issuers = loaded.curr_tables.get("issuers.parquet")
        curr_filings = loaded.curr_tables.get("filings_manifest.parquet")
        events = detect_snapshot_alerts(
            loaded.prev_tables,
            loaded.curr_tables,
            snapshot_id=latest.snapshot_id,
            prev_regulatory_events=loaded.prev_reg,
            curr_regulatory_events=loaded.curr_reg,
            prev_merton_dtd=loaded.prev_dtd,
            curr_merton_dtd=loaded.curr_dtd,
            scan_all_thresholds=True,
        )
        del loaded
        gc.collect()

        try:
            run_vps_periodic_maintenance(
                app_pg_dsn=app_pg_dsn,
                data_root=resolved_root,
                active_issuers_df=curr_issuers,
                active_filings_df=curr_filings,
            )
        except Exception:
            pass
        del curr_issuers, curr_filings

        dispatcher = _invoke_dispatcher_factory(dispatcher_factory, app_pg_dsn)
        try:
            summary = dispatcher.dispatch_events(events, entry_point="vps_runner")
        finally:
            b2b_store = getattr(dispatcher, "_b2b_webhook_store", None)
            close_fn = getattr(b2b_store, "close", None)
            if callable(close_fn):
                close_fn()

        _upsert_watermarks_atomic(
            lock_conn,
            dispatcher_key=dispatcher_key,
            snapshot_id=latest.snapshot_id,
            ducklake_version=latest.ducklake_version,
            ext_baseline_json=next_ext_baseline_json,
            enqueue_agent_alerts=True,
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


def _resolve_vps_storage_backend(
    runtime_backend: str, ducklake_pg_dsn: str | None
) -> Literal["ducklake", "parquet"]:
    if runtime_backend == "parquet":
        return "parquet"
    if runtime_backend == "auto":
        return "ducklake" if ducklake_pg_dsn is not None else "parquet"
    return "ducklake"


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
    ducklake_pg_dsn = os.getenv(runtime_cfg.postgres_dsn_env, "").strip() or None
    backend = _resolve_vps_storage_backend(runtime_cfg.backend, ducklake_pg_dsn)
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
    "EXT_BASELINE_KEY",
    "MERTON_DTD_TABLE",
    "VPS_ADVISORY_LOCK_KEY",
    "RunnerCycleResult",
    "main",
    "run_once",
]


if __name__ == "__main__":
    raise SystemExit(main())
