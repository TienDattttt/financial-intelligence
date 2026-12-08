"""Pydantic HTTP schemas for ``/api/v3/alerts/*`` endpoints (V3-18)."""

from __future__ import annotations

from datetime import datetime
import re
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator

from finintel.alerts.detector import AlertEventType, AlertSeverity

_EXPO_PUSH_TOKEN_RE = re.compile(r"^Expo(?:nent)?PushToken\[[^\s\[\]]{1,180}\]$")


class AlertNotificationItem(BaseModel):
    notification_id: UUID
    event_id: UUID | None = None
    ticker: str
    event_type: AlertEventType
    severity: AlertSeverity
    title_vi: str
    company_url: str
    evidence: dict[str, object]
    is_read: bool
    read_at: datetime | None = None
    created_at: datetime


class NotificationsListResponse(BaseModel):
    items: list[AlertNotificationItem]
    total: int
    unread_count: int
    limit: int
    offset: int


class NotificationReadResponse(BaseModel):
    notification_id: UUID
    is_read: bool
    read_at: datetime | None = None


class MarkAllReadResponse(BaseModel):
    status: Literal["OK"]
    updated_count: int


class AlertSubscriptionResponse(BaseModel):
    subscription_id: UUID
    watchlist_id: UUID | None = None
    event_types: list[AlertEventType]
    in_app_enabled: bool
    email_digest_enabled: bool
    email_frequency: Literal["INSTANT", "DAILY_DIGEST"]
    telegram_enabled: bool
    telegram_chat_id: str | None = None
    webhook_enabled: bool
    webhook_url: str | None = None
    webhook_secret_configured: bool
    merton_dtd_threshold: float
    is_active: bool
    has_alert_consent: bool
    updated_at: datetime
    push_enabled: bool = True


class AlertSubscriptionUpdateRequest(BaseModel):
    watchlist_id: UUID | None = None
    event_types: list[AlertEventType] = Field(
        default_factory=lambda: list(AlertEventType)
    )
    in_app_enabled: bool = True
    email_digest_enabled: bool = False
    email_frequency: Literal["INSTANT", "DAILY_DIGEST"] = "DAILY_DIGEST"
    telegram_enabled: bool = False
    telegram_chat_id: str | None = Field(default=None, max_length=64)
    webhook_enabled: bool = False
    webhook_url: str | None = Field(default=None, max_length=500)
    webhook_secret_hmac: str | None = Field(default=None, max_length=256)
    merton_dtd_threshold: float = Field(default=1.5, ge=0.0, le=10.0)
    is_active: bool = True
    push_enabled: bool | None = None


class PushDeviceRegisterRequest(BaseModel):
    expo_push_token: str = Field(..., min_length=1, max_length=200)
    platform: Literal["ios", "android"]
    device_label: str | None = Field(default=None, max_length=64)

    @field_validator("expo_push_token")
    @classmethod
    def _validate_expo_push_token(cls, value: str) -> str:
        cleaned = value.strip()
        if not _EXPO_PUSH_TOKEN_RE.fullmatch(cleaned):
            raise ValueError(
                "Mã thiết bị Expo Push không hợp lệ (cần dạng ExponentPushToken[...])."
            )
        return cleaned


class PushDeviceItem(BaseModel):
    device_id: UUID
    expo_push_token: str
    platform: Literal["ios", "android"]
    device_label: str | None = None
    is_active: bool
    created_at: datetime
    updated_at: datetime


class PushDevicesListResponse(BaseModel):
    devices: list[PushDeviceItem]


class PushDeviceDeleteResponse(BaseModel):
    status: Literal["OK"]
    device_id: UUID


class WebhookTestRequest(BaseModel):
    webhook_url: str | None = Field(default=None, max_length=500)
    webhook_secret_hmac: str | None = Field(default=None, max_length=256)


class WebhookTestResponse(BaseModel):
    delivered: bool
    http_status: int | None = None
    signature_header_prefix: str | None = None
    detail: str


__all__ = [
    "AlertNotificationItem",
    "AlertSubscriptionResponse",
    "AlertSubscriptionUpdateRequest",
    "MarkAllReadResponse",
    "NotificationReadResponse",
    "NotificationsListResponse",
    "PushDeviceDeleteResponse",
    "PushDeviceItem",
    "PushDeviceRegisterRequest",
    "PushDevicesListResponse",
    "WebhookTestRequest",
    "WebhookTestResponse",
]
