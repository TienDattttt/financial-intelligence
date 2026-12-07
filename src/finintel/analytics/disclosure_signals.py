"""Point-in-time (PIT) leading governance, audit opinion & exchange warning signals (Task T5.2).

Verified Sources:
    - Decree 155/2020/ND-CP (Art. 120), Circular 96/2020/TT-BTC, VNX Decision 22/QD-HDTV.
    - ``src/finintel/ingestion/regulatory_events_collector.py`` (Port 1 Mode B classifier &
      ``extract_audit_opinion_records``).
    - ``improve_ML_docs/plans/PLAN_05_NEW_SIGNAL_AND_COVERAGE_V2.md`` (Task T5.2 & Review Focus #1).

Strict Anti-Leakage Invariant:
    ZERO Mode B distress event types (``CONTROL``, ``TRADING_RESTRICTION``, ``SUSPENSION``,
    ``FORCED_DELISTING``, ``ADVERSE_OR_DISCLAIMER_AUDIT``) and ZERO ``DISCLAIMER`` / ``ADVERSE``
    audit opinions may ever enter any of the 5 leading features. All 5 features are strictly
    PIT-causal (``event_date <= _period_available_at`` and ``event_date <= as_of`` when provided).
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING, Any

import polars as pl

if TYPE_CHECKING:
    import numpy as np
    from numpy.typing import NDArray

from finintel.exceptions import ContractViolationError
from finintel.ingestion.regulatory_events_collector import (
    _AUDIT_ADVERSE_RE,
    _AUDIT_DISCLAIMER_RE,
    _SUBJECT_OPT,
    RawHeadlineCandidate,
    _normalize_text,
    classify_regulatory_headline,
    compute_payload_sha256,
    extract_audit_opinion_records,
    parse_cafef_events_candidates,
    parse_vietcap_news_candidates,
)

DISCLOSURE_SIGNAL_FEATURES: tuple[str, ...] = (
    "prior_warning_active_at_t",
    "audit_qualified_or_gc_count_8q",
    "filing_extension_notice_count_4q",
    "auditor_change_count_8q",
    "key_exec_turnover_count_4q",
)

LEADING_SIGNAL_TYPES: frozenset[str] = frozenset(
    {
        "EXCHANGE_WARNING_ENTRY",
        "EXCHANGE_WARNING_RESOLUTION",
        "AUDIT_EXCEPT_FOR_OR_GC",
        "FILING_EXTENSION_OR_REMINDER",
        "AUDITOR_CHANGE",
        "KEY_EXEC_TURNOVER",
    }
)

LEADING_DISCLOSURE_EVENTS_SCHEMA = pl.Schema(
    {
        "issuer_id": pl.String,
        "ticker": pl.String,
        "event_date": pl.Date,
        "signal_type": pl.String,
        "source_provider": pl.String,
        "source_url": pl.String,
        "raw_headline": pl.String,
        "payload_sha256": pl.String,
    }
)

WINDOW_4Q_DAYS: int = 365
WINDOW_8Q_DAYS: int = 730

_ALLOWED_AUDIT_OPINION_CATEGORIES: frozenset[str] = frozenset(
    {"EXCEPT_FOR", "GOING_CONCERN"}
)
_ROLLING_COUNT_SPECS: tuple[tuple[str, str, int], ...] = (
    ("AUDIT_EXCEPT_FOR_OR_GC", "audit_qualified_or_gc_count_8q", WINDOW_8Q_DAYS),
    (
        "FILING_EXTENSION_OR_REMINDER",
        "filing_extension_notice_count_4q",
        WINDOW_4Q_DAYS,
    ),
    ("AUDITOR_CHANGE", "auditor_change_count_8q", WINDOW_8Q_DAYS),
    ("KEY_EXEC_TURNOVER", "key_exec_turnover_count_4q", WINDOW_4Q_DAYS),
)
_VIETCAP_SOURCE_URL = (
    "https://iq.vietcap.com.vn/api/iq-insight-service/v1/news?ticker={ticker}"
)
_CAFEF_SOURCE_URL = (
    "https://cafef.vn/du-lieu/Ajax/Events_RelatedNews_New.aspx?symbol={ticker}"
)

# Press paraphrases for Mode B TRADING_RESTRICTION session limits (afternoon-only,
# half-session, Friday-only UPCoM sessions) — forbidden across ALL leading signals.
_SESSION_LIMIT_TR_RE = re.compile(
    r"chỉ\s+(?:được\s+)?giao\s+dịch\s+"
    r"(?:(?:vào\s+)?(?:phiên\s+|ngày\s+)?(?:chiều|thứ\s+(?:6|sáu))|nửa\s+phiên)",
    flags=re.IGNORECASE,
)

# Mode B distress keywords forbidden in warning, filing-extension & audit features so they
# never duplicate ``already_distressed_at_t`` or leak Mode B label events.
_MODE_B_TERMS_RE = re.compile(
    r"kiểm\s+soát"
    r"|hạn\s+chế\s+(?:giao\s+dịch|\bgd\b)"
    r"|đình\s+chỉ"
    r"|tạm\s+(?:ngừng|dừng)\s+giao\s+dịch"
    r"|(?:hủy|huỷ)(?:\s+bỏ)?\s+niêm\s+yết"
    r"|chỉ\s+(?:được\s+)?giao\s+dịch\s+"
    r"(?:(?:vào\s+)?(?:phiên\s+|ngày\s+)?(?:chiều|thứ\s+(?:6|sáu))|nửa\s+phiên)",
    flags=re.IGNORECASE,
)

# Audit remediation / repeat progress reports excluded from AUDIT_EXCEPT_FOR_OR_GC.
_AUDIT_REMEDIATION_EXCLUDE_RE = re.compile(
    r"ph(?:ươ|uơ)ng\s+án\s+khắc\s+phục"
    r"|tình\s+hình\s+(?:thực\s+hiện\s+)?khắc\s+phục"
    r"|việc\s+khắc\s+phục"
    r"|biện\s+pháp\s+khắc\s+phục"
    r"|giải\s+pháp\s+(?:đưa\s+[^,.;:()]{1,30}\s+)?thoát\s+khỏi",
    flags=re.IGNORECASE,
)

# Generic non-equity / press-question noise excluded across all leading signals.
_GENERIC_NOISE_RE = re.compile(
    r"trái\s+phiếu|chứng\s+quyền|\?\s*$|vì\s+sao|nói\s+gì|ra\s+sao|sau\s+quyết\s+định",
    flags=re.IGNORECASE,
)

# 1. Exchange Warning Resolution (checked BEFORE warning entry; resolution never emits entry).
# Negations ("chưa thoát", "không"), proposals ("đề xuất"), and maintenance notices
# ("duy trì/giữ nguyên diện cảnh báo") are excluded so maintenance notices cleanly fall through
# to EXCHANGE_WARNING_ENTRY and never invert prior_warning_active_at_t.
_WARNING_RESOLUTION_EXCLUDE_RE = re.compile(
    r"\b(?:chưa|không)\b|đề\s+nghị|đề\s+xuất|kiến\s+nghị|\bxin\b|nguy\s+cơ|có\s+khả\s+năng"
    r"|giải\s+trình|phúc\s+đáp|lưu\s+ý|phấn\s+đấu|kỳ\s+vọng|mục\s+tiêu"
    r"|(?:kế\s+hoạch|lộ\s+trình|ph(?:ươ|uơ)ng\s+án|biện\s+pháp|báo\s+cáo|tình\s+hình|tiến\s+độ|cam\s+kết|giải\s+pháp)\s+(?:[^,.;:()]{0,20}\s+)?khắc\s+phục"
    r"|nhiều\s+mã|hàng\s+loạt"
    r"|(?:tiếp\s+tục\s+)?(?:duy\s+trì|giữ\s+nguyên)\s*(?:(?:diện|điện)\s+)?(?:bị\s+)?cảnh\s+báo",
    flags=re.IGNORECASE,
)
_WARNING_RESOLUTION_RE = re.compile(
    r"(?:đưa\s+" + _SUBJECT_OPT + r"ra\s+khỏi|thoát\s+(?:khỏi\s+)?|(?:gỡ|dỡ)(?:\s+bỏ)?)"
    r"\s*(?:(?:diện|điện)\s+)?(?:bị\s+)?cảnh\s+báo"
    r"|ra\s+khỏi\s*(?:diện|điện)\s+(?:bị\s+)?cảnh\s+báo"
    r"|chấm\s+dứt\s+(?:(?:diện|điện|tình\s+trạng)\s+)?(?:bị\s+)?cảnh\s+báo"
    r"|hết\s+(?:(?:diện|điện|tình\s+trạng)\s+)?(?:bị\s+)?cảnh\s+báo",
    flags=re.IGNORECASE,
)

# 2. Exchange Warning Entry / Continuation (strictly excludes Mode B terms & remediation commentary).
_WARNING_ENTRY_EXCLUDE_RE = re.compile(
    r"giải\s+trình|khắc\s+phục|nguy\s+cơ|có\s+khả\s+năng|khả\s+năng\s+(?:bị\s+)?cảnh\s+báo"
    r"|phúc\s+đáp|lưu\s+ý|đề\s+nghị|đề\s+xuất|kiến\s+nghị|\bxin\b|nhiều\s+mã|hàng\s+loạt"
    r"|giải\s+pháp\s+(?:đưa\s+[^,.;:()]{1,30}\s+)?thoát\s+khỏi"
    r"|\b(?:không|chưa)\s+(?:còn\s+)?(?:(?:đưa|bị|thuộc|nằm\s+trong)\s+)?(?:vào\s+)?(?:diện|điện)\s+(?:bị\s+)?cảnh\s+báo"
    r"|\bkhông\s+(?:còn\s+)?bị\s+cảnh\s+báo"
    r"|lừa\s+đảo|mạo\s+danh|giả\s+mạo|cháy|thời\s+tiết|dịch\s+bệnh|an\s+toàn",
    flags=re.IGNORECASE,
)
_WARNING_ENTRY_RE = re.compile(
    r"(?:đưa|chuyển)\s+"
    + _SUBJECT_OPT
    + r"(?:vào|sang)\s*(?:diện|điện)\s+(?:bị\s+)?cảnh\s+báo"
    r"|(?:thuộc|nằm\s+trong|rơi\s+vào)\s+(?:diện|điện)\s+(?:bị\s+)?cảnh\s+báo"
    r"|(?:tiếp\s+tục\s+)?(?:duy\s+trì|giữ\s+nguyên)\s*(?:(?:diện|điện)\s+)?(?:bị\s+)?cảnh\s+báo"
    r"|(?:cổ\s+phiếu|chứng\s+khoán)(?:\s+(?:(?!thoát\b|ra\s+khỏi)[^,.;:()]){1,40})?\s+(?:bị|vào)\s+(?:(?:diện|điện)\s+)?(?:bị\s+)?cảnh\s+báo"
    r"|^(?:[A-Z0-9]{1,16}:\s*)?(?:quyết\s+định|thông\s+báo)(?:\s+về\s+việc)?\s+"
    r"(?:cảnh\s+báo\s+(?:cổ\s+phiếu|chứng\s+khoán)|đưa\s+vào\s+(?:diện|điện)\s+(?:bị\s+)?cảnh\s+báo)"
    r"|\bvào\s+(?:diện|điện)\s+(?:bị\s+)?cảnh\s+báo",
    flags=re.IGNORECASE,
)

# 3. Filing Extension / Late-Filing Reminder (excludes AGM/bond extensions, warning exits & Mode B events).
_FILING_EXTENSION_EXCLUDE_RE = re.compile(
    r"đại\s+hội(?:\s+đồng)?\s+cổ\s+đông|\bđhđcđ\b|chào\s+bán|đăng\s+ký\s+mua"
    r"|nộp\s+tiền|khoản\s+vay|tín\s+dụng|hợp\s+đồng\s+thuê|giấy\s+phép"
    r"|khắc\s+phục\s+chậm|ra\s+khỏi\s*(?:diện|điện)\s+(?:bị\s+)?cảnh\s+báo",
    flags=re.IGNORECASE,
)
_FILING_EXTENSION_RE = re.compile(
    r"(?:(?:xin|đề\s+nghị(?:\s+chấp\s+thuận)?)\s+)?gia\s+hạn\s+"
    r"(?:thời\s+gian\s+|thời\s+hạn\s+)?(?:nộp|công\s+bố(?:\s+thông\s+tin)?|\bcbtt\b)\s+"
    r"(?:bctc|báo\s+cáo\s+tài\s+chính|báo\s+cáo\s+thường\s+niên)"
    r"|nhắc\s+nhở\s+(?:về\s+việc\s+)?(?:vi\s+phạm\s+(?:quy\s+định\s+(?:về\s+)?)?"
    r"(?:công\s+bố\s+thông\s+tin|\bcbtt\b)|chậm\s+(?:nộp|công\s+bố(?:\s+thông\s+tin)?|\bcbtt\b)"
    r"|nghĩa\s+vụ\s+(?:công\s+bố\s+thông\s+tin|\bcbtt\b))"
    r"|bị\s+(?:(?:hose|hsx|hnx|ubcknn|sở\s+gdck)\s+)?nhắc\s+nhở\s+(?:vì\s+|do\s+|về\s+)?"
    r"(?:chậm\s+(?:nộp|công\s+bố|\bcbtt\b)|(?:vi\s+phạm\s+)?(?:công\s+bố\s+thông\s+tin|\bcbtt\b))"
    r"|chậm\s+(?:nộp|công\s+bố(?:\s+thông\s+tin)?|\bcbtt\b)\s+"
    r"(?:bctc|báo\s+cáo\s+tài\s+chính|báo\s+cáo\s+kiểm\s+toán)",
    flags=re.IGNORECASE,
)

# 4. External Auditor Change / Audit Contract Termination (excludes routine annual selection & internal audit).
# Examples:
#   - "AAT: Nghị quyết HĐQT về việc thay đổi đơn vị kiểm toán BCTC năm 2023"
#   - "AME: Hủy Hợp đồng kiểm toán"
#   - "HPX: Thông báo ký thỏa thuận chấm dứt hợp đồng kiểm toán, soát xét BCTC năm 2022"
_AUDITOR_CHANGE_EXCLUDE_RE = re.compile(
    r"kiểm\s+toán\s+nội\s+bộ|(?:ủy|uỷ)\s+ban\s+kiểm\s+toán|ban\s+kiểm\s+toán"
    r"|hợp\s+đồng\s+lao\s+động|nghiệm\s+thu\s+và\s+thanh\s+lý"
    r"|báo\s+cáo\s+tài\s+chính\s+(?:đã\s+(?:được\s+)?)?kiểm\s+toán\s+thay\s+thế",
    flags=re.IGNORECASE,
)
_AUDITOR_CHANGE_RE = re.compile(
    r"(?:thay\s+đổi|thay\s+thế|chuyển\s+đổi)\s+(?:công\s+ty|đơn\s+vị|tổ\s+chức)\s+"
    r"(?:(?:thực\s+hiện|cung\s+cấp\s+dịch\s+vụ)\s+)?kiểm\s+toán"
    r"|(?:chấm\s+dứt|thanh\s+lý|hủy|huỷ)(?:\s+(?:bỏ|và\s+ký\s+mới))?\s+hợp\s+đồng\s+"
    r"(?:(?:dịch\s+vụ|thực\s+hiện)\s+)?kiểm\s+toán"
    r"|(?:lựa\s+chọn|chọn)\s+(?:công\s+ty|đơn\s+vị|tổ\s+chức)\s+"
    r"(?:(?:thực\s+hiện|cung\s+cấp\s+dịch\s+vụ)\s+)?kiểm\s+toán"
    r"(?:\s+(?:độc\s+lập|bctc[^,.;:()]{0,20}))?\s+thay\s+thế",
    flags=re.IGNORECASE,
)

# 5. Key Executive Turnover: dismissal/resignation of CEO, Chief Accountant, Board Chair, or Legal Rep.
# Strictly excludes deputy roles ("Phó Tổng Giám đốc", "P.TGĐ", "Phó Chủ tịch"), routine appointments,
# and withdrawn resignations ("rút lại đơn từ nhiệm").
# Note: ``_normalize_text`` collapses whitespace to single ASCII spaces, making fixed-width lookbehinds exact.
_KEY_EXEC_ROLE = (
    r"(?:(?<!phó )(?<!phó\.)(?<!p\.)(?<!p )(?<!p\. )tổng giám đốc"
    r"|(?<!phó )(?<!phó\.)(?<!p\.)(?<!p )(?<!p\. )\btgđ\b"
    r"|(?<!phó )(?<!phó\.)kế toán trưởng"
    r"|(?<!phó )(?<!phó\.)(?<!p\.)(?<!p )(?<!p\. )(?<!trợ lý )chủ tịch (?:hđqt|hội đồng quản trị)"
    r"|người đại diện (?:theo )?pháp luật)"
)
_TURNOVER_VERB = (
    r"(?:miễn nhiệm|từ nhiệm|từ chức|bãi nhiệm|thôi giữ chức(?: vụ| danh)?)"
)
_EXEC_TURNOVER_EXCLUDE_RE = re.compile(
    r"rút lại đơn (?:xin )?(?:từ nhiệm|từ chức)"
    r"|(?:hủy|huỷ) đơn (?:xin )?(?:từ nhiệm|từ chức)"
    r"|không chấp thuận đơn"
    r"|chi nhánh",
    flags=re.IGNORECASE,
)
_EXEC_TURNOVER_FWD_RE = re.compile(
    _TURNOVER_VERB
    + r"(?:(?: và|,) bổ nhiệm)?"
    + r"(?:(?!; |\. |đồng thời bổ nhiệm|, bổ nhiệm|bầu |phó tổng giám đốc|phó tgđ|phó\.tgđ|p\.tgđ|p\. tgđ|phó chủ tịch)[^;]){0,95}?"
    + _KEY_EXEC_ROLE,
    flags=re.IGNORECASE,
)
_EXEC_TURNOVER_REV_RE = re.compile(
    _KEY_EXEC_ROLE
    + r"(?:(?!; |\. |và miễn nhiệm|và bổ nhiệm|và thôi giữ chức|thôi giữ chức(?: vụ| danh)? phó|phó tổng giám đốc|phó tgđ|phó\.tgđ|p\.tgđ|p\. tgđ|phó chủ tịch)[^;]){0,70}?"
    + r"(?:xin |gửi đơn (?:xin )?|nộp đơn (?:xin )?|bất ngờ )?(?:từ nhiệm|từ chức|thôi giữ chức)(?! (?:vụ |danh )?phó\b)",
    flags=re.IGNORECASE,
)


def _is_mode_b_or_forbidden_audit(cand: RawHeadlineCandidate, norm: str) -> bool:
    """Return True if a candidate is a Mode B EVENT, session-limit TR paraphrase, or DISCLAIMER/ADVERSE audit."""
    if (
        _AUDIT_DISCLAIMER_RE.search(norm) is not None
        or _AUDIT_ADVERSE_RE.search(norm) is not None
        or _SESSION_LIMIT_TR_RE.search(norm) is not None
    ):
        return True
    cls = classify_regulatory_headline(
        norm,
        event_date=cand.event_date,
        body_text=cand.body_text,
    )
    return cls is not None and cls.kind == "EVENT"


def _row_from_candidate(
    cand: RawHeadlineCandidate, norm_headline: str, signal_type: str
) -> dict[str, Any]:
    return {
        "issuer_id": cand.issuer_id.strip(),
        "ticker": cand.ticker.strip().upper(),
        "event_date": cand.event_date,
        "signal_type": signal_type,
        "source_provider": cand.source_provider,
        "source_url": cand.source_url,
        "raw_headline": norm_headline,
        "payload_sha256": cand.payload_sha256,
    }


def _classify_non_audit_signals(norm: str, lower: str) -> list[str]:
    """Return zero or more non-audit leading signal types for a non-Mode-B normalized headline."""
    signals: list[str] = []
    if _GENERIC_NOISE_RE.search(norm) is not None:
        return signals

    has_mode_b_terms = _MODE_B_TERMS_RE.search(norm) is not None

    if "cảnh báo" in lower:
        if (
            _WARNING_RESOLUTION_RE.search(norm) is not None
            and _WARNING_RESOLUTION_EXCLUDE_RE.search(norm) is None
        ):
            signals.append("EXCHANGE_WARNING_RESOLUTION")
        elif (
            not has_mode_b_terms
            and _WARNING_ENTRY_EXCLUDE_RE.search(norm) is None
            and _WARNING_ENTRY_RE.search(norm) is not None
        ):
            signals.append("EXCHANGE_WARNING_ENTRY")

    if (
        ("gia hạn" in lower or "nhắc nhở" in lower or "chậm " in lower)
        and not has_mode_b_terms
        and _FILING_EXTENSION_EXCLUDE_RE.search(norm) is None
        and _FILING_EXTENSION_RE.search(norm) is not None
    ):
        signals.append("FILING_EXTENSION_OR_REMINDER")

    if (
        "kiểm toán" in lower
        and _AUDITOR_CHANGE_EXCLUDE_RE.search(norm) is None
        and _AUDITOR_CHANGE_RE.search(norm) is not None
    ):
        signals.append("AUDITOR_CHANGE")

    if (
        (
            "miễn nhiệm" in lower
            or "từ nhiệm" in lower
            or "từ chức" in lower
            or "bãi nhiệm" in lower
            or "thôi giữ chức" in lower
        )
        and _EXEC_TURNOVER_EXCLUDE_RE.search(norm) is None
        and (
            _EXEC_TURNOVER_FWD_RE.search(norm) is not None
            or _EXEC_TURNOVER_REV_RE.search(norm) is not None
        )
    ):
        signals.append("KEY_EXEC_TURNOVER")

    return signals


def validate_leading_disclosure_events(leading_events: pl.DataFrame) -> pl.DataFrame:
    """Validate required columns, non-null keys, and strict ``LEADING_SIGNAL_TYPES`` membership."""
    required = {"issuer_id", "event_date", "signal_type"}
    missing = required - set(leading_events.columns)
    if missing:
        raise ContractViolationError(
            f"leading_events is missing required columns: {sorted(missing)}"
        )
    try:
        casted = leading_events.with_columns(
            pl.col("issuer_id").cast(pl.String).str.strip_chars(),
            pl.col("event_date").cast(pl.Date),
            pl.col("signal_type").cast(pl.String).str.strip_chars(),
        )
    except pl.exceptions.PolarsError as exc:
        raise ContractViolationError(
            f"leading_events failed schema cast (issuer_id/event_date/signal_type): {exc}"
        ) from exc
    if casted.is_empty():
        return casted

    null_keys = casted.filter(
        pl.col("issuer_id").is_null()
        | (pl.col("issuer_id") == "")
        | pl.col("event_date").is_null()
        | pl.col("signal_type").is_null()
    ).height
    if null_keys > 0:
        raise ContractViolationError(
            f"leading_events contains {null_keys} row(s) with null/blank issuer_id, event_date, or signal_type."
        )
    observed_types = set(casted.get_column("signal_type").unique().to_list())
    unknown = sorted(observed_types - LEADING_SIGNAL_TYPES)
    if unknown:
        raise ContractViolationError(
            f"leading_events contains forbidden or unknown signal_type(s): {unknown}. "
            f"Allowed: {sorted(LEADING_SIGNAL_TYPES)}."
        )
    return casted


def extract_leading_disclosure_events(
    candidates: Sequence[RawHeadlineCandidate],
) -> pl.DataFrame:
    """Deterministically extract 6 leading disclosure event types with ZERO Mode B leakage.

    Reuses ``extract_audit_opinion_records`` (strictly ``EXCEPT_FOR`` & ``GOING_CONCERN``;
    forbidding ``DISCLAIMER`` / ``ADVERSE``) and ``classify_regulatory_headline`` (excluding
    every Mode B ``EVENT`` headline across all signal types). Deduplicates deterministically
    on ``(issuer_id, event_date, signal_type)`` regardless of input ordering.
    """
    if not candidates:
        return pl.DataFrame(schema=LEADING_DISCLOSURE_EVENTS_SCHEMA)

    # Sort deterministically up front so extract_audit_opinion_records & dedup are order-invariant.
    ordered_cands = sorted(
        candidates,
        key=lambda c: (
            c.issuer_id.strip(),
            c.event_date,
            c.payload_sha256,
            c.source_provider,
            _normalize_text(c.raw_headline),
        ),
    )

    audit_eligible: list[RawHeadlineCandidate] = []
    rows: list[dict[str, Any]] = []

    for cand in ordered_cands:
        norm = _normalize_text(cand.raw_headline)
        if not norm:
            continue
        lower = norm.lower()
        maybe_audit = "ngoại trừ" in lower or "hoạt động liên tục" in lower
        maybe_other = (
            "cảnh báo" in lower
            or "gia hạn" in lower
            or "nhắc nhở" in lower
            or "chậm " in lower
            or "kiểm toán" in lower
            or "miễn nhiệm" in lower
            or "từ nhiệm" in lower
            or "từ chức" in lower
            or "bãi nhiệm" in lower
            or "thôi giữ chức" in lower
        )
        if not (maybe_audit or maybe_other):
            continue
        if _is_mode_b_or_forbidden_audit(cand, norm):
            continue
        if (
            maybe_audit
            and _MODE_B_TERMS_RE.search(norm) is None
            and _GENERIC_NOISE_RE.search(norm) is None
            and _AUDIT_REMEDIATION_EXCLUDE_RE.search(norm) is None
        ):
            audit_eligible.append(cand)
        if maybe_other:
            for sig in _classify_non_audit_signals(norm, lower):
                rows.append(_row_from_candidate(cand, norm, sig))

    for rec in extract_audit_opinion_records(audit_eligible):
        if rec.opinion_category not in _ALLOWED_AUDIT_OPINION_CATEGORIES:
            continue
        rows.append(
            {
                "issuer_id": rec.issuer_id.strip(),
                "ticker": rec.ticker.strip().upper(),
                "event_date": rec.event_date,
                "signal_type": "AUDIT_EXCEPT_FOR_OR_GC",
                "source_provider": rec.source_provider,
                "source_url": rec.source_url,
                "raw_headline": rec.raw_headline,
                "payload_sha256": rec.payload_sha256,
            }
        )

    if not rows:
        return pl.DataFrame(schema=LEADING_DISCLOSURE_EVENTS_SCHEMA)

    frame = (
        pl.DataFrame(rows, schema=LEADING_DISCLOSURE_EVENTS_SCHEMA)
        .sort(
            [
                "issuer_id",
                "event_date",
                "signal_type",
                "payload_sha256",
                "source_provider",
                "raw_headline",
            ]
        )
        .unique(
            subset=["issuer_id", "event_date", "signal_type"],
            keep="first",
            maintain_order=True,
        )
        .sort(["issuer_id", "event_date", "signal_type", "payload_sha256"])
    )
    return validate_leading_disclosure_events(frame)


def load_leading_disclosure_events_from_raw_dir(
    raw_dir: Path,
    *,
    issuer_id_by_ticker: Mapping[str, str] | None = None,
) -> pl.DataFrame:
    """Load archived Vietcap IQ JSON & CafeF HTML receipts and extract leading disclosure signals."""
    if not raw_dir.is_dir():
        raise ContractViolationError(
            f"Raw regulatory archive directory not found: {raw_dir}"
        )

    normalized_map: dict[str, str] | None = (
        {
            str(k).strip().upper(): str(v).strip()
            for k, v in issuer_id_by_ticker.items()
            if str(k).strip() and str(v).strip()
        }
        if issuer_id_by_ticker is not None
        else None
    )

    candidates: list[RawHeadlineCandidate] = []
    vietcap_dir = raw_dir / "vietcap_iq"
    if vietcap_dir.is_dir():
        for path in sorted(vietcap_dir.glob("*.json")):
            ticker = path.stem.split("_")[0].strip().upper()
            content = path.read_bytes()
            issuer_id = (
                normalized_map.get(ticker, ticker)
                if normalized_map is not None
                else ticker
            )
            parsed, _ = parse_vietcap_news_candidates(
                ticker,
                content,
                issuer_id=issuer_id,
                source_url=_VIETCAP_SOURCE_URL.format(ticker=ticker),
                payload_sha256=compute_payload_sha256(content),
            )
            candidates.extend(parsed)

    cafef_dir = raw_dir / "cafef_events"
    if cafef_dir.is_dir():
        for path in sorted(cafef_dir.glob("*.html")):
            ticker = path.stem.split("_")[0].strip().upper()
            content = path.read_bytes()
            issuer_id = (
                normalized_map.get(ticker, ticker)
                if normalized_map is not None
                else ticker
            )
            parsed = parse_cafef_events_candidates(
                ticker,
                content,
                issuer_id=issuer_id,
                source_url=_CAFEF_SOURCE_URL.format(ticker=ticker),
                payload_sha256=compute_payload_sha256(content),
            )
            candidates.extend(parsed)

    return extract_leading_disclosure_events(candidates)


def _fresh_temp_col(existing: set[str], base_name: str) -> str:
    """Return a unique temporary column name that cannot collide with caller columns."""
    candidate = base_name
    suffix = 0
    while candidate in existing:
        suffix += 1
        candidate = f"{base_name}_{suffix}"
    existing.add(candidate)
    return candidate


def _build_warning_state_by_issuer(
    events: pl.DataFrame,
) -> dict[str, tuple[NDArray[np.int64], NDArray[np.float64]]]:
    """Build per-issuer sorted warning transition days and states (RESOLUTION wins same-day ties).

    For each issuer with ``EXCHANGE_WARNING_ENTRY`` or ``EXCHANGE_WARNING_RESOLUTION`` events:
    - Each distinct ``event_date`` maps to ``0.0`` if a ``EXCHANGE_WARNING_RESOLUTION`` occurred
      on that date (closing the ``[entry_date, resolution_date)`` interval deterministically),
      or ``1.0`` otherwise (``EXCHANGE_WARNING_ENTRY``).
    - Lookup at ``a_t`` reads the latest transition day ``<= a_t`` (or ``0.0`` if none).
    """
    warn = events.filter(
        pl.col("signal_type").is_in(
            ["EXCHANGE_WARNING_ENTRY", "EXCHANGE_WARNING_RESOLUTION"]
        )
    )
    if warn.is_empty():
        return {}

    import numpy as np

    per_day = (
        warn.with_columns(
            pl.col("event_date").to_physical().cast(pl.Int64).alias("__ev_day"),
            (pl.col("signal_type") == "EXCHANGE_WARNING_RESOLUTION").alias("__is_res"),
        )
        .group_by(["issuer_id", "__ev_day"], maintain_order=False)
        .agg(pl.col("__is_res").any().alias("__has_res"))
        .with_columns(
            pl.when(pl.col("__has_res")).then(0.0).otherwise(1.0).alias("__state")
        )
    )
    grouped = per_day.group_by("issuer_id", maintain_order=False).agg(
        pl.col("__ev_day").sort_by("__ev_day"),
        pl.col("__state").sort_by("__ev_day"),
    )
    state_map: dict[str, tuple[NDArray[np.int64], NDArray[np.float64]]] = {}
    for iss, days_list, states_list in grouped.iter_rows():
        state_map[str(iss)] = (
            np.asarray(days_list, dtype=np.int64),
            np.asarray(states_list, dtype=np.float64),
        )
    return state_map


def _build_event_days_by_signal(
    events: pl.DataFrame,
) -> dict[str, dict[str, NDArray[np.int64]]]:
    """Build per-signal, per-issuer sorted distinct event day arrays for vectorized count lookups."""
    count_types = [sig for sig, _, _ in _ROLLING_COUNT_SPECS]
    sub = (
        events.filter(pl.col("signal_type").is_in(count_types))
        .select(
            "signal_type",
            "issuer_id",
            pl.col("event_date").to_physical().cast(pl.Int64).alias("__ev_day"),
        )
        .unique(subset=["signal_type", "issuer_id", "__ev_day"], maintain_order=False)
    )
    out: dict[str, dict[str, NDArray[np.int64]]] = {sig: {} for sig in count_types}
    if sub.is_empty():
        return out
    import numpy as np

    grouped = sub.group_by(["signal_type", "issuer_id"], maintain_order=False).agg(
        pl.col("__ev_day").sort_by("__ev_day")
    )
    for sig, iss, days_list in grouped.iter_rows():
        out[str(sig)][str(iss)] = np.asarray(days_list, dtype=np.int64)
    return out


def attach_pit_disclosure_signals(
    periods: pl.DataFrame,
    leading_events: pl.DataFrame,
    *,
    as_of: date | None = None,
    available_date_col: str = "_period_available_at",
) -> pl.DataFrame:
    """Attach 5 strictly PIT-causal leading disclosure features onto ``periods`` (``event_date <= a_t``).

    - Raises ``ContractViolationError`` if ``distress_target`` is already present (must precede
      ``build_distress_targets``) or if required columns / ``signal_type`` contracts fail.
    - Filters ``leading_events`` to ``event_date <= as_of`` when ``as_of`` is provided.
    - Idempotent: drops pre-existing ``DISCLOSURE_SIGNAL_FEATURES`` columns before re-attaching.
    - Emits ``0.0`` (``Float64``) for valid non-null ``(issuer_id, a_t)`` rows with zero matching
      events, and ``None`` (``Float64``) where ``a_t`` or ``issuer_id`` is null/blank; preserves
      exact row count, row order, and any caller columns.
    """
    if "distress_target" in periods.columns:
        raise ContractViolationError(
            "attach_pit_disclosure_signals must precede build_distress_targets."
        )
    if "issuer_id" not in periods.columns or available_date_col not in periods.columns:
        raise ContractViolationError(
            f"Periods table must contain 'issuer_id' and {available_date_col!r} for PIT disclosure signals."
        )

    validated_events = validate_leading_disclosure_events(leading_events)
    if as_of is not None and not validated_events.is_empty():
        validated_events = validated_events.filter(pl.col("event_date") <= as_of)

    base = periods.drop(
        *(c for c in DISCLOSURE_SIGNAL_FEATURES if c in periods.columns)
    )
    if base.is_empty():
        return base.with_columns(
            *(
                pl.lit(None, dtype=pl.Float64).alias(col)
                for col in DISCLOSURE_SIGNAL_FEATURES
            )
        )

    issuer_stripped = pl.col("issuer_id").cast(pl.String).str.strip_chars()
    valid_row_mask = (
        pl.col(available_date_col).is_not_null()
        & issuer_stripped.is_not_null()
        & (issuer_stripped != "")
    )
    if validated_events.is_empty():
        return base.with_columns(
            *(
                pl.when(valid_row_mask)
                .then(pl.lit(0.0, dtype=pl.Float64))
                .otherwise(pl.lit(None, dtype=pl.Float64))
                .alias(col)
                for col in DISCLOSURE_SIGNAL_FEATURES
            )
        )

    existing_cols = set(base.columns)
    row_idx_col = _fresh_temp_col(existing_cols, "__disc_row_idx")
    iss_norm_col = _fresh_temp_col(existing_cols, "__disc_issuer_id")
    avail_day_col = _fresh_temp_col(existing_cols, "__disc_avail_day")

    valid_rows = (
        base.with_row_index(row_idx_col)
        .filter(valid_row_mask)
        .select(
            row_idx_col,
            issuer_stripped.alias(iss_norm_col),
            pl.col(available_date_col)
            .cast(pl.Date)
            .to_physical()
            .cast(pl.Int64)
            .alias(avail_day_col),
        )
    )

    import numpy as np

    n_rows = base.height
    feature_arrays: dict[str, NDArray[np.float64]] = {
        feat: np.zeros(n_rows, dtype=np.float64) for feat in DISCLOSURE_SIGNAL_FEATURES
    }

    if not valid_rows.is_empty():
        warn_by_issuer = _build_warning_state_by_issuer(validated_events)
        days_by_signal = _build_event_days_by_signal(validated_events)
        active_issuers = set(warn_by_issuer.keys())
        for sig_map in days_by_signal.values():
            active_issuers.update(sig_map.keys())

        if active_issuers:
            period_groups = (
                valid_rows.filter(pl.col(iss_norm_col).is_in(sorted(active_issuers)))
                .group_by(iss_norm_col, maintain_order=False)
                .agg(
                    pl.col(row_idx_col),
                    pl.col(avail_day_col),
                )
            )
            warn_arr = feature_arrays["prior_warning_active_at_t"]
            for iss, idx_list, avail_list in period_groups.iter_rows():
                iss_key = str(iss)
                row_idx = np.asarray(idx_list, dtype=np.intp)
                avail_days = np.asarray(avail_list, dtype=np.int64)

                warn_info = warn_by_issuer.get(iss_key)
                if warn_info is not None:
                    ev_days, ev_states = warn_info
                    pos = np.searchsorted(ev_days, avail_days, side="right") - 1
                    has_prior = pos >= 0
                    if np.any(has_prior):
                        warn_arr[row_idx[has_prior]] = ev_states[pos[has_prior]]

                for sig_type, feat_name, window_days in _ROLLING_COUNT_SPECS:
                    ev_days_sig = days_by_signal[sig_type].get(iss_key)
                    if ev_days_sig is None:
                        continue
                    hi = np.searchsorted(ev_days_sig, avail_days, side="right")
                    lo = np.searchsorted(
                        ev_days_sig, avail_days - window_days, side="left"
                    )
                    feature_arrays[feat_name][row_idx] = (hi - lo).astype(np.float64)

    return base.with_columns(
        *(
            pl.when(valid_row_mask)
            .then(pl.Series(feat, feature_arrays[feat], dtype=pl.Float64))
            .otherwise(pl.lit(None, dtype=pl.Float64))
            .alias(feat)
            for feat in DISCLOSURE_SIGNAL_FEATURES
        )
    )


def summarize_leading_disclosure_events(
    leading_events: pl.DataFrame,
) -> dict[str, Any]:
    """Return deterministic event and unique-issuer counts per ``signal_type`` for reporting."""
    validated = validate_leading_disclosure_events(leading_events)
    by_signal_type: dict[str, dict[str, int]] = {}
    for sig in sorted(LEADING_SIGNAL_TYPES):
        sub = validated.filter(pl.col("signal_type") == sig)
        by_signal_type[sig] = {
            "events": int(sub.height),
            "unique_issuers": (
                int(sub.get_column("issuer_id").n_unique()) if sub.height > 0 else 0
            ),
        }
    return {
        "total_events": int(validated.height),
        "unique_issuers": (
            int(validated.get_column("issuer_id").n_unique())
            if validated.height > 0
            else 0
        ),
        "by_signal_type": by_signal_type,
    }


__all__ = [
    "DISCLOSURE_SIGNAL_FEATURES",
    "LEADING_DISCLOSURE_EVENTS_SCHEMA",
    "LEADING_SIGNAL_TYPES",
    "WINDOW_4Q_DAYS",
    "WINDOW_8Q_DAYS",
    "attach_pit_disclosure_signals",
    "extract_leading_disclosure_events",
    "load_leading_disclosure_events_from_raw_dir",
    "summarize_leading_disclosure_events",
    "validate_leading_disclosure_events",
]
