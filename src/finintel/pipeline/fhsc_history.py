"""Watermark and history window rules for FHSC statement pagination."""

from __future__ import annotations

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
        try:
            if not state.table_exists("filings_manifest"):
                return False
            for filing in filings:
                meta = filing.metadata
                canonical = canonical_content_sha256(
                    filing.metrics,
                    meta.statement_scope,
                    meta.period_end_date,
                )
                if not state.has_fhsc_canonical_filing(
                    issuer_id=meta.issuer_id,
                    statement_type=str(meta.statement_type),
                    statement_scope=str(meta.statement_scope),
                    period_type=str(meta.period_type),
                    period_end_date=meta.period_end_date.isoformat(),
                    canonical_content_sha256=canonical,
                ):
                    return False
        except Exception as exc:
            if StateStore.is_db_error(exc):
                return False
            raise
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
