"""Open Research API endpoints (``/api/v3/open/*``) gated by X-API-Key and license flag."""

from collections.abc import Callable
from datetime import date
import hashlib
import json
import threading
from typing import TYPE_CHECKING, Any

from finintel.api_gateway.keys import ApiGatewayStoreProtocol
from finintel.api_gateway.middleware import (
    DERIVED_RISK_LICENSE_SCOPE,
    RAW_REDISTRIBUTION_LICENSE_SCOPE,
    ApiKeyContext,
    apply_api_headers,
    build_api_key_dependency,
    build_snapshot_etag,
    matches_if_none_match,
    record_open_api_hit,
)
from finintel.api_gateway.rate_limiter import SlidingWindowRateLimiter
from finintel.domain.compliance import COMPLIANCE_DISCLAIMER_VI

if TYPE_CHECKING:
    from fastapi import APIRouter

    from finintel.auth._store import AppStoreProtocol

_TICKER_PATTERN = r"^[A-Za-z0-9]{1,10}$"


def _extract_snap_id(meta: dict[str, Any] | Any) -> str | None:
    if isinstance(meta, dict):
        val = meta.get("snapshot_id")
        return str(val) if isinstance(val, str) and val else None
    return None


def _build_resource_etag(snap_id: str | None, resource_key: str) -> str | None:
    if not snap_id:
        return None
    digest = hashlib.sha256(resource_key.encode("utf-8")).hexdigest()[:12]
    return build_snapshot_etag(f"{snap_id}:{digest}")


def create_open_research_router(
    *,
    get_store: Callable[[], ApiGatewayStoreProtocol | None],
    get_limiter: Callable[[], SlidingWindowRateLimiter],
    get_app_store: Callable[[], "AppStoreProtocol | None"] | None = None,
) -> "APIRouter":
    """Build ``/api/v3/open/*`` router enforcing X-API-Key, rate limit, and raw data gate."""
    import polars as pl
    from fastapi import (
        APIRouter,
        Depends,
        Header,
        HTTPException,
        Query,
        Request,
        Response,
    )
    from fastapi import Path as PathParam

    from finintel.analytics.stress_test import (
        StressScenario,
        simulate_financial_stress,
        summarize_stress_by_sector,
    )
    from finintel.api_gateway._http_models import (
        OpenDerivedRiskResponse,
        OpenRawStatementsResponse,
        OpenScreenerResponse,
        OpenStressTestRequest,
        OpenStressTestResponse,
    )
    from finintel.auth.dependencies import UserRole
    from finintel.quota.guard import (
        QuotaBackendUnavailableError,
        QuotaExceededError,
        QuotaGuard,
        QuotaReceipt,
    )
    from finintel.quota.router import resolve_quota_guard_from_app
    from finintel.serving._api_helpers import _frame_to_records
    from finintel.serving.cache import ValkeyResponseCache, build_snapshot_cache_key
    from finintel.serving.dependencies import (
        get_db_cursor,
        get_query_service,
        get_response_cache,
        get_stress_semaphore,
    )
    from finintel.serving.freshness import (
        build_composite_cache_token,
        resolve_serving_data_root,
    )
    from finintel.serving.queries import (
        DashboardQueryService,
        Exchange,
        PeriodType,
        PeriodView,
        RiskTier,
        StatementScope,
    )
    from finintel.serving.queries._guards import apply_d8_ratio_guards

    router = APIRouter(prefix="/api/v3/open", tags=["v3-open-research-api"])

    def _resolve_composite_token(
        snap_id: str | None, service: DashboardQueryService
    ) -> str | None:
        data_root = resolve_serving_data_root(
            getattr(service.repository, "_source", None)
        )
        return build_composite_cache_token(snap_id, data_root) or snap_id

    def _consume_open_api_quota(
        request: Request, response: Response, ctx: ApiKeyContext
    ) -> tuple[QuotaGuard, QuotaReceipt]:
        app_store = get_app_store() if get_app_store is not None else None
        owner = (
            app_store.get_user_by_id(ctx.key.user_id) if app_store is not None else None
        )
        role = owner.role if owner is not None else UserRole.RESEARCHER
        q_guard = resolve_quota_guard_from_app(request.app)
        try:
            q_receipt = q_guard.enforce_and_consume_for_subject(
                user_id=ctx.key.user_id,
                role=role,
                meter="api_call",
            )
        except QuotaExceededError as exc:
            raise HTTPException(
                status_code=429, detail=exc.detail, headers=exc.headers
            ) from None
        except QuotaBackendUnavailableError as exc:
            raise HTTPException(status_code=503, detail=exc.detail) from None
        if q_receipt.limit is not None and q_receipt.remaining is not None:
            response.headers["X-Quota-Limit"] = str(q_receipt.limit)
            response.headers["X-Quota-Remaining"] = str(q_receipt.remaining)
            response.headers["X-Quota-Reset"] = q_receipt.reset_at.isoformat()
        return q_guard, q_receipt

    require_derived_key = build_api_key_dependency(
        get_store=get_store,
        get_limiter=get_limiter,
        get_app_store=get_app_store,
        required_scope=DERIVED_RISK_LICENSE_SCOPE,
        requires_raw_redistribution=False,
    )
    require_raw_key = build_api_key_dependency(
        get_store=get_store,
        get_limiter=get_limiter,
        get_app_store=get_app_store,
        required_scope=RAW_REDISTRIBUTION_LICENSE_SCOPE,
        requires_raw_redistribution=True,
    )

    @router.get(
        "/companies/{ticker}/risk",
        response_model=OpenDerivedRiskResponse,
    )
    def get_open_company_risk(
        request: Request,
        response: Response,
        ticker: str = PathParam(..., pattern=_TICKER_PATTERN),
        statement_scope: StatementScope = Query("CONSOLIDATED"),
        period_view: PeriodView = Query("TTM"),
        if_none_match: str | None = Header(default=None, alias="If-None-Match"),
        ctx: ApiKeyContext = Depends(require_derived_key),
        cursor: Any = Depends(get_db_cursor),
        service: DashboardQueryService = Depends(get_query_service),
    ) -> OpenDerivedRiskResponse | Response:
        clean_ticker = ticker.strip().upper()
        with service.repository.snapshot_session(connection=cursor) as pinned:
            meta = pinned.get_snapshot_metadata(connection=cursor)
            snap_id = _extract_snap_id(meta)
            composite_token = _resolve_composite_token(snap_id, service)
            try:
                profile = DashboardQueryService(pinned).get_company_profile(
                    clean_ticker,
                    statement_scope=statement_scope,
                    period_view=period_view,
                    connection=cursor,
                )
            except LookupError as exc:
                raise HTTPException(status_code=404, detail=str(exc)) from None
            etag = _build_resource_etag(
                composite_token,
                f"risk:{clean_ticker}:{statement_scope}:{period_view}",
            )
            if matches_if_none_match(if_none_match, etag):
                record_open_api_hit(
                    get_store(),
                    ctx,
                    endpoint="/api/v3/open/companies/{ticker}/risk",
                    status_code=304,
                    cache_hit=True,
                )
                return Response(
                    status_code=304,
                    headers=ctx.headers(snapshot_id=snap_id, etag=etag),
                )

        _consume_open_api_quota(request, response, ctx)
        apply_api_headers(response, ctx, snapshot_id=snap_id, etag=etag)
        record_open_api_hit(
            get_store(),
            ctx,
            endpoint="/api/v3/open/companies/{ticker}/risk",
            status_code=200,
        )
        return OpenDerivedRiskResponse(
            snapshot_id=snap_id,
            license_scope=DERIVED_RISK_LICENSE_SCOPE,
            ticker=profile.ticker,
            company_name_vn=profile.company_name_vn or profile.ticker,
            accounting_regime=profile.accounting_regime,
            statement_scope=profile.statement_scope,
            period_view=profile.period_view,
            latest_taxonomy_version=profile.latest_taxonomy_version,
            latest_quality_status=profile.latest_quality_status,
            ml_scores=_frame_to_records(profile.ml_scores),
            red_flags=_frame_to_records(profile.red_flags),
            ratios=_frame_to_records(apply_d8_ratio_guards(profile.ratios_table)),
            disclaimer_vi=COMPLIANCE_DISCLAIMER_VI,
        )

    @router.get("/screener", response_model=OpenScreenerResponse)
    def get_open_screener(
        request: Request,
        response: Response,
        statement_scope: StatementScope = Query("CONSOLIDATED"),
        period_type: PeriodType = Query("QUARTER"),
        period_end_date: date | None = Query(default=None),
        exchange: Exchange | None = Query(default=None),
        risk_tier: RiskTier | None = Query(default=None),
        limit: int = Query(50, ge=1, le=200),
        offset: int = Query(0, ge=0),
        if_none_match: str | None = Header(default=None, alias="If-None-Match"),
        ctx: ApiKeyContext = Depends(require_derived_key),
        cursor: Any = Depends(get_db_cursor),
        service: DashboardQueryService = Depends(get_query_service),
    ) -> OpenScreenerResponse | Response:
        with service.repository.snapshot_session(connection=cursor) as pinned:
            meta = pinned.get_snapshot_metadata(connection=cursor)
            snap_id = _extract_snap_id(meta)
            composite_token = _resolve_composite_token(snap_id, service)
            etag = _build_resource_etag(
                composite_token,
                f"screener:{statement_scope}:{period_type}:{period_end_date}:{exchange}:{risk_tier}:{limit}:{offset}",
            )
            if matches_if_none_match(if_none_match, etag):
                record_open_api_hit(
                    get_store(),
                    ctx,
                    endpoint="/api/v3/open/screener",
                    status_code=304,
                    cache_hit=True,
                )
                return Response(
                    status_code=304,
                    headers=ctx.headers(snapshot_id=snap_id, etag=etag),
                )
            q_guard, q_receipt = _consume_open_api_quota(request, response, ctx)
            try:
                page_df, total = DashboardQueryService(pinned).screen_market(
                    period_type=period_type,
                    period_end_date=period_end_date,
                    statement_scope=statement_scope,
                    exchange=exchange,
                    risk_tier=risk_tier,
                    limit=limit,
                    offset=offset,
                    connection=cursor,
                )
            except Exception:
                q_guard.refund(q_receipt)
                raise
            resolved_end = period_end_date
            if resolved_end is None and not page_df.is_empty():
                first = page_df["period_end_date"][0]
                if isinstance(first, date):
                    resolved_end = first

        apply_api_headers(response, ctx, snapshot_id=snap_id, etag=etag)
        record_open_api_hit(
            get_store(),
            ctx,
            endpoint="/api/v3/open/screener",
            status_code=200,
        )
        return OpenScreenerResponse(
            snapshot_id=snap_id,
            license_scope=DERIVED_RISK_LICENSE_SCOPE,
            statement_scope=statement_scope,
            period_type=period_type,
            period_end_date=resolved_end,
            total=total,
            limit=limit,
            offset=offset,
            items=_frame_to_records(apply_d8_ratio_guards(page_df)),
            disclaimer_vi=COMPLIANCE_DISCLAIMER_VI,
        )

    @router.post("/stress-test", response_model=OpenStressTestResponse)
    def post_open_stress_test(
        request: Request,
        body: OpenStressTestRequest,
        response: Response,
        if_none_match: str | None = Header(default=None, alias="If-None-Match"),
        ctx: ApiKeyContext = Depends(require_derived_key),
        cursor: Any = Depends(get_db_cursor),
        service: DashboardQueryService = Depends(get_query_service),
        sem_cfg: tuple[threading.Semaphore, float] = Depends(get_stress_semaphore),
        cache: ValkeyResponseCache = Depends(get_response_cache),
    ) -> OpenStressTestResponse | Response:
        semaphore, sem_timeout = sem_cfg
        already_held = bool(getattr(request.state, "_stress_permit_held", False))
        if not already_held and not semaphore.acquire(timeout=sem_timeout):
            raise HTTPException(
                status_code=503,
                detail="Stress-test simulator is busy; please retry shortly.",
                headers={"Retry-After": "1"},
            )
        try:
            canon_params: dict[str, Any] = {
                "scenario_name": body.scenario_name,
                "statement_scope": body.statement_scope,
                "period_type": body.period_type,
                "period_end_date": (
                    body.period_end_date.isoformat()
                    if body.period_end_date is not None
                    else None
                ),
                "tickers": (
                    sorted({t.strip().upper() for t in body.tickers if t.strip()})
                    if body.tickers
                    else None
                ),
                "interest_rate_shock_bps": body.interest_rate_shock_bps,
                "revenue_shock_pct": body.revenue_shock_pct,
                "gross_margin_shock_pp": body.gross_margin_shock_pp,
                "dso_shock_days": body.dso_shock_days,
                "dio_shock_days": body.dio_shock_days,
                "fx_depreciation_pct": body.fx_depreciation_pct,
                "floating_debt_ratio": body.floating_debt_ratio,
            }
            canon_key_text = json.dumps(
                canon_params, sort_keys=True, separators=(",", ":")
            )
            with service.repository.snapshot_session(connection=cursor) as pinned:
                meta = pinned.get_snapshot_metadata(connection=cursor)
                snap_id = _extract_snap_id(meta)
                composite_token = _resolve_composite_token(snap_id, service)
                etag = _build_resource_etag(
                    composite_token, f"open_stress:{canon_key_text}"
                )
                if matches_if_none_match(if_none_match, etag):
                    record_open_api_hit(
                        get_store(),
                        ctx,
                        endpoint="/api/v3/open/stress-test",
                        status_code=304,
                        cache_hit=True,
                    )
                    return Response(
                        status_code=304,
                        headers={
                            **ctx.headers(snapshot_id=snap_id, etag=etag),
                            "Cache-Control": "private, no-store",
                        },
                    )

                cache_key = (
                    build_snapshot_cache_key(
                        composite_token, "v3/open/stress-test", canon_params
                    )
                    if cache.enabled and composite_token is not None
                    else None
                )
                if cache_key is not None:
                    cached_bytes = cache.get_bytes(cache_key)
                    if cached_bytes is not None:
                        record_open_api_hit(
                            get_store(),
                            ctx,
                            endpoint="/api/v3/open/stress-test",
                            status_code=200,
                            cache_hit=True,
                        )
                        return Response(
                            content=cached_bytes,
                            media_type="application/json",
                            headers={
                                **ctx.headers(snapshot_id=snap_id, etag=etag),
                                "Cache-Control": "private, no-store",
                                "X-Cache": "HIT",
                            },
                        )

                q_guard, q_receipt = _consume_open_api_quota(request, response, ctx)
                try:
                    inputs_df = DashboardQueryService(
                        pinned
                    ).get_stress_test_snapshot_inputs(
                        statement_scope=body.statement_scope,
                        period_type=body.period_type,
                        period_end_date=body.period_end_date,
                        tickers=body.tickers,
                        connection=cursor,
                    )
                except Exception:
                    q_guard.refund(q_receipt)
                    raise

            apply_api_headers(response, ctx, snapshot_id=snap_id, etag=etag)
            response.headers["Cache-Control"] = "private, no-store"
            scenario = StressScenario(
                name=body.scenario_name,
                interest_rate_shock_bps=body.interest_rate_shock_bps,
                revenue_shock_pct=body.revenue_shock_pct,
                gross_margin_shock_pp=body.gross_margin_shock_pp,
                dso_shock_days=body.dso_shock_days,
                dio_shock_days=body.dio_shock_days,
                fx_depreciation_pct=body.fx_depreciation_pct,
                floating_debt_ratio=body.floating_debt_ratio,
            )
            try:
                if inputs_df.is_empty():
                    out_model = OpenStressTestResponse(
                        snapshot_id=snap_id,
                        license_scope=DERIVED_RISK_LICENSE_SCOPE,
                        scenario_name=scenario.name,
                        statement_scope=body.statement_scope,
                        period_type=body.period_type,
                        period_end_date=body.period_end_date,
                        issuers_stressed=0,
                        newly_distressed_count=0,
                        sectors=[],
                        issuers=[],
                        disclaimer_vi=COMPLIANCE_DISCLAIMER_VI,
                    )
                else:
                    stressed_df = simulate_financial_stress(inputs_df, scenario)
                    guarded_df = apply_d8_ratio_guards(stressed_df)
                    sector_df = summarize_stress_by_sector(stressed_df)
                    newly_distressed = (
                        int(
                            guarded_df.filter(
                                pl.col("newly_distressed_under_shock")
                                .eq(True)
                                .fill_null(False)
                            ).height
                        )
                        if "newly_distressed_under_shock" in guarded_df.columns
                        else 0
                    )
                    resolved_end = inputs_df["period_end_date"][0]
                    out_model = OpenStressTestResponse(
                        snapshot_id=snap_id,
                        license_scope=DERIVED_RISK_LICENSE_SCOPE,
                        scenario_name=scenario.name,
                        statement_scope=body.statement_scope,
                        period_type=body.period_type,
                        period_end_date=(
                            resolved_end if isinstance(resolved_end, date) else None
                        ),
                        issuers_stressed=guarded_df.height,
                        newly_distressed_count=newly_distressed,
                        sectors=_frame_to_records(sector_df),
                        issuers=_frame_to_records(guarded_df.head(100)),
                        disclaimer_vi=COMPLIANCE_DISCLAIMER_VI,
                    )
            except Exception:
                q_guard.refund(q_receipt)
                raise

            record_open_api_hit(
                get_store(), ctx, endpoint="/api/v3/open/stress-test", status_code=200
            )
            if cache_key is not None and cache.enabled:
                try:
                    raw = out_model.model_dump_json().encode("utf-8")
                    cache.set_bytes(cache_key, raw)
                    response.headers["X-Cache"] = "MISS"
                except Exception:
                    pass
            return out_model
        finally:
            if not already_held:
                semaphore.release()

    @router.get(
        "/companies/{ticker}/statements",
        response_model=OpenRawStatementsResponse,
    )
    def get_open_raw_statements(
        request: Request,
        response: Response,
        ticker: str = PathParam(..., pattern=_TICKER_PATTERN),
        statement_type: str = Query("INCOME_STATEMENT"),
        statement_scope: StatementScope = Query("CONSOLIDATED"),
        period_type: PeriodType = Query("QUARTER"),
        periods_limit: int = Query(8, ge=1, le=20),
        ctx: ApiKeyContext = Depends(require_raw_key),
        cursor: Any = Depends(get_db_cursor),
        service: DashboardQueryService = Depends(get_query_service),
    ) -> OpenRawStatementsResponse:
        clean_ticker = ticker.strip().upper()
        with service.repository.snapshot_session(connection=cursor) as pinned:
            meta = pinned.get_snapshot_metadata(connection=cursor)
            snap_id = _extract_snap_id(meta)
            composite_token = _resolve_composite_token(snap_id, service)
            etag = _build_resource_etag(
                composite_token,
                f"statements:{clean_ticker}:{statement_type}:{statement_scope}:{period_type}:{periods_limit}",
            )
            try:
                issuer_id, periods, rows = DashboardQueryService(
                    pinned
                ).get_company_statements(
                    clean_ticker,
                    statement_type=statement_type,
                    statement_scope=statement_scope,
                    period_type=period_type,
                    periods_limit=periods_limit,
                    connection=cursor,
                )
            except LookupError as exc:
                raise HTTPException(status_code=404, detail=str(exc)) from None

        _consume_open_api_quota(request, response, ctx)
        apply_api_headers(
            response,
            ctx,
            snapshot_id=snap_id,
            etag=etag,
            license_scope=RAW_REDISTRIBUTION_LICENSE_SCOPE,
        )
        record_open_api_hit(
            get_store(),
            ctx,
            endpoint="/api/v3/open/companies/{ticker}/statements",
            status_code=200,
        )
        return OpenRawStatementsResponse(
            snapshot_id=snap_id,
            license_scope=RAW_REDISTRIBUTION_LICENSE_SCOPE,
            ticker=clean_ticker,
            issuer_id=issuer_id,
            statement_type=statement_type,
            statement_scope=statement_scope,
            period_type=period_type,
            periods=periods,
            rows=rows,
        )

    return router


__all__ = ["create_open_research_router"]
