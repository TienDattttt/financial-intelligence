"""Authoritative PG two-phase USD budget control & per-user QuotaGuard (B-05).

Import isolation invariant (B-11):
- Strictly platform-only (zero ``langgraph``, ``langchain*``, ``psycopg_pool``, ``pymupdf``).
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from uuid import UUID

from finintel.agents._pg_quota_helpers import UserQuotaLimits
from finintel.agents._store import (
    ZERO_USD,
    BudgetLedgerRow,
    BudgetReservationRecord,
    BudgetReserveOutcome,
    ForensicAgentStoreProtocol,
    InvestigationRunRecord,
)
from finintel.agents.schemas import AgentErrorCode, ExecutionMode, TriggerType

USD_QUANTUM = Decimal("0.000001")
DEFAULT_DAILY_BUDGET_USD = Decimal("2.000000")
DEFAULT_MONTHLY_BUDGET_USD = Decimal("25.000000")
DEFAULT_ESTIMATED_RUN_HOLD_USD = Decimal("0.025000")
ALERT_EVENT_POOL_SHARE = Decimal("0.40")
ON_DEMAND_POOL_SHARE = Decimal("0.60")

DEFAULT_USER_DAILY_MAX_RUNS = 10
DEFAULT_USER_WINDOW_MAX_RUNS = 3
DEFAULT_USER_WINDOW_SECONDS = 600
DEFAULT_USER_MAX_ACTIVE_RUNS = 2
DEFAULT_USER_TICKER_COOLDOWN_SECONDS = 600

# Conservative USD pricing per 1M tokens (input, output) for cost accounting.
_MODEL_PRICING_PER_1M_TOKENS: dict[str, tuple[Decimal, Decimal]] = {
    "stub": (Decimal("0"), Decimal("0")),
    "deterministic-stub": (Decimal("0"), Decimal("0")),
    "gemini-3.1-flash-lite": (Decimal("0.25"), Decimal("1.50")),
    "gemini-2.5-flash-lite": (Decimal("0.10"), Decimal("0.40")),
    "gemini-2.5-flash": (Decimal("0.30"), Decimal("2.50")),
    "gpt-6.1-terra": (Decimal("1.00"), Decimal("5.00")),
    "gpt-4.1-mini": (Decimal("0.40"), Decimal("1.60")),
    "openai/gpt-oss-120b": (Decimal("0.15"), Decimal("0.60")),
    "openai/gpt-oss-20b": (Decimal("0.075"), Decimal("0.30")),
    "qwen/qwen3.8-27b": (Decimal("0.29"), Decimal("0.59")),
}
_FALLBACK_PRICING_PER_1M_TOKENS: tuple[Decimal, Decimal] = (
    Decimal("1.00"),
    Decimal("5.00"),
)


def _utc_now(now: datetime | None = None) -> datetime:
    if now is None:
        return datetime.now(UTC)
    return now if now.tzinfo is not None else now.replace(tzinfo=UTC)


def _quantize_usd(amount: Decimal) -> Decimal:
    return max(ZERO_USD, amount.quantize(USD_QUANTUM, rounding=ROUND_HALF_UP))


def _env_decimal(name: str, default: Decimal) -> Decimal:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        parsed = Decimal(raw)
    except Exception:
        return default
    return _quantize_usd(parsed) if parsed > ZERO_USD else default


def _env_positive_int(name: str, default: int) -> int:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        parsed = int(raw)
    except ValueError:
        return default
    return parsed if parsed >= 1 else default


@dataclass(frozen=True)
class AgentBudgetConfig:
    """Budget ceilings and per-user rate/cooldown caps for V4 forensic investigations."""

    daily_budget_usd: Decimal = DEFAULT_DAILY_BUDGET_USD
    monthly_budget_usd: Decimal = DEFAULT_MONTHLY_BUDGET_USD
    estimated_run_hold_usd: Decimal = DEFAULT_ESTIMATED_RUN_HOLD_USD
    alert_event_pool_share: Decimal = ALERT_EVENT_POOL_SHARE
    on_demand_pool_share: Decimal = ON_DEMAND_POOL_SHARE
    user_daily_max_runs: int = DEFAULT_USER_DAILY_MAX_RUNS
    user_window_max_runs: int = DEFAULT_USER_WINDOW_MAX_RUNS
    user_window_seconds: int = DEFAULT_USER_WINDOW_SECONDS
    user_max_active_runs: int = DEFAULT_USER_MAX_ACTIVE_RUNS
    user_ticker_cooldown_seconds: int = DEFAULT_USER_TICKER_COOLDOWN_SECONDS

    @classmethod
    def from_env(cls) -> AgentBudgetConfig:
        """Resolve budget and quota settings from environment variables."""
        return cls(
            daily_budget_usd=_env_decimal(
                "FININTEL_AGENT_DAILY_BUDGET_USD", DEFAULT_DAILY_BUDGET_USD
            ),
            monthly_budget_usd=_env_decimal(
                "FININTEL_AGENT_MONTHLY_BUDGET_USD", DEFAULT_MONTHLY_BUDGET_USD
            ),
            estimated_run_hold_usd=_env_decimal(
                "FININTEL_AGENT_HOLD_USD", DEFAULT_ESTIMATED_RUN_HOLD_USD
            ),
            user_daily_max_runs=_env_positive_int(
                "FININTEL_AGENT_USER_DAILY_LIMIT", DEFAULT_USER_DAILY_MAX_RUNS
            ),
            user_window_max_runs=_env_positive_int(
                "FININTEL_AGENT_USER_WINDOW_LIMIT", DEFAULT_USER_WINDOW_MAX_RUNS
            ),
            user_window_seconds=_env_positive_int(
                "FININTEL_AGENT_USER_WINDOW_SECONDS", DEFAULT_USER_WINDOW_SECONDS
            ),
            user_max_active_runs=_env_positive_int(
                "FININTEL_AGENT_USER_MAX_ACTIVE", DEFAULT_USER_MAX_ACTIVE_RUNS
            ),
            user_ticker_cooldown_seconds=_env_positive_int(
                "FININTEL_AGENT_TICKER_COOLDOWN_SECONDS",
                DEFAULT_USER_TICKER_COOLDOWN_SECONDS,
            ),
        )


@dataclass(frozen=True)
class BudgetCheckDecision:
    """Decision returned when reserving authoritative PG daily/monthly budget."""

    allowed: bool
    error_code: AgentErrorCode | None = None
    detail_vi: str = ""
    retry_after_seconds: int | None = None
    reservation: BudgetReservationRecord | None = None
    fallback_execution_mode: ExecutionMode = "LLM_CERTIFIED"


@dataclass(frozen=True)
class UserQuotaDecision:
    """Decision returned by per-user ``AgentQuotaGuard`` before queueing ON_DEMAND runs."""

    allowed: bool
    error_code: AgentErrorCode | None = None
    detail_vi: str = ""
    retry_after_seconds: int | None = None


def day_bucket_key(now: datetime, trigger_type: TriggerType) -> str:
    """Return canonical UTC day + pool bucket key for ``forensic_budget_ledger``."""
    utc_dt = _utc_now(now)
    return f"day:{utc_dt.date().isoformat()}:{trigger_type}"


def month_bucket_key(now: datetime) -> str:
    """Return canonical UTC month bucket key for ``forensic_budget_ledger``."""
    utc_dt = _utc_now(now)
    return f"month:{utc_dt.strftime('%Y-%m')}:ALL"


def day_pool_limit_usd(config: AgentBudgetConfig, trigger_type: TriggerType) -> Decimal:
    """Return daily pool ceiling (40% ALERT_EVENT / 60% ON_DEMAND)."""
    share = (
        config.alert_event_pool_share
        if trigger_type == "ALERT_EVENT"
        else config.on_demand_pool_share
    )
    return _quantize_usd(config.daily_budget_usd * share)


def seconds_until_next_utc_day(now: datetime) -> int:
    """Compute positive seconds remaining until 00:00 UTC next day."""
    utc_dt = _utc_now(now)
    next_day = datetime(utc_dt.year, utc_dt.month, utc_dt.day, tzinfo=UTC) + timedelta(
        days=1
    )
    return max(1, int((next_day - utc_dt).total_seconds()))


def seconds_until_next_utc_month(now: datetime) -> int:
    """Compute positive seconds remaining until 00:00 UTC first day of next month."""
    utc_dt = _utc_now(now)
    if utc_dt.month == 12:
        next_month = datetime(utc_dt.year + 1, 1, 1, tzinfo=UTC)
    else:
        next_month = datetime(utc_dt.year, utc_dt.month + 1, 1, tzinfo=UTC)
    return max(1, int((next_month - utc_dt).total_seconds()))


def estimate_llm_cost_usd(
    *, model_id: str | None, input_tokens: int, output_tokens: int
) -> Decimal:
    """Compute deterministic USD cost from model pricing and token counts."""
    if input_tokens <= 0 and output_tokens <= 0:
        return ZERO_USD
    normalized = (model_id or "").strip().lower()
    in_rate, out_rate = _FALLBACK_PRICING_PER_1M_TOKENS
    for key, rates in _MODEL_PRICING_PER_1M_TOKENS.items():
        if normalized == key or normalized.startswith(f"{key}-"):
            in_rate, out_rate = rates
            break
    million = Decimal("1000000")
    cost = (
        Decimal(max(0, input_tokens)) * in_rate
        + Decimal(max(0, output_tokens)) * out_rate
    ) / million
    return _quantize_usd(cost)


class AgentBudgetManager:
    """Two-phase USD budget controller backed by authoritative PostgreSQL ledger tables."""

    def __init__(
        self,
        store: ForensicAgentStoreProtocol,
        *,
        config: AgentBudgetConfig | None = None,
    ) -> None:
        self._store = store
        self._config = config or AgentBudgetConfig.from_env()

    @property
    def config(self) -> AgentBudgetConfig:
        return self._config

    def check_budget_available(
        self,
        *,
        trigger_type: TriggerType,
        estimated_usd: Decimal | None = None,
        now: datetime | None = None,
    ) -> BudgetCheckDecision:
        """Non-mutating pre-flight check before inserting a new run row."""
        ts = _utc_now(now)
        hold = _quantize_usd(
            estimated_usd
            if estimated_usd is not None
            else self._config.estimated_run_hold_usd
        )
        d_row = self._store.get_budget_ledger_row(day_bucket_key(ts, trigger_type))
        if d_row is not None and (
            d_row.spent_usd + d_row.reserved_usd + hold
            > day_pool_limit_usd(self._config, trigger_type)
        ):
            return self._exhausted_decision("DAILY", trigger_type, ts)
        m_row = self._store.get_budget_ledger_row(month_bucket_key(ts))
        if m_row is not None and (
            m_row.spent_usd + m_row.reserved_usd + hold
            > _quantize_usd(self._config.monthly_budget_usd)
        ):
            return self._exhausted_decision("MONTHLY", trigger_type, ts)
        return BudgetCheckDecision(allowed=True)

    @staticmethod
    def _exhausted_decision(
        scope: str, trigger_type: TriggerType, ts: datetime
    ) -> BudgetCheckDecision:
        fallback: ExecutionMode = (
            "DETERMINISTIC_ONLY" if trigger_type == "ALERT_EVENT" else "LLM_CERTIFIED"
        )
        if scope == "MONTHLY":
            return BudgetCheckDecision(
                allowed=False,
                error_code="MONTHLY_BUDGET_EXCEEDED",
                detail_vi=(
                    "Ngân sách phân tích điều tra định lượng tháng này đã đạt ngưỡng tối đa. "
                    "Vui lòng thử lại ở chu kỳ tiếp theo."
                ),
                retry_after_seconds=seconds_until_next_utc_month(ts),
                fallback_execution_mode=fallback,
            )
        return BudgetCheckDecision(
            allowed=False,
            error_code="DAILY_BUDGET_EXCEEDED",
            detail_vi=(
                "Ngân sách phân tích điều tra định lượng trong ngày đã đạt ngưỡng tối đa. "
                "Vui lòng thử lại sau khi hạn mức ngày được làm mới."
            ),
            retry_after_seconds=seconds_until_next_utc_day(ts),
            fallback_execution_mode=fallback,
        )

    def reserve_for_run(
        self,
        *,
        run_id: UUID,
        trigger_type: TriggerType,
        estimated_usd: Decimal | None = None,
        now: datetime | None = None,
    ) -> BudgetCheckDecision:
        """Atomically hold daily pool + monthly USD budget for ``run_id``."""
        ts = _utc_now(now)
        hold = _quantize_usd(
            estimated_usd
            if estimated_usd is not None
            else self._config.estimated_run_hold_usd
        )
        outcome = self._store.try_reserve_budget(
            run_id=run_id,
            day_bucket_key=day_bucket_key(ts, trigger_type),
            day_limit_usd=day_pool_limit_usd(self._config, trigger_type),
            month_bucket_key=month_bucket_key(ts),
            month_limit_usd=_quantize_usd(self._config.monthly_budget_usd),
            reserve_usd=hold,
            now=ts,
        )
        if outcome.reserved:
            return BudgetCheckDecision(
                allowed=True,
                reservation=outcome.reservation,
                fallback_execution_mode="LLM_CERTIFIED",
            )
        return self._exhausted_decision(
            outcome.exhausted_scope or "DAILY", trigger_type, ts
        )

    def reconcile_run(
        self,
        *,
        run_id: UUID,
        actual_usd: Decimal,
        now: datetime | None = None,
    ) -> BudgetReservationRecord | None:
        """Settle a held reservation to actual USD spend on completion."""
        return self._store.reconcile_budget_reservation(
            run_id=run_id, actual_usd=_quantize_usd(actual_usd), now=_utc_now(now)
        )

    def release_run(
        self, *, run_id: UUID, now: datetime | None = None
    ) -> BudgetReservationRecord | None:
        """Release an unused budget hold back to available pool on failure/cancel."""
        return self._store.release_budget_reservation(run_id=run_id, now=_utc_now(now))

    def create_on_demand_run_with_hold(
        self,
        *,
        ticker: str,
        snapshot_id: str,
        as_of_date: date,
        dedup_key: str,
        requested_by_user_id: UUID,
        trigger_event_id: UUID | None,
        include_pdf: bool,
        hitl_enabled: bool,
        estimated_usd: Decimal | None = None,
        enforce_user_quota: bool = False,
        now: datetime | None = None,
    ) -> tuple[InvestigationRunRecord | None, bool, BudgetCheckDecision]:
        """Atomically enforce quota + insert PENDING ON_DEMAND run + HELD budget hold (B-05)."""
        ts = _utc_now(now)
        hold = _quantize_usd(
            estimated_usd
            if estimated_usd is not None
            else self._config.estimated_run_hold_usd
        )
        quota_limits = (
            UserQuotaLimits(
                max_active_runs=self._config.user_max_active_runs,
                ticker_cooldown_seconds=self._config.user_ticker_cooldown_seconds,
                window_max_runs=self._config.user_window_max_runs,
                window_seconds=self._config.user_window_seconds,
                daily_max_runs=self._config.user_daily_max_runs,
            )
            if enforce_user_quota
            else None
        )
        run, created, outcome = self._store.create_on_demand_run_with_budget_hold(
            ticker=ticker,
            snapshot_id=snapshot_id,
            as_of_date=as_of_date,
            dedup_key=dedup_key,
            requested_by_user_id=requested_by_user_id,
            trigger_event_id=trigger_event_id,
            include_pdf=include_pdf,
            hitl_enabled=hitl_enabled,
            day_bucket_key=day_bucket_key(ts, "ON_DEMAND"),
            day_limit_usd=day_pool_limit_usd(self._config, "ON_DEMAND"),
            month_bucket_key=month_bucket_key(ts),
            month_limit_usd=_quantize_usd(self._config.monthly_budget_usd),
            reserve_usd=hold,
            quota_limits=quota_limits,
            now=ts,
        )
        if outcome.quota_error_code is not None:
            return (
                None,
                False,
                BudgetCheckDecision(
                    allowed=False,
                    error_code=outcome.quota_error_code,
                    detail_vi=outcome.quota_detail_vi,
                    retry_after_seconds=outcome.quota_retry_after_seconds,
                    fallback_execution_mode="LLM_CERTIFIED",
                ),
            )
        if outcome.reserved:
            return (
                run,
                created,
                BudgetCheckDecision(
                    allowed=True,
                    reservation=outcome.reservation,
                    fallback_execution_mode="LLM_CERTIFIED",
                ),
            )
        return (
            None,
            False,
            self._exhausted_decision(
                outcome.exhausted_scope or "DAILY", "ON_DEMAND", ts
            ),
        )


class AgentQuotaGuard:
    """Per-user concurrency, rolling window, daily cap & ticker cooldown guard."""

    def __init__(
        self,
        store: ForensicAgentStoreProtocol,
        *,
        config: AgentBudgetConfig | None = None,
    ) -> None:
        self._store = store
        self._config = config or AgentBudgetConfig.from_env()

    def check_user_can_enqueue(
        self,
        *,
        user_id: UUID,
        ticker: str,
        now: datetime | None = None,
    ) -> UserQuotaDecision:
        """Verify max active runs (2), 10m ticker cooldown, 3/10m burst, and 10/day cap."""
        ts = _utc_now(now)
        active = self._store.count_user_active_runs(user_id=user_id)
        if active >= self._config.user_max_active_runs:
            return UserQuotaDecision(
                allowed=False,
                error_code="USER_QUOTA_EXCEEDED",
                detail_vi=(
                    f"Bạn đang có {active} phiên điều tra chưa hoàn tất "
                    f"(tối đa {self._config.user_max_active_runs} phiên đồng thời). "
                    "Vui lòng chờ hoặc hủy phiên đang mở."
                ),
                retry_after_seconds=30,
            )

        last_ticker_at = self._store.get_latest_user_ticker_run_time(
            user_id=user_id, ticker=ticker
        )
        if last_ticker_at is not None:
            elapsed = (ts - last_ticker_at).total_seconds()
            if elapsed < self._config.user_ticker_cooldown_seconds:
                remaining = max(
                    1, int(self._config.user_ticker_cooldown_seconds - elapsed)
                )
                return UserQuotaDecision(
                    allowed=False,
                    error_code="TICKER_COOLDOWN",
                    detail_vi=(
                        f"Mã {ticker.strip().upper()} vừa được yêu cầu phân tích gần đây. "
                        f"Vui lòng thử lại sau {remaining} giây."
                    ),
                    retry_after_seconds=remaining,
                )

        window_since = ts - timedelta(seconds=self._config.user_window_seconds)
        window_count = self._store.count_user_runs_since(
            user_id=user_id, since=window_since
        )
        if window_count >= self._config.user_window_max_runs:
            earliest = self._store.get_earliest_user_run_since(
                user_id=user_id, since=window_since
            )
            if earliest is not None:
                remaining = max(
                    1,
                    int(
                        (
                            earliest
                            + timedelta(seconds=self._config.user_window_seconds)
                            - ts
                        ).total_seconds()
                    ),
                )
            else:
                remaining = self._config.user_window_seconds
            return UserQuotaDecision(
                allowed=False,
                error_code="USER_QUOTA_EXCEEDED",
                detail_vi=(
                    f"Bạn đã đạt giới hạn {self._config.user_window_max_runs} yêu cầu "
                    f"trong 10 phút. Vui lòng thử lại sau {remaining} giây."
                ),
                retry_after_seconds=remaining,
            )

        day_start = datetime(ts.year, ts.month, ts.day, tzinfo=UTC)
        day_count = self._store.count_user_runs_since(user_id=user_id, since=day_start)
        if day_count >= self._config.user_daily_max_runs:
            return UserQuotaDecision(
                allowed=False,
                error_code="USER_QUOTA_EXCEEDED",
                detail_vi=(
                    f"Bạn đã đạt hạn mức tối đa {self._config.user_daily_max_runs} "
                    "phiên điều tra theo yêu cầu trong ngày."
                ),
                retry_after_seconds=seconds_until_next_utc_day(ts),
            )

        return UserQuotaDecision(allowed=True)


__all__ = [
    "ALERT_EVENT_POOL_SHARE",
    "DEFAULT_DAILY_BUDGET_USD",
    "DEFAULT_ESTIMATED_RUN_HOLD_USD",
    "DEFAULT_MONTHLY_BUDGET_USD",
    "DEFAULT_USER_DAILY_MAX_RUNS",
    "DEFAULT_USER_MAX_ACTIVE_RUNS",
    "DEFAULT_USER_TICKER_COOLDOWN_SECONDS",
    "DEFAULT_USER_WINDOW_MAX_RUNS",
    "DEFAULT_USER_WINDOW_SECONDS",
    "ON_DEMAND_POOL_SHARE",
    "USD_QUANTUM",
    "AgentBudgetConfig",
    "AgentBudgetManager",
    "AgentQuotaGuard",
    "BudgetCheckDecision",
    "BudgetLedgerRow",
    "BudgetReservationRecord",
    "BudgetReserveOutcome",
    "UserQuotaDecision",
    "day_bucket_key",
    "day_pool_limit_usd",
    "estimate_llm_cost_usd",
    "month_bucket_key",
    "seconds_until_next_utc_day",
    "seconds_until_next_utc_month",
]
