"""Historical Forced-Delisting Survivorship Bias Audit 2018-2025 (Task T5.6 / O4).

Implements the Shumway (1997, *Journal of Finance* 52(1):327-340) survivorship
bias audit for the Vietnam corporate universe:

1. ``classify_delisting_reason``: deterministic Vietnamese/English classifier
   separating ``FORCED_DELISTING`` (Decree 155/2020/ND-CP Art. 120 distress
   grounds) from ``BOARD_TRANSFER``, ``MERGER_OR_RESTRUCTURE``,
   ``VOLUNTARY_OR_STATUS_CHANGE``, and ``UNKNOWN`` (never inflating unknown,
   warning-only, negated, or non-distress exits into forced delistings).
2. ``reconcile_delisted_universe``: fail-closed Polars reconciler following
   Coordinator Ruling R20 — deduplicating ``(ticker, delisting_year)`` for
   record/category counts, canonicalizing one earliest primary-exchange forced
   event per ticker for ``by_year`` / ``by_exchange`` parity, keeping
   ``non_forced_excluded_summary`` strictly disjoint from forced-delisted
   tickers, normalizing ``VN_<TICKER>`` IDs in V3 ledger cross-checks, and
   generating Model Card limitation text citing Shumway (1997 *JF*).
3. ``collect_public_vietnam_delistings`` & CLI: polite, rate-limited, SSRF-safe
   HTTPS collector saving every HTTP 200 raw external payload with SHA-256
   receipts to ``--raw-receipts-dir`` (blocking writes under ``data/``).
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
from html.parser import HTMLParser
from http.client import HTTPMessage
from pathlib import Path, PurePosixPath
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
_EXCHANGE_PRIORITY: Mapping[str, int] = {"HOSE": 0, "HNX": 1, "UPCOM": 2}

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

_PROTECTED_DATA_CHILDREN: frozenset[str] = frozenset(
    {
        "universe_600_800",
        "raw",
        "raw_regulatory",
        "raw_disclosures",
        "curated",
        "lakehouse",
        "metadata",
        "published",
        "regulatory_ledger",
        "market_prices",
    }
)
_IMMUTABLE_DATA_SEGMENTS: frozenset[str] = frozenset(
    {
        "raw",
        "raw_regulatory",
        "raw_disclosures",
        "curated",
        "lakehouse",
        "published",
        "regulatory_ledger",
        "market_prices",
    }
)
_NON_TICKER_PREFIXES: frozenset[str] = frozenset(
    {
        "HOSE",
        "HNX",
        "HSX",
        "UPCOM",
        "VSD",
        "VSDC",
        "SSC",
        "UBCK",
        "UBCKNN",
        "CBTT",
        "BCTC",
        "CTCP",
        "TCT",
        "TNHH",
        "MTV",
        "TB",
        "QD",
        "QĐ",
        "NQ",
        "HDQT",
        "HĐQT",
    }
)

# --- Pre-compiled regexes (Vietnamese NFC + English) ---
_WS_RE = re.compile(r"\s+")
_SAFE_TICKER_RE = re.compile(r"^[A-Z0-9]{2,10}$")
_EQUITY_CODE_RE = re.compile(r"^[A-Z0-9]{3}$")
_CAFEF_DMY_RE = re.compile(r"^(\d{2})/(\d{2})/(\d{4})")
_EXCHANGE_HOSE_RE = re.compile(
    r"sở\s+gdhcm|sở\s+gdck\s+tp\.?hcm|trên\s+(?:sàn\s+)?(?:hose|hsx)|tại\s+(?:hose|hsx)",
    flags=re.IGNORECASE,
)
_EXCHANGE_HNX_RE = re.compile(
    r"sở\s+gdck\s+hà\s+nội|trên\s+(?:sàn\s+)?hnx|tại\s+hnx",
    flags=re.IGNORECASE,
)
_MAIN_BOARD_DELIST_MENTION_RE = re.compile(
    r"(?:hủy|huỷ)(?:\s+bỏ)?\s+niêm\s+yết", flags=re.IGNORECASE
)

# [C1] Explicit lateral/upward board transfer (HOSE <-> HNX, UPCOM -> HOSE/HNX).
# Never matches demotion down to UPCOM.
_BOARD_TRANSFER_EXPLICIT_RE = re.compile(
    r"chuyển\s+(?:sàn(?:\s+(?:niêm\s+yết|giao\s+dịch))?|niêm\s+yết|đăng\s+ký\s+giao\s+dịch|giao\s+dịch)\s+"
    r"(?:cổ\s+phiếu\s+)?(?:từ\s+(?:sàn\s+)?(?:upcom|hnx|hose|hsx)\s+)?(?:sang|lên)\s+(?:sàn\s+)?(?:hose|hsx|hnx)"
    r"|(?:hủy|huỷ)(?:\s+bỏ)?\s+(?:đăng\s+ký\s+giao\s+dịch|đkgd|niêm\s+yết)[^.;]{0,120}"
    r"(?:để|nhằm|do)\s+(?:chuyển\s+sàn(?:\s+(?:niêm\s+yết|giao\s+dịch))?(?:\s+(?:từ\s+(?:sàn\s+)?(?:upcom|hnx|hose|hsx)\s+)?)?"
    r"(?:sang|lên)\s+(?:sàn\s+)?(?:hose|hsx|hnx)"
    r"|niêm\s+yết\s+(?:cổ\s+phiếu\s+)?(?:trên|tại)\s+(?:sàn\s+)?(?:hose|hsx|hnx))"
    r"|chấp\s+thuận\s+niêm\s+yết\s+(?:cổ\s+phiếu\s+)?(?:trên|tại)\s+(?:sàn\s+)?(?:hose|hsx|hnx)"
    r"|\bboard\s+transfer\b|\buplisting\b"
    r"|transfer(?:ring|red)?\s+(?:listing\s+)?(?:from\s+(?:upcom|hnx|hose|hsx)\s+)?to\s+(?:hose|hsx|hnx)",
    flags=re.IGNORECASE,
)
# Bare "chuyển sàn" without an explicit HOSE/HNX target is checked ONLY after
# forced-delisting checks and ONLY when no UPCOM demotion mention is present.
_BOARD_TRANSFER_BARE_RE = re.compile(r"chuyển\s+sàn", flags=re.IGNORECASE)
_UPCOM_DEMOTION_RE = re.compile(
    r"(?:chuyển\s+sàn|chuyển\s+(?:xuống|sang|lên)|xuống\s+sàn)[^.;]{0,50}\bupcom\b",
    flags=re.IGNORECASE,
)

# [C2] Strip consolidated financial statement phrases and subsidiary/branch
# absorptions before evaluating corporate merger/consolidation patterns.
_CONSOLIDATED_FS_RE = re.compile(
    r"(?:bctc|báo\s+cáo\s+tài\s+chính)(?:[^.;]{0,60})?\bhợp\s+nhất(?:\s+(?:công\s+ty|doanh\s+nghiệp))?",
    flags=re.IGNORECASE,
)
_SUBSIDIARY_MERGER_STRIP_RE = re.compile(
    r"sáp\s+nhập\s+(?:công\s+ty\s+(?:con|tnhh(?:\s+mtv)?)|đơn\s+vị\s+trực\s+thuộc|"
    r"chi\s+nhánh|xí\s+nghiệp|nhà\s+máy|phòng\s+ban|trung\s+tâm)[^.;]{0,100}"
    r"|sáp\s+nhập[^.;]{0,80}\bvề\s+[A-Z][A-Z0-9]{1,5}\b",
    flags=re.IGNORECASE,
)
_MERGER_OR_RESTRUCTURE_RE = re.compile(
    r"sáp\s+nhập"
    r"|(?:do(?:\s+(?:việc|thực\s+hiện))?|vì|để|nhằm|về\s+việc|hợp\s+đồng|phương\s+án|"
    r"kế\s+hoạch|công\s+ty|thời\s+điểm|trước\s+khi|sau\s+khi)\s+hợp\s+nhất"
    r"|hợp\s+nhất\s+(?:doanh\s+nghiệp|công\s+ty|ngân\s+hàng|với|thành|vào)"
    r"|chia\s*,?\s*tách\s+(?:doanh\s+nghiệp|công\s+ty)|tách\s+doanh\s+nghiệp"
    r"|hoán\s+đổi\s+cổ\s+(?:phiếu|phần)[^.;]{0,60}(?:hợp\s+nhất|sáp\s+nhập)"
    r"|\bmerger\b|\bmerged\s+into\b|\bcorporate\s+consolidation\b|\bamalgamation\b|\bdemerger\b",
    flags=re.IGNORECASE,
)

# [I2] Voluntary delisting and SSC public-company status cancellation.
_VOLUNTARY_EXPLICIT_RE = re.compile(
    r"(?:hủy|huỷ)(?:\s+bỏ)?\s+(?:niêm\s+yết|đăng\s+ký\s+giao\s+dịch|đkgd)\s+(?:cổ\s+phiếu\s+)?tự\s+nguyện"
    r"|tự\s+nguyện\s+(?:xin\s+)?(?:hủy|huỷ)(?:\s+bỏ)?\s+(?:niêm\s+yết|đăng\s+ký\s+giao\s+dịch|đkgd)"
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

# [I2] Distress forced-delisting causes (including >= 3 consecutive loss years).
_FORCED_DISTRESS_CAUSE_RE = re.compile(
    r"(?:thua\s+lỗ|lỗ)[^.;]{0,50}(?:[3-9]|\d{2,}|ba)\s+năm\s+liên\s+tiếp"
    r"|(?:thua\s+)?lỗ\s+(?:liên\s+tiếp\s+)?(?:[3-9]|\d{2,})\s+năm"
    r"|lỗ\s+(?:lũy|luỹ)\s+kế\s+(?:vượt|lớn\s+hơn|vượt\s+quá)[^.;]{0,40}vốn\s+điều\s+lệ"
    r"|vốn\s+chủ\s+sở\s+hữu\s+(?:bị\s+)?âm|âm\s+vốn\s+chủ\s+sở\s+hữu|âm\s+vốn\s+gần"
    r"|(?:ý\s+kiến\s+)?kiểm\s+toán[^.;]{0,50}(?:từ\s+chối|trái\s+ngược)"
    r"|từ\s+chối\s+cho\s+ý\s+kiến|ý\s+kiến\s+kiểm\s+toán\s+trái\s+ngược"
    r"|vi\s+phạm\s+nghiêm\s+trọng\s+(?:nghĩa\s+vụ\s+)?(?:công\s+bố\s+thông\s+tin|\bcbtt\b)"
    r"|chậm\s+nộp\s+(?:báo\s+cáo\s+tài\s+chính|\bbctc\b)[^.;]{0,40}(?:[3-9]|\d{2,}|ba)\s+năm"
    r"|ngừng\s+(?:hoạt\s+động\s+)?(?:sản\s+xuất\s+)?kinh\s+doanh[^.;]{0,40}(?:01|1|một)\s+năm"
    r"|không\s+phát\s+sinh\s+giao\s+dịch\s+trong\s+12\s+tháng"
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
    r"|(?:hủy|huỷ)\s+bỏ\s+bắt\s+buộc\s+niêm\s+yết"
    r"|(?:chính\s+thức\s+|sẽ\s+|đã\s+|quyết\s+định\s+)?bị\s+(?:hủy|huỷ)(?:\s+bỏ)?\s+niêm\s+yết"
    r"|nghị\s+định\s+(?:số\s+)?155/2020[^.;]{0,60}điều\s+120"
    r"|điều\s+120[^.;]{0,60}nghị\s+định\s+(?:số\s+)?155/2020"
    r"|\b(?:forced|mandatory|compulsory)\s+delisting\b",
    flags=re.IGNORECASE,
)

# [I2] Negations and warning-only risk phrases MUST NOT trigger FORCED_DELISTING
# on their own when no actual delisting execution notice accompanies them.
_NEGATED_DELIST_RE = re.compile(
    r"(?:không|chưa|thoát(?:\s+khỏi)?\s+[\"“']?án[\"”']?|tránh(?:\s+khỏi)?)\s+"
    r"(?:bị\s+)?(?:hủy|huỷ)(?:\s+bỏ)?\s+niêm\s+yết(?:\s+bắt\s+buộc)?",
    flags=re.IGNORECASE,
)
_WARNING_PHRASE_RE = re.compile(
    r"(?:cảnh\s+báo|nguy\s+cơ|khả\s+năng|lưu\s+ý|có\s+thể|"
    r"đối\s+mặt\s+(?:với\s+)?(?:nguy\s+cơ|khả\s+năng|việc))"
    r"[^.;]{0,70}(?:bị\s+)?(?:hủy|huỷ)(?:\s+bỏ)?\s+niêm\s+yết(?:\s+bắt\s+buộc)?",
    flags=re.IGNORECASE,
)
_OFFICIAL_PRE_DELIST_WARNING_RE = re.compile(
    r"(?:có\s+|lưu\s+ý\s+)?(?:khả\s+năng|nguy\s+cơ)\s+(?:bị\s+)?(?:hủy|huỷ)(?:\s+bỏ)?\s+niêm\s+yết"
    r"|có\s+thể\s+bị\s+(?:rơi\s+vào\s+diện\s+)?(?:hủy|huỷ)(?:\s+bỏ)?\s+niêm\s+yết"
    r"|yêu\s+cầu[^.;]{0,40}giải\s+trình[^.;]{0,40}(?:hủy|huỷ)(?:\s+bỏ)?\s+niêm\s+yết",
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
    r"|tự\s+nguyện|bắt\s+buộc|thua\s+lỗ\s+\d+\s+năm|lỗ\s+(?:liên\s+tiếp\s+)?\d+\s+năm|lỗ\s+(?:lũy|luỹ)\s+kế"
    r"|vốn\s+chủ\s+sở\s+hữu\s+âm|âm\s+vốn|từ\s+chối\s+cho\s+ý\s+kiến|trái\s+ngược|vi\s+phạm\s+nghiêm\s+trọng"
    r"|phá\s+sản|giải\s+thể|ngừng\s+hoạt\s+động|cơ\s+cấu\s+cổ\s+đông|100\s+cổ\s+đông",
    flags=re.IGNORECASE,
)

_OTHER_TICKER_MULTI_PREFIX_RE = re.compile(
    r"^([A-Z][A-Z0-9]{1,3})(?:\s*(?:,|và|&)\s*([A-Z][A-Z0-9]{1,3}))+(?:\s+|:)"
)
_OTHER_TICKER_SINGLE_PREFIX_RE = re.compile(r"^([A-Z][A-Z0-9]{1,3})\s*:")

# [I1] Date extraction patterns for HNX/HOSE delisting headlines (e.g., VAT 24/12/2021).
_HEADLINE_DELIST_DMY_RE = re.compile(
    r"(?:ngày\s+(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{4}),?\s*(?:ngày\s+)?(?:hủy|huỷ)(?:\s+bỏ)?\s+niêm\s+yết"
    r"|(?:hủy|huỷ)(?:\s+bỏ)?\s+niêm\s+yết[^.;]{0,60}?(?:từ|kể\s+từ|ngày)\s+(?:ngày\s+)?(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{4})"
    r"|(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{4})\s*,\s*(?:ngày\s+)?(?:hủy|huỷ)(?:\s+bỏ)?\s+niêm\s+yết)",
    flags=re.IGNORECASE,
)
_HEADLINE_DELIST_ISO_RE = re.compile(
    r"(?:hủy|huỷ)(?:\s+bỏ)?\s+niêm\s+yết[^.;]{0,60}?(\d{4})-(\d{2})-(\d{2})",
    flags=re.IGNORECASE,
)


def _normalize_text(text: str) -> str:
    return _WS_RE.sub(" ", unicodedata.normalize("NFC", text)).strip()


def _normalize_ticker(value: Any, *, field_name: str = "ticker") -> str:
    if not isinstance(value, str):
        raise ContractViolationError(f"{field_name} must be a non-empty string.")
    cleaned = value.strip().upper()
    if not cleaned:
        raise ContractViolationError(f"{field_name} cannot be blank.")
    return cleaned


def _validate_safe_ticker(ticker: str) -> str:
    cleaned = _normalize_ticker(ticker, field_name="ticker")
    if not _SAFE_TICKER_RE.fullmatch(cleaned):
        raise ContractViolationError(
            f"Unsafe ticker {ticker!r}; expected 2-10 ASCII alphanumeric characters."
        )
    return cleaned


def _normalize_exchange(value: Any) -> str:
    if not isinstance(value, str):
        raise ContractViolationError("exchange must be a non-empty string.")
    cleaned = value.strip().upper()
    if not cleaned:
        raise ContractViolationError("exchange cannot be blank.")
    return _EXCHANGE_ALIASES.get(cleaned, cleaned)


def _parse_required_date(value: Any, *, field_name: str = "delisting_date") -> date:
    """Strictly validate Date, Datetime, ISO YYYY-MM-DD, or full ISO datetime strings."""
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
        try:
            if len(stripped) == 10:
                return date.fromisoformat(stripped)
            iso_candidate = (
                stripped[:-1] + "+00:00"
                if stripped.endswith(("Z", "z"))
                else stripped
            )
            return datetime.fromisoformat(iso_candidate).date()
        except ValueError as exc:
            raise ContractViolationError(
                f"Invalid {field_name} value {value!r}; expected ISO YYYY-MM-DD or ISO datetime."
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
    return bool(_NON_CORPORATE_NAME_RE.search(_normalize_text(company_name)))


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
        - ``UNKNOWN``: missing, warning-only, negated, or unclassifiable text
    """
    normalized = _normalize_text(reason_text) if isinstance(reason_text, str) else ""
    hint_category = _normalize_hint(event_type_hint)

    if normalized:
        # 1. Explicit lateral/upward board transfers (HOSE <-> HNX, UPCOM -> HOSE/HNX)
        #    MUST NEVER be classified as FORCED_DELISTING.
        if _BOARD_TRANSFER_EXPLICIT_RE.search(normalized):
            return "BOARD_TRANSFER"

        # 2. Corporate mergers/consolidations MUST NEVER be classified as FORCED_DELISTING
        #    after stripping routine consolidated FS notices and subsidiary/branch absorptions.
        merger_view = _SUBSIDIARY_MERGER_STRIP_RE.sub(
            " ", _CONSOLIDATED_FS_RE.sub(" ", normalized)
        )
        if _MERGER_OR_RESTRUCTURE_RE.search(merger_view):
            return "MERGER_OR_RESTRUCTURE"

        # 3. Explicit voluntary delisting MUST NEVER be classified as FORCED_DELISTING.
        if _VOLUNTARY_EXPLICIT_RE.search(normalized):
            return "VOLUNTARY_OR_STATUS_CHANGE"

        # 4. Separate negated and warning-only clauses from actual decisions/causes so
        #    standalone warnings ("Cảnh báo nguy cơ hủy niêm yết do thua lỗ 3 năm") and
        #    negations ("không bị hủy niêm yết", "thoát án bị hủy niêm yết") never fire
        #    FORCED_DELISTING without an actual delisting execution notice.
        clauses = [c.strip() for c in normalized.split(";") if c.strip()]
        without_negations_clauses = [_NEGATED_DELIST_RE.sub(" ", c).strip() for c in clauses]
        without_negations = " ; ".join(c for c in without_negations_clauses if c)

        non_warning_clauses = [
            c
            for c in without_negations_clauses
            if c and (not _WARNING_PHRASE_RE.search(c) or _ACTUAL_DELIST_EXECUTION_RE.search(c))
        ]
        non_warning_text = " ; ".join(non_warning_clauses)

        has_actual_execution = bool(_ACTUAL_DELIST_EXECUTION_RE.search(without_negations))
        has_pre_delist_warning = bool(
            _OFFICIAL_PRE_DELIST_WARNING_RE.search(without_negations)
        )
        has_distress_cause = bool(
            _FORCED_DISTRESS_CAUSE_RE.search(non_warning_text)
        ) or (
            has_actual_execution
            and bool(_FORCED_DISTRESS_CAUSE_RE.search(without_negations))
        )
        has_forced_explicit = bool(_FORCED_EXPLICIT_RE.search(non_warning_text))
        has_two_step_forced = has_pre_delist_warning and has_actual_execution
        has_forced_signal = (
            has_distress_cause or has_forced_explicit or has_two_step_forced
        )

        # 5. Public-company status cancellation (<100 shareholders / <30B VND / SSC)
        #    is VOLUNTARY_OR_STATUS_CHANGE when NO explicit distress cause is cited.
        has_public_status_change = bool(_PUBLIC_STATUS_CHANGE_RE.search(normalized))
        if has_public_status_change and not has_distress_cause:
            return "VOLUNTARY_OR_STATUS_CHANGE"

        # 6. Verified forced-delisting decision or distress cause.
        if has_forced_signal:
            return "FORCED_DELISTING"

        # 7. Bare "chuyển sàn" without explicit destination only counts as BOARD_TRANSFER
        #    when neither UPCOM demotion nor forced-delisting evidence is present.
        if _BOARD_TRANSFER_BARE_RE.search(normalized) and not _UPCOM_DEMOTION_RE.search(
            normalized
        ):
            return "BOARD_TRANSFER"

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
        reason_str = _normalize_text(raw_reason) if isinstance(raw_reason, str) else ""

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
            _EXCHANGE_PRIORITY.get(rec.exchange, 3),
            rec.exchange,
            rec.reason_text,
        )
        existing_rank = (
            CATEGORY_PRECEDENCE[existing.delisting_category],
            existing.delisting_date,
            _EXCHANGE_PRIORITY.get(existing.exchange, 3),
            existing.exchange,
            existing.reason_text,
        )
        if rec_rank < existing_rank:
            best_by_key[key] = rec
    return sorted(
        best_by_key.values(),
        key=lambda r: (r.delisting_year, r.ticker, r.exchange),
    )


def _select_canonical_forced_per_ticker(
    forced_records: Sequence[_NormalizedDelistingRecord],
) -> list[_NormalizedDelistingRecord]:
    """Select one canonical forced-delisting event per ticker (Ruling R20).

    Prefers earliest ``delisting_date``, then primary exchange (``HOSE`` < ``HNX``
    < ``UPCOM``), then deterministic alphabetical exchange/reason tie-break.
    """
    best_by_ticker: dict[str, _NormalizedDelistingRecord] = {}
    for rec in forced_records:
        existing = best_by_ticker.get(rec.ticker)
        if existing is None:
            best_by_ticker[rec.ticker] = rec
            continue
        rec_rank = (
            rec.delisting_date,
            _EXCHANGE_PRIORITY.get(rec.exchange, 3),
            rec.exchange,
            rec.reason_text,
        )
        existing_rank = (
            existing.delisting_date,
            _EXCHANGE_PRIORITY.get(existing.exchange, 3),
            existing.exchange,
            existing.reason_text,
        )
        if rec_rank < existing_rank:
            best_by_ticker[rec.ticker] = rec
    return sorted(best_by_ticker.values(), key=lambda r: r.ticker)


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
    id_col = (
        "ticker"
        if "ticker" in cols
        else ("issuer_id" if "issuer_id" in cols else None)
    )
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
        # [I3] Normalize FinIntel canonical VN_<TICKER> issuer_id values cleanly.
        if id_col == "issuer_id" and ticker.startswith("VN_") and len(ticker) > 3:
            ticker = ticker[3:]
        ev_date = _parse_required_date(
            row["event_date"], field_name="v3_ledger.event_date"
        )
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
        f"{non_corp_en}. An additional {unknown_count} non-forced delisting record(s) without "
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
    Enforces Coordinator Ruling R20 so ``by_year`` and ``by_exchange`` sum
    identically to ``total_forced_delisted_tickers`` and
    ``non_forced_excluded_summary`` is strictly disjoint from forced tickers.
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

    forced_records_raw = [
        rec for rec in deduped if rec.delisting_category == "FORCED_DELISTING"
    ]
    canonical_forced = _select_canonical_forced_per_ticker(forced_records_raw)
    forced_tickers_sorted = [rec.ticker for rec in canonical_forced]
    forced_tickers_set = set(forced_tickers_sorted)
    covered_tickers = sorted(t for t in forced_tickers_sorted if t in catalog_set)
    missing_tickers = sorted(t for t in forced_tickers_sorted if t not in catalog_set)

    company_name_by_ticker: dict[str, str] = {}
    for rec in forced_records_raw:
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

    # [C3 / R20] Aggregate by_year and by_exchange from canonical one-event-per-ticker
    # forced records so sums ALWAYS equal total_forced / covered / missing.
    by_year_groups: dict[int, list[str]] = {}
    by_exchange_groups: dict[str, list[str]] = {}
    for rec in canonical_forced:
        by_year_groups.setdefault(rec.delisting_year, []).append(rec.ticker)
        by_exchange_groups.setdefault(rec.exchange, []).append(rec.ticker)

    by_year: dict[str, dict[str, Any]] = {}
    for year in sorted(by_year_groups):
        tickers_y = sorted(by_year_groups[year])
        missing_y = [t for t in tickers_y if t not in catalog_set]
        by_year[str(year)] = {
            "total_forced": len(tickers_y),
            "covered": len(tickers_y) - len(missing_y),
            "missing": len(missing_y),
            "missing_tickers": missing_y,
        }

    by_exchange: dict[str, dict[str, Any]] = {}
    for ex in sorted(by_exchange_groups):
        tickers_ex = sorted(by_exchange_groups[ex])
        missing_ex = [t for t in tickers_ex if t not in catalog_set]
        by_exchange[ex] = {
            "total_forced": len(tickers_ex),
            "covered": len(tickers_ex) - len(missing_ex),
            "missing": len(missing_ex),
            "missing_tickers": missing_ex,
        }

    # [C3 / R20] Disjoint non_forced_excluded_summary: exclude any ticker already
    # counted in forced_tickers_set, and report both record_count and unique_ticker_count.
    non_forced_by_cat: dict[str, dict[str, Any]] = {}
    non_forced_total_records = 0
    non_forced_unique_all: set[str] = set()
    forced_overlap_non_forced_records = 0
    for cat in NON_FORCED_CATEGORIES:
        cat_rows_all = [rec for rec in deduped if rec.delisting_category == cat]
        cat_rows = [rec for rec in cat_rows_all if rec.ticker not in forced_tickers_set]
        forced_overlap_non_forced_records += len(cat_rows_all) - len(cat_rows)
        unique_tickers = sorted({rec.ticker for rec in cat_rows})
        non_forced_total_records += len(cat_rows)
        non_forced_unique_all.update(unique_tickers)
        non_forced_by_cat[cat] = {
            "count": len(unique_tickers),
            "record_count": len(cat_rows),
            "unique_ticker_count": len(unique_tickers),
            "tickers": unique_tickers,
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
        unknown_count=non_forced_by_cat["UNKNOWN"]["record_count"],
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
            "total_non_forced_records": non_forced_total_records,
            "total_non_forced_unique_tickers": len(non_forced_unique_all),
            "forced_tickers_excluded_from_non_forced_count": forced_overlap_non_forced_records,
            "by_category": non_forced_by_cat,
        },
        "v3_ledger_cross_check": v3_cross_check,
        "model_card_limitation_summary": limitation_summary,
    }


# =============================================================================
# Polite SSRF-Safe Public HTTPS Collector + Linear HTMLParser + SHA-256 Receipts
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
    """Enforce HTTPS, port 443, no control chars/credentials, and public host allowlist."""
    if (
        not isinstance(url, str)
        or not url.strip()
        or any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in url)
    ):
        raise ContractViolationError("Survivorship source URL must be a valid HTTPS URL.")
    try:
        parsed = urlsplit(url)
        port = parsed.port
    except ValueError as exc:
        raise ContractViolationError(
            f"Malformed survivorship source URL {url!r}: {exc}"
        ) from exc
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
    if port not in (None, 443):
        raise ContractViolationError(
            "Survivorship source URL must use standard HTTPS port 443."
        )
    return url


def _is_inside_project_data(resolved: Path) -> bool:
    cwd_data = (Path.cwd() / "data").resolve()
    if resolved == cwd_data or resolved.is_relative_to(cwd_data):
        return True
    parts_lower = [p.lower() for p in resolved.parts]
    for idx, part in enumerate(parts_lower):
        if part == "data" and idx + 1 < len(parts_lower):
            if parts_lower[idx + 1] in _PROTECTED_DATA_CHILDREN:
                return True
    return False


def _guard_receipts_dir(receipts_dir: Path) -> Path:
    """Fail-closed guard blocking ALL raw-receipt writes inside data/."""
    resolved = receipts_dir.resolve()
    if _is_inside_project_data(resolved):
        raise ContractViolationError(
            f"Refusing to write raw survivorship receipts inside data/: {resolved}"
        )
    return resolved


def _guard_output_path(
    output_path: Path, *, allow_data_metadata: bool = False
) -> Path:
    """Block writes under data/ unless explicitly opting in for metadata/ only."""
    resolved = output_path.resolve()
    if not _is_inside_project_data(resolved):
        return resolved
    parts_lower = [p.lower() for p in resolved.parts]
    if any(seg in _IMMUTABLE_DATA_SEGMENTS or seg.startswith("raw") for seg in parts_lower):
        raise ContractViolationError(
            f"Refusing to write survivorship output into immutable data directory: {resolved}"
        )
    if allow_data_metadata and "metadata" in parts_lower:
        return resolved
    raise ContractViolationError(
        f"Refusing to write survivorship output inside data/ without --allow-data-metadata: {resolved}"
    )


def _validate_receipt_rel_path(receipt_rel_path: str, base_dir: Path) -> Path:
    if not isinstance(receipt_rel_path, str) or not receipt_rel_path.strip():
        raise ContractViolationError("receipt_rel_path must be a non-empty relative path.")
    posix = PurePosixPath(receipt_rel_path.replace("\\", "/"))
    if posix.is_absolute() or ".." in posix.parts:
        raise ContractViolationError(
            f"Path traversal forbidden in receipt_rel_path: {receipt_rel_path!r}"
        )
    target = (base_dir / Path(*posix.parts)).resolve()
    if not target.is_relative_to(base_dir):
        raise ContractViolationError(
            f"Receipt path escapes raw_receipts_dir: {receipt_rel_path!r}"
        )
    return target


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
    """Rate-limited, SSRF-safe HTTPS client persisting HTTP 200 bytes + SHA-256 receipts."""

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
        self._prior_manifest_status: dict[str, int] = self._load_prior_manifest_statuses()
        self._ssl_ctx = ssl.create_default_context()
        # Disable ambient HTTP proxies so SSRF allowlist cannot be routed through a proxy.
        self._opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}),
            _NoRedirectHandler(),
            urllib.request.HTTPSHandler(context=self._ssl_ctx),
        )

    def _load_prior_manifest_statuses(self) -> dict[str, int]:
        manifest_path = self.raw_receipts_dir / "receipts_manifest.json"
        if not manifest_path.is_file():
            return {}
        try:
            doc = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        statuses: dict[str, int] = {}
        for item in doc.get("receipts", []) if isinstance(doc, dict) else []:
            if isinstance(item, dict) and isinstance(item.get("receipt_file"), str):
                raw_st = item.get("http_status")
                if isinstance(raw_st, int) and not isinstance(raw_st, bool):
                    statuses[item["receipt_file"]] = raw_st
        return statuses

    def _is_reusable_cached_receipt(self, rel_key: str, target: Path) -> bool:
        """Reuse a cached file ONLY when non-empty and not recorded as non-200."""
        if not (self.reuse_existing_receipts and target.is_file() and target.stat().st_size > 0):
            return False
        prior_status = self._prior_manifest_status.get(rel_key)
        if prior_status is not None and prior_status != 200:
            return False
        return True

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
        target = _validate_receipt_rel_path(receipt_rel_path, self.raw_receipts_dir)
        rel_key = receipt_rel_path.replace("\\", "/")

        if self._is_reusable_cached_receipt(rel_key, target):
            cached_bytes = target.read_bytes()
            cached_receipt = RawHttpReceipt(
                receipt_file=rel_key,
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
                try:
                    status = int(exc.code)
                    payload = exc.read(65536) if exc.fp is not None else b""
                finally:
                    exc.close()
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

        # Persist ONLY HTTP 200 payloads to the cacheable receipt path so non-200
        # error bodies can never be replayed as HTTP 200 on --resume-receipts.
        if status == 200:
            saved_rel = rel_key
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(payload)
        else:
            saved_rel = f"_http_errors/{rel_key}"
            err_target = _validate_receipt_rel_path(saved_rel, self.raw_receipts_dir)
            err_target.parent.mkdir(parents=True, exist_ok=True)
            err_target.write_bytes(payload)

        receipt = RawHttpReceipt(
            receipt_file=saved_rel,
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


class _CafeFEventsHTMLParser(HTMLParser):
    """Strictly linear O(N) HTML parser extracting (time_text, link_text) per <li>."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.items: list[tuple[str, str]] = []
        self._in_li = False
        self._in_time = False
        self._in_link = False
        self._time_parts: list[str] = []
        self._link_parts: list[str] = []
        self._got_link = False

    def _flush_li(self) -> None:
        if self._in_li:
            self.items.append(("".join(self._time_parts), "".join(self._link_parts)))
        self._in_li = False
        self._in_time = False
        self._in_link = False
        self._time_parts = []
        self._link_parts = []
        self._got_link = False

    def handle_starttag(
        self, tag: str, attrs: list[tuple[str, str | None]]
    ) -> None:
        tag_l = tag.lower()
        if tag_l == "li":
            if self._in_li:
                self._flush_li()
            self._in_li = True
            return
        if not self._in_li:
            return
        if tag_l == "span":
            attr_map = {k.lower(): (v or "") for k, v in attrs}
            if "timetitle" in attr_map.get("class", "").lower():
                self._in_time = True
        elif tag_l == "a" and not self._got_link:
            self._in_link = True

    def handle_endtag(self, tag: str) -> None:
        tag_l = tag.lower()
        if tag_l == "li":
            self._flush_li()
        elif tag_l == "span" and self._in_time:
            self._in_time = False
        elif tag_l == "a" and self._in_link:
            self._in_link = False
            self._got_link = True

    def handle_data(self, data: str) -> None:
        if self._in_time:
            self._time_parts.append(data)
        elif self._in_link:
            self._link_parts.append(data)

    def close(self) -> None:
        super().close()
        if self._in_li:
            self._flush_li()


def _is_other_ticker_headline(title: str, ticker: str) -> bool:
    """Return True when a headline explicitly opens with other ticker(s) and omits ticker."""
    ticker_upper = ticker.strip().upper()
    if not ticker_upper:
        return False
    stripped = title.strip()
    if re.search(rf"\b{re.escape(ticker_upper)}\b", stripped.upper()) is not None:
        return False
    if _OTHER_TICKER_MULTI_PREFIX_RE.match(stripped):
        return True
    single = _OTHER_TICKER_SINGLE_PREFIX_RE.match(stripped)
    if single and single.group(1) not in _NON_TICKER_PREFIXES:
        return True
    return False


def _parse_cafef_page_with_bounds(
    html_bytes: bytes,
    *,
    window_start: date,
    window_end: date,
    ticker: str | None = None,
) -> tuple[list[str], date | None, int]:
    """Parse relevant CafeF headlines in window via O(N) HTMLParser."""
    parser = _CafeFEventsHTMLParser()
    parser.feed(html_bytes.decode("utf-8", errors="replace"))
    parser.close()

    headlines: list[str] = []
    oldest_date: date | None = None
    for raw_time, raw_link in parser.items:
        item_dt: date | None = None
        if raw_time:
            dmy = _CAFEF_DMY_RE.match(_normalize_text(raw_time))
            if dmy:
                try:
                    item_dt = date(int(dmy.group(3)), int(dmy.group(2)), int(dmy.group(1)))
                except ValueError:
                    item_dt = None
                if item_dt is not None and (oldest_date is None or item_dt < oldest_date):
                    oldest_date = item_dt
        title = _normalize_text(raw_link)
        if not title or not _DELISTING_RELEVANT_HEADLINE_RE.search(title):
            continue
        if ticker is not None and _is_other_ticker_headline(title, ticker):
            continue
        if item_dt is not None and not (window_start <= item_dt <= window_end):
            continue
        headlines.append(title)
    return headlines, oldest_date, len(parser.items)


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


def _extract_delisting_date_from_headlines(
    headlines: Sequence[str],
    *,
    fallback_date: date,
    max_lookback_days: int = 120,
) -> date:
    """Extract the actual exchange delisting date from headlines when present."""
    earliest_ok = fallback_date - timedelta(days=max_lookback_days)
    latest_ok = fallback_date + timedelta(days=10)
    extracted: list[date] = []
    for raw_title in headlines:
        title = _normalize_text(raw_title)
        for m in _HEADLINE_DELIST_DMY_RE.finditer(title):
            groups = [g for g in m.groups() if g is not None]
            if len(groups) == 3:
                try:
                    dt = date(int(groups[2]), int(groups[1]), int(groups[0]))
                except ValueError:
                    continue
                if earliest_ok <= dt <= latest_ok:
                    extracted.append(dt)
        for m in _HEADLINE_DELIST_ISO_RE.finditer(title):
            try:
                dt = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
            except ValueError:
                continue
            if earliest_ok <= dt <= latest_ok:
                extracted.append(dt)
    return min(extracted) if extracted else fallback_date


def _load_archived_regulatory_headlines(
    raw_regulatory_dir: Path,
    ticker: str,
    *,
    window_start: date,
    window_end: date,
) -> list[str]:
    """Read-only scan of archived Vietcap/CafeF raw regulatory files for one ticker."""
    safe_ticker = _validate_safe_ticker(ticker)
    headlines: list[str] = []
    seen: set[str] = set()

    for vc_sub, vc_glob in (
        ("vietcap_iq", f"{safe_ticker}_news_p*.json"),
        ("vietcap", f"{safe_ticker}__*.json"),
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
                if (
                    title
                    and _DELISTING_RELEVANT_HEADLINE_RE.search(title)
                    and not _is_other_ticker_headline(title, safe_ticker)
                    and title not in seen
                ):
                    seen.add(title)
                    headlines.append(title)

    for cf_sub, cf_glob in (
        ("cafef_events", f"{safe_ticker}_events_p*.html"),
        ("cafef", f"{safe_ticker}__*.html"),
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
                ticker=safe_ticker,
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
            try:
                doc = json.loads(payload.decode("utf-8"))
            except ValueError:
                break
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
                if not isinstance(cancel_ts, bool) and isinstance(cancel_ts, (int, float)):
                    cancel_dt = datetime.fromtimestamp(float(cancel_ts), tz=UTC).date()
                else:
                    continue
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
        try:
            doc = json.loads(payload.decode("utf-8"))
        except ValueError:
            break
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
) -> tuple[list[str], str, str]:
    safe_ticker = _validate_safe_ticker(ticker)
    url = VIETCAP_NEWS_URL_TEMPLATE.format(
        ticker=urllib.parse.quote(safe_ticker, safe=""),
        from_date=window_start.isoformat(),
        to_date=window_end.isoformat(),
        page=0,
        size=50,
    )
    try:
        status, payload, receipt = client.fetch_and_record(
            url, f"vietcap_news/{safe_ticker}__{tag}.json"
        )
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        client.fetch_errors.append(
            {"source": "vietcap_news", "ticker": safe_ticker, "url": url, "error": str(exc)}
        )
        return [], url, ""
    if status != 200:
        return [], receipt.source_url, receipt.payload_sha256
    try:
        doc = json.loads(payload.decode("utf-8"))
    except ValueError:
        return [], receipt.source_url, receipt.payload_sha256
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
            and not _is_other_ticker_headline(title, safe_ticker)
            and title not in seen
        ):
            seen.add(title)
            headlines.append(title)
    return headlines, receipt.source_url, receipt.payload_sha256


def _fetch_cafef_delisting_headlines(
    client: PoliteReceiptHttpClient,
    ticker: str,
    *,
    window_start: date,
    window_end: date,
    tag: str,
    max_pages: int = 4,
) -> tuple[list[str], str, str]:
    safe_ticker = _validate_safe_ticker(ticker)
    headlines: list[str] = []
    seen: set[str] = set()
    first_url = ""
    first_sha = ""
    for page in range(1, max_pages + 1):
        url = CAFEF_EVENTS_URL_TEMPLATE.format(
            ticker=urllib.parse.quote(safe_ticker, safe=""),
            page=page,
            page_size=50,
        )
        suffix = (
            f"{safe_ticker}__{tag}.html"
            if page == 1
            else f"{safe_ticker}__{tag}_p{page}.html"
        )
        try:
            status, payload, receipt = client.fetch_and_record(
                url, f"cafef_events/{suffix}"
            )
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            client.fetch_errors.append(
                {
                    "source": "cafef_events",
                    "ticker": safe_ticker,
                    "url": url,
                    "error": str(exc),
                }
            )
            break
        if page == 1:
            first_url = receipt.source_url
            first_sha = receipt.payload_sha256
        if status != 200:
            break
        page_hits, oldest_dt, item_count = _parse_cafef_page_with_bounds(
            payload, window_start=window_start, window_end=window_end, ticker=safe_ticker
        )
        for title in page_hits:
            if title not in seen:
                seen.add(title)
                headlines.append(title)
        if item_count < 25 or oldest_dt is None or oldest_dt < window_start:
            break
        if headlines and classify_delisting_reason(" ; ".join(headlines)) != "UNKNOWN":
            break
    return headlines, first_url, first_sha


def _fetch_vndirect_delisting_headlines(
    client: PoliteReceiptHttpClient,
    ticker: str,
    *,
    window_start: date,
    window_end: date,
    tag: str,
) -> tuple[list[str], str, str]:
    safe_ticker = _validate_safe_ticker(ticker)
    url = VNDIRECT_NEWS_URL_TEMPLATE.format(
        ticker=urllib.parse.quote(safe_ticker, safe=""),
        from_date=window_start.isoformat(),
        to_date=window_end.isoformat(),
        size=50,
    )
    try:
        status, payload, receipt = client.fetch_and_record(
            url, f"vndirect_news/{safe_ticker}__{tag}.json"
        )
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        client.fetch_errors.append(
            {"source": "vndirect_news", "ticker": safe_ticker, "url": url, "error": str(exc)}
        )
        return [], url, ""
    if status != 200:
        return [], receipt.source_url, receipt.payload_sha256
    try:
        doc = json.loads(payload.decode("utf-8"))
    except ValueError:
        return [], receipt.source_url, receipt.payload_sha256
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
            and not _is_other_ticker_headline(title, safe_ticker)
            and title not in seen
        ):
            seen.add(title)
            headlines.append(title)
    return headlines, receipt.source_url, receipt.payload_sha256


def _infer_exchange_from_headlines(headlines: Sequence[str]) -> str | None:
    joined = " | ".join(headlines)
    if _EXCHANGE_HOSE_RE.search(joined):
        return "HOSE"
    if _EXCHANGE_HNX_RE.search(joined):
        return "HNX"
    return None


def _parse_iso_date_optional(raw: Any) -> date | None:
    if not isinstance(raw, str) or len(raw.strip()) < 10:
        return None
    try:
        return date.fromisoformat(raw.strip()[:10])
    except ValueError:
        return None


def _select_ordered_headlines(headlines: Sequence[str], *, limit: int = 16) -> list[str]:
    """Keep decisive classifiable headlines first so stored reason_text preserves them."""
    decisive = [h for h in headlines if classify_delisting_reason(h) != "UNKNOWN"]
    other = [h for h in headlines if classify_delisting_reason(h) == "UNKNOWN"]
    ordered = [*decisive, *other]
    return ordered[:limit]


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
        raise ContractViolationError(
            f"Expected date for delisting_date, got {delist_date!r}"
        )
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
            "payload_sha256": cand.get("payload_sha256", ""),
        }

    w_start = delist_date - timedelta(days=300)
    w_end = delist_date + timedelta(days=30)
    headlines: list[str] = list(cand.get("prefetched_headlines") or [])
    if raw_regulatory_dir is not None and raw_regulatory_dir.is_dir():
        for title in _load_archived_regulatory_headlines(
            raw_regulatory_dir, ticker, window_start=w_start, window_end=w_end
        ):
            if title not in headlines:
                headlines.append(title)

    tag = f"{exchange}_{delist_date.isoformat()}"
    category = classify_delisting_reason(" ; ".join(headlines) if headlines else None)

    if category == "UNKNOWN":
        cf_hits, _cf_url, _cf_sha = _fetch_cafef_delisting_headlines(
            client, ticker, window_start=w_start, window_end=w_end, tag=tag, max_pages=4
        )
        for title in cf_hits:
            if title not in headlines:
                headlines.append(title)
        category = classify_delisting_reason(" ; ".join(headlines) if headlines else None)

    if category == "UNKNOWN":
        vnd_hits, _vnd_url, _vnd_sha = _fetch_vndirect_delisting_headlines(
            client, ticker, window_start=w_start, window_end=w_end, tag=tag
        )
        for title in vnd_hits:
            if title not in headlines:
                headlines.append(title)
        category = classify_delisting_reason(" ; ".join(headlines) if headlines else None)

    if category == "UNKNOWN" and exchange in {"HOSE", "HNX"}:
        vc_hits, _vc_url, _vc_sha = _fetch_vietcap_delisting_headlines(
            client, ticker, window_start=w_start, window_end=w_end, tag=tag
        )
        for title in vc_hits:
            if title not in headlines:
                headlines.append(title)

    if cand["source_provider"] == "vndirect_stocks_listed_down_to_upcom":
        inferred_exchange = _infer_exchange_from_headlines(headlines)
        if inferred_exchange is not None:
            exchange = inferred_exchange

    stored_headlines = _select_ordered_headlines(headlines, limit=16)
    reason_joined = " ; ".join(stored_headlines) if stored_headlines else ""
    final_category = classify_delisting_reason(reason_joined or None)

    return {
        "ticker": ticker,
        "exchange": exchange,
        "delisting_date": delist_date,
        "delisting_category": final_category,
        "reason_text": reason_joined,
        "company_name": cand["company_name"],
        "source_provider": cand["source_provider"],
        "source_url": cand["source_url"],
        "payload_sha256": cand.get("payload_sha256", ""),
    }


def collect_public_vietnam_delistings(
    raw_receipts_dir: Path,
    *,
    start_year: int = 2018,
    end_year: int = 2025,
    raw_regulatory_dir: Path | None = None,
    min_interval_seconds: float = DEFAULT_MIN_INTERVAL_SECONDS,
    reuse_existing_receipts: bool = False,
) -> tuple[pl.DataFrame, Path]:
    """Collect real public Vietnam stock delistings (HOSE/HNX/UPCOM) with raw SHA-256 receipts."""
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

    company_name_map: dict[str, str] = {}
    for row in vnd_delisted + vnd_listed:
        code = str(row.get("code") or "").strip().upper()
        cname = _normalize_text(str(row.get("companyName") or ""))
        if code and cname and code not in company_name_map:
            company_name_map[code] = cname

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
        prefetched_headlines: Sequence[str] | None = None,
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
                "prefetched_headlines": list(prefetched_headlines or []),
            }
        else:
            if delist_dt < existing["delisting_date"]:
                existing["delisting_date"] = delist_dt
            if not existing["company_name"] and company_name:
                existing["company_name"] = company_name
            if not existing["structural_reason"] and structural_reason:
                existing["structural_reason"] = structural_reason
            if prefetched_headlines:
                for h in prefetched_headlines:
                    if h not in existing["prefetched_headlines"]:
                        existing["prefetched_headlines"].append(h)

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
    ev_main_board_by_ticker_year: set[tuple[str, int]] = set()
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
            if ex_name in {"HOSE", "HNX"}:
                ev_main_board_by_ticker_year.add((code, dt.year))
            _add_candidate(
                code,
                ex_name,
                dt,
                company_name=company_name_map.get(code),
                source_provider=prov,
                source_url=url_s,
                payload_sha256=sha_s,
            )

    # 1c. VNDirect status:delisted stocks + [I1] ALL UPCOM delisted stocks whose
    # UPCOM listedDate fell in [start_year, end_year] (recovering 2018-2021 HNX->UPCOM
    # forced delistings like B82, SDE, SGO, SPP, VAT, VMI that later exited UPCOM).
    prior_main_board_check: list[tuple[str, date, str | None]] = []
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
        already_has_main_board = any(
            (code, y) in hsx_by_ticker_year or (code, y) in ev_main_board_by_ticker_year
            for y in (
                (listed_opt.year, listed_opt.year - 1) if listed_opt is not None else ()
            )
        )
        if (
            floor == "UPCOM"
            and listed_opt is not None
            and start_year <= listed_opt.year <= end_year
            and (delisted_opt is None or delisted_opt > listed_opt)
            and not already_has_main_board
        ):
            prior_main_board_check.append((code, listed_opt, cname_opt))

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
            _add_candidate(
                code,
                "HNX",
                listed_delist_dt,
                company_name=listed_cname,
                source_provider="vndirect_stocks_listed_down_to_upcom",
                source_url=vnd_lst_url,
                payload_sha256=vnd_lst_sha,
            )

    # 1e. [I1] Recover prior HOSE/HNX main-board delistings for UPCOM-delisted stocks
    # whose UPCOM listedDate fell in [start_year, end_year], extracting the real
    # exchange delisting date from headlines and populating actual receipt SHA-256.
    for code, upcom_listed_dt, upcom_cname in sorted(prior_main_board_check):
        pre_start = upcom_listed_dt - timedelta(days=120)
        pre_end = upcom_listed_dt + timedelta(days=15)
        pre_headlines, pre_url, pre_sha = _fetch_cafef_delisting_headlines(
            client,
            code,
            window_start=pre_start,
            window_end=pre_end,
            tag=f"pre_upcom_{upcom_listed_dt.year}",
            max_pages=4,
        )
        if not pre_headlines:
            pre_headlines, pre_url, pre_sha = _fetch_vndirect_delisting_headlines(
                client,
                code,
                window_start=pre_start,
                window_end=pre_end,
                tag=f"pre_upcom_{upcom_listed_dt.year}",
            )
        joined = " ; ".join(pre_headlines)
        if _MAIN_BOARD_DELIST_MENTION_RE.search(joined):
            pre_ex = _infer_exchange_from_headlines(pre_headlines) or "HNX"
            actual_delist_dt = _extract_delisting_date_from_headlines(
                pre_headlines, fallback_date=upcom_listed_dt
            )
            _add_candidate(
                code,
                pre_ex,
                actual_delist_dt,
                company_name=upcom_cname,
                source_provider="cafef_pre_upcom_recovery",
                source_url=pre_url,
                payload_sha256=pre_sha,
                prefetched_headlines=pre_headlines,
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
        "payload_sha256": pl.String,
    }
    delistings_df = pl.DataFrame(output_rows, schema=schema)
    delistings_df.write_parquet(
        client.raw_receipts_dir / "historical_delistings_collected.parquet"
    )
    return delistings_df, manifest_path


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
    parser.add_argument(
        "--allow-data-metadata",
        action="store_true",
        help="Explicit opt-in permitting --output inside data/.../metadata/.",
    )
    parser.add_argument("--start-year", type=int, default=2018)
    parser.add_argument("--end-year", type=int, default=2025)
    parser.add_argument(
        "--min-interval-seconds", type=float, default=DEFAULT_MIN_INTERVAL_SECONDS
    )
    parser.add_argument(
        "--resume-receipts",
        action="store_true",
        help="Reuse already-saved HTTP 200 raw receipts in --raw-receipts-dir.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _build_arg_parser().parse_args(argv)
    guarded_output = _guard_output_path(
        args.output, allow_data_metadata=args.allow_data_metadata
    )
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

    guarded_output.parent.mkdir(parents=True, exist_ok=True)
    guarded_output.write_text(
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
    print(f"Report saved to: {guarded_output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
