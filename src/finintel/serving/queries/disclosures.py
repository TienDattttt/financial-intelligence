"""Headless read-only Extension Port query mixin for leading disclosures and PDF catalog.

Verified Sources:
- DuckDB Python API & Multithreading (``duckdb==1.4.2``, non-owning ``conn.cursor()``):
  https://duckdb.org/docs/stable/guides/python/multiple_threads
- DuckLake Official Documentation (time travel ``AT (VERSION => ...)``):
  https://ducklake.select/docs/stable/
- Circular 96/2020/TT-BTC (Articles 10 & 14) & Circular 68/2024/TT-BTC — Vietnam
  public disclosure timeliness and Point-in-Time (PIT) causality rules.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from pathlib import Path

import duckdb
import polars as pl

from finintel.serving.queries._cache import (
    _QueryServiceBase,
    _pad_schema_columns,
    _resolve_issuer_row,
)
from finintel.serving.queries._helpers import (
    build_port_candidate_roots,
    load_port_parquet_for_issuer,
)

_REG_DIR = Path("regulatory_ledger")
LEADING_DISCLOSURE_EVENTS_LIVE_REL_PATH = _REG_DIR / "leading_disclosure_events.parquet"
LEADING_DISCLOSURE_EVENTS_REL_PATH = _REG_DIR / "leading_disclosure_events_685.parquet"
DISCLOSURE_PDF_CATALOG_REL_PATH = _REG_DIR / "disclosure_pdf_catalog.parquet"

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


def _validate_optional_as_of(as_of: date | None) -> None:
    if as_of is not None and type(as_of) is not date:
        raise TypeError("as_of must be a datetime.date instance or None.")


def _validate_optional_limit(limit: int | None) -> None:
    if limit is not None and (
        isinstance(limit, bool) or not isinstance(limit, int) or limit < 1
    ):
        raise ValueError("limit must be a positive integer or None.")


def _normalize_upper_filters(values: Sequence[str] | None) -> list[str] | None:
    if values is None:
        return None
    if isinstance(values, (str, bytes)):
        raise TypeError("Filter collection must be a sequence of strings, not str.")
    cleaned = [v.strip().upper() for v in values if isinstance(v, str) and v.strip()]
    return list(dict.fromkeys(cleaned))


def _load_leading_disclosure_frame(
    issuer_id: str, roots: Sequence[Path]
) -> pl.DataFrame | None:
    rels = (LEADING_DISCLOSURE_EVENTS_LIVE_REL_PATH, LEADING_DISCLOSURE_EVENTS_REL_PATH)
    for root in roots:
        ranked = sorted(
            (
                ((root / rel).stat().st_mtime_ns, -idx, rel)
                for idx, rel in enumerate(rels)
                if (root / rel).is_file()
            ),
            reverse=True,
        )
        for _, _, chosen_rel in ranked:
            frame = load_port_parquet_for_issuer(
                rel_parquet_path=chosen_rel,
                issuer_id=issuer_id,
                candidate_roots=(root,),
            )
            if frame is not None:
                return frame
    return None


class DisclosuresQueryMixin(_QueryServiceBase):
    """PIT-safe Extension Port queries over leading disclosure events and static PDF catalog."""

    def _resolve_issuer_and_roots(
        self,
        clean_ticker: str,
        port_data_root: Path | None,
        connection: duckdb.DuckDBPyConnection | None,
    ) -> tuple[str, tuple[Path, ...]]:
        with self.repository.snapshot_session(connection=connection) as pinned:
            issuer_row = _resolve_issuer_row(
                pinned,
                clean_ticker,
                columns=("issuer_id", "ticker"),
                connection=connection,
            )
            roots = build_port_candidate_roots(
                self.repository._source, pinned._source, port_data_root=port_data_root
            )
        return str(issuer_row["issuer_id"]), tuple(roots)

    def get_leading_disclosure_events(
        self,
        ticker: str,
        *,
        as_of: date | None = None,
        signal_types: Sequence[str] | None = None,
        limit: int | None = None,
        port_data_root: Path | None = None,
        connection: duckdb.DuckDBPyConnection | None = None,
    ) -> pl.DataFrame:
        """Read PIT-filtered leading disclosure events for one issuer (Extension Port B-03)."""
        clean_ticker = ticker.strip().upper()
        if not clean_ticker:
            raise ValueError("Ticker must not be empty.")
        _validate_optional_as_of(as_of)
        _validate_optional_limit(limit)
        target_signals = _normalize_upper_filters(signal_types)
        issuer_id, roots = self._resolve_issuer_and_roots(
            clean_ticker, port_data_root, connection
        )
        frame = _load_leading_disclosure_frame(issuer_id, roots)
        if frame is None or frame.is_empty():
            return pl.DataFrame(schema=LEADING_DISCLOSURE_EVENTS_SCHEMA)

        if as_of is not None:
            if "event_date" not in frame.columns:
                return pl.DataFrame(schema=LEADING_DISCLOSURE_EVENTS_SCHEMA)
            frame = frame.filter(
                pl.col("event_date").is_not_null() & (pl.col("event_date") <= as_of)
            )
        if target_signals is not None:
            if not target_signals or "signal_type" not in frame.columns:
                return pl.DataFrame(schema=LEADING_DISCLOSURE_EVENTS_SCHEMA)
            frame = frame.filter(pl.col("signal_type").is_in(target_signals))
        if frame.is_empty():
            return pl.DataFrame(schema=LEADING_DISCLOSURE_EVENTS_SCHEMA)

        sorted_df = _pad_schema_columns(frame, LEADING_DISCLOSURE_EVENTS_SCHEMA).sort(
            ["event_date", "signal_type", "source_url"],
            descending=[True, False, False],
            nulls_last=True,
        )
        return sorted_df.head(limit) if limit is not None else sorted_df

    def get_disclosure_pdf_catalog(
        self,
        ticker: str,
        *,
        as_of: date | None = None,
        strict_pit: bool = True,
        doc_types: Sequence[str] | None = None,
        fiscal_year: int | None = None,
        limit: int | None = None,
        port_data_root: Path | None = None,
        connection: duckdb.DuckDBPyConnection | None = None,
    ) -> pl.DataFrame:
        """Read PIT-filtered static PDF disclosure catalog rows for one issuer."""
        clean_ticker = ticker.strip().upper()
        if not clean_ticker:
            raise ValueError("Ticker must not be empty.")
        _validate_optional_as_of(as_of)
        if type(strict_pit) is not bool:
            raise TypeError("strict_pit must be a bool.")
        if fiscal_year is not None and (
            isinstance(fiscal_year, bool) or not isinstance(fiscal_year, int)
        ):
            raise ValueError("fiscal_year must be an integer or None.")
        _validate_optional_limit(limit)
        target_doc_types = _normalize_upper_filters(doc_types)
        issuer_id, roots = self._resolve_issuer_and_roots(
            clean_ticker, port_data_root, connection
        )
        frame = load_port_parquet_for_issuer(
            rel_parquet_path=DISCLOSURE_PDF_CATALOG_REL_PATH,
            issuer_id=issuer_id,
            candidate_roots=roots,
        )
        if frame is None or frame.is_empty():
            return pl.DataFrame(schema=DISCLOSURE_PDF_CATALOG_SCHEMA)

        if strict_pit:
            if "published_at" not in frame.columns:
                return pl.DataFrame(schema=DISCLOSURE_PDF_CATALOG_SCHEMA)
            pit_expr = pl.col("published_at").is_not_null()
            if "published_at_basis" in frame.columns:
                pit_expr = pit_expr & (pl.col("published_at_basis") != "UNDATED")
            if as_of is not None:
                pit_expr = pit_expr & (pl.col("published_at") <= as_of)
            frame = frame.filter(pit_expr)
        elif as_of is not None:
            if "published_at" not in frame.columns:
                return pl.DataFrame(schema=DISCLOSURE_PDF_CATALOG_SCHEMA)
            frame = frame.filter(
                pl.col("published_at").is_null() | (pl.col("published_at") <= as_of)
            )

        if target_doc_types is not None:
            if not target_doc_types or "doc_type" not in frame.columns:
                return pl.DataFrame(schema=DISCLOSURE_PDF_CATALOG_SCHEMA)
            frame = frame.filter(pl.col("doc_type").is_in(target_doc_types))
        if fiscal_year is not None:
            if "fiscal_year" not in frame.columns:
                return pl.DataFrame(schema=DISCLOSURE_PDF_CATALOG_SCHEMA)
            frame = frame.filter(pl.col("fiscal_year") == fiscal_year)

        if frame.is_empty():
            return pl.DataFrame(schema=DISCLOSURE_PDF_CATALOG_SCHEMA)

        padded = _pad_schema_columns(frame, DISCLOSURE_PDF_CATALOG_SCHEMA)
        sorted_df = padded.sort(
            ["published_at", "fiscal_year", "fiscal_quarter", "source_url"],
            descending=[True, True, True, False],
            nulls_last=True,
        )
        return sorted_df.head(limit) if limit is not None else sorted_df


__all__ = [
    "DISCLOSURE_PDF_CATALOG_REL_PATH",
    "DISCLOSURE_PDF_CATALOG_SCHEMA",
    "DisclosuresQueryMixin",
    "LEADING_DISCLOSURE_EVENTS_REL_PATH",
    "LEADING_DISCLOSURE_EVENTS_SCHEMA",
]
