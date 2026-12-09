"""In-memory B2B API gateway store for offline mode and unit tests (V3-25)."""

from __future__ import annotations

import threading
from datetime import UTC, date, datetime
from uuid import UUID, uuid4

from finintel.api_gateway.keys import (
    DEFAULT_DAILY_LIMIT,
    DEFAULT_RATE_LIMIT_PER_MIN,
    ApiKeyRecord,
    ApiUsageRecord,
    B2BWebhookRecord,
)
from finintel.auth._store import AppStoreProtocol
from finintel.auth.dependencies import UserRole
from finintel.domain.compliance import ConsentPurpose

B2B_WEBHOOK_CIRCUIT_BREAKER_THRESHOLD = 5


class InMemoryApiGatewayStore:
    """Thread-safe offline store for API keys, usage, and B2B webhooks."""

    def __init__(self, *, app_store: AppStoreProtocol | None = None) -> None:
        self._lock = threading.Lock()
        self._app_store = app_store
        self._keys: dict[UUID, ApiKeyRecord] = {}
        self._hash_index: dict[str, UUID] = {}
        self._usage: dict[tuple[date, UUID, str, str], ApiUsageRecord] = {}
        self._webhooks: dict[UUID, B2BWebhookRecord] = {}
        self._webhook_failures: dict[UUID, int] = {}

    def _has_active_b2b_webhook_entitlement(self, user_id: UUID) -> bool:
        if self._app_store is None:
            return False
        user = self._app_store.get_user_by_id(user_id)
        if (
            user is None
            or not user.is_active
            or user.role
            not in (UserRole.USER, UserRole.RESEARCHER, UserRole.INTERNAL_OPS)
        ):
            return False
        return any(
            c.purpose == ConsentPurpose.ALERT_NOTIFICATIONS
            and c.granted
            and c.withdrawn_at is None
            for c in self._app_store.list_user_consents(user_id)
        )

    def create_api_key(
        self,
        *,
        user_id: UUID,
        name: str,
        key_prefix: str,
        key_hash: str,
        scopes: tuple[str, ...],
        rate_limit_per_min: int = DEFAULT_RATE_LIMIT_PER_MIN,
        daily_limit: int = DEFAULT_DAILY_LIMIT,
        expires_at: datetime | None = None,
    ) -> ApiKeyRecord:
        now = datetime.now(UTC)
        rec = ApiKeyRecord(
            key_id=uuid4(),
            user_id=user_id,
            name=name.strip(),
            key_prefix=key_prefix,
            key_hash=key_hash,
            scopes=scopes,
            rate_limit_per_min=rate_limit_per_min,
            daily_limit=daily_limit,
            is_active=True,
            last_used_at=None,
            expires_at=expires_at,
            revoked_at=None,
            created_at=now,
            updated_at=now,
        )
        with self._lock:
            self._keys[rec.key_id] = rec
            self._hash_index[key_hash] = rec.key_id
        return rec

    def list_api_keys(self, user_id: UUID) -> list[ApiKeyRecord]:
        with self._lock:
            items = [k for k in self._keys.values() if k.user_id == user_id]
        return sorted(items, key=lambda k: k.created_at, reverse=True)

    def get_api_key(self, user_id: UUID, key_id: UUID) -> ApiKeyRecord | None:
        with self._lock:
            rec = self._keys.get(key_id)
            return rec if rec is not None and rec.user_id == user_id else None

    def revoke_api_key(
        self,
        user_id: UUID,
        key_id: UUID,
        *,
        revoked_at: datetime,
        active_only: bool = False,
    ) -> ApiKeyRecord | None:
        with self._lock:
            rec = self._keys.get(key_id)
            if rec is None or rec.user_id != user_id:
                return None
            if active_only and not rec.is_usable(now=revoked_at):
                return None
            updated = ApiKeyRecord(
                key_id=rec.key_id,
                user_id=rec.user_id,
                name=rec.name,
                key_prefix=rec.key_prefix,
                key_hash=rec.key_hash,
                scopes=rec.scopes,
                rate_limit_per_min=rec.rate_limit_per_min,
                daily_limit=rec.daily_limit,
                is_active=False,
                last_used_at=rec.last_used_at,
                expires_at=rec.expires_at,
                revoked_at=rec.revoked_at or revoked_at,
                created_at=rec.created_at,
                updated_at=revoked_at,
            )
            self._keys[key_id] = updated
            return updated

    def find_key_by_hash(self, key_hash: str) -> ApiKeyRecord | None:
        with self._lock:
            kid = self._hash_index.get(key_hash)
            rec = self._keys.get(kid) if kid is not None else None
        if rec is not None and self._app_store is not None:
            owner = self._app_store.get_user_by_id(rec.user_id)
            if (
                owner is None
                or not owner.is_active
                or owner.role
                not in (UserRole.USER, UserRole.RESEARCHER, UserRole.INTERNAL_OPS)
            ):
                return None
        return rec

    def touch_key_last_used(self, key_id: UUID, *, used_at: datetime) -> None:
        with self._lock:
            rec = self._keys.get(key_id)
            if rec is None:
                return
            self._keys[key_id] = ApiKeyRecord(
                key_id=rec.key_id,
                user_id=rec.user_id,
                name=rec.name,
                key_prefix=rec.key_prefix,
                key_hash=rec.key_hash,
                scopes=rec.scopes,
                rate_limit_per_min=rec.rate_limit_per_min,
                daily_limit=rec.daily_limit,
                is_active=rec.is_active,
                last_used_at=used_at,
                expires_at=rec.expires_at,
                revoked_at=rec.revoked_at,
                created_at=rec.created_at,
                updated_at=rec.updated_at,
            )

    def record_usage(
        self,
        *,
        usage_date: date,
        key_id: UUID,
        user_id: UUID,
        endpoint: str,
        status_code: int,
        cache_hit: bool = False,
        now: datetime | None = None,
    ) -> None:
        ts = now or datetime.now(UTC)
        clean_ep = endpoint[:128]
        status_class = f"{max(2, min(5, status_code // 100))}xx"
        bucket = (usage_date, key_id, clean_ep, status_class)
        with self._lock:
            key_rec = self._keys.get(key_id)
            prefix = key_rec.key_prefix if key_rec is not None else "fi_res"
            existing = self._usage.get(bucket)
            if existing is None:
                self._usage[bucket] = ApiUsageRecord(
                    usage_date=usage_date,
                    key_id=key_id,
                    key_prefix=prefix,
                    user_id=user_id,
                    endpoint=clean_ep,
                    status_class=status_class,
                    request_count=1,
                    cache_hits=1 if cache_hit else 0,
                    last_request_at=ts,
                )
            else:
                self._usage[bucket] = ApiUsageRecord(
                    usage_date=existing.usage_date,
                    key_id=existing.key_id,
                    key_prefix=existing.key_prefix,
                    user_id=existing.user_id,
                    endpoint=existing.endpoint,
                    status_class=existing.status_class,
                    request_count=existing.request_count + 1,
                    cache_hits=existing.cache_hits + (1 if cache_hit else 0),
                    last_request_at=ts,
                )

    def list_usage(
        self, user_id: UUID, *, from_date: date, to_date: date
    ) -> list[ApiUsageRecord]:
        with self._lock:
            items = [
                u
                for u in self._usage.values()
                if u.user_id == user_id and from_date <= u.usage_date <= to_date
            ]
        return sorted(items, key=lambda u: (u.usage_date, u.endpoint), reverse=True)

    def create_webhook(
        self,
        *,
        user_id: UUID,
        label: str,
        url: str,
        secret_hmac: str,
        event_types: tuple[str, ...],
    ) -> B2BWebhookRecord:
        now = datetime.now(UTC)
        clean_url = url.strip()
        with self._lock:
            if any(
                w.user_id == user_id and w.url == clean_url
                for w in self._webhooks.values()
            ):
                raise ValueError("Webhook URL này đã được đăng ký.")
            rec = B2BWebhookRecord(
                endpoint_id=uuid4(),
                user_id=user_id,
                label=label.strip(),
                url=clean_url,
                secret_hmac=secret_hmac,
                event_types=event_types,
                is_active=True,
                last_status=None,
                last_error=None,
                last_delivered_at=None,
                created_at=now,
                updated_at=now,
            )
            self._webhooks[rec.endpoint_id] = rec
            self._webhook_failures[rec.endpoint_id] = 0
        return rec

    def list_webhooks(self, user_id: UUID) -> list[B2BWebhookRecord]:
        with self._lock:
            items = [w for w in self._webhooks.values() if w.user_id == user_id]
        return sorted(items, key=lambda w: w.created_at, reverse=True)

    def list_active_webhooks_for_event(self, event_type: str) -> list[B2BWebhookRecord]:
        with self._lock:
            candidates = [
                w
                for w in self._webhooks.values()
                if w.is_active and (not w.event_types or event_type in w.event_types)
            ]
        items = [
            w for w in candidates if self._has_active_b2b_webhook_entitlement(w.user_id)
        ]
        return sorted(items, key=lambda w: w.created_at)

    def get_webhook(self, user_id: UUID, endpoint_id: UUID) -> B2BWebhookRecord | None:
        with self._lock:
            rec = self._webhooks.get(endpoint_id)
            return rec if rec is not None and rec.user_id == user_id else None

    def update_webhook(
        self,
        *,
        user_id: UUID,
        endpoint_id: UUID,
        label: str | None = None,
        url: str | None = None,
        secret_hmac: str | None = None,
        event_types: tuple[str, ...] | None = None,
        is_active: bool | None = None,
    ) -> B2BWebhookRecord | None:
        with self._lock:
            rec = self._webhooks.get(endpoint_id)
            if rec is None or rec.user_id != user_id:
                return None
            clean_url = url.strip() if url is not None else rec.url
            if clean_url != rec.url and any(
                w.user_id == user_id
                and w.endpoint_id != endpoint_id
                and w.url == clean_url
                for w in self._webhooks.values()
            ):
                raise ValueError("Webhook URL này đã được đăng ký.")
            next_label = label.strip() if label is not None else rec.label
            next_secret = (
                secret_hmac.strip()
                if secret_hmac is not None and secret_hmac.strip()
                else rec.secret_hmac
            )
            next_events = event_types if event_types is not None else rec.event_types
            next_active = is_active if is_active is not None else rec.is_active
            if is_active is True:
                self._webhook_failures[endpoint_id] = 0
            updated = B2BWebhookRecord(
                endpoint_id=rec.endpoint_id,
                user_id=rec.user_id,
                label=next_label,
                url=clean_url,
                secret_hmac=next_secret,
                event_types=next_events,
                is_active=next_active,
                last_status=rec.last_status,
                last_error=None if is_active is True else rec.last_error,
                last_delivered_at=rec.last_delivered_at,
                created_at=rec.created_at,
                updated_at=datetime.now(UTC),
            )
            self._webhooks[endpoint_id] = updated
            return updated

    def delete_webhook(self, user_id: UUID, endpoint_id: UUID) -> bool:
        with self._lock:
            rec = self._webhooks.get(endpoint_id)
            if rec is None or rec.user_id != user_id:
                return False
            del self._webhooks[endpoint_id]
            self._webhook_failures.pop(endpoint_id, None)
            return True

    def update_webhook_delivery(
        self,
        endpoint_id: UUID,
        *,
        http_status: int | None,
        error: str | None,
        delivered_at: datetime | None,
    ) -> None:
        with self._lock:
            rec = self._webhooks.get(endpoint_id)
            if rec is None:
                return
            if delivered_at is not None and error is None:
                self._webhook_failures[endpoint_id] = 0
                next_active = True
                next_delivered: datetime | None = delivered_at
            else:
                fails = self._webhook_failures.get(endpoint_id, 0) + 1
                self._webhook_failures[endpoint_id] = fails
                next_active = (
                    False
                    if fails >= B2B_WEBHOOK_CIRCUIT_BREAKER_THRESHOLD
                    else rec.is_active
                )
                next_delivered = rec.last_delivered_at
            self._webhooks[endpoint_id] = B2BWebhookRecord(
                endpoint_id=rec.endpoint_id,
                user_id=rec.user_id,
                label=rec.label,
                url=rec.url,
                secret_hmac=rec.secret_hmac,
                event_types=rec.event_types,
                is_active=next_active,
                last_status=http_status,
                last_error=error,
                last_delivered_at=next_delivered,
                created_at=rec.created_at,
                updated_at=datetime.now(UTC),
            )

    def erase_for_user(self, user_id: UUID) -> None:
        with self._lock:
            removed_key_ids: set[UUID] = set()
            for kid in [k for k, v in self._keys.items() if v.user_id == user_id]:
                rec = self._keys.pop(kid, None)
                if rec is not None:
                    removed_key_ids.add(kid)
                    self._hash_index.pop(rec.key_hash, None)
            for bkey in [
                k
                for k, v in self._usage.items()
                if v.user_id == user_id or v.key_id in removed_key_ids
            ]:
                self._usage.pop(bkey, None)
            for wid in [k for k, v in self._webhooks.items() if v.user_id == user_id]:
                self._webhooks.pop(wid, None)

    def close(self) -> None:
        """No-op close hook matching ``PostgresApiGatewayStore.close()``."""


__all__ = ["InMemoryApiGatewayStore"]
