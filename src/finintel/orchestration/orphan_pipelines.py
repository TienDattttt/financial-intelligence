"""Dagster assets, jobs, schedules, and sensors wiring orphan V2/V3 pipelines (T4.4).

Verified Sources:
    - Dagster Official Documentation (Assets, Jobs, Schedules & Sensors):
      https://docs.dagster.io/guides/automate/
    - tasks/plan.md & tasks/todo.md (Phase 4 T4.4)
"""

import json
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
from finintel.ingestion.fx_debt_collector import (
    ConfiguredFxDebtExposureCollector,
    write_fx_debt_exposure_parquet,
)
from finintel.ingestion.issuer_bootstrap import sanitize_issuer_text
from finintel.ingestion.pdf_catalog_builder import (
    extract_pdf_catalog_rows_from_raw_archive,
    parse_cafef_html_file,
    upsert_disclosure_pdf_catalog,
)
from finintel.ingestion.vietcap_supplement_collector import (
    hydrate_vietcap_bs_caches_from_raw_archive,
    sync_vietcap_supplement_json_caches,
)
from finintel.normalization.supplement_merge import (
    VIETCAP_SUPPLEMENT_FILENAME,
    rebuild_vietcap_supplement_parquet,
)
from finintel.ops.qa_service import OpsQaStoreProtocol
from finintel.orchestration._config_resolvers import resolve_orchestration_env_name
from finintel.orchestration.assets import VN_TZ, downstream_publish_job
from finintel.orchestration.partitions import (
    PIPELINE_WRITE_POOL,
    PUBLIC_DISCLOSURE_POOL,
    sync_corporate_ticker_partitions,
)
from finintel.orchestration.resources import (
    DisclosureFetcherResource,
    FinIntelPathsResource,
    StateStoreResource,
    StorageResource,
)
from finintel.ports.bonds import (
    CORPORATE_BOND_SIGNALS_TABLE,
    FX_DEBT_EXPOSURE_TABLE,
    validate_corporate_bond_signals,
    validate_fx_debt_exposure,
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


class VietcapSupplementConfig(dg.Config):
    """Runtime options for ``vietcap_supplement_asset`` online fetch gating."""

    fetch_online: bool | None = None


def _should_fetch_vietcap_supplement_online(
    config: VietcapSupplementConfig, paths: FinIntelPathsResource
) -> bool:
    if config.fetch_online is not None:
        return bool(config.fetch_online)
    settings = paths.load_settings_dict()
    env_name = resolve_orchestration_env_name(
        settings,
        "disclosure_fetch_online_env",
        "FININTEL_DISCLOSURE_FETCH_ONLINE",
    )
    if env_name not in os.environ:
        return False
    raw_val = os.getenv(env_name, "").strip().lower()
    if raw_val in {"1", "true", "yes", "on"}:
        return True
    if raw_val in {"0", "false", "no", "off", ""}:
        return False
    raise ContractViolationError(
        f"{env_name} must be a boolean string ('true'/'false')."
    )


@dg.asset(
    pool=PUBLIC_DISCLOSURE_POOL,
    group_name="extension_ports",
    description="Daily collection and rebuild of curated vietcap_supplement_facts.parquet.",
)
def vietcap_supplement_asset(
    config: VietcapSupplementConfig,
    paths: FinIntelPathsResource,
    state: StateStoreResource,
    storage: StorageResource,
) -> dg.MaterializeResult[None]:
    """Sync Vietcap IQ section JSON caches (when online) and rebuild supplement Parquet."""
    data_root = paths.resolved_data_root()
    supp_dir = data_root / "raw_disclosures" / "vietcap_supplement"
    issuers_path = paths.resolved_issuers_path()
    if not issuers_path.is_file():
        return dg.MaterializeResult(metadata={"status": "SKIPPED_NO_INPUT", "rows": 0})
    primary_facts = _resolve_primary_facts(paths, storage)
    if primary_facts is None or primary_facts.is_empty():
        return dg.MaterializeResult(metadata={"status": "SKIPPED_NO_INPUT", "rows": 0})

    issuers_df = pl.read_parquet(issuers_path)
    online_sync = _should_fetch_vietcap_supplement_online(config, paths)
    fetched_files = 0
    if online_sync:
        corp_df = (
            issuers_df.filter(pl.col("accounting_regime") == "CORPORATE")
            if "accounting_regime" in issuers_df.columns
            else issuers_df
        )
        if "delisted_date" in corp_df.columns:
            corp_df = corp_df.filter(pl.col("delisted_date").is_null())
        if "exchange" in corp_df.columns:
            corp_df = corp_df.filter(pl.col("exchange") != "DELISTED")
        tickers = sorted(
            {
                str(t).strip().upper()
                for t in corp_df["ticker"].to_list()
                if isinstance(t, str) and str(t).strip()
            }
        )
        state_store = state.initialize()
        sync_summary = sync_vietcap_supplement_json_caches(
            data_root=data_root,
            tickers=tickers,
            fetcher=DisclosureFetcherResource(fetch_online=True),
            state_store=state_store,
        )
        fetched_files = sync_summary.fetched_files
    else:
        hydrate_vietcap_bs_caches_from_raw_archive(
            raw_root=paths.resolved_raw_root(),
            bs_cache_dir=data_root / "raw_disclosures" / "vietcap_iq",
        )

    if not supp_dir.is_dir():
        return dg.MaterializeResult(metadata={"status": "SKIPPED_NO_INPUT", "rows": 0})

    out_path = paths.resolved_curated_root() / VIETCAP_SUPPLEMENT_FILENAME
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
            "fetched_files": fetched_files,
            "output_path": str(out_path),
        }
    )


vietcap_supplement_job = dg.define_asset_job(
    name="vietcap_supplement_job",
    selection=dg.AssetSelection.assets(vietcap_supplement_asset),
    description="Sync and rebuild vietcap_supplement_facts.parquet from Vietcap IQ JSON payloads.",
)


@dg.schedule(
    name="vietcap_supplement_schedule",
    job=vietcap_supplement_job,
    cron_schedule="0 4 * * *",
    execution_timezone="Asia/Ho_Chi_Minh",
    default_status=dg.DefaultScheduleStatus.RUNNING,
    description="Daily 04:00 ICT sync and rebuild of curated vietcap_supplement_facts.parquet.",
)
def vietcap_supplement_schedule(
    context: dg.ScheduleEvaluationContext,
    paths: FinIntelPathsResource,
) -> dg.RunRequest:
    _ = context
    online = DisclosureFetcherResource().effective_fetch_online(
        settings=paths.load_settings_dict()
    )
    return dg.RunRequest(
        run_config=dg.RunConfig(
            ops={
                "vietcap_supplement_asset": VietcapSupplementConfig(fetch_online=online)
            }
        )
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
    if not disclosure_fetcher.effective_fetch_online(
        settings=paths.load_settings_dict()
    ):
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
    if "delisted_date" in corp_df.columns:
        corp_df = corp_df.filter(pl.col("delisted_date").is_null())
    if "exchange" in corp_df.columns:
        corp_df = corp_df.filter(pl.col("exchange") != "DELISTED")
    id_by_ticker = {
        str(row["ticker"]).strip().upper(): str(row["issuer_id"])
        for row in corp_df.select("issuer_id", "ticker").to_dicts()
    }
    tickers = sorted(id_by_ticker)
    if not tickers:
        return dg.MaterializeResult(
            metadata={"status": "SKIPPED_NO_ISSUERS", "rows": 0}
        )

    collector = HnxCbondsCollector.from_env()
    frame = collector.fetch_bond_signals(
        tickers=tickers,
        as_of=datetime.now(VN_TZ).date(),
        issuer_id_by_ticker=id_by_ticker,
        isolate_ticker_errors=True,
        max_retries=1,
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


def _extract_ipo_metadata_from_notes(notes: str | None, ticker: str) -> dict[str, str]:
    clean_tk = ticker.strip().upper()
    defaults = {
        "company_name_vn": clean_tk,
        "icb_code_level2": "0000",
        "icb_name_level2": "Chưa phân loại",
        "icb_code_level3": "0000",
        "icb_name_level3": "Chưa phân loại",
    }
    if not isinstance(notes, str) or not notes.strip():
        return defaults
    try:
        parsed = json.loads(notes)
    except ValueError:
        return defaults
    if not isinstance(parsed, dict):
        return defaults
    out = dict(defaults)
    for key in out:
        val = parsed.get(key)
        if isinstance(val, str) and val.strip():
            sanitized = sanitize_issuer_text(val)
            if sanitized:
                out[key] = sanitized
    return out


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
            ipo_meta = _extract_ipo_metadata_from_notes(ev.notes, ev.ticker)
            rows.append(
                {
                    "issuer_id": ev.issuer_id,
                    "ticker": ev.ticker.strip().upper(),
                    "exchange": clean_exchange,
                    "company_name_vn": ipo_meta["company_name_vn"],
                    "accounting_regime": "CORPORATE",
                    "icb_code_level2": ipo_meta["icb_code_level2"],
                    "icb_name_level2": ipo_meta["icb_name_level2"],
                    "icb_code_level3": ipo_meta["icb_code_level3"],
                    "icb_name_level3": ipo_meta["icb_name_level3"],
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
                ipo_meta = _extract_ipo_metadata_from_notes(ev.notes, ev.ticker)
                if ipo_meta["company_name_vn"] != ev.ticker.strip().upper():
                    rows[match_idx]["company_name_vn"] = ipo_meta["company_name_vn"]
                if ipo_meta["icb_code_level2"] != "0000":
                    rows[match_idx]["icb_code_level2"] = ipo_meta["icb_code_level2"]
                    rows[match_idx]["icb_name_level2"] = ipo_meta["icb_name_level2"]
                if ipo_meta["icb_code_level3"] != "0000":
                    rows[match_idx]["icb_code_level3"] = ipo_meta["icb_code_level3"]
                    rows[match_idx]["icb_name_level3"] = ipo_meta["icb_name_level3"]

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
    """Apply pending ``issuer_lifecycle_events`` rows, sync partitions, and trigger publish."""
    dsn = os.getenv("FININTEL_APP_PG_DSN", "").strip()
    if not dsn:
        return dg.SkipReason("FININTEL_APP_PG_DSN is not configured.")

    from finintel.ops._pg_store import PostgresOpsQaStore

    store = PostgresOpsQaStore(dsn)
    issuers_path = paths.resolved_issuers_path()
    with state.pipeline_write_lock(timeout=storage.resolve_lock_timeout()):
        synced, failed, last_id = process_queued_issuer_lifecycle_events(
            store=store,
            issuers_path=issuers_path,
        )
    if synced <= 0 or last_id is None:
        return dg.SkipReason(f"No synced issuer lifecycle events (failed={failed}).")
    active_count = 0
    dagster_instance: dg.DagsterInstance | None = None
    try:
        dagster_instance = context.instance
    except (AttributeError, dg.DagsterInvariantViolationError):
        dagster_instance = None
    if dagster_instance is not None and issuers_path.is_file():
        synced_parts = sync_corporate_ticker_partitions(
            dagster_instance,
            issuers_path=issuers_path,
            prune_removed=True,
        )
        active_count = len(synced_parts)
    return dg.RunRequest(
        run_key=f"issuer-lifecycle-{last_id}",
        tags={
            "finintel/trigger": "issuer_lifecycle_sync_sensor",
            "synced_events": str(synced),
            "failed_events": str(failed),
            "active_corporate_partitions": str(active_count),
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


def _load_issuer_id_by_ticker(issuers_path: Path) -> dict[str, str]:
    if not issuers_path.is_file():
        return {}
    issuers_df = pl.read_parquet(issuers_path)
    if not {"issuer_id", "ticker"}.issubset(set(issuers_df.columns)):
        return {}
    return {
        str(row["ticker"]).strip().upper(): str(row["issuer_id"])
        for row in issuers_df.select("issuer_id", "ticker").to_dicts()
    }


@dg.asset(
    pool=PIPELINE_WRITE_POOL,
    group_name="extension_ports",
    description="Daily reconciliation of PIT disclosure_pdf_catalog.parquet from RawArchive & CafeF caches.",
)
def disclosure_pdf_catalog_asset(
    paths: FinIntelPathsResource,
    state: StateStoreResource,
    storage: StorageResource,
) -> dg.MaterializeResult[None]:
    """Reconcile ``regulatory_ledger/disclosure_pdf_catalog.parquet`` atomically."""
    data_root = paths.resolved_data_root()
    id_map = _load_issuer_id_by_ticker(paths.resolved_issuers_path())
    rows = extract_pdf_catalog_rows_from_raw_archive(
        paths.resolved_raw_root(), issuer_id_by_ticker=id_map
    )
    html_cache = data_root / "raw_disclosures" / "cafef_bctc"
    if html_cache.is_dir():
        for html_file in sorted(html_cache.glob("*.html")):
            tk = html_file.stem.strip().upper()
            rows.extend(parse_cafef_html_file(html_file, issuer_id=id_map.get(tk, tk)))
    out_path = data_root / "regulatory_ledger" / "disclosure_pdf_catalog.parquet"
    if not rows and not out_path.is_file():
        return dg.MaterializeResult(metadata={"status": "SKIPPED_NO_INPUT", "rows": 0})
    with state.pipeline_write_lock(timeout=storage.resolve_lock_timeout()):
        merged = upsert_disclosure_pdf_catalog(rows, out_path)
    return dg.MaterializeResult(
        metadata={
            "status": "SYNCED",
            "rows": merged.height,
            "output_path": str(out_path),
        }
    )


disclosure_pdf_catalog_job = dg.define_asset_job(
    name="disclosure_pdf_catalog_job",
    selection=dg.AssetSelection.assets(disclosure_pdf_catalog_asset),
    description="Reconcile PIT disclosure_pdf_catalog.parquet from archived CafeF BCTC HTMLs.",
)

disclosure_pdf_catalog_schedule = dg.ScheduleDefinition(
    name="disclosure_pdf_catalog_schedule",
    job=disclosure_pdf_catalog_job,
    cron_schedule="15 4 * * *",
    execution_timezone="Asia/Ho_Chi_Minh",
    default_status=dg.DefaultScheduleStatus.RUNNING,
    description="Daily 04:15 ICT reconciliation of disclosure_pdf_catalog.parquet.",
)


@dg.asset(
    pool=PUBLIC_DISCLOSURE_POOL,
    group_name="extension_ports",
    description="Mon-Fri Port 4 disclosed net foreign-currency debt exposure collection.",
)
def fx_debt_exposure_asset(
    paths: FinIntelPathsResource,
    state: StateStoreResource,
    storage: StorageResource,
    disclosure_fetcher: DisclosureFetcherResource,
) -> dg.MaterializeResult[None]:
    """Collect and PIT-upsert ``bonds/fx_debt_exposure.parquet`` when configured."""
    out_path = paths.resolved_data_root() / "bonds" / FX_DEBT_EXPOSURE_TABLE
    existing_rows = (
        validate_fx_debt_exposure(pl.read_parquet(out_path)).height
        if out_path.is_file()
        else 0
    )
    collector = ConfiguredFxDebtExposureCollector.from_env()
    if collector is None:
        return dg.MaterializeResult(
            metadata={"status": "SKIPPED_UNCONFIGURED", "rows": existing_rows}
        )
    if collector.feed_path is None and not disclosure_fetcher.effective_fetch_online(
        settings=paths.load_settings_dict()
    ):
        return dg.MaterializeResult(
            metadata={"status": "SKIPPED_OFFLINE", "rows": existing_rows}
        )
    issuers_path = paths.resolved_issuers_path()
    if not issuers_path.is_file():
        return dg.MaterializeResult(
            metadata={"status": "SKIPPED_NO_ISSUERS", "rows": existing_rows}
        )
    issuers_df = pl.read_parquet(issuers_path)
    corp_df = (
        issuers_df.filter(pl.col("accounting_regime") == "CORPORATE")
        if "accounting_regime" in issuers_df.columns
        else issuers_df
    )
    if "delisted_date" in corp_df.columns:
        corp_df = corp_df.filter(pl.col("delisted_date").is_null())
    if "exchange" in corp_df.columns:
        corp_df = corp_df.filter(pl.col("exchange") != "DELISTED")
    id_by_ticker = {
        str(row["ticker"]).strip().upper(): str(row["issuer_id"])
        for row in corp_df.select("issuer_id", "ticker").to_dicts()
    }
    tickers = sorted(id_by_ticker)
    if not tickers:
        return dg.MaterializeResult(
            metadata={"status": "SKIPPED_NO_ISSUERS", "rows": existing_rows}
        )
    frame = collector.fetch_fx_debt_exposure(
        tickers=tickers,
        as_of=datetime.now(VN_TZ).date(),
        issuer_id_by_ticker=id_by_ticker,
        isolate_ticker_errors=True,
    )
    with state.pipeline_write_lock(timeout=storage.resolve_lock_timeout()):
        write_fx_debt_exposure_parquet(frame, out_path)
    return dg.MaterializeResult(
        metadata={
            "status": "SYNCED",
            "rows": frame.height,
            "output_path": str(out_path),
        }
    )


fx_debt_exposure_job = dg.define_asset_job(
    name="fx_debt_exposure_job",
    selection=dg.AssetSelection.assets(fx_debt_exposure_asset),
    description="Mon-Fri Port 4 FX debt exposure ingestion when configured.",
)

fx_debt_exposure_schedule = dg.ScheduleDefinition(
    name="fx_debt_exposure_schedule",
    job=fx_debt_exposure_job,
    cron_schedule="45 19 * * 1-5",
    execution_timezone="Asia/Ho_Chi_Minh",
    default_status=dg.DefaultScheduleStatus.RUNNING,
    description="Mon-Fri 19:45 ICT Port 4 FX debt exposure sync.",
)
