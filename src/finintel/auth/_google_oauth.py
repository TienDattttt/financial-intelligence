"""Backend-driven Google OAuth 2.0 + PKCE service for Web and standalone Mobile APK."""

from __future__ import annotations

import base64
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
import hashlib
import importlib
import json
import logging
import os
import threading
import time
from typing import Any, Literal
from urllib.parse import urlencode
from uuid import UUID, uuid4

from finintel.auth._mobile_sessions import (
    MOBILE_SESSION_MAX_TTL_DAYS,
    MOBILE_SESSION_TTL_DAYS,
    MobileLoginResult,
    sanitize_device_label,
)
from finintel.auth._store import (
    ConsentDbRecord,
    DuplicateResourceError,
    SessionRecord,
    UserRecord,
)
from finintel.auth.dependencies import UserRole
from finintel.auth.passwords import (
    generate_opaque_token,
    make_unusable_oauth_password_hash,
    sha256_hex,
)
from finintel.auth.service import (
    SESSION_TTL_DAYS,
    AuthError,
    AuthService,
    normalize_email,
)
from finintel.domain.compliance import CURRENT_CONSENT_POLICY_VERSION, ConsentPurpose
from finintel.workspace.audit import record_audit_event

logger = logging.getLogger("finintel.auth.google_oauth")

GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"

OAUTH_STATE_TTL_SECONDS = 600
MOBILE_TICKET_TTL_SECONDS = 60
MOBILE_DEEP_LINK_CALLBACK = "finintel://auth/google-callback"

OAuthPlatform = Literal["web", "mobile"]


@dataclass(frozen=True, slots=True)
class GoogleOAuthConfig:
    """Runtime Google OAuth 2.0 Web Client credentials."""

    client_id: str
    client_secret: str
    explicit_redirect_uri: str | None = None

    @classmethod
    def from_env(cls) -> GoogleOAuthConfig | None:
        client_id = os.getenv("FININTEL_GOOGLE_CLIENT_ID", "").strip()
        client_secret = os.getenv("FININTEL_GOOGLE_CLIENT_SECRET", "").strip()
        if not client_id or not client_secret:
            return None
        redirect_override = (
            os.getenv("FININTEL_GOOGLE_REDIRECT_URI", "").strip() or None
        )
        return cls(
            client_id=client_id,
            client_secret=client_secret,
            explicit_redirect_uri=redirect_override,
        )


@dataclass(frozen=True, slots=True)
class GoogleUserProfile:
    """Verified identity claims retrieved from Google OpenID Connect userinfo."""

    sub: str
    email: str
    email_verified: bool
    display_name: str


@dataclass(frozen=True, slots=True)
class _PendingOAuthState:
    platform: OAuthPlatform
    code_verifier: str
    next_path: str
    device_label: str | None
    redirect_uri: str


class OAuthCallbackError(Exception):
    """Structured OAuth callback error carrying target platform and reason code."""

    def __init__(self, platform: OAuthPlatform, code: str) -> None:
        super().__init__(code)
        self.platform: OAuthPlatform = platform
        self.code = code


def compute_pkce_s256_challenge(code_verifier: str) -> str:
    """Compute RFC 7636 S256 ``code_challenge`` from ASCII ``code_verifier``."""
    digest = hashlib.sha256(code_verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def sanitize_oauth_next_path(raw: str | None) -> str:
    """Prevent open redirects by restricting post-login ``next`` to safe local paths."""
    if raw is None:
        return "/"
    candidate = raw.strip()
    if (
        not candidate
        or len(candidate) > 512
        or not candidate.startswith("/")
        or candidate.startswith("//")
        or candidate.startswith("/\\")
        or "://" in candidate
        or "\r" in candidate
        or "\n" in candidate
        or candidate.startswith("/api/")
    ):
        return "/"
    return candidate


def platform_from_state(raw_state: str | None) -> OAuthPlatform:
    """Infer intended OAuth client platform from state prefix even if expired/replayed."""
    if raw_state and raw_state.strip().startswith("m_"):
        return "mobile"
    return "web"


def build_oauth_error_redirect_url(platform: OAuthPlatform, error_code: str) -> str:
    """Build safe browser redirect URL for failed or cancelled OAuth callbacks."""
    safe_code = (
        "".join(ch for ch in error_code.strip().lower() if ch.isalnum() or ch == "_")[
            :48
        ]
        or "oauth_failed"
    )
    if platform == "mobile":
        return f"{MOBILE_DEEP_LINK_CALLBACK}?{urlencode({'error': safe_code})}"
    return f"/auth/login?{urlencode({'oauth_error': safe_code})}"


class _SingleUseOAuthStore:
    """Valkey-backed single-use key-value store with thread-safe in-memory fallback."""

    def __init__(
        self,
        *,
        valkey_url: str | None = None,
        key_prefix: str = "finintel:auth:oauth",
    ) -> None:
        resolved = (
            (os.getenv("FININTEL_VALKEY_URL") or os.getenv("FININTEL_REDIS_URL") or "")
            if valkey_url is None
            else valkey_url
        )
        self._valkey_url = resolved.strip() or None
        self._key_prefix = key_prefix.strip().rstrip(":")
        self._lock = threading.Lock()
        self._memory: dict[str, tuple[float, str]] = {}
        self._redis_client: Any | None = None

    def _get_redis(self) -> Any | None:
        if not self._valkey_url:
            return None
        if self._redis_client is not None:
            return self._redis_client
        try:
            redis_mod = importlib.import_module("redis")
            self._redis_client = redis_mod.Redis.from_url(
                self._valkey_url,
                socket_connect_timeout=1.0,
                socket_timeout=1.0,
                decode_responses=True,
            )
            return self._redis_client
        except Exception:
            return None

    def _full_key(self, key: str) -> str:
        return f"{self._key_prefix}:{key}"

    def put(self, key: str, payload: dict[str, Any], *, ttl_seconds: int) -> None:
        encoded = json.dumps(payload, separators=(",", ":"))
        full_key = self._full_key(key)
        client = self._get_redis()
        if client is not None:
            try:
                client.setex(full_key, max(1, ttl_seconds), encoded)
                return
            except Exception:
                pass

        now = time.monotonic()
        expires_at = now + max(1, ttl_seconds)
        with self._lock:
            expired_keys = [k for k, (exp, _) in self._memory.items() if exp <= now]
            for k in expired_keys:
                self._memory.pop(k, None)
            self._memory[full_key] = (expires_at, encoded)

    def pop(self, key: str) -> dict[str, Any] | None:
        if not key or len(key) > 256:
            return None
        full_key = self._full_key(key)
        raw_value: str | None = None
        client = self._get_redis()
        if client is not None:
            try:
                if hasattr(client, "getdel"):
                    fetched = client.getdel(full_key)
                    raw_value = str(fetched) if fetched is not None else None
                else:
                    pipe = client.pipeline()
                    pipe.get(full_key)
                    pipe.delete(full_key)
                    res = pipe.execute()
                    raw_value = str(res[0]) if res and res[0] is not None else None
                if raw_value is not None:
                    loaded = json.loads(raw_value)
                    return loaded if isinstance(loaded, dict) else None
            except Exception:
                pass

        now = time.monotonic()
        with self._lock:
            entry = self._memory.pop(full_key, None)
        if entry is None:
            return None
        expires_at, encoded = entry
        if expires_at <= now:
            return None
        try:
            loaded_mem = json.loads(encoded)
            return loaded_mem if isinstance(loaded_mem, dict) else None
        except Exception:
            return None


class GoogleOAuthService:
    """Coordinates PKCE authorization URLs, code exchange, and single-use mobile tickets."""

    def __init__(self, *, valkey_url: str | None = None) -> None:
        self._kv = _SingleUseOAuthStore(valkey_url=valkey_url)

    def is_enabled(self) -> bool:
        return GoogleOAuthConfig.from_env() is not None

    def resolve_redirect_uri(self, *, fallback_origin: str) -> str:
        cfg = GoogleOAuthConfig.from_env()
        if cfg is not None and cfg.explicit_redirect_uri:
            return cfg.explicit_redirect_uri
        env_public = os.getenv("FININTEL_APP_PUBLIC_URL", "").strip().rstrip("/")
        base = env_public or fallback_origin.strip().rstrip("/")
        return f"{base}/api/v3/auth/google/callback"

    def start_authorization(
        self,
        *,
        platform: OAuthPlatform,
        next_path: str | None,
        device_label: str | None,
        fallback_origin: str,
    ) -> str:
        cfg = GoogleOAuthConfig.from_env()
        if cfg is None:
            raise AuthError(
                503,
                "Đăng nhập Google OAuth hiện chưa được cấu hình trên máy chủ.",
            )

        redirect_uri = self.resolve_redirect_uri(fallback_origin=fallback_origin)
        code_verifier = generate_opaque_token(48)
        code_challenge = compute_pkce_s256_challenge(code_verifier)
        prefix = "m_" if platform == "mobile" else "w_"
        state = f"{prefix}{generate_opaque_token(32)}"
        safe_next = sanitize_oauth_next_path(next_path)
        clean_label = sanitize_device_label(device_label)

        self._kv.put(
            f"state:{state}",
            {
                "platform": platform,
                "code_verifier": code_verifier,
                "next_path": safe_next,
                "device_label": clean_label,
                "redirect_uri": redirect_uri,
            },
            ttl_seconds=OAUTH_STATE_TTL_SECONDS,
        )

        query = urlencode(
            {
                "client_id": cfg.client_id,
                "redirect_uri": redirect_uri,
                "response_type": "code",
                "scope": "openid email profile",
                "state": state,
                "code_challenge": code_challenge,
                "code_challenge_method": "S256",
                "prompt": "select_account",
            }
        )
        return f"{GOOGLE_AUTH_URL}?{query}"

    def exchange_code_for_profile(
        self,
        *,
        code: str,
        code_verifier: str,
        redirect_uri: str,
    ) -> GoogleUserProfile:
        cfg = GoogleOAuthConfig.from_env()
        if cfg is None:
            raise AuthError(
                503,
                "Đăng nhập Google OAuth hiện chưa được cấu hình trên máy chủ.",
            )
        token_url = (
            os.getenv("FININTEL_GOOGLE_TOKEN_URL", GOOGLE_TOKEN_URL).strip()
            or GOOGLE_TOKEN_URL
        )
        userinfo_url = (
            os.getenv("FININTEL_GOOGLE_USERINFO_URL", GOOGLE_USERINFO_URL).strip()
            or GOOGLE_USERINFO_URL
        )
        httpx_mod = importlib.import_module("httpx")
        with httpx_mod.Client(timeout=8.0, follow_redirects=False) as client:
            token_resp = client.post(
                token_url,
                data={
                    "code": code,
                    "client_id": cfg.client_id,
                    "client_secret": cfg.client_secret,
                    "redirect_uri": redirect_uri,
                    "grant_type": "authorization_code",
                    "code_verifier": code_verifier,
                },
            )
            token_resp.raise_for_status()
            token_json = token_resp.json()
            access_token = str(token_json.get("access_token") or "").strip()
            if not access_token:
                raise ValueError("Missing access_token in Google OAuth token response.")

            userinfo_resp = client.get(
                userinfo_url,
                headers={"Authorization": f"Bearer {access_token}"},
            )
            userinfo_resp.raise_for_status()
            info = userinfo_resp.json()

        raw_sub = str(info.get("sub") or "").strip()
        raw_email = str(info.get("email") or "").strip()
        raw_verified = info.get("email_verified") is True
        raw_name = str(info.get("name") or "").strip()
        if not raw_sub or not raw_email:
            raise ValueError("Google userinfo missing sub or email.")
        return GoogleUserProfile(
            sub=raw_sub,
            email=raw_email,
            email_verified=raw_verified,
            display_name=raw_name,
        )

    def _consume_state(self, state: str | None) -> _PendingOAuthState:
        inferred = platform_from_state(state)
        if not state:
            raise OAuthCallbackError(inferred, "invalid_state")
        payload = self._kv.pop(f"state:{state.strip()}")
        if payload is None:
            raise OAuthCallbackError(inferred, "invalid_state")
        raw_platform = str(payload.get("platform") or "web")
        platform: OAuthPlatform = "mobile" if raw_platform == "mobile" else "web"
        code_verifier = str(payload.get("code_verifier") or "").strip()
        redirect_uri = str(payload.get("redirect_uri") or "").strip()
        if not code_verifier or not redirect_uri:
            raise OAuthCallbackError(platform, "invalid_state")
        next_path = sanitize_oauth_next_path(str(payload.get("next_path") or "/"))
        raw_label = payload.get("device_label")
        device_label = sanitize_device_label(str(raw_label)) if raw_label else None
        return _PendingOAuthState(
            platform=platform,
            code_verifier=code_verifier,
            next_path=next_path,
            device_label=device_label,
            redirect_uri=redirect_uri,
        )

    def _provision_or_link_user(
        self,
        *,
        auth_service: AuthService,
        profile: GoogleUserProfile,
        platform: OAuthPlatform,
        client_ip: str,
    ) -> UserRecord:
        if not profile.email_verified:
            raise OAuthCallbackError(platform, "unverified_email")
        try:
            clean_email = normalize_email(profile.email)
        except ValueError as exc:
            raise OAuthCallbackError(platform, "invalid_email") from exc

        store = auth_service._store
        now = datetime.now(UTC)
        existing = store.get_user_by_email(clean_email)
        if existing is not None:
            if not existing.is_active:
                record_audit_event(
                    store,
                    actor_user_id=existing.user_id,
                    actor_role=existing.role.value,
                    action="AUTH_GOOGLE_LOGIN_DENIED",
                    resource_type="user",
                    resource_id=str(existing.user_id),
                    outcome="DENIED",
                    client_ip=client_ip,
                )
                raise OAuthCallbackError(platform, "account_disabled")

            target_user = existing
            if target_user.email_verified_at is None:
                verified = store.mark_email_verified(
                    user_id=target_user.user_id,
                    verified_at=now,
                )
                if verified is not None:
                    target_user = verified

            consents = store.list_user_consents(target_user.user_id)
            has_core = any(
                c.purpose == ConsentPurpose.ACCOUNT_CORE
                and c.granted
                and c.withdrawn_at is None
                for c in consents
            )
            if not has_core:
                store.upsert_consent(
                    ConsentDbRecord(
                        consent_id=uuid4(),
                        user_id=target_user.user_id,
                        purpose=ConsentPurpose.ACCOUNT_CORE,
                        policy_version=CURRENT_CONSENT_POLICY_VERSION.version,
                        granted=True,
                        source_channel=f"google_oauth_{platform}",
                        recorded_at=now,
                        withdrawn_at=None,
                    )
                )

            store.clear_failed_logins(user_id=target_user.user_id)
            auth_service._rate_limiter.reset(
                sha256_hex(client_ip or "unknown"),
                target_user.email_sha256,
            )
            return target_user

        user_id = uuid4()
        email_hash = sha256_hex(clean_email)
        fallback_name = clean_email.split("@", 1)[0]
        clean_name = (profile.display_name.strip()[:80] or fallback_name[:80]).strip()
        random_pw_hash = make_unusable_oauth_password_hash()
        core_consent = ConsentDbRecord(
            consent_id=uuid4(),
            user_id=user_id,
            purpose=ConsentPurpose.ACCOUNT_CORE,
            policy_version=CURRENT_CONSENT_POLICY_VERSION.version,
            granted=True,
            source_channel=f"google_oauth_{platform}",
            recorded_at=now,
            withdrawn_at=None,
        )
        try:
            created = store.create_user(
                user_id=user_id,
                email=clean_email,
                email_sha256=email_hash,
                display_name=clean_name,
                password_hash=random_pw_hash,
                role=UserRole.USER,
                consents=[core_consent],
            )
        except DuplicateResourceError:
            raced = store.get_user_by_email(clean_email)
            if raced is None or not raced.is_active:
                raise OAuthCallbackError(platform, "oauth_conflict") from None
            created = raced

        verified_created = store.mark_email_verified(
            user_id=created.user_id,
            verified_at=now,
        )
        return verified_created or created

    def complete_callback(
        self,
        *,
        auth_service: AuthService,
        code: str | None,
        state: str | None,
        upstream_error: str | None,
        client_ip: str,
        user_agent: str,
    ) -> tuple[OAuthPlatform, str, str | None]:
        """Process OAuth callback and return ``(platform, redirect_url, web_session_token)``."""
        if upstream_error:
            pending_Platform = platform_from_state(state)
            if state:
                self._kv.pop(f"state:{state.strip()}")
            err_code = (
                "cancelled"
                if upstream_error.strip() == "access_denied"
                else "upstream_error"
            )
            raise OAuthCallbackError(pending_Platform, err_code)

        pending = self._consume_state(state)
        if not code or not code.strip():
            raise OAuthCallbackError(pending.platform, "missing_code")

        try:
            profile = self.exchange_code_for_profile(
                code=code.strip(),
                code_verifier=pending.code_verifier,
                redirect_uri=pending.redirect_uri,
            )
        except AuthError:
            raise
        except Exception as exc:
            logger.warning(
                "Google OAuth code exchange failed (%s).",
                type(exc).__name__,
            )
            raise OAuthCallbackError(pending.platform, "exchange_failed") from exc

        user = self._provision_or_link_user(
            auth_service=auth_service,
            profile=profile,
            platform=pending.platform,
            client_ip=client_ip,
        )
        store = auth_service._store
        now = datetime.now(UTC)

        if pending.platform == "mobile":
            ticket = generate_opaque_token(32)
            self._kv.put(
                f"ticket:{ticket}",
                {
                    "user_id": str(user.user_id),
                    "device_label": pending.device_label,
                },
                ttl_seconds=MOBILE_TICKET_TTL_SECONDS,
            )
            record_audit_event(
                store,
                actor_user_id=user.user_id,
                actor_role=user.role.value,
                action="AUTH_GOOGLE_LOGIN_SUCCESS",
                resource_type="user",
                resource_id=str(user.user_id),
                outcome="SUCCESS",
                client_ip=client_ip,
                metadata={"platform": "mobile", "stage": "ticket_issued"},
            )
            redirect_url = (
                f"{MOBILE_DEEP_LINK_CALLBACK}?{urlencode({'ticket': ticket})}"
            )
            return ("mobile", redirect_url, None)

        raw_token = generate_opaque_token(32)
        session = SessionRecord(
            session_id=uuid4(),
            user_id=user.user_id,
            token_sha256=sha256_hex(raw_token),
            user_agent_hash=sha256_hex(user_agent) if user_agent else None,
            ip_hash=sha256_hex(client_ip or "unknown"),
            created_at=now,
            last_seen_at=now,
            expires_at=now + timedelta(days=SESSION_TTL_DAYS),
            revoked_at=None,
        )
        store.create_session(session)
        record_audit_event(
            store,
            actor_user_id=user.user_id,
            actor_role=user.role.value,
            action="AUTH_GOOGLE_LOGIN_SUCCESS",
            resource_type="session",
            resource_id=str(session.session_id),
            outcome="SUCCESS",
            client_ip=client_ip,
            metadata={"platform": "web"},
        )
        return ("web", pending.next_path, raw_token)

    def exchange_mobile_ticket(
        self,
        *,
        auth_service: AuthService,
        ticket: str,
        device_label: str | None,
        client_ip: str,
        user_agent: str,
    ) -> MobileLoginResult:
        clean_ticket = ticket.strip()
        payload = self._kv.pop(f"ticket:{clean_ticket}") if clean_ticket else None
        if payload is None:
            raise AuthError(
                401,
                "Mã xác thực phiên Google di động không hợp lệ hoặc đã hết hạn.",
            )

        try:
            user_id = UUID(str(payload.get("user_id") or ""))
        except ValueError as exc:
            raise AuthError(
                401,
                "Mã xác thực phiên Google di động không hợp lệ.",
            ) from exc

        store = auth_service._store
        user = store.get_user_by_id(user_id)
        if user is None or not user.is_active:
            raise AuthError(401, "Tài khoản không tồn tại hoặc đã bị vô hiệu hóa.")

        now = datetime.now(UTC)
        raw_token = generate_opaque_token(32)
        expires_at = now + timedelta(days=MOBILE_SESSION_TTL_DAYS)
        max_expires_at = now + timedelta(days=MOBILE_SESSION_MAX_TTL_DAYS)
        stored_label = payload.get("device_label")
        clean_label = sanitize_device_label(
            device_label
            if device_label is not None
            else (str(stored_label) if stored_label else None)
        )

        session = SessionRecord(
            session_id=uuid4(),
            user_id=user.user_id,
            token_sha256=sha256_hex(raw_token),
            user_agent_hash=sha256_hex(user_agent) if user_agent else None,
            ip_hash=sha256_hex(client_ip or "unknown"),
            created_at=now,
            last_seen_at=now,
            expires_at=expires_at,
            revoked_at=None,
            device_label=clean_label,
            max_expires_at=max_expires_at,
            previous_token_sha256=None,
            rotated_at=None,
        )
        store.create_session(session)
        record_audit_event(
            store,
            actor_user_id=user.user_id,
            actor_role=user.role.value,
            action="AUTH_MOBILE_GOOGLE_EXCHANGE_SUCCESS",
            resource_type="session",
            resource_id=str(session.session_id),
            outcome="SUCCESS",
            client_ip=client_ip,
            metadata={"transport": "bearer", "provider": "google"},
        )
        return MobileLoginResult(
            session_token=raw_token,
            expires_at=expires_at,
            max_expires_at=max_expires_at,
            device_label=clean_label,
            profile=auth_service._build_profile_view(user),
        )


__all__ = [
    "GOOGLE_AUTH_URL",
    "GOOGLE_TOKEN_URL",
    "GOOGLE_USERINFO_URL",
    "GoogleOAuthConfig",
    "GoogleOAuthService",
    "GoogleUserProfile",
    "MOBILE_DEEP_LINK_CALLBACK",
    "OAuthCallbackError",
    "OAuthPlatform",
    "build_oauth_error_redirect_url",
    "compute_pkce_s256_challenge",
    "platform_from_state",
    "sanitize_oauth_next_path",
]
