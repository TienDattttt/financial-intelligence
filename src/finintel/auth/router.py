"""FastAPI router for ``/api/v3/auth/*`` and lazy app-router mounting."""

import os
import threading
from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING, Any, cast
from uuid import UUID

from finintel.auth._google_oauth import GoogleOAuthService
from finintel.auth._google_router import create_google_oauth_router
from finintel.auth._store import AppStoreProtocol
from finintel.auth.dependencies import (
    SESSION_COOKIE_NAME,
    AuthenticatedUser,
    extract_client_ip,
    get_optional_user,
    require_authenticated_mutation,
    require_authenticated_user,
    verify_csrf_request,
)
from finintel.auth.email import (
    TransactionalEmailSender,
    build_default_email_sender,
)
from finintel.auth.passwords import sha256_hex
from finintel.auth.pdpl_export import (
    EXPORT_CONTENT_DISPOSITION,
    collect_pdpl_export_for_app_state,
    invoke_user_erased_callbacks,
)
from finintel.auth.rate_limit import AuthRateLimiter
from finintel.auth.service import (
    SESSION_TTL_DAYS,
    AuthError,
    AuthService,
    UserProfileView,
)
from finintel.workspace.audit import record_audit_event

if TYPE_CHECKING:
    from fastapi import APIRouter, FastAPI

    from finintel.auth.schemas import UserProfileResponse


def _cookie_secure_flag() -> bool:
    raw = os.getenv("FININTEL_COOKIE_SECURE", "1").strip().lower()
    return raw not in {"0", "false", "no", "off"}


def _to_profile_response(profile: UserProfileView) -> "UserProfileResponse":
    from finintel.auth.schemas import ConsentStatusItem, UserProfileResponse

    return UserProfileResponse(
        user_id=profile.user_id,
        email=profile.email,
        display_name=profile.display_name,
        role=profile.role,
        consents=[
            ConsentStatusItem(
                purpose=c.purpose,
                policy_version=c.policy_version,
                granted=c.granted,
                active=c.active,
                recorded_at=c.recorded_at,
                withdrawn_at=c.withdrawn_at,
            )
            for c in profile.consents
        ],
        active_sessions_count=profile.active_sessions_count,
        created_at=profile.created_at,
        email_verified=profile.email_verified,
        email_verified_at=profile.email_verified_at,
        has_password=profile.has_password,
    )


def create_auth_router(
    *,
    get_auth_service: Callable[[], AuthService | None],
    get_oauth_service: Callable[[], GoogleOAuthService] | None = None,
) -> "APIRouter":
    """Build standalone FastAPI router for ``/api/v3/auth/*`` endpoints."""
    from fastapi import (
        APIRouter,
        Body,
        Depends,
        Header,
        HTTPException,
        Request,
        Response,
    )
    from fastapi.responses import JSONResponse

    from finintel.auth.schemas import (
        AuthActionMessageResponse,
        DataDeletionReceiptResponse,
        DeleteAccountRequest,
        EmailVerificationConfirmBody,
        EmailVerificationConfirmResponse,
        LoginRequest,
        MobileLoginRequest,
        MobileLoginResponse,
        MobileRefreshResponse,
        PasswordChangeBody,
        PasswordResetConfirmBody,
        PasswordResetRequestBody,
        RegisterRequest,
        SessionStatusResponse,
        SessionsListResponse,
        SessionSummaryItem,
        UpdateProfileRequest,
        UserProfileResponse,
    )

    router = APIRouter(prefix="/api/v3/auth", tags=["v3-auth"])

    def _require_service() -> AuthService:
        svc = get_auth_service()
        if svc is None:
            raise HTTPException(
                status_code=503,
                detail="Dịch vụ định danh hiện chưa được cấu hình trên máy chủ.",
            )
        return svc

    def _raise_auth_http(exc: AuthError) -> HTTPException:
        return HTTPException(
            status_code=exc.status_code,
            detail=exc.detail,
            headers=exc.headers or None,
        )

    @router.post("/register", response_model=UserProfileResponse, status_code=201)
    def register(request: Request, body: RegisterRequest) -> UserProfileResponse:
        svc = _require_service()
        try:
            profile = svc.register(
                email=body.email,
                password=body.password,
                display_name=body.display_name,
                accepted_consent_version=body.accepted_consent_version,
                accept_account_core=body.accept_account_core,
                accept_alert_notifications=body.accept_alert_notifications,
                client_ip=extract_client_ip(request),
            )
        except AuthError as exc:
            raise _raise_auth_http(exc) from None
        return _to_profile_response(profile)

    @router.post("/login", response_model=UserProfileResponse)
    def login(
        request: Request,
        response: Response,
        body: LoginRequest,
    ) -> UserProfileResponse:
        svc = _require_service()
        try:
            result = svc.login(
                email=body.email,
                password=body.password,
                client_ip=extract_client_ip(request),
                user_agent=request.headers.get("user-agent", ""),
            )
        except AuthError as exc:
            raise _raise_auth_http(exc) from None

        response.set_cookie(
            key=SESSION_COOKIE_NAME,
            value=result.session_token,
            max_age=SESSION_TTL_DAYS * 86400,
            httponly=True,
            secure=_cookie_secure_flag(),
            samesite="lax",
            path="/",
        )
        return _to_profile_response(result.profile)

    @router.post("/mobile/login", response_model=MobileLoginResponse)
    def mobile_login_route(
        request: Request,
        body: MobileLoginRequest,
    ) -> MobileLoginResponse:
        svc = _require_service()
        try:
            result = svc.mobile_login(
                email=body.email,
                password=body.password,
                device_label=body.device_label,
                client_ip=extract_client_ip(request),
                user_agent=request.headers.get("user-agent", ""),
            )
        except AuthError as exc:
            raise _raise_auth_http(exc) from None
        return MobileLoginResponse(
            session_token=result.session_token,
            expires_at=result.expires_at,
            max_expires_at=result.max_expires_at,
            device_label=result.device_label,
            user=_to_profile_response(result.profile),
        )

    @router.post("/mobile/refresh", response_model=MobileRefreshResponse)
    def mobile_refresh_route(request: Request) -> MobileRefreshResponse:
        svc = _require_service()
        auth_header = request.headers.get("authorization", "").strip()
        raw_token = auth_header[7:].strip() if auth_header.startswith("Bearer ") else ""
        if not raw_token:
            raise HTTPException(
                status_code=401,
                detail="Phiên đăng nhập di động không hợp lệ hoặc đã hết hạn.",
            )
        try:
            result = svc.refresh_mobile_session(
                raw_token=raw_token,
                client_ip=extract_client_ip(request),
            )
        except AuthError as exc:
            raise _raise_auth_http(exc) from None
        return MobileRefreshResponse(
            session_token=result.session_token,
            expires_at=result.expires_at,
        )

    @router.post("/mobile/logout", response_model=AuthActionMessageResponse)
    def mobile_logout_route(
        request: Request,
        user: AuthenticatedUser = Depends(require_authenticated_mutation),
    ) -> AuthActionMessageResponse:
        svc = _require_service()
        svc.logout(user=user, client_ip=extract_client_ip(request))
        return AuthActionMessageResponse(status="OK", message="Đã đăng xuất.")

    @router.get("/session", response_model=SessionStatusResponse)
    def session_status(
        request: Request,
        response: Response,
    ) -> SessionStatusResponse:
        svc = get_auth_service()
        if svc is None:
            return SessionStatusResponse(
                authenticated=False,
                auth_configured=False,
                user=None,
            )
        user = get_optional_user(request)
        if user is None:
            if request.cookies.get(SESSION_COOKIE_NAME):
                response.delete_cookie(
                    key=SESSION_COOKIE_NAME,
                    path="/",
                    httponly=True,
                    secure=_cookie_secure_flag(),
                    samesite="lax",
                )
            return SessionStatusResponse(
                authenticated=False,
                auth_configured=True,
                user=None,
            )
        try:
            profile = svc.get_profile(user)
        except AuthError:
            return SessionStatusResponse(
                authenticated=False,
                auth_configured=True,
                user=None,
            )
        return SessionStatusResponse(
            authenticated=True,
            auth_configured=True,
            user=_to_profile_response(profile),
        )

    @router.post("/logout", response_model=AuthActionMessageResponse)
    def logout(
        request: Request,
        response: Response,
        user: AuthenticatedUser = Depends(require_authenticated_mutation),
    ) -> AuthActionMessageResponse:
        svc = _require_service()
        svc.logout(user=user, client_ip=extract_client_ip(request))
        response.delete_cookie(
            key=SESSION_COOKIE_NAME,
            path="/",
            httponly=True,
            secure=_cookie_secure_flag(),
            samesite="lax",
        )
        return AuthActionMessageResponse(status="OK", message="Đã đăng xuất.")

    @router.post("/logout-all", response_model=AuthActionMessageResponse)
    def logout_all(
        request: Request,
        response: Response,
        user: AuthenticatedUser = Depends(require_authenticated_mutation),
    ) -> AuthActionMessageResponse:
        svc = _require_service()
        count = svc.logout_all(user=user, client_ip=extract_client_ip(request))
        response.delete_cookie(
            key=SESSION_COOKIE_NAME,
            path="/",
            httponly=True,
            secure=_cookie_secure_flag(),
            samesite="lax",
        )
        return AuthActionMessageResponse(
            status="OK",
            message=f"Đã thu hồi {count} phiên đăng nhập.",
        )

    @router.post(
        "/password-reset/request",
        response_model=AuthActionMessageResponse,
        status_code=202,
    )
    def password_reset_request(
        request: Request, body: PasswordResetRequestBody
    ) -> AuthActionMessageResponse:
        svc = _require_service()
        try:
            svc.request_password_reset(
                email=body.email,
                client_ip=extract_client_ip(request),
            )
        except AuthError as exc:
            raise _raise_auth_http(exc) from None
        return AuthActionMessageResponse(
            status="ACCEPTED",
            message=(
                "Nếu địa chỉ email tồn tại trong hệ thống, hướng dẫn đặt lại "
                "mật khẩu (hiệu lực 15 phút) đã được gửi."
            ),
        )

    @router.post("/password-reset/confirm", response_model=AuthActionMessageResponse)
    def password_reset_confirm(
        request: Request, body: PasswordResetConfirmBody
    ) -> AuthActionMessageResponse:
        svc = _require_service()
        try:
            svc.confirm_password_reset(
                token=body.token,
                new_password=body.new_password,
                client_ip=extract_client_ip(request),
            )
        except AuthError as exc:
            raise _raise_auth_http(exc) from None
        return AuthActionMessageResponse(
            status="OK",
            message="Mật khẩu đã được đặt lại thành công. Vui lòng đăng nhập lại.",
        )

    @router.post("/password-change", response_model=AuthActionMessageResponse)
    def password_change(
        request: Request,
        body: PasswordChangeBody,
        user: AuthenticatedUser = Depends(require_authenticated_mutation),
    ) -> AuthActionMessageResponse:
        svc = _require_service()
        try:
            svc.change_password(
                user=user,
                current_password=body.current_password,
                new_password=body.new_password,
                client_ip=extract_client_ip(request),
            )
        except AuthError as exc:
            raise _raise_auth_http(exc) from None
        return AuthActionMessageResponse(
            status="OK",
            message="Đổi mật khẩu thành công.",
        )

    @router.get("/me", response_model=UserProfileResponse)
    def get_me(
        user: AuthenticatedUser = Depends(require_authenticated_user),
    ) -> UserProfileResponse:
        svc = _require_service()
        try:
            profile = svc.get_profile(user)
        except AuthError as exc:
            raise _raise_auth_http(exc) from None
        return _to_profile_response(profile)

    @router.get("/me/export")
    def export_me(
        request: Request,
        user: AuthenticatedUser = Depends(require_authenticated_user),
    ) -> JSONResponse:
        resolver = getattr(request.app.state, "_resolve_app_store", None)
        app_store = (
            resolver()
            if callable(resolver)
            else getattr(request.app.state, "_app_store", None)
        )
        if app_store is None:
            raise HTTPException(
                status_code=503,
                detail="Dịch vụ định danh hiện chưa được cấu hình trên máy chủ.",
            )
        limiter = getattr(request.app.state, "_export_rate_limiter", None)
        if limiter is None:
            from finintel.config import resolve_runtime_config
            from finintel.exceptions import ContractViolationError
            from finintel.serving.cache import resolve_valkey_url

            resolved_valkey = resolve_valkey_url()
            if resolved_valkey is None:
                try:
                    resolved_valkey = resolve_runtime_config().valkey_url
                except (ContractViolationError, OSError):
                    resolved_valkey = None
            limiter = AuthRateLimiter(
                valkey_url=resolved_valkey,
                max_attempts=5,
                window_seconds=3600,
                key_prefix="finintel:auth:export",
            )
            request.app.state._export_rate_limiter = limiter
        subject_hash = sha256_hex(str(user.user_id))
        allowed, retry_after = limiter.check_allowed("user", subject_hash)
        if not allowed:
            raise HTTPException(
                status_code=429,
                detail=(
                    "Bạn đã vượt quá giới hạn xuất dữ liệu cá nhân (tối đa 5 lần/giờ). "
                    f"Vui lòng thử lại sau {retry_after} giây."
                ),
                headers={"Retry-After": str(retry_after)},
            )
        if app_store.get_user_by_id(user.user_id) is None:
            raise HTTPException(
                status_code=404, detail="Không tìm thấy hồ sơ người dùng."
            )
        limiter.record_failure("user", subject_hash)
        record_audit_event(
            app_store,
            actor_user_id=user.user_id,
            actor_role=user.role.value,
            action="PDPL_DATA_EXPORT",
            resource_type="user",
            resource_id=str(user.user_id),
            outcome="SUCCESS",
            client_ip=extract_client_ip(request),
        )
        payload = collect_pdpl_export_for_app_state(
            request.app.state,
            user_id=user.user_id,
            app_store=app_store,
        )
        return JSONResponse(
            content=payload,
            headers={
                "Content-Disposition": EXPORT_CONTENT_DISPOSITION,
                "Cache-Control": "no-store",
            },
        )

    @router.patch("/me", response_model=UserProfileResponse)
    def patch_me(
        request: Request,
        body: UpdateProfileRequest,
        user: AuthenticatedUser = Depends(require_authenticated_mutation),
    ) -> UserProfileResponse:
        svc = _require_service()
        try:
            profile = svc.update_profile(
                user=user,
                display_name=body.display_name,
                consents=body.consents,
                client_ip=extract_client_ip(request),
            )
        except AuthError as exc:
            raise _raise_auth_http(exc) from None
        return _to_profile_response(profile)

    @router.get("/sessions", response_model=SessionsListResponse)
    def get_sessions(
        user: AuthenticatedUser = Depends(require_authenticated_user),
    ) -> SessionsListResponse:
        svc = _require_service()
        sessions = svc.list_sessions(user)
        return SessionsListResponse(
            sessions=[
                SessionSummaryItem(
                    session_id=s.session_id,
                    created_at=s.created_at,
                    last_seen_at=s.last_seen_at,
                    expires_at=s.expires_at,
                    is_current=s.is_current,
                    device_label=s.device_label,
                )
                for s in sessions
            ]
        )

    @router.delete("/sessions/{session_id}", response_model=AuthActionMessageResponse)
    def revoke_one_session(
        request: Request,
        session_id: UUID,
        user: AuthenticatedUser = Depends(require_authenticated_mutation),
    ) -> AuthActionMessageResponse:
        svc = _require_service()
        try:
            svc.revoke_session(
                user=user,
                session_id=session_id,
                client_ip=extract_client_ip(request),
            )
        except AuthError as exc:
            raise _raise_auth_http(exc) from None
        return AuthActionMessageResponse(status="OK", message="Đã thu hồi phiên.")

    @router.post("/verify-email/request", response_model=AuthActionMessageResponse)
    def request_email_verification_route(
        request: Request,
        user: AuthenticatedUser = Depends(require_authenticated_mutation),
    ) -> AuthActionMessageResponse:
        svc = _require_service()
        try:
            svc.request_email_verification(
                user=user,
                client_ip=extract_client_ip(request),
            )
        except AuthError as exc:
            raise _raise_auth_http(exc) from None
        return AuthActionMessageResponse(
            status="OK",
            message="Đã gửi hướng dẫn xác thực địa chỉ email.",
        )

    @router.post(
        "/verify-email/confirm",
        response_model=EmailVerificationConfirmResponse,
    )
    def confirm_email_verification_route(
        request: Request,
        body: EmailVerificationConfirmBody,
    ) -> EmailVerificationConfirmResponse:
        svc = _require_service()
        try:
            verified_at = svc.confirm_email_verification(
                token=body.token,
                client_ip=extract_client_ip(request),
            )
        except AuthError as exc:
            raise _raise_auth_http(exc) from None
        return EmailVerificationConfirmResponse(
            status="OK",
            email_verified=True,
            email_verified_at=verified_at,
        )

    @router.delete("/me", response_model=DataDeletionReceiptResponse)
    def delete_me(
        request: Request,
        response: Response,
        body: DeleteAccountRequest | None = Body(default=None),
        confirm_password_header: str | None = Header(
            default=None, alias="X-Confirm-Password"
        ),
        user: AuthenticatedUser = Depends(require_authenticated_user),
    ) -> DataDeletionReceiptResponse:
        verify_csrf_request(request)
        svc = _require_service()
        pw = (
            body.current_password
            if body is not None
            else (confirm_password_header or "")
        )
        confirm_email = body.confirm_email if body is not None else None
        reason = body.reason if body is not None else None
        try:
            receipt = svc.delete_account(
                user=user,
                current_password=pw,
                confirm_email=confirm_email,
                reason=reason,
                client_ip=extract_client_ip(request),
            )
        except AuthError as exc:
            raise _raise_auth_http(exc) from None
        invoke_user_erased_callbacks(request.app.state, user.user_id)
        response.delete_cookie(
            key=SESSION_COOKIE_NAME,
            path="/",
            httponly=True,
            secure=_cookie_secure_flag(),
            samesite="lax",
        )
        return DataDeletionReceiptResponse(
            request_id=receipt.request_id,
            status="COMPLETED",
            sla_days=receipt.sla_days,
            anonymized_audit_logs=receipt.anonymized_audit_logs,
            completed_at=receipt.completed_at,
            legal_basis=receipt.legal_basis,
        )

    default_oauth_service = GoogleOAuthService()
    resolved_oauth_getter = get_oauth_service or (lambda: default_oauth_service)
    router.include_router(
        create_google_oauth_router(
            get_auth_service=get_auth_service,
            get_oauth_service=resolved_oauth_getter,
            cookie_secure_flag=_cookie_secure_flag,
            to_profile_response=_to_profile_response,
        )
    )

    return router


def mount_identity_workspace_routers(
    api: "FastAPI",
    *,
    valkey_url: str | None = None,
    app_store: AppStoreProtocol | None = None,
    email_sender: TransactionalEmailSender | None = None,
) -> None:
    """Mount V3 auth and workspace routers lazily without breaking offline read-only boot."""
    lock = threading.Lock()
    api.state._app_store = app_store
    api.state._email_sender = email_sender
    api.state._rate_limiter = AuthRateLimiter(
        valkey_url=valkey_url,
        key_prefix="finintel:auth:fail",
    )
    api.state._register_rate_limiter = AuthRateLimiter(
        valkey_url=valkey_url,
        key_prefix="finintel:auth:register",
    )
    api.state._pwreset_rate_limiter = AuthRateLimiter(
        valkey_url=valkey_url,
        key_prefix="finintel:auth:pwreset",
    )
    api.state._export_rate_limiter = AuthRateLimiter(
        valkey_url=valkey_url,
        max_attempts=5,
        window_seconds=3600,
        key_prefix="finintel:auth:export",
    )
    api.state._google_oauth_service = GoogleOAuthService(valkey_url=valkey_url)

    def _resolve_store() -> AppStoreProtocol | None:
        existing = getattr(api.state, "_app_store", None)
        if existing is not None:
            return cast(AppStoreProtocol, existing)
        with lock:
            existing = getattr(api.state, "_app_store", None)
            if existing is not None:
                return cast(AppStoreProtocol, existing)
            from finintel.auth._pg_store import PostgresAppStore, resolve_app_pg_dsn

            dsn = resolve_app_pg_dsn()
            if not dsn:
                return None
            pg_store = PostgresAppStore(dsn=dsn)
            api.state._app_store = pg_store
            return pg_store

    def _resolve_auth_service() -> AuthService | None:
        store = _resolve_store()
        if store is None:
            return None
        cached = getattr(api.state, "_auth_service", None)
        if (
            isinstance(cached, AuthService)
            and getattr(api.state, "_auth_service_store", None) is store
        ):
            return cached
        sender = (
            getattr(api.state, "_email_sender", None) or build_default_email_sender()
        )

        def _on_sessions_revoked(
            user_id: UUID, session_ids: Sequence[UUID] | None
        ) -> None:
            hook = getattr(api.state, "_on_sessions_revoked", None)
            if callable(hook):
                hook(user_id, session_ids)
            for cb in getattr(api.state, "_on_sessions_revoked_callbacks", ()) or ():
                if callable(cb):
                    cb(user_id, session_ids)

        svc = AuthService(
            store,
            rate_limiter=api.state._rate_limiter,
            register_rate_limiter=api.state._register_rate_limiter,
            pwreset_rate_limiter=api.state._pwreset_rate_limiter,
            email_sender=sender,
            on_sessions_revoked=_on_sessions_revoked,
        )
        api.state._auth_service = svc
        api.state._auth_service_store = store
        return svc

    def _resolve_workspace_service() -> Any | None:
        from finintel.workspace.service import WorkspaceService

        store = _resolve_store()
        if store is None:
            return None
        cached = getattr(api.state, "_workspace_service", None)
        if (
            isinstance(cached, WorkspaceService)
            and getattr(api.state, "_workspace_service_store", None) is store
        ):
            return cached
        svc = WorkspaceService(store)
        api.state._workspace_service = svc
        api.state._workspace_service_store = store
        return svc

    api.state._resolve_app_store = _resolve_store
    api.state._resolve_auth_service = _resolve_auth_service
    api.state._resolve_workspace_service = _resolve_workspace_service

    from finintel.workspace.router import create_workspace_router

    api.include_router(
        create_auth_router(
            get_auth_service=_resolve_auth_service,
            get_oauth_service=lambda: cast(
                GoogleOAuthService, api.state._google_oauth_service
            ),
        )
    )
    api.include_router(
        create_workspace_router(
            get_workspace_service=_resolve_workspace_service,
            get_store=_resolve_store,
        )
    )


__all__ = ["create_auth_router", "mount_identity_workspace_routers"]
