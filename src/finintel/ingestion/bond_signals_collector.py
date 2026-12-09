"""Real HNX Cbonds / commercial corporate bond signals collector (V3-31 / Port 4).

Verified Sources:
    - spec/v3/SPEC-v3-fx-stress-and-bond-signals.md (§1, §4, §5.1, §8)
    - Decree 153/2020/ND-CP & Decree 65/2022/ND-CP (HNX Cbonds corporate bond disclosure).
    - ``src/finintel/ingestion/ssrf_guard.py`` (OWASP SSRF allowlist & DNS global IP guard).
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import re
import time
from collections.abc import Collection, Mapping, Sequence
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import polars as pl

from finintel.exceptions import ContractViolationError, TransientSourceError
from finintel.ingestion.ssrf_guard import (
    DEFAULT_HTTPS_TIMEOUT_SECONDS,
    MAX_HTML_JSON_BYTES,
    AddrInfoResolver,
    fetch_guarded_https_bytes,
    validate_https_allowlisted_url,
)
from finintel.ports.bonds import (
    CORPORATE_BOND_SIGNALS_KEY,
    CORPORATE_BOND_SIGNALS_SCHEMA,
    CorporateBondSignalProvider,
    validate_corporate_bond_signals,
)

logger = logging.getLogger("finintel.ingestion.bond_signals_collector")

BOND_ALLOWED_HOSTS: frozenset[str] = frozenset(
    {
        "cbonds.hnx.vn",
        "hnx.vn",
        "www.hnx.vn",
        "api.fiinquant.vn",
        "finfo-api.vndirect.com.vn",
    }
)

DEFAULT_HNX_CBONDS_URL_TEMPLATE = (
    "https://cbonds.hnx.vn/api/v1/issuers/{ticker}/bond-signals?as_of={as_of}"
)
DEFAULT_MIN_REQUEST_INTERVAL_SECONDS = 1.75
_TICKER_RE = re.compile(r"^[A-Z0-9]{1,16}$")


def _normalize_ticker(raw: str) -> str:
    cleaned = raw.strip().upper()
    if not _TICKER_RE.fullmatch(cleaned):
        raise ContractViolationError(f"Invalid corporate bond ticker: {raw!r}.")
    return cleaned


def _parse_iso_or_dmy_date(raw: object) -> date | None:
    if raw is None:
        return None
    if isinstance(raw, date) and not isinstance(raw, datetime):
        return raw
    if isinstance(raw, datetime):
        return raw.date()
    if not isinstance(raw, str):
        return None
    text = raw.strip()
    if not text:
        return None
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(text[:10], fmt).date()
        except ValueError:
            continue
    return None


def _parse_non_negative_float(raw: object, *, field_name: str) -> float:
    if raw is None or isinstance(raw, bool):
        raise ContractViolationError(
            f"Bond signal payload missing finite numeric {field_name}."
        )
    if not isinstance(raw, (int, float, str)):
        raise ContractViolationError(
            f"Bond signal payload invalid {field_name}: {raw!r}."
        )
    val = float(raw)
    if not math.isfinite(val) or val < 0.0:
        raise ContractViolationError(
            f"Bond signal payload {field_name} must be finite and >= 0: {val!r}."
        )
    return val


def _extract_tranches(payload: object) -> list[Mapping[str, Any]] | None:
    if isinstance(payload, list):
        if all(isinstance(item, Mapping) for item in payload):
            return list(payload)
        raise ContractViolationError("Bond signal list payload must contain objects.")
    if not isinstance(payload, Mapping):
        raise ContractViolationError("Bond signal JSON payload must be an object/list.")
    for key in ("tranches", "bonds", "items", "data"):
        candidate = payload.get(key)
        if isinstance(candidate, list) and all(
            isinstance(item, Mapping) for item in candidate
        ):
            return list(candidate)
    return None


def parse_hnx_cbonds_payload(
    raw_bytes: bytes,
    *,
    issuer_id: str,
    ticker: str,
    as_of_date: date,
    source_provider: str,
    source_url: str,
) -> pl.DataFrame:
    """Parse real HNX Cbonds JSON bytes into a validated Port 4 single-row DataFrame."""
    clean_issuer = issuer_id.strip()
    clean_ticker = _normalize_ticker(ticker)
    clean_provider = source_provider.strip()
    clean_url = source_url.strip()
    if not clean_issuer:
        raise ContractViolationError("Bond signal record requires non-empty issuer_id.")
    if not clean_provider:
        raise ContractViolationError(
            "Bond signal record requires non-empty source_provider."
        )
    if not clean_url.startswith("https://"):
        raise ContractViolationError(
            "Bond signal record requires an https:// source_url."
        )
    if not raw_bytes:
        raise ContractViolationError("Bond signal response payload is empty.")

    payload_sha256 = hashlib.sha256(raw_bytes).hexdigest()
    try:
        decoded = json.loads(raw_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ContractViolationError(
            f"Invalid JSON payload from bond signal source {clean_url!r}."
        ) from exc

    tranches = _extract_tranches(decoded)
    horizon_end = as_of_date + timedelta(days=365)

    if tranches is not None:
        outstanding_sum = 0.0
        maturity_12m_sum = 0.0
        delay_flag = False
        for item in tranches:
            issue_dt = _parse_iso_or_dmy_date(
                item.get("issue_date") or item.get("issued_date")
            )
            if issue_dt is not None and issue_dt > as_of_date:
                # PIT guard: exclude future tranches issued after as_of_date.
                continue
            raw_amt = item.get("outstanding_value_vnd")
            if raw_amt is None:
                raw_amt = item.get("outstanding_bond_vnd")
            if raw_amt is None:
                raw_amt = item.get("remaining_principal_vnd")
            amt = _parse_non_negative_float(raw_amt, field_name="outstanding_value_vnd")
            outstanding_sum += amt

            mat_dt = _parse_iso_or_dmy_date(
                item.get("maturity_date") or item.get("due_date")
            )
            if mat_dt is not None and mat_dt <= horizon_end:
                maturity_12m_sum += amt

            raw_delay = item.get("payment_delay_flag")
            if raw_delay is None:
                raw_delay = item.get("bond_payment_delay_flag")
            if bool(raw_delay):
                delay_flag = True
    else:
        assert isinstance(decoded, Mapping)
        outstanding_sum = _parse_non_negative_float(
            decoded.get("outstanding_bond_vnd"),
            field_name="outstanding_bond_vnd",
        )
        maturity_12m_sum = _parse_non_negative_float(
            decoded.get("bond_maturity_12m_vnd"),
            field_name="bond_maturity_12m_vnd",
        )
        delay_flag = bool(
            decoded.get("bond_payment_delay_flag")
            or decoded.get("payment_delay_flag")
            or False
        )

    frame = pl.DataFrame(
        {
            "issuer_id": [clean_issuer],
            "ticker": [clean_ticker],
            "as_of_date": [as_of_date],
            "outstanding_bond_vnd": [float(outstanding_sum)],
            "bond_maturity_12m_vnd": [float(maturity_12m_sum)],
            "bond_payment_delay_flag": [bool(delay_flag)],
            "source_provider": [clean_provider],
            "source_url": [clean_url],
            "payload_sha256": [payload_sha256],
        },
        schema=CORPORATE_BOND_SIGNALS_SCHEMA,
    )
    return validate_corporate_bond_signals(frame)


class HnxCbondsCollector(CorporateBondSignalProvider):
    """SSRF-guarded Port 4 collector for HNX Cbonds / commercial corporate bond feeds."""

    def __init__(
        self,
        *,
        url_template: str = DEFAULT_HNX_CBONDS_URL_TEMPLATE,
        source_provider: str = "hnx_cbonds",
        allowed_hosts: Collection[str] = BOND_ALLOWED_HOSTS,
        max_bytes: int = MAX_HTML_JSON_BYTES,
        timeout_seconds: float = DEFAULT_HTTPS_TIMEOUT_SECONDS,
        min_request_interval_seconds: float = DEFAULT_MIN_REQUEST_INTERVAL_SECONDS,
        client: httpx.Client | None = None,
        resolver: AddrInfoResolver | None = None,
        feed_dir: Path | None = None,
    ) -> None:
        sample_url = url_template.format(
            ticker="HPG", as_of=date(2026, 1, 1).isoformat()
        )
        validate_https_allowlisted_url(sample_url, allowed_hosts=allowed_hosts)
        if not source_provider.strip():
            raise ContractViolationError("source_provider must not be empty.")
        if min_request_interval_seconds < 0.0 or not math.isfinite(
            min_request_interval_seconds
        ):
            raise ContractViolationError(
                "min_request_interval_seconds must be finite and >= 0."
            )
        if feed_dir is not None and feed_dir.is_symlink():
            raise ContractViolationError("Bond feed_dir cannot be a symbolic link.")
        self.url_template = url_template
        self.source_provider = source_provider.strip()
        self.allowed_hosts = frozenset(allowed_hosts)
        self.max_bytes = max_bytes
        self.timeout_seconds = timeout_seconds
        self.min_request_interval_seconds = float(min_request_interval_seconds)
        self.client = client
        self.resolver = resolver
        self.feed_dir = feed_dir.resolve() if feed_dir is not None else None
        self._last_request_monotonic: float | None = None

    @classmethod
    def from_env(
        cls,
        *,
        client: httpx.Client | None = None,
        resolver: AddrInfoResolver | None = None,
        min_request_interval_seconds: float = DEFAULT_MIN_REQUEST_INTERVAL_SECONDS,
    ) -> HnxCbondsCollector:
        """Build collector honoring ``FININTEL_CBONDS_*`` environment overrides."""
        tmpl = (
            os.getenv("FININTEL_CBONDS_URL_TEMPLATE", "").strip()
            or DEFAULT_HNX_CBONDS_URL_TEMPLATE
        )
        provider = (
            os.getenv("FININTEL_CBONDS_SOURCE_PROVIDER", "").strip() or "hnx_cbonds"
        )
        raw_hosts = os.getenv("FININTEL_CBONDS_ALLOWED_HOSTS", "").strip()
        hosts = (
            BOND_ALLOWED_HOSTS
            | frozenset(h.strip().lower() for h in raw_hosts.split(",") if h.strip())
            if raw_hosts
            else BOND_ALLOWED_HOSTS
        )
        raw_feed_dir = os.getenv("FININTEL_CBONDS_FEED_DIR", "").strip()
        return cls(
            url_template=tmpl,
            source_provider=provider,
            allowed_hosts=hosts,
            min_request_interval_seconds=min_request_interval_seconds,
            client=client,
            resolver=resolver,
            feed_dir=Path(raw_feed_dir) if raw_feed_dir else None,
        )

    def _pace_request(self) -> None:
        if self.min_request_interval_seconds <= 0.0:
            self._last_request_monotonic = time.monotonic()
            return
        now = time.monotonic()
        if self._last_request_monotonic is not None:
            elapsed = now - self._last_request_monotonic
            remaining = self.min_request_interval_seconds - elapsed
            if remaining > 0.0:
                time.sleep(remaining)
        self._last_request_monotonic = time.monotonic()

    def collect_ticker(
        self,
        ticker: str,
        *,
        issuer_id: str | None = None,
        as_of: date | None = None,
    ) -> pl.DataFrame:
        """Fetch and validate Port 4 bond signals for a single corporate issuer."""
        clean_ticker = _normalize_ticker(ticker)
        resolved_issuer = (issuer_id or clean_ticker).strip()
        resolved_as_of = as_of or datetime.now(tz=UTC).date()
        url = self.url_template.format(
            ticker=clean_ticker, as_of=resolved_as_of.isoformat()
        )
        if self.feed_dir is not None:
            local_json = (self.feed_dir / f"{clean_ticker}.json").resolve()
            if (
                local_json.is_relative_to(self.feed_dir)
                and not local_json.is_symlink()
                and local_json.is_file()
            ):
                return parse_hnx_cbonds_payload(
                    local_json.read_bytes(),
                    issuer_id=resolved_issuer,
                    ticker=clean_ticker,
                    as_of_date=resolved_as_of,
                    source_provider=self.source_provider,
                    source_url=url,
                )
        self._pace_request()
        raw_bytes = fetch_guarded_https_bytes(
            url,
            allowed_hosts=self.allowed_hosts,
            max_bytes=self.max_bytes,
            timeout_seconds=self.timeout_seconds,
            client=self.client,
            resolver=self.resolver,
        )
        return parse_hnx_cbonds_payload(
            raw_bytes,
            issuer_id=resolved_issuer,
            ticker=clean_ticker,
            as_of_date=resolved_as_of,
            source_provider=self.source_provider,
            source_url=url,
        )

    def fetch_bond_signals(
        self,
        *,
        tickers: Sequence[str] | None = None,
        as_of: date | None = None,
        issuer_id_by_ticker: Mapping[str, str] | None = None,
        isolate_ticker_errors: bool = False,
        max_retries: int = 0,
        circuit_breaker_threshold: int = 10,
    ) -> pl.DataFrame:
        """Collect validated Port 4 bond signals for ``tickers`` (empty schema when none)."""
        if not tickers:
            return pl.DataFrame(schema=CORPORATE_BOND_SIGNALS_SCHEMA)
        frames: list[pl.DataFrame] = []
        id_map = {k.strip().upper(): v for k, v in (issuer_id_by_ticker or {}).items()}
        clean_tickers = list(dict.fromkeys(_normalize_ticker(t) for t in tickers))
        resolved_as_of = as_of or datetime.now(tz=UTC).date()
        failed_tickers = 0
        consecutive_failures = 0

        for raw_ticker in clean_tickers:
            if not isolate_ticker_errors:
                frames.append(
                    self.collect_ticker(
                        raw_ticker,
                        issuer_id=id_map.get(raw_ticker, raw_ticker),
                        as_of=resolved_as_of,
                    )
                )
                continue

            if (
                circuit_breaker_threshold > 0
                and consecutive_failures >= circuit_breaker_threshold
            ):
                raise TransientSourceError(
                    f"Corporate bond signals circuit breaker tripped after "
                    f"{consecutive_failures} consecutive failures."
                )

            url = self.url_template.format(
                ticker=raw_ticker, as_of=resolved_as_of.isoformat()
            )
            raw_bytes: bytes | None = None
            if self.feed_dir is not None:
                local_json = (self.feed_dir / f"{raw_ticker}.json").resolve()
                if (
                    local_json.is_relative_to(self.feed_dir)
                    and not local_json.is_symlink()
                    and local_json.is_file()
                ):
                    raw_bytes = local_json.read_bytes()

            if raw_bytes is None:
                attempts = max(1, int(max_retries) + 1)
                for attempt_idx in range(attempts):
                    self._pace_request()
                    try:
                        raw_bytes = fetch_guarded_https_bytes(
                            url,
                            allowed_hosts=self.allowed_hosts,
                            max_bytes=self.max_bytes,
                            timeout_seconds=self.timeout_seconds,
                            client=self.client,
                            resolver=self.resolver,
                        )
                        break
                    except ContractViolationError:
                        raise
                    except Exception as exc:
                        if attempt_idx + 1 >= attempts:
                            logger.warning(
                                "Bond signals fetch isolated failure for %s: %s",
                                raw_ticker,
                                type(exc).__name__,
                            )
            if raw_bytes is None:
                failed_tickers += 1
                consecutive_failures += 1
                continue

            try:
                frames.append(
                    parse_hnx_cbonds_payload(
                        raw_bytes,
                        issuer_id=id_map.get(raw_ticker, raw_ticker),
                        ticker=raw_ticker,
                        as_of_date=resolved_as_of,
                        source_provider=self.source_provider,
                        source_url=url,
                    )
                )
                consecutive_failures = 0
            except Exception as exc:
                failed_tickers += 1
                consecutive_failures += 1
                logger.warning(
                    "Bond signals parse isolated failure for %s: %s",
                    raw_ticker,
                    type(exc).__name__,
                )

        if (
            isolate_ticker_errors
            and len(clean_tickers) >= 5
            and failed_tickers >= max(1, int(0.8 * len(clean_tickers)))
        ):
            raise TransientSourceError(
                f"Corporate bond signals upstream outage ({failed_tickers}/{len(clean_tickers)} tickers failed)."
            )

        combined = (
            pl.concat(frames)
            if frames
            else pl.DataFrame(schema=CORPORATE_BOND_SIGNALS_SCHEMA)
        )
        return validate_corporate_bond_signals(combined)


def write_bond_signals_parquet(
    frame: pl.DataFrame,
    target_path: Path,
    *,
    merge_existing: bool = True,
) -> Path:
    """Validate and atomically PIT-upsert ``corporate_bond_signals.parquet``."""
    validated = validate_corporate_bond_signals(frame)
    if merge_existing and target_path.is_file():
        existing = validate_corporate_bond_signals(pl.read_parquet(target_path))
        validated = validate_corporate_bond_signals(
            pl.concat([existing, validated])
            .unique(
                subset=list(CORPORATE_BOND_SIGNALS_KEY),
                keep="last",
                maintain_order=True,
            )
            .sort(list(CORPORATE_BOND_SIGNALS_KEY))
        )
    target_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target_path.with_suffix(".parquet.tmp")
    try:
        validated.write_parquet(tmp_path)
        os.replace(tmp_path, target_path)
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
    return target_path


__all__ = [
    "BOND_ALLOWED_HOSTS",
    "DEFAULT_HNX_CBONDS_URL_TEMPLATE",
    "HnxCbondsCollector",
    "parse_hnx_cbonds_payload",
    "write_bond_signals_parquet",
]
