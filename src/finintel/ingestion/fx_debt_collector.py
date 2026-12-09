"""Port 4 collector and PIT Parquet writer for disclosed net foreign-currency debt exposure."""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from datetime import UTC, date, datetime
import hashlib
import json
import logging
import math
import os
from pathlib import Path
import re
import time

import httpx
import polars as pl

from finintel.exceptions import ContractViolationError, TransientSourceError
from finintel.ingestion.ssrf_guard import (
    AGENT_PDF_ALLOWED_HOSTS,
    DEFAULT_ALLOWED_HOSTS,
    DEFAULT_HTTPS_TIMEOUT_SECONDS,
    MAX_HTML_JSON_BYTES,
    AddrInfoResolver,
    fetch_guarded_https_bytes,
    validate_https_allowlisted_url,
)
from finintel.ports.bonds import (
    FX_DEBT_EXPOSURE_KEY,
    FX_DEBT_EXPOSURE_SCHEMA,
    FxDebtExposureProvider,
    validate_fx_debt_exposure,
)

logger = logging.getLogger("finintel.ingestion.fx_debt_collector")

FX_DEBT_DEFAULT_ALLOWED_HOSTS: frozenset[str] = (
    DEFAULT_ALLOWED_HOSTS | AGENT_PDF_ALLOWED_HOSTS | frozenset({"cbonds.hnx.vn"})
)
_TICKER_RE = re.compile(r"^[A-Z0-9]{2,10}$")
_SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")


def _normalize_ticker(ticker: str) -> str:
    cleaned = ticker.strip().upper()
    if not _TICKER_RE.fullmatch(cleaned):
        raise ContractViolationError(f"Invalid ticker symbol: {ticker!r}.")
    return cleaned


def parse_fx_debt_exposure_payload(
    raw_bytes: bytes,
    *,
    default_issuer_id: str | None = None,
    default_ticker: str | None = None,
    default_as_of: date | None = None,
    source_provider: str = "configured_fx_feed",
    default_source_url: str | None = None,
) -> pl.DataFrame:
    """Parse and validate a verified JSON FX debt exposure payload."""
    payload_sha = hashlib.sha256(raw_bytes).hexdigest()
    try:
        decoded = json.loads(raw_bytes.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise ContractViolationError(
            "FX debt exposure payload is not valid UTF-8 JSON."
        ) from exc

    records_obj: object = decoded
    if isinstance(decoded, Mapping):
        records_obj = (
            decoded.get("data")
            if "data" in decoded
            else (decoded.get("items") if "items" in decoded else [decoded])
        )
    if not isinstance(records_obj, list):
        raise ContractViolationError(
            "FX debt exposure JSON must contain a list of records."
        )
    if not records_obj:
        return pl.DataFrame(schema=FX_DEBT_EXPOSURE_SCHEMA)

    rows: list[dict[str, object]] = []
    for raw_item in records_obj:
        if not isinstance(raw_item, Mapping):
            raise ContractViolationError(
                "Each FX debt exposure record must be a JSON object."
            )
        tk_raw = raw_item.get("ticker", default_ticker)
        if not isinstance(tk_raw, str) or not tk_raw.strip():
            raise ContractViolationError("FX debt exposure record is missing ticker.")
        clean_tk = _normalize_ticker(tk_raw)
        iid_raw = raw_item.get("issuer_id", default_issuer_id or clean_tk)
        if not isinstance(iid_raw, str) or not iid_raw.strip():
            raise ContractViolationError(
                "FX debt exposure record is missing issuer_id."
            )
        as_of_raw = raw_item.get("as_of_date")
        if isinstance(as_of_raw, str) and as_of_raw.strip():
            try:
                rec_as_of = date.fromisoformat(as_of_raw.strip()[:10])
            except ValueError as exc:
                raise ContractViolationError(
                    f"Invalid FX debt exposure as_of_date: {as_of_raw!r}."
                ) from exc
        elif default_as_of is not None:
            rec_as_of = default_as_of
        else:
            raise ContractViolationError(
                "FX debt exposure record is missing as_of_date."
            )

        scope = str(raw_item.get("statement_scope", "CONSOLIDATED")).strip().upper()
        ptype = str(raw_item.get("period_type", "QUARTER")).strip().upper()
        raw_net = raw_item.get("net_fx_debt_vnd")
        net_val: float | None
        if raw_net is None:
            net_val = None
        elif isinstance(raw_net, (int, float)) and not isinstance(raw_net, bool):
            net_val = float(raw_net)
        else:
            raise ContractViolationError(
                "net_fx_debt_vnd must be a finite number or null."
            )

        raw_ccy = raw_item.get("fx_currency")
        ccy = (
            str(raw_ccy).strip().upper()
            if isinstance(raw_ccy, str) and raw_ccy.strip()
            else None
        )

        raw_url = raw_item.get("source_url", default_source_url)
        if not isinstance(raw_url, str) or not raw_url.strip():
            raise ContractViolationError(
                "FX debt exposure record is missing https:// source_url."
            )
        clean_url, _ = validate_https_allowlisted_url(
            raw_url.strip(), allowed_hosts=FX_DEBT_DEFAULT_ALLOWED_HOSTS
        )
        raw_sha = raw_item.get("payload_sha256")
        rec_sha = (
            raw_sha.strip().lower()
            if isinstance(raw_sha, str) and _SHA256_RE.fullmatch(raw_sha.strip())
            else payload_sha
        )
        rec_provider = str(raw_item.get("source_provider", source_provider)).strip()
        rows.append(
            {
                "issuer_id": iid_raw.strip(),
                "ticker": clean_tk,
                "as_of_date": rec_as_of,
                "statement_scope": scope,
                "period_type": ptype,
                "net_fx_debt_vnd": net_val,
                "fx_currency": ccy,
                "source_provider": rec_provider,
                "source_url": clean_url,
                "payload_sha256": rec_sha,
            }
        )

    df = (
        pl.DataFrame(rows, schema=FX_DEBT_EXPOSURE_SCHEMA)
        .unique(subset=list(FX_DEBT_EXPOSURE_KEY), keep="last", maintain_order=True)
        .sort(list(FX_DEBT_EXPOSURE_KEY))
    )
    return validate_fx_debt_exposure(df)


class ConfiguredFxDebtExposureCollector(FxDebtExposureProvider):
    """Env/file-configured Port 4 FX debt exposure collector (zero fabricated data)."""

    def __init__(
        self,
        *,
        feed_path: Path | None = None,
        url_template: str | None = None,
        source_provider: str = "configured_fx_feed",
        allowed_hosts: Collection[str] = FX_DEBT_DEFAULT_ALLOWED_HOSTS,
        max_bytes: int = MAX_HTML_JSON_BYTES,
        timeout_seconds: float = DEFAULT_HTTPS_TIMEOUT_SECONDS,
        min_request_interval_seconds: float = 0.5,
        client: httpx.Client | None = None,
        resolver: AddrInfoResolver | None = None,
    ) -> None:
        if feed_path is None and not (url_template and url_template.strip()):
            raise ContractViolationError(
                "ConfiguredFxDebtExposureCollector requires either feed_path or url_template."
            )
        if not source_provider.strip():
            raise ContractViolationError("source_provider must not be empty.")
        if min_request_interval_seconds < 0.0 or not math.isfinite(
            min_request_interval_seconds
        ):
            raise ContractViolationError(
                "min_request_interval_seconds must be finite and >= 0."
            )
        effective_hosts = frozenset(
            h.strip().lower() for h in allowed_hosts if h.strip()
        )
        if url_template is not None and url_template.strip():
            sample_url = url_template.strip().format(
                ticker="HPG", as_of=date(2026, 1, 1).isoformat()
            )
            validate_https_allowlisted_url(sample_url, allowed_hosts=effective_hosts)
        if feed_path is not None and feed_path.is_symlink():
            raise ContractViolationError("FX debt feed_path cannot be a symbolic link.")

        self.feed_path = feed_path.resolve() if feed_path is not None else None
        self.url_template = (
            url_template.strip() if url_template and url_template.strip() else None
        )
        self.source_provider = source_provider.strip()
        self.allowed_hosts = effective_hosts
        self.max_bytes = max_bytes
        self.timeout_seconds = timeout_seconds
        self.min_request_interval_seconds = float(min_request_interval_seconds)
        self.client = client
        self.resolver = resolver
        self._last_request_monotonic: float | None = None

    @classmethod
    def from_env(
        cls,
        *,
        client: httpx.Client | None = None,
        resolver: AddrInfoResolver | None = None,
    ) -> ConfiguredFxDebtExposureCollector | None:
        """Build collector from ``FININTEL_FX_DEBT_*`` env vars, or ``None`` if unconfigured."""
        raw_feed = os.getenv("FININTEL_FX_DEBT_FEED_PATH", "").strip()
        raw_tmpl = os.getenv("FININTEL_FX_DEBT_URL_TEMPLATE", "").strip()
        if not raw_feed and not raw_tmpl:
            return None
        provider = (
            os.getenv("FININTEL_FX_DEBT_SOURCE_PROVIDER", "").strip()
            or "configured_fx_feed"
        )
        raw_hosts = os.getenv("FININTEL_FX_DEBT_ALLOWED_HOSTS", "").strip()
        hosts = (
            FX_DEBT_DEFAULT_ALLOWED_HOSTS
            | frozenset(h.strip().lower() for h in raw_hosts.split(",") if h.strip())
            if raw_hosts
            else FX_DEBT_DEFAULT_ALLOWED_HOSTS
        )
        return cls(
            feed_path=Path(raw_feed) if raw_feed else None,
            url_template=raw_tmpl if raw_tmpl else None,
            source_provider=provider,
            allowed_hosts=hosts,
            client=client,
            resolver=resolver,
        )

    def _pace_request(self) -> None:
        if self.min_request_interval_seconds <= 0.0:
            self._last_request_monotonic = time.monotonic()
            return
        now = time.monotonic()
        if self._last_request_monotonic is not None:
            remaining = self.min_request_interval_seconds - (
                now - self._last_request_monotonic
            )
            if remaining > 0.0:
                time.sleep(remaining)
        self._last_request_monotonic = time.monotonic()

    def fetch_fx_debt_exposure(
        self,
        *,
        tickers: Sequence[str] | None = None,
        as_of: date | None = None,
        issuer_id_by_ticker: Mapping[str, str] | None = None,
        isolate_ticker_errors: bool = False,
    ) -> pl.DataFrame:
        """Collect validated Port 4 FX debt exposure rows for ``tickers``."""
        resolved_as_of = as_of or datetime.now(tz=UTC).date()
        id_map = {k.strip().upper(): v for k, v in (issuer_id_by_ticker or {}).items()}
        clean_tickers = (
            list(dict.fromkeys(_normalize_ticker(t) for t in tickers))
            if tickers
            else []
        )

        if self.feed_path is not None:
            if not self.feed_path.is_file():
                raise ContractViolationError(
                    f"Configured FX debt feed file does not exist: {self.feed_path}"
                )
            parsed = parse_fx_debt_exposure_payload(
                self.feed_path.read_bytes(),
                default_as_of=resolved_as_of,
                source_provider=self.source_provider,
            )
            if id_map and not parsed.is_empty():
                parsed = parsed.with_columns(
                    pl.col("ticker")
                    .replace_strict(id_map, default=pl.col("issuer_id"))
                    .alias("issuer_id")
                )
            if clean_tickers:
                parsed = parsed.filter(pl.col("ticker").is_in(clean_tickers))
            if as_of is not None:
                parsed = parsed.filter(pl.col("as_of_date") <= as_of)
            return validate_fx_debt_exposure(parsed)

        if not clean_tickers or self.url_template is None:
            return pl.DataFrame(schema=FX_DEBT_EXPOSURE_SCHEMA)

        frames: list[pl.DataFrame] = []
        failed_count = 0
        for tk in clean_tickers:
            url = self.url_template.format(ticker=tk, as_of=resolved_as_of.isoformat())
            validate_https_allowlisted_url(url, allowed_hosts=self.allowed_hosts)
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
            except ContractViolationError:
                raise
            except Exception as exc:
                if not isolate_ticker_errors:
                    raise
                failed_count += 1
                logger.warning(
                    "FX debt exposure fetch isolated error for %s: %s",
                    tk,
                    type(exc).__name__,
                )
                continue
            try:
                frames.append(
                    parse_fx_debt_exposure_payload(
                        raw_bytes,
                        default_issuer_id=id_map.get(tk, tk),
                        default_ticker=tk,
                        default_as_of=resolved_as_of,
                        source_provider=self.source_provider,
                        default_source_url=url,
                    )
                )
            except Exception as exc:
                if not isolate_ticker_errors:
                    raise
                failed_count += 1
                logger.warning(
                    "FX debt exposure parse isolated error for %s: %s",
                    tk,
                    type(exc).__name__,
                )

        if (
            isolate_ticker_errors
            and len(clean_tickers) >= 5
            and failed_count >= max(1, int(0.8 * len(clean_tickers)))
        ):
            raise TransientSourceError(
                f"FX debt exposure upstream outage ({failed_count}/{len(clean_tickers)} tickers failed)."
            )

        if not frames:
            return pl.DataFrame(schema=FX_DEBT_EXPOSURE_SCHEMA)
        combined = (
            pl.concat(frames)
            .unique(subset=list(FX_DEBT_EXPOSURE_KEY), keep="last", maintain_order=True)
            .sort(list(FX_DEBT_EXPOSURE_KEY))
        )
        return validate_fx_debt_exposure(combined)


def write_fx_debt_exposure_parquet(
    frame: pl.DataFrame,
    target_path: Path,
    *,
    merge_existing: bool = True,
) -> Path:
    """Validate and atomically PIT-upsert ``bonds/fx_debt_exposure.parquet``."""
    validated = validate_fx_debt_exposure(frame)
    if merge_existing and target_path.is_file():
        existing = validate_fx_debt_exposure(pl.read_parquet(target_path))
        validated = validate_fx_debt_exposure(
            pl.concat([existing, validated])
            .unique(subset=list(FX_DEBT_EXPOSURE_KEY), keep="last", maintain_order=True)
            .sort(list(FX_DEBT_EXPOSURE_KEY))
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
    "ConfiguredFxDebtExposureCollector",
    "FX_DEBT_DEFAULT_ALLOWED_HOSTS",
    "parse_fx_debt_exposure_payload",
    "write_fx_debt_exposure_parquet",
]
