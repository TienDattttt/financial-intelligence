"""Full-parity snapshot alert delivery helper shared with Dagster ``alert_delivery`` (B5)."""

from __future__ import annotations

import gc
import importlib
import os
from pathlib import Path
from typing import Any

from finintel.alerts._expo_push import ExpoPushAdapter
from finintel.alerts._pg_store import PostgresAlertStore
from finintel.alerts._vps_snapshot_loader import (
    CommittedSnapshot,
    LoadedDetectorInputs,
    attach_ducklake_ro,
    list_ducklake_snapshots,
    list_parquet_snapshots,
    load_six_tables_sequentially,
    open_bounded_duckdb,
    resolve_duckdb_memory_limit,
    resolve_duckdb_threads,
)
from finintel.alerts.detector import detect_snapshot_alerts
from finintel.alerts.dispatcher import AlertDispatcher, DispatchSummary
from finintel.exceptions import ContractViolationError


def _validate_snapshot_id(snapshot_id: str) -> str:
    cleaned = snapshot_id.strip()
    if (
        not cleaned.startswith("snap_")
        or Path(cleaned).name != cleaned
        or ":" in cleaned
    ):
        raise ContractViolationError("Invalid snapshot identifier for alert delivery.")
    return cleaned


def _create_alert_store(dsn: str) -> Any:
    return PostgresAlertStore(dsn)


def _create_gateway_store(dsn: str) -> Any:
    from finintel.api_gateway._pg_store import PostgresApiGatewayStore

    return PostgresApiGatewayStore(dsn)


def _is_agent_alert_enqueue_enabled() -> bool:
    raw = os.getenv("FININTEL_AGENT_ALERT_ENQUEUE_ENABLED", "1").strip().lower()
    return raw not in {"0", "false", "no", "off"}


def _resolve_committed_pair(
    *,
    backend: str,
    data_root: Path,
    ducklake_pg_dsn: str | None,
    catalog_alias: str,
    previous_snapshot_id: str,
    snapshot_id: str,
    memory_limit: str,
    threads: int,
) -> tuple[CommittedSnapshot, CommittedSnapshot]:
    if backend == "parquet":
        by_id = {s.snapshot_id: s for s in list_parquet_snapshots(data_root)}
        prev_snap = by_id.get(previous_snapshot_id)
        curr_snap = by_id.get(snapshot_id)
        if prev_snap is None or curr_snap is None:
            missing = previous_snapshot_id if prev_snap is None else snapshot_id
            raise FileNotFoundError(data_root / "published" / "snapshots" / missing)
        return prev_snap, curr_snap

    con = open_bounded_duckdb(memory_limit=memory_limit, threads=threads)
    try:
        attach_ducklake_ro(
            con,
            data_root=data_root,
            ducklake_pg_dsn=ducklake_pg_dsn,
            catalog_alias=catalog_alias,
        )
        by_id = {
            s.snapshot_id: s
            for s in list_ducklake_snapshots(
                con,
                catalog_alias=catalog_alias,
                ducklake_pg_dsn=ducklake_pg_dsn,
            )
        }
    finally:
        con.close()
    prev_snap = by_id.get(previous_snapshot_id)
    curr_snap = by_id.get(snapshot_id)
    if prev_snap is None or curr_snap is None:
        raise ContractViolationError(
            "Alert publication is missing from the DuckLake audit."
        )
    return prev_snap, curr_snap


def _load_committed_pair_inputs(
    *,
    backend: str,
    data_root: Path,
    ducklake_pg_dsn: str | None,
    catalog_alias: str,
    previous_snapshot_id: str,
    snapshot_id: str,
) -> LoadedDetectorInputs:
    memory_limit = resolve_duckdb_memory_limit()
    threads = resolve_duckdb_threads()
    prev_snap, curr_snap = _resolve_committed_pair(
        backend=backend,
        data_root=data_root,
        ducklake_pg_dsn=ducklake_pg_dsn,
        catalog_alias=catalog_alias,
        previous_snapshot_id=previous_snapshot_id,
        snapshot_id=snapshot_id,
        memory_limit=memory_limit,
        threads=threads,
    )
    return load_six_tables_sequentially(
        backend=backend,
        data_root=data_root,
        ducklake_pg_dsn=ducklake_pg_dsn,
        catalog_alias=catalog_alias,
        prev_snap=prev_snap,
        curr_snap=curr_snap,
        memory_limit=memory_limit,
        threads=threads,
        ext_baseline_json=None,
    )


def run_dagster_snapshot_alert_delivery(
    previous_snapshot_id: str,
    snapshot_id: str,
    *,
    dsn: str | None = None,
    data_root: Path | None = None,
    storage_backend: str | None = None,
    ducklake_pg_dsn: str | None = None,
    catalog_alias: str | None = None,
) -> DispatchSummary:
    """Deliver all 6-table snapshot alerts, B2B webhooks, Expo Push, and V4 alert investigations."""
    from finintel.auth._pg_store import resolve_app_pg_dsn
    from finintel.config import resolve_runtime_config

    prev_id = _validate_snapshot_id(previous_snapshot_id)
    curr_id = _validate_snapshot_id(snapshot_id)
    eff_dsn = (dsn.strip() if dsn is not None else "") or (resolve_app_pg_dsn() or "")
    if not eff_dsn:
        raise ContractViolationError("Alert delivery requires FININTEL_APP_PG_DSN.")

    runtime_cfg = resolve_runtime_config()
    eff_root = (data_root if data_root is not None else runtime_cfg.data_root).resolve()
    eff_backend = (
        storage_backend.strip().lower()
        if storage_backend is not None and storage_backend.strip()
        else runtime_cfg.backend
    )
    if eff_backend not in {"parquet", "ducklake"}:
        eff_backend = "ducklake"
    eff_alias = (
        catalog_alias.strip()
        if catalog_alias is not None and catalog_alias.strip()
        else runtime_cfg.catalog_alias
    )
    eff_dl_dsn = (
        ducklake_pg_dsn.strip()
        if ducklake_pg_dsn is not None and ducklake_pg_dsn.strip()
        else os.getenv(runtime_cfg.postgres_dsn_env, "").strip() or None
    )

    loaded = _load_committed_pair_inputs(
        backend=eff_backend,
        data_root=eff_root,
        ducklake_pg_dsn=eff_dl_dsn,
        catalog_alias=eff_alias,
        previous_snapshot_id=prev_id,
        snapshot_id=curr_id,
    )
    events = detect_snapshot_alerts(
        loaded.prev_tables,
        loaded.curr_tables,
        snapshot_id=curr_id,
        prev_regulatory_events=loaded.prev_reg,
        curr_regulatory_events=loaded.curr_reg,
        prev_merton_dtd=loaded.prev_dtd,
        curr_merton_dtd=loaded.curr_dtd,
        scan_all_thresholds=True,
    )
    del loaded
    gc.collect()

    alert_store = _create_alert_store(eff_dsn)
    gw_store = _create_gateway_store(eff_dsn)
    try:
        summary = AlertDispatcher(
            alert_store=alert_store,
            b2b_webhook_store=gw_store,
            expo_push_adapter=ExpoPushAdapter(),
        ).dispatch_events(events, entry_point="dagster_sensor")
    finally:
        close_fn = getattr(gw_store, "close", None)
        if callable(close_fn):
            close_fn()

    if events and _is_agent_alert_enqueue_enabled():
        try:
            psycopg_mod = importlib.import_module("psycopg")
            from finintel.agents.alert_enqueue import enqueue_alert_investigations_in_tx

            with psycopg_mod.connect(eff_dsn, connect_timeout=10) as conn:
                with conn.transaction():
                    enqueue_alert_investigations_in_tx(conn, snapshot_id=curr_id)
        except Exception:
            pass
    return summary


__all__ = ["run_dagster_snapshot_alert_delivery"]
