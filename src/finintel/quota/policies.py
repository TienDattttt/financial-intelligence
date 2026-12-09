"""Non-commercial Fair-Use Quota policies (V3-19)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from finintel.auth.dependencies import UserRole

QuotaMeter = Literal["xlsx_export", "api_call"]
ALL_QUOTA_METERS: tuple[QuotaMeter, ...] = ("xlsx_export", "api_call")

VIETNAM_TIMEZONE_NAME = "Asia/Ho_Chi_Minh"
VIETNAM_TZ = ZoneInfo(VIETNAM_TIMEZONE_NAME)


def _env_int(name: str, default: int, *, minimum: int = 1) -> int:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        parsed = int(raw)
    except ValueError:
        return default
    return max(minimum, parsed)


@dataclass(frozen=True, slots=True)
class RoleQuotaPolicy:
    """Daily non-commercial fair-use limits for a given RBAC role."""

    role: UserRole
    xlsx_exports_per_day: int
    api_calls_per_day: int
    max_watchlists: int
    max_tickers_per_watchlist: int
    unlimited: bool = False

    def limit_for(self, meter: QuotaMeter) -> int | None:
        """Return daily numeric cap for ``meter``, or ``None`` when unlimited."""
        if self.unlimited:
            return None
        if meter == "xlsx_export":
            return self.xlsx_exports_per_day
        return self.api_calls_per_day


DEFAULT_ROLE_POLICIES: dict[UserRole, RoleQuotaPolicy] = {
    UserRole.USER: RoleQuotaPolicy(
        role=UserRole.USER,
        xlsx_exports_per_day=30,
        api_calls_per_day=1000,
        max_watchlists=20,
        max_tickers_per_watchlist=100,
        unlimited=False,
    ),
    UserRole.RESEARCHER: RoleQuotaPolicy(
        role=UserRole.RESEARCHER,
        xlsx_exports_per_day=30,
        api_calls_per_day=1000,
        max_watchlists=20,
        max_tickers_per_watchlist=100,
        unlimited=False,
    ),
    UserRole.INTERNAL_OPS: RoleQuotaPolicy(
        role=UserRole.INTERNAL_OPS,
        xlsx_exports_per_day=500,
        api_calls_per_day=10_000,
        max_watchlists=50,
        max_tickers_per_watchlist=200,
        unlimited=True,
    ),
}


def get_role_quota_policy(role: UserRole) -> RoleQuotaPolicy:
    """Resolve daily fair-use quota policy for ``role`` (with env overrides for INTERNAL_OPS)."""
    if role == UserRole.INTERNAL_OPS:
        unlimited_raw = os.getenv("FININTEL_OPS_QUOTA_UNLIMITED", "1").strip().lower()
        unlimited = unlimited_raw not in {"0", "false", "no", "off"}
        return RoleQuotaPolicy(
            role=UserRole.INTERNAL_OPS,
            xlsx_exports_per_day=_env_int("FININTEL_OPS_XLSX_DAILY_LIMIT", 500),
            api_calls_per_day=_env_int("FININTEL_OPS_API_DAILY_LIMIT", 10_000),
            max_watchlists=50,
            max_tickers_per_watchlist=200,
            unlimited=unlimited,
        )
    return DEFAULT_ROLE_POLICIES[role]


def current_quota_window(now: datetime | None = None) -> tuple[date, datetime]:
    """Return ``(local_quota_date, next_midnight_reset_at)`` in ``Asia/Ho_Chi_Minh``."""
    base = now if now is not None else datetime.now(UTC)
    if base.tzinfo is None:
        base = base.replace(tzinfo=UTC)
    local_now = base.astimezone(VIETNAM_TZ)
    quota_date = local_now.date()
    next_midnight = datetime.combine(
        quota_date + timedelta(days=1),
        time.min,
        tzinfo=VIETNAM_TZ,
    )
    return quota_date, next_midnight


def seconds_until_reset(reset_at: datetime, now: datetime | None = None) -> int:
    """Return positive integer seconds remaining until ``reset_at``."""
    base = now if now is not None else datetime.now(UTC)
    if base.tzinfo is None:
        base = base.replace(tzinfo=UTC)
    delta = int((reset_at - base).total_seconds())
    return max(1, delta)


__all__ = [
    "ALL_QUOTA_METERS",
    "DEFAULT_ROLE_POLICIES",
    "QuotaMeter",
    "RoleQuotaPolicy",
    "VIETNAM_TIMEZONE_NAME",
    "VIETNAM_TZ",
    "current_quota_window",
    "get_role_quota_policy",
    "seconds_until_reset",
]
