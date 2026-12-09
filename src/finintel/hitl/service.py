"""HITL false-positive triage business logic & aggregation (V3-29).

Invariant (SR 11-7 MRM):
    HITL expert feedback is stored exclusively in ``finintel_app.hitl_flag_feedback``
    for quantitative rule calibration and NEVER mutates ML training labels or DuckLake.
"""

from __future__ import annotations

from collections import Counter, defaultdict
import re

from finintel.auth._store import AppStoreProtocol
from finintel.auth.dependencies import AuthenticatedUser, UserRole
from finintel.hitl._store import HitlFeedbackRecord, HitlStoreProtocol
from finintel.hitl.schemas import (
    HitlFeedbackItem,
    HitlFeedbackRequest,
    HitlSummaryCell,
    HitlSummaryResponse,
)
from finintel.workspace.audit import record_audit_event

MRM_GOVERNANCE_NOTE = (
    "Theo chuẩn quản trị rủi ro mô hình SR 11-7, phản hồi chuyên gia HITL chỉ dùng để "
    "theo dõi tỷ lệ báo động giả và hiệu chỉnh từ điển ngành; hệ thống tuyệt đối không "
    "tự động ghi đè nhãn huấn luyện ML hay bảng DuckLake."
)


_LISTED_TICKER_RE = re.compile(r"^[A-Z0-9]{2,5}$")
_HITL_ROLE_PRIORITY: dict[UserRole, int] = {
    UserRole.INTERNAL_OPS: 3,
    UserRole.RESEARCHER: 2,
    UserRole.USER: 1,
}


class HitlService:
    """Service layer managing expert flag triage and Ops aggregation."""

    def __init__(
        self,
        store: HitlStoreProtocol,
        *,
        audit_store: AppStoreProtocol | None = None,
    ) -> None:
        self._store = store
        self._audit_store = audit_store

    def submit_feedback(
        self,
        *,
        actor: AuthenticatedUser,
        payload: HitlFeedbackRequest,
        resolved_icb_level2: str | None = None,
        client_ip: str = "unknown",
    ) -> HitlFeedbackItem:
        clean_ticker = payload.ticker.strip().upper()
        if (
            clean_ticker == "PRIVATE"
            or clean_ticker.isdigit()
            or not _LISTED_TICKER_RE.fullmatch(clean_ticker)
        ):
            raise ValueError(
                "Phản hồi HITL chỉ áp dụng cho mã chứng khoán niêm yết hợp lệ, không áp dụng cho hồ sơ doanh nghiệp tư nhân."
            )
        clean_signal = payload.signal_code.strip().upper()
        clean_icb = (
            (resolved_icb_level2 or payload.icb_code_level2 or "UNCLASSIFIED")
            .strip()
            .upper()
        )
        rec = self._store.insert_feedback(
            user_id=actor.user_id,
            ticker=clean_ticker,
            icb_code_level2=clean_icb,
            period_end_date=payload.period_end_date,
            signal_code=clean_signal,
            verdict=payload.verdict,
            reason_category=payload.reason_category,
            note=payload.note.strip(),
            citation_page=payload.citation_page,
        )
        if self._audit_store is not None:
            record_audit_event(
                self._audit_store,
                actor_user_id=actor.user_id,
                actor_role=actor.role.value,
                action="HITL_FEEDBACK_SUBMITTED",
                resource_type="hitl_flag_feedback",
                resource_id=str(rec.feedback_id),
                client_ip=client_ip,
                metadata={
                    "ticker": rec.ticker,
                    "signal_code": rec.signal_code,
                    "verdict": rec.verdict,
                    "icb_code_level2": rec.icb_code_level2,
                },
            )
        return self._to_item(rec)

    def summarize(
        self,
        *,
        signal_code: str | None = None,
        icb_code_level2: str | None = None,
    ) -> HitlSummaryResponse:
        clean_sig = signal_code.strip().upper() if signal_code else None
        clean_icb = icb_code_level2.strip().upper() if icb_code_level2 else None
        # Deduplicate across submissions by prioritizing role authority
        # (INTERNAL_OPS > RESEARCHER > USER) then latest timestamp per event.
        raw_records = self._store.list_feedback(
            signal_code=clean_sig,
            icb_code_level2=clean_icb,
        )
        role_cache: dict[object, int] = {}

        def _record_priority(rec: HitlFeedbackRecord) -> tuple[int, object]:
            prio = 0
            if rec.user_id is not None and self._audit_store is not None:
                if rec.user_id not in role_cache:
                    u = self._audit_store.get_user_by_id(rec.user_id)
                    role_cache[rec.user_id] = (
                        _HITL_ROLE_PRIORITY.get(u.role, 0) if u is not None else 0
                    )
                prio = role_cache[rec.user_id]
            return (prio, rec.created_at)

        latest_by_event: dict[tuple[str, object, str], HitlFeedbackRecord] = {}
        for rec in sorted(raw_records, key=_record_priority, reverse=True):
            event_key = (
                rec.ticker.strip().upper(),
                rec.period_end_date,
                rec.signal_code.strip().upper(),
            )
            if event_key not in latest_by_event:
                latest_by_event[event_key] = rec
        records = [
            rec
            for rec in latest_by_event.values()
            if (clean_sig is None or rec.signal_code == clean_sig)
            and (clean_icb is None or rec.icb_code_level2 == clean_icb)
        ]
        grouped: dict[tuple[str, str], list[HitlFeedbackRecord]] = defaultdict(list)
        for rec in records:
            grouped[(rec.signal_code, rec.icb_code_level2)].append(rec)

        cells: list[HitlSummaryCell] = []
        total_benign = 0
        for (sig, icb), bucket in sorted(grouped.items()):
            total = len(bucket)
            confirmed = sum(1 for r in bucket if r.verdict == "CONFIRMED_RISK")
            benign = sum(1 for r in bucket if r.verdict == "BENIGN_DOMAIN_EXCEPTION")
            total_benign += benign
            reasons = Counter(r.reason_category for r in bucket)
            top_reasons = [str(name) for name, _ in reasons.most_common(3)]
            cells.append(
                HitlSummaryCell(
                    signal_code=sig,
                    icb_code_level2=icb,
                    total_count=total,
                    confirmed_risk_count=confirmed,
                    benign_exception_count=benign,
                    false_positive_rate=round(benign / total, 4) if total > 0 else 0.0,
                    top_reason_categories=top_reasons,
                )
            )

        total_all = len(records)
        overall_fp = round(total_benign / total_all, 4) if total_all > 0 else None
        return HitlSummaryResponse(
            total_feedback=total_all,
            overall_false_positive_rate=overall_fp,
            items=cells,
            mrm_governance_note=MRM_GOVERNANCE_NOTE,
        )

    @staticmethod
    def _to_item(rec: HitlFeedbackRecord) -> HitlFeedbackItem:
        return HitlFeedbackItem(
            feedback_id=rec.feedback_id,
            user_id=rec.user_id,
            ticker=rec.ticker,
            icb_code_level2=rec.icb_code_level2,
            period_end_date=rec.period_end_date,
            signal_code=rec.signal_code,
            verdict=rec.verdict,
            reason_category=rec.reason_category,
            note=rec.note,
            citation_page=rec.citation_page,
            created_at=rec.created_at,
            ml_training_labels_untouched=True,
        )
