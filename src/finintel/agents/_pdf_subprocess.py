"""Cross-platform isolated PyMuPDF subprocess worker for page-routed PDF extraction.

Executed out-of-process via ``python -m finintel.agents._pdf_subprocess <pdf_path>``
so C-level MuPDF crashes, decompression bombs, or native memory fragmentation never
compromise the ``finintel-agent-worker`` process.

Verified Sources:
- PyMuPDF 1.28.2 Official Documentation (``import pymupdf``, ``TOOLS.store_shrink``,
  ``page.get_text("dict")`` span metadata):
  https://pymupdf.readthedocs.io/en/latest/
- Python ``resource`` module (POSIX ``RLIMIT_AS`` / ``RLIMIT_CPU`` guarded by
  ``sys.platform != "win32"``):
  https://docs.python.org/3/library/resource.html
- Spec v3 §6.4 / Blocker B-08 (``RLIMIT_AS=1024 MiB``, ``RLIMIT_CPU=15s``,
  ``MALLOC_ARENA_MAX=2``, ``store_shrink(100)``, hidden-text XPIA stripping,
  ``<=120`` inspected / ``<=4`` routed pages, ``<=1600*2200`` geometry clamp).
"""

from __future__ import annotations

import argparse
import importlib
import json
import re
import sys
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol, cast

DEFAULT_MAX_INSPECT_PAGES = 120
DEFAULT_MAX_ROUTED_PAGES = 4
MIN_SELECTABLE_CHARS = 120
MAX_PAGE_PIXEL_AREA = 1600 * 2200
MIN_VISIBLE_FONT_SIZE_PT = 4.0
MIN_VISIBLE_ALPHA = 32
MUPDF_STORE_MAXSIZE_BYTES = 64 * 1024 * 1024  # 64 MiB native MuPDF store cap
RLIMIT_AS_BYTES = 1024 * 1024 * 1024  # 1024 MiB POSIX virtual address cap
RLIMIT_CPU_SECONDS = 15
PDF_MAGIC_PREFIX = b"%PDF-"
MAX_PAGE_CHARS = 8_000


class _PyMuPdfRect(Protocol):
    width: float
    height: float


class _PyMuPdfPage(Protocol):
    rect: _PyMuPdfRect

    def get_text(self, option: str = "text") -> Any: ...


class _PyMuPdfDocument(Protocol):
    is_encrypted: bool

    def __len__(self) -> int: ...

    def load_page(self, page_id: int) -> _PyMuPdfPage: ...

    def close(self) -> None: ...


class _PyMuPdfTools(Protocol):
    def store_shrink(self, percent: int) -> int: ...


class _PyMuPdfModule(Protocol):
    TOOLS: _PyMuPdfTools

    def open(self, filename: str) -> _PyMuPdfDocument: ...


class _ResourceModule(Protocol):
    RLIMIT_AS: int
    RLIMIT_CPU: int
    RLIM_INFINITY: int

    def getrlimit(self, resource: int) -> tuple[int, int]: ...

    def setrlimit(self, resource: int, limits: tuple[int, int]) -> None: ...


# Weighted Vietnamese forensic page-routing patterns (TT99, variance explanations,
# liquidity, debt covenants, going-concern, and audit qualifications).
_FORENSIC_PAGE_SIGNALS: tuple[tuple[re.Pattern[str], float], ...] = (
    (re.compile(r"(?i)thông\s+tư\s*99|99/2025/tt-btc|\btt99\b"), 8.0),
    (re.compile(r"(?i)mã\s*(?:số\s*)?(?:120|135)|cho\s+vay\s+ngắn\s+hạn"), 6.0),
    (re.compile(r"(?i)đầu\s+tư\s+tài\s+chính\s+ngắn\s+hạn|phân\s+loại\s+lại"), 5.0),
    (
        re.compile(
            r"(?i)giải\s+trình|chênh\s+lệch|biến\s+động\s+(?:lợi\s+nhuận|doanh\s+thu)"
        ),
        6.0,
    ),
    (
        re.compile(
            r"(?i)ý\s+kiến\s+kiểm\s+toán|ngoại\s+trừ|nhấn\s+mạnh|hoạt\s+động\s+liên\s+tục"
        ),
        7.0,
    ),
    (
        re.compile(
            r"(?i)nợ\s+vay|trái\s+phiếu|chi\s+phí\s+lãi\s+vay|khả\s+năng\s+thanh\s+toán"
        ),
        4.5,
    ),
    (re.compile(r"(?i)phải\s+thu|trích\s+lập\s+dự\s+phòng|bên\s+liên\s+quan"), 4.0),
    (
        re.compile(
            r"(?i)ngoại\s+tệ|chênh\s+lệch\s+tỷ\s+giá|dòng\s+tiền\s+từ\s+hoạt\s+động"
        ),
        3.0,
    ),
    (
        re.compile(r"(?i)lợi\s+nhuận\s+sau\s+thuế|doanh\s+thu\s+thuần|thuyết\s+minh"),
        2.0,
    ),
)


@dataclass(frozen=True, slots=True)
class _PageCandidate:
    page_num: int
    score: float
    text: str
    char_count: int


def _apply_posix_rlimits() -> None:
    """Apply POSIX memory and CPU rlimits on Linux/macOS (skipped on Win32)."""
    if sys.platform == "win32":
        return
    res = cast(_ResourceModule, importlib.import_module("resource"))
    for rlimit_kind, soft_target in (
        (res.RLIMIT_AS, RLIMIT_AS_BYTES),
        (res.RLIMIT_CPU, RLIMIT_CPU_SECONDS),
    ):
        try:
            _, hard = res.getrlimit(rlimit_kind)
            if hard != res.RLIM_INFINITY and hard < soft_target:
                effective = hard
            else:
                effective = soft_target
            res.setrlimit(rlimit_kind, (effective, hard))
        except (OSError, ValueError):
            # Container/sandbox may already impose a stricter hard limit.
            continue


def _has_pdf_magic_header(pdf_path: Path) -> bool:
    """Verify the file begins with ``%PDF-`` within the first 1024 bytes."""
    try:
        with pdf_path.open("rb") as handle:
            head = handle.read(1024)
    except OSError:
        return False
    return PDF_MAGIC_PREFIX in head


def _is_hidden_or_micro_span(
    span: dict[str, Any],
    *,
    page_rect: tuple[float, float, float, float] | None = None,
) -> bool:
    """Reject invisible, transparent, off-page, white-on-white, zero-bbox, or ``<4pt`` XPIA spans."""
    raw_size = span.get("size", 0.0)
    if isinstance(raw_size, bool) or not isinstance(raw_size, (int, float)):
        return True
    if float(raw_size) < MIN_VISIBLE_FONT_SIZE_PT:
        return True

    raw_render_mode = span.get("render_mode")
    if isinstance(raw_render_mode, int) and not isinstance(raw_render_mode, bool):
        if raw_render_mode in (3, 7):
            return True

    raw_alpha = span.get("alpha", 255)
    if isinstance(raw_alpha, (int, float)) and not isinstance(raw_alpha, bool):
        if int(raw_alpha) < MIN_VISIBLE_ALPHA:
            return True

    raw_color = span.get("color", 0)
    if isinstance(raw_color, int) and not isinstance(raw_color, bool):
        red = (raw_color >> 16) & 0xFF
        green = (raw_color >> 8) & 0xFF
        blue = raw_color & 0xFF
        if red >= 245 and green >= 245 and blue >= 245:
            return True

    bbox = span.get("bbox")
    if isinstance(bbox, (list, tuple)) and len(bbox) == 4:
        try:
            x0, y0, x1, y1 = (
                float(bbox[0]),
                float(bbox[1]),
                float(bbox[2]),
                float(bbox[3]),
            )
            if x1 <= x0 or y1 <= y0:
                return True
            if page_rect is not None:
                px0, py0, px1, py1 = page_rect
                if x1 <= px0 or x0 >= px1 or y1 <= py0 or y0 >= py1:
                    return True
        except (TypeError, ValueError):
            return True

    return False


def _extract_visible_page_text(
    page: _PyMuPdfPage, *, mediabox_clip_flag: int | None = None
) -> tuple[str, int]:
    """Extract visible spans only from ``page.get_text('dict')``, stripping XPIA traps."""
    if mediabox_clip_flag is not None:
        try:
            raw_dict = cast(Any, page).get_text("dict", flags=mediabox_clip_flag)
        except TypeError:
            raw_dict = page.get_text("dict")
    else:
        raw_dict = page.get_text("dict")
    if not isinstance(raw_dict, dict):
        return "", 0

    rect = getattr(page, "rect", None)
    page_rect: tuple[float, float, float, float] | None = None
    if rect is not None:
        try:
            px0 = float(getattr(rect, "x0", 0.0))
            py0 = float(getattr(rect, "y0", 0.0))
            px1 = float(getattr(rect, "x1", float(rect.width)))
            py1 = float(getattr(rect, "y1", float(rect.height)))
            if px1 > px0 and py1 > py0:
                page_rect = (px0, py0, px1, py1)
        except (TypeError, ValueError):
            page_rect = None

    lines_out: list[str] = []
    stripped_spans = 0
    blocks = raw_dict.get("blocks")
    if not isinstance(blocks, list):
        return "", 0

    for block in blocks:
        if not isinstance(block, dict) or block.get("type", 0) != 0:
            continue
        lines = block.get("lines")
        if not isinstance(lines, list):
            continue
        for line in lines:
            if not isinstance(line, dict):
                continue
            spans = line.get("spans")
            if not isinstance(spans, list):
                continue
            kept_parts: list[str] = []
            for span in spans:
                if not isinstance(span, dict):
                    continue
                raw_text = span.get("text")
                if not isinstance(raw_text, str) or not raw_text:
                    continue
                if _is_hidden_or_micro_span(span, page_rect=page_rect):
                    stripped_spans += 1
                    continue
                cleaned = unicodedata.normalize("NFKC", raw_text)
                cleaned = "".join(
                    ch for ch in cleaned if unicodedata.category(ch) != "Cf"
                )
                if cleaned:
                    kept_parts.append(cleaned)
            joined = "".join(kept_parts).strip()
            if joined:
                lines_out.append(joined)

    full_text = "\n".join(lines_out)
    if len(full_text) > MAX_PAGE_CHARS:
        full_text = full_text[:MAX_PAGE_CHARS]
    return full_text, stripped_spans


def _score_forensic_page(text: str) -> float:
    """Score a page's Vietnamese forensic relevance deterministically."""
    if not text.strip():
        return 0.0
    score = 0.0
    for pattern, weight in _FORENSIC_PAGE_SIGNALS:
        matches = pattern.findall(text)
        if matches:
            score += weight * min(3, len(matches))
    return round(score, 4)


def extract_pdf_pages_in_process(
    pdf_path: Path,
    *,
    max_inspect: int = DEFAULT_MAX_INSPECT_PAGES,
    max_pages: int = DEFAULT_MAX_ROUTED_PAGES,
) -> dict[str, object]:
    """Inspect up to ``max_inspect`` pages and route top ``max_pages`` text pages."""
    if not pdf_path.is_file():
        return {
            "ok": False,
            "error_code": "PDF_NOT_FOUND",
            "error_detail": "Temporary PDF file does not exist.",
            "pages": [],
        }
    if not _has_pdf_magic_header(pdf_path):
        return {
            "ok": False,
            "error_code": "PDF_INVALID_MAGIC",
            "error_detail": "Payload does not contain valid %PDF- magic header.",
            "pages": [],
        }

    pymupdf_mod = cast(_PyMuPdfModule, importlib.import_module("pymupdf"))
    try:
        setattr(pymupdf_mod.TOOLS, "store_maxsize", MUPDF_STORE_MAXSIZE_BYTES)
    except Exception:
        pass
    mediabox_flag_raw = getattr(pymupdf_mod, "TEXT_MEDIABOX_CLIP", None)
    mediabox_clip_flag = (
        int(mediabox_flag_raw) if isinstance(mediabox_flag_raw, int) else None
    )
    doc: _PyMuPdfDocument | None = None
    try:
        doc = pymupdf_mod.open(str(pdf_path))
        if doc.is_encrypted:
            return {
                "ok": False,
                "error_code": "PDF_ENCRYPTED",
                "error_detail": "Encrypted PDF documents are rejected.",
                "pages": [],
            }

        total_pages = len(doc)
        inspect_limit = min(
            total_pages, max(1, min(int(max_inspect), DEFAULT_MAX_INSPECT_PAGES))
        )
        route_limit = max(1, min(int(max_pages), DEFAULT_MAX_ROUTED_PAGES))

        candidates: list[_PageCandidate] = []
        hidden_spans_stripped = 0
        oversized_pages_skipped = 0

        for idx in range(inspect_limit):
            page = doc.load_page(idx)
            width = float(page.rect.width)
            height = float(page.rect.height)
            if width <= 0.0 or height <= 0.0 or (width * height) > MAX_PAGE_PIXEL_AREA:
                oversized_pages_skipped += 1
                pymupdf_mod.TOOLS.store_shrink(100)
                continue

            text, stripped = _extract_visible_page_text(
                page, mediabox_clip_flag=mediabox_clip_flag
            )
            hidden_spans_stripped += stripped
            non_ws_chars = sum(1 for ch in text if not ch.isspace())
            candidates.append(
                _PageCandidate(
                    page_num=idx + 1,
                    score=_score_forensic_page(text),
                    text=text,
                    char_count=non_ws_chars,
                )
            )
            pymupdf_mod.TOOLS.store_shrink(100)

        # Rank by forensic relevance (tie-break: higher char count, earlier page),
        # then return selected pages in natural reading order.
        ranked = sorted(
            candidates,
            key=lambda item: (-item.score, -item.char_count, item.page_num),
        )
        selected = sorted(ranked[:route_limit], key=lambda item: item.page_num)
        total_selectable_chars = sum(item.char_count for item in selected)
        is_scanned = total_selectable_chars < MIN_SELECTABLE_CHARS

        return {
            "ok": True,
            "error_code": None,
            "error_detail": None,
            "page_count": total_pages,
            "inspected_pages": inspect_limit,
            "routed_pages": [item.page_num for item in selected],
            "total_chars": total_selectable_chars,
            "is_scanned": is_scanned,
            "abstain_reason": "SCANNED_PDF_PII_POLICY" if is_scanned else None,
            "hidden_spans_stripped": hidden_spans_stripped,
            "oversized_pages_skipped": oversized_pages_skipped,
            "pages": [
                {
                    "page_num": item.page_num,
                    "score": item.score,
                    "char_count": item.char_count,
                    "text": item.text,
                }
                for item in selected
            ],
        }
    except Exception as exc:
        return {
            "ok": False,
            "error_code": "PDF_PARSE_ERROR",
            "error_detail": type(exc).__name__,
            "pages": [],
        }
    finally:
        if doc is not None:
            try:
                doc.close()
            except Exception:
                pass
        try:
            pymupdf_mod.TOOLS.store_shrink(100)
        except Exception:
            pass


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint invoked by ``pdf_router.py`` inside an isolated subprocess."""
    _apply_posix_rlimits()
    parser = argparse.ArgumentParser(
        prog="python -m finintel.agents._pdf_subprocess",
        description="Isolated PyMuPDF page-routed forensic text extractor.",
    )
    parser.add_argument("pdf_path", type=str, help="Path to temporary PDF file.")
    parser.add_argument(
        "--max-inspect",
        type=int,
        default=DEFAULT_MAX_INSPECT_PAGES,
        help="Maximum pages inspected (capped at 120).",
    )
    parser.add_argument(
        "--max-pages",
        type=int,
        default=DEFAULT_MAX_ROUTED_PAGES,
        help="Maximum routed pages returned (capped at 4).",
    )
    args = parser.parse_args(argv)
    payload = extract_pdf_pages_in_process(
        Path(args.pdf_path),
        max_inspect=args.max_inspect,
        max_pages=args.max_pages,
    )
    sys.stdout.write(json.dumps(payload, ensure_ascii=False))
    sys.stdout.flush()
    return 0 if bool(payload.get("ok")) else 1


if __name__ == "__main__":
    raise SystemExit(main())
