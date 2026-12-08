"""PostgreSQL ``finintel_app`` persistence store for V4 forensic agent runs & leases.

Import isolation invariant (B-11):
- Strictly lazy ``psycopg`` imports via ``importlib.import_module("psycopg")``.
- Zero imports of ``langgraph``, ``langchain*``, ``psycopg_pool``, or ``pymupdf``.
"""

from __future__ import annotations

import importlib
import json
import os
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from finintel.agents._pg_store_extras import (
    PostgresForensicAgentExtrasMixin,
    dumps_or_none,
    reserve_budget_in_cursor,
    row_to_run,
    settle_or_release_budget_in_cursor,
)
from finintel.agents._store_models import (
    DEFAULT_MAX_ATTEMPTS,
    DEFAULT_PROMPT_VERSION,
    ZERO_USD,
    AlertEventRef,
    BudgetReserveOutcome,
    InvestigationRunRecord,
    ResumeSubmitOutcome,
    RunCompletionUpdate,
    canonical_json,
    utc_now,
)
from finintel.agents.schemas import (
    ExecutionMode,
    HumanResumeAction,
    RunStatus,
    TriggerType,
)

DEFAULT_PG_CONNECT_TIMEOUT = 5

_RUN_SELECT_COLS = """
    run_id, thread_id, dedup_key, ticker, snapshot_id, as_of_date, trigger_type,
    trigger_event_id, trigger_event_ids_json, requested_by_user_id, include_pdf,
    hitl_enabled, execution_mode, status, lease_owner, lease_expires_at,
    attempt_count, max_attempts, next_retry_at, awaiting_human_expires_at,
    interrupt_payload_json, resume_payload_json, resume_idempotency_key,
    dossier_json, evidence_ledger_json, verifier_status, compliance_passed,
    model_id, prompt_version, input_tokens, output_tokens, estimated_cost_usd,
    elapsed_ms, error_code, created_at, updated_at, completed_at
"""

_ACTIVE_CONFLICT_PREDICATE = (
    "status IN ('PENDING', 'RUNNING', 'AWAITING_HUMAN', 'RESUME_PENDING', 'COMPLETED')"
)


def resolve_agent_app_pg_dsn(explicit: str | None = None) -> str | None:
    """Resolve worker/API PostgreSQL DSN (preferring ``FININTEL_AGENT_APP_PG_DSN``)."""
    raw = (
        explicit.strip()
        if explicit is not None
        else (
            os.getenv("FININTEL_AGENT_APP_PG_DSN", "").strip()
            or os.getenv("FININTEL_APP_PG_DSN", "").strip()
        )
    )
    if not raw:
        return None
    if "connect_timeout=" not in raw and "://" in raw:
        sep = "&" if "?" in raw else "?"
        raw = f"{raw}{sep}connect_timeout={DEFAULT_PG_CONNECT_TIMEOUT}"
    return raw


class PostgresForensicAgentStore(PostgresForensicAgentExtrasMixin):
    """PostgreSQL implementation of ``ForensicAgentStoreProtocol`` backed by ``finintel_app``."""

    def __init__(self, dsn: str) -> None:
        if not dsn or not dsn.strip():
            raise ValueError("PostgreSQL DSN must be non-empty.")
        self._dsn = dsn.strip()

    def _connect(self) -> Any:
        psycopg_mod = importlib.import_module("psycopg")
        return psycopg_mod.connect(self._dsn)

    @contextmanager
    def _conn(self, conn: Any | None = None) -> Iterator[Any]:
        if conn is not None:
            yield conn
            return
        with self._connect() as opened:
            yield opened

    def get_run(self, run_id: UUID) -> InvestigationRunRecord | None:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                f"SELECT {_RUN_SELECT_COLS} FROM forensic_investigation_runs WHERE run_id = %(id)s",
                {"id": run_id},
            )
            row = cur.fetchone()
        return row_to_run(row) if row is not None else None

    def delete_pending_run(self, run_id: UUID) -> bool:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    DELETE FROM forensic_investigation_runs
                    WHERE run_id = %(id)s
                      AND status = 'PENDING'
                      AND lease_owner IS NULL
                    """,
                    {"id": run_id},
                )
                deleted = int(cur.rowcount or 0) > 0
            conn.commit()
        return deleted

    def get_active_run_by_dedup_key(
        self, dedup_key: str
    ) -> InvestigationRunRecord | None:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT {_RUN_SELECT_COLS}
                FROM forensic_investigation_runs
                WHERE dedup_key = %(dk)s AND {_ACTIVE_CONFLICT_PREDICATE}
                LIMIT 1
                """,
                {"dk": dedup_key},
            )
            row = cur.fetchone()
        return row_to_run(row) if row is not None else None

    def create_on_demand_run(
        self,
        *,
        ticker: str,
        snapshot_id: str,
        as_of_date: date,
        dedup_key: str,
        requested_by_user_id: UUID,
        trigger_event_id: UUID | None,
        include_pdf: bool,
        hitl_enabled: bool,
        execution_mode: ExecutionMode = "LLM_CERTIFIED",
        prompt_version: str = DEFAULT_PROMPT_VERSION,
        run_id: UUID | None = None,
        now: datetime | None = None,
    ) -> tuple[InvestigationRunRecord, bool]:
        ts = utc_now(now)
        rid = run_id or uuid4()
        ev_json = json.dumps([str(trigger_event_id)] if trigger_event_id else [])
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    f"""
                    INSERT INTO forensic_investigation_runs (
                        run_id, thread_id, dedup_key, ticker, snapshot_id, as_of_date,
                        trigger_type, trigger_event_id, trigger_event_ids_json,
                        requested_by_user_id, include_pdf, hitl_enabled, execution_mode,
                        status, max_attempts, prompt_version, created_at, updated_at
                    )
                    VALUES (
                        %(rid)s, %(tid)s, %(dk)s, %(ticker)s, %(snap)s, %(asof)s,
                        'ON_DEMAND', %(eid)s, %(eids)s::jsonb,
                        %(uid)s, %(pdf)s, %(hitl)s, %(mode)s,
                        'PENDING', %(max_att)s, %(pver)s, %(ts)s, %(ts)s
                    )
                    ON CONFLICT (dedup_key) WHERE {_ACTIVE_CONFLICT_PREDICATE} DO NOTHING
                    RETURNING {_RUN_SELECT_COLS}
                    """,
                    {
                        "rid": rid,
                        "tid": f"forensic:{rid}",
                        "dk": dedup_key,
                        "ticker": ticker.strip().upper(),
                        "snap": snapshot_id.strip(),
                        "asof": as_of_date,
                        "eid": trigger_event_id,
                        "eids": ev_json,
                        "uid": requested_by_user_id,
                        "pdf": include_pdf,
                        "hitl": hitl_enabled,
                        "mode": execution_mode,
                        "max_att": DEFAULT_MAX_ATTEMPTS,
                        "pver": prompt_version,
                        "ts": ts,
                    },
                )
                row = cur.fetchone()
                if row is not None:
                    conn.commit()
                    return row_to_run(row), True
                cur.execute(
                    f"""
                    SELECT {_RUN_SELECT_COLS}
                    FROM forensic_investigation_runs
                    WHERE dedup_key = %(dk)s AND {_ACTIVE_CONFLICT_PREDICATE}
                    LIMIT 1
                    """,
                    {"dk": dedup_key},
                )
                existing = cur.fetchone()
            conn.commit()
        if existing is None:
            raise RuntimeError("Failed to create or fetch ON_DEMAND investigation run.")
        return row_to_run(existing), False

    def create_on_demand_run_with_budget_hold(
        self,
        *,
        ticker: str,
        snapshot_id: str,
        as_of_date: date,
        dedup_key: str,
        requested_by_user_id: UUID,
        trigger_event_id: UUID | None,
        include_pdf: bool,
        hitl_enabled: bool,
        day_bucket_key: str,
        day_limit_usd: Decimal,
        month_bucket_key: str,
        month_limit_usd: Decimal,
        reserve_usd: Decimal,
        execution_mode: ExecutionMode = "LLM_CERTIFIED",
        prompt_version: str = DEFAULT_PROMPT_VERSION,
        run_id: UUID | None = None,
        now: datetime | None = None,
    ) -> tuple[InvestigationRunRecord | None, bool, BudgetReserveOutcome]:
        """Atomically insert PENDING ON_DEMAND run + HELD budget reservation in ONE transaction."""
        ts = utc_now(now)
        rid = run_id or uuid4()
        ev_json = json.dumps([str(trigger_event_id)] if trigger_event_id else [])
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    f"""
                    INSERT INTO forensic_investigation_runs (
                        run_id, thread_id, dedup_key, ticker, snapshot_id, as_of_date,
                        trigger_type, trigger_event_id, trigger_event_ids_json,
                        requested_by_user_id, include_pdf, hitl_enabled, execution_mode,
                        status, max_attempts, prompt_version, created_at, updated_at
                    )
                    VALUES (
                        %(rid)s, %(tid)s, %(dk)s, %(ticker)s, %(snap)s, %(asof)s,
                        'ON_DEMAND', %(eid)s, %(eids)s::jsonb,
                        %(uid)s, %(pdf)s, %(hitl)s, %(mode)s,
                        'PENDING', %(max_att)s, %(pver)s, %(ts)s, %(ts)s
                    )
                    ON CONFLICT (dedup_key) WHERE {_ACTIVE_CONFLICT_PREDICATE} DO NOTHING
                    RETURNING {_RUN_SELECT_COLS}
                    """,
                    {
                        "rid": rid,
                        "tid": f"forensic:{rid}",
                        "dk": dedup_key,
                        "ticker": ticker.strip().upper(),
                        "snap": snapshot_id.strip(),
                        "asof": as_of_date,
                        "eid": trigger_event_id,
                        "eids": ev_json,
                        "uid": requested_by_user_id,
                        "pdf": include_pdf,
                        "hitl": hitl_enabled,
                        "mode": execution_mode,
                        "max_att": DEFAULT_MAX_ATTEMPTS,
                        "pver": prompt_version,
                        "ts": ts,
                    },
                )
                row = cur.fetchone()
                if row is None:
                    cur.execute(
                        f"""
                        SELECT {_RUN_SELECT_COLS}
                        FROM forensic_investigation_runs
                        WHERE dedup_key = %(dk)s AND {_ACTIVE_CONFLICT_PREDICATE}
                        LIMIT 1
                        """,
                        {"dk": dedup_key},
                    )
                    existing = cur.fetchone()
                    conn.rollback()
                    if existing is None:
                        raise RuntimeError(
                            "Failed to create or fetch ON_DEMAND investigation run."
                        )
                    return (
                        row_to_run(existing),
                        False,
                        BudgetReserveOutcome(reserved=True),
                    )
                inserted = row_to_run(row)
                outcome = reserve_budget_in_cursor(
                    cur,
                    run_id=inserted.run_id,
                    day_bucket_key=day_bucket_key,
                    day_limit_usd=day_limit_usd,
                    month_bucket_key=month_bucket_key,
                    month_limit_usd=month_limit_usd,
                    reserve_usd=reserve_usd,
                    ts=ts,
                )
                if not outcome.reserved:
                    conn.rollback()
                    return None, False, outcome
            conn.commit()
        return inserted, True, outcome

    def upsert_alert_run(
        self,
        *,
        ticker: str,
        snapshot_id: str,
        as_of_date: date,
        dedup_key: str,
        trigger_event_id: UUID | None,
        trigger_event_ids: Sequence[UUID] = (),
        include_pdf: bool = True,
        prompt_version: str = DEFAULT_PROMPT_VERSION,
        now: datetime | None = None,
        conn: Any | None = None,
    ) -> tuple[InvestigationRunRecord, bool]:
        ts = utc_now(now)
        rid = uuid4()
        merged = list(
            dict.fromkeys(
                [
                    *([] if trigger_event_id is None else [trigger_event_id]),
                    *trigger_event_ids,
                ]
            )
        )
        eids_json = json.dumps([str(e) for e in merged])
        with self._conn(conn) as active:
            with active.cursor() as cur:
                cur.execute(
                    f"""
                    INSERT INTO forensic_investigation_runs (
                        run_id, thread_id, dedup_key, ticker, snapshot_id, as_of_date,
                        trigger_type, trigger_event_id, trigger_event_ids_json,
                        include_pdf, hitl_enabled, execution_mode, status,
                        max_attempts, prompt_version, created_at, updated_at
                    )
                    VALUES (
                        %(rid)s, %(tid)s, %(dk)s, %(ticker)s, %(snap)s, %(asof)s,
                        'ALERT_EVENT', %(eid)s, %(eids)s::jsonb,
                        %(pdf)s, FALSE, 'LLM_CERTIFIED', 'PENDING',
                        %(max_att)s, %(pver)s, %(ts)s, %(ts)s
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
                    RETURNING {_RUN_SELECT_COLS}, (xmax = 0) AS inserted
                    """,
                    {
                        "rid": rid,
                        "tid": f"forensic:{rid}",
                        "dk": dedup_key,
                        "ticker": ticker.strip().upper(),
                        "snap": snapshot_id.strip(),
                        "asof": as_of_date,
                        "eid": merged[0] if merged else None,
                        "eids": eids_json,
                        "pdf": include_pdf,
                        "max_att": DEFAULT_MAX_ATTEMPTS,
                        "pver": prompt_version,
                        "ts": ts,
                    },
                )
                row = cur.fetchone()
            if conn is None:
                active.commit()
        assert row is not None
        return row_to_run(row[:-1]), bool(row[-1])

    def list_runs(
        self,
        *,
        viewer_user_id: UUID | None,
        is_ops: bool,
        ticker: str | None = None,
        status: RunStatus | None = None,
        trigger_type: TriggerType | None = None,
        run_snapshot_id: str | None = None,
        trigger_event_id: UUID | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[InvestigationRunRecord], int]:
        clauses: list[str] = []
        params: dict[str, Any] = {"lim": limit, "off": offset}
        if not is_ops:
            if viewer_user_id is not None:
                clauses.append(
                    "(trigger_type = 'ALERT_EVENT' OR requested_by_user_id = %(uid)s)"
                )
                params["uid"] = viewer_user_id
            else:
                clauses.append("trigger_type = 'ALERT_EVENT'")
        if ticker:
            clauses.append("ticker = %(ticker)s")
            params["ticker"] = ticker.strip().upper()
        if status:
            clauses.append("status = %(status)s")
            params["status"] = status
        if trigger_type:
            clauses.append("trigger_type = %(ttype)s")
            params["ttype"] = trigger_type
        if run_snapshot_id:
            clauses.append("snapshot_id = %(snap)s")
            params["snap"] = run_snapshot_id.strip()
        if trigger_event_id is not None:
            clauses.append(
                "(trigger_event_id = %(teid)s OR trigger_event_ids_json @> %(teid_arr)s::jsonb)"
            )
            params["teid"] = trigger_event_id
            params["teid_arr"] = json.dumps([str(trigger_event_id)])
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                f"SELECT COUNT(*) FROM forensic_investigation_runs {where_sql}", params
            )
            cnt_row = cur.fetchone()
            total = int(cnt_row[0]) if cnt_row else 0
            cur.execute(
                f"""
                SELECT {_RUN_SELECT_COLS}
                FROM forensic_investigation_runs
                {where_sql}
                ORDER BY created_at DESC, run_id DESC
                LIMIT %(lim)s OFFSET %(off)s
                """,
                params,
            )
            rows = cur.fetchall()
        return [row_to_run(r) for r in rows], total

    def list_runs_for_pdpl_export(self, user_id: UUID) -> list[InvestigationRunRecord]:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT {_RUN_SELECT_COLS}
                FROM forensic_investigation_runs
                WHERE requested_by_user_id = %(uid)s
                ORDER BY created_at DESC
                """,
                {"uid": user_id},
            )
            return [row_to_run(r) for r in cur.fetchall()]

    def get_alert_event_ref(self, event_id: UUID) -> AlertEventRef | None:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                """
                SELECT event_id, ticker, snapshot_id, severity, event_type
                FROM market_alert_events
                WHERE event_id = %(eid)s
                """,
                {"eid": event_id},
            )
            r = cur.fetchone()
        if r is None:
            return None
        return AlertEventRef(
            UUID(str(r[0])), str(r[1]).upper(), str(r[2]), str(r[3]), str(r[4])
        )

    def count_user_runs_since(self, *, user_id: UUID, since: datetime) -> int:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                """
                SELECT COUNT(*) FROM forensic_investigation_runs
                WHERE trigger_type = 'ON_DEMAND'
                  AND requested_by_user_id = %(uid)s
                  AND created_at >= %(since)s
                """,
                {"uid": user_id, "since": since},
            )
            r = cur.fetchone()
        return int(r[0]) if r else 0

    def count_user_active_runs(self, *, user_id: UUID) -> int:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                """
                SELECT COUNT(*) FROM forensic_investigation_runs
                WHERE trigger_type = 'ON_DEMAND'
                  AND requested_by_user_id = %(uid)s
                  AND status IN ('PENDING', 'RUNNING', 'AWAITING_HUMAN', 'RESUME_PENDING')
                """,
                {"uid": user_id},
            )
            r = cur.fetchone()
        return int(r[0]) if r else 0

    def get_latest_user_ticker_run_time(
        self, *, user_id: UUID, ticker: str
    ) -> datetime | None:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                """
                SELECT MAX(created_at) FROM forensic_investigation_runs
                WHERE trigger_type = 'ON_DEMAND'
                  AND requested_by_user_id = %(uid)s
                  AND ticker = %(ticker)s
                """,
                {"uid": user_id, "ticker": ticker.strip().upper()},
            )
            r = cur.fetchone()
        return r[0] if r and r[0] is not None else None

    def get_earliest_user_run_since(
        self, *, user_id: UUID, since: datetime
    ) -> datetime | None:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                """
                SELECT MIN(created_at) FROM forensic_investigation_runs
                WHERE trigger_type = 'ON_DEMAND'
                  AND requested_by_user_id = %(uid)s
                  AND created_at >= %(since)s
                """,
                {"uid": user_id, "since": since},
            )
            r = cur.fetchone()
        return r[0] if r and r[0] is not None else None

    def submit_human_resume(
        self,
        *,
        run_id: UUID,
        action: HumanResumeAction,
        idempotency_key: str,
        resume_payload: dict[str, Any],
        now: datetime | None = None,
    ) -> ResumeSubmitOutcome:
        ts = utc_now(now)
        payload_str = json.dumps(resume_payload, ensure_ascii=False, default=str)
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    f"""
                    SELECT {_RUN_SELECT_COLS}
                    FROM forensic_investigation_runs
                    WHERE run_id = %(rid)s
                    FOR UPDATE
                    """,
                    {"rid": run_id},
                )
                row = cur.fetchone()
                if row is None:
                    conn.rollback()
                    return ResumeSubmitOutcome(outcome="NOT_FOUND")
                current = row_to_run(row)
                if current.resume_idempotency_key == idempotency_key:
                    conn.rollback()
                    matched = canonical_json(
                        current.resume_payload_json
                    ) == canonical_json(resume_payload)
                    return ResumeSubmitOutcome(
                        outcome=(
                            "IDEMPOTENT_REPLAY" if matched else "IDEMPOTENCY_CONFLICT"
                        ),
                        run=current,
                    )
                if current.status != "AWAITING_HUMAN":
                    conn.rollback()
                    return ResumeSubmitOutcome(
                        outcome="NOT_AWAITING_HUMAN", run=current
                    )
                if action == "CANCEL":
                    cur.execute(
                        f"""
                        UPDATE forensic_investigation_runs
                        SET status = 'CANCELLED',
                            lease_owner = NULL,
                            lease_expires_at = NULL,
                            resume_payload_json = %(payload)s::jsonb,
                            resume_idempotency_key = %(ikey)s,
                            updated_at = %(ts)s,
                            completed_at = %(ts)s
                        WHERE run_id = %(rid)s AND status = 'AWAITING_HUMAN'
                        RETURNING {_RUN_SELECT_COLS}
                        """,
                        {
                            "rid": run_id,
                            "payload": payload_str,
                            "ikey": idempotency_key,
                            "ts": ts,
                        },
                    )
                    upd = cur.fetchone()
                    settle_or_release_budget_in_cursor(
                        cur,
                        run_id=run_id,
                        incurred_usd=current.estimated_cost_usd,
                        ts=ts,
                    )
                    conn.commit()
                    return ResumeSubmitOutcome(
                        outcome="CANCELLED",
                        run=row_to_run(upd) if upd is not None else current,
                    )
                cur.execute(
                    f"""
                    UPDATE forensic_investigation_runs
                    SET status = 'RESUME_PENDING',
                        attempt_count = 0,
                        resume_payload_json = %(payload)s::jsonb,
                        resume_idempotency_key = %(ikey)s,
                        updated_at = %(ts)s
                    WHERE run_id = %(rid)s AND status = 'AWAITING_HUMAN'
                    RETURNING {_RUN_SELECT_COLS}
                    """,
                    {
                        "rid": run_id,
                        "payload": payload_str,
                        "ikey": idempotency_key,
                        "ts": ts,
                    },
                )
                upd = cur.fetchone()
            conn.commit()
        return ResumeSubmitOutcome(
            outcome="ACCEPTED", run=row_to_run(upd) if upd is not None else current
        )

    def claim_next_run(
        self, *, lease_owner: str, lease_seconds: int = 90, now: datetime | None = None
    ) -> InvestigationRunRecord | None:
        ts = utc_now(now)
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    f"""
                    WITH picked AS (
                        SELECT run_id AS picked_run_id
                        FROM forensic_investigation_runs
                        WHERE status IN ('PENDING', 'RESUME_PENDING')
                          AND (next_retry_at IS NULL OR next_retry_at <= %(ts)s)
                        ORDER BY created_at ASC, run_id ASC
                        FOR UPDATE SKIP LOCKED
                        LIMIT 1
                    )
                    UPDATE forensic_investigation_runs r
                    SET status = 'RUNNING',
                        lease_owner = %(owner)s,
                        lease_expires_at = %(exp)s,
                        attempt_count = r.attempt_count + 1,
                        next_retry_at = NULL,
                        updated_at = %(ts)s
                    FROM picked
                    WHERE r.run_id = picked.picked_run_id
                    RETURNING {_RUN_SELECT_COLS}
                    """,
                    {
                        "ts": ts,
                        "owner": lease_owner,
                        "exp": ts + timedelta(seconds=lease_seconds),
                    },
                )
                row = cur.fetchone()
            conn.commit()
        return row_to_run(row) if row is not None else None

    def renew_lease(
        self,
        *,
        run_id: UUID,
        lease_owner: str,
        lease_seconds: int = 90,
        now: datetime | None = None,
    ) -> bool:
        ts = utc_now(now)
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE forensic_investigation_runs
                    SET lease_expires_at = %(exp)s, updated_at = %(ts)s
                    WHERE run_id = %(rid)s AND lease_owner = %(owner)s AND status = 'RUNNING'
                    """,
                    {
                        "rid": run_id,
                        "owner": lease_owner,
                        "exp": ts + timedelta(seconds=lease_seconds),
                        "ts": ts,
                    },
                )
                ok = int(cur.rowcount or 0) > 0
            conn.commit()
        return ok

    def set_run_execution_mode(
        self,
        *,
        run_id: UUID,
        lease_owner: str,
        execution_mode: ExecutionMode,
        now: datetime | None = None,
    ) -> bool:
        ts = utc_now(now)
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE forensic_investigation_runs
                    SET execution_mode = %(mode)s, updated_at = %(ts)s
                    WHERE run_id = %(rid)s AND lease_owner = %(owner)s AND status = 'RUNNING'
                    """,
                    {
                        "rid": run_id,
                        "owner": lease_owner,
                        "mode": execution_mode,
                        "ts": ts,
                    },
                )
                ok = int(cur.rowcount or 0) > 0
            conn.commit()
        return ok

    def mark_awaiting_human(
        self,
        *,
        run_id: UUID,
        lease_owner: str,
        interrupt_payload_json: dict[str, Any],
        evidence_ledger_json: dict[str, Any],
        awaiting_human_expires_at: datetime,
        model_id: str | None = None,
        input_tokens: int = 0,
        output_tokens: int = 0,
        estimated_cost_usd: Decimal = ZERO_USD,
        now: datetime | None = None,
    ) -> bool:
        ts = utc_now(now)
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE forensic_investigation_runs
                    SET status = 'AWAITING_HUMAN',
                        lease_owner = NULL,
                        lease_expires_at = NULL,
                        awaiting_human_expires_at = %(exp)s,
                        interrupt_payload_json = %(ipay)s::jsonb,
                        evidence_ledger_json = %(ev)s::jsonb,
                        model_id = COALESCE(%(mid)s, model_id),
                        input_tokens = %(itok)s,
                        output_tokens = %(otok)s,
                        estimated_cost_usd = %(cost)s,
                        updated_at = %(ts)s
                    WHERE run_id = %(rid)s AND lease_owner = %(owner)s AND status = 'RUNNING'
                    """,
                    {
                        "rid": run_id,
                        "owner": lease_owner,
                        "exp": awaiting_human_expires_at,
                        "ipay": dumps_or_none(interrupt_payload_json),
                        "ev": dumps_or_none(evidence_ledger_json),
                        "mid": model_id,
                        "itok": input_tokens,
                        "otok": output_tokens,
                        "cost": estimated_cost_usd,
                        "ts": ts,
                    },
                )
                ok = int(cur.rowcount or 0) > 0
            conn.commit()
        return ok

    def complete_run(
        self,
        *,
        run_id: UUID,
        lease_owner: str,
        update: RunCompletionUpdate,
        now: datetime | None = None,
    ) -> bool:
        ts = utc_now(now)
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE forensic_investigation_runs
                    SET status = %(status)s,
                        execution_mode = COALESCE(%(mode)s, execution_mode),
                        lease_owner = NULL,
                        lease_expires_at = NULL,
                        dossier_json = %(dos)s::jsonb,
                        evidence_ledger_json = COALESCE(%(ev)s::jsonb, evidence_ledger_json),
                        verifier_status = %(vstat)s,
                        compliance_passed = %(cpass)s,
                        model_id = %(mid)s,
                        input_tokens = %(itok)s,
                        output_tokens = %(otok)s,
                        estimated_cost_usd = %(cost)s,
                        elapsed_ms = %(ems)s,
                        error_code = %(ecode)s,
                        updated_at = %(ts)s,
                        completed_at = %(ts)s
                    WHERE run_id = %(rid)s AND lease_owner = %(owner)s AND status = 'RUNNING'
                    """,
                    {
                        "rid": run_id,
                        "owner": lease_owner,
                        "status": update.status,
                        "mode": update.execution_mode,
                        "dos": dumps_or_none(update.dossier_json),
                        "ev": dumps_or_none(update.evidence_ledger_json),
                        "vstat": update.verifier_status,
                        "cpass": update.compliance_passed,
                        "mid": update.model_id,
                        "itok": update.input_tokens,
                        "otok": update.output_tokens,
                        "cost": update.estimated_cost_usd,
                        "ems": update.elapsed_ms,
                        "ecode": update.error_code,
                        "ts": ts,
                    },
                )
                ok = int(cur.rowcount or 0) > 0
            conn.commit()
        return ok

    def reap_expired_leases(
        self, *, now: datetime | None = None, retry_backoff_seconds: int = 30
    ) -> tuple[list[UUID], list[UUID]]:
        ts = utc_now(now)
        retry_at = ts + timedelta(seconds=retry_backoff_seconds)
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE forensic_investigation_runs
                    SET status = CASE
                            WHEN resume_payload_json IS NOT NULL THEN 'RESUME_PENDING'
                            ELSE 'PENDING'
                        END,
                        lease_owner = NULL,
                        lease_expires_at = NULL,
                        next_retry_at = %(retry_at)s,
                        updated_at = %(ts)s
                    WHERE status = 'RUNNING'
                      AND lease_expires_at IS NOT NULL
                      AND lease_expires_at < %(ts)s
                      AND attempt_count < max_attempts
                    RETURNING run_id
                    """,
                    {"ts": ts, "retry_at": retry_at},
                )
                requeued = [UUID(str(r[0])) for r in cur.fetchall()]
                cur.execute(
                    """
                    UPDATE forensic_investigation_runs
                    SET status = 'FAILED',
                        lease_owner = NULL,
                        lease_expires_at = NULL,
                        error_code = 'LEASE_EXHAUSTED',
                        updated_at = %(ts)s,
                        completed_at = %(ts)s
                    WHERE status = 'RUNNING'
                      AND lease_expires_at IS NOT NULL
                      AND lease_expires_at < %(ts)s
                      AND attempt_count >= max_attempts
                    RETURNING run_id, estimated_cost_usd
                    """,
                    {"ts": ts},
                )
                exhausted_rows = [
                    (UUID(str(r[0])), Decimal(str(r[1]))) for r in cur.fetchall()
                ]
                exhausted = [rid for rid, _ in exhausted_rows]
                for rid, incurred_usd in exhausted_rows:
                    settle_or_release_budget_in_cursor(
                        cur, run_id=rid, incurred_usd=incurred_usd, ts=ts
                    )
            conn.commit()
        return requeued, exhausted

    def expire_awaiting_human_runs(self, *, now: datetime | None = None) -> list[UUID]:
        ts = utc_now(now)
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE forensic_investigation_runs
                    SET status = 'ABSTAINED',
                        error_code = 'HITL_TIMEOUT',
                        updated_at = %(ts)s,
                        completed_at = %(ts)s
                    WHERE status = 'AWAITING_HUMAN'
                      AND awaiting_human_expires_at IS NOT NULL
                      AND awaiting_human_expires_at < %(ts)s
                    RETURNING run_id, estimated_cost_usd
                    """,
                    {"ts": ts},
                )
                expired_rows = [
                    (UUID(str(r[0])), Decimal(str(r[1]))) for r in cur.fetchall()
                ]
                expired = [rid for rid, _ in expired_rows]
                for rid, incurred_usd in expired_rows:
                    settle_or_release_budget_in_cursor(
                        cur, run_id=rid, incurred_usd=incurred_usd, ts=ts
                    )
            conn.commit()
        return expired

    def list_terminal_threads_for_gc(
        self, *, older_than: datetime, limit: int = 50
    ) -> list[str]:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                """
                SELECT thread_id
                FROM forensic_investigation_runs
                WHERE status IN ('COMPLETED', 'ABSTAINED', 'FAILED', 'CANCELLED')
                  AND completed_at IS NOT NULL
                  AND completed_at < %(older)s
                  AND lease_expires_at IS NULL
                ORDER BY completed_at ASC
                LIMIT %(lim)s
                """,
                {"older": older_than, "lim": limit},
            )
            return [str(r[0]) for r in cur.fetchall()]


__all__ = ["PostgresForensicAgentStore", "resolve_agent_app_pg_dsn"]
