"""Watermark and history window rules for FHSC statement pagination."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable

from finintel.domain.schemas import (
    PeriodType,
    RawFiling,
    RawFilingBundle,
    StatementType,
)
from finintel.ingestion.fhsc_oapi_adapter import FhscOapiAdapter
from finintel.ingestion.hasher import canonical_content_sha256
from finintel.pipeline.state_store import StateStore


def _known_older_pages(
    state: StateStore,
    *,
    as_of_year: int,
    lookback_years: int,
) -> Callable[[tuple[RawFiling, ...]], bool]:
    cutoff_year = as_of_year - lookback_years

    def should_early_stop(filings: tuple[RawFiling, ...]) -> bool:
        if not filings:
            return False
        for filing in filings:
            if filing.metadata.fiscal_year >= cutoff_year:
                return False
        if not state.path.exists():
            return False
        try:
            with state.connection() as conn:
                for filing in filings:
                    meta = filing.metadata
                    canonical = canonical_content_sha256(
                        filing.metrics,
                        meta.statement_scope,
                        meta.period_end_date,
                    )
                    row = conn.execute(
                        """SELECT 1 FROM filings_manifest
                           WHERE source_provider = 'fhsc'
                             AND issuer_id = ?
                             AND statement_type = ?
                             AND statement_scope = ?
                             AND period_type = ?
                             AND period_end_date = ?
                             AND canonical_content_sha256 = ?
                           LIMIT 1""",
                        (
                            meta.issuer_id,
                            str(meta.statement_type),
                            str(meta.statement_scope),
                            str(meta.period_type),
                            meta.period_end_date.isoformat(),
                            canonical,
                        ),
                    ).fetchone()
                    if row is None:
                        return False
        except sqlite3.OperationalError:
            return False
        return True

    return should_early_stop


def history_stop_predicate(
    state: StateStore,
    ticker: str,
    statement: StatementType,
    period_type: PeriodType,
    *,
    as_of_year: int,
    lookback_years: int,
    initial_history_start: int | None,
) -> Callable[[tuple[RawFiling, ...]], bool] | None:
    key = ticker, str(statement), str(period_type)
    previous = _known_older_pages(
        state, as_of_year=as_of_year, lookback_years=lookback_years
    )
    if state.has_complete_fhsc_watermark(*key):
        return previous
    if initial_history_start is None:
        return None
    use_known_pages = state.has_complete_fhsc_watermark(*key, include_window=True)

    def stop_at_initial_history(filings: tuple[RawFiling, ...]) -> bool:
        return bool(filings) and (
            all(
                filing.metadata.fiscal_year < initial_history_start
                for filing in filings
            )
            or (use_known_pages and previous(filings))
        )

    return stop_at_initial_history


def history_watermark_status(
    state: StateStore,
    provider: FhscOapiAdapter,
    bundle: RawFilingBundle,
    initial_history_start: int | None,
    provider_deferred: int,
) -> str:
    status = str(bundle.pagination_status)
    if (
        status == "EARLY_STOPPED"
        and initial_history_start is not None
        and provider_deferred == 0
        and bundle.filings
        and all(
            filing.metadata.fiscal_year < initial_history_start
            for filing in bundle.filings
        )
        and not state.has_complete_fhsc_watermark(
            provider.ticker, str(provider.statement_type), str(provider.period_type)
        )
    ):
        return "WINDOW_COMPLETE"
    return status
