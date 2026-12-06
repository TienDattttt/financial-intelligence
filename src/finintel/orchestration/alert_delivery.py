"""Deliver alerts from committed publications outside the financial ETL run."""

import os
from pathlib import Path

import dagster as dg
import duckdb
import polars as pl

from finintel.alerts._pg_store import PostgresAlertStore
from finintel.alerts.detector import detect_snapshot_alerts
from finintel.alerts.dispatcher import AlertDispatcher
from finintel.auth._pg_store import resolve_app_pg_dsn
from finintel.config import resolve_runtime_config
from finintel.exceptions import ContractViolationError
from finintel.storage.ducklake_store import (
    SNAPSHOT_AUDIT_TABLE,
    ensure_ducklake_attached,
)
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
        return {name: pl.read_parquet(directory / name) for name in _INPUT_TABLES}
    with duckdb.connect(":memory:") as connection:
        alias = config.catalog_alias
        ensure_ducklake_attached(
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
        return {
            name: connection.execute(
                f'SELECT * FROM "{alias}"."{name.removesuffix(".parquet")}" '
                f"AT (VERSION => {int(version[0])})"
            ).pl()
            for name in _INPUT_TABLES
        }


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
    events = detect_snapshot_alerts(
        _snapshot_inputs(config.previous_snapshot_id),
        _snapshot_inputs(config.snapshot_id),
        snapshot_id=config.snapshot_id,
    )
    summary = AlertDispatcher(alert_store=PostgresAlertStore(dsn)).dispatch_events(
        events
    )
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
