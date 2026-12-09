"""Idempotent multi-channel alert dispatcher with SSRF guard, HMAC-SHA256, and quotas (V3-17).

Verified Sources:
- OWASP Server-Side Request Forgery Prevention Cheat Sheet (DNS IP validation,
  ``follow_redirects=False``, strict HTTPS port 443, timeout <= 5s).
- PDPL Law 91/2025/QH15 (requires ``ConsentPurpose.ALERT_NOTIFICATIONS`` before dispatch).
- Resend Free Tier Budget Protection (< 80 emails/day reserve under 100/day ceiling).
"""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import logging
import os
import socket
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any, Protocol
from urllib.parse import urlsplit
from uuid import UUID, uuid4

from finintel.alerts._expo_push import (
    ExpoPushAdapter,
    dispatch_expo_push_for_subscriber,
)
from finintel.alerts._store import (
    AlertStoreProtocol,
    MatchedSubscriber,
)
from finintel.alerts._webhook_transport import (
    build_pinned_deadline_webhook_client,
    resolve_host_bounded,
)
from finintel.alerts.detector import AlertEvent
from finintel.auth.email import resolve_app_public_url
from finintel.auth.passwords import sha256_hex
from finintel.domain.compliance import COMPLIANCE_DISCLAIMER_VI
from finintel.exceptions import ContractViolationError
from finintel.ingestion.ssrf_guard import AddrInfoResolver, validate_global_ip

if TYPE_CHECKING:
    import httpx


class B2BWebhookRecordLike(Protocol):
    @property
    def endpoint_id(self) -> UUID: ...
    @property
    def user_id(self) -> UUID: ...
    @property
    def url(self) -> str: ...
    @property
    def secret_hmac(self) -> str: ...
    @property
    def is_active(self) -> bool: ...


class B2BWebhookStoreProtocol(Protocol):
    def list_active_webhooks_for_event(
        self, event_type: str
    ) -> Sequence[B2BWebhookRecordLike]: ...

    def update_webhook_delivery(
        self,
        endpoint_id: UUID,
        *,
        http_status: int | None,
        error: str | None,
        delivered_at: datetime | None,
    ) -> None: ...


logger = logging.getLogger("finintel.alerts.dispatcher")

DEFAULT_WEBHOOK_TIMEOUT_SECONDS = 5.0
DEFAULT_MAX_WEBHOOK_ATTEMPTS = 3
DEFAULT_BACKOFF_BASE_SECONDS = 0.5
DEFAULT_MAX_DAILY_RESEND_EMAILS = 80
DEFAULT_MAX_DAILY_USER_EMAILS = 10
DEFAULT_WEBHOOK_DISPATCH_WORKERS = 4
DEFAULT_TENANT_WEBHOOK_BUDGET_SECONDS = 15.0
_GENERIC_WEBHOOK_SSRF_MESSAGE = "Webhook URL failed security validation."
RESEND_API_URL = "https://api.resend.com/emails"
TELEGRAM_API_BASE = "https://api.telegram.org"

TelegramSenderFn = Callable[[str, str], None]
DigestEmailSenderFn = Callable[[str, str, str], None]
SleepFn = Callable[[float], None]

_FORBIDDEN_HOST_SUFFIXES = (".localhost", ".local", ".internal", ".arpa")


class WebhookSSRFError(ContractViolationError):
    """Raised when an Outgoing Webhook URL violates SSRF or redirect guards."""


@dataclass(frozen=True)
class WebhookDeliveryResult:
    delivered: bool
    http_status: int | None
    attempts: int
    signature_header: str | None
    error_code: str | None = None
    error_detail: str | None = None


@dataclass(frozen=True)
class DispatchSummary:
    events_processed: int
    in_app_created: int
    telegram_sent: int
    email_digests_sent: int
    email_skipped_quota: int
    webhooks_sent: int
    webhooks_dead_letter: int
    skipped_no_consent: int
    skipped_duplicates: int
    push_sent: int = 0


def validate_webhook_url(
    url: str,
    *,
    resolver: AddrInfoResolver | None = None,
    dns_timeout_seconds: float = 2.0,
) -> tuple[str, tuple[str, ...]]:
    """Enforce ``https://`` port 443, FQDN host, and global-only DNS IP resolution."""
    if not isinstance(url, str) or not url.strip() or any(ch.isspace() for ch in url):
        raise WebhookSSRFError(_GENERIC_WEBHOOK_SSRF_MESSAGE)
    parsed = urlsplit(url.strip())
    if parsed.scheme.lower() != "https":
        raise WebhookSSRFError(_GENERIC_WEBHOOK_SSRF_MESSAGE)
    if parsed.username is not None or parsed.password is not None:
        raise WebhookSSRFError(_GENERIC_WEBHOOK_SSRF_MESSAGE)
    host = parsed.hostname.lower() if parsed.hostname is not None else ""
    if not host or parsed.port not in (None, 443):
        raise WebhookSSRFError(_GENERIC_WEBHOOK_SSRF_MESSAGE)

    try:
        ip_literal = ipaddress.ip_address(host.split("%", 1)[0])
    except ValueError:
        ip_literal = None
    if ip_literal is not None:
        try:
            validate_global_ip(str(ip_literal))
        except ContractViolationError as exc:
            raise WebhookSSRFError(_GENERIC_WEBHOOK_SSRF_MESSAGE) from exc
        return url.strip(), (str(ip_literal),)

    normalized_host = host.rstrip(".")
    if (
        not normalized_host
        or host.endswith(".")
        or "." not in normalized_host
        or normalized_host == "localhost"
        or normalized_host.endswith(_FORBIDDEN_HOST_SUFFIXES)
    ):
        raise WebhookSSRFError(_GENERIC_WEBHOOK_SSRF_MESSAGE)

    resolve_fn: AddrInfoResolver = (
        resolver if resolver is not None else socket.getaddrinfo
    )
    infos = resolve_host_bounded(
        resolve_fn,
        host,
        timeout_seconds=dns_timeout_seconds,
        error_factory=WebhookSSRFError,
        generic_message=_GENERIC_WEBHOOK_SSRF_MESSAGE,
    )

    resolved_ips: list[str] = []
    for entry in infos:
        if len(entry) < 5 or not isinstance(entry[4], tuple) or not entry[4]:
            continue
        ip_str = str(entry[4][0])
        try:
            validate_global_ip(ip_str)
        except ContractViolationError as exc:
            raise WebhookSSRFError(_GENERIC_WEBHOOK_SSRF_MESSAGE) from exc
        if ip_str not in resolved_ips:
            resolved_ips.append(ip_str)

    if not resolved_ips:
        raise WebhookSSRFError(_GENERIC_WEBHOOK_SSRF_MESSAGE)
    return url.strip(), tuple(resolved_ips)


def sign_webhook_payload(raw_body: bytes, secret: str) -> str:
    """Compute ``X-FinIntel-Signature: sha256=...`` over exact raw HTTP body bytes."""
    digest = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def verify_webhook_signature(
    raw_body: bytes, secret: str, signature_header: str
) -> bool:
    """Constant-time verification of ``X-FinIntel-Signature`` against raw body bytes."""
    if not secret or not signature_header or not signature_header.startswith("sha256="):
        return False
    expected = sign_webhook_payload(raw_body, secret)
    return hmac.compare_digest(expected, signature_header.strip())


def send_signed_webhook(
    *,
    url: str,
    payload: Mapping[str, Any],
    secret: str,
    client: httpx.Client | None = None,
    resolver: AddrInfoResolver | None = None,
    timeout_seconds: float = DEFAULT_WEBHOOK_TIMEOUT_SECONDS,
) -> WebhookDeliveryResult:
    """Validate SSRF, reject 3xx redirects, sign raw JSON bytes, and POST once."""
    import httpx as httpx_mod

    if timeout_seconds <= 0.0 or timeout_seconds > DEFAULT_WEBHOOK_TIMEOUT_SECONDS:
        raise ContractViolationError("Webhook timeout_seconds must be in (0, 5.0].")
    clean_secret = secret.strip() if isinstance(secret, str) else ""
    if not clean_secret:
        raise ContractViolationError("Webhook HMAC secret must be non-empty.")

    deadline = time.monotonic() + float(timeout_seconds)
    validated_url, resolved_ips = validate_webhook_url(
        url,
        resolver=resolver,
        dns_timeout_seconds=min(2.0, float(timeout_seconds)),
    )
    raw_body = json.dumps(
        payload, ensure_ascii=False, separators=(",", ":"), sort_keys=True, default=str
    ).encode("utf-8")
    sig_header = sign_webhook_payload(raw_body, clean_secret)

    remaining = deadline - time.monotonic()
    if remaining <= 0.0:
        return WebhookDeliveryResult(
            delivered=False,
            http_status=None,
            attempts=1,
            signature_header=sig_header,
            error_code="TimeoutException",
            error_detail="Webhook request failed.",
        )

    expected_host = (urlsplit(validated_url).hostname or "").lower()
    owns_client = client is None
    active_client = (
        build_pinned_deadline_webhook_client(
            expected_host=expected_host,
            pinned_ip=resolved_ips[0],
            deadline=deadline,
            timeout_seconds=remaining,
            ssrf_error_cls=WebhookSSRFError,
        )
        if client is None
        else client
    )
    if active_client.follow_redirects:
        if owns_client:
            active_client.close()
        raise WebhookSSRFError(
            "Webhook HTTP client must enforce follow_redirects=False."
        )

    try:
        with active_client.stream(
            "POST",
            validated_url,
            content=raw_body,
            headers={
                "Content-Type": "application/json; charset=utf-8",
                "Accept-Encoding": "identity",
                "X-FinIntel-Signature": sig_header,
                "User-Agent": "FinIntel-Alerts/3.0",
            },
        ) as resp:
            if 300 <= resp.status_code < 400 or "location" in resp.headers:
                raise WebhookSSRFError("Webhook URL failed security validation.")
            ok = 200 <= resp.status_code < 300
            return WebhookDeliveryResult(
                delivered=ok,
                http_status=resp.status_code,
                attempts=1,
                signature_header=sig_header,
                error_code=None if ok else f"HTTP_{resp.status_code}",
                error_detail=None
                if ok
                else f"Remote endpoint returned HTTP {resp.status_code}.",
            )
    except WebhookSSRFError:
        raise
    except Exception as exc:
        _ = httpx_mod
        return WebhookDeliveryResult(
            delivered=False,
            http_status=None,
            attempts=1,
            signature_header=sig_header,
            error_code=type(exc).__name__,
            error_detail="Webhook request failed.",
        )
    finally:
        if owns_client:
            active_client.close()


def _format_telegram_text(event: AlertEvent, app_public_url: str) -> str:
    url = f"{app_public_url.rstrip('/')}/companies/{event.ticker}"
    return (
        f"[FinIntel · {event.severity}] {event.title_vi}\n"
        f"Mã: {event.ticker} | Xem chi tiết: {url}\n"
        "Lưu ý: Thông tin định lượng tham khảo, không phải khuyến nghị đầu tư."
    )


def _format_digest_email(
    events: Sequence[AlertEvent], app_public_url: str, target_date: str
) -> tuple[str, str]:
    subject = f"FinIntel — Tổng hợp {len(events)} cảnh báo rủi ro ({target_date})"
    base = app_public_url.rstrip("/")
    lines = [
        f"Tổng hợp cảnh báo biến động doanh nghiệp theo dõi ngày {target_date}:",
        "",
    ]
    for ev in events:
        lines.append(
            f"- [{ev.severity}] {ev.title_vi} — Chi tiết: {base}/companies/{ev.ticker}"
        )
    lines.extend(["", "---", COMPLIANCE_DISCLAIMER_VI])
    return subject, "\n".join(lines)


class AlertDispatcher:
    """Idempotent multi-channel dispatcher across In-App, Telegram, Resend, and Webhook."""

    def __init__(
        self,
        *,
        alert_store: AlertStoreProtocol,
        b2b_webhook_store: B2BWebhookStoreProtocol | None = None,
        http_client: httpx.Client | None = None,
        dns_resolver: AddrInfoResolver | None = None,
        telegram_sender: TelegramSenderFn | None = None,
        email_sender: DigestEmailSenderFn | None = None,
        telegram_bot_token: str | None = None,
        resend_api_key: str | None = None,
        email_from: str | None = None,
        app_public_url: str | None = None,
        max_webhook_attempts: int = DEFAULT_MAX_WEBHOOK_ATTEMPTS,
        backoff_base_seconds: float = DEFAULT_BACKOFF_BASE_SECONDS,
        max_daily_emails: int = DEFAULT_MAX_DAILY_RESEND_EMAILS,
        max_daily_emails_per_user: int = DEFAULT_MAX_DAILY_USER_EMAILS,
        sleep_fn: SleepFn | None = None,
        expo_push_adapter: ExpoPushAdapter | None = None,
    ) -> None:
        self._store = alert_store
        self._b2b_webhook_store = b2b_webhook_store
        self._http_client = http_client
        self._dns_resolver = dns_resolver
        self._telegram_sender = telegram_sender
        self._email_sender = email_sender
        self._expo_push_adapter = (
            expo_push_adapter if expo_push_adapter is not None else ExpoPushAdapter()
        )
        self._telegram_bot_token = (
            telegram_bot_token
            if telegram_bot_token is not None
            else os.getenv("FININTEL_TELEGRAM_BOT_TOKEN", "").strip()
        )
        self._resend_api_key = (
            resend_api_key
            if resend_api_key is not None
            else os.getenv("FININTEL_RESEND_API_KEY", "").strip()
        )
        self._email_from = (
            email_from
            if email_from is not None
            else os.getenv(
                "FININTEL_EMAIL_FROM", "FinIntel <noreply@finintel.local>"
            ).strip()
        )
        self._app_public_url = resolve_app_public_url(app_public_url)
        self._max_webhook_attempts = max(1, min(max_webhook_attempts, 5))
        self._backoff_base_seconds = max(0.0, backoff_base_seconds)
        self._max_daily_emails = max(1, max_daily_emails)
        self._max_daily_emails_per_user = max(1, max_daily_emails_per_user)
        self._sleep = sleep_fn or time.sleep

    def _send_telegram(self, chat_id: str, text: str) -> None:
        if self._telegram_sender is not None:
            self._telegram_sender(chat_id, text)
            return
        if not self._telegram_bot_token:
            raise RuntimeError("Telegram bot token not configured.")
        import httpx as httpx_mod

        url = f"{TELEGRAM_API_BASE}/bot{self._telegram_bot_token}/sendMessage"
        owns = self._http_client is None
        client = (
            httpx_mod.Client(follow_redirects=False, timeout=httpx_mod.Timeout(5.0))
            if self._http_client is None
            else self._http_client
        )
        try:
            resp = client.post(url, json={"chat_id": chat_id, "text": text})
            resp.raise_for_status()
        finally:
            if owns:
                client.close()

    def _send_resend_email(self, to_email: str, subject: str, text: str) -> None:
        if self._email_sender is not None:
            self._email_sender(to_email, subject, text)
            return
        if not self._resend_api_key:
            from finintel.auth._smtp import SmtpConfig, SmtpEmailAdapter

            smtp_cfg = SmtpConfig.from_env(
                from_address=self._email_from,
                public_url=self._app_public_url,
            )
            if smtp_cfg is not None:
                res = SmtpEmailAdapter(config=smtp_cfg).send_plain_email(
                    to_email=to_email,
                    subject=subject,
                    text_body=text,
                )
                if not res.ok:
                    raise RuntimeError(
                        f"SMTP alert email delivery failed ({res.error or 'UNKNOWN'})."
                    )
                return
            raise RuntimeError("Resend API key not configured.")
        import httpx as httpx_mod

        owns = self._http_client is None
        client = (
            httpx_mod.Client(follow_redirects=False, timeout=httpx_mod.Timeout(5.0))
            if self._http_client is None
            else self._http_client
        )
        try:
            resp = client.post(
                RESEND_API_URL,
                headers={
                    "Authorization": f"Bearer {self._resend_api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "from": self._email_from,
                    "to": [to_email],
                    "subject": subject,
                    "text": text,
                },
            )
            resp.raise_for_status()
        finally:
            if owns:
                client.close()

    def _deliver_signed_payload_with_retry(
        self,
        *,
        owner_user_id: UUID,
        delivery_id: UUID,
        url: str,
        secret: str,
        event: AlertEvent,
        event_id: UUID,
        max_attempts: int | None = None,
    ) -> tuple[bool, bool, int | None, str | None, datetime | None]:
        payload: dict[str, Any] = {
            "event_id": str(event_id),
            "dedup_key": event.dedup_key,
            "snapshot_id": event.snapshot_id,
            "ticker": event.ticker,
            "event_type": event.event_type.value,
            "severity": event.severity,
            "title_vi": event.title_vi,
            "evidence": event.evidence,
            "detected_at": event.detected_at.isoformat(),
        }
        last_err: str | None = None
        last_code: str | None = None
        last_status: int | None = None
        attempts_cap = max(1, max_attempts or self._max_webhook_attempts)

        for attempt in range(1, attempts_cap + 1):
            try:
                res = send_signed_webhook(
                    url=url,
                    payload=payload,
                    secret=secret,
                    client=self._http_client,
                    resolver=self._dns_resolver,
                )
            except WebhookSSRFError as exc:
                self._store.update_delivery_status(
                    delivery_id,
                    status="DEAD_LETTER",
                    attempts=attempt,
                    error_code="SSRF_BLOCKED",
                    last_error=str(exc),
                )
                return False, True, None, str(exc), None
            except ContractViolationError as exc:
                self._store.update_delivery_status(
                    delivery_id,
                    status="DEAD_LETTER",
                    attempts=attempt,
                    error_code="INVALID_WEBHOOK_CONFIG",
                    last_error=str(exc),
                )
                return False, True, None, str(exc), None

            last_status = res.http_status
            last_code = res.error_code
            last_err = res.error_detail
            if res.delivered:
                sent_at = datetime.now(UTC)
                self._store.update_delivery_status(
                    delivery_id,
                    status="SENT",
                    attempts=attempt,
                    http_status=res.http_status,
                    delivered_at=sent_at,
                )
                return True, False, res.http_status, None, sent_at

            retryable = (
                res.http_status is None
                or res.http_status >= 500
                or res.http_status == 429
            )
            if not retryable or attempt >= attempts_cap:
                break
            delay = self._backoff_base_seconds * (2 ** (attempt - 1))
            self._store.update_delivery_status(
                delivery_id,
                status="FAILED",
                attempts=attempt,
                http_status=last_status,
                error_code=last_code,
                last_error=last_err,
                next_retry_at=datetime.now(UTC) + timedelta(seconds=delay),
            )
            self._sleep(delay)

        final_err = last_err or "Webhook exhausted retry attempts."
        self._store.update_delivery_status(
            delivery_id,
            status="DEAD_LETTER",
            attempts=attempts_cap,
            http_status=last_status,
            error_code=last_code or "DELIVERY_FAILED",
            last_error=final_err,
        )
        logger.warning(
            "alert_webhook_dead_letter",
            extra={
                "event": "alert_webhook_dead_letter",
                "user_hash": sha256_hex(str(owner_user_id))[:12],
                "error_code": last_code or "DELIVERY_FAILED",
                "http_status": last_status,
            },
        )
        return False, True, last_status, final_err, None

    def _deliver_webhook_with_retry(
        self,
        *,
        subscriber: MatchedSubscriber,
        event: AlertEvent,
        event_id: UUID,
    ) -> tuple[bool, bool]:
        sub = subscriber.subscription
        clean_secret = (sub.webhook_secret_hmac or "").strip()
        if not sub.webhook_enabled or not sub.webhook_url or not clean_secret:
            return False, False
        delivery_id, claimed = self._store.claim_delivery(
            user_id=subscriber.user_id,
            event_id=event_id,
            channel="WEBHOOK",
            dedup_key=event.dedup_key,
        )
        if not claimed:
            return False, False
        ok, dl, _, _, _ = self._deliver_signed_payload_with_retry(
            owner_user_id=subscriber.user_id,
            delivery_id=delivery_id,
            url=sub.webhook_url,
            secret=clean_secret,
            event=event,
            event_id=event_id,
        )
        return ok, dl

    def _deliver_b2b_webhooks(
        self,
        persisted: Sequence[tuple[AlertEvent, UUID]],
    ) -> tuple[int, int]:
        if self._b2b_webhook_store is None:
            return 0, 0
        b2b_store = self._b2b_webhook_store
        per_tenant_jobs: dict[
            UUID, list[tuple[B2BWebhookRecordLike, AlertEvent, UUID]]
        ] = {}
        for ev, eid in persisted:
            endpoints = b2b_store.list_active_webhooks_for_event(ev.event_type.value)
            for wh in endpoints:
                clean_secret = wh.secret_hmac.strip() if wh.secret_hmac else ""
                if not wh.is_active or not wh.url or not clean_secret:
                    continue
                per_tenant_jobs.setdefault(wh.user_id, []).append((wh, ev, eid))

        if not per_tenant_jobs:
            return 0, 0

        def _run_tenant_b2b(
            jobs: Sequence[tuple[B2BWebhookRecordLike, AlertEvent, UUID]],
        ) -> tuple[int, int]:
            t_sent = 0
            t_dl = 0
            tenant_deadline = time.monotonic() + DEFAULT_TENANT_WEBHOOK_BUDGET_SECONDS
            for wh, ev, eid in jobs:
                if time.monotonic() >= tenant_deadline:
                    break
                delivery_id, claimed = self._store.claim_delivery(
                    user_id=wh.user_id,
                    event_id=eid,
                    channel="WEBHOOK",
                    dedup_key=f"b2b:{wh.endpoint_id}:{ev.dedup_key}",
                )
                if not claimed:
                    continue
                ok, dl, status, err, delivered_at = (
                    self._deliver_signed_payload_with_retry(
                        owner_user_id=wh.user_id,
                        delivery_id=delivery_id,
                        url=wh.url,
                        secret=wh.secret_hmac.strip(),
                        event=ev,
                        event_id=eid,
                        max_attempts=self._max_webhook_attempts,
                    )
                )
                b2b_store.update_webhook_delivery(
                    wh.endpoint_id,
                    http_status=status,
                    error=err,
                    delivered_at=delivered_at,
                )
                if ok:
                    t_sent += 1
                elif dl:
                    t_dl += 1
            return t_sent, t_dl

        if len(per_tenant_jobs) == 1:
            return _run_tenant_b2b(next(iter(per_tenant_jobs.values())))

        sent = 0
        dead_letter = 0
        workers = min(DEFAULT_WEBHOOK_DISPATCH_WORKERS, len(per_tenant_jobs))
        with ThreadPoolExecutor(
            max_workers=workers, thread_name_prefix="finintel-b2b-wh"
        ) as pool:
            futs = [
                pool.submit(_run_tenant_b2b, jobs) for jobs in per_tenant_jobs.values()
            ]
            for fut in futs:
                s_i, d_i = fut.result()
                sent += s_i
                dead_letter += d_i
        return sent, dead_letter

    def dispatch_events(
        self,
        events: Sequence[AlertEvent],
        *,
        entry_point: str = "dagster_sensor",
        now_utc: datetime | None = None,
    ) -> DispatchSummary:
        """Route ``events`` to matching Watchlist subscribers with PDPL consent & dedup."""
        if not events:
            return DispatchSummary(0, 0, 0, 0, 0, 0, 0, 0, 0, 0)
        now = now_utc or datetime.now(UTC)
        persisted: list[tuple[AlertEvent, UUID]] = []
        for ev in events:
            eid, _ = self._store.save_market_event(ev)
            persisted.append((ev, eid))

        subscribers = self._store.list_subscribers_for_tickers(
            sorted({ev.ticker for ev in events})
        )
        in_app_created = 0
        telegram_sent = 0
        email_digests_sent = 0
        email_skipped_quota = 0
        webhooks_sent = 0
        webhooks_dead_letter = 0
        skipped_no_consent = 0
        skipped_duplicates = 0
        push_sent = 0

        digest_buckets: dict[
            UUID, tuple[MatchedSubscriber, list[tuple[AlertEvent, UUID]]]
        ] = {}
        personal_webhook_buckets: dict[
            UUID, tuple[MatchedSubscriber, list[tuple[AlertEvent, UUID]]]
        ] = {}

        for sub_info in subscribers:
            sub = sub_info.subscription
            matching: list[tuple[AlertEvent, UUID]] = []
            for ev, eid in persisted:
                if ev.ticker not in sub_info.watched_tickers:
                    continue
                if ev.event_type not in sub.event_types:
                    continue
                if ev.event_type.value == "MERTON_DTD_BREACH":
                    dtd_raw = ev.evidence.get("merton_dtd")
                    prev_dtd_raw = ev.evidence.get("previous_merton_dtd")
                    if (
                        isinstance(dtd_raw, (int, float))
                        and float(dtd_raw) >= sub.merton_dtd_threshold
                    ):
                        continue
                    if (
                        isinstance(prev_dtd_raw, (int, float))
                        and float(prev_dtd_raw) < sub.merton_dtd_threshold
                    ):
                        continue
                matching.append((ev, eid))

            if not matching:
                continue

            if not sub_info.has_alert_consent:
                skipped_no_consent += len(matching)
                for ev, eid in matching:
                    did, claimed = self._store.claim_delivery(
                        user_id=sub_info.user_id,
                        event_id=eid,
                        channel="IN_APP",
                        dedup_key=ev.dedup_key,
                    )
                    if claimed:
                        self._store.update_delivery_status(
                            did,
                            status="SKIPPED_NO_CONSENT",
                            attempts=0,
                            error_code="NO_ALERT_CONSENT",
                        )
                continue

            notif_ids: dict[str, UUID] = {}
            for ev, eid in matching:
                if sub.in_app_enabled:
                    notif_rec, created = self._store.create_notification_if_new(
                        user_id=sub_info.user_id,
                        event_id=eid,
                        dedup_key=ev.dedup_key,
                        ticker=ev.ticker,
                        event_type=ev.event_type,
                        severity=ev.severity,
                        title_vi=ev.title_vi,
                        company_url=str(
                            ev.evidence.get("company_url") or f"/companies/{ev.ticker}"
                        ),
                        evidence=dict(ev.evidence),
                        created_at=now,
                    )
                    if created:
                        in_app_created += 1
                        if notif_rec is not None:
                            notif_ids[ev.dedup_key] = notif_rec.notification_id
                    else:
                        skipped_duplicates += 1

                if sub.telegram_enabled and sub.telegram_chat_id:
                    tg_did, tg_claimed = self._store.claim_delivery(
                        user_id=sub_info.user_id,
                        event_id=eid,
                        channel="TELEGRAM",
                        dedup_key=ev.dedup_key,
                    )
                    if tg_claimed:
                        try:
                            self._send_telegram(
                                sub.telegram_chat_id,
                                _format_telegram_text(ev, self._app_public_url),
                            )
                            self._store.update_delivery_status(
                                tg_did, status="SENT", attempts=1, delivered_at=now
                            )
                            telegram_sent += 1
                        except Exception as exc:
                            self._store.update_delivery_status(
                                tg_did,
                                status="DEAD_LETTER",
                                attempts=1,
                                error_code=type(exc).__name__,
                                last_error="Telegram delivery failed.",
                            )

                if sub.email_digest_enabled:
                    digest_buckets.setdefault(sub_info.user_id, (sub_info, []))[
                        1
                    ].append((ev, eid))

                if sub.webhook_enabled and sub.webhook_url:
                    personal_webhook_buckets.setdefault(
                        sub_info.user_id, (sub_info, [])
                    )[1].append((ev, eid))

            push_sent += dispatch_expo_push_for_subscriber(
                self._store,
                self._expo_push_adapter,
                sub=sub_info,
                items=matching,
                notification_ids=notif_ids,
                now_utc=now,
            )

        if personal_webhook_buckets:

            def _run_personal_webhooks(
                pair: tuple[MatchedSubscriber, list[tuple[AlertEvent, UUID]]],
            ) -> tuple[int, int]:
                s_info, wh_events = pair
                u_sent = 0
                u_dl = 0
                tenant_deadline = (
                    time.monotonic() + DEFAULT_TENANT_WEBHOOK_BUDGET_SECONDS
                )
                for ev, eid in wh_events:
                    if time.monotonic() >= tenant_deadline:
                        break
                    ok_wh, dl_wh = self._deliver_webhook_with_retry(
                        subscriber=s_info, event=ev, event_id=eid
                    )
                    if ok_wh:
                        u_sent += 1
                    elif dl_wh:
                        u_dl += 1
                return u_sent, u_dl

            if len(personal_webhook_buckets) == 1:
                s_i, d_i = _run_personal_webhooks(
                    next(iter(personal_webhook_buckets.values()))
                )
                webhooks_sent += s_i
                webhooks_dead_letter += d_i
            else:
                wh_workers = min(
                    DEFAULT_WEBHOOK_DISPATCH_WORKERS, len(personal_webhook_buckets)
                )
                with ThreadPoolExecutor(
                    max_workers=wh_workers, thread_name_prefix="finintel-user-wh"
                ) as pool:
                    futs = [
                        pool.submit(_run_personal_webhooks, pair)
                        for pair in personal_webhook_buckets.values()
                    ]
                    for fut in futs:
                        s_i, d_i = fut.result()
                        webhooks_sent += s_i
                        webhooks_dead_letter += d_i

        today_utc = now.date()
        today_str = today_utc.isoformat()
        sent_today = self._store.count_sent_emails_on_date(today_utc)
        for sub_info, user_events in digest_buckets.values():
            claimed_events: list[tuple[AlertEvent, UUID, UUID]] = []
            for ev, eid in user_events:
                did, claimed = self._store.claim_delivery(
                    user_id=sub_info.user_id,
                    event_id=eid,
                    channel="EMAIL_DIGEST",
                    dedup_key=ev.dedup_key,
                )
                if claimed:
                    claimed_events.append((ev, eid, did))
            if not claimed_events:
                continue
            user_sent_today = self._store.count_user_sent_emails_on_date(
                sub_info.user_id, today_utc
            )
            if (
                sent_today >= self._max_daily_emails
                or user_sent_today >= self._max_daily_emails_per_user
            ):
                err_code = (
                    "DAILY_EMAIL_CAP_REACHED"
                    if sent_today >= self._max_daily_emails
                    else "USER_DAILY_EMAIL_CAP_REACHED"
                )
                for _, _, did in claimed_events:
                    self._store.update_delivery_status(
                        did,
                        status="SKIPPED_QUOTA",
                        attempts=0,
                        error_code=err_code,
                    )
                email_skipped_quota += 1
                continue
            subject, body_text = _format_digest_email(
                [ev for ev, _, _ in claimed_events], self._app_public_url, today_str
            )
            email_batch_id = uuid4()
            try:
                self._send_resend_email(sub_info.email, subject, body_text)
                for _, _, did in claimed_events:
                    self._store.update_delivery_status(
                        did,
                        status="SENT",
                        attempts=1,
                        delivered_at=now,
                        email_batch_id=email_batch_id,
                    )
                sent_today += 1
                email_digests_sent += 1
            except Exception as exc:
                for _, _, did in claimed_events:
                    self._store.update_delivery_status(
                        did,
                        status="DEAD_LETTER",
                        attempts=1,
                        error_code=type(exc).__name__,
                        last_error="Resend email delivery failed.",
                    )

        b2b_sent, b2b_dl = self._deliver_b2b_webhooks(persisted)
        webhooks_sent += b2b_sent
        webhooks_dead_letter += b2b_dl

        logger.info(
            "alerts_dispatch_completed",
            extra={
                "event": "alerts_dispatch_completed",
                "entry_point": entry_point,
                "events_processed": len(events),
                "in_app_created": in_app_created,
                "telegram_sent": telegram_sent,
                "email_digests_sent": email_digests_sent,
                "webhooks_sent": webhooks_sent,
                "webhooks_dead_letter": webhooks_dead_letter,
                "push_sent": push_sent,
            },
        )
        return DispatchSummary(
            events_processed=len(events),
            in_app_created=in_app_created,
            telegram_sent=telegram_sent,
            email_digests_sent=email_digests_sent,
            email_skipped_quota=email_skipped_quota,
            webhooks_sent=webhooks_sent,
            webhooks_dead_letter=webhooks_dead_letter,
            skipped_no_consent=skipped_no_consent,
            skipped_duplicates=skipped_duplicates,
            push_sent=push_sent,
        )


__all__ = [
    "DEFAULT_BACKOFF_BASE_SECONDS",
    "DEFAULT_MAX_DAILY_RESEND_EMAILS",
    "DEFAULT_MAX_WEBHOOK_ATTEMPTS",
    "DEFAULT_WEBHOOK_TIMEOUT_SECONDS",
    "AlertDispatcher",
    "DispatchSummary",
    "WebhookDeliveryResult",
    "WebhookSSRFError",
    "send_signed_webhook",
    "sign_webhook_payload",
    "validate_webhook_url",
    "verify_webhook_signature",
]
