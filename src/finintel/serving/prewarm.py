"""Background startup pre-warmer for Layer 5 analytical serving caches.

Verified Sources:
- FastAPI Lifespan Events (non-blocking background warm-up off event loop):
  https://fastapi.tiangolo.com/advanced/events/
- DuckDB Python Multithreading (thread-local ``conn.cursor()``):
  https://duckdb.org/docs/stable/guides/python/multiple_threads

Design Notes:
- Runs once in a low-overhead daemon thread after FastAPI lifespan mounts the
  read-only DuckDB connection, so liveness/readiness probes are never blocked
  while hot L1 Polars tables and L1B query caches warm up for instant tab loads.
- Automatically disabled under ``pytest`` unless ``FININTEL_STARTUP_PREWARM=1``
  is explicitly requested, keeping unit test suites fast and deterministic.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from collections.abc import Sequence
from typing import Any

import duckdb

from finintel.serving.queries import DashboardQueryService

logger = logging.getLogger("finintel.serving.prewarm")

DEFAULT_PREWARM_TICKERS: tuple[str, ...] = ("FPT", "HPG", "VNM", "MWG", "GAS")


def is_startup_prewarm_enabled() -> bool:
    """Resolve whether background startup cache pre-warming should run."""
    raw = os.environ.get("FININTEL_STARTUP_PREWARM", "").strip().lower()
    if raw:
        return raw in {"1", "true", "yes", "on"}
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return False
    return True


def resolve_prewarm_tickers() -> tuple[str, ...]:
    """Resolve the list of showcase tickers to warm at container boot."""
    raw = os.environ.get("FININTEL_PREWARM_TICKERS", "").strip()
    if not raw:
        return DEFAULT_PREWARM_TICKERS
    items = [tok.strip().upper() for tok in raw.split(",") if tok.strip()]
    return tuple(dict.fromkeys(items))


def run_startup_prewarm_once(
    service: DashboardQueryService,
    *,
    connection: duckdb.DuckDBPyConnection,
    tickers: Sequence[str] | None = None,
) -> dict[str, Any]:
    """Synchronously warm core overview, screener, and top-ticker L1/L1B caches."""
    t0 = time.perf_counter()
    stats: dict[str, Any] = {
        "overview": False,
        "meta_periods": False,
        "sector_risk": False,
        "screener": False,
        "issuers": False,
        "warmed_tickers": 0,
    }
    target_tickers = (
        tuple(tickers) if tickers is not None else resolve_prewarm_tickers()
    )

    try:
        service.get_snapshot_overview(connection=connection)
        stats["overview"] = True
    except Exception as exc:
        logger.debug("Prewarm overview skipped (%s).", type(exc).__name__)

    available_q_dates: list[Any] = []
    try:
        _, available_periods, _ = service.get_meta_periods_and_sectors(
            connection=connection
        )
        available_q_dates = list(
            available_periods.get("CONSOLIDATED", {}).get("QUARTER") or []
        )
        stats["meta_periods"] = True
    except Exception as exc:
        logger.debug("Prewarm meta/periods skipped (%s).", type(exc).__name__)

    try:
        service.get_sector_risk_summary(connection=connection)
        if len(available_q_dates) >= 2:
            service.get_sector_risk_summary(
                period_end_date=available_q_dates[1],
                connection=connection,
            )
        stats["sector_risk"] = True
    except Exception as exc:
        logger.debug("Prewarm sector risk skipped (%s).", type(exc).__name__)

    try:
        service.screen_market(limit=50, offset=0, connection=connection)
        stats["screener"] = True
    except Exception as exc:
        logger.debug("Prewarm screener skipped (%s).", type(exc).__name__)

    try:
        service.list_issuers(limit=200, offset=0, connection=connection)
        stats["issuers"] = True
    except Exception as exc:
        logger.debug("Prewarm issuers skipped (%s).", type(exc).__name__)

    warmed = 0
    for ticker in target_tickers:
        try:
            service.get_company_profile(ticker, connection=connection)
            service.get_company_benchmarks_summary(ticker, connection=connection)
            service.get_company_statements(ticker, connection=connection)
            warmed += 1
        except Exception:
            continue
    stats["warmed_tickers"] = warmed
    stats["elapsed_ms"] = round((time.perf_counter() - t0) * 1000.0, 2)
    return stats


def start_startup_prewarm_thread(
    service: DashboardQueryService,
    duckdb_conn: duckdb.DuckDBPyConnection,
    *,
    stop_event: threading.Event | None = None,
) -> threading.Thread | None:
    """Spawn a fail-open daemon thread that pre-warms serving caches after boot."""
    if not is_startup_prewarm_enabled():
        return None

    def _worker() -> None:
        if stop_event is not None and stop_event.is_set():
            return
        cursor: duckdb.DuckDBPyConnection | None = None
        try:
            cursor = duckdb_conn.cursor()
            stats = run_startup_prewarm_once(service, connection=cursor)
            logger.info(
                "Startup cache prewarm finished in %.1f ms (overview=%s, meta=%s, risk=%s, screener=%s, tickers=%d).",
                float(stats.get("elapsed_ms", 0.0)),
                stats.get("overview"),
                stats.get("meta_periods"),
                stats.get("sector_risk"),
                stats.get("screener"),
                int(stats.get("warmed_tickers", 0)),
            )
        except Exception as exc:
            logger.warning(
                "Startup cache prewarm aborted cleanly (%s).",
                type(exc).__name__,
            )
        finally:
            if cursor is not None:
                try:
                    cursor.close()
                except Exception:
                    pass

    thread = threading.Thread(
        target=_worker,
        name="finintel-startup-prewarm",
        daemon=True,
    )
    thread.start()
    return thread


__all__ = [
    "DEFAULT_PREWARM_TICKERS",
    "is_startup_prewarm_enabled",
    "resolve_prewarm_tickers",
    "run_startup_prewarm_once",
    "start_startup_prewarm_thread",
]
