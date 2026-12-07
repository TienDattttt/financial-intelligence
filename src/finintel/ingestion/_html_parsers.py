"""Linear-time O(N) HTML parsers and ReDoS-safe helpers for external ingestion feeds.

Replaces backtracking ``<tr[^>]*>[\\s\\S]*?</tr>`` / ``<li[^>]*>.*?</li>`` / ``<[^>]+>``
regexes and nested ``O(M^2)`` candidate scans over remote CafeF and Vietcap payloads.
"""

from __future__ import annotations

import re
import unicodedata
from bisect import bisect_left
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from html import unescape
from html.parser import HTMLParser

VN_TZ = timezone(timedelta(hours=7))
MAX_HEADLINE_CHARS = 512
MAX_BODY_CHARS = 4096
MAX_CELL_CHARS = 4096

NON_OVERLAPPING_TAG_RE: re.Pattern[str] = re.compile(r"<[^<>]+>")

SUSPENSION_RESOLUTION_EXCLUDE_RE: re.Pattern[str] = re.compile(
    r"dưới\s+dạng\s+chứng\s+khoán\s+bị\s+kiểm\s+soát|hạn\s+chế\s+giao\s+dịch",
    flags=re.IGNORECASE,
)


def normalize_bounded_text(text: str, *, max_chars: int) -> str:
    """Normalize NFC whitespace and cap output to ``max_chars`` characters."""
    if not text:
        return ""
    bounded_input = text[: max_chars * 8]
    collapsed = re.sub(r"\s+", " ", unicodedata.normalize("NFC", bounded_input)).strip()
    return collapsed[:max_chars]


def strip_html_tags_linear(raw_html: str, *, max_chars: int) -> str:
    """Strip HTML tags in linear ``O(N)`` time and normalize to ``<= max_chars``."""
    if not raw_html:
        return ""
    bounded_raw = raw_html[: max_chars * 16]
    stripped = unescape(NON_OVERLAPPING_TAG_RE.sub(" ", bounded_raw))
    return normalize_bounded_text(stripped, max_chars=max_chars)


@dataclass(frozen=True, slots=True)
class CafefEventItem:
    """Single parsed ``<li>`` item from CafeF ``Events_RelatedNews_New.aspx``."""

    time_text: str
    href: str
    raw_title: str


class _CafefEventsHtmlParser(HTMLParser):
    """Single-pass linear ``HTMLParser`` for CafeF related-events ``<li>`` lists."""

    def __init__(self, *, max_items: int = 2000) -> None:
        super().__init__(convert_charrefs=True)
        self.items: list[CafefEventItem] = []
        self._max_items = max_items
        self._in_li = False
        self._in_time_span = False
        self._time_span_depth = 0
        self._in_a = False
        self._time_buf: list[str] = []
        self._time_chars = 0
        self._time_text: str | None = None
        self._href: str | None = None
        self._li_title_attr: str | None = None
        self._a_text_buf: list[str] = []
        self._a_text_chars = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        if t == "li":
            self._in_li = True
            self._in_time_span = False
            self._time_span_depth = 0
            self._in_a = False
            self._time_buf = []
            self._time_chars = 0
            self._time_text = None
            self._href = None
            self._li_title_attr = None
            self._a_text_buf = []
            self._a_text_chars = 0
            return
        if not self._in_li or len(self.items) >= self._max_items:
            return

        attr_map = {k.lower(): (v or "") for k, v in attrs}
        if self._li_title_attr is None:
            title_val = attr_map.get("title", "").strip()
            if title_val:
                self._li_title_attr = title_val[: MAX_HEADLINE_CHARS * 2]

        if t == "span":
            if self._in_time_span:
                self._time_span_depth += 1
            elif (
                self._time_text is None
                and "timetitle" in attr_map.get("class", "").lower()
            ):
                self._in_time_span = True
                self._time_span_depth = 1
                self._time_buf = []
                self._time_chars = 0
        elif t == "a" and self._href is None and attr_map.get("href", "").strip():
            self._href = attr_map["href"].strip()
            self._in_a = True
            self._a_text_buf = []
            self._a_text_chars = 0

    def handle_data(self, data: str) -> None:
        if self._in_time_span and self._time_chars < 128:
            rem = 128 - self._time_chars
            chunk = data[:rem]
            self._time_buf.append(chunk)
            self._time_chars += len(chunk)
        if self._in_a and self._a_text_chars < MAX_HEADLINE_CHARS * 2:
            rem_a = MAX_HEADLINE_CHARS * 2 - self._a_text_chars
            chunk_a = data[:rem_a]
            self._a_text_buf.append(chunk_a)
            self._a_text_chars += len(chunk_a)

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t == "span" and self._in_time_span:
            self._time_span_depth -= 1
            if self._time_span_depth <= 0:
                self._in_time_span = False
                self._time_text = "".join(self._time_buf)
        elif t == "a" and self._in_a:
            self._in_a = False
        elif t == "li" and self._in_li:
            if (
                self._time_text is not None
                and self._href is not None
                and len(self.items) < self._max_items
            ):
                raw_title = (
                    self._li_title_attr
                    if self._li_title_attr is not None
                    else "".join(self._a_text_buf)
                )
                self.items.append(
                    CafefEventItem(
                        time_text=self._time_text,
                        href=self._href,
                        raw_title=raw_title,
                    )
                )
            self._in_li = False
            self._in_time_span = False
            self._in_a = False


def extract_cafef_event_items(
    html: str, *, max_items: int = 2000
) -> list[CafefEventItem]:
    """Extract CafeF event ``<li>`` entries in linear ``O(N)`` time."""
    parser = _CafefEventsHtmlParser(max_items=max_items)
    parser.feed(html)
    parser.close()
    return parser.items


@dataclass(frozen=True, slots=True)
class CafefBctcRow:
    """Single parsed ``<tr>`` row from CafeF ``BaoCaoTaiChinh.aspx`` HTML."""

    row_symbols: tuple[str, ...]
    cells: tuple[str, ...]
    first_href: str | None


class _CafefBctcTableParser(HTMLParser):
    """Single-pass linear ``HTMLParser`` for CafeF financial-statement ``<tr>`` rows."""

    def __init__(self, *, max_rows: int = 5000) -> None:
        super().__init__(convert_charrefs=True)
        self.rows: list[CafefBctcRow] = []
        self._max_rows = max_rows
        self._in_tr = False
        self._in_td = False
        self._row_symbols: list[str] = []
        self._cells: list[str] = []
        self._cell_buf: list[str] = []
        self._cell_chars = 0
        self._href: str | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        if t == "tr":
            self._in_tr = True
            self._in_td = False
            self._row_symbols = []
            self._cells = []
            self._cell_buf = []
            self._cell_chars = 0
            self._href = None
        if not self._in_tr or len(self.rows) >= self._max_rows:
            return
        for sym_key in ("data-symbol", "data-ticker"):
            sym_val = attr_map.get(sym_key, "").strip()
            if sym_val:
                self._row_symbols.append(sym_val[:32])
        if t == "td":
            self._in_td = True
            self._cell_buf = []
            self._cell_chars = 0
        elif t == "a" and self._href is None and attr_map.get("href", "").strip():
            self._href = attr_map["href"].strip()

    def handle_data(self, data: str) -> None:
        if self._in_td and self._cell_chars < MAX_CELL_CHARS:
            rem = MAX_CELL_CHARS - self._cell_chars
            chunk = data[:rem]
            self._cell_buf.append(chunk)
            self._cell_chars += len(chunk)

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t == "td" and self._in_td:
            cell_text = re.sub(r"\s+", " ", "".join(self._cell_buf)).strip()
            self._cells.append(cell_text)
            self._in_td = False
        elif t == "tr" and self._in_tr:
            if len(self.rows) < self._max_rows:
                self.rows.append(
                    CafefBctcRow(
                        row_symbols=tuple(self._row_symbols),
                        cells=tuple(self._cells),
                        first_href=self._href,
                    )
                )
            self._in_tr = False
            self._in_td = False


def extract_cafef_bctc_rows(html: str, *, max_rows: int = 5000) -> list[CafefBctcRow]:
    """Extract CafeF BCTC ``<tr>`` rows in linear ``O(N)`` time."""
    parser = _CafefBctcTableParser(max_rows=max_rows)
    parser.feed(html)
    parser.close()
    return parser.rows


def has_nearby_upgrade_date(
    upgrade_dates: Sequence[date],
    target_date: date,
    *,
    window_days: int = 60,
) -> bool:
    """Return True in ``O(log M)`` if any date in sorted ``upgrade_dates`` is within ±window_days."""
    if not upgrade_dates:
        return False
    low = target_date - timedelta(days=window_days)
    high = target_date + timedelta(days=window_days)
    idx = bisect_left(upgrade_dates, low)
    return idx < len(upgrade_dates) and upgrade_dates[idx] <= high


def safe_calendar_date(year: int, month: int, day: int) -> date | None:
    """Construct a valid ``date`` or return ``None``."""
    try:
        return date(year, month, day)
    except ValueError:
        return None


def parse_iso_vn_date(raw: object) -> date | None:
    """Parse an ISO-8601 date or timestamp into a Vietnam-timezone calendar ``date``."""
    if not isinstance(raw, str) or len(raw) < 10:
        return None
    text = raw.strip()
    if len(text) >= 19 and "T" in text:
        try:
            dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
            return dt.astimezone(VN_TZ).date() if dt.tzinfo is not None else dt.date()
        except ValueError:
            pass
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        return None
