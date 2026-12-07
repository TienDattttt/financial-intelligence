"""Seed the corporate issuer reference from FHSC's sector and stock catalog."""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Iterable, Mapping, Sequence
from datetime import date, datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any
from zoneinfo import ZoneInfo

import polars as pl

from finintel.exceptions import ContractViolationError, RateLimitOrCircuitOpenError
from finintel.pipeline.health import (
    DEFAULT_FHSC_HOST,
    DEFAULT_FHSC_MIN_INTERVAL_SECONDS,
    fhsc_retried_rate_limit,
    fhsc_source_errors,
    load_fhsc_source,
)
from finintel.pipeline.state_store import StateStore
from finintel.storage.schemas import ISSUERS_SCHEMA, canonicalize_table

logger = logging.getLogger(__name__)
_SECTOR_SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
_SAFE_CODE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")
_SAFE_TICKER = re.compile(r"[A-Z0-9]{1,10}")
_ASCII_CONTROL_TO_SPACE = re.compile(r"[\t\r\n]+")
_ASCII_CONTROL_STRIP = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]+")
_HTML_TAG = re.compile(r"<[^<>]*>")
_MULTI_SPACE = re.compile(r"\s{2,}")
_EXCHANGES = {"HOSE": "HOSE", "HSX": "HOSE", "HNX": "HNX", "UPCOM": "UPCOM"}


def sanitize_issuer_text(value: str) -> str:
    """Strip HTML tags, angle brackets, and ASCII control chars from external metadata."""
    cleaned = _ASCII_CONTROL_TO_SPACE.sub(" ", value)
    cleaned = _ASCII_CONTROL_STRIP.sub("", cleaned)
    while True:
        next_cleaned = _HTML_TAG.sub("", cleaned)
        if next_cleaned == cleaned:
            break
        cleaned = next_cleaned
    cleaned = cleaned.replace("<", "").replace(">", "")
    return _MULTI_SPACE.sub(" ", cleaned).strip()


def _required_text(row: Mapping[str, object], *keys: str) -> str:
    for key in keys:
        value = row.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    raise ContractViolationError(f"FHSC issuer catalog is missing {keys[0]!r}.")


def _sanitized_text(row: Mapping[str, object], *keys: str) -> str:
    for key in keys:
        value = row.get(key)
        if isinstance(value, str) and value.strip():
            cleaned = sanitize_issuer_text(value)
            if cleaned:
                return cleaned
    raise ContractViolationError(
        f"FHSC issuer catalog is missing or has invalid {keys[0]!r}."
    )


def _fhsc_items(body: object) -> tuple[list[Mapping[str, object]], int, int, int]:
    if not isinstance(body, dict) or body.get("error_code") != "0":
        raise ContractViolationError("FHSC issuer catalog request did not succeed.")
    data = body.get("data")
    if not isinstance(data, dict):
        raise ContractViolationError("FHSC issuer catalog response is missing data.")
    rows, page, size, total = (
        data.get(k) for k in ("items", "page", "page_size", "total")
    )
    if (
        not isinstance(rows, list)
        or any(not isinstance(row, dict) for row in rows)
        or type(page) is not int
        or type(size) is not int
        or type(total) is not int
        or page < 1
        or not 1 <= size <= 50
        or total < 0
        or len(rows) != max(0, min(size, total - (page - 1) * size))
    ):
        raise ContractViolationError("FHSC issuer catalog pagination is inconsistent.")
    return rows, page, size, total


def _download_catalog(
    state: StateStore, *, desired: set[str]
) -> list[Mapping[str, object]]:
    """Use FHSC's authenticated sector hierarchy and constituent operations."""
    state.initialize()
    with load_fhsc_source() as source:

        def fetch(operation: str, *, page: int | None = None, **params: Any) -> object:
            state.acquire_host_pacing_slot(
                DEFAULT_FHSC_HOST,
                min_interval_seconds=DEFAULT_FHSC_MIN_INTERVAL_SECONDS,
            )
            with fhsc_source_errors():
                response = source.raw(operation, only_page=page, **params)
            if len(response) != 1:
                raise ContractViolationError(
                    "FHSC issuer catalog returned an unexpected envelope count."
                )
            envelope = response[0]
            if fhsc_retried_rate_limit(envelope):
                raise RateLimitOrCircuitOpenError(
                    "FHSC is throttling issuer catalog requests."
                )
            return envelope.body

        def load_rows(
            operation: str, **params: str | int
        ) -> Iterable[Mapping[str, object]]:
            expected: tuple[int, int] | None = None
            for requested_page in range(1, 101):
                body = fetch(operation, page=requested_page, page_size=50, **params)
                rows, page, size, total = _fhsc_items(body)
                if page != requested_page or (
                    expected is not None and expected != (size, total)
                ):
                    raise ContractViolationError(
                        "FHSC issuer catalog changed during paging. Retry the import."
                    )
                expected = (size, total)
                yield from rows
                if page * size >= total:
                    return
            raise ContractViolationError(
                "FHSC issuer catalog exceeded its permitted page limit."
            )

        def load_company_part(part: str, ticker: str) -> Mapping[str, object]:
            body = fetch(f"stocks/{{symbol}}/{part}", symbol=ticker)
            if (
                not isinstance(body, dict)
                or body.get("error_code") != "0"
                or not isinstance(body.get("data"), dict)
            ):
                raise ContractViolationError(
                    "FHSC returned an invalid issuer profile or listing."
                )
            data: Mapping[str, object] = body["data"]
            if _required_text(data, "symbol", "ticker").upper() != ticker:
                raise ContractViolationError(
                    "FHSC issuer profile or listing returned another ticker."
                )
            return data

        catalog: list[Mapping[str, object]] = []
        if len(desired) <= 5:
            for ticker in sorted(desired):
                profile = load_company_part("profile", ticker)
                sectors = profile.get("sector")
                if not isinstance(sectors, list):
                    raise ContractViolationError(
                        f"FHSC issuer profile lacks a sector list for {ticker}."
                    )
                by_level = {
                    sector.get("level"): sector
                    for sector in sectors
                    if isinstance(sector, dict) and type(sector.get("level")) is int
                }
                if 1 not in by_level or 3 not in by_level:
                    continue
                profile_sector, profile_group = by_level[1], by_level[3]
                listing = load_company_part("listing", ticker)
                catalog.append(
                    {
                        "ticker": ticker,
                        "exchange": _required_text(listing, "exchange"),
                        "company_name_vn": _sanitized_text(profile, "name_vn"),
                        "icb_code_level2": _required_text(profile_sector, "slug"),
                        "icb_name_level2": _sanitized_text(profile_sector, "name"),
                        "icb_code_level3": _required_text(profile_group, "slug"),
                        "icb_name_level3": _sanitized_text(profile_group, "name"),
                    }
                )
            return catalog
        for sector in load_rows("sectors", level=1, fields="sector,name"):
            sector_slug = _required_text(sector, "sector")
            if not _SECTOR_SLUG.fullmatch(sector_slug):
                raise ContractViolationError(
                    "FHSC issuer catalog returned an invalid sector slug."
                )
            if sector_slug == "financials":
                continue
            sector_name = _sanitized_text(sector, "name")
            groups = load_rows(
                "sectors", level=3, parent=sector_slug, fields="sector,name"
            )
            for group in groups:
                group_slug = _required_text(group, "sector")
                if not _SECTOR_SLUG.fullmatch(group_slug):
                    raise ContractViolationError(
                        "FHSC issuer catalog returned an invalid industry slug."
                    )
                group_name = _sanitized_text(group, "name")
                for stock in load_rows("sectors/{slug}/constituents", slug=group_slug):
                    ticker = _required_text(stock, "symbol", "ticker").upper()
                    if ticker in desired:
                        catalog.append(
                            {
                                "ticker": ticker,
                                "exchange": _required_text(stock, "exchange"),
                                "company_name_vn": _sanitized_text(
                                    stock, "name", "short_name", "company_name"
                                ),
                                "icb_code_level2": sector_slug,
                                "icb_name_level2": sector_name,
                                "icb_code_level3": group_slug,
                                "icb_name_level3": group_name,
                            }
                        )
        return catalog


def _read_catalog(path: Path) -> Iterable[Mapping[str, object]]:
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ContractViolationError(
            "Unable to read archived FHSC issuer catalog."
        ) from exc
    tickers = document.get("tickers") if isinstance(document, dict) else None
    if not isinstance(tickers, dict) or any(
        not isinstance(row, dict) for row in tickers.values()
    ):
        raise ContractViolationError(
            "Archived FHSC issuer catalog must contain a ticker mapping."
        )
    return tuple(tickers.values())


def bootstrap_issuer_reference(
    output: Path,
    *,
    tickers: Sequence[str],
    state: StateStore,
    archived_catalog: Path | None = None,
    archive_as_of: date | None = None,
) -> tuple[str, ...]:
    """Atomically seed the requested corporate cohort, preserving an existing reference."""
    if output.is_file():
        return ()
    desired = {ticker.strip().upper() for ticker in tickers if ticker.strip()}
    if not desired:
        raise ContractViolationError(
            "The issuer bootstrap requires a nonempty corporate ticker cohort."
        )
    if archived_catalog is not None:
        if archive_as_of is None:
            raise ContractViolationError(
                "Archived FHSC catalog requires its original as-of date."
            )
        catalog = _read_catalog(archived_catalog)
        industry_date = archive_as_of
    else:
        catalog = _download_catalog(state, desired=desired)
        industry_date = datetime.now(ZoneInfo("Asia/Ho_Chi_Minh")).date()

    issuer_rows: dict[str, dict[str, object]] = {}
    for row in catalog:
        ticker = _required_text(row, "ticker").upper()
        if ticker not in desired:
            continue
        if not _SAFE_TICKER.fullmatch(ticker):
            raise ContractViolationError(
                f"FHSC issuer catalog returned an invalid ticker {ticker!r}."
            )
        sector = _required_text(row, "icb_code_level2")
        icb_code_level3 = _required_text(row, "icb_code_level3")
        if not _SAFE_CODE.fullmatch(sector) or not _SAFE_CODE.fullmatch(
            icb_code_level3
        ):
            raise ContractViolationError(
                f"FHSC issuer catalog returned an invalid sector code for {ticker}."
            )
        exchange = _EXCHANGES.get(_required_text(row, "exchange").upper())
        if sector == "financials" or exchange is None:
            continue
        issuer = {
            "issuer_id": ticker,
            "ticker": ticker,
            "exchange": exchange,
            "company_name_vn": _sanitized_text(row, "company_name_vn"),
            "accounting_regime": "CORPORATE",
            "icb_code_level2": sector,
            "icb_name_level2": _sanitized_text(row, "icb_name_level2"),
            "icb_code_level3": icb_code_level3,
            "icb_name_level3": _sanitized_text(row, "icb_name_level3"),
            "industry_snapshot_date": industry_date,
            "delisted_date": None,
        }
        if issuer_rows.setdefault(ticker, issuer) != issuer:
            raise ContractViolationError(
                f"Conflicting FHSC issuer catalog rows for {ticker}."
            )
    if not issuer_rows:
        raise ContractViolationError(
            "FHSC returned no corporate issuer metadata for the requested cohort."
        )
    if desired - issuer_rows.keys():
        logger.warning(
            "FHSC corporate reference matched %d/%d requested tickers.",
            len(issuer_rows),
            len(desired),
        )

    table = canonicalize_table(
        pl.DataFrame(list(issuer_rows.values()), schema=ISSUERS_SCHEMA), ISSUERS_SCHEMA
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(
        dir=output.parent, suffix=".parquet", delete=False
    ) as temporary:
        temp_path = Path(temporary.name)
    try:
        table.write_parquet(temp_path)
        temp_path.replace(output)
    finally:
        temp_path.unlink(missing_ok=True)
    return tuple(sorted(issuer_rows))
