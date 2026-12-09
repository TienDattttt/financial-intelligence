"""Extracted pure helper utilities and ASGI middlewares for Layer 5 FastAPI serving.

Verified Sources:
- FastAPI & Starlette Pure ASGI Middleware Pattern:
  https://www.starlette.io/middleware/#pure-asgi-middleware
- OWASP CSV Injection (Formula Injection) Prevention Cheat Sheet:
  https://cheatsheetseries.owasp.org/cheatsheets/CSV_Injection_Prevention_Cheat_Sheet.html
- Runtime API Verification (Python 3.11.9, fastapi==0.165.0, polars==1.35.2).
"""

from __future__ import annotations

import asyncio
import csv
import io
import logging
import math
import os
import threading
from collections.abc import Mapping
from datetime import date
from typing import Any

import polars as pl
from fastapi.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from finintel.serving.dependencies import (
    DEFAULT_STRESS_MAX_CONCURRENCY,
    DEFAULT_STRESS_SEMAPHORE_TIMEOUT,
)
from finintel.serving.dictionary import (
    RATIO_DICTIONARY_META,
    RED_FLAG_DICTIONARY,
)
from finintel.serving.queries import RATIO_LINEAGE_CATALOG

logger = logging.getLogger("finintel.serving.api")

STRESS_CACHE_CONTROL_HEADER = "private, no-store"
DEFAULT_PUBLIC_CACHE_CONTROL_HEADER = "private, max-age=0, must-revalidate"
V2_STATEMENTS_MAX_UI_PERIODS = 8
DEFAULT_V2_STATEMENTS_IP_LIMIT_PER_MIN = 30
V2_STATEMENTS_WINDOW_SECONDS = 60
_STRESS_BULKHEAD_PATHS: frozenset[str] = frozenset(
    {"/api/v1/stress-test", "/api/v3/open/stress-test"}
)
_V2_STMT_LIMITER_LOCK = threading.Lock()
_CSV_FORMULA_PREFIXES: tuple[str, ...] = ("=", "+", "-", "@", "\t", "\r")


def _get_statements_guard_limiter(request: Any) -> Any:
    """Resolve or initialize the shared IP sliding-window limiter for V2 statements."""
    from finintel.auth.rate_limit import AuthRateLimiter

    app_state = getattr(getattr(request, "app", None), "state", None)
    limiter = (
        getattr(app_state, "_v2_statements_ip_limiter", None)
        if app_state is not None
        else None
    )
    if isinstance(limiter, AuthRateLimiter):
        return limiter
    with _V2_STMT_LIMITER_LOCK:
        limiter = (
            getattr(app_state, "_v2_statements_ip_limiter", None)
            if app_state is not None
            else None
        )
        if isinstance(limiter, AuthRateLimiter):
            return limiter
        raw_limit = os.getenv("FININTEL_V2_STATEMENTS_IP_LIMIT_PER_MIN", "").strip()
        try:
            max_ip_req = (
                max(1, int(raw_limit))
                if raw_limit
                else DEFAULT_V2_STATEMENTS_IP_LIMIT_PER_MIN
            )
        except ValueError:
            max_ip_req = DEFAULT_V2_STATEMENTS_IP_LIMIT_PER_MIN
        cache_obj = (
            getattr(app_state, "response_cache", None)
            if app_state is not None
            else None
        )
        if cache_obj is not None:
            resolved_valkey: str | None = (
                getattr(cache_obj, "url", None)
                or getattr(cache_obj, "_url", None)
                or getattr(cache_obj, "_valkey_url", None)
                or ""
            )
        else:
            resolved_valkey = None
        limiter = AuthRateLimiter(
            valkey_url=resolved_valkey,
            max_attempts=max_ip_req,
            window_seconds=V2_STATEMENTS_WINDOW_SECONDS,
            key_prefix="finintel:v2:statements:ip",
        )
        if app_state is not None:
            app_state._v2_statements_ip_limiter = limiter
        return limiter


def enforce_v2_statements_access_policy(request: Any, *, periods_limit: int) -> str:
    """Enforce raw-redistribution window cap, per-IP rate limit, and private cache policy."""
    from fastapi import HTTPException

    from finintel.api_gateway.middleware import is_raw_redistribution_enabled
    from finintel.auth.dependencies import extract_client_ip
    from finintel.auth.passwords import sha256_hex

    if not is_raw_redistribution_enabled():
        if periods_limit > V2_STATEMENTS_MAX_UI_PERIODS:
            raise HTTPException(
                status_code=403,
                detail=(
                    f"Truy cập lịch sử BCTC vượt quá {V2_STATEMENTS_MAX_UI_PERIODS} kỳ "
                    "bị giới hạn mặc định theo chính sách phân phối dữ liệu."
                ),
            )
        limiter = _get_statements_guard_limiter(request)
        ip_hash = sha256_hex(extract_client_ip(request) or "unknown")
        scope_hash = sha256_hex("v2_company_statements")
        allowed, retry_after = limiter.check_allowed(ip_hash, scope_hash)
        if not allowed:
            raise HTTPException(
                status_code=429,
                detail="Vượt ngưỡng tần suất truy vấn BCTC trực tuyến. Vui lòng thử lại sau.",
                headers={"Retry-After": str(max(1, retry_after))},
            )
        limiter.record_failure(ip_hash, scope_hash)
    return STRESS_CACHE_CONTROL_HEADER


def apply_quota_headers(target: Any, source_or_pair: Any) -> None:
    """Copy ``X-Quota-*`` headers from either ``(guard, receipt)`` or an HTTP headers map."""
    if source_or_pair is None or target is None:
        return
    if isinstance(source_or_pair, tuple) and len(source_or_pair) == 2:
        receipt = source_or_pair[1]
        if receipt.limit is not None and receipt.remaining is not None:
            target["X-Quota-Limit"] = str(receipt.limit)
            target["X-Quota-Remaining"] = str(receipt.remaining)
            target["X-Quota-Reset"] = receipt.reset_at.isoformat()
        return
    for hdr_name in ("X-Quota-Limit", "X-Quota-Remaining", "X-Quota-Reset"):
        if hdr_name in source_or_pair:
            target[hdr_name] = source_or_pair[hdr_name]


def consume_optional_authenticated_api_quota(
    request: Any, *, headers: Any | None = None
) -> Any | None:
    """Consume 1 ``api_call`` quota unit when the request carries an authenticated user."""
    from fastapi import HTTPException

    from finintel.auth.dependencies import get_optional_user
    from finintel.quota.guard import QuotaBackendUnavailableError, QuotaExceededError
    from finintel.quota.router import resolve_quota_guard_from_app

    user = get_optional_user(request)
    if user is None:
        return None
    guard = resolve_quota_guard_from_app(request.app)
    try:
        receipt = guard.enforce_and_consume(user=user, meter="api_call")
    except QuotaExceededError as exc:
        raise HTTPException(
            status_code=429, detail=exc.detail, headers=exc.headers
        ) from None
    except QuotaBackendUnavailableError as exc:
        raise HTTPException(status_code=503, detail=exc.detail) from None
    apply_quota_headers(headers, (guard, receipt))
    return guard, receipt


def build_conditional_not_modified(
    if_none_match: str | None,
    snapshot_id: str | None,
    data_root: Any,
    *,
    cache_control: str | None = None,
) -> Any | None:
    """Return HTTP 304 response when ``If-None-Match`` matches the composite ETag."""
    from fastapi import Response

    from finintel.serving.freshness import format_composite_etag, if_none_match_matches

    if snapshot_id is None:
        return None
    quoted_etag = format_composite_etag(snapshot_id, data_root)
    if if_none_match_matches(if_none_match, quoted_etag):
        eff_cc = (
            cache_control
            if cache_control is not None
            else resolve_public_cache_control()
        )
        return Response(
            status_code=304,
            headers={"ETag": quoted_etag, "Cache-Control": eff_cc},
        )
    return None


def resolve_public_cache_control() -> str:
    """Resolve ``Cache-Control`` for immutable public analytical routes.

    Defaults to ``private, max-age=0, must-revalidate`` to preserve RFC 9110
    revalidation semantics in local/CI environments. Set
    ``FININTEL_PUBLIC_EDGE_CACHE_SECONDS`` (e.g. ``3600``) in cloud deployments
    behind Cloudflare or Vercel Edge CDN to enable edge caching.
    """
    raw = os.getenv("FININTEL_PUBLIC_EDGE_CACHE_SECONDS", "").strip()
    if raw:
        try:
            s_maxage = int(raw)
        except ValueError:
            s_maxage = 0
        if s_maxage > 0:
            swr = min(s_maxage * 24, 86400)
            return (
                f"public, max-age=60, s-maxage={s_maxage}, stale-while-revalidate={swr}"
            )
    return DEFAULT_PUBLIC_CACHE_CONTROL_HEADER


def _finite_frame(df: pl.DataFrame) -> pl.DataFrame:
    """Replace any non-finite floats (NaN/Inf) with NULL vectorially before JSON export."""
    if df.is_empty():
        return df
    float_cols = [name for name, dtype in df.schema.items() if dtype.is_float()]
    if not float_cols:
        return df
    return df.with_columns(
        pl.when(pl.col(name).is_finite()).then(pl.col(name)).otherwise(None).alias(name)
        for name in float_cols
    )


def _finite_scalar(value: float | None) -> float | None:
    if value is None:
        return None
    return value if math.isfinite(value) else None


def _extract_snapshot_id(meta: dict[str, object]) -> str | None:
    raw = meta.get("snapshot_id")
    return str(raw) if isinstance(raw, str) and raw else None


def _extract_storage_backend(meta: dict[str, object]) -> str:
    raw = meta.get("storage_backend")
    return str(raw) if isinstance(raw, str) and raw else "parquet"


def build_screener_cache_params(
    *,
    period_type: str,
    period_end_date: date | None,
    statement_scope: str,
    icb_code_level2: str | None,
    exchange: str | None,
    min_f_score: int | None,
    altman_zone: str | None,
    effective_tiers: tuple[str, ...] | None,
    beneish_flag: str | None,
    max_distress_prob: float | None,
    min_distress_prob: float | None,
    max_red_flags: int | None,
    min_red_flags: int | None,
    q: str | None,
    sort_by: str,
    sort_dir: str,
    limit: int,
    offset: int,
    extra_params: Mapping[str, object] | None = None,
) -> dict[str, Any]:
    """Assemble canonical Valkey L2 cache parameter dict for ``GET /api/v1/screener``."""
    base: dict[str, Any] = {
        "period_type": period_type,
        "period_end_date": period_end_date.isoformat() if period_end_date else None,
        "statement_scope": statement_scope,
        "icb_code_level2": icb_code_level2,
        "exchange": exchange,
        "min_f_score": min_f_score,
        "altman_zone": altman_zone,
        "risk_tiers": list(effective_tiers) if effective_tiers is not None else None,
        "beneish_flag": beneish_flag,
        "max_distress_prob": max_distress_prob,
        "min_distress_prob": min_distress_prob,
        "max_red_flags": max_red_flags,
        "min_red_flags": min_red_flags,
        "q": q,
        "sort_by": sort_by,
        "sort_dir": sort_dir,
        "limit": limit,
        "offset": offset,
    }
    if extra_params:
        base.update(extra_params)
    return base


def _frame_to_records(df: pl.DataFrame) -> list[dict[str, Any]]:
    """Serialize a bounded Polars slice to JSON-safe dicts via ``to_dicts()``."""
    if df.is_empty():
        return []
    return _finite_frame(df).to_dicts()


def _sanitize_csv_cell(value: object) -> str | int | float:
    """Apply OWASP CSV formula injection guard while preserving numeric negatives."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else ""
    if isinstance(value, date):
        return value.isoformat()
    text = str(value)
    if text.startswith(_CSV_FORMULA_PREFIXES) or text.lstrip().startswith(
        _CSV_FORMULA_PREFIXES
    ):
        return f"'{text}"
    return text


def _dataframe_to_safe_csv_bytes(df: pl.DataFrame) -> bytes:
    """Serialize a Polars DataFrame to UTF-8 BOM CSV with OWASP formula sanitization."""
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\r\n")
    writer.writerow(df.columns)
    for row in df.rows():
        writer.writerow([_sanitize_csv_cell(cell) for cell in row])
    return ("\ufeff" + buf.getvalue()).encode("utf-8")


class StressBulkheadMiddleware:
    """Pure ASGI event-loop bulkhead for ``POST /api/v1/stress-test`` (NFR-03).

    Uses an event-loop-native ``asyncio.Semaphore`` (instant 0-sleep wakeup) paired
    with ``app.state.stress_semaphore`` BEFORE FastAPI dispatches into the AnyIO
    threadpool or opens a DuckDB cursor.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app
        self._loop_sems: dict[int, asyncio.Semaphore] = {}

    def _get_async_semaphore(self, app_state: Any) -> asyncio.Semaphore:
        loop_id = id(asyncio.get_running_loop())
        sem = self._loop_sems.get(loop_id)
        if sem is None:
            max_conc = int(
                getattr(
                    app_state,
                    "stress_max_concurrency",
                    DEFAULT_STRESS_MAX_CONCURRENCY,
                )
            )
            sem = asyncio.Semaphore(max(1, max_conc))
            if len(self._loop_sems) > 16:
                self._loop_sems.clear()
            self._loop_sems[loop_id] = sem
        return sem

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (
            scope["type"] != "http"
            or scope.get("method") != "POST"
            or (scope.get("path") or "").rstrip("/") not in _STRESS_BULKHEAD_PATHS
        ):
            await self.app(scope, receive, send)
            return

        fastapi_app = scope.get("app")
        app_state = getattr(fastapi_app, "state", None)
        thread_sem = getattr(app_state, "stress_semaphore", None)
        if not isinstance(thread_sem, threading.Semaphore):
            await self.app(scope, receive, send)
            return
        sem_timeout = float(
            getattr(
                app_state,
                "stress_semaphore_timeout",
                DEFAULT_STRESS_SEMAPHORE_TIMEOUT,
            )
        )
        async_sem = self._get_async_semaphore(app_state)
        try:
            await asyncio.wait_for(async_sem.acquire(), timeout=max(0.001, sem_timeout))
        except TimeoutError:
            resp = JSONResponse(
                status_code=503,
                content={
                    "detail": "Stress-test simulator is busy; please retry shortly."
                },
                headers={"Retry-After": "1"},
            )
            await resp(scope, receive, send)
            return

        # Fast-path non-blocking check against app.state.stress_semaphore (keeps
        # unit-test manual semaphore pre-acquisition 100% compatible without polling).
        if not thread_sem.acquire(blocking=False):
            async_sem.release()
            resp = JSONResponse(
                status_code=503,
                content={
                    "detail": "Stress-test simulator is busy; please retry shortly."
                },
                headers={"Retry-After": "1"},
            )
            await resp(scope, receive, send)
            return

        state_dict = scope.setdefault("state", {})
        state_dict["_stress_permit_held"] = True
        try:
            await self.app(scope, receive, send)
        finally:
            state_dict["_stress_permit_held"] = False
            thread_sem.release()
            async_sem.release()


def build_meta_dictionary_kwargs() -> dict[str, Any]:
    """Build ``MetaDictionaryResponse`` constructor payload from dictionary metadata."""
    ratios = [
        {
            "ratio_name": name,
            "display_name_vn": RATIO_LINEAGE_CATALOG[name].display_name_vn,
            "category": entry.category,
            "unit": entry.unit,
            "format_type": entry.format_type,
            "direction": entry.direction,
            "formula_display": RATIO_LINEAGE_CATALOG[name].formula,
            "description_vn": entry.description_vn,
            "is_overview_core": entry.is_overview_core,
        }
        for name, entry in RATIO_DICTIONARY_META.items()
    ]
    red_flags = [
        {
            "flag_code": rf.flag_code,
            "title_vn": rf.title_vn,
            "default_severity": rf.default_severity,
            "methodology_ref": rf.methodology_ref,
            "description_vn": rf.description_vn,
        }
        for rf in RED_FLAG_DICTIONARY
    ]
    return {"ratios": ratios, "red_flags": red_flags}
