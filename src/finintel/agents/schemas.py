"""Pydantic v2 contracts for FinIntel V4 Forensic Early-Warning Investigation Agent.

Import isolation invariant (B-11):
- Strictly platform-only (Pydantic + stdlib + ``finintel.domain``).
- Zero imports of ``langgraph``, ``langchain*``, ``psycopg_pool``, or ``pymupdf``.
"""

from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from finintel.domain.compliance import COMPLIANCE_DISCLAIMER_VI

_TICKER_RE = re.compile(r"^[A-Z0-9]{1,10}$")

TriggerType = Literal["ALERT_EVENT", "ON_DEMAND"]
ExecutionMode = Literal["LLM_CERTIFIED", "DETERMINISTIC_ONLY"]
RunStatus = Literal[
    "PENDING",
    "RUNNING",
    "AWAITING_HUMAN",
    "RESUME_PENDING",
    "COMPLETED",
    "ABSTAINED",
    "FAILED",
    "CANCELLED",
]
VerifierStatus = Literal["CERTIFIED", "REPAIRED_CERTIFIED", "ABSTAINED", "REJECTED"]
ClaimCategory = Literal[
    "NUMERIC_RATIO",
    "TT99_RECLASSIFICATION",
    "ML_SHAP_DRIVER",
    "DISCLOSURE_EVENT",
    "STRESS_THRESHOLD",
    "PDF_MANAGEMENT_CLAIM",
]
ClaimUnit = Literal["RATIO", "PCT", "PP", "VND", "BPS", "COUNT", "DAYS", "NONE"]
ClaimStatus = Literal["PROPOSED", "ABSTAIN"]
HumanResumeAction = Literal["APPROVE", "ADJUST_STRESS", "CANCEL"]
EscalationCategory = Literal[
    "TT99_DISTORTION",
    "PDF_CONTRADICTION",
    "FILING_ANOMALY",
    "REGULATORY_ESCALATION",
]
EscalationStatus = Literal["OPEN", "ACKNOWLEDGED", "CLOSED"]
EscalationPatchStatus = Literal["ACKNOWLEDGED", "CLOSED"]
# Note (B8 / Blocker B-08): "VISION_FALLBACK" is retained solely for backward-compatible
# deserialization of historical schema payloads; runtime extraction never emits it.
PdfExtractionMode = Literal["TEXT", "VISION_FALLBACK", "HTML_TEXT_FALLBACK"]

AgentErrorCode = Literal[
    "SNAPSHOT_EXPIRED",
    "DAILY_BUDGET_EXCEEDED",
    "MONTHLY_BUDGET_EXCEEDED",
    "USER_QUOTA_EXCEEDED",
    "TICKER_COOLDOWN",
    "RUN_NOT_AWAITING_HUMAN",
    "IDEMPOTENCY_CONFLICT",
    "ROLE_FORBIDDEN",
    "EVENT_TICKER_MISMATCH",
    "LEASE_EXHAUSTED",
    "TICKER_NOT_FOUND",
    "RUN_NOT_FOUND",
    "ESCALATION_NOT_FOUND",
    "FORCE_REFRESH_ACTIVE_RUN",
    "HITL_TIMEOUT",
    "COMPLIANCE_VIOLATION",
    "SERVICE_UNAVAILABLE",
]

TERMINAL_RUN_STATUSES: frozenset[RunStatus] = frozenset(
    {"COMPLETED", "ABSTAINED", "FAILED", "CANCELLED"}
)
ACTIVE_DEDUP_RUN_STATUSES: frozenset[RunStatus] = frozenset(
    {"PENDING", "RUNNING", "AWAITING_HUMAN", "RESUME_PENDING", "COMPLETED"}
)
NON_TERMINAL_RUN_STATUSES: frozenset[RunStatus] = frozenset(
    {"PENDING", "RUNNING", "AWAITING_HUMAN", "RESUME_PENDING"}
)


class AgentErrorResponse(BaseModel):
    """Consistent structured error contract for ``/api/v4/agents/*`` responses."""

    model_config = ConfigDict(extra="forbid")

    detail: str
    error_code: AgentErrorCode
    retry_after_seconds: int | None = None


class AtomicClaim(BaseModel):
    """Single verifiable quantitative or documentary forensic claim (Spec v3 §6.5)."""

    model_config = ConfigDict(allow_inf_nan=False, extra="forbid")

    claim_id: str = Field(..., min_length=1, max_length=64)
    category: ClaimCategory
    statement_vi: str = Field(..., min_length=1, max_length=1500)
    metric_key: str | None = Field(default=None, max_length=128)
    claimed_value: float | None = None
    unit: ClaimUnit = "NONE"
    evidence_ref: str = Field(..., min_length=1, max_length=256)
    exact_quote_vi: str | None = Field(default=None, max_length=1200)
    filing_ids: list[str] = Field(default_factory=list, max_length=20)
    as_of_date: date | None = None
    status: ClaimStatus = "PROPOSED"


class AbstentionItem(BaseModel):
    """Explicit abstention entry when a data domain or document is unavailable."""

    model_config = ConfigDict(allow_inf_nan=False, extra="forbid")

    domain: str = Field(..., min_length=1, max_length=128)
    reason_code: str = Field(..., min_length=1, max_length=128)
    detail_vi: str = Field(..., min_length=1, max_length=600)


class PdfForensicQuote(BaseModel):
    """Verbatim quote extracted from a routed disclosure PDF page."""

    model_config = ConfigDict(allow_inf_nan=False, extra="forbid")

    page_number: int = Field(..., ge=1, le=500)
    exact_quote_vi: str = Field(..., min_length=1, max_length=1200)
    topic: str = Field(..., min_length=1, max_length=128)
    contradicts_numeric_ledger: bool = False


class PdfForensicExtract(BaseModel):
    """Structured scrubbed extraction emitted by ``pdf_forensic_node`` (T7)."""

    model_config = ConfigDict(allow_inf_nan=False, extra="forbid")

    pdf_sha256: str = Field(..., min_length=16, max_length=64)
    doc_type: str = Field(..., min_length=1, max_length=64)
    source_url: str = Field(..., min_length=1, max_length=1000)
    extraction_mode: PdfExtractionMode
    routed_pages: list[int] = Field(default_factory=list, max_length=10)
    pii_redactions_count: int = Field(0, ge=0)
    management_explanations_vi: list[str] = Field(default_factory=list, max_length=20)
    quotes: list[PdfForensicQuote] = Field(default_factory=list, max_length=20)
    abstention_reason: str | None = Field(default=None, max_length=128)


class ProposedOpsEscalation(BaseModel):
    """Draft escalation proposed during HITL review prior to INTERNAL_OPS approval."""

    model_config = ConfigDict(allow_inf_nan=False, extra="forbid")

    category: EscalationCategory
    summary_vi: str = Field(..., min_length=1, max_length=1200)
    evidence_refs: list[str] = Field(default_factory=list, max_length=25)


class StressOverrideParams(BaseModel):
    """IMF WP/15/216 decimal shock overrides matching ``StressScenarioRequest`` bounds."""

    model_config = ConfigDict(allow_inf_nan=False, extra="forbid")

    scenario_name: str = Field("HITL Stress Override", min_length=1, max_length=120)
    revenue_shock_pct: float = Field(0.0, ge=-0.80, le=0.50, allow_inf_nan=False)
    gross_margin_shock_pp: float = Field(0.0, ge=-0.50, le=0.20, allow_inf_nan=False)
    interest_rate_shock_bps: float = Field(
        0.0, ge=-500.0, le=1500.0, allow_inf_nan=False
    )
    dso_shock_days: float = Field(0.0, ge=-90.0, le=180.0, allow_inf_nan=False)
    dio_shock_days: float = Field(0.0, ge=-90.0, le=180.0, allow_inf_nan=False)
    fx_depreciation_pct: float = Field(0.0, ge=-0.30, le=0.50, allow_inf_nan=False)

    @field_validator("scenario_name")
    @classmethod
    def _non_blank_scenario_name(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("scenario_name must not be blank.")
        return stripped


class DraftForensicDossier(BaseModel):
    """Structured LLM synthesis output verified before interrupt and certification."""

    model_config = ConfigDict(allow_inf_nan=False, extra="forbid")

    executive_summary_vi: str = Field(..., min_length=1, max_length=2500)
    tt99_assessment_vi: str | None = Field(default=None, max_length=1500)
    claims: list[AtomicClaim] = Field(default_factory=list, max_length=30)
    abstentions: list[AbstentionItem] = Field(default_factory=list, max_length=20)
    recommended_checks_vi: list[str] = Field(default_factory=list, max_length=20)
    proposed_ops_escalation: ProposedOpsEscalation | None = None


class CertifiedForensicDossier(BaseModel):
    """Final verified or deterministic-template forensic case dossier."""

    model_config = ConfigDict(allow_inf_nan=False, extra="forbid")

    ticker: str
    snapshot_id: str
    as_of_date: date
    execution_mode: ExecutionMode
    verifier_status: VerifierStatus
    compliance_passed: bool
    executive_summary_vi: str
    tt99_assessment_vi: str | None = None
    claims: list[AtomicClaim] = Field(default_factory=list)
    abstentions: list[AbstentionItem] = Field(default_factory=list)
    recommended_checks_vi: list[str] = Field(default_factory=list)
    tt99_bridge: dict[str, Any] | None = None
    reverse_stress_summary: dict[str, Any] | None = None
    human_stress_result: dict[str, Any] | None = None
    pdf_extract: PdfForensicExtract | None = None
    proposed_ops_escalation: ProposedOpsEscalation | None = None
    compliance_disclaimer_vi: str = COMPLIANCE_DISCLAIMER_VI


class InterruptPayload(BaseModel):
    """Pre-verified HITL review payload persisted during ``AWAITING_HUMAN``."""

    model_config = ConfigDict(allow_inf_nan=False, extra="forbid")

    preliminary_summary_vi: str
    claims: list[AtomicClaim] = Field(default_factory=list)
    abstentions: list[AbstentionItem] = Field(default_factory=list)
    proposed_stress_shocks: StressOverrideParams
    proposed_ops_escalation: ProposedOpsEscalation | None = None
    awaiting_human_expires_at: datetime | None = None
    compliance_disclaimer_vi: str = COMPLIANCE_DISCLAIMER_VI


class CreateInvestigationRequest(BaseModel):
    """Request body for ``POST /api/v4/agents/investigations``."""

    model_config = ConfigDict(extra="forbid")

    ticker: str = Field(..., min_length=1, max_length=10)
    snapshot_id: str | None = Field(default=None, max_length=128)
    trigger_event_id: UUID | None = None
    include_pdf: bool = True
    hitl_enabled: bool = True
    force_refresh: bool = False

    @field_validator("ticker")
    @classmethod
    def _normalize_ticker(cls, value: str) -> str:
        tok = value.strip().upper()
        if not tok or not _TICKER_RE.fullmatch(tok):
            raise ValueError("Mã chứng khoán không hợp lệ.")
        return tok

    @field_validator("snapshot_id")
    @classmethod
    def _strip_snapshot_id(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        return stripped if stripped else None


class CreateInvestigationResponse(BaseModel):
    """Response body for ``POST /api/v4/agents/investigations`` (202 or 200 cached)."""

    run_id: UUID
    ticker: str
    snapshot_id: str
    as_of_date: date
    status: RunStatus
    execution_mode: ExecutionMode
    cached: bool = False
    trigger_type: TriggerType = "ON_DEMAND"
    created_at: datetime


class InvestigationStepItem(BaseModel):
    """Single glass-box execution step attached to an investigation run."""

    step_id: UUID
    step_index: int
    node_name: str
    tool_name: str | None = None
    result_sha256: str
    result_summary: dict[str, Any] = Field(default_factory=dict)
    latency_ms: int = 0
    created_at: datetime


class TokenUsageSummary(BaseModel):
    """Token consumption and cost accounting summary for one investigation run."""

    model_id: str | None = None
    prompt_version: str
    input_tokens: int = 0
    output_tokens: int = 0
    estimated_cost_usd: float = 0.0
    elapsed_ms: int | None = None


class InvestigationDetailResponse(BaseModel):
    """Response body for ``GET /api/v4/agents/investigations/{run_id}``."""

    run_id: UUID
    ticker: str
    snapshot_id: str
    as_of_date: date
    trigger_type: TriggerType
    trigger_event_id: UUID | None = None
    trigger_event_ids: list[UUID] = Field(default_factory=list)
    include_pdf: bool
    hitl_enabled: bool
    execution_mode: ExecutionMode
    status: RunStatus
    attempt_count: int = 0
    max_attempts: int = 3
    awaiting_human_expires_at: datetime | None = None
    interrupt_payload: dict[str, Any] | None = None
    dossier: dict[str, Any] | None = None
    steps: list[InvestigationStepItem] = Field(default_factory=list)
    token_usage: TokenUsageSummary
    verifier_status: VerifierStatus | None = None
    compliance_passed: bool | None = None
    error_code: str | None = None
    compliance_disclaimer_vi: str = COMPLIANCE_DISCLAIMER_VI
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None = None


class InvestigationSummaryItem(BaseModel):
    """Summary row returned by ``GET /api/v4/agents/investigations``."""

    run_id: UUID
    ticker: str
    snapshot_id: str
    as_of_date: date
    trigger_type: TriggerType
    trigger_event_id: UUID | None = None
    trigger_event_ids: list[UUID] = Field(default_factory=list)
    execution_mode: ExecutionMode
    status: RunStatus
    verifier_status: VerifierStatus | None = None
    compliance_passed: bool | None = None
    error_code: str | None = None
    awaiting_human_expires_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None = None


class InvestigationListResponse(BaseModel):
    """Paginated response body for ``GET /api/v4/agents/investigations``."""

    items: list[InvestigationSummaryItem]
    total: int
    limit: int
    offset: int


class ResumeInvestigationRequest(BaseModel):
    """Request body for ``POST /api/v4/agents/investigations/{run_id}/resume``."""

    model_config = ConfigDict(allow_inf_nan=False, extra="forbid")

    action: HumanResumeAction
    stress_overrides: StressOverrideParams | None = None
    approve_ops_qa_ticket: bool = False

    @model_validator(mode="after")
    def _validate_action_payload(self) -> ResumeInvestigationRequest:
        if self.action == "ADJUST_STRESS" and self.stress_overrides is None:
            raise ValueError(
                "Cần cung cấp tham số stress_overrides khi chọn action='ADJUST_STRESS'."
            )
        return self


class ResumeInvestigationResponse(BaseModel):
    """Response body for ``POST /api/v4/agents/investigations/{run_id}/resume``."""

    run_id: UUID
    status: RunStatus
    action: HumanResumeAction
    idempotent_replay: bool = False
    updated_at: datetime
    completed_at: datetime | None = None


class OpsEscalationItem(BaseModel):
    """Single HITL-approved forensic Ops escalation record."""

    escalation_id: UUID
    run_id: UUID
    ticker: str
    snapshot_id: str
    approved_by_user_id: UUID | None = None
    approved_by_role: str
    category: EscalationCategory
    summary_vi: str
    evidence_refs: list[str] = Field(default_factory=list)
    status: EscalationStatus
    resolution_note: str | None = None
    resolved_by_user_id: UUID | None = None
    created_at: datetime
    updated_at: datetime


class OpsEscalationListResponse(BaseModel):
    """Paginated response body for ``GET /api/v4/agents/escalations``."""

    items: list[OpsEscalationItem]
    total: int
    limit: int
    offset: int


class PatchEscalationRequest(BaseModel):
    """Request body for ``PATCH /api/v4/agents/escalations/{escalation_id}``."""

    model_config = ConfigDict(extra="forbid")

    status: EscalationPatchStatus
    resolution_note: str | None = Field(default=None, max_length=1000)

    @field_validator("resolution_note")
    @classmethod
    def _strip_resolution_note(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        return stripped if stripped else None


__all__ = [
    "ACTIVE_DEDUP_RUN_STATUSES",
    "NON_TERMINAL_RUN_STATUSES",
    "TERMINAL_RUN_STATUSES",
    "AbstentionItem",
    "AgentErrorCode",
    "AgentErrorResponse",
    "AtomicClaim",
    "CertifiedForensicDossier",
    "ClaimCategory",
    "ClaimStatus",
    "ClaimUnit",
    "CreateInvestigationRequest",
    "CreateInvestigationResponse",
    "DraftForensicDossier",
    "EscalationCategory",
    "EscalationPatchStatus",
    "EscalationStatus",
    "ExecutionMode",
    "HumanResumeAction",
    "InterruptPayload",
    "InvestigationDetailResponse",
    "InvestigationListResponse",
    "InvestigationStepItem",
    "InvestigationSummaryItem",
    "OpsEscalationItem",
    "OpsEscalationListResponse",
    "PatchEscalationRequest",
    "PdfExtractionMode",
    "PdfForensicExtract",
    "PdfForensicQuote",
    "ProposedOpsEscalation",
    "ResumeInvestigationRequest",
    "ResumeInvestigationResponse",
    "RunStatus",
    "StressOverrideParams",
    "TokenUsageSummary",
    "TriggerType",
    "VerifierStatus",
]
