"""Extended snapshot-aware L1B in-memory caches for high-cost serving endpoints.

Verified Sources:
- DuckDB Python API & Multithreading (``duckdb==1.4.2``):
  https://duckdb.org/docs/stable/guides/python/multiple_threads
- RFC 9111 HTTP Caching Semantics (immutable snapshot-keyed caching eliminates
  stale-read races across DuckLake snapshot rollovers):
  https://httpwg.org/specs/rfc9111.html

Guardrails:
- Zero top-level platform-group imports (keeps CI ``mvp-checks`` offline-safe).
- Bounded LRU caches with deep-copy isolation so caller mutations never corrupt
  cached entries, and atomic rollover eviction integrated with ``_cache.py`` and
  ``SnapshotPointerSync``.
"""

from __future__ import annotations

import copy
from collections import OrderedDict
from collections.abc import Callable
from datetime import date
from typing import Any, TypeVar

import polars as pl

from finintel.serving.queries._cache import (
    _MAX_QUERY_CACHE_SIZE,
    _QUERY_CACHE_LOCK,
    SectorOptionDict,
    SectorRiskSummaryDict,
    _evict_stale_l1b_caches_locked,
    _l1b_root_and_snapshot,
)

_T = TypeVar("_T")

MetaPeriodsResult = tuple[
    str | None,
    dict[str, dict[str, list[date]]],
    list[SectorOptionDict],
]
StatementsResult = tuple[str, list[dict[str, object]], list[dict[str, object]]]
BenchmarksSummaryResult = tuple[str, date | None, list[dict[str, object]]]
FilingsResult = tuple[str, list[dict[str, object]]]

_SECTOR_RISK_SUMMARY_CACHE: OrderedDict[tuple[object, ...], SectorRiskSummaryDict] = (
    OrderedDict()
)
_META_PERIODS_CACHE: OrderedDict[tuple[object, ...], MetaPeriodsResult] = OrderedDict()
_STATEMENTS_CACHE: OrderedDict[tuple[object, ...], StatementsResult] = OrderedDict()
_BENCHMARKS_SUMMARY_CACHE: OrderedDict[tuple[object, ...], BenchmarksSummaryResult] = (
    OrderedDict()
)
_FILINGS_CACHE: OrderedDict[tuple[object, ...], FilingsResult] = OrderedDict()

_EXTRA_L1B_CACHES: tuple[OrderedDict[tuple[object, ...], Any], ...] = (
    _SECTOR_RISK_SUMMARY_CACHE,
    _META_PERIODS_CACHE,
    _STATEMENTS_CACHE,
    _BENCHMARKS_SUMMARY_CACHE,
    _FILINGS_CACHE,
)


def evict_extra_l1b_caches_locked(
    target_root: tuple[object, ...],
    target_snap: object,
) -> None:
    """Evict prior-snapshot extra L1B entries (caller holds ``_QUERY_CACHE_LOCK``)."""
    for cache in _EXTRA_L1B_CACHES:
        stale_keys = [
            existing
            for existing in cache
            if (ep := _l1b_root_and_snapshot(existing)) is not None
            and ep[0] == target_root
            and ep[1] != target_snap
        ]
        for stale_key in stale_keys:
            cache.pop(stale_key, None)


def evict_extra_l1b_for_active_snapshot_locked(active_snapshot_id: str) -> int:
    """Evict extra L1B entries whose snapshot ID differs from ``active_snapshot_id``."""
    evicted = 0
    for cache in _EXTRA_L1B_CACHES:
        stale_keys: list[tuple[object, ...]] = []
        for key in cache:
            parsed = _l1b_root_and_snapshot(key)
            if parsed is None:
                stale_keys.append(key)
                continue
            _, snap_token = parsed
            token_sid = (
                snap_token[0]
                if isinstance(snap_token, tuple) and len(snap_token) >= 2
                else snap_token
            )
            if token_sid != active_snapshot_id:
                stale_keys.append(key)
        for key in stale_keys:
            cache.pop(key, None)
            evicted += 1
    return evicted


def clear_extra_query_caches_locked() -> None:
    """Clear all extended L1B caches (caller holds ``_QUERY_CACHE_LOCK``)."""
    for cache in _EXTRA_L1B_CACHES:
        cache.clear()


def l1b_get_copy(
    cache: OrderedDict[tuple[object, ...], _T],
    snap_key: tuple[object, ...] | None,
    sub_key: tuple[object, ...],
) -> _T | None:
    """Lookup an isolated deep copy from an extended L1B cache."""
    if snap_key is None:
        return None
    full_key = (*snap_key, *sub_key)
    with _QUERY_CACHE_LOCK:
        _evict_stale_l1b_caches_locked(snap_key)
        cached = cache.get(full_key)
        if cached is None:
            return None
        cache.move_to_end(full_key)
        return copy.deepcopy(cached)


def l1b_put_copy(
    cache: OrderedDict[tuple[object, ...], _T],
    snap_key: tuple[object, ...] | None,
    sub_key: tuple[object, ...],
    value: _T,
) -> _T:
    """Store an isolated deep copy in an extended L1B cache and return ``value``."""
    if snap_key is None:
        return value
    full_key = (*snap_key, *sub_key)
    with _QUERY_CACHE_LOCK:
        _evict_stale_l1b_caches_locked(snap_key)
        cache[full_key] = copy.deepcopy(value)
        cache.move_to_end(full_key)
        while len(cache) > _MAX_QUERY_CACHE_SIZE:
            cache.popitem(last=False)
    return value


def get_or_compute_extra_l1b(
    cache: OrderedDict[tuple[object, ...], _T],
    snap_key: tuple[object, ...] | None,
    sub_key: tuple[object, ...],
    compute: Callable[[], _T],
) -> _T:
    """Return a deep-copied cached value or compute, store, and return an isolated copy."""
    cached = l1b_get_copy(cache, snap_key, sub_key)
    if cached is not None:
        return cached
    return l1b_put_copy(cache, snap_key, sub_key, compute())


def build_sector_options_from_issuers(iss_df: pl.DataFrame) -> list[SectorOptionDict]:
    """Aggregate sorted ICB Level 2 sector option dicts from filtered issuer rows."""
    if iss_df.is_empty():
        return []
    grouped = (
        iss_df.group_by("icb_code_level2")
        .agg(
            pl.col("icb_name_level2").drop_nulls().first().alias("icb_name_level2"),
            pl.len().cast(pl.Int64).alias("issuer_count"),
        )
        .with_columns(
            pl.col("icb_code_level2").cast(pl.String),
            pl.when(
                pl.col("icb_name_level2").is_not_null()
                & (pl.col("icb_name_level2").cast(pl.String) != "")
            )
            .then(pl.col("icb_name_level2").cast(pl.String))
            .otherwise(pl.col("icb_code_level2").cast(pl.String))
            .alias("icb_name_level2"),
        )
        .sort(["icb_name_level2", "icb_code_level2"])
    )
    return [
        {
            "icb_code_level2": str(code),
            "icb_name_level2": str(name),
            "issuer_count": int(cnt),
        }
        for code, name, cnt in zip(
            grouped.get_column("icb_code_level2").to_list(),
            grouped.get_column("icb_name_level2").to_list(),
            grouped.get_column("issuer_count").to_list(),
            strict=True,
        )
    ]


__all__ = [
    "_BENCHMARKS_SUMMARY_CACHE",
    "_EXTRA_L1B_CACHES",
    "_FILINGS_CACHE",
    "_META_PERIODS_CACHE",
    "_SECTOR_RISK_SUMMARY_CACHE",
    "_STATEMENTS_CACHE",
    "BenchmarksSummaryResult",
    "FilingsResult",
    "MetaPeriodsResult",
    "StatementsResult",
    "build_sector_options_from_issuers",
    "clear_extra_query_caches_locked",
    "evict_extra_l1b_caches_locked",
    "evict_extra_l1b_for_active_snapshot_locked",
    "get_or_compute_extra_l1b",
    "l1b_get_copy",
    "l1b_put_copy",
]
