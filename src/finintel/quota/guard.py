"""Atomic Fair-Use Quota Guard (V3-19)."""

from __future__ import annotations

import hashlib
import importlib
import logging
import os
import threading
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Protocol
from uuid import UUID

from finintel.auth.dependencies import AuthenticatedUser, UserRole
from finintel.quota.policies import (
    ALL_QUOTA_METERS,
    VIETNAM_TIMEZONE_NAME,
    QuotaMeter,
    current_quota_window,
    get_role_quota_policy,
    seconds_until_reset,
)

logger = logging.getLogger("finintel.quota.guard")


def hash_actor_subject(subject: str) -> str:
    """Return a non-reversible SHA-256 hex digest for ledger attribution."""
    return hashlib.sha256(subject.encode("utf-8")).hexdigest()


class QuotaBackendUnavailableError(RuntimeError):
    """Raised when both Valkey and PostgreSQL quota backends are unavailable (HTTP 503)."""

    def __init__(self, detail: str | None = None) -> None:
        msg = (
            detail
            or "Dịch vụ kiểm soát hạn mức tạm thời không khả dụng; vui lòng thử lại sau."
        )
        super().__init__(msg)
        self.status_code = 503
        self.detail = msg


class QuotaExceededError(Exception):
    """Raised when a user exceeds their daily fair-use quota (HTTP 429)."""

    def __init__(
        self,
        *,
        meter: QuotaMeter,
        limit: int,
        used: int,
        reset_at: datetime,
        detail: str | None = None,
    ) -> None:
        reset_label = reset_at.strftime("%H:%M %d/%m/%Y (UTC+7)")
        msg = detail or (
            f"Bạn đã sử dụng hết {used}/{limit} lượt miễn phí hôm nay cho tác vụ này. "
            f"Hạn mức sẽ được làm mới lúc {reset_label}."
        )
        super().__init__(msg)
        self.status_code = 429
        self.meter = meter
        self.limit = limit
        self.used = used
        self.reset_at = reset_at
        self.detail = msg
        self.headers: dict[str, str] = {
            "Retry-After": str(seconds_until_reset(reset_at)),
            "X-Quota-Reset": reset_at.isoformat(),
            "X-Quota-Limit": str(limit),
            "X-Quota-Remaining": "0",
        }


@dataclass(frozen=True, slots=True)
class QuotaReceipt:
    """Receipt returned after atomic quota reservation/consumption."""

    subject_key: str
    meter: QuotaMeter
    quota_date: date
    units: int
    used: int
    limit: int | None
    remaining: int | None
    unlimited: bool
    reset_at: datetime


@dataclass(frozen=True, slots=True)
class MeterQuotaSnapshot:
    """Current daily usage snapshot for a single meter."""

    meter: QuotaMeter
    used: int
    limit: int | None
    remaining: int | None
    unlimited: bool
    reset_at: datetime


@dataclass(frozen=True, slots=True)
class UserQuotaSnapshot:
    """Full daily quota overview for an authenticated or anonymous user."""

    authenticated: bool
    role: UserRole | str
    quota_date: date
    timezone: str
    reset_at: datetime
    meters: tuple[MeterQuotaSnapshot, ...]


class QuotaStoreProtocol(Protocol):
    """Storage backend protocol for atomic quota counters."""

    def check_and_consume_subject(
        self,
        *,
        subject_key: str,
        meter: QuotaMeter,
        limit: int | None,
        unlimited: bool,
        units: int,
        now: datetime | None = None,
    ) -> QuotaReceipt: ...

    def refund_subject(self, receipt: QuotaReceipt) -> None: ...

    def get_subject_used(
        self,
        *,
        subject_key: str,
        meter: QuotaMeter,
        now: datetime | None = None,
    ) -> int: ...

    def list_usage_for_user(self, user_id: UUID) -> list[dict[str, object]]: ...

    def erase_for_user(self, user_id: UUID) -> None: ...


class InMemoryQuotaStore:
    """Thread-safe atomic in-memory quota store."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._usage: dict[tuple[date, str, QuotaMeter], int] = {}

    def check_and_consume_subject(
        self,
        *,
        subject_key: str,
        meter: QuotaMeter,
        limit: int | None,
        unlimited: bool,
        units: int,
        now: datetime | None = None,
    ) -> QuotaReceipt:
        if units < 1:
            raise ValueError("units must be >= 1")
        qdate, reset_at = current_quota_window(now)
        with self._lock:
            key = (qdate, subject_key, meter)
            used = self._usage.get(key, 0)
            if not unlimited and limit is not None and (used + units) > limit:
                raise QuotaExceededError(
                    meter=meter,
                    limit=limit,
                    used=used,
                    reset_at=reset_at,
                )
            new_used = used + units
            self._usage[key] = new_used
        remaining = None if (unlimited or limit is None) else max(0, limit - new_used)
        return QuotaReceipt(
            subject_key=subject_key,
            meter=meter,
            quota_date=qdate,
            units=units,
            used=new_used,
            limit=limit,
            remaining=remaining,
            unlimited=unlimited,
            reset_at=reset_at,
        )

    def refund_subject(self, receipt: QuotaReceipt) -> None:
        if receipt.units <= 0:
            return
        with self._lock:
            key = (receipt.quota_date, receipt.subject_key, receipt.meter)
            current = self._usage.get(key, 0)
            self._usage[key] = max(0, current - receipt.units)

    def get_subject_used(
        self,
        *,
        subject_key: str,
        meter: QuotaMeter,
        now: datetime | None = None,
    ) -> int:
        qdate, _ = current_quota_window(now)
        with self._lock:
            return self._usage.get((qdate, subject_key, meter), 0)

    def get_user_status(
        self,
        *,
        user: AuthenticatedUser | None,
        now: datetime | None = None,
    ) -> UserQuotaSnapshot:
        return build_user_quota_snapshot(store=self, user=user, now=now)

    def list_usage_for_user(self, user_id: UUID) -> list[dict[str, object]]:
        subject_key = f"user:{user_id}"
        with self._lock:
            rows: list[dict[str, object]] = [
                {
                    "quota_date": qdate.isoformat(),
                    "meter": str(meter),
                    "used_count": used,
                }
                for (qdate, skey, meter), used in self._usage.items()
                if skey == subject_key
            ]
        rows.sort(key=lambda r: (str(r["quota_date"]), str(r["meter"])), reverse=True)
        return rows

    def erase_for_user(self, user_id: UUID) -> None:
        subject_key = f"user:{user_id}"
        with self._lock:
            for k in [key for key in self._usage if key[1] == subject_key]:
                del self._usage[k]


_VALKEY_CONSUME_LUA = """
local key = KEYS[1]
local units = tonumber(ARGV[1])
local limit = tonumber(ARGV[2])
local ttl = tonumber(ARGV[3])
local current = tonumber(redis.call('GET', key) or '0')
if limit >= 0 and (current + units) > limit then
    return {0, current}
end
local updated = redis.call('INCRBY', key, units)
if ttl > 0 then
    redis.call('EXPIRE', key, ttl)
end
return {1, updated}
"""


_PG_DSN_UNSET = object()


class ValkeyBackedQuotaStore:
    """Atomic Valkey/Redis quota store with PostgreSQL ``usage_quota_daily`` failover."""

    def __init__(
        self,
        *,
        valkey_url: str | None = None,
        pg_dsn: str | None | object = _PG_DSN_UNSET,
    ) -> None:
        self._valkey_url = (valkey_url or "").strip() or None
        self._pg_dsn_explicit = pg_dsn is not _PG_DSN_UNSET
        self._pg_dsn = (
            pg_dsn.strip() or None
            if isinstance(pg_dsn, str)
            else (None if self._pg_dsn_explicit else None)
        )
        self._redis_client: Any | None = None

    def _resolve_pg_dsn(self) -> str | None:
        if self._pg_dsn_explicit:
            return self._pg_dsn
        return os.getenv("FININTEL_APP_PG_DSN", "").strip() or None

    def _get_redis(self) -> Any | None:
        if not self._valkey_url:
            return None
        if self._redis_client is not None:
            return self._redis_client
        try:
            redis_mod = importlib.import_module("redis")  # Lazy import (M-03)
            self._redis_client = redis_mod.Redis.from_url(
                self._valkey_url,
                socket_connect_timeout=1.0,
                socket_timeout=1.0,
                decode_responses=True,
            )
            return self._redis_client
        except Exception:
            return None

    @staticmethod
    def _parse_user_id(subject_key: str) -> Any:
        uuid_mod = importlib.import_module("uuid")
        raw = subject_key.removeprefix("user:").strip()
        try:
            return uuid_mod.UUID(raw)
        except (ValueError, AttributeError) as exc:
            raise QuotaBackendUnavailableError(
                "Không thể xác định định danh người dùng trong kho hạn mức."
            ) from exc

    def _connect_pg(self) -> Any:
        dsn = self._resolve_pg_dsn()
        if not dsn:
            raise QuotaBackendUnavailableError()
        try:
            psycopg_mod = importlib.import_module("psycopg")
            return psycopg_mod.connect(dsn, connect_timeout=3)
        except Exception as exc:
            raise QuotaBackendUnavailableError() from exc

    def _pg_check_and_consume_subject(
        self,
        *,
        subject_key: str,
        meter: QuotaMeter,
        limit: int | None,
        unlimited: bool,
        units: int,
        now: datetime | None = None,
    ) -> QuotaReceipt:
        qdate, reset_at = current_quota_window(now)
        user_id = self._parse_user_id(subject_key)
        stored_limit = 0 if (unlimited or limit is None) else int(limit)
        try:
            with self._connect_pg() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        INSERT INTO usage_quota_daily (
                            quota_date, user_id, meter, used_count, daily_limit, reset_at, updated_at
                        )
                        VALUES (%s, %s, %s, 0, %s, %s, NOW())
                        ON CONFLICT (quota_date, user_id, meter) DO NOTHING
                        """,
                        (qdate, user_id, meter, stored_limit, reset_at),
                    )
                    cur.execute(
                        """
                        SELECT used_count
                        FROM usage_quota_daily
                        WHERE quota_date = %s AND user_id = %s AND meter = %s
                        FOR UPDATE
                        """,
                        (qdate, user_id, meter),
                    )
                    row = cur.fetchone()
                    current_used = int(row[0]) if row is not None else 0
                    if (
                        not unlimited
                        and limit is not None
                        and (current_used + units) > limit
                    ):
                        conn.rollback()
                        raise QuotaExceededError(
                            meter=meter,
                            limit=limit,
                            used=current_used,
                            reset_at=reset_at,
                        )
                    cur.execute(
                        """
                        UPDATE usage_quota_daily
                        SET used_count = used_count + %s,
                            daily_limit = %s,
                            reset_at = %s,
                            updated_at = NOW()
                        WHERE quota_date = %s AND user_id = %s AND meter = %s
                        RETURNING used_count
                        """,
                        (units, stored_limit, reset_at, qdate, user_id, meter),
                    )
                    updated_row = cur.fetchone()
                    new_used = (
                        int(updated_row[0])
                        if updated_row is not None
                        else (current_used + units)
                    )
                conn.commit()
        except (QuotaExceededError, QuotaBackendUnavailableError):
            raise
        except Exception as exc:
            raise QuotaBackendUnavailableError() from exc

        remaining = None if (unlimited or limit is None) else max(0, limit - new_used)
        return QuotaReceipt(
            subject_key=subject_key,
            meter=meter,
            quota_date=qdate,
            units=units,
            used=new_used,
            limit=limit,
            remaining=remaining,
            unlimited=unlimited,
            reset_at=reset_at,
        )

    def _pg_refund_subject(self, receipt: QuotaReceipt) -> None:
        user_id = self._parse_user_id(receipt.subject_key)
        try:
            with self._connect_pg() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        UPDATE usage_quota_daily
                        SET used_count = GREATEST(0, used_count - %s),
                            updated_at = NOW()
                        WHERE quota_date = %s AND user_id = %s AND meter = %s
                        """,
                        (receipt.units, receipt.quota_date, user_id, receipt.meter),
                    )
                conn.commit()
        except QuotaBackendUnavailableError:
            raise
        except Exception as exc:
            raise QuotaBackendUnavailableError() from exc

    def _pg_get_subject_used(
        self,
        *,
        subject_key: str,
        meter: QuotaMeter,
        now: datetime | None = None,
    ) -> int:
        qdate, _ = current_quota_window(now)
        user_id = self._parse_user_id(subject_key)
        try:
            with self._connect_pg() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        SELECT used_count
                        FROM usage_quota_daily
                        WHERE quota_date = %s AND user_id = %s AND meter = %s
                        """,
                        (qdate, user_id, meter),
                    )
                    row = cur.fetchone()
            return max(0, int(row[0])) if row is not None else 0
        except QuotaBackendUnavailableError:
            raise
        except Exception as exc:
            raise QuotaBackendUnavailableError() from exc

    def check_and_consume_subject(
        self,
        *,
        subject_key: str,
        meter: QuotaMeter,
        limit: int | None,
        unlimited: bool,
        units: int,
        now: datetime | None = None,
    ) -> QuotaReceipt:
        if units < 1:
            raise ValueError("units must be >= 1")
        client = self._get_redis()
        if client is not None:
            qdate, reset_at = current_quota_window(now)
            ttl = seconds_until_reset(reset_at, now) + 300
            rkey = f"finintel:quota:{qdate.isoformat()}:{subject_key}:{meter}"
            eff_limit = -1 if (unlimited or limit is None) else int(limit)
            try:
                res = client.eval(_VALKEY_CONSUME_LUA, 1, rkey, units, eff_limit, ttl)
                allowed = int(res[0]) == 1
                val = int(res[1])
                if not allowed:
                    assert limit is not None
                    raise QuotaExceededError(
                        meter=meter,
                        limit=limit,
                        used=val,
                        reset_at=reset_at,
                    )
                remaining = (
                    None if (unlimited or limit is None) else max(0, limit - val)
                )
                return QuotaReceipt(
                    subject_key=subject_key,
                    meter=meter,
                    quota_date=qdate,
                    units=units,
                    used=val,
                    limit=limit,
                    remaining=remaining,
                    unlimited=unlimited,
                    reset_at=reset_at,
                )
            except QuotaExceededError:
                raise
            except Exception:
                pass
        return self._pg_check_and_consume_subject(
            subject_key=subject_key,
            meter=meter,
            limit=limit,
            unlimited=unlimited,
            units=units,
            now=now,
        )

    def refund_subject(self, receipt: QuotaReceipt) -> None:
        if receipt.units <= 0:
            return
        client = self._get_redis()
        if client is not None:
            rkey = (
                f"finintel:quota:{receipt.quota_date.isoformat()}:"
                f"{receipt.subject_key}:{receipt.meter}"
            )
            try:
                new_val = int(client.decrby(rkey, receipt.units))
                if new_val < 0:
                    client.set(rkey, 0)
                return
            except Exception:
                pass
        self._pg_refund_subject(receipt)

    def get_subject_used(
        self,
        *,
        subject_key: str,
        meter: QuotaMeter,
        now: datetime | None = None,
    ) -> int:
        client = self._get_redis()
        if client is not None:
            qdate, _ = current_quota_window(now)
            rkey = f"finintel:quota:{qdate.isoformat()}:{subject_key}:{meter}"
            try:
                raw = client.get(rkey)
                return max(0, int(raw)) if raw is not None else 0
            except Exception:
                pass
        return self._pg_get_subject_used(
            subject_key=subject_key,
            meter=meter,
            now=now,
        )

    def get_user_status(
        self,
        *,
        user: AuthenticatedUser | None,
        now: datetime | None = None,
    ) -> UserQuotaSnapshot:
        return build_user_quota_snapshot(store=self, user=user, now=now)

    def list_usage_for_user(self, user_id: UUID) -> list[dict[str, object]]:
        merged: dict[tuple[str, str], dict[str, object]] = {}
        if self._resolve_pg_dsn():
            try:
                with self._connect_pg() as conn:
                    with conn.cursor() as cur:
                        cur.execute(
                            """
                            SELECT quota_date, meter, used_count, daily_limit, reset_at, updated_at
                            FROM usage_quota_daily
                            WHERE user_id = %s
                            ORDER BY quota_date DESC, meter ASC
                            """,
                            (user_id,),
                        )
                        for row in cur.fetchall():
                            qdate_str = row[0].isoformat()
                            meter_str = str(row[1])
                            merged[(qdate_str, meter_str)] = {
                                "quota_date": qdate_str,
                                "meter": meter_str,
                                "used_count": int(row[2]),
                                "daily_limit": int(row[3]),
                                "reset_at": row[4].isoformat()
                                if row[4] is not None
                                else None,
                                "updated_at": row[5].isoformat()
                                if row[5] is not None
                                else None,
                            }
            except Exception as exc:
                logger.warning(
                    "quota_pg_usage_list_failed",
                    extra={
                        "event": "quota_pg_usage_list_failed",
                        "error_type": type(exc).__name__,
                    },
                )
        client = self._get_redis()
        if client is not None:
            try:
                prefix = f":user:{user_id}:"
                for rkey in client.scan_iter(
                    match=f"finintel:quota:*:user:{user_id}:*"
                ):
                    key_str = str(rkey)
                    if prefix not in key_str:
                        continue
                    qdate_part = key_str.removeprefix("finintel:quota:").split(":", 1)[
                        0
                    ]
                    meter_part = key_str.rsplit(":", 1)[-1]
                    raw_val = client.get(rkey)
                    if raw_val is None:
                        continue
                    used_val = max(0, int(raw_val))
                    pair = (qdate_part, meter_part)
                    if pair in merged:
                        prev_used = int(str(merged[pair].get("used_count", 0)))
                        merged[pair]["used_count"] = max(prev_used, used_val)
                    else:
                        merged[pair] = {
                            "quota_date": qdate_part,
                            "meter": meter_part,
                            "used_count": used_val,
                        }
            except Exception as exc:
                logger.warning(
                    "quota_valkey_usage_list_failed",
                    extra={
                        "event": "quota_valkey_usage_list_failed",
                        "error_type": type(exc).__name__,
                    },
                )
        rows = list(merged.values())
        rows.sort(key=lambda r: (str(r["quota_date"]), str(r["meter"])), reverse=True)
        return rows

    def erase_for_user(self, user_id: UUID) -> None:
        client = self._get_redis()
        if client is not None:
            try:
                keys = list(
                    client.scan_iter(match=f"finintel:quota:*:user:{user_id}:*")
                )
                if keys:
                    client.delete(*keys)
            except Exception as exc:
                logger.warning(
                    "quota_valkey_erase_failed",
                    extra={
                        "event": "quota_valkey_erase_failed",
                        "error_type": type(exc).__name__,
                    },
                )
        if self._resolve_pg_dsn():
            try:
                with self._connect_pg() as conn:
                    with conn.cursor() as cur:
                        cur.execute(
                            "DELETE FROM usage_quota_daily WHERE user_id = %s",
                            (user_id,),
                        )
                    conn.commit()
            except Exception as exc:
                logger.warning(
                    "quota_pg_erase_failed",
                    extra={
                        "event": "quota_pg_erase_failed",
                        "error_type": type(exc).__name__,
                    },
                )


def build_user_quota_snapshot(
    *,
    store: QuotaStoreProtocol,
    user: AuthenticatedUser | None,
    now: datetime | None = None,
) -> UserQuotaSnapshot:
    """Build current daily quota status for ``user`` (or anonymous visitor)."""
    qdate, reset_at = current_quota_window(now)

    if user is None:
        return UserQuotaSnapshot(
            authenticated=False,
            role="ANONYMOUS",
            quota_date=qdate,
            timezone=VIETNAM_TIMEZONE_NAME,
            reset_at=reset_at,
            meters=(),
        )

    policy = get_role_quota_policy(user.role)
    subject_key = f"user:{user.user_id}"
    meters: list[MeterQuotaSnapshot] = []
    for meter in ALL_QUOTA_METERS:
        used = store.get_subject_used(subject_key=subject_key, meter=meter, now=now)
        limit = policy.limit_for(meter)
        remaining = (
            None if (policy.unlimited or limit is None) else max(0, limit - used)
        )
        meters.append(
            MeterQuotaSnapshot(
                meter=meter,
                used=used,
                limit=limit,
                remaining=remaining,
                unlimited=policy.unlimited,
                reset_at=reset_at,
            )
        )
    return UserQuotaSnapshot(
        authenticated=True,
        role=user.role,
        quota_date=qdate,
        timezone=VIETNAM_TIMEZONE_NAME,
        reset_at=reset_at,
        meters=tuple(meters),
    )


_DEFAULT_STORE_LOCK = threading.Lock()
_DEFAULT_QUOTA_STORE: QuotaStoreProtocol | None = None


def get_default_quota_store() -> QuotaStoreProtocol:
    """Return process-wide default ``QuotaStoreProtocol`` instance."""
    global _DEFAULT_QUOTA_STORE
    if _DEFAULT_QUOTA_STORE is not None:
        return _DEFAULT_QUOTA_STORE
    with _DEFAULT_STORE_LOCK:
        if _DEFAULT_QUOTA_STORE is None:
            valkey_url = (
                os.getenv("FININTEL_VALKEY_URL")
                or os.getenv("FININTEL_REDIS_URL")
                or ""
            ).strip() or None
            pg_dsn = os.getenv("FININTEL_APP_PG_DSN", "").strip() or None
            _DEFAULT_QUOTA_STORE = ValkeyBackedQuotaStore(
                valkey_url=valkey_url,
                pg_dsn=pg_dsn if pg_dsn is not None else _PG_DSN_UNSET,
            )
        return _DEFAULT_QUOTA_STORE


class QuotaGuard:
    """High-level coordinator enforcing daily fair-use quota limits."""

    def __init__(self, store: QuotaStoreProtocol | None = None) -> None:
        self.store = store or get_default_quota_store()

    def enforce_and_consume(
        self,
        *,
        user: AuthenticatedUser,
        meter: QuotaMeter,
        units: int = 1,
        now: datetime | None = None,
    ) -> QuotaReceipt:
        """Atomically verify and consume user daily quota for ``meter``."""
        return self.enforce_and_consume_for_subject(
            user_id=user.user_id,
            role=user.role,
            meter=meter,
            units=units,
            now=now,
        )

    def enforce_and_consume_for_subject(
        self,
        *,
        user_id: UUID,
        role: UserRole | str,
        meter: QuotaMeter,
        units: int = 1,
        now: datetime | None = None,
    ) -> QuotaReceipt:
        """Atomically verify and consume daily quota for ``(user_id, role)``."""
        resolved_role = (
            role if isinstance(role, UserRole) else UserRole(str(role).strip().upper())
        )
        policy = get_role_quota_policy(resolved_role)
        limit = policy.limit_for(meter)
        return self.store.check_and_consume_subject(
            subject_key=f"user:{user_id}",
            meter=meter,
            limit=limit,
            unlimited=policy.unlimited,
            units=units,
            now=now,
        )

    def refund(self, receipt: QuotaReceipt | None) -> None:
        """Refund reserved units (must be called on cache HIT or 5xx error)."""
        if receipt is not None:
            self.store.refund_subject(receipt)

    def get_user_status(
        self,
        *,
        user: AuthenticatedUser | None,
        now: datetime | None = None,
    ) -> UserQuotaSnapshot:
        return build_user_quota_snapshot(store=self.store, user=user, now=now)

    def list_usage_for_user(self, user_id: UUID) -> list[dict[str, object]]:
        return self.store.list_usage_for_user(user_id)

    def erase_for_user(self, user_id: UUID) -> None:
        self.store.erase_for_user(user_id)


def enforce_and_consume_quota(
    *,
    user: AuthenticatedUser,
    meter: QuotaMeter,
    units: int = 1,
    store: QuotaStoreProtocol | None = None,
    now: datetime | None = None,
) -> QuotaReceipt:
    """Atomically check and consume daily fair-use quota."""
    guard = QuotaGuard(store=store)
    return guard.enforce_and_consume(user=user, meter=meter, units=units, now=now)


def refund_quota(
    receipt: QuotaReceipt | None,
    *,
    store: QuotaStoreProtocol | None = None,
) -> None:
    """Refund a previously reserved ``QuotaReceipt`` (e.g. on cache HIT or 5xx error)."""
    if receipt is None:
        return
    guard = QuotaGuard(store=store)
    guard.refund(receipt)


__all__ = [
    "InMemoryQuotaStore",
    "MeterQuotaSnapshot",
    "QuotaBackendUnavailableError",
    "QuotaExceededError",
    "QuotaGuard",
    "QuotaReceipt",
    "QuotaStoreProtocol",
    "UserQuotaSnapshot",
    "ValkeyBackedQuotaStore",
    "build_user_quota_snapshot",
    "enforce_and_consume_quota",
    "get_default_quota_store",
    "hash_actor_subject",
    "refund_quota",
]
