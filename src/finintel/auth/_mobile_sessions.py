"""Mobile Bearer session lifecycle, device label sanitization, and 60s grace-window rotation."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

from finintel.auth._store import AppStoreProtocol, SessionRecord
from finintel.auth.passwords import (
    constant_time_equals,
    generate_opaque_token,
    sha256_hex,
)
from finintel.workspace.audit import record_audit_event

if TYPE_CHECKING:
    from finintel.auth.service import AuthService, UserProfileView

MOBILE_SESSION_TTL_DAYS = 7
MOBILE_SESSION_MAX_TTL_DAYS = 30
TOKEN_ROTATION_GRACE_SECONDS = 60
MAX_DEVICE_LABEL_LENGTH = 48


@dataclass(frozen=True)
class MobileLoginResult:
    """Result of an authenticated mobile Bearer login."""

    session_token: str
    expires_at: datetime
    max_expires_at: datetime
    device_label: str | None
    profile: UserProfileView


@dataclass(frozen=True)
class MobileRefreshResult:
    """Result of rotating an active mobile Bearer session token."""

    session_token: str
    expires_at: datetime


def sanitize_device_label(raw: str | None) -> str | None:
    """Strip control/non-printable characters and cap device label at 48 characters."""
    if raw is None:
        return None
    printable = "".join(
        ch for ch in raw if ch.isprintable() and ord(ch) >= 0x20 and ord(ch) != 0x7F
    )
    cleaned = printable.strip()[:MAX_DEVICE_LABEL_LENGTH].strip()
    return cleaned or None


def resolve_session_with_grace(
    store: AppStoreProtocol,
    raw_token: str,
    *,
    now: datetime,
    on_sessions_revoked: Callable[[UUID, Sequence[UUID] | None], object] | None = None,
) -> SessionRecord | None:
    """Resolve an active session by current or 60s-grace previous token hash.

    Enforces ``max_expires_at`` ceiling when present and revokes the entire session
    if a rotated previous token is replayed outside the ``[0, 60]`` second grace window.
    """
    if not raw_token or len(raw_token) > 256:
        return None
    token_hash = sha256_hex(raw_token)
    sess = store.get_session_by_any_token_hash(token_hash)
    if sess is None or sess.revoked_at is not None or sess.expires_at <= now:
        return None
    if sess.max_expires_at is not None and now >= sess.max_expires_at:
        return None

    if constant_time_equals(sess.token_sha256, token_hash):
        return sess

    if sess.previous_token_sha256 is not None and constant_time_equals(
        sess.previous_token_sha256, token_hash
    ):
        if sess.rotated_at is not None:
            delta_seconds = (now - sess.rotated_at).total_seconds()
            if 0.0 <= delta_seconds <= TOKEN_ROTATION_GRACE_SECONDS:
                return sess
        revoked = store.revoke_session(
            user_id=sess.user_id,
            session_id=sess.session_id,
            revoked_at=now,
        )
        if revoked and on_sessions_revoked is not None:
            on_sessions_revoked(sess.user_id, [sess.session_id])
        user = store.get_user_by_id(sess.user_id)
        actor_role = user.role.value if user is not None else "USER"
        record_audit_event(
            store,
            actor_user_id=sess.user_id,
            actor_role=actor_role,
            action="AUTH_MOBILE_TOKEN_REUSE_REVOKED",
            resource_type="session",
            resource_id=str(sess.session_id),
            outcome="DENIED",
        )
        return None

    return None


def mobile_login(
    store: AppStoreProtocol,
    service: AuthService,
    *,
    email: str,
    password: str,
    device_label: str | None,
    client_ip: str,
    user_agent: str,
) -> MobileLoginResult:
    """Authenticate credentials and issue an opaque mobile Bearer session (+7d/+30d max)."""
    user = service._verify_login_credentials(
        email=email,
        password=password,
        client_ip=client_ip,
    )
    now = datetime.now(UTC)
    raw_token = generate_opaque_token(32)
    expires_at = now + timedelta(days=MOBILE_SESSION_TTL_DAYS)
    max_expires_at = now + timedelta(days=MOBILE_SESSION_MAX_TTL_DAYS)
    clean_label = sanitize_device_label(device_label)
    ip_hash = sha256_hex(client_ip or "unknown")

    session = SessionRecord(
        session_id=uuid4(),
        user_id=user.user_id,
        token_sha256=sha256_hex(raw_token),
        user_agent_hash=sha256_hex(user_agent) if user_agent else None,
        ip_hash=ip_hash,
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
        action="AUTH_MOBILE_LOGIN_SUCCESS",
        resource_type="session",
        resource_id=str(session.session_id),
        outcome="SUCCESS",
        client_ip=client_ip,
        metadata={"transport": "bearer"},
    )
    return MobileLoginResult(
        session_token=raw_token,
        expires_at=expires_at,
        max_expires_at=max_expires_at,
        device_label=clean_label,
        profile=service._build_profile_view(user),
    )


def refresh_mobile_session(
    store: AppStoreProtocol,
    *,
    raw_token: str,
    client_ip: str,
    on_sessions_revoked: Callable[[UUID, Sequence[UUID] | None], object] | None = None,
) -> MobileRefreshResult:
    """Rotate a mobile Bearer session token, extending ``expires_at`` up to ``max_expires_at``."""
    from finintel.auth.service import AuthError

    now = datetime.now(UTC)
    sess = resolve_session_with_grace(
        store,
        raw_token,
        now=now,
        on_sessions_revoked=on_sessions_revoked,
    )
    if sess is None or sess.max_expires_at is None or now >= sess.max_expires_at:
        raise AuthError(401, "Phiên đăng nhập di động không hợp lệ hoặc đã hết hạn.")

    token_hash = sha256_hex(raw_token)
    if not constant_time_equals(sess.token_sha256, token_hash):
        raise AuthError(401, "Phiên đăng nhập di động không hợp lệ hoặc đã hết hạn.")

    user = store.get_user_by_id(sess.user_id)
    if user is None or not user.is_active:
        raise AuthError(401, "Phiên đăng nhập di động không hợp lệ hoặc đã hết hạn.")

    new_raw_token = generate_opaque_token(32)
    new_token_hash = sha256_hex(new_raw_token)
    new_expires_at = min(
        now + timedelta(days=MOBILE_SESSION_TTL_DAYS),
        sess.max_expires_at,
    )
    rotated = store.rotate_session_token(
        session_id=sess.session_id,
        expected_token_sha256=token_hash,
        new_token_sha256=new_token_hash,
        rotated_at=now,
        new_expires_at=new_expires_at,
    )
    if rotated is None:
        raise AuthError(401, "Phiên đăng nhập di động không hợp lệ hoặc đã hết hạn.")

    record_audit_event(
        store,
        actor_user_id=user.user_id,
        actor_role=user.role.value,
        action="AUTH_MOBILE_REFRESH",
        resource_type="session",
        resource_id=str(sess.session_id),
        outcome="SUCCESS",
        client_ip=client_ip,
    )
    return MobileRefreshResult(
        session_token=new_raw_token,
        expires_at=rotated.expires_at,
    )


__all__ = [
    "MAX_DEVICE_LABEL_LENGTH",
    "MOBILE_SESSION_MAX_TTL_DAYS",
    "MOBILE_SESSION_TTL_DAYS",
    "MobileLoginResult",
    "MobileRefreshResult",
    "TOKEN_ROTATION_GRACE_SECONDS",
    "mobile_login",
    "refresh_mobile_session",
    "resolve_session_with_grace",
    "sanitize_device_label",
]
