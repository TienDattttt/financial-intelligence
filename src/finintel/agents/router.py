"""FastAPI ``/api/v4/agents/*`` router and lazy mounting for V4 Forensic Agent.

Import isolation invariant (B-11):
- Strictly platform-only (zero ``langgraph``, ``langchain*``, ``psycopg_pool``, ``pymupdf``).
- Mounted lazily from ``serving/routers/v3.py`` (+2 LOC; 0 net LOC in ``serving/api.py``).
"""

import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import TYPE_CHECKING, Any, cast
from uuid import UUID, uuid4

from finintel.agents._store import (
    ForensicAgentStoreProtocol,
    InMemoryForensicAgentStore,
    InvestigationRunRecord,
    InvestigationStepRecord,
    OpsEscalationRecord,
    compute_on_demand_dedup_key,
)
from finintel.agents.budget import (
    AgentBudgetConfig,
    AgentBudgetManager,
)
from finintel.agents.schemas import (
    TERMINAL_RUN_STATUSES,
    AgentErrorCode,
    CreateInvestigationRequest,
    CreateInvestigationResponse,
    EscalationStatus,
    InvestigationDetailResponse,
    InvestigationListResponse,
    InvestigationStepItem,
    InvestigationSummaryItem,
    OpsEscalationItem,
    OpsEscalationListResponse,
    PatchEscalationRequest,
    ResumeInvestigationRequest,
    ResumeInvestigationResponse,
    RunStatus,
    TokenUsageSummary,
    TriggerType,
)
from finintel.auth._store import AppStoreProtocol, InMemoryAppStore
from finintel.auth.dependencies import (
    AuthenticatedUser,
    UserRole,
    extract_client_ip,
    require_authenticated_user,
    verify_csrf_request,
)
from finintel.domain.compliance import COMPLIANCE_DISCLAIMER_VI
from finintel.domain.compliance_guard import (
    sanitize_user_facing_text_vi,
    scan_compliance_text,
)
from finintel.serving.observability import (
    record_agent_enqueue,
    record_agent_enqueue_error,
)
from finintel.workspace.audit import record_audit_event

if TYPE_CHECKING:
    from fastapi import APIRouter, FastAPI, Request
else:
    try:
        from fastapi import Request
    except ImportError:  # pragma: no cover - mvp-checks without platform deps
        Request = Any

_DEFAULT_ERROR_FALLBACK_VI = "Yêu cầu không thể xử lý. Vui lòng thử lại sau."


@dataclass(frozen=True)
class ResolvedSnapshotTicker:
    """Validated fail-closed snapshot & ticker resolution for POST /investigations."""

    snapshot_id: str
    as_of_date: date


SnapshotTickerResolver = Callable[["Request", str, str | None], ResolvedSnapshotTicker]


class AgentApiError(Exception):
    """Structured V4 agent error rendered with flat ``detail`` and ``error_code``."""

    def __init__(
        self,
        *,
        status_code: int,
        error_code: AgentErrorCode,
        detail_vi: str,
        retry_after_seconds: int | None = None,
        cache_no_store: bool = False,
    ) -> None:
        self.status_code = status_code
        self.error_code: AgentErrorCode = error_code
        self.detail_vi = sanitize_user_facing_text_vi(
            detail_vi, fallback=_DEFAULT_ERROR_FALLBACK_VI
        )
        self.retry_after_seconds = retry_after_seconds
        self.cache_no_store = cache_no_store
        super().__init__(self.detail_vi)

    def to_headers(self) -> dict[str, str]:
        headers: dict[str, str] = {}
        if self.retry_after_seconds is not None:
            headers["Retry-After"] = str(max(1, int(self.retry_after_seconds)))
        if self.cache_no_store:
            headers["Cache-Control"] = "no-store"
        return headers

    def to_payload(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "detail": self.detail_vi,
            "error_code": self.error_code,
        }
        if self.retry_after_seconds is not None:
            payload["retry_after_seconds"] = max(1, int(self.retry_after_seconds))
        return payload


def register_agent_error_handler(api: "FastAPI") -> None:
    """Attach structured JSON exception handler for ``AgentApiError``."""
    from fastapi import Request
    from fastapi.responses import JSONResponse

    @api.exception_handler(AgentApiError)
    def _handle_agent_api_error(_request: Request, exc: AgentApiError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content=exc.to_payload(),
            headers=exc.to_headers() or None,
        )


def _parse_as_of_date(raw_published_at: object) -> date:
    if isinstance(raw_published_at, datetime):
        return raw_published_at.astimezone(UTC).date()
    if isinstance(raw_published_at, date):
        return raw_published_at
    if isinstance(raw_published_at, str) and raw_published_at.strip():
        try:
            parsed = datetime.fromisoformat(
                raw_published_at.strip().replace("Z", "+00:00")
            )
            return parsed.astimezone(UTC).date()
        except ValueError:
            try:
                return date.fromisoformat(raw_published_at.strip()[:10])
            except ValueError:
                pass
    return datetime.now(UTC).date()


def _default_resolve_snapshot_and_ticker(
    request: Request, ticker: str, requested_snapshot_id: str | None
) -> ResolvedSnapshotTicker:
    query_service = getattr(request.app.state, "query_service", None)
    if query_service is None:
        raise AgentApiError(
            status_code=503,
            error_code="SERVICE_UNAVAILABLE",
            detail_vi="Dịch vụ dữ liệu phân tích hiện chưa sẵn sàng.",
        )
    repo = query_service.repository
    duckdb_conn = getattr(request.app.state, "duckdb_conn", None)
    cursor = duckdb_conn.cursor() if duckdb_conn is not None else None
    try:
        raw_header_pin = request.headers.get("X-Pin-Snapshot-ID")
        strict_header = request.headers.get(
            "X-Pin-Snapshot-Strict", ""
        ).strip().lower() in {"1", "true", "yes"}
        if (
            requested_snapshot_id is None
            and raw_header_pin is not None
            and not raw_header_pin.strip()
            and strict_header
        ):
            raise AgentApiError(
                status_code=410,
                error_code="SNAPSHOT_EXPIRED",
                detail_vi=(
                    "Bản dữ liệu đã ghim không hợp lệ hoặc đã hết hạn. "
                    "Vui lòng tải lại dữ liệu mới nhất."
                ),
                cache_no_store=True,
            )
        raw_pin = requested_snapshot_id or (
            raw_header_pin.strip()
            if raw_header_pin is not None and raw_header_pin.strip()
            else None
        )
        if raw_pin is not None:
            pinned = repo.pin_snapshot(raw_pin, connection=cursor)
            if pinned is None:
                raise AgentApiError(
                    status_code=410,
                    error_code="SNAPSHOT_EXPIRED",
                    detail_vi=(
                        "Bản dữ liệu đã ghim không còn khả dụng hoặc đã hết hạn. "
                        "Vui lòng tải lại dữ liệu mới nhất."
                    ),
                    cache_no_store=True,
                )
            meta = pinned.get_snapshot_metadata(connection=cursor)
        else:
            pinned = repo
            meta = repo.get_snapshot_metadata(connection=cursor)
        snap_raw = meta.get("snapshot_id") if isinstance(meta, dict) else None
        snap_id = str(snap_raw).strip() if snap_raw else ""
        if not snap_id:
            raise AgentApiError(
                status_code=410,
                error_code="SNAPSHOT_EXPIRED",
                detail_vi="Chưa có bản dữ liệu khả dụng để thực hiện điều tra.",
                cache_no_store=True,
            )
        issuers_df = pinned.read_table(
            "issuers",
            columns=["ticker"],
            filters={"ticker": ticker},
            connection=cursor,
        )
        if issuers_df.is_empty():
            raise AgentApiError(
                status_code=404,
                error_code="TICKER_NOT_FOUND",
                detail_vi=f"Không tìm thấy mã chứng khoán {ticker} trong dữ liệu hiện hành.",
            )
        as_of = _parse_as_of_date(
            meta.get("published_at") if isinstance(meta, dict) else None
        )
        return ResolvedSnapshotTicker(snapshot_id=snap_id, as_of_date=as_of)
    finally:
        if cursor is not None:
            cursor.close()


def _can_read_run(run: InvestigationRunRecord, user: AuthenticatedUser) -> bool:
    """Authorize BEFORE returning any run detail (never treats ``requested_by_user_id is None`` as public)."""
    if user.role == UserRole.INTERNAL_OPS:
        return True
    if run.trigger_type == "ALERT_EVENT":
        return True
    return run.requested_by_user_id == user.user_id


def _can_resume_run(run: InvestigationRunRecord, user: AuthenticatedUser) -> bool:
    if user.role == UserRole.INTERNAL_OPS:
        return True
    return run.trigger_type == "ON_DEMAND" and run.requested_by_user_id == user.user_id


def _to_step_item(step: InvestigationStepRecord) -> InvestigationStepItem:
    return InvestigationStepItem(
        step_id=step.step_id,
        step_index=step.step_index,
        node_name=step.node_name,
        tool_name=step.tool_name,
        result_sha256=step.result_sha256,
        result_summary=dict(step.result_summary_json),
        latency_ms=step.latency_ms,
        created_at=step.created_at,
    )


def _to_run_summary(run: InvestigationRunRecord) -> InvestigationSummaryItem:
    return InvestigationSummaryItem(
        run_id=run.run_id,
        ticker=run.ticker,
        snapshot_id=run.snapshot_id,
        as_of_date=run.as_of_date,
        trigger_type=run.trigger_type,
        trigger_event_id=run.trigger_event_id,
        trigger_event_ids=list(run.trigger_event_ids),
        execution_mode=run.execution_mode,
        status=run.status,
        verifier_status=run.verifier_status,
        compliance_passed=run.compliance_passed,
        error_code=run.error_code,
        awaiting_human_expires_at=run.awaiting_human_expires_at,
        created_at=run.created_at,
        updated_at=run.updated_at,
        completed_at=run.completed_at,
    )


def _to_run_detail(
    run: InvestigationRunRecord, steps: list[InvestigationStepRecord]
) -> InvestigationDetailResponse:
    return InvestigationDetailResponse(
        run_id=run.run_id,
        ticker=run.ticker,
        snapshot_id=run.snapshot_id,
        as_of_date=run.as_of_date,
        trigger_type=run.trigger_type,
        trigger_event_id=run.trigger_event_id,
        trigger_event_ids=list(run.trigger_event_ids),
        include_pdf=run.include_pdf,
        hitl_enabled=run.hitl_enabled,
        execution_mode=run.execution_mode,
        status=run.status,
        attempt_count=run.attempt_count,
        max_attempts=run.max_attempts,
        awaiting_human_expires_at=run.awaiting_human_expires_at,
        interrupt_payload=dict(run.interrupt_payload_json)
        if run.interrupt_payload_json is not None
        else None,
        dossier=dict(run.dossier_json) if run.dossier_json is not None else None,
        steps=[_to_step_item(s) for s in steps],
        token_usage=TokenUsageSummary(
            model_id=run.model_id,
            prompt_version=run.prompt_version,
            input_tokens=run.input_tokens,
            output_tokens=run.output_tokens,
            estimated_cost_usd=float(run.estimated_cost_usd),
            elapsed_ms=run.elapsed_ms,
        ),
        verifier_status=run.verifier_status,
        compliance_passed=run.compliance_passed,
        error_code=run.error_code,
        compliance_disclaimer_vi=COMPLIANCE_DISCLAIMER_VI,
        created_at=run.created_at,
        updated_at=run.updated_at,
        completed_at=run.completed_at,
    )


def _to_escalation_item(rec: OpsEscalationRecord) -> OpsEscalationItem:
    return OpsEscalationItem(
        escalation_id=rec.escalation_id,
        run_id=rec.run_id,
        ticker=rec.ticker,
        snapshot_id=rec.snapshot_id,
        approved_by_user_id=rec.approved_by_user_id,
        approved_by_role=rec.approved_by_role,
        category=rec.category,
        summary_vi=rec.summary_vi,
        evidence_refs=list(rec.evidence_refs),
        status=rec.status,
        resolution_note=rec.resolution_note,
        resolved_by_user_id=rec.resolved_by_user_id,
        created_at=rec.created_at,
        updated_at=rec.updated_at,
    )


def _require_agent_role(
    *roles: UserRole,
) -> Callable[[Request], AuthenticatedUser]:
    allowed = frozenset(roles)

    def _dep(request: Request) -> AuthenticatedUser:
        user = require_authenticated_user(request)
        if user.role not in allowed:
            raise AgentApiError(
                status_code=403,
                error_code="ROLE_FORBIDDEN",
                detail_vi="Vai trò hiện tại không có quyền thực hiện thao tác điều tra này.",
            )
        return user

    return _dep


def _require_agent_mutation(
    *roles: UserRole,
) -> Callable[[Request], AuthenticatedUser]:
    """Enforce RBAC BEFORE CSRF so unauthenticated/unauthorized calls return 401/403 cleanly."""
    role_dep = _require_agent_role(*roles)

    def _dep(request: Request) -> AuthenticatedUser:
        user = role_dep(request)
        verify_csrf_request(request)
        return user

    return _dep


def create_agent_router(
    *,
    get_agent_store: Callable[[], ForensicAgentStoreProtocol | None],
    get_app_store: Callable[[], AppStoreProtocol | None] | None = None,
    budget_config: AgentBudgetConfig | None = None,
    snapshot_ticker_resolver: SnapshotTickerResolver | None = None,
) -> "APIRouter":
    """Build standalone FastAPI router for ``/api/v4/agents/*``."""
    from fastapi import APIRouter, Depends, Header, Query, Request, Response

    router = APIRouter(prefix="/api/v4/agents", tags=["v4-forensic-agents"])
    resolve_snap_ticker = (
        snapshot_ticker_resolver or _default_resolve_snapshot_and_ticker
    )

    def _require_store() -> ForensicAgentStoreProtocol:
        store = get_agent_store()
        if store is None:
            raise AgentApiError(
                status_code=503,
                error_code="SERVICE_UNAVAILABLE",
                detail_vi="Dịch vụ điều tra cảnh báo sớm hiện chưa được cấu hình.",
            )
        return store

    def _audit(
        *,
        user: AuthenticatedUser,
        request: Request,
        action: str,
        resource_type: str,
        resource_id: str,
        outcome: str = "SUCCESS",
        metadata: dict[str, object] | None = None,
    ) -> None:
        if get_app_store is None:
            return
        app_store = get_app_store()
        if app_store is None:
            return
        record_audit_event(
            app_store,
            actor_user_id=user.user_id,
            actor_role=user.role.value,
            action=action,
            resource_type=resource_type,
            resource_id=resource_id,
            outcome=outcome,
            client_ip=extract_client_ip(request),
            metadata=metadata,
        )

    analyst_or_ops_read = _require_agent_role(
        UserRole.USER, UserRole.RESEARCHER, UserRole.INTERNAL_OPS
    )
    analyst_or_ops_write = _require_agent_mutation(
        UserRole.USER, UserRole.RESEARCHER, UserRole.INTERNAL_OPS
    )
    ops_only_read = _require_agent_role(UserRole.INTERNAL_OPS)
    ops_only_write = _require_agent_mutation(UserRole.INTERNAL_OPS)

    @router.post(
        "/investigations",
        status_code=202,
        response_model=CreateInvestigationResponse,
    )
    def create_investigation(
        request: Request,
        response: Response,
        body: CreateInvestigationRequest,
        user: AuthenticatedUser = Depends(analyst_or_ops_write),
    ) -> CreateInvestigationResponse:
        store = _require_store()
        resolved = resolve_snap_ticker(request, body.ticker, body.snapshot_id)

        validated_event_id: UUID | None = None
        if body.trigger_event_id is not None:
            ev_ref = store.get_alert_event_ref(body.trigger_event_id)
            if ev_ref is None or ev_ref.ticker.upper() != body.ticker:
                record_agent_enqueue_error("ON_DEMAND", "EVENT_TICKER_MISMATCH")
                raise AgentApiError(
                    status_code=422,
                    error_code="EVENT_TICKER_MISMATCH",
                    detail_vi=(
                        "Sự kiện cảnh báo không tồn tại hoặc không khớp với mã chứng khoán yêu cầu."
                    ),
                )
            validated_event_id = ev_ref.event_id

        base_dedup = compute_on_demand_dedup_key(
            ticker=body.ticker,
            snapshot_id=resolved.snapshot_id,
            validated_event_id=validated_event_id,
            include_pdf=body.include_pdf,
            requested_by_user_id=user.user_id,
            hitl_enabled=body.hitl_enabled,
        )
        existing = store.get_active_run_by_dedup_key(base_dedup)
        effective_dedup = base_dedup
        if body.force_refresh:
            if (
                existing is not None and existing.status not in TERMINAL_RUN_STATUSES
            ) or store.has_active_on_demand_run_for_scope(
                requested_by_user_id=user.user_id,
                ticker=body.ticker,
                snapshot_id=resolved.snapshot_id,
                trigger_event_id=validated_event_id,
                include_pdf=body.include_pdf,
                hitl_enabled=body.hitl_enabled,
            ):
                record_agent_enqueue_error("ON_DEMAND", "FORCE_REFRESH_ACTIVE_RUN")
                raise AgentApiError(
                    status_code=409,
                    error_code="FORCE_REFRESH_ACTIVE_RUN",
                    detail_vi=(
                        "Đã có phiên điều tra đang xử lý cho yêu cầu này. "
                        "Chỉ có thể tạo mới sau khi phiên trước kết thúc."
                    ),
                )
            if existing is not None:
                effective_dedup = compute_on_demand_dedup_key(
                    ticker=body.ticker,
                    snapshot_id=resolved.snapshot_id,
                    validated_event_id=validated_event_id,
                    include_pdf=body.include_pdf,
                    requested_by_user_id=user.user_id,
                    hitl_enabled=body.hitl_enabled,
                    force_refresh_nonce=uuid4().hex,
                )
        elif existing is not None:
            response.status_code = 200
            return CreateInvestigationResponse(
                run_id=existing.run_id,
                ticker=existing.ticker,
                snapshot_id=existing.snapshot_id,
                as_of_date=existing.as_of_date,
                status=existing.status,
                execution_mode=existing.execution_mode,
                cached=True,
                trigger_type=existing.trigger_type,
                created_at=existing.created_at,
            )

        cfg = budget_config or AgentBudgetConfig.from_env()
        budget_mgr = AgentBudgetManager(store, config=cfg)
        run, created, decision = budget_mgr.create_on_demand_run_with_hold(
            ticker=body.ticker,
            snapshot_id=resolved.snapshot_id,
            as_of_date=resolved.as_of_date,
            dedup_key=effective_dedup,
            requested_by_user_id=user.user_id,
            trigger_event_id=validated_event_id,
            include_pdf=body.include_pdf,
            hitl_enabled=body.hitl_enabled,
            enforce_user_quota=True,
        )
        if not decision.allowed or run is None:
            err_code = decision.error_code or "DAILY_BUDGET_EXCEEDED"
            record_agent_enqueue_error("ON_DEMAND", err_code)
            raise AgentApiError(
                status_code=429,
                error_code=err_code,
                detail_vi=decision.detail_vi,
                retry_after_seconds=decision.retry_after_seconds,
            )
        if not created:
            response.status_code = 200
            return CreateInvestigationResponse(
                run_id=run.run_id,
                ticker=run.ticker,
                snapshot_id=run.snapshot_id,
                as_of_date=run.as_of_date,
                status=run.status,
                execution_mode=run.execution_mode,
                cached=True,
                trigger_type=run.trigger_type,
                created_at=run.created_at,
            )

        record_agent_enqueue("ON_DEMAND", run.execution_mode)
        _audit(
            user=user,
            request=request,
            action="AGENT_INVESTIGATION_CREATED",
            resource_type="forensic_run",
            resource_id=str(run.run_id),
            metadata={
                "ticker": run.ticker,
                "include_pdf": run.include_pdf,
                "hitl_enabled": run.hitl_enabled,
                "force_refresh": body.force_refresh,
            },
        )
        return CreateInvestigationResponse(
            run_id=run.run_id,
            ticker=run.ticker,
            snapshot_id=run.snapshot_id,
            as_of_date=run.as_of_date,
            status=run.status,
            execution_mode=run.execution_mode,
            cached=False,
            trigger_type=run.trigger_type,
            created_at=run.created_at,
        )

    @router.get("/investigations", response_model=InvestigationListResponse)
    def list_investigations(
        response: Response,
        ticker: str | None = Query(default=None, max_length=10),
        status: RunStatus | None = Query(default=None),
        trigger_type: TriggerType | None = Query(default=None),
        run_snapshot_id: str | None = Query(default=None, max_length=128),
        trigger_event_id: UUID | None = Query(default=None),
        limit: int = Query(default=20, ge=1, le=100),
        offset: int = Query(default=0, ge=0),
        user: AuthenticatedUser = Depends(analyst_or_ops_read),
    ) -> InvestigationListResponse:
        store = _require_store()
        rows, total = store.list_runs(
            viewer_user_id=user.user_id,
            is_ops=(user.role == UserRole.INTERNAL_OPS),
            ticker=ticker,
            status=status,
            trigger_type=trigger_type,
            run_snapshot_id=run_snapshot_id,
            trigger_event_id=trigger_event_id,
            limit=limit,
            offset=offset,
        )
        response.headers["Cache-Control"] = "private, no-store"
        return InvestigationListResponse(
            items=[_to_run_summary(r) for r in rows],
            total=total,
            limit=limit,
            offset=offset,
        )

    @router.get("/investigations/{run_id}", response_model=InvestigationDetailResponse)
    def get_investigation(
        run_id: UUID,
        response: Response,
        user: AuthenticatedUser = Depends(analyst_or_ops_read),
    ) -> InvestigationDetailResponse:
        store = _require_store()
        run = store.get_run(run_id)
        if run is None or not _can_read_run(run, user):
            raise AgentApiError(
                status_code=404,
                error_code="RUN_NOT_FOUND",
                detail_vi="Không tìm thấy phiên điều tra phân tích.",
            )
        steps = store.list_steps(run.run_id)
        response.headers["Cache-Control"] = "private, no-store"
        return _to_run_detail(run, steps)

    @router.get("/investigations/{run_id}/stream")
    def stream_investigation(
        run_id: UUID,
        request: Request,
        after_step: int | None = Query(default=None, ge=0),
        user: AuthenticatedUser = Depends(analyst_or_ops_read),
    ) -> Response:
        from finintel.agents._sse_stream import build_investigation_sse_response

        store = _require_store()
        run = store.get_run(run_id)
        if run is None or not _can_read_run(run, user):
            raise AgentApiError(
                status_code=404,
                error_code="RUN_NOT_FOUND",
                detail_vi="Không tìm thấy phiên điều tra phân tích.",
            )
        return build_investigation_sse_response(
            request=request,
            run_id=run.run_id,
            store=store,
            render_detail_fn=_to_run_detail,
            after_step=after_step,
        )

    @router.post(
        "/investigations/{run_id}/resume",
        status_code=202,
        response_model=ResumeInvestigationResponse,
    )
    def resume_investigation(
        run_id: UUID,
        request: Request,
        response: Response,
        body: ResumeInvestigationRequest,
        idempotency_key: str = Header(
            ..., alias="Idempotency-Key", min_length=1, max_length=128
        ),
        user: AuthenticatedUser = Depends(analyst_or_ops_write),
    ) -> ResumeInvestigationResponse:
        clean_key = idempotency_key.strip()
        if not clean_key:
            raise AgentApiError(
                status_code=422,
                error_code="IDEMPOTENCY_CONFLICT",
                detail_vi="Thiếu khóa Idempotency-Key hợp lệ cho yêu cầu tiếp tục phiên.",
            )
        store = _require_store()
        run = store.get_run(run_id)
        if run is None or not _can_resume_run(run, user):
            raise AgentApiError(
                status_code=404,
                error_code="RUN_NOT_FOUND",
                detail_vi="Không tìm thấy phiên điều tra phân tích.",
            )
        if body.approve_ops_qa_ticket and user.role != UserRole.INTERNAL_OPS:
            raise AgentApiError(
                status_code=403,
                error_code="ROLE_FORBIDDEN",
                detail_vi="Chỉ quản trị vận hành mới có quyền phê duyệt chuyển cấp QA.",
            )
        sanitized_stress_overrides: dict[str, Any] | None = None
        if body.stress_overrides is not None:
            if scan_compliance_text(
                body.stress_overrides.scenario_name,
                field_path="stress_overrides.scenario_name",
            ):
                raise AgentApiError(
                    status_code=422,
                    error_code="COMPLIANCE_VIOLATION",
                    detail_vi=(
                        "Tên kịch bản chứa cụm từ bị cấm theo Nghị định 88/2014 hoặc Luật 56/2024."
                    ),
                )
            sanitized_stress_overrides = body.stress_overrides.model_dump(mode="json")
            sanitized_stress_overrides["scenario_name"] = sanitize_user_facing_text_vi(
                body.stress_overrides.scenario_name,
                fallback="Kịch bản kiểm định sức chịu đựng",
            )

        resume_payload: dict[str, Any] = {
            "action": body.action,
            "stress_overrides": sanitized_stress_overrides,
            "approve_ops_qa_ticket": bool(body.approve_ops_qa_ticket),
            "resumed_by_user_id": str(user.user_id),
            "resumed_by_role": user.role.value,
        }
        result = store.submit_human_resume(
            run_id=run_id,
            action=body.action,
            idempotency_key=clean_key,
            resume_payload=resume_payload,
        )
        if result.outcome == "NOT_FOUND" or result.run is None:
            raise AgentApiError(
                status_code=404,
                error_code="RUN_NOT_FOUND",
                detail_vi="Không tìm thấy phiên điều tra phân tích.",
            )
        if result.outcome == "IDEMPOTENCY_CONFLICT":
            raise AgentApiError(
                status_code=409,
                error_code="IDEMPOTENCY_CONFLICT",
                detail_vi="Khóa Idempotency-Key đã được dùng với nội dung yêu cầu khác.",
            )
        if result.outcome == "NOT_AWAITING_HUMAN":
            raise AgentApiError(
                status_code=409,
                error_code="RUN_NOT_AWAITING_HUMAN",
                detail_vi="Phiên điều tra hiện không ở trạng thái chờ phê duyệt.",
            )
        if result.outcome == "IDEMPOTENT_REPLAY":
            response.status_code = 200
            return ResumeInvestigationResponse(
                run_id=result.run.run_id,
                status=result.run.status,
                action=body.action,
                idempotent_replay=True,
                updated_at=result.run.updated_at,
                completed_at=result.run.completed_at,
            )
        if result.outcome == "CANCELLED":
            response.status_code = 200
            _audit(
                user=user,
                request=request,
                action="AGENT_INVESTIGATION_CANCELLED",
                resource_type="forensic_run",
                resource_id=str(result.run.run_id),
                metadata={"action": "CANCEL"},
            )
            return ResumeInvestigationResponse(
                run_id=result.run.run_id,
                status=result.run.status,
                action=body.action,
                idempotent_replay=False,
                updated_at=result.run.updated_at,
                completed_at=result.run.completed_at,
            )

        _audit(
            user=user,
            request=request,
            action="AGENT_INVESTIGATION_RESUMED",
            resource_type="forensic_run",
            resource_id=str(result.run.run_id),
            metadata={
                "action": body.action,
                "approve_ops_qa_ticket": bool(body.approve_ops_qa_ticket),
            },
        )
        return ResumeInvestigationResponse(
            run_id=result.run.run_id,
            status=result.run.status,
            action=body.action,
            idempotent_replay=False,
            updated_at=result.run.updated_at,
            completed_at=result.run.completed_at,
        )

    @router.get("/escalations", response_model=OpsEscalationListResponse)
    def list_escalations(
        response: Response,
        status: EscalationStatus | None = Query(default=None),
        ticker: str | None = Query(default=None, max_length=10),
        limit: int = Query(default=20, ge=1, le=100),
        offset: int = Query(default=0, ge=0),
        _user: AuthenticatedUser = Depends(ops_only_read),
    ) -> OpsEscalationListResponse:
        store = _require_store()
        rows, total = store.list_escalations(
            status=status, ticker=ticker, limit=limit, offset=offset
        )
        response.headers["Cache-Control"] = "private, no-store"
        return OpsEscalationListResponse(
            items=[_to_escalation_item(r) for r in rows],
            total=total,
            limit=limit,
            offset=offset,
        )

    @router.patch("/escalations/{escalation_id}", response_model=OpsEscalationItem)
    def patch_escalation(
        escalation_id: UUID,
        request: Request,
        body: PatchEscalationRequest,
        user: AuthenticatedUser = Depends(ops_only_write),
    ) -> OpsEscalationItem:
        store = _require_store()
        clean_note: str | None = body.resolution_note
        if clean_note is not None:
            violations = scan_compliance_text(clean_note, field_path="resolution_note")
            if violations:
                raise AgentApiError(
                    status_code=422,
                    error_code="COMPLIANCE_VIOLATION",
                    detail_vi=(
                        "Ghi chú xử lý chứa cụm từ không phù hợp quy định công bố thông tin."
                    ),
                )
            clean_note = sanitize_user_facing_text_vi(clean_note, fallback="") or None

        updated = store.patch_escalation(
            escalation_id=escalation_id,
            status=body.status,
            resolution_note=clean_note,
            resolved_by_user_id=user.user_id,
        )
        if updated is None:
            raise AgentApiError(
                status_code=404,
                error_code="ESCALATION_NOT_FOUND",
                detail_vi="Không tìm thấy mục chuyển cấp vận hành tương ứng.",
            )
        _audit(
            user=user,
            request=request,
            action="AGENT_ESCALATION_UPDATED",
            resource_type="forensic_escalation",
            resource_id=str(updated.escalation_id),
            metadata={"status": updated.status, "ticker": updated.ticker},
        )
        return _to_escalation_item(updated)

    return router


def mount_agent_router(
    api: "FastAPI",
    *,
    agent_store: ForensicAgentStoreProtocol | None = None,
    budget_config: AgentBudgetConfig | None = None,
    snapshot_ticker_resolver: SnapshotTickerResolver | None = None,
) -> None:
    """Mount ``/api/v4/agents/*`` lazily sharing ``finintel_app`` store state."""
    lock = threading.Lock()
    if agent_store is not None:
        api.state._forensic_agent_store = agent_store

    def _resolve_app_store() -> AppStoreProtocol | None:
        resolver = getattr(api.state, "_resolve_app_store", None)
        if callable(resolver):
            return cast(AppStoreProtocol | None, resolver())
        return cast(AppStoreProtocol | None, getattr(api.state, "_app_store", None))

    def _resolve_forensic_agent_store() -> ForensicAgentStoreProtocol | None:
        existing = getattr(api.state, "_forensic_agent_store", None)
        if existing is not None:
            return cast(ForensicAgentStoreProtocol, existing)
        with lock:
            existing = getattr(api.state, "_forensic_agent_store", None)
            if existing is not None:
                return cast(ForensicAgentStoreProtocol, existing)
            app_store = _resolve_app_store()
            if isinstance(app_store, InMemoryAppStore):
                mem = InMemoryForensicAgentStore(app_store=app_store)
                api.state._forensic_agent_store = mem
                return mem
            from finintel.auth._pg_store import resolve_app_pg_dsn

            dsn = resolve_app_pg_dsn()
            if not dsn:
                return None
            from finintel.agents._pg_store import PostgresForensicAgentStore

            pg = PostgresForensicAgentStore(dsn=dsn)
            api.state._forensic_agent_store = pg
            return pg

    def _erase_forensic_for_user(user_id: UUID) -> None:
        store = _resolve_forensic_agent_store()
        if store is not None:
            store.erase_for_user(user_id)

    api.state._resolve_forensic_agent_store = _resolve_forensic_agent_store
    callbacks = list(getattr(api.state, "_on_user_erased_callbacks", ()))
    callbacks.append(_erase_forensic_for_user)
    api.state._on_user_erased_callbacks = callbacks
    register_agent_error_handler(api)
    api.include_router(
        create_agent_router(
            get_agent_store=_resolve_forensic_agent_store,
            get_app_store=_resolve_app_store,
            budget_config=budget_config,
            snapshot_ticker_resolver=snapshot_ticker_resolver,
        )
    )


__all__ = [
    "AgentApiError",
    "ResolvedSnapshotTicker",
    "create_agent_router",
    "mount_agent_router",
    "register_agent_error_handler",
]
