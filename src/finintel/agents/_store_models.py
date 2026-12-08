"""Domain records, dedup helpers, and persistence protocol for V4 forensic agent.

Import isolation invariant (B-11):
- Strictly platform-only (zero ``langgraph``, ``langchain*``, ``psycopg_pool``, ``pymupdf``).
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any, Literal, Protocol
from uuid import UUID

from finintel.agents.schemas import (
    AgentErrorCode,
    EscalationCategory,
    EscalationPatchStatus,
    EscalationStatus,
    ExecutionMode,
    HumanResumeAction,
    PdfExtractionMode,
    RunStatus,
    TriggerType,
    VerifierStatus,
)

DEFAULT_PROMPT_VERSION = "v4.0"
DEFAULT_MAX_ATTEMPTS = 3
ZERO_USD = Decimal("0.000000")

BudgetReservationStatus = Literal["HELD", "SETTLED", "RELEASED"]
BudgetExhaustedScope = Literal["DAILY", "MONTHLY"]
ResumeSubmitStatus = Literal[
    "ACCEPTED",
    "CANCELLED",
    "IDEMPOTENT_REPLAY",
    "IDEMPOTENCY_CONFLICT",
    "NOT_AWAITING_HUMAN",
    "NOT_FOUND",
]


def utc_now(now: datetime | None = None) -> datetime:
    """Return timezone-aware UTC datetime."""
    if now is None:
        return datetime.now(UTC)
    return now if now.tzinfo is not None else now.replace(tzinfo=UTC)


def canonical_json(payload: dict[str, Any] | None) -> str:
    """Return canonical sorted JSON string for idempotency payload comparison."""
    return json.dumps(payload or {}, sort_keys=True, ensure_ascii=False, default=str)


def compute_alert_dedup_key(
    *, ticker: str, snapshot_id: str, include_pdf: bool = True
) -> str:
    """Compute universe-shared dedup key for ``ALERT_EVENT`` investigations."""
    raw = (
        f"{ticker.strip().upper()}|{snapshot_id.strip()}|ALERT_EVENT|{int(include_pdf)}"
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def compute_on_demand_dedup_key(
    *,
    ticker: str,
    snapshot_id: str,
    validated_event_id: UUID | None,
    include_pdf: bool,
    requested_by_user_id: UUID,
    hitl_enabled: bool,
    force_refresh_nonce: str | None = None,
) -> str:
    """Compute per-user dedup key for ``ON_DEMAND`` investigations."""
    parts = [
        ticker.strip().upper(),
        snapshot_id.strip(),
        "ON_DEMAND",
        str(validated_event_id) if validated_event_id is not None else "none",
        str(int(include_pdf)),
        str(requested_by_user_id),
        str(int(hitl_enabled)),
    ]
    if force_refresh_nonce:
        parts.append(force_refresh_nonce.strip())
    return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class InvestigationRunRecord:
    """Persistent row representation of ``forensic_investigation_runs``."""

    run_id: UUID
    thread_id: str
    dedup_key: str
    ticker: str
    snapshot_id: str
    as_of_date: date
    trigger_type: TriggerType
    created_at: datetime
    updated_at: datetime
    trigger_event_id: UUID | None = None
    trigger_event_ids: tuple[UUID, ...] = ()
    requested_by_user_id: UUID | None = None
    include_pdf: bool = True
    hitl_enabled: bool = False
    execution_mode: ExecutionMode = "LLM_CERTIFIED"
    status: RunStatus = "PENDING"
    lease_owner: str | None = None
    lease_expires_at: datetime | None = None
    attempt_count: int = 0
    max_attempts: int = DEFAULT_MAX_ATTEMPTS
    next_retry_at: datetime | None = None
    awaiting_human_expires_at: datetime | None = None
    interrupt_payload_json: dict[str, Any] | None = None
    resume_payload_json: dict[str, Any] | None = None
    resume_idempotency_key: str | None = None
    dossier_json: dict[str, Any] | None = None
    evidence_ledger_json: dict[str, Any] | None = None
    verifier_status: VerifierStatus | None = None
    compliance_passed: bool | None = None
    model_id: str | None = None
    prompt_version: str = DEFAULT_PROMPT_VERSION
    input_tokens: int = 0
    output_tokens: int = 0
    estimated_cost_usd: Decimal = ZERO_USD
    elapsed_ms: int | None = None
    error_code: str | None = None
    completed_at: datetime | None = None


@dataclass(frozen=True)
class InvestigationStepRecord:
    """Persistent row representation of ``forensic_investigation_steps``."""

    step_id: UUID
    run_id: UUID
    step_index: int
    node_name: str
    tool_name: str | None
    tool_args_json: dict[str, Any]
    result_sha256: str
    result_summary_json: dict[str, Any]
    latency_ms: int
    created_at: datetime


@dataclass(frozen=True)
class PdfExtractRecord:
    """Content-addressed cache entry in ``forensic_pdf_extracts``."""

    pdf_sha256: str
    doc_type: str
    extractor_version: str
    ticker: str
    period_end_date: date | None
    source_url: str
    routed_pages: tuple[int, ...]
    extraction_mode: PdfExtractionMode
    pii_redactions_count: int
    extracted_json: dict[str, Any]
    created_at: datetime


@dataclass(frozen=True)
class OpsEscalationRecord:
    """Persistent row representation of ``forensic_ops_escalations``."""

    escalation_id: UUID
    run_id: UUID
    ticker: str
    snapshot_id: str
    approved_by_user_id: UUID | None
    approved_by_role: str
    category: EscalationCategory
    summary_vi: str
    evidence_refs: tuple[str, ...]
    status: EscalationStatus
    resolution_note: str | None
    resolved_by_user_id: UUID | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class AlertEventRef:
    """Validated projection of ``market_alert_events`` for event-to-ticker binding."""

    event_id: UUID
    ticker: str
    snapshot_id: str
    severity: str
    event_type: str


@dataclass(frozen=True)
class BudgetLedgerRow:
    """Authoritative daily or monthly USD spend bucket in ``forensic_budget_ledger``."""

    bucket_key: str
    limit_usd: Decimal
    reserved_usd: Decimal
    spent_usd: Decimal
    updated_at: datetime


@dataclass(frozen=True)
class BudgetReservationRecord:
    """Two-phase USD budget reservation linked to one investigation run."""

    reservation_id: UUID
    run_id: UUID
    day_bucket_key: str
    month_bucket_key: str
    reserved_usd: Decimal
    actual_usd: Decimal | None
    status: BudgetReservationStatus
    created_at: datetime
    settled_at: datetime | None


@dataclass(frozen=True, slots=True)
class UserQuotaLimits:
    """Per-user concurrency, ticker cooldown, rolling window & daily cap thresholds."""

    max_active_runs: int = 2
    ticker_cooldown_seconds: int = 600
    window_max_runs: int = 3
    window_seconds: int = 600
    daily_max_runs: int = 10


@dataclass(frozen=True)
class BudgetReserveOutcome:
    """Result of an atomic two-phase budget hold (and optional per-user quota) attempt."""

    reserved: bool
    exhausted_scope: BudgetExhaustedScope | None = None
    reservation: BudgetReservationRecord | None = None
    quota_error_code: AgentErrorCode | None = None
    quota_detail_vi: str = ""
    quota_retry_after_seconds: int | None = None


@dataclass(frozen=True)
class ResumeSubmitOutcome:
    """Result of an atomic HITL resume or cancel transition."""

    outcome: ResumeSubmitStatus
    run: InvestigationRunRecord | None = None


@dataclass(frozen=True)
class RunCompletionUpdate:
    """Payload for fenced terminal run persistence by ``agent-worker``."""

    status: Literal["COMPLETED", "ABSTAINED", "FAILED"]
    dossier_json: dict[str, Any] | None = None
    evidence_ledger_json: dict[str, Any] | None = None
    verifier_status: VerifierStatus | None = None
    compliance_passed: bool | None = None
    model_id: str | None = None
    input_tokens: int = 0
    output_tokens: int = 0
    estimated_cost_usd: Decimal = ZERO_USD
    elapsed_ms: int = 0
    error_code: str | None = None
    execution_mode: ExecutionMode | None = None


@dataclass(frozen=True)
class RunStepInput:
    """Payload for appending one execution trace step to ``forensic_investigation_steps``."""

    run_id: UUID
    step_index: int
    node_name: str
    result_sha256: str
    tool_name: str | None = None
    tool_args_json: dict[str, Any] | None = None
    result_summary_json: dict[str, Any] | None = None
    latency_ms: int = 0


class ForensicAgentStoreProtocol(Protocol):
    """Dual-store contract shared by InMemory and PostgreSQL stores."""

    def get_run(self, run_id: UUID) -> InvestigationRunRecord | None: ...
    def delete_pending_run(self, run_id: UUID) -> bool: ...
    def get_active_run_by_dedup_key(
        self, dedup_key: str
    ) -> InvestigationRunRecord | None: ...
    def has_active_on_demand_run_for_scope(
        self,
        *,
        requested_by_user_id: UUID,
        ticker: str,
        snapshot_id: str,
        trigger_event_id: UUID | None,
        include_pdf: bool,
        hitl_enabled: bool,
    ) -> bool: ...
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
    ) -> tuple[InvestigationRunRecord, bool]: ...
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
        quota_limits: UserQuotaLimits | None = None,
        now: datetime | None = None,
    ) -> tuple[InvestigationRunRecord | None, bool, BudgetReserveOutcome]: ...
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
    ) -> tuple[InvestigationRunRecord, bool]: ...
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
    ) -> tuple[list[InvestigationRunRecord], int]: ...
    def list_runs_for_pdpl_export(
        self, user_id: UUID
    ) -> list[InvestigationRunRecord]: ...
    def get_alert_event_ref(self, event_id: UUID) -> AlertEventRef | None: ...
    def count_user_runs_since(self, *, user_id: UUID, since: datetime) -> int: ...
    def count_user_active_runs(self, *, user_id: UUID) -> int: ...
    def get_latest_user_ticker_run_time(
        self, *, user_id: UUID, ticker: str
    ) -> datetime | None: ...
    def get_earliest_user_run_since(
        self, *, user_id: UUID, since: datetime
    ) -> datetime | None: ...
    def submit_human_resume(
        self,
        *,
        run_id: UUID,
        action: HumanResumeAction,
        idempotency_key: str,
        resume_payload: dict[str, Any],
        now: datetime | None = None,
    ) -> ResumeSubmitOutcome: ...
    def claim_next_run(
        self, *, lease_owner: str, lease_seconds: int = 90, now: datetime | None = None
    ) -> InvestigationRunRecord | None: ...
    def renew_lease(
        self,
        *,
        run_id: UUID,
        lease_owner: str,
        lease_seconds: int = 90,
        now: datetime | None = None,
    ) -> bool: ...
    def set_run_execution_mode(
        self,
        *,
        run_id: UUID,
        lease_owner: str,
        execution_mode: ExecutionMode,
        now: datetime | None = None,
    ) -> bool: ...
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
    ) -> bool: ...
    def complete_run(
        self,
        *,
        run_id: UUID,
        lease_owner: str,
        update: RunCompletionUpdate,
        now: datetime | None = None,
    ) -> bool: ...
    def requeue_for_retry(
        self,
        *,
        run_id: UUID,
        lease_owner: str,
        retry_backoff_seconds: int = 15,
        incurred_cost_usd: Decimal = ZERO_USD,
        now: datetime | None = None,
    ) -> bool: ...
    def reap_expired_leases(
        self, *, now: datetime | None = None, retry_backoff_seconds: int = 30
    ) -> tuple[list[UUID], list[UUID]]: ...
    def expire_awaiting_human_runs(
        self, *, now: datetime | None = None
    ) -> list[UUID]: ...
    def list_terminal_threads_for_gc(
        self, *, older_than: datetime, limit: int = 50
    ) -> list[str]: ...
    def append_step(
        self,
        step: RunStepInput,
        *,
        lease_owner: str | None = None,
        now: datetime | None = None,
    ) -> InvestigationStepRecord | None: ...
    def list_steps(self, run_id: UUID) -> list[InvestigationStepRecord]: ...
    def get_pdf_extract(
        self, *, pdf_sha256: str, doc_type: str, extractor_version: str
    ) -> PdfExtractRecord | None: ...
    def put_pdf_extract(self, record: PdfExtractRecord) -> PdfExtractRecord: ...
    def check_active_ops_user(self, user_id: UUID) -> bool: ...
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
    ) -> tuple[OpsEscalationRecord, bool]: ...
    def list_escalations(
        self,
        *,
        status: EscalationStatus | None = None,
        ticker: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[OpsEscalationRecord], int]: ...
    def get_escalation(self, escalation_id: UUID) -> OpsEscalationRecord | None: ...
    def patch_escalation(
        self,
        *,
        escalation_id: UUID,
        status: EscalationPatchStatus,
        resolution_note: str | None,
        resolved_by_user_id: UUID,
        now: datetime | None = None,
    ) -> OpsEscalationRecord | None: ...
    def list_escalations_for_pdpl_export(
        self, user_id: UUID
    ) -> list[OpsEscalationRecord]: ...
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
    ) -> BudgetReserveOutcome: ...
    def reconcile_budget_reservation(
        self, *, run_id: UUID, actual_usd: Decimal, now: datetime | None = None
    ) -> BudgetReservationRecord | None: ...
    def release_budget_reservation(
        self, *, run_id: UUID, now: datetime | None = None
    ) -> BudgetReservationRecord | None: ...
    def get_budget_reservation(
        self, run_id: UUID
    ) -> BudgetReservationRecord | None: ...
    def get_budget_ledger_row(self, bucket_key: str) -> BudgetLedgerRow | None: ...
    def erase_for_user(
        self, user_id: UUID, *, erased_at: datetime | None = None
    ) -> list[str]: ...
