"""Stateless HMAC-SHA256 email verification tokens and workflow helpers (B9)."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING
from uuid import UUID

from finintel.auth.email import DeliveryResult, TransactionalEmailSender
from finintel.auth.passwords import sha256_hex
from finintel.workspace.audit import record_audit_event

if TYPE_CHECKING:
    from finintel.auth._store import AppStoreProtocol
    from finintel.auth.dependencies import AuthenticatedUser
    from finintel.auth.rate_limit import AuthRateLimiter

DEFAULT_EMAIL_VERIFY_TTL_SECONDS = 86_400  # 24 hours
_EPHEMERAL_VERIFY_SECRET: str = secrets.token_urlsafe(32)


def _resolve_verify_secret(override: str | None = None) -> bytes:
    if override:
        return override.encode("utf-8")
    explicit = (
        os.getenv("FININTEL_EMAIL_VERIFY_SECRET", "").strip()
        or os.getenv("FININTEL_SESSION_SECRET", "").strip()
    )
    if explicit:
        return explicit.encode("utf-8")
    pg_dsn = os.getenv("FININTEL_APP_PG_DSN", "").strip()
    if pg_dsn:
        # Domain-separated PRF fallback so multi-worker Granian processes share
        # a consistent signing key when FININTEL_EMAIL_VERIFY_SECRET is omitted.
        return hmac.new(
            b"finintel-email-verify-subkey-v1",
            pg_dsn.encode("utf-8"),
            hashlib.sha256,
        ).digest()
    return _EPHEMERAL_VERIFY_SECRET.encode("utf-8")


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(segment: str) -> bytes:
    padded = segment + "=" * (-len(segment) % 4)
    return base64.urlsafe_b64decode(padded.encode("ascii"))


def issue_email_verification_token(
    *,
    user_id: UUID,
    email_sha256: str,
    now: datetime | None = None,
    ttl_seconds: int = DEFAULT_EMAIL_VERIFY_TTL_SECONDS,
    secret: str | None = None,
) -> tuple[str, datetime]:
    """Issue a URL-safe stateless HMAC-SHA256 verification token bound to ``(user_id, email_sha256, exp)``."""
    ref_now = now or datetime.now(UTC)
    expires_at = ref_now + timedelta(seconds=max(60, int(ttl_seconds)))
    payload = {
        "pur": "email_verify",
        "uid": str(user_id),
        "emh": email_sha256.strip().lower(),
        "exp": int(expires_at.timestamp()),
    }
    payload_b64 = _b64url_encode(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    )
    sig = hmac.new(
        _resolve_verify_secret(secret),
        payload_b64.encode("ascii"),
        hashlib.sha256,
    ).digest()
    sig_b64 = _b64url_encode(sig)
    return f"{payload_b64}.{sig_b64}", expires_at


def verify_email_verification_token(
    token: str,
    *,
    now: datetime | None = None,
    secret: str | None = None,
) -> tuple[UUID, str]:
    """Validate signature & expiry in constant time; return ``(user_id, email_sha256)`` or raise ``ValueError``."""
    cleaned = token.strip()
    if "." not in cleaned:
        raise ValueError("Invalid email verification token format.")
    payload_b64, sig_b64 = cleaned.split(".", 1)
    if not payload_b64 or not sig_b64:
        raise ValueError("Malformed email verification token.")
    expected_sig = hmac.new(
        _resolve_verify_secret(secret),
        payload_b64.encode("ascii"),
        hashlib.sha256,
    ).digest()
    expected_b64 = _b64url_encode(expected_sig)
    if not hmac.compare_digest(sig_b64, expected_b64):
        raise ValueError("Invalid email verification signature.")
    try:
        raw_payload = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
    except Exception as exc:
        raise ValueError("Invalid email verification payload.") from exc
    if not isinstance(raw_payload, dict) or raw_payload.get("pur") != "email_verify":
        raise ValueError("Invalid email verification purpose.")
    exp_raw = raw_payload.get("exp")
    uid_raw = raw_payload.get("uid")
    emh_raw = raw_payload.get("emh")
    if (
        not isinstance(exp_raw, int)
        or not isinstance(uid_raw, str)
        or not isinstance(emh_raw, str)
    ):
        raise ValueError("Incomplete email verification claims.")
    ref_now = now or datetime.now(UTC)
    if exp_raw <= int(ref_now.timestamp()):
        raise ValueError("Email verification token has expired.")
    try:
        uid = UUID(uid_raw)
    except ValueError as exc:
        raise ValueError("Invalid email verification user_id.") from exc
    return uid, emh_raw.strip().lower()


def execute_request_email_verification(
    *,
    store: AppStoreProtocol,
    rate_limiter: AuthRateLimiter,
    email_sender: TransactionalEmailSender,
    user: AuthenticatedUser,
    client_ip: str = "",
) -> tuple[int, str, dict[str, str]] | None:
    """Rate-limit, issue HMAC verification token, and send verification email. Returns error tuple on failure."""
    ip_hash = sha256_hex(client_ip or "unknown")
    subject_hash = sha256_hex(f"verify_req:{user.user_id}")
    allowed, retry_after = rate_limiter.check_allowed(ip_hash, subject_hash)
    if not allowed:
        return (
            429,
            "Quá nhiều yêu cầu gửi email xác thực. Vui lòng thử lại sau.",
            {"Retry-After": str(retry_after)},
        )
    rate_limiter.record_failure(ip_hash, subject_hash)
    db_user = store.get_user_by_id(user.user_id)
    if db_user is None or not db_user.is_active:
        return (404, "Tài khoản không tồn tại.", {})
    if db_user.email_verified_at is not None:
        return None
    raw_tok, _exp = issue_email_verification_token(
        user_id=db_user.user_id,
        email_sha256=db_user.email_sha256,
    )
    expires_hours = max(1, DEFAULT_EMAIL_VERIFY_TTL_SECONDS // 3600)
    delivery = email_sender.send_email_verification(
        to_email=db_user.email,
        token=raw_tok,
        expires_in_hours=expires_hours,
    )
    ok = delivery.ok if isinstance(delivery, DeliveryResult) else True
    record_audit_event(
        store,
        actor_user_id=db_user.user_id,
        actor_role=db_user.role.value,
        action="AUTH_EMAIL_VERIFICATION_REQUESTED",
        resource_type="user",
        resource_id=str(db_user.user_id),
        outcome="SUCCESS" if ok else "DELIVERY_FAILED",
        client_ip=client_ip,
    )
    return None


def execute_confirm_email_verification(
    *,
    store: AppStoreProtocol,
    rate_limiter: AuthRateLimiter,
    token: str,
    client_ip: str = "",
) -> tuple[datetime | None, tuple[int, str, dict[str, str]] | None]:
    """Verify HMAC token, mark user email verified, and emit audit log."""
    ip_hash = sha256_hex(client_ip or "unknown")
    scope_hash = sha256_hex("verify_confirm")
    allowed, retry_after = rate_limiter.check_allowed(ip_hash, scope_hash)
    if not allowed:
        return None, (
            429,
            "Quá nhiều lần thử xác thực email. Vui lòng thử lại sau.",
            {"Retry-After": str(retry_after)},
        )
    try:
        uid, token_email_sha = verify_email_verification_token(token)
    except ValueError:
        rate_limiter.record_failure(ip_hash, scope_hash)
        return None, (400, "Mã xác thực email không hợp lệ hoặc đã hết hạn.", {})

    db_user = store.get_user_by_id(uid)
    if (
        db_user is None
        or not db_user.is_active
        or not hmac.compare_digest(db_user.email_sha256.lower(), token_email_sha)
    ):
        rate_limiter.record_failure(ip_hash, scope_hash)
        return None, (400, "Mã xác thực email không hợp lệ hoặc đã hết hạn.", {})

    now = datetime.now(UTC)
    updated = store.mark_email_verified(user_id=uid, verified_at=now)
    if updated is None:
        return None, (400, "Không thể xác thực tài khoản.", {})
    verified_ts = updated.email_verified_at or now
    record_audit_event(
        store,
        actor_user_id=updated.user_id,
        actor_role=updated.role.value,
        action="AUTH_EMAIL_VERIFIED",
        resource_type="user",
        resource_id=str(updated.user_id),
        outcome="SUCCESS",
        client_ip=client_ip,
    )
    return verified_ts, None


__all__ = [
    "DEFAULT_EMAIL_VERIFY_TTL_SECONDS",
    "execute_confirm_email_verification",
    "execute_request_email_verification",
    "issue_email_verification_token",
    "verify_email_verification_token",
]
