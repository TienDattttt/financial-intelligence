"""Periodic VPS maintenance loop when Dagster ETL is absent (B7)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
import logging
from pathlib import Path
from typing import Any

import polars as pl

from finintel.ops._pg_store import PostgresOpsQaStore
from finintel.private_credit._store import PostgresPrivateCreditStore

logger = logging.getLogger("finintel.alerts.vps_maintenance")


@dataclass(frozen=True, slots=True)
class VpsMaintenanceSummary:
    """Summary of one periodic VPS maintenance pass."""

    purged_dossiers: int
    reconciled_lifecycle_events: int
    reconciled_reingest_tickets: int


def _lifecycle_reflected_in_snapshot(
    ev: Any,
    issuers_by_id: dict[str, dict[str, object]],
    issuers_by_ticker: dict[str, dict[str, object]],
) -> bool:
    row = issuers_by_id.get(str(ev.issuer_id)) or issuers_by_ticker.get(
        str(ev.ticker).strip().upper()
    )
    if row is None:
        return False
    snap_exchange = str(row.get("exchange") or "").strip().upper()
    target_exchange = str(ev.exchange or "").strip().upper()
    delisted_val = row.get("delisted_date")
    ev_type = str(ev.event_type or "").strip().upper()
    if ev_type == "DELISTING":
        return snap_exchange == "DELISTED" or isinstance(delisted_val, date)
    if ev_type in {"EXCHANGE_TRANSFER", "IPO_LISTING"}:
        return snap_exchange == target_exchange
    if ev_type == "FY_END_CHANGE":
        fy_val = row.get("fy_end_month")
        return isinstance(fy_val, int) and fy_val == int(ev.fy_end_month)
    return snap_exchange == target_exchange


def _reconcile_lifecycle_queue(
    ops_store: Any,
    active_issuers_df: pl.DataFrame | None,
) -> int:
    if active_issuers_df is None or active_issuers_df.is_empty():
        return 0
    queued = ops_store.list_queued_lifecycle_events(limit=100)
    if not queued:
        return 0
    issuers_by_id: dict[str, dict[str, object]] = {}
    issuers_by_ticker: dict[str, dict[str, object]] = {}
    for row in active_issuers_df.to_dicts():
        iid = str(row.get("issuer_id") or "").strip()
        tkr = str(row.get("ticker") or "").strip().upper()
        if iid:
            issuers_by_id[iid] = row
        if tkr:
            issuers_by_ticker[tkr] = row

    reconciled = 0
    for ev in queued:
        if _lifecycle_reflected_in_snapshot(ev, issuers_by_id, issuers_by_ticker):
            ops_store.update_lifecycle_event_status(
                event_id=ev.event_id,
                status="SYNCED",
                notes_append="[vps_maintenance] Reconciled against active published snapshot.",
            )
            reconciled += 1
    return reconciled


def _reconcile_reingest_queue(
    ops_store: Any,
    active_filings_df: pl.DataFrame | None,
) -> int:
    if active_filings_df is None or active_filings_df.is_empty():
        return 0
    needed = {"issuer_id", "statement_scope", "period_end_date"}
    if not needed.issubset(set(active_filings_df.columns)):
        return 0
    pending_tickets = ops_store.pending_approved_reingests(limit=50)
    if not pending_tickets:
        return 0

    filings_index: dict[tuple[str, str, str], list[dict[str, object]]] = {}
    for row in active_filings_df.to_dicts():
        key = (
            str(row.get("issuer_id") or "").strip(),
            str(row.get("statement_scope") or "").strip().upper(),
            str(row.get("period_end_date") or "").strip()[:10],
        )
        filings_index.setdefault(key, []).append(row)

    reconciled = 0
    for ticket in pending_tickets:
        if not ticket.revisions:
            continue
        latest_rev = ticket.revisions[-1]
        key = (
            str(ticket.issuer_id).strip(),
            str(ticket.statement_scope).strip().upper(),
            ticket.period_end_date.isoformat(),
        )
        candidates = filings_index.get(key, ())
        matched = False
        for fil in candidates:
            fil_id = str(fil.get("filing_id") or "")
            raw_rev = fil.get("revision_no")
            rev_no = int(raw_rev) if isinstance(raw_rev, (int, float)) else 1
            if fil_id != ticket.filing_id or rev_no >= int(latest_rev.revision_no):
                matched = True
                break
        if matched:
            ops_store.track_reingest_run(
                latest_rev.submission_id,
                status="COMPLETED",
                dagster_run_id=None,
            )
            reconciled += 1
    return reconciled


def run_vps_periodic_maintenance(
    *,
    app_pg_dsn: str,
    data_root: Path,
    active_issuers_df: pl.DataFrame | None = None,
    active_filings_df: pl.DataFrame | None = None,
    private_credit_store: Any | None = None,
    ops_store: Any | None = None,
) -> VpsMaintenanceSummary:
    """Execute bounded 30-day PDPL dossier purge and snapshot queue reconciliation on VPS."""
    _ = data_root
    pc_store = (
        private_credit_store
        if private_credit_store is not None
        else PostgresPrivateCreditStore(app_pg_dsn)
    )
    qa_store = ops_store if ops_store is not None else PostgresOpsQaStore(app_pg_dsn)

    purged = int(pc_store.purge_expired_dossiers())
    rec_lc = _reconcile_lifecycle_queue(qa_store, active_issuers_df)
    rec_re = _reconcile_reingest_queue(qa_store, active_filings_df)

    if purged or rec_lc or rec_re:
        logger.info(
            "vps_periodic_maintenance_completed",
            extra={
                "event": "vps_periodic_maintenance_completed",
                "purged_dossiers": purged,
                "reconciled_lifecycle_events": rec_lc,
                "reconciled_reingest_tickets": rec_re,
            },
        )
    return VpsMaintenanceSummary(
        purged_dossiers=purged,
        reconciled_lifecycle_events=rec_lc,
        reconciled_reingest_tickets=rec_re,
    )


__all__ = ["VpsMaintenanceSummary", "run_vps_periodic_maintenance"]
