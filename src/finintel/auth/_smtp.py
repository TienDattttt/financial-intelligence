"""Domainless SMTP transactional & alert email adapter (Gmail App Password / RFC 5321)."""

from __future__ import annotations

from dataclasses import dataclass
from email.message import EmailMessage
import logging
import os
import smtplib
import ssl
from typing import Protocol
from urllib.parse import quote

from finintel.auth.passwords import sha256_hex

logger = logging.getLogger("finintel.auth.smtp")

DEFAULT_EMAIL_FROM = "FinIntel <noreply@finintel.local>"
DEFAULT_APP_PUBLIC_URL = "https://app.finintel.vn"
DEFAULT_SMTP_HOST = "smtp.gmail.com"
DEFAULT_SMTP_PORT = 587
_PLACEHOLDER_LOCAL_DOMAIN = "@finintel.local"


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


def normalize_smtp_password(raw: str, *, host: str = DEFAULT_SMTP_HOST) -> str:
    """Normalize SMTP password, stripping spaces from 16-char Gmail App Passwords."""
    stripped = raw.strip()
    if not stripped:
        return ""
    parts = stripped.split()
    is_grouped_app_password = len(parts) == 4 and all(
        len(part) == 4 and part.isalnum() for part in parts
    )
    if is_grouped_app_password or "gmail.com" in host.lower():
        return "".join(parts)
    return stripped


def _parse_bool_env(raw: str | None, *, default: bool) -> bool:
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() not in {"0", "false", "no", "off"}


def _resolve_effective_from_address(from_address: str, smtp_username: str) -> str:
    cleaned = from_address.strip()
    user = smtp_username.strip()
    if user and "@" in user:
        lowered = cleaned.lower()
        if (
            not cleaned
            or lowered.endswith(_PLACEHOLDER_LOCAL_DOMAIN)
            or lowered.endswith(f"{_PLACEHOLDER_LOCAL_DOMAIN}>")
        ):
            return f"FinIntel <{user}>"
    return cleaned or DEFAULT_EMAIL_FROM


@dataclass(frozen=True, slots=True)
class SmtpConfig:
    """Immutable SMTP connection configuration."""

    host: str
    port: int
    username: str
    password: str
    from_address: str
    public_url: str
    use_tls: bool = True
    use_ssl: bool = False
    timeout_seconds: float = 10.0

    @property
    def effective_from_address(self) -> str:
        return _resolve_effective_from_address(self.from_address, self.username)

    @property
    def effective_public_url(self) -> str:
        return resolve_app_public_url(self.public_url)

    @property
    def normalized_password(self) -> str:
        return normalize_smtp_password(self.password, host=self.host)

    @classmethod
    def from_env(
        cls,
        *,
        from_address: str | None = None,
        public_url: str | None = None,
    ) -> SmtpConfig | None:
        """Build ``SmtpConfig`` when ``FININTEL_SMTP_USER`` and ``FININTEL_SMTP_PASSWORD`` exist."""
        username = os.getenv("FININTEL_SMTP_USER", "").strip()
        raw_password = os.getenv("FININTEL_SMTP_PASSWORD", "").strip()
        if not username or not raw_password:
            return None

        host = (
            os.getenv("FININTEL_SMTP_HOST", DEFAULT_SMTP_HOST).strip()
            or DEFAULT_SMTP_HOST
        )
        raw_port = os.getenv("FININTEL_SMTP_PORT", str(DEFAULT_SMTP_PORT)).strip()
        try:
            port = int(raw_port)
        except ValueError:
            port = DEFAULT_SMTP_PORT

        implicit_ssl_default = port == 465
        use_ssl = _parse_bool_env(
            os.getenv("FININTEL_SMTP_USE_SSL"),
            default=implicit_ssl_default,
        )
        use_tls = _parse_bool_env(
            os.getenv("FININTEL_SMTP_USE_TLS"),
            default=not use_ssl,
        )
        resolved_from = (
            from_address
            if from_address is not None
            else os.getenv("FININTEL_EMAIL_FROM", DEFAULT_EMAIL_FROM)
        )
        return cls(
            host=host,
            port=port,
            username=username,
            password=normalize_smtp_password(raw_password, host=host),
            from_address=resolved_from,
            public_url=resolve_app_public_url(public_url),
            use_tls=use_tls and not use_ssl,
            use_ssl=use_ssl,
        )


class SmtpEmailAdapter:
    """Standard library ``smtplib`` adapter supporting Gmail 16-char App Passwords."""

    def __init__(self, *, config: SmtpConfig | None = None) -> None:
        self._config = config or SmtpConfig.from_env()

    def send_plain_email(
        self,
        *,
        to_email: str,
        subject: str,
        text_body: str,
    ) -> DeliveryResult:
        email_hash_prefix = sha256_hex(to_email)[:12]
        cfg = self._config
        if cfg is None or not cfg.username or not cfg.normalized_password:
            logger.warning(
                "SMTP credentials not configured; skipping outbound email for subject=%s.",
                email_hash_prefix,
            )
            return DeliveryResult(ok=False, error="SMTP_NOT_CONFIGURED")

        msg = EmailMessage()
        msg["From"] = cfg.effective_from_address
        msg["To"] = to_email
        msg["Subject"] = subject
        msg.set_content(text_body, subtype="plain", charset="utf-8")

        try:
            if cfg.use_ssl:
                tls_ctx = ssl.create_default_context()
                with smtplib.SMTP_SSL(
                    cfg.host,
                    cfg.port,
                    timeout=cfg.timeout_seconds,
                    context=tls_ctx,
                ) as smtp_ssl:
                    smtp_ssl.ehlo()
                    smtp_ssl.login(cfg.username, cfg.normalized_password)
                    smtp_ssl.send_message(msg)
            else:
                with smtplib.SMTP(
                    cfg.host,
                    cfg.port,
                    timeout=cfg.timeout_seconds,
                ) as smtp:
                    smtp.ehlo()
                    if cfg.use_tls:
                        tls_ctx = ssl.create_default_context()
                        smtp.starttls(context=tls_ctx)
                        smtp.ehlo()
                    smtp.login(cfg.username, cfg.normalized_password)
                    smtp.send_message(msg)
        except Exception as exc:
            logger.warning(
                "Failed sending SMTP email for subject=%s (%s).",
                email_hash_prefix,
                type(exc).__name__,
            )
            return DeliveryResult(ok=False, error=type(exc).__name__)

        return DeliveryResult(ok=True)

    def send_password_reset_email(
        self,
        *,
        to_email: str,
        reset_token: str,
        expires_minutes: int,
        display_name: str = "",
    ) -> DeliveryResult:
        public_url = (
            self._config.effective_public_url
            if self._config is not None
            else resolve_app_public_url()
        )
        greeting = (
            f"Xin chào {display_name.strip()},\n\n"
            if display_name.strip()
            else "Xin chào,\n\n"
        )
        encoded_token = quote(reset_token, safe="")
        reset_link = f"{public_url}/auth/reset-password?token={encoded_token}"
        body = (
            f"{greeting}"
            "Chúng tôi nhận được yêu cầu đặt lại mật khẩu cho tài khoản FinIntel của bạn.\n\n"
            f"Liên kết đặt lại (hiệu lực {expires_minutes} phút): {reset_link}\n"
            f"Hoặc nhập mã xác thực: {reset_token}\n\n"
            "Nếu bạn không thực hiện yêu cầu này, vui lòng bỏ qua email này."
        )
        return self.send_plain_email(
            to_email=to_email,
            subject="FinIntel — Yêu cầu đặt lại mật khẩu",
            text_body=body,
        )

    def send_email_verification(
        self,
        *,
        to_email: str,
        token: str,
        expires_in_hours: int = 24,
        display_name: str = "",
    ) -> DeliveryResult:
        public_url = (
            self._config.effective_public_url
            if self._config is not None
            else resolve_app_public_url()
        )
        greeting = (
            f"Xin chào {display_name.strip()},\n\n"
            if display_name.strip()
            else "Xin chào,\n\n"
        )
        encoded_token = quote(token, safe="")
        verify_link = f"{public_url}/auth/verify-email?token={encoded_token}"
        body = (
            f"{greeting}"
            "Vui lòng xác thực địa chỉ email cho tài khoản FinIntel của bạn.\n\n"
            f"Liên kết xác thực (hiệu lực {expires_in_hours} giờ): {verify_link}\n"
            f"Hoặc nhập mã xác thực: {token}\n\n"
            "Nếu bạn không đăng ký tài khoản này, vui lòng bỏ qua email này."
        )
        return self.send_plain_email(
            to_email=to_email,
            subject="FinIntel — Xác thực địa chỉ email",
            text_body=body,
        )


def build_default_email_sender() -> TransactionalEmailSender:
    """Select ``SmtpEmailAdapter`` when SMTP credentials exist, else ``ResendEmailAdapter``."""
    from finintel.auth.email import ResendEmailAdapter

    smtp_cfg = SmtpConfig.from_env()
    if smtp_cfg is not None:
        return SmtpEmailAdapter(config=smtp_cfg)
    return ResendEmailAdapter()


__all__ = [
    "DEFAULT_APP_PUBLIC_URL",
    "DEFAULT_EMAIL_FROM",
    "DEFAULT_SMTP_HOST",
    "DEFAULT_SMTP_PORT",
    "DeliveryResult",
    "SmtpConfig",
    "SmtpEmailAdapter",
    "TransactionalEmailSender",
    "build_default_email_sender",
    "normalize_smtp_password",
    "resolve_app_public_url",
]
