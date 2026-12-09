"""FastAPI router for ``/api/v3/quota/me`` (V3-19)."""

import os
from collections.abc import Callable
from typing import TYPE_CHECKING, Any
from uuid import UUID

from finintel.auth.dependencies import get_optional_user
from finintel.quota.guard import (
    InMemoryQuotaStore,
    QuotaBackendUnavailableError,
    QuotaGuard,
    ValkeyBackedQuotaStore,
    get_default_quota_store,
)
from finintel.quota.schemas import build_quota_schemas

if TYPE_CHECKING:
    from fastapi import APIRouter, FastAPI


def resolve_quota_guard_from_app(app: Any) -> QuotaGuard:
    """Resolve ``QuotaGuard`` attached to FastAPI ``app.state`` or fall back safely."""
    state = getattr(app, "state", None)
    existing = getattr(state, "_quota_guard", None) if state is not None else None
    if isinstance(existing, QuotaGuard):
        return existing
    guard = QuotaGuard(get_default_quota_store())
    if state is not None:
        state._quota_guard = guard
    return guard


def create_quota_router(
    *,
    get_quota_guard: Callable[[], QuotaGuard],
) -> "APIRouter":
    """Build standalone FastAPI router for Fair-Use Quota status."""
    from fastapi import APIRouter, HTTPException, Request

    QuotaMeterStatus, MyQuotaResponse = build_quota_schemas()
    router = APIRouter(tags=["v3-quota"])

    @router.get("/api/v3/quota/me", response_model=MyQuotaResponse)
    def get_my_quota(request: Request) -> Any:
        user = get_optional_user(request)
        guard = get_quota_guard()
        try:
            snap = guard.get_user_status(user=user)
        except QuotaBackendUnavailableError as exc:
            raise HTTPException(status_code=503, detail=exc.detail) from None
        return MyQuotaResponse(
            authenticated=snap.authenticated,
            role=snap.role,
            quota_date=snap.quota_date,
            timezone="Asia/Ho_Chi_Minh",
            reset_at=snap.reset_at,
            meters=[
                QuotaMeterStatus(
                    meter=m.meter,
                    used=m.used,
                    limit=m.limit,
                    remaining=m.remaining,
                    unlimited=m.unlimited,
                    reset_at=m.reset_at,
                )
                for m in snap.meters
            ],
        )

    return router


def mount_quota_router(
    api: "FastAPI",
    *,
    valkey_url: str | None = None,
    quota_guard: QuotaGuard | None = None,
) -> None:
    """Attach ``QuotaGuard`` to ``app.state`` and mount ``/api/v3/quota/*`` routes lazily."""
    if quota_guard is None:
        resolved_valkey = (
            valkey_url
            if valkey_url is not None
            else (
                os.getenv("FININTEL_VALKEY_URL")
                or os.getenv("FININTEL_REDIS_URL")
                or ""
            )
        ).strip() or None
        resolved_pg = os.getenv("FININTEL_APP_PG_DSN", "").strip() or None
        if resolved_pg is not None:
            guard = QuotaGuard(
                ValkeyBackedQuotaStore(valkey_url=resolved_valkey, pg_dsn=resolved_pg)
            )
        elif resolved_valkey is not None:
            guard = QuotaGuard(ValkeyBackedQuotaStore(valkey_url=resolved_valkey))
        else:
            guard = QuotaGuard(InMemoryQuotaStore())
    else:
        guard = quota_guard

    def _erase_quota_for_user(user_id: UUID) -> None:
        resolve_quota_guard_from_app(api).erase_for_user(user_id)

    api.state._quota_guard = guard
    callbacks = list(getattr(api.state, "_on_user_erased_callbacks", ()))
    callbacks.append(_erase_quota_for_user)
    api.state._on_user_erased_callbacks = callbacks
    api.include_router(
        create_quota_router(get_quota_guard=lambda: resolve_quota_guard_from_app(api))
    )


__all__ = [
    "create_quota_router",
    "mount_quota_router",
    "resolve_quota_guard_from_app",
]
