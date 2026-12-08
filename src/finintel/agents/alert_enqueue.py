"""Platform-only SAVEPOINT alert-to-agent enqueue hook for ``vps_runner.py`` (B-10).

Import isolation invariant (B-11):
- Strictly platform-only (zero ``langgraph``, ``langchain*``, ``psycopg_pool``, ``pymupdf``).
- Never modifies ``src/finintel/alerts/dispatcher.py`` (0 net LOC ratchet).
"""

from __future__ import annotations

import json
import logging
import os
from collections import OrderedDict
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any
from uuid import UUID, uuid4

from finintel.agents._store_models import (
    DEFAULT_MAX_ATTEMPTS,
    DEFAULT_PROMPT_VERSION,
    compute_alert_dedup_key,
    utc_now,
)
from finintel.serving.observability import (
    record_agent_enqueue,
    record_agent_enqueue_error,
)

DEFAULT_MAX_ALERT_INVESTIGATIONS_PER_CYCLE = 15
_ACTIVE_CONFLICT_PREDICATE = (
    "status IN ('PENDING', 'RUNNING', 'AWAITING_HUMAN', 'RESUME_PENDING', 'COMPLETED')"
)
logger = logging.getLogger("finintel.agents.alert_enqueue")


@dataclass(frozen=True)
class AlertEnqueueResult:
    """Outcome summary of one SAVEPOINT-guarded alert-enqueue pass."""

    enqueued: int = 0
    updated: int = 0
    skipped: int = 0
    failed: bool = False


def is_alert_enqueue_enabled() -> bool:
    """Return True unless ``FININTEL_AGENT_ALERT_ENQUEUE_ENABLED`` is explicitly disabled."""
    raw = os.getenv("FININTEL_AGENT_ALERT_ENQUEUE_ENABLED", "1").strip().lower()
    return raw not in {"0", "false", "no", "off"}


def resolve_alert_cycle_cap(explicit: int | None = None) -> int:
    """Resolve bounded per-cycle unique ticker cap (default 15, clamped 1..50)."""
    if explicit is not None:
        return max(1, min(int(explicit), 50))
    raw = os.getenv("FININTEL_AGENT_ALERT_CYCLE_CAP", "").strip()
    if not raw:
        return DEFAULT_MAX_ALERT_INVESTIGATIONS_PER_CYCLE
    try:
        parsed = int(raw)
    except ValueError:
        return DEFAULT_MAX_ALERT_INVESTIGATIONS_PER_CYCLE
    return max(1, min(parsed, 50))


def enqueue_alert_investigations_in_tx(
    conn: Any,
    *,
    snapshot_id: str,
    as_of_date: date | None = None,
    max_per_cycle: int | None = None,
    include_pdf: bool = True,
    now: datetime | None = None,
) -> AlertEnqueueResult:
    """Enqueue CRITICAL/HIGH persisted alert events inside caller's transaction via SAVEPOINT.

    Any lock timeout or schema error rolls back strictly to ``sp_agent_enqueue`` so
    ``alert_dispatch_watermark`` commits cleanly without blocking alert delivery.
    """
    if not is_alert_enqueue_enabled():
        return AlertEnqueueResult()

    ts = utc_now(now)
    effective_as_of = as_of_date or ts.astimezone(UTC).date()
    cap = resolve_alert_cycle_cap(max_per_cycle)
    enqueued = 0
    updated = 0
    skipped = 0

    conn.execute("SAVEPOINT sp_agent_enqueue")
    try:
        conn.execute("SET LOCAL lock_timeout = '2s'")
        reg_row = conn.execute(
            "SELECT to_regclass('public.forensic_investigation_runs')"
        ).fetchone()
        if reg_row is None or reg_row[0] is None:
            conn.execute("RELEASE SAVEPOINT sp_agent_enqueue")
            return AlertEnqueueResult()

        rows = conn.execute(
            """
            SELECT event_id, ticker, severity
            FROM market_alert_events
            WHERE snapshot_id = %s
              AND severity IN ('CRITICAL', 'HIGH')
            ORDER BY
                CASE severity WHEN 'CRITICAL' THEN 0 ELSE 1 END ASC,
                detected_at ASC,
                event_id ASC
            """,
            (snapshot_id,),
        ).fetchall()

        by_ticker: OrderedDict[str, list[UUID]] = OrderedDict()
        for row in rows:
            eid = UUID(str(row[0]))
            ticker = str(row[1]).strip().upper()
            if not ticker:
                continue
            by_ticker.setdefault(ticker, []).append(eid)

        selected_items = list(by_ticker.items())[:cap]
        skipped = max(0, len(by_ticker) - len(selected_items))

        for ticker, event_ids in selected_items:
            rid = uuid4()
            dedup_key = compute_alert_dedup_key(
                ticker=ticker, snapshot_id=snapshot_id, include_pdf=include_pdf
            )
            eids_json = json.dumps([str(e) for e in event_ids])
            res = conn.execute(
                f"""
                INSERT INTO forensic_investigation_runs (
                    run_id, thread_id, dedup_key, ticker, snapshot_id, as_of_date,
                    trigger_type, trigger_event_id, trigger_event_ids_json,
                    include_pdf, hitl_enabled, execution_mode, status,
                    max_attempts, prompt_version, created_at, updated_at
                )
                VALUES (
                    %s, %s, %s, %s, %s, %s,
                    'ALERT_EVENT', %s, %s::jsonb,
                    %s, FALSE, 'LLM_CERTIFIED', 'PENDING',
                    %s, %s, %s, %s
                )
                ON CONFLICT (dedup_key) WHERE {_ACTIVE_CONFLICT_PREDICATE}
                DO UPDATE SET
                    trigger_event_id = COALESCE(
                        forensic_investigation_runs.trigger_event_id,
                        EXCLUDED.trigger_event_id
                    ),
                    trigger_event_ids_json = (
                        SELECT COALESCE(jsonb_agg(DISTINCT elem), '[]'::jsonb)
                        FROM jsonb_array_elements(
                            forensic_investigation_runs.trigger_event_ids_json
                            || EXCLUDED.trigger_event_ids_json
                        ) AS elem
                    ),
                    updated_at = EXCLUDED.updated_at
                RETURNING (xmax = 0) AS inserted
                """,
                (
                    rid,
                    f"forensic:{rid}",
                    dedup_key,
                    ticker,
                    snapshot_id,
                    effective_as_of,
                    event_ids[0],
                    eids_json,
                    include_pdf,
                    DEFAULT_MAX_ATTEMPTS,
                    DEFAULT_PROMPT_VERSION,
                    ts,
                    ts,
                ),
            ).fetchone()
            if res is not None and bool(res[0]):
                enqueued += 1
                record_agent_enqueue("ALERT_EVENT", "LLM_CERTIFIED")
            else:
                updated += 1

        conn.execute("RELEASE SAVEPOINT sp_agent_enqueue")
        return AlertEnqueueResult(
            enqueued=enqueued, updated=updated, skipped=skipped, failed=False
        )
    except Exception as exc:
        logger.warning(
            "agent_alert_enqueue_rolled_back: %s",
            type(exc).__name__,
            extra={
                "event": "agent_alert_enqueue_rolled_back",
                "snapshot_id": snapshot_id,
            },
        )
        record_agent_enqueue_error("ALERT_EVENT", "DB_ERROR")
        try:
            conn.execute("ROLLBACK TO SAVEPOINT sp_agent_enqueue")
            conn.execute("RELEASE SAVEPOINT sp_agent_enqueue")
        except Exception:
            pass
        return AlertEnqueueResult(failed=True)


__all__ = [
    "DEFAULT_MAX_ALERT_INVESTIGATIONS_PER_CYCLE",
    "AlertEnqueueResult",
    "enqueue_alert_investigations_in_tx",
    "is_alert_enqueue_enabled",
    "resolve_alert_cycle_cap",
]
