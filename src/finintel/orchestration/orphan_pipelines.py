"""Dagster assets, jobs, schedules, and sensors wiring orphan V2/V3 pipelines (T4.4).

Verified Sources:
    - Dagster Official Documentation (Assets, Jobs, Schedules & Sensors):
      https://docs.dagster.io/guides/automate/
    - tasks/plan.md & tasks/todo.md (Phase 4 T4.4)
"""

import logging
import os
from datetime import datetime
from pathlib import Path

import dagster as dg
import polars as pl
from dagster import OpExecutionContext

from finintel.exceptions import ContractViolationError
from finintel.ingestion.bond_signals_collector import (
    HnxCbondsCollector,
    write_bond_signals_parquet,
)
from finintel.normalization.supplement_merge import (
    VIETCAP_SUPPLEMENT_FILENAME,
    rebuild_vietcap_supplement_parquet,
)
from finintel.ops.qa_service import OpsQaStoreProtocol
from finintel.orchestration.assets import VN_TZ, downstream_publish_job
from finintel.orchestration.partitions import (
    PIPELINE_WRITE_POOL,
    PUBLIC_DISCLOSURE_POOL,
)
from finintel.orchestration.resources import (
    DisclosureFetcherResource,
    FinIntelPathsResource,
    StateStoreResource,
    StorageResource,
)
from finintel.ports.bonds import (
    CORPORATE_BOND_SIGNALS_TABLE,
    validate_corporate_bond_signals,
)
from finintel.storage.schemas import (
    ISSUER_ALLOWED_VALUES,
    ISSUERS_SCHEMA,
    canonicalize_table,
)

logger = logging.getLogger("finintel.orchestration.orphan_pipelines")
_VALID_EXCHANGES = ISSUER_ALLOWED_VALUES["exchange"]


def _resolve_primary_facts(
    paths: FinIntelPathsResource, storage: StorageResource
) -> pl.DataFrame | None:
    curated = paths.resolved_curated_root()
    batches_dir = curated / "financial_facts"
    if batches_dir.is_dir():
        candidates = sorted(
            (
                p / "financial_facts.parquet"
                for p in batches_dir.iterdir()
                if p.is_dir()
            ),
            key=lambda p: p.stat().st_mtime if p.is_file() else 0.0,
            reverse=True,
        )
        for cand in candidates:
            if cand.is_file():
                return pl.read_parquet(cand)
    legacy = curated / "financial_facts.parquet"
    if legacy.is_file():
        return pl.read_parquet(legacy)
    repo = storage.build_repository(paths)
    try:
        with repo.snapshot_session() as pinned:
            return pinned.read_table("financial_facts.parquet")
    except (FileNotFoundError, ContractViolationError):
        return None


def _atomic_write_parquet(frame: pl.DataFrame, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target.with_suffix(".parquet.tmp")
    frame.write_parquet(tmp_path)
    tmp_path.replace(target)


@dg.asset(
    pool=PIPELINE_WRITE_POOL,
    group_name="extension_ports",
    description="Daily rebuild of curated vietcap_supplement_facts.parquet from CAS JSON caches.",
)
def vietcap_supplement_asset(
    paths: FinIntelPathsResource,
    state: StateStoreResource,
    storage: StorageResource,
) -> dg.MaterializeResult[None]:
    """Rebuild ``vietcap_supplement_facts.parquet`` atomically under ``pipeline.lock``."""
    data_root = paths.resolved_data_root()
    supp_dir = data_root / "raw_disclosures" / "vietcap_supplement"
    issuers_path = paths.resolved_issuers_path()
    if not supp_dir.is_dir() or not issuers_path.is_file():
        return dg.MaterializeResult(metadata={"status": "SKIPPED_NO_INPUT", "rows": 0})
    primary_facts = _resolve_primary_facts(paths, storage)
    if primary_facts is None or primary_facts.is_empty():
        return dg.MaterializeResult(metadata={"status": "SKIPPED_NO_INPUT", "rows": 0})

    out_path = paths.resolved_curated_root() / VIETCAP_SUPPLEMENT_FILENAME
    issuers_df = pl.read_parquet(issuers_path)
    with state.pipeline_write_lock(timeout=storage.resolve_lock_timeout()):
        rebuilt = rebuild_vietcap_supplement_parquet(
            data_root=data_root,
            primary_facts=primary_facts,
            issuers=issuers_df,
            output_path=out_path,
        )
    return dg.MaterializeResult(
        metadata={
            "status": "REBUILT",
            "rows": rebuilt.height,
            "output_path": str(out_path),
        }
    )


vietcap_supplement_job = dg.define_asset_job(
    name="vietcap_supplement_job",
    selection=dg.AssetSelection.assets(vietcap_supplement_asset),
    description="Rebuild vietcap_supplement_facts.parquet from cached CAS JSON payloads.",
)

vietcap_supplement_schedule = dg.ScheduleDefinition(
    name="vietcap_supplement_schedule",
    job=vietcap_supplement_job,
    cron_schedule="0 4 * * *",
    execution_timezone="Asia/Ho_Chi_Minh",
    default_status=dg.DefaultScheduleStatus.RUNNING,
    description="Daily 04:00 ICT rebuild of curated vietcap_supplement_facts.parquet.",
)


@dg.asset(
    pool=PUBLIC_DISCLOSURE_POOL,
    group_name="extension_ports",
    description="Mon-Fri HNX CBonds Port 4 corporate bond risk signals collection.",
)
def corporate_bond_signals_asset(
    paths: FinIntelPathsResource,
    state: StateStoreResource,
    storage: StorageResource,
    disclosure_fetcher: DisclosureFetcherResource,
) -> dg.MaterializeResult[None]:
    """Collect and persist ``bonds/corporate_bond_signals.parquet`` under ``pipeline.lock``."""
    out_path = paths.resolved_data_root() / "bonds" / CORPORATE_BOND_SIGNALS_TABLE
    if not disclosure_fetcher.effective_fetch_online():
        existing_rows = (
            validate_corporate_bond_signals(pl.read_parquet(out_path)).height
            if out_path.is_file()
            else 0
        )
        return dg.MaterializeResult(
            metadata={"status": "SKIPPED_OFFLINE", "rows": existing_rows}
        )

    issuers_path = paths.resolved_issuers_path()
    if not issuers_path.is_file():
        return dg.MaterializeResult(
            metadata={"status": "SKIPPED_NO_ISSUERS", "rows": 0}
        )
    issuers_df = pl.read_parquet(issuers_path)
    corp_df = (
        issuers_df.filter(pl.col("accounting_regime") == "CORPORATE")
        if "accounting_regime" in issuers_df.columns
        else issuers_df
    )
    id_by_ticker = {
        str(row["ticker"]).strip().upper(): str(row["issuer_id"])
        for row in corp_df.select("issuer_id", "ticker").to_dicts()
    }
    tickers = sorted(id_by_ticker)
    if not tickers:
        return dg.MaterializeResult(
            metadata={"status": "SKIPPED_NO_ISSUERS", "rows": 0}
        )

    collector = HnxCbondsCollector()
    frame = collector.fetch_bond_signals(
        tickers=tickers,
        as_of=datetime.now(VN_TZ).date(),
        issuer_id_by_ticker=id_by_ticker,
    )
    with state.pipeline_write_lock(timeout=storage.resolve_lock_timeout()):
        write_bond_signals_parquet(frame, out_path)
    return dg.MaterializeResult(
        metadata={
            "status": "SYNCED",
            "rows": frame.height,
            "output_path": str(out_path),
        }
    )


corporate_bond_signals_job = dg.define_asset_job(
    name="corporate_bond_signals_job",
    selection=dg.AssetSelection.assets(corporate_bond_signals_asset),
    description="Mon-Fri Port 4 corporate bond distress signals ingestion.",
)

corporate_bond_signals_schedule = dg.ScheduleDefinition(
    name="corporate_bond_signals_schedule",
    job=corporate_bond_signals_job,
    cron_schedule="30 19 * * 1-5",
    execution_timezone="Asia/Ho_Chi_Minh",
    default_status=dg.DefaultScheduleStatus.RUNNING,
    description="Mon-Fri 19:30 ICT Port 4 HNX CBonds corporate bond signals sync.",
)


def process_queued_issuer_lifecycle_events(
    *,
    store: OpsQaStoreProtocol,
    issuers_path: Path,
    limit: int = 100,
) -> tuple[int, int, str | None]:
    """Consume ``QUEUED_FOR_SYNC`` issuer lifecycle events and update ``issuers.parquet``."""
    events = store.list_queued_lifecycle_events(limit=limit)
    if not events:
        return 0, 0, None

    if not issuers_path.is_file():
        for ev in events:
            store.update_lifecycle_event_status(
                event_id=ev.event_id,
                status="FAILED",
                notes_append="Missing curated issuers.parquet target.",
            )
        return 0, len(events), None

    issuers_df = canonicalize_table(pl.read_parquet(issuers_path), ISSUERS_SCHEMA)
    rows = issuers_df.to_dicts()
    synced_ids: list[str] = []
    failed_count = 0

    for ev in events:
        clean_exchange = ev.exchange.strip().upper()
        if clean_exchange not in _VALID_EXCHANGES:
            store.update_lifecycle_event_status(
                event_id=ev.event_id,
                status="FAILED",
                notes_append=f"Unsupported exchange: {clean_exchange}",
            )
            failed_count += 1
            continue

        match_idx = next(
            (
                i
                for i, r in enumerate(rows)
                if str(r["issuer_id"]) == ev.issuer_id
                or str(r["ticker"]).strip().upper() == ev.ticker.strip().upper()
            ),
            None,
        )
        ev_type = ev.event_type.strip().upper()

        if ev_type == "DELISTING":
            if match_idx is None:
                store.update_lifecycle_event_status(
                    event_id=ev.event_id,
                    status="FAILED",
                    notes_append=f"Unknown issuer for DELISTING: {ev.ticker}",
                )
                failed_count += 1
                continue
            rows[match_idx]["delisted_date"] = ev.effective_date
            rows[match_idx]["exchange"] = (
                "DELISTED"
                if clean_exchange == "DELISTED"
                else rows[match_idx]["exchange"]
            )
        elif ev_type in {"IPO_LISTING", "NEW_LISTING", "IPO"} and match_idx is None:
            rows.append(
                {
                    "issuer_id": ev.issuer_id,
                    "ticker": ev.ticker.strip().upper(),
                    "exchange": clean_exchange,
                    "company_name_vn": ev.ticker.strip().upper(),
                    "accounting_regime": "CORPORATE",
                    "icb_code_level2": "0000",
                    "icb_name_level2": "Chưa phân loại",
                    "icb_code_level3": "0000",
                    "icb_name_level3": "Chưa phân loại",
                    "industry_snapshot_date": ev.effective_date,
                    "delisted_date": None,
                }
            )
        else:
            if match_idx is None:
                store.update_lifecycle_event_status(
                    event_id=ev.event_id,
                    status="FAILED",
                    notes_append=f"Unknown issuer for {ev_type}: {ev.ticker}",
                )
                failed_count += 1
                continue
            rows[match_idx]["exchange"] = clean_exchange
            rows[match_idx]["industry_snapshot_date"] = ev.effective_date
            if ev_type in {"IPO_LISTING", "NEW_LISTING", "IPO"}:
                rows[match_idx]["delisted_date"] = None

        synced_ids.append(str(ev.event_id))

    if synced_ids:
        updated_df = canonicalize_table(
            pl.DataFrame(rows, schema=ISSUERS_SCHEMA), ISSUERS_SCHEMA
        )
        _atomic_write_parquet(updated_df, issuers_path)
        for ev_id_str in synced_ids:
            from uuid import UUID

            store.update_lifecycle_event_status(
                event_id=UUID(ev_id_str),
                status="SYNCED",
                notes_append="Applied to issuers.parquet.",
            )

    return len(synced_ids), failed_count, (synced_ids[-1] if synced_ids else None)


@dg.sensor(
    name="issuer_lifecycle_sync_sensor",
    job=downstream_publish_job,
    minimum_interval_seconds=60,
    default_status=dg.DefaultSensorStatus.RUNNING,
    description="Consumes QUEUED_FOR_SYNC issuer lifecycle events and updates issuers.parquet.",
)
def issuer_lifecycle_sync_sensor(
    context: dg.SensorEvaluationContext,
    paths: FinIntelPathsResource,
    state: StateStoreResource,
    storage: StorageResource,
) -> dg.RunRequest | dg.SkipReason:
    """Apply pending ``issuer_lifecycle_events`` rows and trigger publish when updated."""
    del context
    dsn = os.getenv("FININTEL_APP_PG_DSN", "").strip()
    if not dsn:
        return dg.SkipReason("FININTEL_APP_PG_DSN is not configured.")

    from finintel.ops._pg_store import PostgresOpsQaStore

    store = PostgresOpsQaStore(dsn)
    with state.pipeline_write_lock(timeout=storage.resolve_lock_timeout()):
        synced, failed, last_id = process_queued_issuer_lifecycle_events(
            store=store,
            issuers_path=paths.resolved_issuers_path(),
        )
    if synced <= 0 or last_id is None:
        return dg.SkipReason(f"No synced issuer lifecycle events (failed={failed}).")
    return dg.RunRequest(
        run_key=f"issuer-lifecycle-{last_id}",
        tags={
            "finintel/trigger": "issuer_lifecycle_sync_sensor",
            "synced_events": str(synced),
            "failed_events": str(failed),
        },
    )


@dg.op(
    name="purge_expired_private_credit_dossiers",
    description="Delete expired private_credit_dossiers and private_credit_facts rows from PostgreSQL.",
)
def purge_expired_private_credit_dossiers(
    context: OpExecutionContext,
) -> dict[str, int]:
    """Delete private credit dossiers whose ``retention_expires_at`` has passed."""
    dsn = os.getenv("FININTEL_APP_PG_DSN", "").strip()
    if not dsn:
        context.log.warning("FININTEL_APP_PG_DSN is unset; skipping retention purge.")
        return {"purged_dossiers": 0}

    from finintel.private_credit._store import PostgresPrivateCreditStore

    purged = PostgresPrivateCreditStore(dsn).purge_expired_dossiers()
    context.log.info("Purged %d expired private credit dossier(s).", purged)
    return {"purged_dossiers": purged}


@dg.job(
    name="private_credit_retention_purge_job",
    description="Daily PostgreSQL retention cleanup for expired private credit dossiers.",
)
def private_credit_retention_purge_job() -> None:
    purge_expired_private_credit_dossiers()


private_credit_retention_purge_schedule = dg.ScheduleDefinition(
    name="private_credit_retention_purge_schedule",
    job=private_credit_retention_purge_job,
    cron_schedule="30 3 * * *",
    execution_timezone="Asia/Ho_Chi_Minh",
    default_status=dg.DefaultScheduleStatus.RUNNING,
    description="Daily 03:30 ICT cleanup of expired private credit dossiers & facts.",
)
