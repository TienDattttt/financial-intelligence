"""Historical Forced-Delisting Survivorship Bias Audit 2018-2025 (Task T5.6 / O4).

Implements the Shumway (1997, *Journal of Finance* 52(1):327-340) survivorship
bias audit for the Vietnam corporate universe:

1. ``classify_delisting_reason``: deterministic Vietnamese/English classifier
   separating ``FORCED_DELISTING`` (Decree 155/2020/ND-CP Art. 120 distress
   grounds) from ``BOARD_TRANSFER``, ``MERGER_OR_RESTRUCTURE``,
   ``VOLUNTARY_OR_STATUS_CHANGE``, and ``UNKNOWN`` (never inflating unknown or
   non-distress exits into forced delistings).
2. ``reconcile_delisted_universe``: fail-closed Polars reconciler computing
   exact catalog coverage, missing forced-delisted tickers, omission rates,
   year/exchange breakdowns, optional V3 regulatory ledger cross-checks, and
   Model Card limitation text citing Shumway (1997 *JF*).
3. ``collect_public_vietnam_delistings`` & CLI: polite, rate-limited, SSRF-safe
   HTTPS collector saving every raw external payload with SHA-256 receipts to
   ``--raw-receipts-dir`` (never mutating ``data/``).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import ssl
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from html import unescape
from http.client import HTTPMessage
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import polars as pl

from finintel.exceptions import ContractViolationError

# Canonical categories ordered by deterministic deduplication precedence
# (rank 0 wins over rank 1 > 2 > 3 > 4 on duplicate (ticker, delisting_year)).
DELISTING_CATEGORIES: tuple[str, ...] = (
    "FORCED_DELISTING",
    "VOLUNTARY_OR_STATUS_CHANGE",
    "MERGER_OR_RESTRUCTURE",
    "BOARD_TRANSFER",
    "UNKNOWN",
)
CATEGORY_PRECEDENCE: Mapping[str, int] = {
    category: idx for idx, category in enumerate(DELISTING_CATEGORIES)
}
NON_FORCED_CATEGORIES: tuple[str, ...] = (
    "BOARD_TRANSFER",
    "MERGER_OR_RESTRUCTURE",
    "VOLUNTARY_OR_STATUS_CHANGE",
    "UNKNOWN",
)

SURVIVORSHIP_ALLOWED_HOSTS: frozenset[str] = frozenset(
    {
        "api.hsx.vn",
        "api-finfo.vndirect.com.vn",
        "iq.vietcap.com.vn",
        "trading.vietcap.com.vn",
        "cafef.vn",
        "s.cafef.vn",
    }
)

DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)
MAX_RESPONSE_BYTES = 20 * 1024 * 1024
DEFAULT_TIMEOUT_SECONDS = 20.0
DEFAULT_MIN_INTERVAL_SECONDS = 0.25
DEFAULT_MAX_RETRIES = 2
RETRYABLE_HTTP_STATUSES: frozenset[int] = frozenset({429, 500, 502, 503, 504})

HSX_CANCEL_URL_TEMPLATE = (
    "https://api.hsx.vn/l/api/v1/1/securities/cancel"
    "?pageIndex={page}&pageSize={page_size}&year={year}"
)
VNDIRECT_STOCKS_DELISTED_URL_TEMPLATE = (
    "https://api-finfo.vndirect.com.vn/v4/stocks"
    "?q=status:delisted~type:STOCK&size={size}&page={page}"
)
VNDIRECT_STOCKS_LISTED_URL_TEMPLATE = (
    "https://api-finfo.vndirect.com.vn/v4/stocks"
    "?q=status:listed~type:STOCK~floor:HOSE,HNX,UPCOM&size={size}&page={page}"
)
VNDIRECT_EVENTS_URL_TEMPLATE = (
    "https://api-finfo.vndirect.com.vn/v4/events"
    "?q=type:{event_type}~locale:VN&size={size}&page={page}"
)
VNDIRECT_NEWS_URL_TEMPLATE = (
    "https://api-finfo.vndirect.com.vn/v4/news"
    "?q=tagCodes:{ticker}~newsDate:gte:{from_date}~newsDate:lte:{to_date}"
    "&size={size}&sort=newsDate:desc"
)
VIETCAP_NEWS_URL_TEMPLATE = (
    "https://iq.vietcap.com.vn/api/iq-insight-service/v1/news"
    "?ticker={ticker}&fromDate={from_date}&toDate={to_date}&page={page}&size={size}"
)
CAFEF_EVENTS_URL_TEMPLATE = (
    "https://cafef.vn/du-lieu/Ajax/Events_RelatedNews_New.aspx"
    "?symbol={ticker}&floorID=0&configID=0&PageIndex={page}&PageSize={page_size}&Type=2"
)

_EXCHANGE_ALIASES: Mapping[str, str] = {
    "HSX": "HOSE",
    "HOSE": "HOSE",
    "HNX": "HNX",
    "UPCOM": "UPCOM",
    "UPCOM_OR_HNX": "UPCOM_OR_HNX",
}

_HINT_ALIASES: Mapping[str, str] = {
    "FORCED_DELISTING": "FORCED_DELISTING",
    "FORCED": "FORCED_DELISTING",
    "MANDATORY_DELISTING": "FORCED_DELISTING",
    "BOARD_TRANSFER": "BOARD_TRANSFER",
    "TRANSFER": "BOARD_TRANSFER",
    "MERGER_OR_RESTRUCTURE": "MERGER_OR_RESTRUCTURE",
    "MERGER": "MERGER_OR_RESTRUCTURE",
    "RESTRUCTURE": "MERGER_OR_RESTRUCTURE",
    "VOLUNTARY_OR_STATUS_CHANGE": "VOLUNTARY_OR_STATUS_CHANGE",
    "VOLUNTARY": "VOLUNTARY_OR_STATUS_CHANGE",
    "STATUS_CHANGE": "VOLUNTARY_OR_STATUS_CHANGE",
    "UNKNOWN": "UNKNOWN",
}

# --- Classification regexes (Vietnamese NFC + English) ---
# Board transfer MUST be lateral (HOSE <-> HNX) or upward (UPCOM -> HOSE/HNX),
# NEVER demotion down to UPCOM ("chuyển sàn UPCOM" / "chuyển xuống UPCoM").
_BOARD_TRANSFER_RE = re.compile(
    r"chuyển\s+sàn(?!\s*(?:xuống\s+|sang\s+|lên\s+)?(?:sàn\s+)?upcom\b)"
    r"|chuyển\s+(?:niêm\s+yết|đăng\s+ký\s+giao\s+dịch|giao\s+dịch)\s+"
    r"(?:cổ\s+phiếu\s+)?(?:từ\s+(?:upcom|hnx|hose|hsx)\s+)?(?:sang|lên)\s+(?:sàn\s+)?(?:hose|hsx|hnx)"
    r"|(?:hủy|huỷ)(?:\s+bỏ)?\s+(?:đăng\s+ký\s+giao\s+dịch|đkgd|niêm\s+yết)[^.;]{0,120}"
    r"(?:để|nhằm|do)\s+(?:chuyển\s+sàn(?!\s*(?:xuống\s+|sang\s+|lên\s+)?(?:sàn\s+)?upcom\b)"
    r"|niêm\s+yết\s+(?:cổ\s+phiếu\s+)?(?:trên|tại)\s+(?:sàn\s+)?(?:hose|hsx|hnx))"
    r"|chấp\s+thuận\s+niêm\s+yết\s+(?:cổ\s+phiếu\s+)?(?:trên|tại)\s+(?:sàn\s+)?(?:hose|hsx|hnx)"
    r"|\bboard\s+transfer\b|\buplisting\b"
    r"|transfer(?:ring|red)?\s+(?:listing\s+)?(?:from\s+(?:upcom|hnx|hose|hsx)\s+)?to\s+(?:hose|hsx|hnx)",
    flags=re.IGNORECASE,
)

# Corporate merger/consolidation ONLY — explicitly excludes "BCTC hợp nhất"
# (consolidated financial statements).
_MERGER_OR_RESTRUCTURE_RE = re.compile(
    r"sáp\s+nhập"
    r"|(?:do|để|nhằm|về\s+việc|hợp\s+đồng|phương\s+án|kế\s+hoạch|công\s+ty|thời\s+điểm|trước\s+khi|sau\s+khi)\s+hợp\s+nhất"
    r"|hợp\s+nhất\s+(?:doanh\s+nghiệp|công\s+ty|ngân\s+hàng|với|thành|vào)"
    r"|chia\s*,?\s*tách\s+(?:doanh\s+nghiệp|công\s+ty)|tách\s+doanh\s+nghiệp"
    r"|hoán\s+đổi\s+cổ\s+(?:phiếu|phần)[^.;]{0,60}(?:hợp\s+nhất|sáp\s+nhập)"
    r"|\bmerger\b|\bmerged\s+into\b|\bcorporate\s+consolidation\b|\bamalgamation\b|\bdemerger\b",
    flags=re.IGNORECASE,
)

_VOLUNTARY_EXPLICIT_RE = re.compile(
    r"(?:hủy|huỷ)(?:\s+bỏ)?\s+(?:niêm\s+yết|đăng\s+ký\s+giao\s+dịch|đkgd)\s+tự\s+nguyện"
    r"|tự\s+nguyện\s+(?:hủy|huỷ)(?:\s+bỏ)?\s+(?:niêm\s+yết|đăng\s+ký\s+giao\s+dịch|đkgd)"
    r"|\bvoluntary\s+delisting\b",
    flags=re.IGNORECASE,
)

_PUBLIC_STATUS_CHANGE_RE = re.compile(
    r"(?:bị\s+)?(?:hủy|huỷ)(?:\s+bỏ)?\s+tư\s+cách\s+(?:công\s+ty\s+)?đại\s+chúng"
    r"|(?:không\s+(?:còn\s+)?đáp\s+ứng|chấm\s+dứt|mất)\s+(?:điều\s+kiện|tư\s+cách)\s+"
    r"(?:là\s+)?(?:công\s+ty\s+đại\s+chúng|\bctđc\b)"
    r"|(?:cơ\s+cấu\s+cổ\s+đông|số\s+lượng\s+cổ\s+đông)[^.;]{0,60}"
    r"(?:không\s+đáp\s+ứng|dưới\s+100|<\s*100|ít\s+hơn\s+100)"
    r"|cổ\s+đông\s*(?:<|dưới|ít\s+hơn)\s*100"
    r"|vốn\s+điều\s+lệ\s+(?:thực\s+góp\s+)?(?:dưới|<|nhỏ\s+hơn)\s*30\s*tỷ"
    r"|cancel(?:lation|led)?\s+(?:of\s+)?public\s+company\s+status"
    r"|ceas(?:e|ed|ing)\s+to\s+be\s+a\s+public\s+company"
    r"|fewer\s+than\s+100\s+shareholders",
    flags=re.IGNORECASE,
)

_FORCED_DISTRESS_CAUSE_RE = re.compile(
    r"(?:thua\s+lỗ|lỗ)[^.;]{0,50}(?:3|ba)\s+năm\s+liên\s+tiếp|(?:thua\s+)?lỗ\s+3\s+năm"
    r"|lỗ\s+(?:lũy|luỹ)\s+kế\s+(?:vượt|lớn\s+hơn|vượt\s+quá)[^.;]{0,40}vốn\s+điều\s+lệ"
    r"|vốn\s+chủ\s+sở\s+hữu\s+(?:bị\s+)?âm|âm\s+vốn\s+chủ\s+sở\s+hữu"
    r"|(?:ý\s+kiến\s+)?kiểm\s+toán[^.;]{0,50}(?:từ\s+chối|trái\s+ngược)"
    r"|từ\s+chối\s+cho\s+ý\s+kiến|ý\s+kiến\s+kiểm\s+toán\s+trái\s+ngược"
    r"|vi\s+phạm\s+nghiêm\s+trọng\s+(?:nghĩa\s+vụ\s+)?(?:công\s+bố\s+thông\s+tin|\bcbtt\b)"
    r"|chậm\s+nộp\s+(?:báo\s+cáo\s+tài\s+chính|\bbctc\b)[^.;]{0,40}(?:3|ba)\s+năm"
    r"|ngừng\s+(?:hoạt\s+động\s+)?(?:sản\s+xuất\s+)?kinh\s+doanh[^.;]{0,40}(?:01|1|một)\s+năm"
    r"|phá\s+sản|giải\s+thể\s+bắt\s+buộc"
    r"|thu\s+hồi\s+giấy\s+(?:chứng\s+nhận\s+đăng\s+ký\s+doanh\s+nghiệp|phép\s+thành\s+lập)"
    r"|three\s+consecutive\s+years\s+of\s+loss"
    r"|accumulated\s+loss(?:es)?\s+exceed(?:ing|s)?\s+charter\s+capital"
    r"|negative\s+(?:shareholders?['’]?\s+)?equity"
    r"|(?:adverse|disclaimer)\s+audit\s+opinion"
    r"|serious\s+violation\s+of\s+(?:information\s+)?disclosure"
    r"|\bbankruptcy\b",
    flags=re.IGNORECASE,
)

_FORCED_EXPLICIT_RE = re.compile(
    r"(?:hủy|huỷ)(?:\s+bỏ)?\s+(?:niêm\s+yết|đăng\s+ký\s+giao\s+dịch)\s+bắt\s+buộc"
    r"|bắt\s+buộc\s+(?:hủy|huỷ)(?:\s+bỏ)?\s+niêm\s+yết"
    r"|(?:chính\s+thức\s+|sẽ\s+|đã\s+|quyết\s+định\s+)?bị\s+(?:hủy|huỷ)(?:\s+bỏ)?\s+niêm\s+yết"
    r"|nghị\s+định\s+(?:số\s+)?155/2020[^.;]{0,60}điều\s+120"
    r"|điều\s+120[^.;]{0,60}nghị\s+định\s+(?:số\s+)?155/2020"
    r"|\b(?:forced|mandatory|compulsory)\s+delisting\b",
    flags=re.IGNORECASE,
)

# Strip consolidated financial statement phrases ("BCTC hợp nhất", "BCTC tổng hợp
# và hợp nhất Công ty") before checking corporate merger/consolidation regexes so
# routine earnings disclosures never false-match MERGER_OR_RESTRUCTURE.
_CONSOLIDATED_FS_RE = re.compile(
    r"(?:bctc|báo\s+cáo\s+tài\s+chính)\s+(?:kiểm\s+toán\s+)?"
    r"(?:(?:tổng\s+hợp|riêng)\s+và\s+)?hợp\s+nhất(?:\s+(?:công\s+ty|doanh\s+nghiệp))?",
    flags=re.IGNORECASE,
)

# Official HNX/HOSE statutory pre-delisting notice ("có khả năng bị hủy bỏ niêm yết")
# paired with an actual delisting execution notice ("ngày hủy niêm yết cổ phiếu" /
# "quyết định hủy niêm yết") identifies a two-step forced delisting proceeding, whereas
# a standalone warning without an execution notice stays UNKNOWN.
_WARNING_ONLY_DELIST_RE = re.compile(
    r"(?:nguy\s+cơ|khả\s+năng|lưu\s+ý|cảnh\s+báo\s+khả\s+năng)\s+(?:về\s+việc\s+)?"
    r"(?:cổ\s+phiếu\s+)?(?:bị\s+)?(?:hủy|huỷ)(?:\s+bỏ)?\s+niêm\s+yết",
    flags=re.IGNORECASE,
)
_OFFICIAL_PRE_DELIST_WARNING_RE = re.compile(
    r"(?:có\s+|lưu\s+ý\s+)?(?:khả\s+năng|nguy\s+cơ)\s+(?:bị\s+)?(?:hủy|huỷ)(?:\s+bỏ)?\s+niêm\s+yết",
    flags=re.IGNORECASE,
)
_ACTUAL_DELIST_EXECUTION_RE = re.compile(
    r"(?:ngày\s+(?:\d{1,2}/\d{1,2}/\d{4},?\s*|,\s*)?(?:ngày\s+)?|"
    r"quyết\s+định(?:\s+về\s+việc|\s+v/v)?\s+|"
    r"thông\s+báo(?:\s+về\s+việc|\s+v/v)?\s+)"
    r"(?:hủy|huỷ)(?:\s+bỏ)?\s+niêm\s+yết(?:\s+đối\s+với)?\s+"
    r"(?:cổ\s+phiếu|[\d.,]+\s*(?:cổ\s+phiếu|cp))"
    r"|(?:hủy|huỷ)(?:\s+bỏ)?\s+niêm\s+yết\s+(?:cổ\s+phiếu\s+)?(?:trên\s+sàn\s+(?:hose|hsx|hnx)|từ\s+(?:ngày\s+)?\d)",
    flags=re.IGNORECASE,
)

_OTHER_TICKER_PREFIX_RE = re.compile(
    r"^([A-Z][A-Z0-9]{1,3})(?:\s*(?:,|và|&)\s*([A-Z][A-Z0-9]{1,3}))+(?:\s+|:)"
)

_NON_CORPORATE_NAME_RE = re.compile(
    r"ngân\s+hàng|chứng\s+khoán|bảo\s+hiểm|quản\s+lý\s+quỹ|tài\s+chính\s+cổ\s+phần"
    r"|\bbank\b|\bsecurities\b|\binsurance\b|\breinsurance\b|\bfund\s+management\b",
    flags=re.IGNORECASE,
)

_DELISTING_RELEVANT_HEADLINE_RE = re.compile(
    r"(?:hủy|huỷ)(?:\s+bỏ)?\s+(?:niêm\s+yết|đăng\s+ký\s+giao\s+dịch|đkgd|tư\s+cách|đkck)"
    r"|niêm\s+yết|chuyển\s+sàn|sáp\s+nhập"
    r"|(?:công\s+ty|hợp\s+đồng|phương\s+án|do|để)\s+hợp\s+nhất|hợp\s+nhất\s+(?:doanh\s+nghiệp|công\s+ty)"
    r"|tư\s+cách\s+(?:công\s+ty\s+)?đại\s+chúng|\bctđc\b"
    r"|tự\s+nguyện|bắt\s+buộc|thua\s+lỗ\s+3\s+năm|lỗ\s+3\s+năm|lỗ\s+(?:lũy|luỹ)\s+kế"
    r"|vốn\s+chủ\s+sở\s+hữu\s+âm|từ\s+chối\s+cho\s+ý\s+kiến|trái\s+ngược|vi\s+phạm\s+nghiêm\s+trọng"
    r"|phá\s+sản|giải\s+thể|ngừng\s+hoạt\s+động|cơ\s+cấu\s+cổ\s+đông|100\s+cổ\s+đông",
    flags=re.IGNORECASE,
)

_EQUITY_CODE_RE = re.compile(r"^[A-Z0-9]{3}$")
_CAFEF_LI_RE = re.compile(r"<li[^>]*>(.*?)</li>", flags=re.IGNORECASE | re.DOTALL)
_CAFEF_TIME_RE = re.compile(
    r'<span[^>]*class=["\'][^"\']*timeTitle[^"\']*["\'][^>]*>(.*?)</span>',
    flags=re.IGNORECASE | re.DOTALL,
)
_CAFEF_LINK_RE = re.compile(
    r'<a[^>]*href=["\']([^"\']+)["\'][^>]*>(.*?)</a>',
    flags=re.IGNORECASE | re.DOTALL,
)
_TAG_RE = re.compile(r"<[^>]+>")
_CAFEF_DMY_RE = re.compile(r"^(\d{2})/(\d{2})/(\d{4})")


def _normalize_text(text: str) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", text)).strip()


def _normalize_ticker(value: Any, *, field_name: str = "ticker") -> str:
    if not isinstance(value, str):
        raise ContractViolationError(f"{field_name} must be a non-empty string.")
    cleaned = value.strip().upper()
    if not cleaned:
        raise ContractViolationError(f"{field_name} cannot be blank.")
    return cleaned


def _normalize_exchange(value: Any) -> str:
    if not isinstance(value, str):
        raise ContractViolationError("exchange must be a non-empty string.")
    cleaned = value.strip().upper()
    if not cleaned:
        raise ContractViolationError("exchange cannot be blank.")
    return _EXCHANGE_ALIASES.get(cleaned, cleaned)


def _parse_required_date(value: Any, *, field_name: str = "delisting_date") -> date:
    if value is None:
        raise ContractViolationError(f"{field_name} cannot be null.")
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        stripped = value.strip()
        if not stripped:
            raise ContractViolationError(f"{field_name} cannot be empty.")
        candidate = stripped[:10]
        try:
            return date.fromisoformat(candidate)
        except ValueError as exc:
            raise ContractViolationError(
                f"Invalid {field_name} value {value!r}; expected ISO YYYY-MM-DD."
            ) from exc
    raise ContractViolationError(
        f"Unsupported {field_name} type {type(value).__name__!r}."
    )


def _normalize_hint(hint: str | None) -> str | None:
    if hint is None:
        return None
    cleaned = _normalize_text(hint).upper().replace(" ", "_")
    if not cleaned:
        return None
    return _HINT_ALIASES.get(cleaned)


def is_non_corporate_financial_issuer(company_name: str | None) -> bool:
    """Return True when the issuer's company name indicates bank/insurer/securities."""
    if not company_name:
        return False
    normalized = _normalize_text(company_name)
    return bool(_NON_CORPORATE_NAME_RE.search(normalized))


def classify_delisting_reason(
    reason_text: str | None,
    *,
    event_type_hint: str | None = None,
) -> str:
    """Classify a Vietnamese/English delisting disclosure strictly into 5 categories.

    Categories:
        - ``FORCED_DELISTING``: distress/regulatory forced delisting (Decree 155/2020 Art. 120)
        - ``BOARD_TRANSFER``: lateral or upward exchange transfer (HOSE <-> HNX, UPCOM -> HOSE/HNX)
        - ``MERGER_OR_RESTRUCTURE``: corporate merger, consolidation, or split
        - ``VOLUNTARY_OR_STATUS_CHANGE``: voluntary delisting or public-company status cancellation
          without distress violation/loss grounds
        - ``UNKNOWN``: missing or unclassifiable reason text (never inflated into forced)
    """
    normalized = _normalize_text(reason_text) if isinstance(reason_text, str) else ""
    hint_category = _normalize_hint(event_type_hint)

    if normalized:
        # 1. Board transfers and corporate mergers/consolidations MUST NEVER be
        #    classified as FORCED_DELISTING (even if HNX statutory notices title a
        #    merger "hủy bỏ niêm yết bắt buộc do hợp nhất").
        if _BOARD_TRANSFER_RE.search(normalized):
            return "BOARD_TRANSFER"
        without_consolidated_fs = _CONSOLIDATED_FS_RE.sub(" ", normalized)
        if _MERGER_OR_RESTRUCTURE_RE.search(without_consolidated_fs):
            return "MERGER_OR_RESTRUCTURE"

        # 2. Explicit voluntary delisting MUST NEVER be classified as FORCED_DELISTING.
        if _VOLUNTARY_EXPLICIT_RE.search(normalized):
            return "VOLUNTARY_OR_STATUS_CHANGE"

        has_distress_cause = bool(_FORCED_DISTRESS_CAUSE_RE.search(normalized))
        has_public_status_change = bool(_PUBLIC_STATUS_CHANGE_RE.search(normalized))

        # 3. Public-company status cancellation (<100 shareholders / charter capital
        #    < 30B VND / SSC status cancellation) is VOLUNTARY_OR_STATUS_CHANGE when
        #    NO explicit distress cause (3-year loss, negative equity, audit refusal,
        #    serious CBTT violation, bankruptcy) is cited.
        if has_public_status_change and not has_distress_cause:
            return "VOLUNTARY_OR_STATUS_CHANGE"

        if has_distress_cause:
            return "FORCED_DELISTING"

        # 4. Strip pure risk-warning clauses before checking explicit mandatory delisting
        #    phrasing so "nguy cơ bị hủy niêm yết" alone does not masquerade as an actual
        #    forced delisting decision. However, an official pre-delisting statutory notice
        #    ("có khả năng bị hủy bỏ niêm yết") paired with an actual delisting execution
        #    notice ("ngày hủy niêm yết cổ phiếu" / "quyết định hủy niêm yết") IS a
        #    two-step HNX/HOSE forced delisting proceeding.
        stripped_warnings = _WARNING_ONLY_DELIST_RE.sub(" ", normalized)
        if _FORCED_EXPLICIT_RE.search(stripped_warnings):
            return "FORCED_DELISTING"
        if _OFFICIAL_PRE_DELIST_WARNING_RE.search(
            normalized
        ) and _ACTUAL_DELIST_EXECUTION_RE.search(normalized):
            return "FORCED_DELISTING"

    if hint_category is not None and hint_category != "UNKNOWN":
        return hint_category
    return "UNKNOWN"


@dataclass(frozen=True, slots=True)
class _NormalizedDelistingRecord:
    ticker: str
    exchange: str
    delisting_date: date
    delisting_year: int
    delisting_category: str
    reason_text: str
    company_name: str | None


def _validate_and_normalize_delistings(
    historical_delistings: pl.DataFrame,
) -> list[_NormalizedDelistingRecord]:
    if not isinstance(historical_delistings, pl.DataFrame):
        raise ContractViolationError("historical_delistings must be a Polars DataFrame.")

    cols = set(historical_delistings.columns)
    base_required = {"ticker", "exchange", "delisting_date"}
    missing_base = sorted(base_required - cols)
    if missing_base:
        raise ContractViolationError(
            f"historical_delistings missing required columns: {missing_base}."
        )
    if "delisting_category" not in cols and "reason_text" not in cols:
        raise ContractViolationError(
            "historical_delistings requires at least one of 'delisting_category' or 'reason_text'."
        )

    has_category = "delisting_category" in cols
    has_reason = "reason_text" in cols
    has_company_name = "company_name" in cols
    allowed_set = set(DELISTING_CATEGORIES)

    records: list[_NormalizedDelistingRecord] = []
    for row in historical_delistings.iter_rows(named=True):
        ticker = _normalize_ticker(row["ticker"], field_name="ticker")
        exchange = _normalize_exchange(row["exchange"])
        delist_dt = _parse_required_date(
            row["delisting_date"], field_name="delisting_date"
        )
        raw_reason = row["reason_text"] if has_reason else None
        reason_str = (
            _normalize_text(raw_reason) if isinstance(raw_reason, str) else ""
        )

        raw_category = row["delisting_category"] if has_category else None
        if raw_category is not None:
            if not isinstance(raw_category, str):
                raise ContractViolationError(
                    "delisting_category must be a string or null."
                )
            cat_upper = raw_category.strip().upper()
            if cat_upper not in allowed_set:
                raise ContractViolationError(
                    f"Invalid delisting_category {raw_category!r}; "
                    f"allowed values are {DELISTING_CATEGORIES}."
                )
            category = cat_upper
        else:
            category = classify_delisting_reason(reason_str or None)

        raw_company = row["company_name"] if has_company_name else None
        company_name = (
            _normalize_text(raw_company)
            if isinstance(raw_company, str) and raw_company.strip()
            else None
        )
        records.append(
            _NormalizedDelistingRecord(
                ticker=ticker,
                exchange=exchange,
                delisting_date=delist_dt,
                delisting_year=delist_dt.year,
                delisting_category=category,
                reason_text=reason_str,
                company_name=company_name,
            )
        )
    return records


def _validate_catalog_tickers(catalog_issuers: pl.DataFrame) -> set[str]:
    if not isinstance(catalog_issuers, pl.DataFrame):
        raise ContractViolationError("catalog_issuers must be a Polars DataFrame.")
    if "ticker" not in catalog_issuers.columns:
        raise ContractViolationError(
            "catalog_issuers missing required column 'ticker'."
        )
    tickers: set[str] = set()
    for val in catalog_issuers["ticker"].to_list():
        tickers.add(_normalize_ticker(val, field_name="catalog_issuers.ticker"))
    return tickers


def _deduplicate_by_ticker_year(
    records: Sequence[_NormalizedDelistingRecord],
) -> list[_NormalizedDelistingRecord]:
    best_by_key: dict[tuple[str, int], _NormalizedDelistingRecord] = {}
    for rec in records:
        key = (rec.ticker, rec.delisting_year)
        existing = best_by_key.get(key)
        if existing is None:
            best_by_key[key] = rec
            continue
        rec_rank = (
            CATEGORY_PRECEDENCE[rec.delisting_category],
            rec.delisting_date,
            rec.exchange,
            rec.reason_text,
        )
        existing_rank = (
            CATEGORY_PRECEDENCE[existing.delisting_category],
            existing.delisting_date,
            existing.exchange,
            existing.reason_text,
        )
        if rec_rank < existing_rank:
            best_by_key[key] = rec
    return sorted(
        best_by_key.values(),
        key=lambda r: (r.delisting_year, r.ticker, r.exchange),
    )


def _compute_v3_cross_check(
    v3_ledger: pl.DataFrame,
    *,
    start_year: int,
    end_year: int,
    external_forced_tickers: set[str],
    external_all_tickers: set[str],
    covered_in_catalog_forced: set[str],
) -> dict[str, Any]:
    if not isinstance(v3_ledger, pl.DataFrame):
        raise ContractViolationError("v3_ledger must be a Polars DataFrame.")
    cols = set(v3_ledger.columns)
    id_col = "ticker" if "ticker" in cols else ("issuer_id" if "issuer_id" in cols else None)
    if id_col is None or "event_type" not in cols or "event_date" not in cols:
        raise ContractViolationError(
            "v3_ledger requires 'event_type', 'event_date', and 'ticker' or 'issuer_id'."
        )

    v3_all_time: set[str] = set()
    v3_in_window: set[str] = set()
    for row in v3_ledger.iter_rows(named=True):
        if str(row["event_type"]).strip().upper() != "FORCED_DELISTING":
            continue
        ticker = _normalize_ticker(row[id_col], field_name=f"v3_ledger.{id_col}")
        ev_date = _parse_required_date(row["event_date"], field_name="v3_ledger.event_date")
        v3_all_time.add(ticker)
        if start_year <= ev_date.year <= end_year:
            v3_in_window.add(ticker)

    overlap_forced = sorted(v3_in_window & external_forced_tickers)
    overlap_any = sorted(v3_in_window & external_all_tickers)
    absent_from_external_forced = sorted(v3_in_window - external_forced_tickers)
    absent_from_external_all = sorted(v3_in_window - external_all_tickers)
    external_in_catalog_not_in_v3 = sorted(covered_in_catalog_forced - v3_in_window)

    return {
        "v3_forced_delisting_all_time_count": len(v3_all_time),
        "v3_forced_delisting_in_window_count": len(v3_in_window),
        "v3_in_window_tickers": sorted(v3_in_window),
        "overlap_with_external_forced_count": len(overlap_forced),
        "overlap_with_external_forced_tickers": overlap_forced,
        "overlap_with_external_any_category_count": len(overlap_any),
        "v3_in_window_absent_from_external_forced_tickers": absent_from_external_forced,
        "v3_in_window_absent_from_external_all_tickers": absent_from_external_all,
        "external_forced_in_catalog_absent_from_v3_tickers": external_in_catalog_not_in_v3,
    }


def _build_model_card_limitation_summary(
    *,
    start_year: int,
    end_year: int,
    catalog_issuer_count: int,
    total_forced: int,
    covered_count: int,
    missing_count: int,
    coverage_rate: float | None,
    omission_rate: float | None,
    unknown_count: int,
    non_corporate_missing_count: int,
) -> str:
    if total_forced == 0 or coverage_rate is None or omission_rate is None:
        return (
            f"Survivorship Bias Audit ({start_year}-{end_year}, following Shumway (1997, "
            f"Journal of Finance)): 0 verified forced-delisted tickers were observed "
            f"in the audit window against the {catalog_issuer_count}-issuer catalog "
            f"({unknown_count} unclassifiable delistings retained separately as UNKNOWN).\n\n"
            f"Kiểm toán thiên lệch sống sót ({start_year}-{end_year}, theo Shumway (1997, "
            f"Journal of Finance)): ghi nhận 0 mã hủy niêm yết bắt buộc trong cửa sổ kiểm toán "
            f"so với danh mục {catalog_issuer_count} doanh nghiệp ({unknown_count} hồ sơ chưa rõ "
            f"lý do được tách riêng ở nhóm UNKNOWN)."
        )

    cov_pct = coverage_rate * 100.0
    omit_pct = omission_rate * 100.0
    non_corp_en = (
        f" (including {non_corporate_missing_count} non-corporate financial "
        f"institution(s) outside the TT200/TT99 corporate accounting scope)"
        if non_corporate_missing_count > 0
        else ""
    )
    non_corp_vi = (
        f" (bao gồm {non_corporate_missing_count} tổ chức tài chính/chứng khoán "
        f"nằm ngoài phạm vi BCTC doanh nghiệp TT200/TT99)"
        if non_corporate_missing_count > 0
        else ""
    )
    en_para = (
        f"Survivorship Bias Disclosure ({start_year}-{end_year}, following Shumway (1997, "
        f"Journal of Finance)): Across {total_forced} verified forced-delisted Vietnam "
        f"equities in {start_year}-{end_year}, FinIntel's {catalog_issuer_count}-issuer "
        f"catalog covers {covered_count}/{total_forced} ({cov_pct:.1f}%) and omits "
        f"{missing_count}/{total_forced} ({omit_pct:.1f}% survivorship omission rate)"
        f"{non_corp_en}. An additional {unknown_count} delisting record(s) without "
        f"explicit public reason disclosures are reported separately as UNKNOWN rather "
        f"than imputed. Because omitted delistings represent extreme tail failures "
        f"absent from surviving financial-statement feeds, empirical distress prevalence "
        f"and tail-risk metrics should be interpreted as lower bounds on full-market distress."
    )
    vi_para = (
        f"Công bố Thiên lệch Sống sót ({start_year}-{end_year}, theo Shumway (1997, "
        f"Journal of Finance)): Trong tổng số {total_forced} mã cổ phiếu bị hủy niêm yết "
        f"bắt buộc đã xác minh giai đoạn {start_year}-{end_year}, danh mục "
        f"{catalog_issuer_count} doanh nghiệp của FinIntel bao phủ {covered_count}/{total_forced} "
        f"({cov_pct:.1f}%) và thiếu {missing_count}/{total_forced} (tỷ lệ bỏ sót "
        f"{omit_pct:.1f}%){non_corp_vi}. Ngoài ra có {unknown_count} bản ghi hủy niêm yết/ĐKGD "
        f"chưa có văn bản công bố lý do cụ thể được tách riêng ở nhóm UNKNOWN (không suy diễn). "
        f"Do các doanh nghiệp đã rời sàn hoàn toàn thường thuộc nhóm rủi ro đuôi nghiêm trọng, "
        f"tỷ lệ distress và hiệu năng dự báo trên danh mục hiện tại cần được hiểu là cận dưới "
        f"so với rủi ro toàn thị trường."
    )
    return f"{en_para}\n\n{vi_para}"


def _safe_rate(numerator: int, denominator: int) -> float | None:
    if denominator <= 0:
        return None
    rate = float(numerator) / float(denominator)
    if not math.isfinite(rate):
        raise ContractViolationError("Computed non-finite survivorship rate.")
    return rate


def reconcile_delisted_universe(
    historical_delistings: pl.DataFrame,
    catalog_issuers: pl.DataFrame,
    *,
    start_year: int = 2018,
    end_year: int = 2025,
    v3_ledger: pl.DataFrame | None = None,
) -> dict[str, Any]:
    """Reconcile historical public delistings against the FinIntel issuer catalog.

    Fail-closed on missing columns, null/unparseable dates, blank tickers or
    exchanges, invalid category strings, or invalid ``start_year > end_year``.
    """
    if (
        isinstance(start_year, bool)
        or isinstance(end_year, bool)
        or not isinstance(start_year, int)
        or not isinstance(end_year, int)
        or start_year > end_year
    ):
        raise ContractViolationError(
            f"Invalid window: start_year ({start_year!r}) must be <= end_year ({end_year!r})."
        )

    normalized_records = _validate_and_normalize_delistings(historical_delistings)
    catalog_set = _validate_catalog_tickers(catalog_issuers)

    in_window = [
        rec for rec in normalized_records if start_year <= rec.delisting_year <= end_year
    ]
    deduped = _deduplicate_by_ticker_year(in_window)

    category_counts: dict[str, int] = {cat: 0 for cat in DELISTING_CATEGORIES}
    for rec in deduped:
        category_counts[rec.delisting_category] += 1

    forced_records = [
        rec for rec in deduped if rec.delisting_category == "FORCED_DELISTING"
    ]
    forced_tickers_set = {rec.ticker for rec in forced_records}
    forced_tickers_sorted = sorted(forced_tickers_set)
    covered_tickers = sorted(t for t in forced_tickers_sorted if t in catalog_set)
    missing_tickers = sorted(t for t in forced_tickers_sorted if t not in catalog_set)

    company_name_by_ticker: dict[str, str] = {}
    for rec in forced_records:
        if rec.company_name and rec.ticker not in company_name_by_ticker:
            company_name_by_ticker[rec.ticker] = rec.company_name

    non_corp_missing = sorted(
        t
        for t in missing_tickers
        if is_non_corporate_financial_issuer(company_name_by_ticker.get(t))
    )
    non_corp_forced_all = {
        t
        for t in forced_tickers_sorted
        if is_non_corporate_financial_issuer(company_name_by_ticker.get(t))
    }
    corp_forced_total = len(forced_tickers_set - non_corp_forced_all)
    corp_missing_count = len(set(missing_tickers) - set(non_corp_missing))

    total_forced = len(forced_tickers_sorted)
    coverage_rate = _safe_rate(len(covered_tickers), total_forced)
    omission_rate = _safe_rate(len(missing_tickers), total_forced)
    corp_omission_rate = _safe_rate(corp_missing_count, corp_forced_total)

    by_year_groups: dict[int, set[str]] = {}
    by_exchange_groups: dict[str, set[str]] = {}
    for rec in forced_records:
        by_year_groups.setdefault(rec.delisting_year, set()).add(rec.ticker)
        by_exchange_groups.setdefault(rec.exchange, set()).add(rec.ticker)

    by_year: dict[str, dict[str, Any]] = {}
    for year in sorted(by_year_groups):
        tickers_y = sorted(by_year_groups[year])
        missing_y = [t for t in tickers_y if t not in catalog_set]
        covered_y = len(tickers_y) - len(missing_y)
        by_year[str(year)] = {
            "total_forced": len(tickers_y),
            "covered": covered_y,
            "missing": len(missing_y),
            "missing_tickers": missing_y,
        }

    by_exchange: dict[str, dict[str, Any]] = {}
    for ex in sorted(by_exchange_groups):
        tickers_ex = sorted(by_exchange_groups[ex])
        missing_ex = [t for t in tickers_ex if t not in catalog_set]
        covered_ex = len(tickers_ex) - len(missing_ex)
        by_exchange[ex] = {
            "total_forced": len(tickers_ex),
            "covered": covered_ex,
            "missing": len(missing_ex),
            "missing_tickers": missing_ex,
        }

    non_forced_by_cat: dict[str, dict[str, Any]] = {}
    non_forced_total = 0
    for cat in NON_FORCED_CATEGORIES:
        cat_rows = [rec for rec in deduped if rec.delisting_category == cat]
        non_forced_total += len(cat_rows)
        non_forced_by_cat[cat] = {
            "count": len(cat_rows),
            "tickers": sorted({rec.ticker for rec in cat_rows}),
        }

    v3_cross_check: dict[str, Any] | None = None
    if v3_ledger is not None:
        v3_cross_check = _compute_v3_cross_check(
            v3_ledger,
            start_year=start_year,
            end_year=end_year,
            external_forced_tickers=forced_tickers_set,
            external_all_tickers={rec.ticker for rec in deduped},
            covered_in_catalog_forced=set(covered_tickers),
        )

    limitation_summary = _build_model_card_limitation_summary(
        start_year=start_year,
        end_year=end_year,
        catalog_issuer_count=len(catalog_set),
        total_forced=total_forced,
        covered_count=len(covered_tickers),
        missing_count=len(missing_tickers),
        coverage_rate=coverage_rate,
        omission_rate=omission_rate,
        unknown_count=category_counts["UNKNOWN"],
        non_corporate_missing_count=len(non_corp_missing),
    )

    return {
        "window": {"start_year": start_year, "end_year": end_year},
        "catalog_issuer_count": len(catalog_set),
        "total_delisting_records_in_window": len(deduped),
        "category_counts": category_counts,
        "forced_delisting_summary": {
            "total_forced_delisted_tickers": total_forced,
            "covered_in_catalog_count": len(covered_tickers),
            "covered_in_catalog_tickers": covered_tickers,
            "missing_from_catalog_count": len(missing_tickers),
            "missing_delisted_tickers": missing_tickers,
            "catalog_coverage_rate": coverage_rate,
            "survivorship_omission_rate": omission_rate,
            "non_corporate_missing_forced_tickers": non_corp_missing,
            "corporate_only_forced_total": corp_forced_total,
            "corporate_only_missing_forced_count": corp_missing_count,
            "corporate_only_omission_rate": corp_omission_rate,
            "by_year": by_year,
            "by_exchange": by_exchange,
        },
        "non_forced_excluded_summary": {
            "total_non_forced_records": non_forced_total,
            "by_category": non_forced_by_cat,
        },
        "v3_ledger_cross_check": v3_cross_check,
        "model_card_limitation_summary": limitation_summary,
    }


# =============================================================================
# Polite SSRF-Safe Public HTTPS Collector + Raw SHA-256 Receipts
# =============================================================================


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Block HTTP redirects so the SSRF host allowlist cannot be bypassed."""

    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: Any,
        code: int,
        msg: str,
        headers: HTTPMessage,
        newurl: str,
    ) -> urllib.request.Request | None:
        raise ContractViolationError(
            f"HTTP redirect ({code}) blocked by SSRF policy for {req.full_url!r}."
        )


def validate_survivorship_url(url: str) -> str:
    """Enforce HTTPS, port 443, no credentials, and explicit public host allowlist."""
    if not isinstance(url, str) or not url.strip() or any(ch.isspace() for ch in url):
        raise ContractViolationError("Survivorship source URL must be a valid HTTPS URL.")
    parsed = urlsplit(url)
    if parsed.scheme.lower() != "https":
        raise ContractViolationError("Survivorship source URL must use the HTTPS scheme.")
    if parsed.username is not None or parsed.password is not None:
        raise ContractViolationError(
            "Survivorship source URL cannot include embedded credentials."
        )
    host = (parsed.hostname or "").lower()
    if host not in SURVIVORSHIP_ALLOWED_HOSTS:
        raise ContractViolationError(
            f"Host {host!r} is not in the survivorship HTTPS allowlist."
        )
    if parsed.port not in (None, 443):
        raise ContractViolationError(
            "Survivorship source URL must use standard HTTPS port 443."
        )
    return url


def _guard_receipts_dir(receipts_dir: Path) -> Path:
    resolved = receipts_dir.resolve()
    parts_lower = [p.lower() for p in resolved.parts]
    for idx, part in enumerate(parts_lower):
        if part == "universe_600_800" and idx + 1 < len(parts_lower):
            child = parts_lower[idx + 1]
            if child.startswith("raw"):
                raise ContractViolationError(
                    f"Refusing to write survivorship receipts inside immutable raw archive: {resolved}"
                )
    return resolved


@dataclass(frozen=True, slots=True)
class RawHttpReceipt:
    receipt_file: str
    source_url: str
    fetched_at_utc: str
    http_status: int
    payload_sha256: str
    byte_length: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "receipt_file": self.receipt_file,
            "source_url": self.source_url,
            "fetched_at_utc": self.fetched_at_utc,
            "http_status": self.http_status,
            "payload_sha256": self.payload_sha256,
            "byte_length": self.byte_length,
        }


class PoliteReceiptHttpClient:
    """Rate-limited, SSRF-safe HTTPS client persisting raw bytes + SHA-256 receipts."""

    def __init__(
        self,
        raw_receipts_dir: Path,
        *,
        min_interval_seconds: float = DEFAULT_MIN_INTERVAL_SECONDS,
        timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
        max_bytes: int = MAX_RESPONSE_BYTES,
        max_retries: int = DEFAULT_MAX_RETRIES,
        reuse_existing_receipts: bool = False,
        sleeper: Callable[[float], None] | None = None,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self.raw_receipts_dir = _guard_receipts_dir(raw_receipts_dir)
        self.raw_receipts_dir.mkdir(parents=True, exist_ok=True)
        self.min_interval_seconds = max(0.0, float(min_interval_seconds))
        self.timeout_seconds = float(timeout_seconds)
        self.max_bytes = int(max_bytes)
        self.max_retries = max(0, int(max_retries))
        self.reuse_existing_receipts = bool(reuse_existing_receipts)
        self._sleeper = sleeper if sleeper is not None else time.sleep
        self._clock = clock if clock is not None else time.monotonic
        self._last_host_call: dict[str, float] = {}
        self.receipts: list[RawHttpReceipt] = []
        self.fetch_errors: list[dict[str, str]] = []
        self._ssl_ctx = ssl.create_default_context()
        self._opener = urllib.request.build_opener(
            _NoRedirectHandler(),
            urllib.request.HTTPSHandler(context=self._ssl_ctx),
        )

    def _throttle(self, host: str) -> None:
        now = self._clock()
        last = self._last_host_call.get(host)
        if last is not None:
            wait = self.min_interval_seconds - (now - last)
            if wait > 0.0:
                self._sleeper(wait)
        self._last_host_call[host] = self._clock()

    def fetch_and_record(
        self,
        url: str,
        receipt_rel_path: str,
        *,
        extra_headers: Mapping[str, str] | None = None,
    ) -> tuple[int, bytes, RawHttpReceipt]:
        validated = validate_survivorship_url(url)
        target = (self.raw_receipts_dir / receipt_rel_path).resolve()
        if not target.is_relative_to(self.raw_receipts_dir):
            raise ContractViolationError(
                f"Receipt path escapes raw_receipts_dir: {receipt_rel_path!r}"
            )
        if self.reuse_existing_receipts and target.is_file() and target.stat().st_size > 0:
            cached_bytes = target.read_bytes()
            cached_receipt = RawHttpReceipt(
                receipt_file=receipt_rel_path.replace("\\", "/"),
                source_url=validated,
                fetched_at_utc=datetime.fromtimestamp(
                    target.stat().st_mtime, tz=UTC
                ).isoformat().replace("+00:00", "Z"),
                http_status=200,
                payload_sha256=hashlib.sha256(cached_bytes).hexdigest(),
                byte_length=len(cached_bytes),
            )
            self.receipts.append(cached_receipt)
            return 200, cached_bytes, cached_receipt

        host = (urlsplit(validated).hostname or "").lower()
        headers = {
            "User-Agent": DEFAULT_USER_AGENT,
            "Accept": "application/json, text/html, */*;q=0.8",
        }
        if extra_headers:
            headers.update(extra_headers)

        last_exc: Exception | None = None
        status = 0
        payload = b""
        for attempt in range(self.max_retries + 1):
            self._throttle(host)
            request = urllib.request.Request(validated, headers=headers, method="GET")
            try:
                with self._opener.open(request, timeout=self.timeout_seconds) as resp:
                    status = int(getattr(resp, "status", 200))
                    chunks: list[bytes] = []
                    total = 0
                    while True:
                        chunk = resp.read(65536)
                        if not chunk:
                            break
                        total += len(chunk)
                        if total > self.max_bytes:
                            raise ContractViolationError(
                                f"Payload exceeds {self.max_bytes} bytes for {validated}."
                            )
                        chunks.append(chunk)
                    payload = b"".join(chunks)
                    last_exc = None
                    break
            except urllib.error.HTTPError as exc:
                status = int(exc.code)
                payload = exc.read(65536) if exc.fp is not None else b""
                if status in RETRYABLE_HTTP_STATUSES and attempt < self.max_retries:
                    self._sleeper(min(5.0, 0.75 * (2**attempt)))
                    continue
                last_exc = None
                break
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                last_exc = exc
                if attempt < self.max_retries:
                    self._sleeper(min(5.0, 0.75 * (2**attempt)))
                    continue
                raise

        if last_exc is not None:
            raise last_exc

        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(payload)

        receipt = RawHttpReceipt(
            receipt_file=receipt_rel_path.replace("\\", "/"),
            source_url=validated,
            fetched_at_utc=datetime.now(UTC).isoformat().replace("+00:00", "Z"),
            http_status=status,
            payload_sha256=hashlib.sha256(payload).hexdigest(),
            byte_length=len(payload),
        )
        self.receipts.append(receipt)
        return status, payload, receipt

    def write_manifest(self) -> Path:
        manifest_path = self.raw_receipts_dir / "receipts_manifest.json"
        manifest = {
            "receipt_count": len(self.receipts),
            "fetch_error_count": len(self.fetch_errors),
            "generated_at_utc": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
            "receipts": [r.to_dict() for r in self.receipts],
            "fetch_errors": list(self.fetch_errors),
        }
        manifest_path.write_text(
            json.dumps(manifest, indent=2, ensure_ascii=False, allow_nan=False),
            encoding="utf-8",
        )
        return manifest_path


def _is_other_ticker_headline(title: str, ticker: str) -> bool:
    """Return True when a headline explicitly opens with other ticker(s) and omits ticker."""
    ticker_upper = ticker.strip().upper()
    if not ticker_upper:
        return False
    match = _OTHER_TICKER_PREFIX_RE.match(title.strip())
    if not match:
        return False
    return re.search(rf"\b{re.escape(ticker_upper)}\b", title.upper()) is None


def _parse_cafef_page_with_bounds(
    html_bytes: bytes,
    *,
    window_start: date,
    window_end: date,
    ticker: str | None = None,
) -> tuple[list[str], date | None, int]:
    """Parse relevant CafeF headlines in window plus oldest seen date & total item count."""
    text = html_bytes.decode("utf-8", errors="replace")
    headlines: list[str] = []
    oldest_date: date | None = None
    li_items = _CAFEF_LI_RE.findall(text)
    for li_html in li_items:
        time_match = _CAFEF_TIME_RE.search(li_html)
        link_match = _CAFEF_LINK_RE.search(li_html)
        item_dt: date | None = None
        if time_match:
            dmy = _CAFEF_DMY_RE.match(_normalize_text(unescape(time_match.group(1))))
            if dmy:
                try:
                    item_dt = date(int(dmy.group(3)), int(dmy.group(2)), int(dmy.group(1)))
                except ValueError:
                    item_dt = None
                if item_dt is not None and (oldest_date is None or item_dt < oldest_date):
                    oldest_date = item_dt
        if not link_match:
            continue
        title = _normalize_text(unescape(_TAG_RE.sub(" ", link_match.group(2))))
        if not title or not _DELISTING_RELEVANT_HEADLINE_RE.search(title):
            continue
        if ticker is not None and _is_other_ticker_headline(title, ticker):
            continue
        if item_dt is not None and not (window_start <= item_dt <= window_end):
            continue
        headlines.append(title)
    return headlines, oldest_date, len(li_items)


def _parse_cafef_headlines_in_window(
    html_bytes: bytes,
    *,
    window_start: date,
    window_end: date,
    ticker: str | None = None,
) -> list[str]:
    headlines, _oldest, _count = _parse_cafef_page_with_bounds(
        html_bytes, window_start=window_start, window_end=window_end, ticker=ticker
    )
    return headlines


def _load_archived_regulatory_headlines(
    raw_regulatory_dir: Path,
    ticker: str,
    *,
    window_start: date,
    window_end: date,
) -> list[str]:
    """Read-only scan of archived Vietcap/CafeF raw regulatory files for one ticker."""
    headlines: list[str] = []
    seen: set[str] = set()

    for vc_sub, vc_glob in (
        ("vietcap_iq", f"{ticker}_news_p*.json"),
        ("vietcap", f"{ticker}__*.json"),
    ):
        vietcap_dir = raw_regulatory_dir / vc_sub
        if not vietcap_dir.is_dir():
            continue
        for path in sorted(vietcap_dir.glob(vc_glob)):
            try:
                doc = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            data = doc.get("data") if isinstance(doc, dict) else None
            items = (
                data.get("content", [])
                if isinstance(data, dict)
                else (data if isinstance(data, list) else [])
            )
            for item in items:
                if not isinstance(item, dict):
                    continue
                pub_raw = str(item.get("publicDate") or "")[:10]
                if len(pub_raw) == 10:
                    try:
                        pub_dt = date.fromisoformat(pub_raw)
                    except ValueError:
                        pub_dt = None
                    if pub_dt is not None and not (window_start <= pub_dt <= window_end):
                        continue
                title = _normalize_text(str(item.get("newsTitle") or ""))
                if title and _DELISTING_RELEVANT_HEADLINE_RE.search(title) and title not in seen:
                    seen.add(title)
                    headlines.append(title)

    for cf_sub, cf_glob in (
        ("cafef_events", f"{ticker}_events_p*.html"),
        ("cafef", f"{ticker}__*.html"),
    ):
        cafef_dir = raw_regulatory_dir / cf_sub
        if not cafef_dir.is_dir():
            continue
        for path in sorted(cafef_dir.glob(cf_glob)):
            try:
                raw_bytes = path.read_bytes()
            except OSError:
                continue
            for title in _parse_cafef_headlines_in_window(
                raw_bytes,
                window_start=window_start,
                window_end=window_end,
                ticker=ticker,
            ):
                if title not in seen:
                    seen.add(title)
                    headlines.append(title)
    return headlines


def _fetch_hsx_cancellations(
    client: PoliteReceiptHttpClient,
    *,
    start_year: int,
    end_year: int,
) -> dict[tuple[str, int], dict[str, Any]]:
    hsx_headers = {"Origin": "https://www.hsx.vn", "Referer": "https://www.hsx.vn/"}
    records: dict[tuple[str, int], dict[str, Any]] = {}
    for year in range(start_year, end_year + 1):
        page = 1
        while True:
            url = HSX_CANCEL_URL_TEMPLATE.format(page=page, page_size=500, year=year)
            status, payload, receipt = client.fetch_and_record(
                url,
                f"hsx/cancel_{year}_p{page}.json",
                extra_headers=hsx_headers,
            )
            if status != 200:
                break
            doc = json.loads(payload.decode("utf-8"))
            data = doc.get("data") or {}
            items = data.get("list") or []
            for item in items:
                code = str(item.get("code") or "").strip().upper()
                name = _normalize_text(str(item.get("name") or ""))
                if not _EQUITY_CODE_RE.fullmatch(code):
                    continue
                lower_name = name.lower()
                if "trái phiếu" in lower_name or lower_name.startswith("quỹ "):
                    continue
                cancel_ts = item.get("cancelDate")
                if isinstance(cancel_ts, (int, float)):
                    cancel_dt = datetime.fromtimestamp(float(cancel_ts), tz=UTC).date()
                else:
                    cancel_dt = date(year, 1, 1)
                if not (start_year <= cancel_dt.year <= end_year):
                    continue
                key = (code, cancel_dt.year)
                if key not in records or cancel_dt < records[key]["delisting_date"]:
                    records[key] = {
                        "ticker": code,
                        "exchange": "HOSE",
                        "delisting_date": cancel_dt,
                        "company_name": name or None,
                        "source_provider": "hsx_official_api",
                        "source_url": receipt.source_url,
                        "payload_sha256": receipt.payload_sha256,
                    }
            paging = data.get("paging") or {}
            total_pages = int(paging.get("totalPages") or 1)
            if page >= total_pages:
                break
            page += 1
    return records


def _fetch_vndirect_paginated(
    client: PoliteReceiptHttpClient,
    url_template: str,
    receipt_prefix: str,
    *,
    size: int = 1000,
    fmt_kwargs: Mapping[str, Any] | None = None,
) -> tuple[list[dict[str, Any]], str, str]:
    rows: list[dict[str, Any]] = []
    first_url = ""
    first_sha = ""
    page = 1
    extra = dict(fmt_kwargs or {})
    while True:
        url = url_template.format(size=size, page=page, **extra)
        status, payload, receipt = client.fetch_and_record(
            url, f"{receipt_prefix}_p{page}.json"
        )
        if page == 1:
            first_url = receipt.source_url
            first_sha = receipt.payload_sha256
        if status != 200:
            break
        doc = json.loads(payload.decode("utf-8"))
        batch = doc.get("data") or []
        if isinstance(batch, list):
            rows.extend(item for item in batch if isinstance(item, dict))
        total_pages = int(doc.get("totalPages") or 1)
        if page >= total_pages or not batch:
            break
        page += 1
    return rows, first_url, first_sha


def _fetch_vietcap_delisting_headlines(
    client: PoliteReceiptHttpClient,
    ticker: str,
    *,
    window_start: date,
    window_end: date,
    tag: str,
) -> list[str]:
    url = VIETCAP_NEWS_URL_TEMPLATE.format(
        ticker=urllib.parse.quote(ticker, safe=""),
        from_date=window_start.isoformat(),
        to_date=window_end.isoformat(),
        page=0,
        size=50,
    )
    try:
        status, payload, _receipt = client.fetch_and_record(
            url, f"vietcap_news/{ticker}__{tag}.json"
        )
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        client.fetch_errors.append(
            {"source": "vietcap_news", "ticker": ticker, "url": url, "error": str(exc)}
        )
        return []
    if status != 200:
        return []
    try:
        doc = json.loads(payload.decode("utf-8"))
    except ValueError:
        return []
    data = doc.get("data")
    items = (
        data.get("content", [])
        if isinstance(data, dict)
        else (data if isinstance(data, list) else [])
    )
    headlines: list[str] = []
    seen: set[str] = set()
    for item in items:
        if not isinstance(item, dict):
            continue
        title = _normalize_text(str(item.get("newsTitle") or ""))
        if (
            title
            and _DELISTING_RELEVANT_HEADLINE_RE.search(title)
            and not _is_other_ticker_headline(title, ticker)
            and title not in seen
        ):
            seen.add(title)
            headlines.append(title)
    return headlines


def _fetch_cafef_delisting_headlines(
    client: PoliteReceiptHttpClient,
    ticker: str,
    *,
    window_start: date,
    window_end: date,
    tag: str,
    max_pages: int = 4,
) -> list[str]:
    headlines: list[str] = []
    seen: set[str] = set()
    for page in range(1, max_pages + 1):
        url = CAFEF_EVENTS_URL_TEMPLATE.format(
            ticker=urllib.parse.quote(ticker, safe=""),
            page=page,
            page_size=50,
        )
        suffix = f"{ticker}__{tag}.html" if page == 1 else f"{ticker}__{tag}_p{page}.html"
        try:
            status, payload, _receipt = client.fetch_and_record(
                url, f"cafef_events/{suffix}"
            )
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            client.fetch_errors.append(
                {"source": "cafef_events", "ticker": ticker, "url": url, "error": str(exc)}
            )
            break
        if status != 200:
            break
        page_hits, oldest_dt, item_count = _parse_cafef_page_with_bounds(
            payload, window_start=window_start, window_end=window_end, ticker=ticker
        )
        for title in page_hits:
            if title not in seen:
                seen.add(title)
                headlines.append(title)
        if item_count < 25 or oldest_dt is None or oldest_dt < window_start:
            break
        # Stop paginating early once we already have a decisive non-UNKNOWN reason.
        if headlines and classify_delisting_reason(" ; ".join(headlines)) != "UNKNOWN":
            break
    return headlines


def _fetch_vndirect_delisting_headlines(
    client: PoliteReceiptHttpClient,
    ticker: str,
    *,
    window_start: date,
    window_end: date,
    tag: str,
) -> list[str]:
    url = VNDIRECT_NEWS_URL_TEMPLATE.format(
        ticker=urllib.parse.quote(ticker, safe=""),
        from_date=window_start.isoformat(),
        to_date=window_end.isoformat(),
        size=50,
    )
    try:
        status, payload, _receipt = client.fetch_and_record(
            url, f"vndirect_news/{ticker}__{tag}.json"
        )
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        client.fetch_errors.append(
            {"source": "vndirect_news", "ticker": ticker, "url": url, "error": str(exc)}
        )
        return []
    if status != 200:
        return []
    try:
        doc = json.loads(payload.decode("utf-8"))
    except ValueError:
        return []
    items = doc.get("data") or []
    headlines: list[str] = []
    seen: set[str] = set()
    for item in items:
        if not isinstance(item, dict):
            continue
        raw_dt = str(item.get("newsDate") or "")[:10]
        if len(raw_dt) == 10:
            try:
                news_dt = date.fromisoformat(raw_dt)
            except ValueError:
                news_dt = None
            if news_dt is not None and not (window_start <= news_dt <= window_end):
                continue
        title = _normalize_text(str(item.get("newsTitle") or ""))
        if (
            title
            and _DELISTING_RELEVANT_HEADLINE_RE.search(title)
            and not _is_other_ticker_headline(title, ticker)
            and title not in seen
        ):
            seen.add(title)
            headlines.append(title)
    return headlines


def _infer_exchange_from_headlines(headlines: Sequence[str]) -> str | None:
    joined = " | ".join(headlines).lower()
    if re.search(r"sở\s+gdhcm|sở\s+gdck\s+tp\.?hcm|trên\s+(?:sàn\s+)?(?:hose|hsx)|tại\s+(?:hose|hsx)", joined):
        return "HOSE"
    if re.search(r"sở\s+gdck\s+hà\s+nội|trên\s+(?:sàn\s+)?hnx|tại\s+hnx", joined):
        return "HNX"
    return None


def _parse_iso_date_optional(raw: Any) -> date | None:
    if not isinstance(raw, str) or len(raw.strip()) < 10:
        return None
    try:
        return date.fromisoformat(raw.strip()[:10])
    except ValueError:
        return None


def collect_public_vietnam_delistings(
    raw_receipts_dir: Path,
    *,
    start_year: int = 2018,
    end_year: int = 2025,
    raw_regulatory_dir: Path | None = None,
    min_interval_seconds: float = DEFAULT_MIN_INTERVAL_SECONDS,
    reuse_existing_receipts: bool = False,
) -> tuple[pl.DataFrame, Path]:
    """Collect real public Vietnam stock delistings (HOSE/HNX/UPCOM) with raw SHA-256 receipts.

    Sources (all public HTTPS, zero fabrication):
        1. Official HOSE cancellation feed (``api.hsx.vn``) for ``start_year..end_year``.
        2. VNDirect Finfo stocks (``status:delisted`` and ``status:listed`` with
           historical ``delistedDate``) and ``stockAlert`` delisting events
           (``delistedHose``, ``delistedHnx``, ``delistedUpcom``).
        3. Official disclosure headlines from archived ``raw_regulatory_dir`` (read-only)
           and live CafeF / VNDirect / Vietcap public news feeds around each ticker's
           delisting window.
    """
    client = PoliteReceiptHttpClient(
        raw_receipts_dir,
        min_interval_seconds=min_interval_seconds,
        reuse_existing_receipts=reuse_existing_receipts,
    )

    # --- Stage 1: Authoritative delisting roster discovery ---
    hsx_records = _fetch_hsx_cancellations(
        client, start_year=start_year, end_year=end_year
    )
    vnd_delisted, vnd_del_url, vnd_del_sha = _fetch_vndirect_paginated(
        client, VNDIRECT_STOCKS_DELISTED_URL_TEMPLATE, "vndirect/stocks_delisted", size=1000
    )
    vnd_listed, vnd_lst_url, vnd_lst_sha = _fetch_vndirect_paginated(
        client, VNDIRECT_STOCKS_LISTED_URL_TEMPLATE, "vndirect/stocks_listed", size=2500
    )
    vnd_ev_hose, vnd_eh_url, vnd_eh_sha = _fetch_vndirect_paginated(
        client,
        VNDIRECT_EVENTS_URL_TEMPLATE,
        "vndirect/events_delistedHose",
        size=500,
        fmt_kwargs={"event_type": "delistedHose"},
    )
    vnd_ev_hnx, vnd_en_url, vnd_en_sha = _fetch_vndirect_paginated(
        client,
        VNDIRECT_EVENTS_URL_TEMPLATE,
        "vndirect/events_delistedHnx",
        size=500,
        fmt_kwargs={"event_type": "delistedHnx"},
    )
    vnd_ev_upcom, vnd_eu_url, vnd_eu_sha = _fetch_vndirect_paginated(
        client,
        VNDIRECT_EVENTS_URL_TEMPLATE,
        "vndirect/events_delistedUpcom",
        size=500,
        fmt_kwargs={"event_type": "delistedUpcom"},
    )

    # Company metadata lookup across VNDirect stocks.
    company_name_map: dict[str, str] = {}
    for row in vnd_delisted + vnd_listed:
        code = str(row.get("code") or "").strip().upper()
        cname = _normalize_text(str(row.get("companyName") or ""))
        if code and cname and code not in company_name_map:
            company_name_map[code] = cname

    # Candidate dictionary keyed by (ticker, delisting_year, exchange).
    candidates: dict[tuple[str, int, str], dict[str, Any]] = {}

    def _add_candidate(
        ticker: str,
        exchange: str,
        delist_dt: date,
        *,
        company_name: str | None,
        source_provider: str,
        source_url: str,
        payload_sha256: str,
        structural_reason: str | None = None,
    ) -> None:
        if not (start_year <= delist_dt.year <= end_year):
            return
        ex_norm = _normalize_exchange(exchange)
        key = (ticker, delist_dt.year, ex_norm)
        existing = candidates.get(key)
        if existing is None:
            candidates[key] = {
                "ticker": ticker,
                "exchange": ex_norm,
                "delisting_date": delist_dt,
                "company_name": company_name or company_name_map.get(ticker),
                "source_provider": source_provider,
                "source_url": source_url,
                "payload_sha256": payload_sha256,
                "structural_reason": structural_reason,
            }
        else:
            if delist_dt < existing["delisting_date"]:
                existing["delisting_date"] = delist_dt
            if not existing["company_name"] and company_name:
                existing["company_name"] = company_name
            if not existing["structural_reason"] and structural_reason:
                existing["structural_reason"] = structural_reason

    # 1a. Authoritative HOSE official cancellations.
    hsx_by_ticker_year: set[tuple[str, int]] = set()
    for (ticker, yr), rec in hsx_records.items():
        hsx_by_ticker_year.add((ticker, yr))
        _add_candidate(
            ticker,
            "HOSE",
            rec["delisting_date"],
            company_name=rec["company_name"],
            source_provider=rec["source_provider"],
            source_url=rec["source_url"],
            payload_sha256=rec["payload_sha256"],
        )

    # 1b. VNDirect stockAlert delisting events (HOSE/HNX/UPCOM).
    ev_exchange_by_ticker_year: dict[tuple[str, int], str] = {}
    for ev_list, ex_name, prov, url_s, sha_s in (
        (vnd_ev_hose, "HOSE", "vndirect_events_hose", vnd_eh_url, vnd_eh_sha),
        (vnd_ev_hnx, "HNX", "vndirect_events_hnx", vnd_en_url, vnd_en_sha),
        (vnd_ev_upcom, "UPCOM", "vndirect_events_upcom", vnd_eu_url, vnd_eu_sha),
    ):
        for ev in ev_list:
            code = str(ev.get("code") or "").strip().upper()
            if not _EQUITY_CODE_RE.fullmatch(code):
                continue
            dt = _parse_iso_date_optional(ev.get("effectiveDate")) or _parse_iso_date_optional(
                ev.get("disclosureDate")
            )
            if dt is None or not (start_year <= dt.year <= end_year):
                continue
            ev_exchange_by_ticker_year[(code, dt.year)] = ex_name
            _add_candidate(
                code,
                ex_name,
                dt,
                company_name=company_name_map.get(code),
                source_provider=prov,
                source_url=url_s,
                payload_sha256=sha_s,
            )

    # 1c. VNDirect status:delisted stocks in [start_year, end_year].
    post_window_upcom_check: list[tuple[str, date, str | None]] = []
    for row in vnd_delisted:
        code = str(row.get("code") or "").strip().upper()
        if not _EQUITY_CODE_RE.fullmatch(code):
            continue
        floor = str(row.get("floor") or "").strip().upper()
        delisted_opt = _parse_iso_date_optional(row.get("delistedDate"))
        listed_opt = _parse_iso_date_optional(row.get("listedDate"))
        cname_opt: str | None = _normalize_text(str(row.get("companyName") or "")) or None
        if delisted_opt is not None and start_year <= delisted_opt.year <= end_year:
            _add_candidate(
                code,
                floor or "UPCOM",
                delisted_opt,
                company_name=cname_opt,
                source_provider="vndirect_stocks_delisted",
                source_url=vnd_del_url,
                payload_sha256=vnd_del_sha,
            )
        # Catch stocks delisted from UPCOM AFTER end_year whose UPCOM listedDate
        # fell in [start_year, end_year] (e.g., 2018-2025 HOSE/HNX forced delisting
        # moved to UPCOM and later removed from UPCOM in 2026!).
        if (
            floor == "UPCOM"
            and delisted_opt is not None
            and delisted_opt.year > end_year
            and listed_opt is not None
            and start_year <= listed_opt.year <= end_year
            and (code, listed_opt.year) not in hsx_by_ticker_year
            and (code, listed_opt.year) not in ev_exchange_by_ticker_year
        ):
            post_window_upcom_check.append((code, listed_opt, cname_opt))

    # 1d. VNDirect status:listed stocks with historical delistedDate in [start_year, end_year].
    for row in vnd_listed:
        code = str(row.get("code") or "").strip().upper()
        if not _EQUITY_CODE_RE.fullmatch(code):
            continue
        current_floor = str(row.get("floor") or "").strip().upper()
        listed_delist_dt = _parse_iso_date_optional(row.get("delistedDate"))
        listed_start_dt = _parse_iso_date_optional(row.get("listedDate"))
        listed_cname: str | None = (
            _normalize_text(str(row.get("companyName") or "")) or None
        )
        if listed_delist_dt is None or not (start_year <= listed_delist_dt.year <= end_year):
            continue
        # Stocks currently listed on HOSE or HNX whose delistedDate is within 60 days
        # before their new listing date transferred boards upward/laterally. Attach
        # this verified board-transfer reason even if delistedUpcom/delistedHnx already
        # created the candidate so we never misclassify or redundantly scrape it.
        if (
            current_floor in {"HOSE", "HNX"}
            and listed_start_dt is not None
            and 0 <= (listed_start_dt - listed_delist_dt).days <= 60
        ):
            transfer_reason = (
                f"Chuyển sàn niêm yết sang {current_floor} "
                f"(delistedDate={listed_delist_dt.isoformat()}, "
                f"listedDate={listed_start_dt.isoformat()})"
            )
            matched_existing = False
            for existing_key, existing_cand in candidates.items():
                if existing_key[0] == code and existing_key[1] == listed_delist_dt.year:
                    existing_cand["structural_reason"] = transfer_reason
                    matched_existing = True
            if not matched_existing:
                orig_ex = "UPCOM" if current_floor == "HNX" else "UPCOM_OR_HNX"
                _add_candidate(
                    code,
                    orig_ex,
                    listed_delist_dt,
                    company_name=listed_cname,
                    source_provider="vndirect_stocks_listed_transfer",
                    source_url=vnd_lst_url,
                    payload_sha256=vnd_lst_sha,
                    structural_reason=transfer_reason,
                )
            continue

        if (code, listed_delist_dt.year) in hsx_by_ticker_year or (
            code,
            listed_delist_dt.year,
        ) in ev_exchange_by_ticker_year:
            continue
        if current_floor == "UPCOM":
            # Moved down from HOSE or HNX onto UPCOM; exact original exchange will
            # be confirmed from headlines (defaults to HNX since HOSE official API
            # already captured all HOSE cancellations).
            _add_candidate(
                code,
                "HNX",
                listed_delist_dt,
                company_name=listed_cname,
                source_provider="vndirect_stocks_listed_down_to_upcom",
                source_url=vnd_lst_url,
                payload_sha256=vnd_lst_sha,
            )

    # 1e. Check post-window UPCOM delistings (e.g., 2026) whose UPCOM listing started
    # in [start_year, end_year] to ensure no 2018-2021 HNX delistings are missed.
    for code, upcom_listed_dt, upcom_cname in sorted(post_window_upcom_check):
        pre_start = upcom_listed_dt - timedelta(days=90)
        pre_end = upcom_listed_dt + timedelta(days=15)
        pre_headlines = _fetch_cafef_delisting_headlines(
            client,
            code,
            window_start=pre_start,
            window_end=pre_end,
            tag=f"pre_upcom_{upcom_listed_dt.year}",
            max_pages=4,
        )
        if not pre_headlines:
            pre_headlines = _fetch_vndirect_delisting_headlines(
                client,
                code,
                window_start=pre_start,
                window_end=pre_end,
                tag=f"pre_upcom_{upcom_listed_dt.year}",
            )
        joined = " ; ".join(pre_headlines)
        if re.search(r"(?:hủy|huỷ)(?:\s+bỏ)?\s+niêm\s+yết", joined, flags=re.IGNORECASE):
            pre_ex = _infer_exchange_from_headlines(pre_headlines) or "HNX"
            _add_candidate(
                code,
                pre_ex,
                upcom_listed_dt,
                company_name=upcom_cname,
                source_provider="cafef_pre_upcom_recovery",
                source_url=CAFEF_EVENTS_URL_TEMPLATE.format(
                    ticker=code,
                    page=1,
                    page_size=50,
                ),
                payload_sha256="",
            )

    # --- Stage 2: Evidence & Official Disclosure Reason Classification ---
    output_rows: list[dict[str, Any]] = [
        _enrich_candidate_record(
            client,
            candidates[key],
            raw_regulatory_dir=raw_regulatory_dir,
        )
        for key in sorted(candidates)
    ]

    manifest_path = client.write_manifest()
    schema = {
        "ticker": pl.String,
        "exchange": pl.String,
        "delisting_date": pl.Date,
        "delisting_category": pl.String,
        "reason_text": pl.String,
        "company_name": pl.String,
        "source_provider": pl.String,
        "source_url": pl.String,
    }
    delistings_df = pl.DataFrame(output_rows, schema=schema)
    delistings_df.write_parquet(
        client.raw_receipts_dir / "historical_delistings_collected.parquet"
    )
    return delistings_df, manifest_path


def _enrich_candidate_record(
    client: PoliteReceiptHttpClient,
    cand: Mapping[str, Any],
    *,
    raw_regulatory_dir: Path | None,
) -> dict[str, Any]:
    """Gather archived and live public disclosure headlines for one delisting candidate."""
    ticker = str(cand["ticker"])
    exchange = str(cand["exchange"])
    delist_date = cand["delisting_date"]
    if not isinstance(delist_date, date):
        raise ContractViolationError(f"Expected date for delisting_date, got {delist_date!r}")
    structural_reason: str | None = cand["structural_reason"]

    if structural_reason is not None:
        return {
            "ticker": ticker,
            "exchange": exchange,
            "delisting_date": delist_date,
            "delisting_category": classify_delisting_reason(structural_reason),
            "reason_text": structural_reason,
            "company_name": cand["company_name"],
            "source_provider": cand["source_provider"],
            "source_url": cand["source_url"],
        }

    w_start = delist_date - timedelta(days=300)
    w_end = delist_date + timedelta(days=30)
    headlines: list[str] = []
    if raw_regulatory_dir is not None and raw_regulatory_dir.is_dir():
        headlines = _load_archived_regulatory_headlines(
            raw_regulatory_dir,
            ticker,
            window_start=w_start,
            window_end=w_end,
        )

    tag = f"{exchange}_{delist_date.isoformat()}"
    category = classify_delisting_reason(" ; ".join(headlines) if headlines else None)

    # Live public disclosure lookup order: CafeF (fast, full historical pagination) ->
    # VNDirect News (date-filtered) -> Vietcap News (polite fallback for HOSE/HNX only).
    if category == "UNKNOWN":
        for title in _fetch_cafef_delisting_headlines(
            client, ticker, window_start=w_start, window_end=w_end, tag=tag, max_pages=4
        ):
            if title not in headlines:
                headlines.append(title)
        category = classify_delisting_reason(" ; ".join(headlines) if headlines else None)

    if category == "UNKNOWN":
        for title in _fetch_vndirect_delisting_headlines(
            client, ticker, window_start=w_start, window_end=w_end, tag=tag
        ):
            if title not in headlines:
                headlines.append(title)
        category = classify_delisting_reason(" ; ".join(headlines) if headlines else None)

    if category == "UNKNOWN" and exchange in {"HOSE", "HNX"}:
        for title in _fetch_vietcap_delisting_headlines(
            client, ticker, window_start=w_start, window_end=w_end, tag=tag
        ):
            if title not in headlines:
                headlines.append(title)
        category = classify_delisting_reason(" ; ".join(headlines) if headlines else None)

    if cand["source_provider"] == "vndirect_stocks_listed_down_to_upcom":
        inferred_exchange = _infer_exchange_from_headlines(headlines)
        if inferred_exchange is not None:
            exchange = inferred_exchange

    return {
        "ticker": ticker,
        "exchange": exchange,
        "delisting_date": delist_date,
        "delisting_category": category,
        "reason_text": " ; ".join(headlines[:12]) if headlines else "",
        "company_name": cand["company_name"],
        "source_provider": cand["source_provider"],
        "source_url": cand["source_url"],
    }


def _build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Audit historical Vietnam forced-delisting survivorship bias "
            "(2018-2025, Shumway 1997 JF)."
        )
    )
    parser.add_argument(
        "--issuers-path",
        type=Path,
        default=Path("data/universe_600_800/curated/issuers.parquet"),
        help="Path to curated issuers.parquet catalog.",
    )
    parser.add_argument(
        "--v3-ledger-path",
        type=Path,
        default=Path(".superpowers/sdd/ml-v3/sandbox/regulatory_events_600_800_v3.parquet"),
        help="Optional path to V3 regulatory events parquet for cross-check.",
    )
    parser.add_argument(
        "--raw-regulatory-dir",
        type=Path,
        default=Path("data/universe_600_800/raw_regulatory"),
        help="Read-only archived regulatory headlines directory.",
    )
    parser.add_argument(
        "--raw-receipts-dir",
        type=Path,
        default=Path(".superpowers/sdd/ml-v3/sandbox/survivorship_raw"),
        help="Directory where raw HTTP receipts and receipts_manifest.json are saved.",
    )
    parser.add_argument(
        "--input-delistings-parquet",
        type=Path,
        default=None,
        help="Optional pre-collected delistings parquet (skips live HTTP collection).",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path(".superpowers/sdd/ml-v3/sandbox/survivorship_audit_report.json"),
        help="Output JSON report path.",
    )
    parser.add_argument("--start-year", type=int, default=2018)
    parser.add_argument("--end-year", type=int, default=2025)
    parser.add_argument("--min-interval-seconds", type=float, default=DEFAULT_MIN_INTERVAL_SECONDS)
    parser.add_argument(
        "--resume-receipts",
        action="store_true",
        help="Reuse already-saved non-empty raw receipts in --raw-receipts-dir.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _build_arg_parser().parse_args(argv)
    issuers_df = pl.read_parquet(args.issuers_path)
    v3_df = (
        pl.read_parquet(args.v3_ledger_path)
        if args.v3_ledger_path is not None and args.v3_ledger_path.is_file()
        else None
    )

    manifest_path: Path | None = None
    if args.input_delistings_parquet is not None:
        delistings_df = pl.read_parquet(args.input_delistings_parquet)
    else:
        raw_reg = (
            args.raw_regulatory_dir
            if args.raw_regulatory_dir is not None and args.raw_regulatory_dir.is_dir()
            else None
        )
        delistings_df, manifest_path = collect_public_vietnam_delistings(
            args.raw_receipts_dir,
            start_year=args.start_year,
            end_year=args.end_year,
            raw_regulatory_dir=raw_reg,
            min_interval_seconds=args.min_interval_seconds,
            reuse_existing_receipts=args.resume_receipts,
        )

    report = reconcile_delisted_universe(
        delistings_df,
        issuers_df,
        start_year=args.start_year,
        end_year=args.end_year,
        v3_ledger=v3_df,
    )
    if manifest_path is not None:
        report["raw_receipts_manifest_path"] = str(manifest_path)

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False),
        encoding="utf-8",
    )

    forced = report["forced_delisting_summary"]
    print(
        f"[T5.6 Survivorship Audit {args.start_year}-{args.end_year}] "
        f"records_in_window={report['total_delisting_records_in_window']} "
        f"forced_total={forced['total_forced_delisted_tickers']} "
        f"covered={forced['covered_in_catalog_count']} "
        f"missing={forced['missing_from_catalog_count']} "
        f"omission_rate={forced['survivorship_omission_rate']}"
    )
    print(f"Category counts: {report['category_counts']}")
    print(f"Report saved to: {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
