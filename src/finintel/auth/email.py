"""Transactional email adapter for auth workflows (Resend Free + offline outbox)."""

from __future__ import annotations

from dataclasses import dataclass
import logging
import os
from typing import Protocol
from urllib.parse import quote

from finintel.auth.passwords import sha256_hex

logger = logging.getLogger("finintel.auth.email")

RESEND_API_URL = "https://api.resend.com/emails"
DEFAULT_EMAIL_FROM = "FinIntel <noreply@finintel.local>"
DEFAULT_APP_PUBLIC_URL = "https://app.finintel.vn"


def resolve_app_public_url(override: str | None = None) -> str:
    """Resolve canonical public web origin without trailing slash."""
    raw = (
        override
        if override is not None
        else os.getenv("FININTEL_APP_PUBLIC_URL", DEFAULT_APP_PUBLIC_URL)
    )
    cleaned = raw.strip().rstrip("/")
    return cleaned or DEFAULT_APP_PUBLIC_URL


@dataclass(frozen=True, slots=True)
class DeliveryResult:
    """Structured result of attempting a transactional email delivery."""

    ok: bool
    error: str | None = None


class TransactionalEmailSender(Protocol):
    """Protocol for transactional auth email delivery."""

    def send_password_reset_email(
        self, *, to_email: str, reset_token: str, expires_minutes: int
    ) -> DeliveryResult:
        """Deliver a short-lived password reset token to ``to_email``."""

    def send_email_verification(
        self, *, to_email: str, token: str, expires_in_hours: int
    ) -> DeliveryResult:
        """Deliver an email verification token to ``to_email``."""


@dataclass(frozen=True)
class SentEmailRecord:
    """Captured email record in offline test outbox."""

    to_email: str
    subject: str
    reset_token: str
    expires_minutes: int
    kind: str = "password_reset"

    @property
    def token(self) -> str:
        """Unified token accessor for password reset and email verification tests."""
        return self.reset_token


class InMemoryEmailOutbox:
    """Deterministic in-memory outbox for offline verification without external SMTP."""

    def __init__(self) -> None:
        self.sent: list[SentEmailRecord] = []

    @property
    def messages(self) -> list[SentEmailRecord]:
        """Alias of ``sent`` for verification outbox assertions."""
        return self.sent

    def send_password_reset_email(
        self, *, to_email: str, reset_token: str, expires_minutes: int
    ) -> DeliveryResult:
        self.sent.append(
            SentEmailRecord(
                to_email=to_email,
                subject="FinIntel — Đặt lại mật khẩu",
                reset_token=reset_token,
                expires_minutes=expires_minutes,
                kind="password_reset",
            )
        )
        return DeliveryResult(ok=True)

    def send_email_verification(
        self, *, to_email: str, token: str, expires_in_hours: int
    ) -> DeliveryResult:
        self.sent.append(
            SentEmailRecord(
                to_email=to_email,
                subject="FinIntel — Xác thực địa chỉ email",
                reset_token=token,
                expires_minutes=expires_in_hours * 60,
                kind="email_verification",
            )
        )
        return DeliveryResult(ok=True)


class ResendEmailAdapter:
    """Resend Free transactional email adapter (3,000/month, 100/day)."""

    def __init__(
        self,
        *,
        api_key: str | None = None,
        from_address: str | None = None,
        reset_base_url: str | None = None,
        timeout_seconds: float = 5.0,
    ) -> None:
        self._api_key = (
            api_key
            if api_key is not None
            else os.getenv("FININTEL_RESEND_API_KEY", "").strip()
        )
        self._from_address = (
            from_address
            if from_address is not None
            else os.getenv("FININTEL_EMAIL_FROM", DEFAULT_EMAIL_FROM).strip()
        )
        self._reset_base_url = resolve_app_public_url(reset_base_url)
        self._public_url = self._reset_base_url
        self._timeout_seconds = timeout_seconds

    def send_password_reset_email(
        self, *, to_email: str, reset_token: str, expires_minutes: int
    ) -> DeliveryResult:
        email_hash_prefix = sha256_hex(to_email)[:12]
        if not self._api_key:
            logger.warning(
                "Resend API key not configured; skipping outbound reset email for subject=%s.",
                email_hash_prefix,
            )
            return DeliveryResult(ok=False, error="RESEND_API_KEY_NOT_CONFIGURED")

        import httpx

        reset_link = f"{self._reset_base_url}/auth/reset-password?token={reset_token}"
        payload = {
            "from": self._from_address,
            "to": [to_email],
            "subject": "FinIntel — Yêu cầu đặt lại mật khẩu",
            "text": (
                "Chúng tôi nhận được yêu cầu đặt lại mật khẩu cho tài khoản FinIntel của bạn.\n\n"
                f"Liên kết đặt lại (hiệu lực {expires_minutes} phút): {reset_link}\n"
                f"Hoặc nhập mã xác thực: {reset_token}\n\n"
                "Nếu bạn không thực hiện yêu cầu này, vui lòng bỏ qua email này."
            ),
        }
        try:
            response = httpx.post(
                RESEND_API_URL,
                headers={
                    "Authorization": f"Bearer {self._api_key}",
                    "Content-Type": "application/json",
                },
                json=payload,
                timeout=self._timeout_seconds,
            )
            response.raise_for_status()
        except Exception as exc:
            logger.warning(
                "Failed sending Resend password reset email for subject=%s (%s).",
                email_hash_prefix,
                type(exc).__name__,
            )
            return DeliveryResult(ok=False, error=type(exc).__name__)
        return DeliveryResult(ok=True)

    def send_email_verification(
        self, *, to_email: str, token: str, expires_in_hours: int
    ) -> DeliveryResult:
        email_hash_prefix = sha256_hex(to_email)[:12]
        if not self._api_key:
            logger.warning(
                "Resend API key not configured; skipping email verification for subject=%s.",
                email_hash_prefix,
            )
            return DeliveryResult(ok=False, error="RESEND_API_KEY_NOT_CONFIGURED")

        import httpx

        verify_link = f"{self._public_url}/verify-email?token={quote(token, safe='')}"
        payload = {
            "from": self._from_address,
            "to": [to_email],
            "subject": "FinIntel — Xác thực địa chỉ email",
            "text": (
                "Vui lòng xác thực địa chỉ email cho tài khoản FinIntel của bạn.\n\n"
                f"Liên kết xác thực (hiệu lực {expires_in_hours} giờ): {verify_link}\n"
                f"Hoặc nhập mã xác thực: {token}\n\n"
                "Nếu bạn không đăng ký tài khoản này, vui lòng bỏ qua email này."
            ),
        }
        try:
            response = httpx.post(
                RESEND_API_URL,
                headers={
                    "Authorization": f"Bearer {self._api_key}",
                    "Content-Type": "application/json",
                },
                json=payload,
                timeout=self._timeout_seconds,
            )
            response.raise_for_status()
        except Exception as exc:
            logger.warning(
                "Failed sending Resend email verification for subject=%s (%s).",
                email_hash_prefix,
                type(exc).__name__,
            )
            return DeliveryResult(ok=False, error=type(exc).__name__)
        return DeliveryResult(ok=True)


__all__ = [
    "DEFAULT_APP_PUBLIC_URL",
    "DeliveryResult",
    "InMemoryEmailOutbox",
    "ResendEmailAdapter",
    "SentEmailRecord",
    "TransactionalEmailSender",
    "resolve_app_public_url",
]
