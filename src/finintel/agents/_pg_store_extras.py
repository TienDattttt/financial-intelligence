"""PostgreSQL mixin for steps, PDF extracts, escalations, budget ledger & PDPL erasure.

Import isolation invariant (B-11):
- Strictly platform-only (zero ``langgraph``, ``langchain*``, ``psycopg_pool``, ``pymupdf``).
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal, cast
from uuid import UUID, uuid4

from finintel.agents._store_models import (
    ZERO_USD,
    BudgetLedgerRow,
    BudgetReservationRecord,
    BudgetReservationStatus,
    BudgetReserveOutcome,
    InvestigationRunRecord,
    InvestigationStepRecord,
    OpsEscalationRecord,
    PdfExtractRecord,
    RunStepInput,
    utc_now,
)
from finintel.agents.schemas import (
    EscalationCategory,
    EscalationPatchStatus,
    EscalationStatus,
    ExecutionMode,
    PdfExtractionMode,
    RunStatus,
    TriggerType,
    VerifierStatus,
)

ESC_SELECT_COLS = """
    escalation_id, run_id, ticker, snapshot_id, approved_by_user_id,
    approved_by_role, category, summary_vi, evidence_refs_json, status,
    resolution_note, resolved_by_user_id, created_at, updated_at
"""


def parse_uuid_list(raw: object) -> tuple[UUID, ...]:
    if not isinstance(raw, list):
        return ()
    parsed: list[UUID] = []
    for item in raw:
        try:
            parsed.append(UUID(str(item)))
        except ValueError:
            continue
    return tuple(parsed)


def as_dict_or_none(raw: object) -> dict[str, Any] | None:
    return dict(raw) if isinstance(raw, dict) else None


def dumps_or_none(payload: dict[str, Any] | None) -> str | None:
    return (
        json.dumps(payload, ensure_ascii=False, default=str)
        if payload is not None
        else None
    )


def row_to_run(r: tuple[Any, ...]) -> InvestigationRunRecord:
    return InvestigationRunRecord(
        run_id=UUID(str(r[0])),
        thread_id=str(r[1]),
        dedup_key=str(r[2]),
        ticker=str(r[3]),
        snapshot_id=str(r[4]),
        as_of_date=r[5],
        trigger_type=cast(TriggerType, str(r[6])),
        trigger_event_id=UUID(str(r[7])) if r[7] is not None else None,
        trigger_event_ids=parse_uuid_list(r[8]),
        requested_by_user_id=UUID(str(r[9])) if r[9] is not None else None,
        include_pdf=bool(r[10]),
        hitl_enabled=bool(r[11]),
        execution_mode=cast(ExecutionMode, str(r[12])),
        status=cast(RunStatus, str(r[13])),
        lease_owner=str(r[14]) if r[14] is not None else None,
        lease_expires_at=r[15],
        attempt_count=int(r[16]),
        max_attempts=int(r[17]),
        next_retry_at=r[18],
        awaiting_human_expires_at=r[19],
        interrupt_payload_json=as_dict_or_none(r[20]),
        resume_payload_json=as_dict_or_none(r[21]),
        resume_idempotency_key=str(r[22]) if r[22] is not None else None,
        dossier_json=as_dict_or_none(r[23]),
        evidence_ledger_json=as_dict_or_none(r[24]),
        verifier_status=cast(VerifierStatus, str(r[25])) if r[25] is not None else None,
        compliance_passed=bool(r[26]) if r[26] is not None else None,
        model_id=str(r[27]) if r[27] is not None else None,
        prompt_version=str(r[28]),
        input_tokens=int(r[29]),
        output_tokens=int(r[30]),
        estimated_cost_usd=Decimal(str(r[31])),
        elapsed_ms=int(r[32]) if r[32] is not None else None,
        error_code=str(r[33]) if r[33] is not None else None,
        created_at=r[34],
        updated_at=r[35],
        completed_at=r[36],
    )


def row_to_step(r: tuple[Any, ...]) -> InvestigationStepRecord:
    return InvestigationStepRecord(
        step_id=UUID(str(r[0])),
        run_id=UUID(str(r[1])),
        step_index=int(r[2]),
        node_name=str(r[3]),
        tool_name=str(r[4]) if r[4] is not None else None,
        tool_args_json=dict(r[5]) if isinstance(r[5], dict) else {},
        result_sha256=str(r[6]).strip(),
        result_summary_json=dict(r[7]) if isinstance(r[7], dict) else {},
        latency_ms=int(r[8]),
        created_at=r[9],
    )


def row_to_pdf(r: tuple[Any, ...]) -> PdfExtractRecord:
    return PdfExtractRecord(
        pdf_sha256=str(r[0]).strip(),
        doc_type=str(r[1]),
        extractor_version=str(r[2]),
        ticker=str(r[3]),
        period_end_date=r[4],
        source_url=str(r[5]),
        routed_pages=tuple(int(p) for p in (r[6] or ())),
        extraction_mode=cast(PdfExtractionMode, str(r[7])),
        pii_redactions_count=int(r[8]),
        extracted_json=dict(r[9]) if isinstance(r[9], dict) else {},
        created_at=r[10],
    )


def row_to_esc(r: tuple[Any, ...]) -> OpsEscalationRecord:
    refs = tuple(str(x) for x in r[8]) if isinstance(r[8], list) else ()
    return OpsEscalationRecord(
        escalation_id=UUID(str(r[0])),
        run_id=UUID(str(r[1])),
        ticker=str(r[2]),
        snapshot_id=str(r[3]),
        approved_by_user_id=UUID(str(r[4])) if r[4] is not None else None,
        approved_by_role=str(r[5]),
        category=cast(EscalationCategory, str(r[6])),
        summary_vi=str(r[7]),
        evidence_refs=refs,
        status=cast(EscalationStatus, str(r[9])),
        resolution_note=str(r[10]) if r[10] is not None else None,
        resolved_by_user_id=UUID(str(r[11])) if r[11] is not None else None,
        created_at=r[12],
        updated_at=r[13],
    )


def row_to_res(r: tuple[Any, ...]) -> BudgetReservationRecord:
    return BudgetReservationRecord(
        reservation_id=UUID(str(r[0])),
        run_id=UUID(str(r[1])),
        day_bucket_key=str(r[2]),
        month_bucket_key=str(r[3]),
        reserved_usd=Decimal(str(r[4])),
        actual_usd=Decimal(str(r[5])) if r[5] is not None else None,
        status=cast(BudgetReservationStatus, str(r[6])),
        created_at=r[7],
        settled_at=r[8],
    )


def settle_budget_in_cursor(
    cur: Any,
    *,
    run_id: UUID,
    status: Literal["SETTLED", "RELEASED"],
    actual_usd: Decimal,
    ts: datetime,
) -> BudgetReservationRecord | None:
    """Atomically reconcile or release a held budget reservation inside ``cur``."""
    safe_actual = max(ZERO_USD, actual_usd)
    cur.execute(
        """
        SELECT reservation_id, run_id, day_bucket_key, month_bucket_key,
               reserved_usd, actual_usd, status, created_at, settled_at
        FROM forensic_budget_reservations
        WHERE run_id = %(rid)s
        FOR UPDATE
        """,
        {"rid": run_id},
    )
    r = cur.fetchone()
    if r is None:
        return None
    current = row_to_res(r)
    if current.status != "HELD":
        return current
    keys = sorted([current.day_bucket_key, current.month_bucket_key])
    cur.execute(
        """
        SELECT bucket_key FROM forensic_budget_ledger
        WHERE bucket_key = ANY(%(keys)s)
        ORDER BY bucket_key ASC
        FOR UPDATE
        """,
        {"keys": keys},
    )
    for bkey in keys:
        cur.execute(
            """
            UPDATE forensic_budget_ledger
            SET reserved_usd = GREATEST(0, reserved_usd - %(held)s),
                spent_usd = spent_usd + %(actual)s,
                updated_at = %(ts)s
            WHERE bucket_key = %(bk)s
            """,
            {
                "bk": bkey,
                "held": current.reserved_usd,
                "actual": safe_actual,
                "ts": ts,
            },
        )
    cur.execute(
        """
        UPDATE forensic_budget_reservations
        SET status = %(status)s, actual_usd = %(actual)s, settled_at = %(ts)s
        WHERE reservation_id = %(id)s
        RETURNING reservation_id, run_id, day_bucket_key, month_bucket_key,
                  reserved_usd, actual_usd, status, created_at, settled_at
        """,
        {
            "id": current.reservation_id,
            "status": status,
            "actual": safe_actual,
            "ts": ts,
        },
    )
    upd = cur.fetchone()
    return row_to_res(upd) if upd is not None else current


def settle_or_release_budget_in_cursor(
    cur: Any, *, run_id: UUID, incurred_usd: Decimal, ts: datetime
) -> BudgetReservationRecord | None:
    """Charge incurred LLM spend if > 0; release unused hold only when spend == 0 (B-05)."""
    if incurred_usd > ZERO_USD:
        return settle_budget_in_cursor(
            cur, run_id=run_id, status="SETTLED", actual_usd=incurred_usd, ts=ts
        )
    return settle_budget_in_cursor(
        cur, run_id=run_id, status="RELEASED", actual_usd=ZERO_USD, ts=ts
    )


def reserve_budget_in_cursor(
    cur: Any,
    *,
    run_id: UUID,
    day_bucket_key: str,
    day_limit_usd: Decimal,
    month_bucket_key: str,
    month_limit_usd: Decimal,
    reserve_usd: Decimal,
    ts: datetime,
) -> BudgetReserveOutcome:
    """Atomically lock sorted budget buckets and insert a HELD reservation inside ``cur``."""
    buckets = sorted(
        ((day_bucket_key, day_limit_usd), (month_bucket_key, month_limit_usd)),
        key=lambda x: x[0],
    )
    cur.execute(
        """
        SELECT reservation_id, run_id, day_bucket_key, month_bucket_key,
               reserved_usd, actual_usd, status, created_at, settled_at
        FROM forensic_budget_reservations
        WHERE run_id = %(rid)s
        FOR UPDATE
        """,
        {"rid": run_id},
    )
    existing_r = cur.fetchone()
    if existing_r is not None:
        existing = row_to_res(existing_r)
        if existing.status in ("HELD", "SETTLED"):
            return BudgetReserveOutcome(reserved=True, reservation=existing)
    for bkey, blimit in buckets:
        cur.execute(
            """
            INSERT INTO forensic_budget_ledger (
                bucket_key, limit_usd, reserved_usd, spent_usd, updated_at
            )
            VALUES (%(bk)s, %(lim)s, 0, 0, %(ts)s)
            ON CONFLICT (bucket_key) DO NOTHING
            """,
            {"bk": bkey, "lim": blimit, "ts": ts},
        )
    cur.execute(
        """
        SELECT bucket_key, reserved_usd, spent_usd
        FROM forensic_budget_ledger
        WHERE bucket_key = ANY(%(keys)s)
        ORDER BY bucket_key ASC
        FOR UPDATE
        """,
        {"keys": [b for b, _ in buckets]},
    )
    rows_map = {
        str(r[0]): (Decimal(str(r[1])), Decimal(str(r[2]))) for r in cur.fetchall()
    }
    d_res, d_spent = rows_map[day_bucket_key]
    m_res, m_spent = rows_map[month_bucket_key]
    if d_spent + d_res + reserve_usd > day_limit_usd:
        return BudgetReserveOutcome(reserved=False, exhausted_scope="DAILY")
    if m_spent + m_res + reserve_usd > month_limit_usd:
        return BudgetReserveOutcome(reserved=False, exhausted_scope="MONTHLY")
    for bkey, blimit in buckets:
        cur.execute(
            """
            UPDATE forensic_budget_ledger
            SET limit_usd = %(lim)s,
                reserved_usd = reserved_usd + %(hold)s,
                updated_at = %(ts)s
            WHERE bucket_key = %(bk)s
            """,
            {"bk": bkey, "lim": blimit, "hold": reserve_usd, "ts": ts},
        )
    cur.execute(
        """
        INSERT INTO forensic_budget_reservations (
            reservation_id, run_id, day_bucket_key, month_bucket_key,
            reserved_usd, actual_usd, status, created_at, settled_at
        )
        VALUES (
            %(id)s, %(rid)s, %(dk)s, %(mk)s,
            %(hold)s, NULL, 'HELD', %(ts)s, NULL
        )
        ON CONFLICT (run_id) DO UPDATE
        SET day_bucket_key = EXCLUDED.day_bucket_key,
            month_bucket_key = EXCLUDED.month_bucket_key,
            reserved_usd = EXCLUDED.reserved_usd,
            actual_usd = NULL,
            status = 'HELD',
            created_at = EXCLUDED.created_at,
            settled_at = NULL
        WHERE forensic_budget_reservations.status = 'RELEASED'
        RETURNING reservation_id, run_id, day_bucket_key, month_bucket_key,
                  reserved_usd, actual_usd, status, created_at, settled_at
        """,
        {
            "id": uuid4(),
            "rid": run_id,
            "dk": day_bucket_key,
            "mk": month_bucket_key,
            "hold": reserve_usd,
            "ts": ts,
        },
    )
    inserted = cur.fetchone()
    assert inserted is not None
    return BudgetReserveOutcome(reserved=True, reservation=row_to_res(inserted))


def scrub_forensic_agent_rows_before_user_delete(
    cur: Any, *, user_id: UUID, erased_at: datetime
) -> list[str]:
    """Atomically scrub user ON_DEMAND runs & checkpoints BEFORE ``DELETE FROM users`` (B-04).

    Guarded by ``to_regclass(...) IS NOT NULL`` so it succeeds cleanly on pre-V4 DBs
    and never imports ``langgraph`` inside ``finintel-api``.
    """
    ts = utc_now(erased_at)
    cur.execute("SELECT to_regclass('public.forensic_investigation_runs')")
    runs_reg = cur.fetchone()
    if runs_reg is None or runs_reg[0] is None:
        return []
    cur.execute(
        """
        SELECT run_id, thread_id, estimated_cost_usd
        FROM forensic_investigation_runs
        WHERE requested_by_user_id = %(uid)s AND trigger_type = 'ON_DEMAND'
        FOR UPDATE
        """,
        {"uid": user_id},
    )
    rows = cur.fetchall()
    run_costs = [(UUID(str(r[0])), Decimal(str(r[2]))) for r in rows]
    run_ids = [rid for rid, _ in run_costs]
    thread_ids = [str(r[1]) for r in rows]
    if run_ids:
        cur.execute(
            """
            UPDATE forensic_investigation_runs
            SET requested_by_user_id = NULL,
                status = CASE
                    WHEN status IN ('PENDING', 'RUNNING', 'AWAITING_HUMAN', 'RESUME_PENDING')
                    THEN 'CANCELLED'
                    ELSE status
                END,
                lease_owner = NULL,
                lease_expires_at = NULL,
                interrupt_payload_json = NULL,
                resume_payload_json = NULL,
                resume_idempotency_key = NULL,
                dossier_json = CASE
                    WHEN dossier_json ? 'human_stress_result'
                     AND (dossier_json->'human_stress_result') ? 'scenario_name'
                    THEN jsonb_set(
                        dossier_json,
                        '{human_stress_result,scenario_name}',
                        '"[ERASED]"'::jsonb,
                        false
                    )
                    ELSE dossier_json
                END,
                dedup_key = 'erased:' || run_id::text,
                updated_at = %(ts)s,
                completed_at = CASE
                    WHEN status IN ('PENDING', 'RUNNING', 'AWAITING_HUMAN', 'RESUME_PENDING')
                    THEN COALESCE(completed_at, %(ts)s)
                    ELSE completed_at
                END
            WHERE run_id = ANY(%(rids)s)
            """,
            {"rids": run_ids, "ts": ts},
        )
        cur.execute("SELECT to_regclass('public.forensic_budget_reservations')")
        res_reg = cur.fetchone()
        if res_reg is not None and res_reg[0] is not None:
            for rid, incurred_usd in run_costs:
                settle_or_release_budget_in_cursor(
                    cur, run_id=rid, incurred_usd=incurred_usd, ts=ts
                )
    cur.execute(
        """
        UPDATE forensic_investigation_runs
        SET resume_payload_json = NULL,
            resume_idempotency_key = NULL,
            dossier_json = CASE
                WHEN dossier_json ? 'human_stress_result'
                 AND (dossier_json->'human_stress_result') ? 'scenario_name'
                THEN jsonb_set(
                    dossier_json,
                    '{human_stress_result,scenario_name}',
                    '"[ERASED]"'::jsonb,
                    false
                )
                ELSE dossier_json
            END,
            updated_at = %(ts)s
        WHERE resume_payload_json->>'resumed_by_user_id' = %(uid_str)s
        RETURNING thread_id
        """,
        {"uid_str": str(user_id), "ts": ts},
    )
    resumed_threads = [str(r[0]) for r in cur.fetchall() if r and r[0]]
    for tid in resumed_threads:
        if tid not in thread_ids:
            thread_ids.append(tid)
    if thread_ids:
        for tbl in ("checkpoint_writes", "checkpoint_blobs", "checkpoints"):
            cur.execute(
                "SELECT to_regclass(%(fq)s)",
                {"fq": f"langgraph_checkpoints.{tbl}"},
            )
            reg = cur.fetchone()
            if reg is not None and reg[0] is not None:
                cur.execute(
                    f"DELETE FROM langgraph_checkpoints.{tbl} WHERE thread_id = ANY(%(tids)s)",
                    {"tids": thread_ids},
                )
    _purge_valkey_user_keys_best_effort(user_id)
    return thread_ids


def _purge_valkey_user_keys_best_effort(user_id: UUID) -> None:
    """Best-effort cleanup of short-TTL user-keyed Valkey entries on PDPL erasure."""
    client: Any = None
    try:
        from finintel.auth.passwords import sha256_hex
        from finintel.serving.cache import resolve_valkey_url

        vurl = resolve_valkey_url()
        if not vurl:
            return
        import redis

        client = redis.Redis.from_url(
            vurl,
            decode_responses=True,
            socket_connect_timeout=0.25,
            socket_timeout=0.25,
            retry_on_timeout=False,
        )
        uid_str = str(user_id)
        uid_hash = sha256_hex(uid_str)
        keys = [
            f"finintel:auth:export:{uid_hash}",
            f"finintel:auth:export:{uid_str}",
        ]
        for pat in (f"finintel:quota:*:{uid_str}", f"finintel:quota:*:{uid_str}:*"):
            keys.extend(str(k) for k in client.scan_iter(match=pat, count=100))
        if keys:
            client.delete(*keys)
    except Exception:
        pass
    finally:
        if client is not None:
            try:
                client.close()
            except Exception:
                pass


class PostgresForensicAgentExtrasMixin:
    """Mixin implementing steps, PDF extracts, escalations, budget ledger & PDPL erasure."""

    def _connect(self) -> Any:
        raise NotImplementedError

    def append_step(
        self,
        step: RunStepInput,
        *,
        lease_owner: str | None = None,
        now: datetime | None = None,
    ) -> InvestigationStepRecord | None:
        ts = utc_now(now)
        params = {
            "sid": uuid4(),
            "rid": step.run_id,
            "idx": step.step_index,
            "node": step.node_name,
            "tool": step.tool_name,
            "args": json.dumps(
                step.tool_args_json or {}, ensure_ascii=False, default=str
            ),
            "sha": step.result_sha256,
            "sum": json.dumps(
                step.result_summary_json or {}, ensure_ascii=False, default=str
            ),
            "lat": step.latency_ms,
            "ts": ts,
            "owner": lease_owner,
        }
        with self._connect() as conn, conn.cursor() as cur:
            if lease_owner is not None:
                cur.execute(
                    """
                    INSERT INTO forensic_investigation_steps (
                        step_id, run_id, step_index, node_name, tool_name,
                        tool_args_json, result_sha256, result_summary_json,
                        latency_ms, created_at
                    )
                    SELECT %(sid)s, r.run_id, %(idx)s, %(node)s, %(tool)s,
                           %(args)s::jsonb, %(sha)s, %(sum)s::jsonb, %(lat)s, %(ts)s
                    FROM forensic_investigation_runs r
                    WHERE r.run_id = %(rid)s AND r.status = 'RUNNING' AND r.lease_owner = %(owner)s
                    RETURNING step_id, run_id, step_index, node_name, tool_name,
                              tool_args_json, result_sha256, result_summary_json,
                              latency_ms, created_at
                    """,
                    params,
                )
            else:
                cur.execute(
                    """
                    INSERT INTO forensic_investigation_steps (
                        step_id, run_id, step_index, node_name, tool_name,
                        tool_args_json, result_sha256, result_summary_json,
                        latency_ms, created_at
                    )
                    VALUES (
                        %(sid)s, %(rid)s, %(idx)s, %(node)s, %(tool)s,
                        %(args)s::jsonb, %(sha)s, %(sum)s::jsonb, %(lat)s, %(ts)s
                    )
                    RETURNING step_id, run_id, step_index, node_name, tool_name,
                              tool_args_json, result_sha256, result_summary_json,
                              latency_ms, created_at
                    """,
                    params,
                )
            row = cur.fetchone()
            conn.commit()
        return row_to_step(row) if row is not None else None

    def list_steps(self, run_id: UUID) -> list[InvestigationStepRecord]:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                """
                SELECT step_id, run_id, step_index, node_name, tool_name,
                       tool_args_json, result_sha256, result_summary_json,
                       latency_ms, created_at
                FROM forensic_investigation_steps
                WHERE run_id = %(rid)s
                ORDER BY step_index ASC, created_at ASC
                """,
                {"rid": run_id},
            )
            return [row_to_step(r) for r in cur.fetchall()]

    def get_pdf_extract(
        self, *, pdf_sha256: str, doc_type: str, extractor_version: str
    ) -> PdfExtractRecord | None:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                """
                SELECT pdf_sha256, doc_type, extractor_version, ticker,
                       period_end_date, source_url, routed_pages, extraction_mode,
                       pii_redactions_count, extracted_json, created_at
                FROM forensic_pdf_extracts
                WHERE pdf_sha256 = %(sha)s
                  AND doc_type = %(dtype)s
                  AND extractor_version = %(ever)s
                """,
                {"sha": pdf_sha256, "dtype": doc_type, "ever": extractor_version},
            )
            r = cur.fetchone()
        return row_to_pdf(r) if r is not None else None

    def put_pdf_extract(self, record: PdfExtractRecord) -> PdfExtractRecord:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO forensic_pdf_extracts (
                        pdf_sha256, doc_type, extractor_version, ticker,
                        period_end_date, source_url, routed_pages, extraction_mode,
                        pii_redactions_count, extracted_json, created_at
                    )
                    VALUES (
                        %(sha)s, %(dtype)s, %(ever)s, %(ticker)s,
                        %(pend)s, %(url)s, %(pages)s, %(mode)s,
                        %(pii)s, %(ext)s::jsonb, %(ts)s
                    )
                    ON CONFLICT (pdf_sha256, doc_type, extractor_version)
                    DO UPDATE SET
                        routed_pages = EXCLUDED.routed_pages,
                        extraction_mode = EXCLUDED.extraction_mode,
                        pii_redactions_count = EXCLUDED.pii_redactions_count,
                        extracted_json = EXCLUDED.extracted_json
                    RETURNING pdf_sha256, doc_type, extractor_version, ticker,
                              period_end_date, source_url, routed_pages, extraction_mode,
                              pii_redactions_count, extracted_json, created_at
                    """,
                    {
                        "sha": record.pdf_sha256,
                        "dtype": record.doc_type,
                        "ever": record.extractor_version,
                        "ticker": record.ticker.strip().upper(),
                        "pend": record.period_end_date,
                        "url": record.source_url,
                        "pages": list(record.routed_pages),
                        "mode": record.extraction_mode,
                        "pii": record.pii_redactions_count,
                        "ext": json.dumps(
                            record.extracted_json, ensure_ascii=False, default=str
                        ),
                        "ts": record.created_at,
                    },
                )
                r = cur.fetchone()
            conn.commit()
        assert r is not None
        return row_to_pdf(r)

    def check_active_ops_user(self, user_id: UUID) -> bool:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT public.check_active_ops_user(%(uid)s)", {"uid": user_id}
            )
            r = cur.fetchone()
        return bool(r and r[0])

    def upsert_ops_escalation(
        self,
        *,
        run_id: UUID,
        ticker: str,
        snapshot_id: str,
        approved_by_user_id: UUID | None,
        approved_by_role: str,
        category: EscalationCategory,
        summary_vi: str,
        evidence_refs: Sequence[str],
        now: datetime | None = None,
    ) -> tuple[OpsEscalationRecord, bool]:
        ts = utc_now(now)
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    f"""
                    INSERT INTO forensic_ops_escalations (
                        escalation_id, run_id, ticker, snapshot_id,
                        approved_by_user_id, approved_by_role, category,
                        summary_vi, evidence_refs_json, status, created_at, updated_at
                    )
                    VALUES (
                        %(eid)s, %(rid)s, %(ticker)s, %(snap)s,
                        %(auid)s, %(arole)s, %(cat)s,
                        %(sum)s, %(refs)s::jsonb, 'OPEN', %(ts)s, %(ts)s
                    )
                    ON CONFLICT (run_id, category) DO NOTHING
                    RETURNING {ESC_SELECT_COLS}
                    """,
                    {
                        "eid": uuid4(),
                        "rid": run_id,
                        "ticker": ticker.strip().upper(),
                        "snap": snapshot_id.strip(),
                        "auid": approved_by_user_id,
                        "arole": approved_by_role,
                        "cat": category,
                        "sum": summary_vi,
                        "refs": json.dumps(list(evidence_refs), ensure_ascii=False),
                        "ts": ts,
                    },
                )
                row = cur.fetchone()
                if row is not None:
                    conn.commit()
                    return row_to_esc(row), True
                cur.execute(
                    f"""
                    SELECT {ESC_SELECT_COLS}
                    FROM forensic_ops_escalations
                    WHERE run_id = %(rid)s AND category = %(cat)s
                    """,
                    {"rid": run_id, "cat": category},
                )
                existing = cur.fetchone()
            conn.commit()
        assert existing is not None
        return row_to_esc(existing), False

    def list_escalations(
        self,
        *,
        status: EscalationStatus | None = None,
        ticker: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[OpsEscalationRecord], int]:
        clauses: list[str] = []
        params: dict[str, Any] = {"lim": limit, "off": offset}
        if status:
            clauses.append("status = %(status)s")
            params["status"] = status
        if ticker:
            clauses.append("ticker = %(ticker)s")
            params["ticker"] = ticker.strip().upper()
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                f"SELECT COUNT(*) FROM forensic_ops_escalations {where_sql}", params
            )
            cnt = cur.fetchone()
            total = int(cnt[0]) if cnt else 0
            cur.execute(
                f"""
                SELECT {ESC_SELECT_COLS}
                FROM forensic_ops_escalations
                {where_sql}
                ORDER BY created_at DESC, escalation_id DESC
                LIMIT %(lim)s OFFSET %(off)s
                """,
                params,
            )
            rows = cur.fetchall()
        return [row_to_esc(r) for r in rows], total

    def get_escalation(self, escalation_id: UUID) -> OpsEscalationRecord | None:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                f"SELECT {ESC_SELECT_COLS} FROM forensic_ops_escalations WHERE escalation_id = %(eid)s",
                {"eid": escalation_id},
            )
            r = cur.fetchone()
        return row_to_esc(r) if r is not None else None

    def patch_escalation(
        self,
        *,
        escalation_id: UUID,
        status: EscalationPatchStatus,
        resolution_note: str | None,
        resolved_by_user_id: UUID,
        now: datetime | None = None,
    ) -> OpsEscalationRecord | None:
        ts = utc_now(now)
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    f"""
                    UPDATE forensic_ops_escalations
                    SET status = %(status)s,
                        resolution_note = COALESCE(%(note)s, resolution_note),
                        resolved_by_user_id = %(ruid)s,
                        updated_at = %(ts)s
                    WHERE escalation_id = %(eid)s
                    RETURNING {ESC_SELECT_COLS}
                    """,
                    {
                        "eid": escalation_id,
                        "status": status,
                        "note": resolution_note,
                        "ruid": resolved_by_user_id,
                        "ts": ts,
                    },
                )
                r = cur.fetchone()
            conn.commit()
        return row_to_esc(r) if r is not None else None

    def list_escalations_for_pdpl_export(
        self, user_id: UUID
    ) -> list[OpsEscalationRecord]:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT {ESC_SELECT_COLS}
                FROM forensic_ops_escalations
                WHERE approved_by_user_id = %(uid)s OR resolved_by_user_id = %(uid)s
                ORDER BY created_at DESC
                """,
                {"uid": user_id},
            )
            return [row_to_esc(r) for r in cur.fetchall()]

    def try_reserve_budget(
        self,
        *,
        run_id: UUID,
        day_bucket_key: str,
        day_limit_usd: Decimal,
        month_bucket_key: str,
        month_limit_usd: Decimal,
        reserve_usd: Decimal,
        now: datetime | None = None,
    ) -> BudgetReserveOutcome:
        ts = utc_now(now)
        with self._connect() as conn:
            with conn.cursor() as cur:
                outcome = reserve_budget_in_cursor(
                    cur,
                    run_id=run_id,
                    day_bucket_key=day_bucket_key,
                    day_limit_usd=day_limit_usd,
                    month_bucket_key=month_bucket_key,
                    month_limit_usd=month_limit_usd,
                    reserve_usd=reserve_usd,
                    ts=ts,
                )
            if outcome.reserved:
                conn.commit()
            else:
                conn.rollback()
        return outcome

    def reconcile_budget_reservation(
        self, *, run_id: UUID, actual_usd: Decimal, now: datetime | None = None
    ) -> BudgetReservationRecord | None:
        with self._connect() as conn:
            with conn.cursor() as cur:
                res = settle_budget_in_cursor(
                    cur,
                    run_id=run_id,
                    status="SETTLED",
                    actual_usd=actual_usd,
                    ts=utc_now(now),
                )
            conn.commit()
        return res

    def release_budget_reservation(
        self, *, run_id: UUID, now: datetime | None = None
    ) -> BudgetReservationRecord | None:
        with self._connect() as conn:
            with conn.cursor() as cur:
                res = settle_budget_in_cursor(
                    cur,
                    run_id=run_id,
                    status="RELEASED",
                    actual_usd=ZERO_USD,
                    ts=utc_now(now),
                )
            conn.commit()
        return res

    def get_budget_reservation(self, run_id: UUID) -> BudgetReservationRecord | None:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                """
                SELECT reservation_id, run_id, day_bucket_key, month_bucket_key,
                       reserved_usd, actual_usd, status, created_at, settled_at
                FROM forensic_budget_reservations
                WHERE run_id = %(rid)s
                """,
                {"rid": run_id},
            )
            r = cur.fetchone()
        return row_to_res(r) if r is not None else None

    def get_budget_ledger_row(self, bucket_key: str) -> BudgetLedgerRow | None:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                """
                SELECT bucket_key, limit_usd, reserved_usd, spent_usd, updated_at
                FROM forensic_budget_ledger
                WHERE bucket_key = %(bk)s
                """,
                {"bk": bucket_key},
            )
            r = cur.fetchone()
        if r is None:
            return None
        return BudgetLedgerRow(
            bucket_key=str(r[0]),
            limit_usd=Decimal(str(r[1])),
            reserved_usd=Decimal(str(r[2])),
            spent_usd=Decimal(str(r[3])),
            updated_at=r[4],
        )

    def erase_for_user(
        self, user_id: UUID, *, erased_at: datetime | None = None
    ) -> list[str]:
        with self._connect() as conn:
            with conn.cursor() as cur:
                thread_ids = scrub_forensic_agent_rows_before_user_delete(
                    cur, user_id=user_id, erased_at=utc_now(erased_at)
                )
            conn.commit()
        return thread_ids
