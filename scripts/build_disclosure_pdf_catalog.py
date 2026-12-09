"""Offline CLI builder converting archived CafeF BCTC HTMLs into a PIT PDF catalog."""

from __future__ import annotations

import argparse
from collections.abc import Mapping
from pathlib import Path

from finintel.ingestion.pdf_catalog_builder import (
    DISCLOSURE_PDF_CATALOG_SCHEMA,
    build_disclosure_pdf_catalog as _build_catalog,
    classify_pdf_doc_type,
    extract_pdf_catalog_rows_from_raw_archive,
    infer_statement_scope,
    parse_cafef_html_bytes,
    parse_cafef_html_file,
    parse_pdf_published_at,
    parse_period_cell,
    upsert_disclosure_pdf_catalog,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_INPUT_DIR = (
    REPO_ROOT / "data" / "universe_600_800" / "raw_disclosures" / "cafef_bctc"
)
DEFAULT_OUTPUT_PATH = (
    REPO_ROOT / "data" / "regulatory_ledger" / "disclosure_pdf_catalog.parquet"
)


def build_disclosure_pdf_catalog(
    input_dir: Path = DEFAULT_INPUT_DIR,
    output_path: Path = DEFAULT_OUTPUT_PATH,
    *,
    issuer_id_by_ticker: Mapping[str, str] | None = None,
) -> dict[str, object]:
    """Build and atomically write ``disclosure_pdf_catalog.parquet`` from archived HTML files."""
    return _build_catalog(
        input_dir,
        output_path,
        issuer_id_by_ticker=issuer_id_by_ticker,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Build static PIT disclosure PDF catalog from archived CafeF BCTC HTMLs."
    )
    parser.add_argument(
        "--input-dir",
        type=Path,
        default=DEFAULT_INPUT_DIR,
        help="Read-only directory containing archived CafeF BCTC *.html files.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT_PATH,
        help="Destination Parquet path for disclosure_pdf_catalog.parquet.",
    )
    args = parser.parse_args(argv)
    summary = build_disclosure_pdf_catalog(args.input_dir, args.output)
    print(
        f"Built disclosure PDF catalog: rows={summary['total_rows']}, "
        f"tickers={summary['unique_tickers']}, dated={summary['dated_rows']}, "
        f"undated={summary['undated_rows']}, rows_2026={summary['rows_2026']}, "
        f"doc_types={summary['doc_type_counts']} -> {summary['output_path']}"
    )
    return 0


__all__ = [
    "DEFAULT_INPUT_DIR",
    "DEFAULT_OUTPUT_PATH",
    "DISCLOSURE_PDF_CATALOG_SCHEMA",
    "REPO_ROOT",
    "build_disclosure_pdf_catalog",
    "classify_pdf_doc_type",
    "extract_pdf_catalog_rows_from_raw_archive",
    "infer_statement_scope",
    "main",
    "parse_cafef_html_bytes",
    "parse_cafef_html_file",
    "parse_pdf_published_at",
    "parse_period_cell",
    "upsert_disclosure_pdf_catalog",
]


if __name__ == "__main__":
    raise SystemExit(main())
