"""Reusable builder and incremental PIT updater for disclosure_pdf_catalog.parquet."""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from datetime import date
import json
import os
from pathlib import Path
import re
import unicodedata
from urllib.parse import parse_qs, urlsplit

import polars as pl

from finintel.exceptions import ContractViolationError
from finintel.ingestion._html_parsers import extract_cafef_bctc_rows
from finintel.ingestion.disclosure_enricher import (
    _cafef_row_matches_ticker,
    _extract_cafef_filename_date,
)
from finintel.ingestion.ssrf_guard import (
    AGENT_PDF_ALLOWED_HOSTS,
    validate_https_allowlisted_url,
)

DISCLOSURE_PDF_CATALOG_SCHEMA = pl.Schema(
    {
        "issuer_id": pl.String,
        "ticker": pl.String,
        "doc_type": pl.String,
        "title_vn": pl.String,
        "period_type": pl.String,
        "fiscal_year": pl.Int32,
        "fiscal_quarter": pl.Int32,
        "statement_scope": pl.String,
        "published_at": pl.Date,
        "published_at_basis": pl.String,
        "source_provider": pl.String,
        "source_url": pl.String,
        "url_host": pl.String,
        "filename": pl.String,
    }
)

_PERIOD_Q_RE = re.compile(r"^Q([1-4])/([12][0-9]{3})$", re.IGNORECASE)
_PERIOD_A_RE = re.compile(r"^CN/([12][0-9]{3})$", re.IGNORECASE)
_YEAR_FALLBACK_RE = re.compile(r"\b(199[0-9]|20[0-3][0-9])\b")
_URL_YYYYMMDD_14_SUFFIX_RE = re.compile(
    r"[_-](20[12][0-9])(0[1-9]|1[0-2])(0[1-9]|[12][0-9]|3[01])"
    r"([01][0-9]|2[0-3])[0-5][0-9][0-5][0-9]\.pdf$",
    re.IGNORECASE,
)
_CAFEF_PATH_TICKER_RE = re.compile(
    r"/(?:bao-cao-tai-chinh|bctc)[/-]([a-z0-9]{2,10})(?:/|\.|$)",
    re.IGNORECASE,
)
_TICKER_RE = re.compile(r"^[A-Z0-9]{2,10}$")

_EXPLANATION_RE = re.compile(
    r"giai(?:[^a-z]*?)trinh"
    r"|chenh(?:[^a-z]*?)lech"
    r"|gii[-_]?trnh"
    r"|chnh[-_]?lch"
    r"|dinh_kem_giai_t"
    r"|_giai_(?:\d|$)"
    r"|(?:kem|va)(?:20|[_\-\s])+gt(?=[_\-.\s]|$|bctc|ln|cl|signed)"
    r"|(?:^|[^a-z])gtln(?:st)?(?=[_\-.\s0-9]|$)"
    r"|(?:^|[^a-z])gtcl(?=[_\-.\s0-9]|$)",
    re.IGNORECASE,
)
_BCTC_RE = re.compile(
    r"bao\s*cao\s*tai\s*chinh"
    r"|\bbctc"
    r"|bctc[_.-]"
    r"|bo-co-ti-chnh"
    r"|bao[-_]?cao[-_]?tai[-_]?chinh"
    r"|taichinh"
    r"|tai[-_]?chinh",
    re.IGNORECASE,
)
_NOTES_RE = re.compile(
    r"thuyet(?:[^a-z]*?)minh"
    r"|(?:^|[^a-z])tmbctc(?:[^a-z]|$)"
    r"|(?:^|[^a-z])tm[-_]bctc(?:[^a-z]|$)"
    r"|(?:^|_)tm(?:\.|_|$)",
    re.IGNORECASE,
)
_CONSOLIDATED_RE = re.compile(
    r"hop\s*nhat|hop[-_]?nhat|bctchn|[_-]hn(?:kt|sx|[_.-]|$)",
    re.IGNORECASE,
)
_SEPARATE_RE = re.compile(
    r"cong\s*ty\s*me|bctc\s*rieng|rieng\s*le|cong[-_]?ty[-_]?me|rieng[-_]?le"
    r"|bctcr|[_-]rieng(?:[_.-]|$)|[_-]m(?:kt|sx)(?:[_.-]|$)",
    re.IGNORECASE,
)

_MIN_VALID_PUB_DATE = date(2005, 1, 1)
_MAX_VALID_PUB_DATE = date(2030, 12, 31)


def _fold_vi(text: str) -> str:
    folded = text.replace("đ", "d").replace("Đ", "D")
    decomposed = unicodedata.normalize("NFD", folded)
    stripped = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
    return " ".join(stripped.lower().split())


def classify_pdf_doc_type(title_vn: str, basename: str) -> str:
    """Classify PDF disclosure doc_type from BOTH ``cells[0]`` and ``first_href`` basename."""
    title_f = _fold_vi(title_vn)
    base_f = _fold_vi(basename)
    combined = f"{title_f} {base_f}"

    has_expl = bool(_EXPLANATION_RE.search(combined))
    has_bctc = bool(_BCTC_RE.search(combined))
    has_notes = bool(_NOTES_RE.search(combined))

    if has_expl and has_bctc:
        return "BCTC_WITH_EXPLANATION"
    if has_expl:
        return "EXPLANATION_LETTER"
    if has_notes:
        return "NOTES"
    return "FINANCIAL_STATEMENT"


def parse_period_cell(
    period_text: str, title_vn: str
) -> tuple[str, int | None, int | None]:
    """Parse CafeF period cell (``Q[1-4]/YYYY`` or ``CN/YYYY``) into structured fields."""
    cleaned = period_text.strip()
    q_match = _PERIOD_Q_RE.fullmatch(cleaned)
    if q_match is not None:
        return "QUARTER", int(q_match[2]), int(q_match[1])
    a_match = _PERIOD_A_RE.fullmatch(cleaned)
    if a_match is not None:
        return "ANNUAL", int(a_match[1]), None
    year_match = _YEAR_FALLBACK_RE.search(title_vn)
    fallback_year = int(year_match[1]) if year_match is not None else None
    return "UNKNOWN", fallback_year, None


def infer_statement_scope(title_vn: str, basename: str) -> str:
    """Infer ``CONSOLIDATED``, ``SEPARATE``, or ``UNKNOWN`` from title and filename."""
    combined = f"{_fold_vi(title_vn)} {_fold_vi(basename)}"
    if _CONSOLIDATED_RE.search(combined):
        return "CONSOLIDATED"
    if _SEPARATE_RE.search(combined):
        return "SEPARATE"
    return "UNKNOWN"


def parse_pdf_published_at(
    href: str, *, fiscal_year: int | None
) -> tuple[date | None, str]:
    """Extract verified calendar publication date from a CafeF PDF URL or mark ``UNDATED``."""
    pub = _extract_cafef_filename_date(href)
    if pub is None:
        basename = href.split("?", 1)[0].rsplit("/", 1)[-1]
        match = _URL_YYYYMMDD_14_SUFFIX_RE.search(basename)
        if match is not None:
            try:
                pub = date(int(match[1]), int(match[2]), int(match[3]))
            except ValueError:
                pub = None

    if pub is None:
        return None, "UNDATED"
    if pub < _MIN_VALID_PUB_DATE or pub > _MAX_VALID_PUB_DATE:
        return None, "UNDATED"
    if fiscal_year is not None and pub < date(max(1990, fiscal_year - 1), 1, 1):
        return None, "UNDATED"
    return pub, "EXACT_FILENAME_DATE"


def parse_cafef_html_bytes(
    ticker: str,
    raw_html_bytes: bytes,
    *,
    issuer_id: str | None = None,
) -> list[dict[str, object]]:
    """Parse raw CafeF BCTC HTML bytes into normalized PDF catalog row dictionaries."""
    clean_ticker = ticker.strip().upper()
    if not clean_ticker or not _TICKER_RE.fullmatch(clean_ticker):
        return []
    resolved_issuer = (issuer_id or clean_ticker).strip() or clean_ticker
    html = raw_html_bytes.decode("utf-8", errors="replace")
    rows_out: list[dict[str, object]] = []

    for row in extract_cafef_bctc_rows(html):
        if len(row.cells) < 2 or row.first_href is None:
            continue
        href = row.first_href.strip()
        try:
            validated_url, host = validate_https_allowlisted_url(
                href, allowed_hosts=AGENT_PDF_ALLOWED_HOSTS
            )
        except ContractViolationError:
            continue

        parsed = urlsplit(validated_url)
        if not parsed.path.lower().endswith(".pdf"):
            continue
        if not _cafef_row_matches_ticker(row.row_symbols, validated_url, clean_ticker):
            continue

        title_vn = row.cells[0].strip()
        period_text = row.cells[1].strip()
        filename = parsed.path.rsplit("/", 1)[-1]
        period_type, fiscal_year, fiscal_quarter = parse_period_cell(
            period_text, title_vn
        )
        doc_type = classify_pdf_doc_type(title_vn, filename)
        statement_scope = infer_statement_scope(title_vn, filename)
        published_at, published_at_basis = parse_pdf_published_at(
            validated_url, fiscal_year=fiscal_year
        )

        rows_out.append(
            {
                "issuer_id": resolved_issuer,
                "ticker": clean_ticker,
                "doc_type": doc_type,
                "title_vn": title_vn,
                "period_type": period_type,
                "fiscal_year": fiscal_year,
                "fiscal_quarter": fiscal_quarter,
                "statement_scope": statement_scope,
                "published_at": published_at,
                "published_at_basis": published_at_basis,
                "source_provider": "cafef_bctc",
                "source_url": validated_url,
                "url_host": host,
                "filename": filename,
            }
        )
    return rows_out


def parse_cafef_html_file(
    html_path: Path,
    *,
    issuer_id: str | None = None,
) -> list[dict[str, object]]:
    """Parse one archived CafeF BCTC HTML file read-only into normalized PDF catalog rows."""
    ticker = html_path.stem.strip().upper()
    if not ticker:
        return []
    return parse_cafef_html_bytes(
        ticker,
        html_path.read_bytes(),
        issuer_id=issuer_id,
    )


def _extract_ticker_from_cafef_source_url(source_url: str) -> str | None:
    parsed = urlsplit(source_url)
    for key, values in parse_qs(parsed.query).items():
        if key.lower() in {"sym", "symbol", "ticker"}:
            for val in values:
                cand = val.strip().upper()
                if _TICKER_RE.fullmatch(cand):
                    return cand
    match = _CAFEF_PATH_TICKER_RE.search(parsed.path)
    if match is not None:
        cand = match[1].strip().upper()
        if _TICKER_RE.fullmatch(cand):
            return cand
    stem = Path(parsed.path).stem.strip().upper()
    if _TICKER_RE.fullmatch(stem):
        return stem
    return None


def extract_pdf_catalog_rows_from_raw_archive(
    raw_root: Path,
    *,
    issuer_id_by_ticker: Mapping[str, str] | None = None,
) -> list[dict[str, object]]:
    """Extract PDF catalog rows from ``RawArchive`` CafeF BCTC provenance receipts."""
    prov_dir = raw_root / "provenance"
    if not prov_dir.is_dir():
        return []
    resolved_root = raw_root.resolve()
    id_map = {
        str(k).strip().upper(): str(v).strip()
        for k, v in (issuer_id_by_ticker or {}).items()
    }
    rows_out: list[dict[str, object]] = []

    for receipt_file in sorted(prov_dir.glob("*.json")):
        if receipt_file.is_symlink():
            continue
        try:
            receipt = json.loads(receipt_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(receipt, Mapping):
            continue
        attrs = receipt.get("provider_attrs")
        if not isinstance(attrs, Mapping):
            continue
        if attrs.get("disclosure_source") != "cafef_bctc":
            continue
        raw_rel = receipt.get("raw_archive_path")
        source_url = attrs.get("source_url")
        if not isinstance(raw_rel, str) or not isinstance(source_url, str):
            continue
        ticker = _extract_ticker_from_cafef_source_url(source_url)
        if ticker is None:
            continue
        payload_path = (raw_root / raw_rel).resolve()
        if (
            not payload_path.is_relative_to(resolved_root)
            or payload_path.is_symlink()
            or not payload_path.is_file()
        ):
            continue
        try:
            envelope = json.loads(payload_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        raw_utf8 = envelope.get("raw_utf8") if isinstance(envelope, Mapping) else None
        if not isinstance(raw_utf8, str) or not raw_utf8:
            continue
        rows_out.extend(
            parse_cafef_html_bytes(
                ticker,
                raw_utf8.encode("utf-8"),
                issuer_id=id_map.get(ticker, ticker),
            )
        )
    return rows_out


def _write_catalog_atomic(df: pl.DataFrame, output_path: Path) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = output_path.with_suffix(".parquet.tmp")
    try:
        df.write_parquet(tmp_path, compression="zstd")
        os.replace(tmp_path, output_path)
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass


def upsert_disclosure_pdf_catalog(
    rows: Sequence[Mapping[str, object]],
    output_path: Path,
) -> pl.DataFrame:
    """Merge ``rows`` into ``output_path`` on ``(issuer_id, source_url)`` and write atomically."""
    incoming = (
        pl.DataFrame([dict(r) for r in rows], schema=DISCLOSURE_PDF_CATALOG_SCHEMA)
        if rows
        else pl.DataFrame(schema=DISCLOSURE_PDF_CATALOG_SCHEMA)
    )
    frames: list[pl.DataFrame] = []
    if output_path.is_file():
        existing = pl.read_parquet(output_path)
        cast_existing = existing.select(
            [
                pl.col(col).cast(dtype, strict=False).alias(col)
                for col, dtype in DISCLOSURE_PDF_CATALOG_SCHEMA.items()
            ]
        )
        frames.append(cast_existing)
    if not incoming.is_empty():
        frames.append(incoming)

    if frames:
        merged = (
            pl.concat(frames)
            .unique(subset=["issuer_id", "source_url"], keep="last")
            .sort(
                ["ticker", "published_at", "fiscal_year", "source_url"],
                descending=[False, True, True, False],
                nulls_last=True,
            )
        )
    else:
        merged = pl.DataFrame(schema=DISCLOSURE_PDF_CATALOG_SCHEMA)

    _write_catalog_atomic(merged, output_path)
    return merged


def build_disclosure_pdf_catalog(
    input_dir: Path,
    output_path: Path,
    *,
    issuer_id_by_ticker: Mapping[str, str] | None = None,
) -> dict[str, object]:
    """Build and atomically write ``disclosure_pdf_catalog.parquet`` from archived HTML files."""
    if not input_dir.is_dir():
        raise FileNotFoundError(f"CafeF BCTC HTML directory not found: {input_dir}")

    id_map = {
        str(k).strip().upper(): str(v).strip()
        for k, v in (issuer_id_by_ticker or {}).items()
    }
    html_files = sorted(input_dir.glob("*.html"))
    all_rows: list[dict[str, object]] = []
    for html_path in html_files:
        tk = html_path.stem.strip().upper()
        all_rows.extend(parse_cafef_html_file(html_path, issuer_id=id_map.get(tk, tk)))

    if all_rows:
        df = (
            pl.DataFrame(all_rows, schema=DISCLOSURE_PDF_CATALOG_SCHEMA)
            .unique(subset=["issuer_id", "source_url"], keep="first")
            .sort(
                ["ticker", "published_at", "fiscal_year", "source_url"],
                descending=[False, True, True, False],
                nulls_last=True,
            )
        )
    else:
        df = pl.DataFrame(schema=DISCLOSURE_PDF_CATALOG_SCHEMA)

    _write_catalog_atomic(df, output_path)
    dated_df = df.filter(pl.col("published_at").is_not_null())
    rows_2026 = (
        dated_df.filter(pl.col("published_at").dt.year() == 2026).height
        if not dated_df.is_empty()
        else 0
    )
    doc_type_counts = Counter(df["doc_type"].to_list()) if not df.is_empty() else {}
    return {
        "html_files": len(html_files),
        "total_rows": df.height,
        "unique_tickers": df["ticker"].n_unique() if not df.is_empty() else 0,
        "dated_rows": dated_df.height,
        "undated_rows": df.height - dated_df.height,
        "rows_2026": rows_2026,
        "doc_type_counts": dict(doc_type_counts),
        "output_path": str(output_path),
    }


__all__ = [
    "DISCLOSURE_PDF_CATALOG_SCHEMA",
    "build_disclosure_pdf_catalog",
    "classify_pdf_doc_type",
    "extract_pdf_catalog_rows_from_raw_archive",
    "infer_statement_scope",
    "parse_cafef_html_bytes",
    "parse_cafef_html_file",
    "parse_pdf_published_at",
    "parse_period_cell",
    "upsert_disclosure_pdf_catalog",
]
