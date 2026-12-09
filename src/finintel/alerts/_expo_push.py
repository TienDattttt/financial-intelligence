"""Expo Push Notification adapter, text sanitizer, and per-device dedup dispatcher."""

from __future__ import annotations

import logging
import os
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Literal
from uuid import UUID

from finintel.alerts._store import (
    AlertStoreProtocol,
    MatchedSubscriber,
    PushDeviceRecord,
)
from finintel.alerts.detector import AlertEvent, AlertEventType
from finintel.auth.passwords import sha256_hex

if TYPE_CHECKING:
    import httpx

logger = logging.getLogger("finintel.alerts.expo_push")

EXPO_PUSH_ENDPOINT = "https://exp.host/--/api/v2/push/send"
EXPO_PUSH_MAX_BATCH_SIZE = 100
DEFAULT_EXPO_PUSH_TIMEOUT_SECONDS = 10.0

_RF_CODE_RE = re.compile(r"\bRF_(?:0[1-9]|10)(?:_[A-Z0-9_]+)?\b")
_EXPO_TOKEN_RE = re.compile(r"Expo(?:nent)?PushToken\[[^\]]+\]")
_TN_PAT = r"tín" + r"\s+" + r"nhiệm"
_KN_PAT = r"khuyến" + r"\s+" + r"nghị"
_CREDIT_WORDING_RE = re.compile(
    rf"xếp\s+hạng\s+{_TN_PAT}"
    rf"|(?:xếp\s+)?bậc\s+{_TN_PAT}"
    rf"|phân\s+tầng\s+{_TN_PAT}"
    rf"|\b{_TN_PAT}\b",
    re.IGNORECASE,
)
_ADVISORY_WORDING_RE = re.compile(
    rf"{_KN_PAT}\s+(?:mua|bán)(?:\s*/\s*(?:mua|bán))?",
    re.IGNORECASE,
)

EXPO_ANDROID_ALERT_CHANNEL_ID = "finintel-risk-alerts"

_EVENT_TYPE_TO_TAB: dict[AlertEventType, str] = {
    AlertEventType.NEW_FILING_PUBLISHED: "filings",
    AlertEventType.RISK_TIER_UPGRADE: "risk",
    AlertEventType.NEW_RED_FLAG_TRIGGERED: "quality",
    AlertEventType.REGULATORY_EVENT_ISSUED: "overview",
    AlertEventType.MERTON_DTD_BREACH: "risk",
}

ExpoPushSenderFn = Callable[[list[dict[str, Any]]], Any]


def sanitize_push_text(text: str) -> str:
    """Strip internal ``RF_01..RF_10`` codes and restricted legal phrasing for push payloads."""
    cleaned = _RF_CODE_RE.sub("quy tắc kiểm tra kế toán", text)
    cleaned = _CREDIT_WORDING_RE.sub("chỉ báo rủi ro định lượng", cleaned)
    cleaned = _ADVISORY_WORDING_RE.sub("thông tin tham khảo", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


@dataclass(frozen=True)
class ExpoPushTicket:
    """Normalized per-message receipt returned by the Expo Push API."""

    token: str
    status: Literal["ok", "error"]
    ticket_id: str | None = None
    error_code: str | None = None
    message: str | None = None
    http_status: int | None = None


def _parse_ticket(
    token: str,
    raw: Any,
    *,
    http_status: int | None,
) -> ExpoPushTicket:
    if not isinstance(raw, Mapping):
        return ExpoPushTicket(
            token=token,
            status="error",
            error_code="INVALID_TICKET",
            message="Malformed Expo Push ticket entry.",
            http_status=http_status,
        )
    status_raw = str(raw.get("status", "")).lower()
    if status_raw == "ok":
        return ExpoPushTicket(
            token=token,
            status="ok",
            ticket_id=str(raw["id"]) if raw.get("id") is not None else None,
            http_status=http_status,
        )
    details = raw.get("details")
    err_code: str | None = None
    if isinstance(details, Mapping) and details.get("error") is not None:
        err_code = str(details["error"])
    elif raw.get("error") is not None:
        err_code = str(raw["error"])
    return ExpoPushTicket(
        token=token,
        status="error",
        ticket_id=str(raw["id"]) if raw.get("id") is not None else None,
        error_code=err_code or "EXPO_PUSH_ERROR",
        message=str(raw["message"]) if raw.get("message") is not None else None,
        http_status=http_status,
    )


def _extract_ticket_list(payload: Any) -> list[Any] | None:
    if isinstance(payload, list):
        return payload
    if isinstance(payload, Mapping) and isinstance(payload.get("data"), list):
        return list(payload["data"])
    return None


class ExpoPushAdapter:
    """Batched Expo Push Notification HTTP client (``<= 100`` messages per request)."""

    def __init__(
        self,
        *,
        endpoint: str = EXPO_PUSH_ENDPOINT,
        access_token: str | None = None,
        http_client: httpx.Client | None = None,
        sender: ExpoPushSenderFn | None = None,
        max_batch_size: int = EXPO_PUSH_MAX_BATCH_SIZE,
        timeout_seconds: float = DEFAULT_EXPO_PUSH_TIMEOUT_SECONDS,
    ) -> None:
        self._endpoint = endpoint
        self._explicit_access_token = access_token
        self._http_client = http_client
        self._sender = sender
        self._max_batch_size = max(1, min(max_batch_size, EXPO_PUSH_MAX_BATCH_SIZE))
        self._timeout_seconds = max(0.5, float(timeout_seconds))

    def _resolve_access_token(self) -> str:
        if self._explicit_access_token is not None:
            return self._explicit_access_token.strip()
        return os.getenv("FININTEL_EXPO_ACCESS_TOKEN", "").strip()

    def _send_batch(self, batch: list[dict[str, Any]]) -> list[ExpoPushTicket]:
        tokens = [str(m.get("to", "")) for m in batch]
        if self._sender is not None:
            try:
                raw_resp = self._sender(batch)
            except Exception as exc:
                return [
                    ExpoPushTicket(
                        token=tok,
                        status="error",
                        error_code=type(exc).__name__,
                        message=f"Expo push sender failed ({type(exc).__name__}).",
                    )
                    for tok in tokens
                ]
            if raw_resp is None:
                return [ExpoPushTicket(token=tok, status="ok") for tok in tokens]
            raw_list = _extract_ticket_list(raw_resp)
            if raw_list is None:
                return [
                    ExpoPushTicket(
                        token=tok,
                        status="error",
                        error_code="INVALID_RESPONSE",
                        message="Unexpected Expo Push response shape.",
                    )
                    for tok in tokens
                ]
            return [
                _parse_ticket(
                    tok,
                    raw_list[idx] if idx < len(raw_list) else None,
                    http_status=200,
                )
                for idx, tok in enumerate(tokens)
            ]

        import httpx as httpx_mod

        headers: dict[str, str] = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "Accept-Encoding": "gzip, deflate",
        }
        bearer = self._resolve_access_token()
        if bearer:
            headers["Authorization"] = f"Bearer {bearer}"

        owns_client = self._http_client is None
        client = (
            httpx_mod.Client(
                follow_redirects=False,
                timeout=httpx_mod.Timeout(self._timeout_seconds),
            )
            if self._http_client is None
            else self._http_client
        )
        try:
            resp = client.post(self._endpoint, json=batch, headers=headers)
            if not (200 <= resp.status_code < 300):
                return [
                    ExpoPushTicket(
                        token=tok,
                        status="error",
                        error_code=f"HTTP_{resp.status_code}",
                        message=f"Expo Push returned HTTP {resp.status_code}.",
                        http_status=resp.status_code,
                    )
                    for tok in tokens
                ]
            raw_list = _extract_ticket_list(resp.json())
            if raw_list is None:
                return [
                    ExpoPushTicket(
                        token=tok,
                        status="error",
                        error_code="INVALID_RESPONSE",
                        message="Expo Push response missing 'data' list.",
                        http_status=resp.status_code,
                    )
                    for tok in tokens
                ]
            return [
                _parse_ticket(
                    tok,
                    raw_list[idx] if idx < len(raw_list) else None,
                    http_status=resp.status_code,
                )
                for idx, tok in enumerate(tokens)
            ]
        except Exception as exc:
            return [
                ExpoPushTicket(
                    token=tok,
                    status="error",
                    error_code=type(exc).__name__,
                    message=f"Expo Push request failed ({type(exc).__name__}).",
                )
                for tok in tokens
            ]
        finally:
            if owns_client:
                client.close()

    def send_messages(
        self, messages: Sequence[Mapping[str, Any]]
    ) -> list[ExpoPushTicket]:
        """Chunk ``messages`` into batches of at most ``100`` and return aligned tickets."""
        if not messages:
            return []
        tickets: list[ExpoPushTicket] = []
        for idx in range(0, len(messages), self._max_batch_size):
            batch = [dict(m) for m in messages[idx : idx + self._max_batch_size]]
            tickets.extend(self._send_batch(batch))
        return tickets


def build_expo_push_message(
    *,
    device: PushDeviceRecord,
    event: AlertEvent,
    notification_id: UUID | None = None,
) -> dict[str, Any]:
    """Build a compliant Expo Push message payload with deep-link metadata."""
    title = sanitize_push_text(f"[FinIntel · {event.severity}] {event.ticker}")
    body = sanitize_push_text(event.title_vi)
    return {
        "to": device.expo_push_token,
        "title": title,
        "body": body,
        "sound": "default",
        "channelId": EXPO_ANDROID_ALERT_CHANNEL_ID,
        "priority": "high" if event.severity in {"CRITICAL", "HIGH"} else "default",
        "data": {
            "route": f"/companies/{event.ticker}",
            "ticker": event.ticker,
            "tab": _EVENT_TYPE_TO_TAB.get(event.event_type, "overview"),
            "notification_id": str(notification_id)
            if notification_id is not None
            else None,
            "event_type": event.event_type.value,
            "severity": event.severity,
        },
    }


def dispatch_expo_push_for_subscriber(
    store: AlertStoreProtocol,
    adapter: ExpoPushAdapter,
    *,
    sub: MatchedSubscriber,
    items: Sequence[tuple[AlertEvent, UUID]],
    notification_ids: Mapping[str, UUID] | None = None,
    now_utc: datetime | None = None,
) -> int:
    """Send deduplicated Expo Push alerts to every active device of ``sub``."""
    if not sub.has_alert_consent or not sub.subscription.push_enabled or not items:
        return 0
    active_devices = [d for d in sub.push_devices if d.is_active]
    if not active_devices:
        return 0

    now = now_utc or datetime.now(UTC)
    pending: list[tuple[PushDeviceRecord, UUID, dict[str, Any]]] = []
    for ev, event_id in items:
        notif_id = notification_ids.get(ev.dedup_key) if notification_ids else None
        for device in active_devices:
            push_dedup = f"push:{device.device_id}:{ev.dedup_key}"
            delivery_id, claimed = store.claim_delivery(
                user_id=sub.user_id,
                event_id=event_id,
                channel="EXPO_PUSH",
                dedup_key=push_dedup,
            )
            if not claimed:
                continue
            msg = build_expo_push_message(
                device=device,
                event=ev,
                notification_id=notif_id,
            )
            pending.append((device, delivery_id, msg))

    if not pending:
        return 0

    tickets = adapter.send_messages([msg for _, _, msg in pending])
    sent_count = 0
    deactivated_devices: set[UUID] = set()
    for (device, delivery_id, _), ticket in zip(pending, tickets, strict=True):
        if ticket.status == "ok":
            store.update_delivery_status(
                delivery_id,
                status="SENT",
                attempts=1,
                http_status=ticket.http_status,
                delivered_at=now,
            )
            sent_count += 1
        else:
            err_code = ticket.error_code or "EXPO_PUSH_ERROR"
            safe_error = _EXPO_TOKEN_RE.sub(
                "[REDACTED]",
                ticket.message or "Expo Push delivery failed.",
            )[:200]
            store.update_delivery_status(
                delivery_id,
                status="DEAD_LETTER",
                attempts=1,
                http_status=ticket.http_status,
                error_code=err_code,
                last_error=safe_error,
            )
            if (
                err_code == "DeviceNotRegistered"
                and device.device_id not in deactivated_devices
            ):
                store.deactivate_push_device(
                    user_id=sub.user_id,
                    device_id=device.device_id,
                )
                deactivated_devices.add(device.device_id)
                logger.info(
                    "expo_push_device_not_registered_deactivated",
                    extra={
                        "event": "expo_push_device_not_registered_deactivated",
                        "user_hash": sha256_hex(str(sub.user_id))[:12],
                        "device_id": str(device.device_id),
                    },
                )
    return sent_count


__all__ = [
    "DEFAULT_EXPO_PUSH_TIMEOUT_SECONDS",
    "EXPO_ANDROID_ALERT_CHANNEL_ID",
    "EXPO_PUSH_ENDPOINT",
    "EXPO_PUSH_MAX_BATCH_SIZE",
    "ExpoPushAdapter",
    "ExpoPushSenderFn",
    "ExpoPushTicket",
    "build_expo_push_message",
    "dispatch_expo_push_for_subscriber",
    "sanitize_push_text",
]
