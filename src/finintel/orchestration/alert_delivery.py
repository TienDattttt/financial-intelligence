"""Deliver alerts from committed publications outside the financial ETL run."""

import inspect
import os
from pathlib import Path
from typing import Any

import dagster as dg
import duckdb
import polars as pl
import psycopg

from finintel.alerts._expo_push import ExpoPushAdapter
from finintel.alerts._pg_store import PostgresAlertStore
from finintel.alerts.detector import detect_snapshot_alerts
from finintel.alerts.dispatcher import AlertDispatcher
from finintel.api_gateway._pg_store import PostgresApiGatewayStore
from finintel.auth._pg_store import resolve_app_pg_dsn
from finintel.config import resolve_runtime_config
from finintel.exceptions import ContractViolationError
from finintel.storage.ducklake_store import SNAPSHOT_AUDIT_TABLE
from finintel.storage.object_store import attach_ducklake_with_object_store
from finintel.storage.schemas import (
    FILINGS_MANIFEST_TABLE,
    ML_SCORES_TABLE,
    RED_FLAGS_TABLE,
)

_PUBLISHED_ASSET = dg.AssetKey("published_financial_marts")
_INPUT_TABLES = (
    "issuers.parquet",
    FILINGS_MANIFEST_TABLE,
    ML_SCORES_TABLE,
    RED_FLAGS_TABLE,
)
_REGULATORY_EVENTS_TABLE = "regulatory_events.parquet"
_MERTON_DTD_TABLE = "merton_dtd.parquet"


def _attach_optional_extension_port_tables(
    tables: dict[str, pl.DataFrame],
    *,
    data_root: Path,
    snapshot_dir: Path | None = None,
    ducklake_con: duckdb.DuckDBPyConnection | None = None,
    catalog_alias: str | None = None,
    ducklake_version: int | None = None,
) -> dict[str, pl.DataFrame]:
    reg_candidates = [data_root / "regulatory_ledger" / _REGULATORY_EVENTS_TABLE]
    if snapshot_dir is not None:
        reg_candidates.insert(0, snapshot_dir / _REGULATORY_EVENTS_TABLE)
    for cand in reg_candidates:
        if cand.is_file():
            tables[_REGULATORY_EVENTS_TABLE] = pl.read_parquet(cand)
            break

    if (
        ducklake_con is not None
        and catalog_alias is not None
        and ducklake_version is not None
    ):
        try:
            tables[_MERTON_DTD_TABLE] = ducklake_con.execute(
                f'SELECT * FROM "{catalog_alias}"."merton_dtd" '
                f"AT (VERSION => {int(ducklake_version)})"
            ).pl()
        except duckdb.Error:
            pass

    if _MERTON_DTD_TABLE not in tables:
        merton_candidates = [
            data_root / "market_prices" / _MERTON_DTD_TABLE,
            data_root / "curated" / _MERTON_DTD_TABLE,
        ]
        if snapshot_dir is not None:
            merton_candidates.insert(0, snapshot_dir / _MERTON_DTD_TABLE)
        for cand in merton_candidates:
            if cand.is_file():
                tables[_MERTON_DTD_TABLE] = pl.read_parquet(cand)
                break

    if _MERTON_DTD_TABLE not in tables:
        try:
            from finintel.alerts import _merton_snapshot as merton_mod

            derive_fn = getattr(merton_mod, "derive_snapshot_merton_dtd_frame", None)
            if callable(derive_fn):
                derived = derive_fn(
                    data_root=data_root,
                    issuers_df=tables.get("issuers.parquet"),
                    snapshot_dir=snapshot_dir,
                    ducklake_con=ducklake_con,
                    catalog_alias=catalog_alias,
                    ducklake_version=ducklake_version,
                )
                if isinstance(derived, pl.DataFrame) and not derived.is_empty():
                    tables[_MERTON_DTD_TABLE] = derived
        except Exception:
            pass

    return tables


def _snapshot_inputs(snapshot_id: str) -> dict[str, pl.DataFrame]:
    if (
        not snapshot_id.startswith("snap_")
        or Path(snapshot_id).name != snapshot_id
        or ":" in snapshot_id
    ):
        raise ContractViolationError("Invalid snapshot identifier for alert delivery.")
    config = resolve_runtime_config()
    if config.backend == "parquet":
        directory = config.data_root / "published" / "snapshots" / snapshot_id
        if not directory.is_dir():
            raise FileNotFoundError(directory)
        loaded = {name: pl.read_parquet(directory / name) for name in _INPUT_TABLES}
        return _attach_optional_extension_port_tables(
            loaded, data_root=config.data_root, snapshot_dir=directory
        )
    with duckdb.connect(":memory:") as connection:
        alias = config.catalog_alias
        attach_ducklake_with_object_store(
            connection,
            data_path=config.lakehouse_data_path,
            catalog_alias=alias,
            catalog_driver=config.catalog_driver,
            postgres_dsn_env=config.postgres_dsn_env,
            read_only=True,
        )
        version = connection.execute(
            f'SELECT ducklake_version FROM "{alias}"."{SNAPSHOT_AUDIT_TABLE}" '
            "WHERE snapshot_id = ? ORDER BY ducklake_version DESC LIMIT 1",
            [snapshot_id],
        ).fetchone()
        if version is None:
            raise ContractViolationError(
                "Alert publication is missing from the DuckLake audit."
            )
        ver_int = int(version[0])
        loaded = {
            name: connection.execute(
                f'SELECT * FROM "{alias}"."{name.removesuffix(".parquet")}" '
                f"AT (VERSION => {ver_int})"
            ).pl()
            for name in _INPUT_TABLES
        }
        return _attach_optional_extension_port_tables(
            loaded,
            data_root=config.data_root,
            ducklake_con=connection,
            catalog_alias=alias,
            ducklake_version=ver_int,
        )


def _is_agent_alert_enqueue_enabled() -> bool:
    raw = os.getenv("FININTEL_AGENT_ALERT_ENQUEUE_ENABLED", "1").strip().lower()
    return raw not in {"0", "false", "no", "off"}


def _enqueue_forensic_alerts_for_snapshot(dsn: str, snapshot_id: str) -> None:
    from finintel.agents.alert_enqueue import enqueue_alert_investigations_in_tx

    with psycopg.connect(dsn, connect_timeout=5) as conn:
        with conn.transaction():
            enqueue_alert_investigations_in_tx(conn, snapshot_id=snapshot_id)


class AlertPublication(dg.Config):
    previous_snapshot_id: str
    snapshot_id: str


@dg.op(retry_policy=dg.RetryPolicy(max_retries=2, delay=15))
def dispatch_snapshot_alerts(
    context: dg.OpExecutionContext, config: AlertPublication
) -> None:
    dsn = resolve_app_pg_dsn()
    if dsn is None:
        raise ContractViolationError("Alert delivery requires FININTEL_APP_PG_DSN.")
    prev_inputs = _snapshot_inputs(config.previous_snapshot_id)
    curr_inputs = _snapshot_inputs(config.snapshot_id)

    detect_kwargs: dict[str, Any] = {"snapshot_id": config.snapshot_id}
    if "scan_all_thresholds" in inspect.signature(detect_snapshot_alerts).parameters:
        detect_kwargs["scan_all_thresholds"] = True
    events = detect_snapshot_alerts(prev_inputs, curr_inputs, **detect_kwargs)

    b2b_store = PostgresApiGatewayStore(dsn)
    try:
        summary = AlertDispatcher(
            alert_store=PostgresAlertStore(dsn),
            b2b_webhook_store=b2b_store,
            expo_push_adapter=ExpoPushAdapter(),
        ).dispatch_events(events, entry_point="dagster_sensor")
        if events and _is_agent_alert_enqueue_enabled():
            _enqueue_forensic_alerts_for_snapshot(dsn, config.snapshot_id)
    finally:
        close_fn = getattr(b2b_store, "close", None)
        if callable(close_fn):
            close_fn()
    context.log.info("Processed %d alert events: %s", len(events), summary)


@dg.job
def snapshot_alert_delivery_job() -> None:
    dispatch_snapshot_alerts()


@dg.sensor(
    job=snapshot_alert_delivery_job, default_status=dg.DefaultSensorStatus.RUNNING
)
def snapshot_alert_delivery_sensor(
    context: dg.SensorEvaluationContext,
) -> dg.RunRequest | dg.SkipReason:
    if os.getenv("FININTEL_ALERT_DISPATCHER_MODE", "").strip().lower() == "vps":
        return dg.SkipReason(
            "Snapshot alert delivery is handled by standalone VPS alert-dispatcher."
        )
    if os.getenv("FININTEL_ALERT_DELIVERY_ENABLED", "").strip().lower() not in {
        "1",
        "true",
    }:
        return dg.SkipReason("Snapshot alert delivery is disabled.")
    if resolve_app_pg_dsn() is None:
        return dg.SkipReason(
            "Snapshot alert delivery requires the application database."
        )
    if context.cursor is None:
        latest = context.instance.fetch_materializations(
            _PUBLISHED_ASSET, limit=1
        ).records
        context.update_cursor(str(latest[0].storage_id if latest else 0))
        return dg.SkipReason("Started monitoring new financial publications.")
    records = context.instance.fetch_materializations(
        dg.AssetRecordsFilter(
            asset_key=_PUBLISHED_ASSET, after_storage_id=int(context.cursor)
        ),
        limit=100,
        ascending=True,
    ).records
    for record in records:
        run = context.instance.get_run_by_id(record.run_id) if record.run_id else None
        if run is not None and not run.is_finished:
            break
        context.update_cursor(str(record.storage_id))
        event = record.asset_materialization
        if event is None or (
            run is not None and run.status != dg.DagsterRunStatus.SUCCESS
        ):
            continue
        current = event.metadata.get("snapshot_id")
        previous = event.metadata.get("previous_snapshot_id")
        if not isinstance(current, dg.TextMetadataValue) or not isinstance(
            previous, dg.TextMetadataValue
        ):
            continue
        if not previous.value or previous.value == current.value:
            continue
        return dg.RunRequest(
            run_key=f"snapshot-alerts:{current.value}",
            run_config=dg.RunConfig(
                ops={
                    "dispatch_snapshot_alerts": AlertPublication(
                        previous_snapshot_id=previous.value,
                        snapshot_id=current.value,
                    )
                }
            ),
        )
    return dg.SkipReason("No new committed publication pair.")
