"""Budget ledger and PDPL erasure mixin for ``InMemoryForensicAgentStore``.

Import isolation invariant (B-11):
- Strictly platform-only (zero ``langgraph``, ``langchain*``, ``psycopg_pool``, ``pymupdf``).
"""

from __future__ import annotations

import threading
from dataclasses import replace
from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID, uuid4

from finintel.agents._store_models import (
    ZERO_USD,
    BudgetLedgerRow,
    BudgetReservationRecord,
    BudgetReserveOutcome,
    InvestigationRunRecord,
    OpsEscalationRecord,
    utc_now,
)
from finintel.agents.schemas import NON_TERMINAL_RUN_STATUSES, RunStatus


class InMemoryBudgetAndPdplMixin:
    """Mixin implementing InMemory two-phase USD budget ledger and PDPL erasure."""

    _lock: threading.RLock
    _runs: dict[UUID, InvestigationRunRecord]
    _escalations: dict[UUID, OpsEscalationRecord]
    _budget_ledger: dict[str, BudgetLedgerRow]
    _budget_reservations: dict[UUID, BudgetReservationRecord]
    _erased_thread_ids: list[str]

    def try_reserve_budget(
        self,
        *,
        run_id: UUID,
        day_bucket_key: str,
        day_limit_usd: Decimal,
        month_bucket_key: str,
        month_limit_usd: Decimal,
        reserve_usd: Decimal,
        now: datetime | None = None,
    ) -> BudgetReserveOutcome:
        ts = utc_now(now)
        with self._lock:
            existing = self._budget_reservations.get(run_id)
            if existing is not None and existing.status in ("HELD", "SETTLED"):
                return BudgetReserveOutcome(reserved=True, reservation=existing)
            day_row = self._budget_ledger.get(day_bucket_key) or BudgetLedgerRow(
                day_bucket_key, day_limit_usd, ZERO_USD, ZERO_USD, ts
            )
            month_row = self._budget_ledger.get(month_bucket_key) or BudgetLedgerRow(
                month_bucket_key, month_limit_usd, ZERO_USD, ZERO_USD, ts
            )
            if day_row.spent_usd + day_row.reserved_usd + reserve_usd > day_limit_usd:
                return BudgetReserveOutcome(reserved=False, exhausted_scope="DAILY")
            if (
                month_row.spent_usd + month_row.reserved_usd + reserve_usd
                > month_limit_usd
            ):
                return BudgetReserveOutcome(reserved=False, exhausted_scope="MONTHLY")
            self._budget_ledger[day_bucket_key] = replace(
                day_row,
                limit_usd=day_limit_usd,
                reserved_usd=day_row.reserved_usd + reserve_usd,
                updated_at=ts,
            )
            self._budget_ledger[month_bucket_key] = replace(
                month_row,
                limit_usd=month_limit_usd,
                reserved_usd=month_row.reserved_usd + reserve_usd,
                updated_at=ts,
            )
            res = BudgetReservationRecord(
                uuid4(),
                run_id,
                day_bucket_key,
                month_bucket_key,
                reserve_usd,
                None,
                "HELD",
                ts,
                None,
            )
            self._budget_reservations[run_id] = res
            return BudgetReserveOutcome(reserved=True, reservation=res)

    def _settle_budget(
        self,
        *,
        run_id: UUID,
        status: Literal["SETTLED", "RELEASED"],
        actual_usd: Decimal,
        now: datetime | None = None,
    ) -> BudgetReservationRecord | None:
        ts = utc_now(now)
        safe_actual = max(ZERO_USD, actual_usd)
        with self._lock:
            res = self._budget_reservations.get(run_id)
            if res is None or res.status != "HELD":
                return res
            for bkey in (res.day_bucket_key, res.month_bucket_key):
                row = self._budget_ledger.get(bkey)
                if row is not None:
                    self._budget_ledger[bkey] = replace(
                        row,
                        reserved_usd=max(ZERO_USD, row.reserved_usd - res.reserved_usd),
                        spent_usd=row.spent_usd + safe_actual,
                        updated_at=ts,
                    )
            done = replace(res, status=status, actual_usd=safe_actual, settled_at=ts)
            self._budget_reservations[run_id] = done
            return done

    def reconcile_budget_reservation(
        self, *, run_id: UUID, actual_usd: Decimal, now: datetime | None = None
    ) -> BudgetReservationRecord | None:
        return self._settle_budget(
            run_id=run_id, status="SETTLED", actual_usd=actual_usd, now=now
        )

    def release_budget_reservation(
        self, *, run_id: UUID, now: datetime | None = None
    ) -> BudgetReservationRecord | None:
        return self._settle_budget(
            run_id=run_id, status="RELEASED", actual_usd=ZERO_USD, now=now
        )

    def _settle_or_release_for_cost(
        self, *, run_id: UUID, incurred_usd: Decimal, now: datetime
    ) -> BudgetReservationRecord | None:
        if incurred_usd > ZERO_USD:
            return self._settle_budget(
                run_id=run_id, status="SETTLED", actual_usd=incurred_usd, now=now
            )
        return self._settle_budget(
            run_id=run_id, status="RELEASED", actual_usd=ZERO_USD, now=now
        )

    def get_budget_reservation(self, run_id: UUID) -> BudgetReservationRecord | None:
        with self._lock:
            return self._budget_reservations.get(run_id)

    def get_budget_ledger_row(self, bucket_key: str) -> BudgetLedgerRow | None:
        with self._lock:
            return self._budget_ledger.get(bucket_key)

    def erase_for_user(
        self, user_id: UUID, *, erased_at: datetime | None = None
    ) -> list[str]:
        ts = utc_now(erased_at)
        erased_threads: list[str] = []
        uid_str = str(user_id)
        with self._lock:
            for rid, run in list(self._runs.items()):
                if run.requested_by_user_id == user_id:
                    if run.trigger_type == "ON_DEMAND":
                        erased_threads.append(run.thread_id)
                        nxt: RunStatus = (
                            "CANCELLED"
                            if run.status in NON_TERMINAL_RUN_STATUSES
                            else run.status
                        )
                        dossier = (
                            dict(run.dossier_json)
                            if isinstance(run.dossier_json, dict)
                            else None
                        )
                        if (
                            dossier is not None
                            and isinstance(dossier.get("human_stress_result"), dict)
                            and "scenario_name" in dossier["human_stress_result"]
                        ):
                            hs = dict(dossier["human_stress_result"])
                            hs["scenario_name"] = "[ERASED]"
                            dossier["human_stress_result"] = hs
                        self._runs[rid] = replace(
                            run,
                            requested_by_user_id=None,
                            status=nxt,
                            lease_owner=None,
                            lease_expires_at=None,
                            interrupt_payload_json=None,
                            resume_payload_json=None,
                            resume_idempotency_key=None,
                            dossier_json=dossier,
                            dedup_key=f"erased:{rid}",
                            updated_at=ts,
                            completed_at=(
                                run.completed_at or ts
                                if nxt == "CANCELLED"
                                else run.completed_at
                            ),
                        )
                        self._settle_or_release_for_cost(
                            run_id=rid, incurred_usd=run.estimated_cost_usd, now=ts
                        )
                    else:
                        self._runs[rid] = replace(
                            run, requested_by_user_id=None, updated_at=ts
                        )
                elif (
                    isinstance(run.resume_payload_json, dict)
                    and str(run.resume_payload_json.get("resumed_by_user_id") or "")
                    == uid_str
                ):
                    dossier = (
                        dict(run.dossier_json)
                        if isinstance(run.dossier_json, dict)
                        else None
                    )
                    if (
                        dossier is not None
                        and isinstance(dossier.get("human_stress_result"), dict)
                        and "scenario_name" in dossier["human_stress_result"]
                    ):
                        hs = dict(dossier["human_stress_result"])
                        hs["scenario_name"] = "[ERASED]"
                        dossier["human_stress_result"] = hs
                    if run.thread_id not in erased_threads:
                        erased_threads.append(run.thread_id)
                    self._runs[rid] = replace(
                        run,
                        resume_payload_json=None,
                        resume_idempotency_key=None,
                        dossier_json=dossier,
                        updated_at=ts,
                    )
            for eid, esc in list(self._escalations.items()):
                if (
                    esc.approved_by_user_id == user_id
                    or esc.resolved_by_user_id == user_id
                ):
                    self._escalations[eid] = replace(
                        esc,
                        approved_by_user_id=(
                            None
                            if esc.approved_by_user_id == user_id
                            else esc.approved_by_user_id
                        ),
                        resolved_by_user_id=(
                            None
                            if esc.resolved_by_user_id == user_id
                            else esc.resolved_by_user_id
                        ),
                        updated_at=ts,
                    )
            self._erased_thread_ids.extend(erased_threads)
        return erased_threads


__all__ = ["InMemoryBudgetAndPdplMixin"]
