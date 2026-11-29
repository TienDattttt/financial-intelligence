"""Bounded in-process L1b cache for PIT market-price risk overlays.

Verified Sources:
- Python Standard Library ``threading.Lock`` (Python 3.11):
  https://docs.python.org/3.11/library/threading.html#lock-objects
- FinIntel Layer 5 Serving Architecture (snapshot-versioned immutable cache keys).
"""

from __future__ import annotations

import threading
from collections.abc import Sequence
from datetime import date
from pathlib import Path
from typing import Any

_OVERLAY_LOCK = threading.Lock()
_OVERLAY_CACHE: dict[tuple[object, ...], dict[str, Any]] = {}
_MAX_OVERLAY_CACHE = 64


def build_overlay_cache_key(
    snap_key: tuple[object, ...] | None,
    issuer_id: str,
    statement_scope: str,
    as_of: date | None,
    candidate_roots: Sequence[Path],
) -> tuple[object, ...] | None:
    """Build snapshot- and file-mtime-pinned cache key for one company's market overlay."""
    if snap_key is None:
        return None
    stamps = tuple(
        (str(p), p.stat().st_mtime_ns, p.stat().st_size)
        for r in candidate_roots
        for rel in (
            Path("market_prices") / "market_prices.parquet",
            Path("regulatory_ledger") / "regulatory_events.parquet",
        )
        if (p := r / rel).is_file()
    )
    return (snap_key, issuer_id, statement_scope, as_of, stamps)


def get_cached_overlay(key: tuple[object, ...] | None) -> dict[str, Any] | None:
    if key is None:
        return None
    with _OVERLAY_LOCK:
        return _OVERLAY_CACHE.get(key)


def set_cached_overlay(key: tuple[object, ...] | None, payload: dict[str, Any]) -> None:
    if key is None:
        return
    with _OVERLAY_LOCK:
        if len(_OVERLAY_CACHE) >= _MAX_OVERLAY_CACHE:
            _OVERLAY_CACHE.clear()
        _OVERLAY_CACHE[key] = payload


def empty_overlay(issuer_id: str, ticker: str, as_of: date | None) -> dict[str, Any]:
    return {
        "issuer_id": issuer_id,
        "ticker": ticker,
        "as_of": as_of,
        "latest_valuation": None,
        "price_series": [],
        "model_markers": [],
        "regulatory_markers": [],
        "earliest_warning_summary": None,
    }
