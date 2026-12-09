"""FastAPI sub-router for ``/api/v3/auth/google/*`` OAuth 2.0 + PKCE endpoints."""

from collections.abc import Callable
from typing import TYPE_CHECKING, Literal

from finintel.auth._google_oauth import (
    GoogleOAuthService,
    OAuthCallbackError,
    OAuthPlatform,
    build_oauth_error_redirect_url,
)
from finintel.auth.dependencies import (
    CSRF_HEADER_NAME,
    MOBILE_CSRF_HEADER_VALUE,
    SESSION_COOKIE_NAME,
    extract_client_ip,
)
from finintel.auth.passwords import sha256_hex
from finintel.auth.service import (
    SESSION_TTL_DAYS,
    AuthError,
    AuthService,
    UserProfileView,
)

if TYPE_CHECKING:
    from fastapi import APIRouter

    from finintel.auth.schemas import UserProfileResponse


def create_google_oauth_router(
    *,
    get_auth_service: Callable[[], AuthService | None],
    get_oauth_service: Callable[[], GoogleOAuthService],
    cookie_secure_flag: Callable[[], bool],
    to_profile_response: Callable[[UserProfileView], "UserProfileResponse"],
) -> "APIRouter":
    """Build ``/google/*`` sub-router included inside ``create_auth_router``."""
    from fastapi import APIRouter, HTTPException, Query, Request
    from fastapi.responses import RedirectResponse

    from finintel.auth.schemas import (
        GoogleMobileExchangeRequest,
        GoogleOAuthStatusResponse,
        MobileLoginResponse,
    )

    router = APIRouter()

    def _require_auth_service() -> AuthService:
        svc = get_auth_service()
        if svc is None:
            raise HTTPException(
                status_code=503,
                detail="Dịch vụ định danh hiện chưa được cấu hình trên máy chủ.",
            )
        return svc

    @router.get("/google/status", response_model=GoogleOAuthStatusResponse)
    def google_oauth_status() -> GoogleOAuthStatusResponse:
        oauth_svc = get_oauth_service()
        return GoogleOAuthStatusResponse(enabled=oauth_svc.is_enabled())

    @router.get("/google/start")
    def google_oauth_start(
        request: Request,
        platform: Literal["web", "mobile"] = Query(default="web"),
        next_path: str | None = Query(default="/", alias="next"),
        device_label: str | None = Query(default=None),
    ) -> RedirectResponse:
        oauth_svc = get_oauth_service()
        if not oauth_svc.is_enabled():
            raise HTTPException(
                status_code=503,
                detail="Đăng nhập Google OAuth hiện chưa được cấu hình trên máy chủ.",
            )
        auth_svc = _require_auth_service()
        client_ip = extract_client_ip(request)
        ip_hash = sha256_hex(client_ip or "unknown")
        scope_hash = sha256_hex("google_oauth_start")
        allowed, retry_after = auth_svc._register_rate_limiter.check_allowed(
            ip_hash, scope_hash
        )
        if not allowed:
            raise HTTPException(
                status_code=429,
                detail="Quá nhiều yêu cầu đăng nhập Google. Vui lòng thử lại sau.",
                headers={"Retry-After": str(retry_after)},
            )

        fallback_origin = f"{request.url.scheme}://{request.url.netloc}"
        oauth_platform: OAuthPlatform = "mobile" if platform == "mobile" else "web"
        try:
            auth_url = oauth_svc.start_authorization(
                platform=oauth_platform,
                next_path=next_path,
                device_label=device_label,
                fallback_origin=fallback_origin,
            )
        except AuthError as exc:
            raise HTTPException(
                status_code=exc.status_code,
                detail=exc.detail,
                headers=exc.headers or None,
            ) from None

        return RedirectResponse(url=auth_url, status_code=302)

    @router.get("/google/callback")
    def google_oauth_callback(
        request: Request,
        code: str | None = Query(default=None),
        state: str | None = Query(default=None),
        error: str | None = Query(default=None),
    ) -> RedirectResponse:
        oauth_svc = get_oauth_service()
        auth_svc = _require_auth_service()
        try:
            resolved_platform, redirect_url, web_session_token = (
                oauth_svc.complete_callback(
                    auth_service=auth_svc,
                    code=code,
                    state=state,
                    upstream_error=error,
                    client_ip=extract_client_ip(request),
                    user_agent=request.headers.get("user-agent", ""),
                )
            )
        except OAuthCallbackError as exc:
            err_url = build_oauth_error_redirect_url(exc.platform, exc.code)
            return RedirectResponse(url=err_url, status_code=302)
        except AuthError as exc:
            raise HTTPException(
                status_code=exc.status_code,
                detail=exc.detail,
                headers=exc.headers or None,
            ) from None

        redirect = RedirectResponse(url=redirect_url, status_code=302)
        if resolved_platform == "web" and web_session_token:
            redirect.set_cookie(
                key=SESSION_COOKIE_NAME,
                value=web_session_token,
                max_age=SESSION_TTL_DAYS * 86400,
                httponly=True,
                secure=cookie_secure_flag(),
                samesite="lax",
                path="/",
            )
        return redirect

    @router.post("/google/mobile-exchange", response_model=MobileLoginResponse)
    def google_oauth_mobile_exchange(
        request: Request,
        body: GoogleMobileExchangeRequest,
    ) -> MobileLoginResponse:
        req_with = request.headers.get(CSRF_HEADER_NAME, "").strip()
        if req_with != MOBILE_CSRF_HEADER_VALUE:
            raise HTTPException(
                status_code=403,
                detail="Thiếu tiêu đề bảo vệ X-Requested-With: FinIntel-Mobile.",
            )
        oauth_svc = get_oauth_service()
        auth_svc = _require_auth_service()
        try:
            result = oauth_svc.exchange_mobile_ticket(
                auth_service=auth_svc,
                ticket=body.ticket,
                device_label=body.device_label,
                client_ip=extract_client_ip(request),
                user_agent=request.headers.get("user-agent", ""),
            )
        except AuthError as exc:
            raise HTTPException(
                status_code=exc.status_code,
                detail=exc.detail,
                headers=exc.headers or None,
            ) from None

        return MobileLoginResponse(
            session_token=result.session_token,
            expires_at=result.expires_at,
            max_expires_at=result.max_expires_at,
            device_label=result.device_label,
            user=to_profile_response(result.profile),
        )

    return router


__all__ = ["create_google_oauth_router"]
