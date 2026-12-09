"""Online-gated Vietcap IQ supplement JSON cache collector (Port 2 / A3)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass
import json
import logging
import os
from pathlib import Path
import re
from typing import Any, Protocol
from urllib.parse import parse_qs, urlsplit

from finintel.exceptions import ContractViolationError, TransientSourceError
from finintel.ingestion.vietcap_supplement import VIETCAP_SECTION_URL_TEMPLATE

logger = logging.getLogger("finintel.ingestion.vietcap_supplement_collector")

DEFAULT_VIETCAP_SUPPLEMENT_SECTIONS: tuple[str, ...] = (
    "NOTE",
    "CASH_FLOW",
    "INCOME_STATEMENT",
    "BALANCE_SHEET",
)
_TICKER_RE = re.compile(r"^[A-Z0-9]{2,10}$")
_VIETCAP_PATH_TICKER_RE = re.compile(
    r"/company/([A-Za-z0-9]{2,10})/financial-statement",
    re.IGNORECASE,
)


class DisclosureFetcherProtocol(Protocol):
    """Structural protocol for SSRF-guarded Vietcap IQ payload fetching."""

    def session(self) -> AbstractContextManager[Any]: ...

    def fetch_bytes(
        self,
        url: str,
        *,
        state_store: Any = None,
    ) -> bytes: ...


@dataclass(frozen=True)
class VietcapSupplementSyncSummary:
    """Summary metrics for an online/archive Vietcap IQ supplement sync pass."""

    attempted_tickers: int
    failed_tickers: int
    fetched_files: int
    hydrated_from_archive: int


def _atomic_write_bytes(target: Path, payload: bytes) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target.with_suffix(target.suffix + ".tmp")
    try:
        tmp_path.write_bytes(payload)
        os.replace(tmp_path, target)
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass


def _extract_vietcap_ticker_from_url(source_url: str) -> str | None:
    parsed = urlsplit(source_url)
    match = _VIETCAP_PATH_TICKER_RE.search(parsed.path)
    if match is not None:
        cand = match[1].strip().upper()
        if _TICKER_RE.fullmatch(cand):
            return cand
    for key, vals in parse_qs(parsed.query).items():
        if key.lower() in {"ticker", "symbol", "sym"}:
            for val in vals:
                cand = val.strip().upper()
                if _TICKER_RE.fullmatch(cand):
                    return cand
    return None


def hydrate_vietcap_bs_caches_from_raw_archive(
    *,
    raw_root: Path,
    bs_cache_dir: Path,
    tickers: Sequence[str] | None = None,
) -> int:
    """Hydrate missing ``raw_disclosures/vietcap_iq/<TICKER>.json`` files from ``RawArchive``."""
    prov_dir = raw_root / "provenance"
    if not prov_dir.is_dir():
        return 0
    allowed = (
        {t.strip().upper() for t in tickers if t.strip()}
        if tickers is not None
        else None
    )
    resolved_root = raw_root.resolve()
    hydrated = 0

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
        if attrs.get("disclosure_source") != "vietcap_iq":
            continue
        source_url = attrs.get("source_url")
        raw_rel = receipt.get("raw_archive_path")
        if not isinstance(source_url, str) or not isinstance(raw_rel, str):
            continue
        tk = _extract_vietcap_ticker_from_url(source_url)
        if tk is None or (allowed is not None and tk not in allowed):
            continue
        dest = bs_cache_dir / f"{tk}.json"
        if dest.is_file():
            continue
        payload_path = (raw_root / raw_rel).resolve()
        if (
            not payload_path.is_relative_to(resolved_root)
            or payload_path.is_symlink()
            or not payload_path.is_file()
        ):
            continue
        try:
            raw_bytes = payload_path.read_bytes()
            decoded = json.loads(raw_bytes.decode("utf-8"))
        except (OSError, UnicodeDecodeError, ValueError):
            continue
        if not isinstance(decoded, Mapping):
            continue
        _atomic_write_bytes(dest, raw_bytes)
        hydrated += 1
    return hydrated


def sync_vietcap_supplement_json_caches(
    *,
    data_root: Path,
    tickers: Sequence[str],
    fetcher: DisclosureFetcherProtocol,
    state_store: Any = None,
    sections: Sequence[str] = DEFAULT_VIETCAP_SUPPLEMENT_SECTIONS,
) -> VietcapSupplementSyncSummary:
    """Fetch Vietcap IQ section JSONs into ``data_root / raw_disclosures`` with outage protection."""
    clean_tickers: list[str] = []
    for raw_tk in tickers:
        tk = raw_tk.strip().upper()
        if not _TICKER_RE.fullmatch(tk):
            raise ContractViolationError(
                f"Invalid Vietcap supplement ticker: {raw_tk!r}."
            )
        if tk not in clean_tickers:
            clean_tickers.append(tk)

    if not clean_tickers:
        return VietcapSupplementSyncSummary(0, 0, 0, 0)

    supp_dir = data_root / "raw_disclosures" / "vietcap_supplement"
    bs_dir = data_root / "raw_disclosures" / "vietcap_iq"
    hydrated = hydrate_vietcap_bs_caches_from_raw_archive(
        raw_root=data_root / "raw",
        bs_cache_dir=bs_dir,
        tickers=clean_tickers,
    )

    fetched_files = 0
    failed_tickers = 0
    clean_sections = tuple(s.strip().upper() for s in sections if s.strip())

    with fetcher.session():
        for tk in clean_tickers:
            ticker_failed = False
            for sec in clean_sections:
                url = VIETCAP_SECTION_URL_TEMPLATE.format(ticker=tk, section=sec)
                dest = (
                    bs_dir / f"{tk}.json"
                    if sec == "BALANCE_SHEET"
                    else supp_dir / sec / f"{tk}.json"
                )
                try:
                    raw_bytes = fetcher.fetch_bytes(url, state_store=state_store)
                except ContractViolationError:
                    raise
                except Exception as exc:
                    ticker_failed = True
                    logger.warning(
                        "Vietcap supplement fetch failed for %s (%s): %s",
                        tk,
                        sec,
                        type(exc).__name__,
                    )
                    continue
                try:
                    decoded = json.loads(raw_bytes.decode("utf-8"))
                except (UnicodeDecodeError, ValueError):
                    ticker_failed = True
                    continue
                if not isinstance(decoded, Mapping):
                    ticker_failed = True
                    continue
                _atomic_write_bytes(dest, raw_bytes)
                fetched_files += 1
            if ticker_failed:
                failed_tickers += 1

    if failed_tickers >= max(1, int(0.8 * len(clean_tickers))) and (
        len(clean_tickers) >= 5 or fetched_files == 0
    ):
        raise TransientSourceError(
            f"Vietcap IQ supplement upstream outage ({failed_tickers}/{len(clean_tickers)} tickers failed)."
        )

    return VietcapSupplementSyncSummary(
        attempted_tickers=len(clean_tickers),
        failed_tickers=failed_tickers,
        fetched_files=fetched_files,
        hydrated_from_archive=hydrated,
    )


__all__ = [
    "DEFAULT_VIETCAP_SUPPLEMENT_SECTIONS",
    "DisclosureFetcherProtocol",
    "VietcapSupplementSyncSummary",
    "hydrate_vietcap_bs_caches_from_raw_archive",
    "sync_vietcap_supplement_json_caches",
]
