"""Thread-safe in-memory store and public persistence facade for V4 forensic agent.

Import isolation invariant (B-11):
- Strictly platform-only (zero ``langgraph``, ``langchain*``, ``psycopg_pool``, ``pymupdf``).
"""

from __future__ import annotations

import threading
from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID, uuid4

from finintel.agents._store_models import (
    DEFAULT_MAX_ATTEMPTS as DEFAULT_MAX_ATTEMPTS,
    DEFAULT_PROMPT_VERSION as DEFAULT_PROMPT_VERSION,
    ZERO_USD as ZERO_USD,
    AlertEventRef as AlertEventRef,
    BudgetExhaustedScope as BudgetExhaustedScope,
    BudgetLedgerRow as BudgetLedgerRow,
    BudgetReservationRecord as BudgetReservationRecord,
    BudgetReservationStatus as BudgetReservationStatus,
    BudgetReserveOutcome as BudgetReserveOutcome,
    ForensicAgentStoreProtocol as ForensicAgentStoreProtocol,
    InvestigationRunRecord as InvestigationRunRecord,
    InvestigationStepRecord as InvestigationStepRecord,
    OpsEscalationRecord as OpsEscalationRecord,
    PdfExtractRecord as PdfExtractRecord,
    ResumeSubmitOutcome as ResumeSubmitOutcome,
    ResumeSubmitStatus as ResumeSubmitStatus,
    RunCompletionUpdate as RunCompletionUpdate,
    RunStepInput as RunStepInput,
    canonical_json as canonical_json,
    compute_alert_dedup_key as compute_alert_dedup_key,
    compute_on_demand_dedup_key as compute_on_demand_dedup_key,
    utc_now as utc_now,
)
from finintel.agents.schemas import (
    ACTIVE_DEDUP_RUN_STATUSES,
    NON_TERMINAL_RUN_STATUSES,
    TERMINAL_RUN_STATUSES,
    EscalationCategory,
    EscalationPatchStatus,
    EscalationStatus,
    ExecutionMode,
    HumanResumeAction,
    RunStatus,
    TriggerType,
)
from finintel.auth._store import InMemoryAppStore
from finintel.auth.dependencies import UserRole


class InMemoryForensicAgentStore:
    """Thread-safe in-memory implementation of ``ForensicAgentStoreProtocol``."""

    def __init__(
        self,
        *,
        app_store: InMemoryAppStore | None = None,
        ops_user_ids: Sequence[UUID] = (),
    ) -> None:
        self._lock = threading.RLock()
        self._app_store = app_store
        self._ops_user_ids: set[UUID] = set(ops_user_ids)
        self._runs: dict[UUID, InvestigationRunRecord] = {}
        self._steps: dict[UUID, list[InvestigationStepRecord]] = {}
        self._pdf_extracts: dict[tuple[str, str, str], PdfExtractRecord] = {}
        self._escalations: dict[UUID, OpsEscalationRecord] = {}
        self._budget_ledger: dict[str, BudgetLedgerRow] = {}
        self._budget_reservations: dict[UUID, BudgetReservationRecord] = {}
        self._alert_events: dict[UUID, AlertEventRef] = {}
        self._erased_thread_ids: list[str] = []
        if app_store is not None:
            app_store.register_pre_delete_hook(
                lambda uid, ts: self.erase_for_user(uid, erased_at=ts)
            )

    def register_alert_event(self, event: AlertEventRef) -> None:
        with self._lock:
            self._alert_events[event.event_id] = event

    def get_alert_event_ref(self, event_id: UUID) -> AlertEventRef | None:
        with self._lock:
            return self._alert_events.get(event_id)

    def get_run(self, run_id: UUID) -> InvestigationRunRecord | None:
        with self._lock:
            return self._runs.get(run_id)

    def delete_pending_run(self, run_id: UUID) -> bool:
        with self._lock:
            run = self._runs.get(run_id)
            if run is None or run.status != "PENDING" or run.lease_owner is not None:
                return False
            self._runs.pop(run_id, None)
            return True

    def get_active_run_by_dedup_key(
        self, dedup_key: str
    ) -> InvestigationRunRecord | None:
        with self._lock:
            return next(
                (
                    r
                    for r in self._runs.values()
                    if r.dedup_key == dedup_key
                    and r.status in ACTIVE_DEDUP_RUN_STATUSES
                ),
                None,
            )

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
        with self._lock:
            existing = self.get_active_run_by_dedup_key(dedup_key)
            if existing is not None:
                return existing, False
            rid = run_id or uuid4()
            rec = InvestigationRunRecord(
                run_id=rid,
                thread_id=f"forensic:{rid}",
                dedup_key=dedup_key,
                ticker=ticker.strip().upper(),
                snapshot_id=snapshot_id.strip(),
                as_of_date=as_of_date,
                trigger_type="ON_DEMAND",
                trigger_event_id=trigger_event_id,
                trigger_event_ids=(trigger_event_id,) if trigger_event_id else (),
                requested_by_user_id=requested_by_user_id,
                include_pdf=include_pdf,
                hitl_enabled=hitl_enabled,
                execution_mode=execution_mode,
                prompt_version=prompt_version,
                created_at=ts,
                updated_at=ts,
            )
            self._runs[rid] = rec
            return rec, True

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
        ts = utc_now(now)
        with self._lock:
            existing = self.get_active_run_by_dedup_key(dedup_key)
            if existing is not None:
                return existing, False, BudgetReserveOutcome(reserved=True)
            rid = run_id or uuid4()
            outcome = self.try_reserve_budget(
                run_id=rid,
                day_bucket_key=day_bucket_key,
                day_limit_usd=day_limit_usd,
                month_bucket_key=month_bucket_key,
                month_limit_usd=month_limit_usd,
                reserve_usd=reserve_usd,
                now=ts,
            )
            if not outcome.reserved:
                return None, False, outcome
            rec, created = self.create_on_demand_run(
                ticker=ticker,
                snapshot_id=snapshot_id,
                as_of_date=as_of_date,
                dedup_key=dedup_key,
                requested_by_user_id=requested_by_user_id,
                trigger_event_id=trigger_event_id,
                include_pdf=include_pdf,
                hitl_enabled=hitl_enabled,
                execution_mode=execution_mode,
                prompt_version=prompt_version,
                run_id=rid,
                now=ts,
            )
            return rec, created, outcome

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
    ) -> tuple[InvestigationRunRecord, bool]:
        ts = utc_now(now)
        incoming = list(
            dict.fromkeys(
                [
                    *([] if trigger_event_id is None else [trigger_event_id]),
                    *trigger_event_ids,
                ]
            )
        )
        with self._lock:
            existing = self.get_active_run_by_dedup_key(dedup_key)
            if existing is not None:
                merged = tuple(dict.fromkeys([*existing.trigger_event_ids, *incoming]))
                updated = replace(
                    existing,
                    trigger_event_id=existing.trigger_event_id or trigger_event_id,
                    trigger_event_ids=merged,
                    updated_at=ts,
                )
                self._runs[existing.run_id] = updated
                return updated, False
            rid = uuid4()
            rec = InvestigationRunRecord(
                run_id=rid,
                thread_id=f"forensic:{rid}",
                dedup_key=dedup_key,
                ticker=ticker.strip().upper(),
                snapshot_id=snapshot_id.strip(),
                as_of_date=as_of_date,
                trigger_type="ALERT_EVENT",
                trigger_event_id=incoming[0] if incoming else None,
                trigger_event_ids=tuple(incoming),
                include_pdf=include_pdf,
                prompt_version=prompt_version,
                created_at=ts,
                updated_at=ts,
            )
            self._runs[rid] = rec
            return rec, True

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
        norm_t = ticker.strip().upper() if ticker else None
        norm_s = run_snapshot_id.strip() if run_snapshot_id else None
        with self._lock:
            rows = [
                r
                for r in self._runs.values()
                if (
                    is_ops
                    or r.trigger_type == "ALERT_EVENT"
                    or (
                        viewer_user_id is not None
                        and r.requested_by_user_id == viewer_user_id
                    )
                )
                and (norm_t is None or r.ticker == norm_t)
                and (status is None or r.status == status)
                and (trigger_type is None or r.trigger_type == trigger_type)
                and (norm_s is None or r.snapshot_id == norm_s)
                and (
                    trigger_event_id is None
                    or r.trigger_event_id == trigger_event_id
                    or trigger_event_id in r.trigger_event_ids
                )
            ]
            rows.sort(key=lambda r: (r.created_at, str(r.run_id)), reverse=True)
            return rows[offset : offset + limit], len(rows)

    def list_runs_for_pdpl_export(self, user_id: UUID) -> list[InvestigationRunRecord]:
        with self._lock:
            return sorted(
                (r for r in self._runs.values() if r.requested_by_user_id == user_id),
                key=lambda r: r.created_at,
                reverse=True,
            )

    def _user_on_demand(self, user_id: UUID) -> list[InvestigationRunRecord]:
        return [
            r
            for r in self._runs.values()
            if r.trigger_type == "ON_DEMAND" and r.requested_by_user_id == user_id
        ]

    def count_user_runs_since(self, *, user_id: UUID, since: datetime) -> int:
        with self._lock:
            return sum(
                1 for r in self._user_on_demand(user_id) if r.created_at >= since
            )

    def count_user_active_runs(self, *, user_id: UUID) -> int:
        with self._lock:
            return sum(
                1
                for r in self._user_on_demand(user_id)
                if r.status in NON_TERMINAL_RUN_STATUSES
            )

    def get_latest_user_ticker_run_time(
        self, *, user_id: UUID, ticker: str
    ) -> datetime | None:
        norm = ticker.strip().upper()
        with self._lock:
            times = [
                r.created_at for r in self._user_on_demand(user_id) if r.ticker == norm
            ]
            return max(times) if times else None

    def get_earliest_user_run_since(
        self, *, user_id: UUID, since: datetime
    ) -> datetime | None:
        with self._lock:
            times = [
                r.created_at
                for r in self._user_on_demand(user_id)
                if r.created_at >= since
            ]
            return min(times) if times else None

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
        with self._lock:
            run = self._runs.get(run_id)
            if run is None:
                return ResumeSubmitOutcome(outcome="NOT_FOUND")
            if run.resume_idempotency_key == idempotency_key:
                matched = canonical_json(run.resume_payload_json) == canonical_json(
                    resume_payload
                )
                return ResumeSubmitOutcome(
                    outcome="IDEMPOTENT_REPLAY" if matched else "IDEMPOTENCY_CONFLICT",
                    run=run,
                )
            if run.status != "AWAITING_HUMAN":
                return ResumeSubmitOutcome(outcome="NOT_AWAITING_HUMAN", run=run)
            if action == "CANCEL":
                updated = replace(
                    run,
                    status="CANCELLED",
                    lease_owner=None,
                    lease_expires_at=None,
                    resume_payload_json=dict(resume_payload),
                    resume_idempotency_key=idempotency_key,
                    updated_at=ts,
                    completed_at=ts,
                )
                self._runs[run_id] = updated
                self._settle_or_release_for_cost(
                    run_id=run_id, incurred_usd=run.estimated_cost_usd, now=ts
                )
                return ResumeSubmitOutcome(outcome="CANCELLED", run=updated)
            updated = replace(
                run,
                status="RESUME_PENDING",
                attempt_count=0,
                resume_payload_json=dict(resume_payload),
                resume_idempotency_key=idempotency_key,
                updated_at=ts,
            )
            self._runs[run_id] = updated
            return ResumeSubmitOutcome(outcome="ACCEPTED", run=updated)

    def claim_next_run(
        self, *, lease_owner: str, lease_seconds: int = 90, now: datetime | None = None
    ) -> InvestigationRunRecord | None:
        ts = utc_now(now)
        with self._lock:
            eligible = [
                r
                for r in self._runs.values()
                if r.status in ("PENDING", "RESUME_PENDING")
                and (r.next_retry_at is None or r.next_retry_at <= ts)
            ]
            if not eligible:
                return None
            picked = min(eligible, key=lambda r: (r.created_at, str(r.run_id)))
            claimed = replace(
                picked,
                status="RUNNING",
                lease_owner=lease_owner,
                lease_expires_at=ts + timedelta(seconds=lease_seconds),
                attempt_count=picked.attempt_count + 1,
                next_retry_at=None,
                updated_at=ts,
            )
            self._runs[picked.run_id] = claimed
            return claimed

    def _fenced(self, run_id: UUID, lease_owner: str) -> InvestigationRunRecord | None:
        run = self._runs.get(run_id)
        return (
            run
            if run is not None
            and run.status == "RUNNING"
            and run.lease_owner == lease_owner
            else None
        )

    def renew_lease(
        self,
        *,
        run_id: UUID,
        lease_owner: str,
        lease_seconds: int = 90,
        now: datetime | None = None,
    ) -> bool:
        ts = utc_now(now)
        with self._lock:
            run = self._fenced(run_id, lease_owner)
            if run is None:
                return False
            self._runs[run_id] = replace(
                run,
                lease_expires_at=ts + timedelta(seconds=lease_seconds),
                updated_at=ts,
            )
            return True

    def set_run_execution_mode(
        self,
        *,
        run_id: UUID,
        lease_owner: str,
        execution_mode: ExecutionMode,
        now: datetime | None = None,
    ) -> bool:
        ts = utc_now(now)
        with self._lock:
            run = self._fenced(run_id, lease_owner)
            if run is None:
                return False
            self._runs[run_id] = replace(
                run, execution_mode=execution_mode, updated_at=ts
            )
            return True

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
        with self._lock:
            run = self._fenced(run_id, lease_owner)
            if run is None:
                return False
            self._runs[run_id] = replace(
                run,
                status="AWAITING_HUMAN",
                lease_owner=None,
                lease_expires_at=None,
                awaiting_human_expires_at=awaiting_human_expires_at,
                interrupt_payload_json=dict(interrupt_payload_json),
                evidence_ledger_json=dict(evidence_ledger_json),
                model_id=model_id if model_id is not None else run.model_id,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                estimated_cost_usd=estimated_cost_usd,
                updated_at=ts,
            )
            return True

    def complete_run(
        self,
        *,
        run_id: UUID,
        lease_owner: str,
        update: RunCompletionUpdate,
        now: datetime | None = None,
    ) -> bool:
        ts = utc_now(now)
        with self._lock:
            run = self._fenced(run_id, lease_owner)
            if run is None:
                return False
            self._runs[run_id] = replace(
                run,
                status=update.status,
                execution_mode=update.execution_mode or run.execution_mode,
                lease_owner=None,
                lease_expires_at=None,
                dossier_json=(
                    dict(update.dossier_json)
                    if update.dossier_json is not None
                    else None
                ),
                evidence_ledger_json=(
                    dict(update.evidence_ledger_json)
                    if update.evidence_ledger_json is not None
                    else run.evidence_ledger_json
                ),
                verifier_status=update.verifier_status,
                compliance_passed=update.compliance_passed,
                model_id=update.model_id,
                input_tokens=update.input_tokens,
                output_tokens=update.output_tokens,
                estimated_cost_usd=update.estimated_cost_usd,
                elapsed_ms=update.elapsed_ms,
                error_code=update.error_code,
                updated_at=ts,
                completed_at=ts,
            )
            return True

    def reap_expired_leases(
        self, *, now: datetime | None = None, retry_backoff_seconds: int = 30
    ) -> tuple[list[UUID], list[UUID]]:
        ts = utc_now(now)
        requeued: list[UUID] = []
        exhausted: list[UUID] = []
        with self._lock:
            for rid, run in list(self._runs.items()):
                if (
                    run.status != "RUNNING"
                    or run.lease_expires_at is None
                    or run.lease_expires_at >= ts
                ):
                    continue
                if run.attempt_count < run.max_attempts:
                    nxt: RunStatus = (
                        "RESUME_PENDING" if run.resume_payload_json else "PENDING"
                    )
                    self._runs[rid] = replace(
                        run,
                        status=nxt,
                        lease_owner=None,
                        lease_expires_at=None,
                        next_retry_at=ts + timedelta(seconds=retry_backoff_seconds),
                        updated_at=ts,
                    )
                    requeued.append(rid)
                else:
                    self._runs[rid] = replace(
                        run,
                        status="FAILED",
                        lease_owner=None,
                        lease_expires_at=None,
                        error_code="LEASE_EXHAUSTED",
                        updated_at=ts,
                        completed_at=ts,
                    )
                    self._settle_or_release_for_cost(
                        run_id=rid, incurred_usd=run.estimated_cost_usd, now=ts
                    )
                    exhausted.append(rid)
        return requeued, exhausted

    def expire_awaiting_human_runs(self, *, now: datetime | None = None) -> list[UUID]:
        ts = utc_now(now)
        expired: list[UUID] = []
        with self._lock:
            for rid, run in list(self._runs.items()):
                if (
                    run.status == "AWAITING_HUMAN"
                    and run.awaiting_human_expires_at is not None
                    and run.awaiting_human_expires_at < ts
                ):
                    self._runs[rid] = replace(
                        run,
                        status="ABSTAINED",
                        error_code="HITL_TIMEOUT",
                        updated_at=ts,
                        completed_at=ts,
                    )
                    self._settle_or_release_for_cost(
                        run_id=rid, incurred_usd=run.estimated_cost_usd, now=ts
                    )
                    expired.append(rid)
        return expired

    def list_terminal_threads_for_gc(
        self, *, older_than: datetime, limit: int = 50
    ) -> list[str]:
        with self._lock:
            rows = sorted(
                (
                    r
                    for r in self._runs.values()
                    if r.status in TERMINAL_RUN_STATUSES
                    and r.completed_at is not None
                    and r.completed_at < older_than
                    and r.lease_expires_at is None
                ),
                key=lambda r: r.completed_at or datetime.min.replace(tzinfo=UTC),
            )
            return [r.thread_id for r in rows[:limit]]

    def append_step(
        self, step: RunStepInput, *, now: datetime | None = None
    ) -> InvestigationStepRecord:
        rec = InvestigationStepRecord(
            uuid4(),
            step.run_id,
            step.step_index,
            step.node_name,
            step.tool_name,
            dict(step.tool_args_json or {}),
            step.result_sha256,
            dict(step.result_summary_json or {}),
            step.latency_ms,
            utc_now(now),
        )
        with self._lock:
            self._steps.setdefault(step.run_id, []).append(rec)
        return rec

    def list_steps(self, run_id: UUID) -> list[InvestigationStepRecord]:
        with self._lock:
            return sorted(
                self._steps.get(run_id, ()), key=lambda s: (s.step_index, s.created_at)
            )

    def get_pdf_extract(
        self, *, pdf_sha256: str, doc_type: str, extractor_version: str
    ) -> PdfExtractRecord | None:
        with self._lock:
            return self._pdf_extracts.get((pdf_sha256, doc_type, extractor_version))

    def put_pdf_extract(self, record: PdfExtractRecord) -> PdfExtractRecord:
        with self._lock:
            self._pdf_extracts[
                (record.pdf_sha256, record.doc_type, record.extractor_version)
            ] = record
            return record

    def check_active_ops_user(self, user_id: UUID) -> bool:
        with self._lock:
            if user_id in self._ops_user_ids:
                return True
            if self._app_store is not None:
                user = self._app_store.get_user_by_id(user_id)
                return bool(
                    user is not None
                    and user.is_active
                    and user.role == UserRole.INTERNAL_OPS
                )
            return False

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
        with self._lock:
            for existing in self._escalations.values():
                if existing.run_id == run_id and existing.category == category:
                    return existing, False
            eid = uuid4()
            rec = OpsEscalationRecord(
                eid,
                run_id,
                ticker.strip().upper(),
                snapshot_id.strip(),
                approved_by_user_id,
                approved_by_role,
                category,
                summary_vi,
                tuple(evidence_refs),
                "OPEN",
                None,
                None,
                ts,
                ts,
            )
            self._escalations[eid] = rec
            return rec, True

    def list_escalations(
        self,
        *,
        status: EscalationStatus | None = None,
        ticker: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[OpsEscalationRecord], int]:
        norm_t = ticker.strip().upper() if ticker else None
        with self._lock:
            rows = sorted(
                (
                    e
                    for e in self._escalations.values()
                    if (status is None or e.status == status)
                    and (norm_t is None or e.ticker == norm_t)
                ),
                key=lambda e: (e.created_at, str(e.escalation_id)),
                reverse=True,
            )
            return rows[offset : offset + limit], len(rows)

    def get_escalation(self, escalation_id: UUID) -> OpsEscalationRecord | None:
        with self._lock:
            return self._escalations.get(escalation_id)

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
        with self._lock:
            existing = self._escalations.get(escalation_id)
            if existing is None:
                return None
            updated = replace(
                existing,
                status=status,
                resolution_note=(
                    resolution_note
                    if resolution_note is not None
                    else existing.resolution_note
                ),
                resolved_by_user_id=resolved_by_user_id,
                updated_at=ts,
            )
            self._escalations[escalation_id] = updated
            return updated

    def list_escalations_for_pdpl_export(
        self, user_id: UUID
    ) -> list[OpsEscalationRecord]:
        with self._lock:
            return sorted(
                (
                    e
                    for e in self._escalations.values()
                    if e.approved_by_user_id == user_id
                    or e.resolved_by_user_id == user_id
                ),
                key=lambda e: e.created_at,
                reverse=True,
            )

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
        with self._lock:
            existing = self._budget_reservations.get(run_id)
            if existing is not None and existing.status in ("HELD", "SETTLED"):
                return BudgetReserveOutcome(reserved=True, reservation=existing)
            day_row = self._budget_ledger.get(day_bucket_key) or BudgetLedgerRow(
                day_bucket_key, day_limit_usd, ZERO_USD, ZERO_USD, ts
            )
            month_row = self._budget_ledger.get(month_bucket_key) or BudgetLedgerRow(
                month_bucket_key, month_limit_usd, ZERO_USD, ZERO_USD, ts
            )
            if day_row.spent_usd + day_row.reserved_usd + reserve_usd > day_limit_usd:
                return BudgetReserveOutcome(reserved=False, exhausted_scope="DAILY")
            if (
                month_row.spent_usd + month_row.reserved_usd + reserve_usd
                > month_limit_usd
            ):
                return BudgetReserveOutcome(reserved=False, exhausted_scope="MONTHLY")
            self._budget_ledger[day_bucket_key] = replace(
                day_row,
                limit_usd=day_limit_usd,
                reserved_usd=day_row.reserved_usd + reserve_usd,
                updated_at=ts,
            )
            self._budget_ledger[month_bucket_key] = replace(
                month_row,
                limit_usd=month_limit_usd,
                reserved_usd=month_row.reserved_usd + reserve_usd,
                updated_at=ts,
            )
            res = BudgetReservationRecord(
                uuid4(),
                run_id,
                day_bucket_key,
                month_bucket_key,
                reserve_usd,
                None,
                "HELD",
                ts,
                None,
            )
            self._budget_reservations[run_id] = res
            return BudgetReserveOutcome(reserved=True, reservation=res)

    def _settle_budget(
        self,
        *,
        run_id: UUID,
        status: Literal["SETTLED", "RELEASED"],
        actual_usd: Decimal,
        now: datetime | None = None,
    ) -> BudgetReservationRecord | None:
        ts = utc_now(now)
        safe_actual = max(ZERO_USD, actual_usd)
        with self._lock:
            res = self._budget_reservations.get(run_id)
            if res is None or res.status != "HELD":
                return res
            for bkey in (res.day_bucket_key, res.month_bucket_key):
                row = self._budget_ledger.get(bkey)
                if row is not None:
                    self._budget_ledger[bkey] = replace(
                        row,
                        reserved_usd=max(ZERO_USD, row.reserved_usd - res.reserved_usd),
                        spent_usd=row.spent_usd + safe_actual,
                        updated_at=ts,
                    )
            done = replace(res, status=status, actual_usd=safe_actual, settled_at=ts)
            self._budget_reservations[run_id] = done
            return done

    def reconcile_budget_reservation(
        self, *, run_id: UUID, actual_usd: Decimal, now: datetime | None = None
    ) -> BudgetReservationRecord | None:
        return self._settle_budget(
            run_id=run_id, status="SETTLED", actual_usd=actual_usd, now=now
        )

    def release_budget_reservation(
        self, *, run_id: UUID, now: datetime | None = None
    ) -> BudgetReservationRecord | None:
        return self._settle_budget(
            run_id=run_id, status="RELEASED", actual_usd=ZERO_USD, now=now
        )

    def _settle_or_release_for_cost(
        self, *, run_id: UUID, incurred_usd: Decimal, now: datetime
    ) -> BudgetReservationRecord | None:
        if incurred_usd > ZERO_USD:
            return self._settle_budget(
                run_id=run_id, status="SETTLED", actual_usd=incurred_usd, now=now
            )
        return self._settle_budget(
            run_id=run_id, status="RELEASED", actual_usd=ZERO_USD, now=now
        )

    def get_budget_reservation(self, run_id: UUID) -> BudgetReservationRecord | None:
        with self._lock:
            return self._budget_reservations.get(run_id)

    def get_budget_ledger_row(self, bucket_key: str) -> BudgetLedgerRow | None:
        with self._lock:
            return self._budget_ledger.get(bucket_key)

    def erase_for_user(
        self, user_id: UUID, *, erased_at: datetime | None = None
    ) -> list[str]:
        ts = utc_now(erased_at)
        erased_threads: list[str] = []
        with self._lock:
            for rid, run in list(self._runs.items()):
                if run.requested_by_user_id != user_id:
                    continue
                if run.trigger_type == "ON_DEMAND":
                    erased_threads.append(run.thread_id)
                    nxt: RunStatus = (
                        "CANCELLED"
                        if run.status in NON_TERMINAL_RUN_STATUSES
                        else run.status
                    )
                    self._runs[rid] = replace(
                        run,
                        requested_by_user_id=None,
                        status=nxt,
                        lease_owner=None,
                        lease_expires_at=None,
                        interrupt_payload_json=None,
                        resume_payload_json=None,
                        resume_idempotency_key=None,
                        dedup_key=f"erased:{rid}",
                        updated_at=ts,
                        completed_at=(
                            run.completed_at or ts
                            if nxt == "CANCELLED"
                            else run.completed_at
                        ),
                    )
                    self._settle_or_release_for_cost(
                        run_id=rid, incurred_usd=run.estimated_cost_usd, now=ts
                    )
                else:
                    self._runs[rid] = replace(
                        run, requested_by_user_id=None, updated_at=ts
                    )
            for eid, esc in list(self._escalations.items()):
                if (
                    esc.approved_by_user_id == user_id
                    or esc.resolved_by_user_id == user_id
                ):
                    self._escalations[eid] = replace(
                        esc,
                        approved_by_user_id=(
                            None
                            if esc.approved_by_user_id == user_id
                            else esc.approved_by_user_id
                        ),
                        resolved_by_user_id=(
                            None
                            if esc.resolved_by_user_id == user_id
                            else esc.resolved_by_user_id
                        ),
                        updated_at=ts,
                    )
            self._erased_thread_ids.extend(erased_threads)
        return erased_threads
