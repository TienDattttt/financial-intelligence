"""Cold-start checks using archived provider data and the shipped settings."""

import json
from collections.abc import Mapping
from datetime import date
from pathlib import Path
from typing import cast

import polars as pl
import pytest

from finintel.config import load_settings_mapping
from finintel.ingestion.fhsc_oapi_adapter import FhscOapiAdapter
from finintel.pipeline.ingest import IngestHandler
from finintel.pipeline.runner import RunRequest, Stage, StepContext, TriggerMode
from finintel.pipeline.state_store import StateStore

PROJECT = Path(__file__).resolve().parents[2]
FHSC_ARCHIVE = PROJECT / "data/live_fhsc_universe/fhsc_sector_catalog.json"


def test_shipped_ingestion_config_resolves_real_fhsc_periods(tmp_path: Path) -> None:
    issuers = tmp_path / "issuers.parquet"
    pl.DataFrame({"ticker": ["FPT"], "issuer_id": ["FPT"]}).write_parquet(issuers)
    cfg = load_settings_mapping(PROJECT / "config" / "settings.yaml")["ingestion"]
    assert isinstance(cfg, Mapping)
    settings = {**cfg, "issuers_path": str(issuers)}
    store = StateStore(tmp_path / "metadata" / "state.sqlite")
    request = RunRequest(
        source="fhsc",
        tickers=("FPT",),
        stage=Stage.INGEST,
        trigger_mode=TriggerMode.SCHEDULED_CRON,
    )
    context = StepContext("cold", Stage.INGEST, request, ("FPT",), None)
    handler = IngestHandler(store, PROJECT / "config", settings)
    provider = cast(FhscOapiAdapter, next(handler._providers(context)))
    payload = json.loads(
        (PROJECT / "tests/fixtures/raw_samples/fhsc_fpt_bs_2026q3.json").read_text()
    )
    filings, deferred, empty = provider._records(payload, set())

    assert not empty
    assert deferred == ()
    assert filings[0].metadata.issuer_id == "FPT"
    assert filings[0].metadata.period_end_date == date(2026, 9, 30)


@pytest.mark.skipif(
    not FHSC_ARCHIVE.is_file(), reason="local FHSC catalog archive is unavailable"
)
def test_cold_issuer_bootstrap_replays_fhsc_catalog(tmp_path: Path) -> None:
    from finintel.ingestion.issuer_bootstrap import bootstrap_issuer_reference

    output = tmp_path / "curated" / "issuers.parquet"
    tickers = ("FPT", "VIC", "SHS")
    bootstrap_issuer_reference(
        output,
        tickers=tickers,
        state=StateStore(tmp_path / "state.sqlite"),
        archived_catalog=FHSC_ARCHIVE,
        archive_as_of=date(2026, 11, 19),
    )
    reference = pl.read_parquet(output)
    assert set(reference["ticker"]) == {"FPT", "VIC"}
    assert set(reference["exchange"]) == {"HOSE"}
    assert reference["icb_code_level3"].null_count() == 0
    assert set(reference["industry_snapshot_date"]) == {date(2026, 11, 19)}
    assert (
        bootstrap_issuer_reference(
            output,
            tickers=tickers,
            state=StateStore(tmp_path / "state.sqlite"),
        )
        == ()
    )


def test_failed_sweep_keeps_last_success_and_rotates(tmp_path: Path) -> None:
    state = StateStore(tmp_path / "state.sqlite")
    success = "2026-11-22T08:00:00+00:00"
    failure = "2026-11-22T09:00:00+00:00"
    state.record_ticker_sweep_batch(("FPT",), swept_at=success)
    state.record_ticker_sweep_batch(("FPT", "HPG"), swept_at=failure, failed=True)

    watermarks = state.list_ticker_sweep_watermarks()
    assert watermarks["FPT"]["last_swept_at"] == success
    assert watermarks["HPG"]["last_swept_at"] is None
    assert watermarks["FPT"]["last_attempted_at"] == failure
    assert state.select_tickers_by_watermark(("FPT", "HPG", "VIC"), limit=1) == ("VIC",)


def test_bounded_fhsc_watermark_preserves_distinction_from_full_history(
    tmp_path: Path,
) -> None:
    state = StateStore(tmp_path / "state.sqlite")
    scope = ("FPT", "BALANCE_SHEET", "QUARTER")
    state.record_fhsc_watermark(*scope, "WINDOW_COMPLETE")
    state.record_fhsc_watermark(*scope, "EARLY_STOPPED")

    assert state.has_complete_fhsc_watermark(*scope, include_window=True)
    assert not state.has_complete_fhsc_watermark(*scope)

    state.record_fhsc_watermark(*scope, "COMPLETE")

    assert state.has_complete_fhsc_watermark(*scope)
