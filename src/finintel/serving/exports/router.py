"""FastAPI router for V3 multi-sheet Excel (.xlsx) exports with snapshot lineage headers.

Verified Sources:
- spec/v3/SPEC-v3-export-and-tearsheet.md (§4, §5.1)
- FastAPI Official Documentation (``APIRouter``, ``Response``, ``Path``, ``Query``):
  https://fastapi.tiangolo.com/tutorial/bigger-applications/
"""

from __future__ import annotations

import os
import threading
from datetime import date
from typing import Any

import duckdb
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi import Path as PathParam

from finintel.api_gateway.middleware import is_raw_redistribution_enabled
from finintel.auth.dependencies import AuthenticatedUser, require_authenticated_user
from finintel.quota.guard import QuotaBackendUnavailableError, QuotaExceededError
from finintel.quota.router import resolve_quota_guard_from_app
from finintel.serving._api_helpers import _extract_snapshot_id
from finintel.serving.dependencies import get_db_cursor, get_query_service
from finintel.serving.dictionary import StatementType
from finintel.serving.exports.excel_builder import (
    MAX_SCREENER_EXPORT_ROWS,
    CompanyExportPayload,
    CompanyStatementExportSection,
    ScreenerExportPayload,
    build_company_workbook_bytes,
    build_screener_workbook_bytes,
    build_short_snapshot_id,
    sanitize_filename_token,
)
from finintel.serving.queries import (
    AltmanZone,
    BeneishFlag,
    DashboardQueryService,
    Exchange,
    PeriodType,
    PeriodView,
    RiskTier,
    StatementScope,
)
from finintel.serving.queries.company import RATIO_LINEAGE_CATALOG
from finintel.serving.routers.screener_v3 import ScreenerExtendedQueryParams
from finintel.serving.schemas import ScreenerSortField, SortDirection

XLSX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
_EXPORT_CACHE_CONTROL = "private, max-age=300"
_TICKER_PATTERN = r"^[A-Za-z0-9]{1,10}$"
_ICB_CODE_PATTERN = r"^[A-Za-z0-9_-]{1,64}$"
_STATEMENT_ORDER: tuple[StatementType, ...] = (
    "BALANCE_SHEET",
    "INCOME_STATEMENT",
    "CASH_FLOW",
)
DEFAULT_EXPORT_MAX_CONCURRENCY = 2
DEFAULT_EXPORT_SEMAPHORE_TIMEOUT = 2.0


def _resolve_export_max_concurrency() -> int:
    raw = os.getenv("FININTEL_EXPORT_MAX_CONCURRENCY", "").strip()
    if not raw:
        return DEFAULT_EXPORT_MAX_CONCURRENCY
    try:
        return max(1, int(raw))
    except ValueError:
        return DEFAULT_EXPORT_MAX_CONCURRENCY


def _resolve_export_semaphore_timeout() -> float:
    raw = os.getenv("FININTEL_EXPORT_SEMAPHORE_TIMEOUT", "").strip()
    if not raw:
        return DEFAULT_EXPORT_SEMAPHORE_TIMEOUT
    try:
        return max(0.05, float(raw))
    except ValueError:
        return DEFAULT_EXPORT_SEMAPHORE_TIMEOUT


def _get_export_semaphore(app: Any) -> tuple[threading.Semaphore, float]:
    state = getattr(app, "state", None)
    sem = getattr(state, "_export_semaphore", None) if state is not None else None
    if not isinstance(sem, threading.Semaphore):
        sem = threading.Semaphore(_resolve_export_max_concurrency())
        if state is not None:
            state._export_semaphore = sem
    timeout = float(
        getattr(state, "_export_semaphore_timeout", _resolve_export_semaphore_timeout())
        if state is not None
        else _resolve_export_semaphore_timeout()
    )
    return sem, timeout


def _acquire_export_slot(app: Any) -> threading.Semaphore:
    sem, timeout = _get_export_semaphore(app)
    if not sem.acquire(timeout=timeout):
        raise HTTPException(
            status_code=503,
            detail="Dịch vụ xuất báo cáo Excel đang bận; vui lòng thử lại sau.",
            headers={"Retry-After": "2"},
        )
    return sem


def _apply_quota_headers(headers: dict[str, str], receipt: Any) -> None:
    if receipt.limit is not None and receipt.remaining is not None:
        headers["X-Quota-Limit"] = str(receipt.limit)
        headers["X-Quota-Remaining"] = str(receipt.remaining)
        headers["X-Quota-Reset"] = receipt.reset_at.isoformat()


def _read_issuer_export_meta(
    pinned: Any, ticker: str, cursor: duckdb.DuckDBPyConnection
) -> tuple[str | None, str | None, str | None]:
    try:
        cols = pinned.get_table_columns("issuers.parquet", connection=cursor)
    except FileNotFoundError:
        return None, None, None
    if not cols:
        return None, None, None
    wanted = [
        c for c in ("exchange", "icb_name_level2", "icb_name_level3") if c in cols
    ]
    if not wanted:
        return None, None, None
    frame = pinned.read_table(
        "issuers.parquet",
        columns=wanted,
        filters={"ticker": ticker},
        connection=cursor,
    )
    if frame.is_empty():
        return None, None, None
    row = frame.row(0, named=True)
    ex = str(row["exchange"]) if row.get("exchange") is not None else None
    icb2 = (
        str(row["icb_name_level2"]) if row.get("icb_name_level2") is not None else None
    )
    icb3 = (
        str(row["icb_name_level3"]) if row.get("icb_name_level3") is not None else None
    )
    return ex, icb2, icb3


def create_exports_router() -> APIRouter:
    """Build the ``/api/v3/exports/*`` FastAPI router."""
    router = APIRouter(prefix="/api/v3/exports", tags=["v3-exports"])

    @router.get(
        "/companies/{ticker}.xlsx",
        responses={
            200: {
                "content": {XLSX_MEDIA_TYPE: {}},
                "description": (
                    "3-sheet quantitative risk workbook (.xlsx) by default "
                    "(4-sheet including VAS statements when FININTEL_ENABLE_RAW_REDISTRIBUTION=true)."
                ),
            },
            401: {"description": "Authentication required for Excel export."},
            404: {"description": "Ticker not found in active snapshot."},
            429: {"description": "Daily Excel export quota exceeded."},
            503: {"description": "Export concurrency bulkhead saturated."},
        },
    )
    def export_company_xlsx(
        request: Request,
        ticker: str = PathParam(..., pattern=_TICKER_PATTERN),
        statement_scope: StatementScope = Query("CONSOLIDATED"),
        period_type: PeriodType = Query("QUARTER"),
        periods_limit: int = Query(20, ge=1, le=20),
        period_end_date: date | None = Query(None),
        user: AuthenticatedUser = Depends(require_authenticated_user),
        cursor: duckdb.DuckDBPyConnection = Depends(get_db_cursor),
        service: DashboardQueryService = Depends(get_query_service),
    ) -> Response:
        clean_ticker = ticker.strip().upper()
        period_view: PeriodView = "Annual" if period_type == "ANNUAL" else "TTM"
        sem = _acquire_export_slot(request.app)
        try:
            guard = resolve_quota_guard_from_app(request.app)
            try:
                receipt = guard.enforce_and_consume(user=user, meter="xlsx_export")
            except QuotaExceededError as exc:
                raise HTTPException(
                    status_code=429,
                    detail=exc.detail,
                    headers=exc.headers,
                ) from None
            except QuotaBackendUnavailableError as exc:
                raise HTTPException(
                    status_code=503,
                    detail=exc.detail,
                ) from None

            try:
                with service.repository.snapshot_session(connection=cursor) as pinned:
                    meta = pinned.get_snapshot_metadata(connection=cursor)
                    snap_id = _extract_snapshot_id(meta)
                    published_at = (
                        str(meta["published_at"])
                        if isinstance(meta.get("published_at"), str)
                        else None
                    )
                    if snap_id is not None:
                        request.state.snapshot_id = snap_id

                    pinned_svc = DashboardQueryService(pinned)
                    try:
                        profile = pinned_svc.get_company_profile(
                            clean_ticker,
                            statement_scope=statement_scope,
                            period_view=period_view,
                            period_end_on_or_before=period_end_date,
                            connection=cursor,
                        )
                    except (ValueError, LookupError) as exc:
                        if (
                            isinstance(exc, LookupError)
                            or "not found" in str(exc).lower()
                        ):
                            raise HTTPException(
                                status_code=404,
                                detail=f"Ticker {clean_ticker} was not found in active snapshot.",
                            ) from exc
                        raise

                    exchange, icb2, icb3 = _read_issuer_export_meta(
                        pinned, clean_ticker, cursor
                    )

                    statements: list[CompanyStatementExportSection] = []
                    if is_raw_redistribution_enabled():
                        for stype in _STATEMENT_ORDER:
                            _, periods_out, rows_out = (
                                pinned_svc.get_company_statements(
                                    clean_ticker,
                                    statement_type=stype,
                                    statement_scope=statement_scope,
                                    period_type=period_type,
                                    periods_limit=periods_limit,
                                    period_end_on_or_before=period_end_date,
                                    connection=cursor,
                                )
                            )
                            statements.append(
                                CompanyStatementExportSection(
                                    statement_type=stype,
                                    periods=periods_out,
                                    rows=rows_out,
                                )
                            )

                    benchmarks_summary: list[dict[str, object]] = []
                    try:
                        _, _, benchmarks_summary = (
                            pinned_svc.get_company_benchmarks_summary(
                                clean_ticker,
                                statement_scope=statement_scope,
                                period_type=period_type,
                                period_end_date=period_end_date,
                                metrics=list(RATIO_LINEAGE_CATALOG.keys()),
                                connection=cursor,
                            )
                        )
                    except (ValueError, LookupError):
                        benchmarks_summary = []

                    filings: list[dict[str, object]] = []
                    try:
                        _, filings = pinned_svc.get_company_filings(
                            clean_ticker,
                            statement_scope=statement_scope,
                            limit=100,
                            period_type=period_type
                            if period_end_date is not None
                            else None,
                            period_end_on_or_before=period_end_date,
                            connection=cursor,
                        )
                    except (ValueError, LookupError):
                        filings = []

                    market_overlay: dict[str, Any] | None = None
                    try:
                        market_overlay = pinned_svc.get_company_market_overlay(
                            clean_ticker,
                            statement_scope=statement_scope,
                            as_of=period_end_date,
                            port_data_root=service.repository._source,
                            connection=cursor,
                        )
                    except (ValueError, LookupError, FileNotFoundError):
                        market_overlay = None

                xlsx_bytes = build_company_workbook_bytes(
                    CompanyExportPayload(
                        snapshot_id=snap_id,
                        published_at=published_at,
                        profile=profile,
                        exchange=exchange,
                        icb_name_level2=icb2,
                        icb_name_level3=icb3,
                        statements=tuple(statements),
                        benchmarks_summary=benchmarks_summary,
                        filings=filings,
                        market_overlay=market_overlay,
                        period_end_date=period_end_date,
                    )
                )
            except BaseException:
                guard.refund(receipt)
                raise
        finally:
            sem.release()

        safe_ticker = sanitize_filename_token(clean_ticker, fallback="company")
        short_snap = build_short_snapshot_id(snap_id)
        period_suffix = f"-{period_end_date.isoformat()}" if period_end_date else ""
        filename = f"finintel-{safe_ticker}{period_suffix}-{short_snap}.xlsx"
        headers: dict[str, str] = {
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": _EXPORT_CACHE_CONTROL,
        }
        if snap_id is not None:
            headers["X-Snapshot-ID"] = snap_id
        _apply_quota_headers(headers, receipt)
        return Response(content=xlsx_bytes, media_type=XLSX_MEDIA_TYPE, headers=headers)

    @router.get(
        "/screener.xlsx",
        responses={
            200: {
                "content": {XLSX_MEDIA_TYPE: {}},
                "description": "Filtered market screener workbook (.xlsx), capped at 2,000 rows.",
            },
            401: {"description": "Authentication required for Excel export."},
            429: {"description": "Daily Excel export quota exceeded."},
            503: {"description": "Export concurrency bulkhead saturated."},
        },
    )
    def export_screener_xlsx(
        request: Request,
        period_type: PeriodType = Query("QUARTER"),
        period_end_date: date | None = Query(None),
        statement_scope: StatementScope = Query("CONSOLIDATED"),
        icb_code_level2: str | None = Query(None, pattern=_ICB_CODE_PATTERN),
        exchange: Exchange | None = Query(None),
        min_f_score: int | None = Query(None, ge=0, le=9),
        altman_zone: AltmanZone | None = Query(None),
        risk_tier: RiskTier | None = Query(None),
        risk_tiers: str | None = Query(None, max_length=32),
        beneish_flag: BeneishFlag | None = Query(None),
        max_distress_prob: float | None = Query(None, ge=0.0, le=1.0),
        min_distress_prob: float | None = Query(None, ge=0.0, le=1.0),
        max_red_flags: int | None = Query(None, ge=0),
        min_red_flags: int | None = Query(None, ge=0),
        q: str | None = Query(None, max_length=80),
        sort_by: ScreenerSortField = Query("calibrated_distress_prob"),
        sort_dir: SortDirection = Query("desc"),
        ext: ScreenerExtendedQueryParams = Depends(),
        user: AuthenticatedUser = Depends(require_authenticated_user),
        cursor: duckdb.DuckDBPyConnection = Depends(get_db_cursor),
        service: DashboardQueryService = Depends(get_query_service),
    ) -> Response:
        sem = _acquire_export_slot(request.app)
        try:
            guard = resolve_quota_guard_from_app(request.app)
            try:
                receipt = guard.enforce_and_consume(user=user, meter="xlsx_export")
            except QuotaExceededError as exc:
                raise HTTPException(
                    status_code=429,
                    detail=exc.detail,
                    headers=exc.headers,
                ) from None
            except QuotaBackendUnavailableError as exc:
                raise HTTPException(
                    status_code=503,
                    detail=exc.detail,
                ) from None

            try:
                with service.repository.snapshot_session(connection=cursor) as pinned:
                    meta = pinned.get_snapshot_metadata(connection=cursor)
                    snap_id = _extract_snapshot_id(meta)
                    published_at = (
                        str(meta["published_at"])
                        if isinstance(meta.get("published_at"), str)
                        else None
                    )
                    if snap_id is not None:
                        request.state.snapshot_id = snap_id

                    full_df = DashboardQueryService(pinned).export_screener(
                        period_type=period_type,
                        period_end_date=period_end_date,
                        statement_scope=statement_scope,
                        icb_code_level2=icb_code_level2,
                        exchange=exchange,
                        min_f_score=min_f_score,
                        altman_zone=altman_zone,
                        risk_tier=risk_tier,
                        risk_tiers=risk_tiers,
                        beneish_flag=beneish_flag,
                        max_distress_prob=max_distress_prob,
                        min_distress_prob=min_distress_prob,
                        max_red_flags=max_red_flags,
                        min_red_flags=min_red_flags,
                        q=q,
                        sort_by=sort_by,
                        sort_dir=sort_dir,
                        extra_filters=ext.to_domain(),
                        connection=cursor,
                    )

                total_rows = full_df.height
                capped_df = full_df.head(MAX_SCREENER_EXPORT_ROWS)
                resolved_date = period_end_date
                if resolved_date is None and not capped_df.is_empty():
                    first_date = capped_df["period_end_date"][0]
                    if isinstance(first_date, date):
                        resolved_date = first_date

                xlsx_bytes = build_screener_workbook_bytes(
                    ScreenerExportPayload(
                        snapshot_id=snap_id,
                        published_at=published_at,
                        statement_scope=statement_scope,
                        period_type=period_type,
                        period_end_date=resolved_date,
                        frame=capped_df,
                        truncated_from_total=total_rows,
                    )
                )
            except BaseException:
                guard.refund(receipt)
                raise
        finally:
            sem.release()

        short_snap = build_short_snapshot_id(snap_id)
        filename = f"finintel-screener-{short_snap}.xlsx"
        headers: dict[str, str] = {
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": _EXPORT_CACHE_CONTROL,
            "X-Export-Row-Count": str(capped_df.height),
            "X-Export-Truncated": (
                "true" if total_rows > MAX_SCREENER_EXPORT_ROWS else "false"
            ),
        }
        if snap_id is not None:
            headers["X-Snapshot-ID"] = snap_id
        _apply_quota_headers(headers, receipt)
        return Response(content=xlsx_bytes, media_type=XLSX_MEDIA_TYPE, headers=headers)

    return router
