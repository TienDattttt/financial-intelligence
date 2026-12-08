"""Atomic per-user QuotaGuard helpers for PG & InMemory V4 forensic stores.

Import isolation invariant (B-11):
- Strictly platform-only (zero ``langgraph``, ``langchain*``, ``psycopg_pool``, ``pymupdf``).
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

from finintel.agents._store_models import ZERO_USD, UserQuotaLimits, utc_now
from finintel.agents.schemas import NON_TERMINAL_RUN_STATUSES, AgentErrorCode


@dataclass(frozen=True, slots=True)
class QuotaRejectInfo:
    """Structured rejection detail when an atomic per-user quota check fails."""

    error_code: AgentErrorCode
    detail_vi: str
    retry_after_seconds: int


def _seconds_until_next_utc_day(ts: datetime) -> int:
    utc_dt = ts if ts.tzinfo is not None else ts.replace(tzinfo=UTC)
    next_day = datetime(utc_dt.year, utc_dt.month, utc_dt.day, tzinfo=UTC) + timedelta(
        days=1
    )
    return max(1, int((next_day - utc_dt).total_seconds()))


def _evaluate_quota_counts(
    *,
    ticker: str,
    active_count: int,
    last_ticker_at: datetime | None,
    window_count: int,
    earliest_in_window: datetime | None,
    day_count: int,
    limits: UserQuotaLimits,
    ts: datetime,
) -> QuotaRejectInfo | None:
    if active_count >= limits.max_active_runs:
        return QuotaRejectInfo(
            error_code="USER_QUOTA_EXCEEDED",
            detail_vi=(
                f"Bạn đang có {active_count} phiên điều tra chưa hoàn tất "
                f"(tối đa {limits.max_active_runs} phiên đồng thời). "
                "Vui lòng chờ hoặc hủy phiên đang mở."
            ),
            retry_after_seconds=30,
        )
    if last_ticker_at is not None:
        elapsed = (ts - last_ticker_at).total_seconds()
        if elapsed < limits.ticker_cooldown_seconds:
            remaining = max(1, int(limits.ticker_cooldown_seconds - elapsed))
            return QuotaRejectInfo(
                error_code="TICKER_COOLDOWN",
                detail_vi=(
                    f"Mã {ticker.strip().upper()} vừa được yêu cầu phân tích gần đây. "
                    f"Vui lòng thử lại sau {remaining} giây."
                ),
                retry_after_seconds=remaining,
            )
    if window_count >= limits.window_max_runs:
        if earliest_in_window is not None:
            remaining = max(
                1,
                int(
                    (
                        earliest_in_window
                        + timedelta(seconds=limits.window_seconds)
                        - ts
                    ).total_seconds()
                ),
            )
        else:
            remaining = limits.window_seconds
        return QuotaRejectInfo(
            error_code="USER_QUOTA_EXCEEDED",
            detail_vi=(
                f"Bạn đã đạt giới hạn {limits.window_max_runs} yêu cầu "
                f"trong 10 phút. Vui lòng thử lại sau {remaining} giây."
            ),
            retry_after_seconds=remaining,
        )
    if day_count >= limits.daily_max_runs:
        return QuotaRejectInfo(
            error_code="USER_QUOTA_EXCEEDED",
            detail_vi=(
                f"Bạn đã đạt hạn mức tối đa {limits.daily_max_runs} "
                "phiên điều tra theo yêu cầu trong ngày."
            ),
            retry_after_seconds=_seconds_until_next_utc_day(ts),
        )
    return None


def check_user_quota_in_pg_cursor(
    cur: Any,
    *,
    user_id: UUID,
    ticker: str,
    limits: UserQuotaLimits,
    ts: datetime,
) -> QuotaRejectInfo | None:
    """Serialize per-user enqueue via PG advisory xact lock and check all 4 caps."""
    clean_ticker = ticker.strip().upper()
    cur.execute(
        "SELECT pg_advisory_xact_lock(hashtextextended('forensic_quota:' || %(uid)s::text, 0))",
        {"uid": str(user_id)},
    )
    window_since = ts - timedelta(seconds=limits.window_seconds)
    day_start = datetime(ts.year, ts.month, ts.day, tzinfo=UTC)
    cur.execute(
        """
        SELECT
            COUNT(*) FILTER (
                WHERE status IN ('PENDING', 'RUNNING', 'AWAITING_HUMAN', 'RESUME_PENDING')
            ) AS active_count,
            MAX(created_at) FILTER (
                WHERE ticker = %(ticker)s AND status NOT IN ('FAILED', 'CANCELLED')
            ) AS last_ticker_at,
            COUNT(*) FILTER (WHERE created_at >= %(win)s) AS window_count,
            MIN(created_at) FILTER (WHERE created_at >= %(win)s) AS earliest_win,
            COUNT(*) FILTER (WHERE created_at >= %(day)s) AS day_count
        FROM forensic_investigation_runs
        WHERE trigger_type = 'ON_DEMAND'
          AND requested_by_user_id = %(uid)s
        """,
        {"uid": user_id, "ticker": clean_ticker, "win": window_since, "day": day_start},
    )
    row = cur.fetchone()
    if row is None:
        return None
    return _evaluate_quota_counts(
        ticker=clean_ticker,
        active_count=int(row[0] or 0),
        last_ticker_at=row[1],
        window_count=int(row[2] or 0),
        earliest_in_window=row[3],
        day_count=int(row[4] or 0),
        limits=limits,
        ts=ts,
    )


def check_user_quota_in_memory(
    runs: Iterable[Any],
    *,
    user_id: UUID,
    ticker: str,
    limits: UserQuotaLimits,
    ts: datetime,
) -> QuotaRejectInfo | None:
    """Evaluate the exact same 4 per-user quota caps inside ``InMemoryForensicAgentStore``."""
    clean_ticker = ticker.strip().upper()
    user_runs = [
        r
        for r in runs
        if r.trigger_type == "ON_DEMAND" and r.requested_by_user_id == user_id
    ]
    active_count = sum(1 for r in user_runs if r.status in NON_TERMINAL_RUN_STATUSES)
    ticker_times = [
        r.created_at
        for r in user_runs
        if r.ticker == clean_ticker and r.status not in ("FAILED", "CANCELLED")
    ]
    window_since = ts - timedelta(seconds=limits.window_seconds)
    win_times = [r.created_at for r in user_runs if r.created_at >= window_since]
    day_start = datetime(ts.year, ts.month, ts.day, tzinfo=UTC)
    day_count = sum(1 for r in user_runs if r.created_at >= day_start)
    return _evaluate_quota_counts(
        ticker=clean_ticker,
        active_count=active_count,
        last_ticker_at=max(ticker_times) if ticker_times else None,
        window_count=len(win_times),
        earliest_in_window=min(win_times) if win_times else None,
        day_count=day_count,
        limits=limits,
        ts=ts,
    )


class PostgresForensicAgentLifecycleMixin:
    """Mixin implementing retry requeue, lease reaper, HITL expiry, and checkpoint GC."""

    def _connect(self) -> Any:
        raise NotImplementedError

    def requeue_for_retry(
        self,
        *,
        run_id: UUID,
        lease_owner: str,
        retry_backoff_seconds: int = 15,
        incurred_cost_usd: Decimal = ZERO_USD,
        now: datetime | None = None,
    ) -> bool:
        ts = utc_now(now)
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                """
                UPDATE forensic_investigation_runs
                SET status = CASE WHEN resume_payload_json IS NOT NULL THEN 'RESUME_PENDING' ELSE 'PENDING' END,
                    lease_owner = NULL, lease_expires_at = NULL,
                    next_retry_at = %(retry_at)s,
                    estimated_cost_usd = GREATEST(estimated_cost_usd, %(cost)s),
                    updated_at = %(ts)s
                WHERE run_id = %(rid)s AND lease_owner = %(owner)s AND status = 'RUNNING'
                """,
                {
                    "rid": run_id,
                    "owner": lease_owner,
                    "retry_at": ts + timedelta(seconds=retry_backoff_seconds),
                    "cost": max(ZERO_USD, incurred_cost_usd),
                    "ts": ts,
                },
            )
            ok = int(cur.rowcount or 0) > 0
            conn.commit()
        return ok

    def reap_expired_leases(
        self, *, now: datetime | None = None, retry_backoff_seconds: int = 30
    ) -> tuple[list[UUID], list[UUID]]:
        ts = utc_now(now)
        retry_at = ts + timedelta(seconds=retry_backoff_seconds)
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE forensic_investigation_runs
                    SET status = CASE
                            WHEN resume_payload_json IS NOT NULL THEN 'RESUME_PENDING'
                            ELSE 'PENDING'
                        END,
                        lease_owner = NULL,
                        lease_expires_at = NULL,
                        next_retry_at = %(retry_at)s,
                        updated_at = %(ts)s
                    WHERE status = 'RUNNING'
                      AND lease_expires_at IS NOT NULL
                      AND lease_expires_at < %(ts)s
                      AND attempt_count < max_attempts
                    RETURNING run_id
                    """,
                    {"ts": ts, "retry_at": retry_at},
                )
                requeued = [UUID(str(r[0])) for r in cur.fetchall()]
                cur.execute(
                    """
                    UPDATE forensic_investigation_runs
                    SET status = 'FAILED',
                        lease_owner = NULL,
                        lease_expires_at = NULL,
                        error_code = 'LEASE_EXHAUSTED',
                        updated_at = %(ts)s,
                        completed_at = %(ts)s
                    WHERE status = 'RUNNING'
                      AND lease_expires_at IS NOT NULL
                      AND lease_expires_at < %(ts)s
                      AND attempt_count >= max_attempts
                    RETURNING run_id, estimated_cost_usd
                    """,
                    {"ts": ts},
                )
                exhausted_rows = [
                    (UUID(str(r[0])), Decimal(str(r[1]))) for r in cur.fetchall()
                ]
                exhausted = [rid for rid, _ in exhausted_rows]
                from finintel.agents._pg_store_extras import (
                    settle_or_release_budget_in_cursor,
                )

                for rid, incurred_usd in exhausted_rows:
                    settle_or_release_budget_in_cursor(
                        cur, run_id=rid, incurred_usd=incurred_usd, ts=ts
                    )
            conn.commit()
        return requeued, exhausted

    def expire_awaiting_human_runs(self, *, now: datetime | None = None) -> list[UUID]:
        ts = utc_now(now)
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE forensic_investigation_runs
                    SET status = 'ABSTAINED',
                        error_code = 'HITL_TIMEOUT',
                        updated_at = %(ts)s,
                        completed_at = %(ts)s
                    WHERE status = 'AWAITING_HUMAN'
                      AND awaiting_human_expires_at IS NOT NULL
                      AND awaiting_human_expires_at < %(ts)s
                    RETURNING run_id, estimated_cost_usd
                    """,
                    {"ts": ts},
                )
                expired_rows = [
                    (UUID(str(r[0])), Decimal(str(r[1]))) for r in cur.fetchall()
                ]
                expired = [rid for rid, _ in expired_rows]
                from finintel.agents._pg_store_extras import (
                    settle_or_release_budget_in_cursor,
                )

                for rid, incurred_usd in expired_rows:
                    settle_or_release_budget_in_cursor(
                        cur, run_id=rid, incurred_usd=incurred_usd, ts=ts
                    )
            conn.commit()
        return expired

    def list_terminal_threads_for_gc(
        self, *, older_than: datetime, limit: int = 50
    ) -> list[str]:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute("SELECT to_regclass('langgraph_checkpoints.checkpoints')")
            reg = cur.fetchone()
            if reg is None or reg[0] is None:
                return []
            cur.execute(
                """
                SELECT r.thread_id
                FROM forensic_investigation_runs r
                WHERE r.status IN ('COMPLETED', 'ABSTAINED', 'FAILED', 'CANCELLED')
                  AND r.completed_at IS NOT NULL
                  AND r.completed_at < %(older)s
                  AND r.lease_expires_at IS NULL
                  AND EXISTS (
                      SELECT 1 FROM langgraph_checkpoints.checkpoints c
                      WHERE c.thread_id = r.thread_id
                  )
                ORDER BY r.completed_at ASC
                LIMIT %(lim)s
                """,
                {"older": older_than, "lim": limit},
            )
            return [str(r[0]) for r in cur.fetchall()]


__all__ = [
    "PostgresForensicAgentLifecycleMixin",
    "QuotaRejectInfo",
    "UserQuotaLimits",
    "check_user_quota_in_memory",
    "check_user_quota_in_pg_cursor",
]
