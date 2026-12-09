"""FinIntel V3.0 Early Warning Alerts module (``V3-16..V3-18``)."""

from __future__ import annotations

from finintel.alerts._expo_push import (
    EXPO_PUSH_ENDPOINT,
    EXPO_PUSH_MAX_BATCH_SIZE,
    ExpoPushAdapter,
    ExpoPushTicket,
    dispatch_expo_push_for_subscriber,
    sanitize_push_text,
)
from finintel.alerts._pg_store import PostgresAlertStore
from finintel.alerts._snapshot_delivery import run_dagster_snapshot_alert_delivery
from finintel.alerts._store import (
    AlertChannel,
    AlertStoreProtocol,
    AlertSubscriptionRecord,
    AlertSubscriptionUpsert,
    DeliveryRecord,
    DeliveryStatus,
    EmailFrequency,
    InMemoryAlertStore,
    PushDeviceRecord,
    PushPlatform,
    UserNotificationRecord,
)
from finintel.alerts.detector import (
    DEFAULT_MERTON_DTD_THRESHOLD,
    AlertEvent,
    AlertEventType,
    AlertSeverity,
    compute_alert_dedup_key,
    detect_snapshot_alerts,
)
from finintel.alerts.dispatcher import (
    AlertDispatcher,
    DispatchSummary,
    WebhookDeliveryResult,
    WebhookSSRFError,
    send_signed_webhook,
    sign_webhook_payload,
    validate_webhook_url,
    verify_webhook_signature,
)

__all__ = [
    "DEFAULT_MERTON_DTD_THRESHOLD",
    "EXPO_PUSH_ENDPOINT",
    "EXPO_PUSH_MAX_BATCH_SIZE",
    "AlertChannel",
    "AlertDispatcher",
    "AlertEvent",
    "AlertEventType",
    "AlertSeverity",
    "AlertStoreProtocol",
    "AlertSubscriptionRecord",
    "AlertSubscriptionUpsert",
    "DeliveryRecord",
    "DeliveryStatus",
    "DispatchSummary",
    "EmailFrequency",
    "ExpoPushAdapter",
    "ExpoPushTicket",
    "InMemoryAlertStore",
    "PostgresAlertStore",
    "PushDeviceRecord",
    "PushPlatform",
    "UserNotificationRecord",
    "WebhookDeliveryResult",
    "WebhookSSRFError",
    "compute_alert_dedup_key",
    "detect_snapshot_alerts",
    "dispatch_expo_push_for_subscriber",
    "run_dagster_snapshot_alert_delivery",
    "sanitize_push_text",
    "send_signed_webhook",
    "sign_webhook_payload",
    "validate_webhook_url",
    "verify_webhook_signature",
]
