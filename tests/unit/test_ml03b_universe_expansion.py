"""Unit tests for ML-03b fault-tolerant ingestion, FY auto-detection, and expansion helpers."""

from __future__ import annotations

import json
import math
from collections.abc import Callable, Iterator, Mapping, Sequence
from datetime import UTC, date, datetime, timedelta
from importlib import import_module
from pathlib import Path
from typing import Any

import httpx
import polars as pl
import pytest

from finintel.domain.schemas import FilingMetadata, PeriodType, StatementType
from finintel.exceptions import ContractViolationError, RateLimitOrCircuitOpenError
from finintel.ingestion import fhsc_oapi_adapter
from finintel.ingestion.fhsc_oapi_adapter import (
    FhscOapiAdapter,
    _validate_checkpoint_path,
)
from finintel.pipeline.ingest import FiscalCalendarProfile, IngestHandler
from finintel.pipeline.runner import (
    RunRequest,
    Stage,
    StepContext,
    StepStatus,
    TriggerMode,
)
from finintel.pipeline.state_store import StateStore

SdkStub = Callable[[Callable[[httpx.Request], httpx.Response]], list[httpx.Request]]


@pytest.fixture
def sdk(monkeypatch: pytest.MonkeyPatch) -> Iterator[SdkStub]:
    """Patch vnstock_oapi FHSC HTTP transport with an in-memory request router."""
    monkeypatch.setenv("FHSC_API_KEY", "test-fhsc-key")
    monkeypatch.setattr(fhsc_oapi_adapter, "_default_sleep", lambda _: None)
    source = import_module("vnstock_oapi").source("fhsc")
    transport_class = import_module("vnstock_oapi.core.transport").Transport
    clients: list[httpx.Client] = []

    def install(
        respond: Callable[[httpx.Request], httpx.Response],
    ) -> list[httpx.Request]:
        requests: list[httpx.Request] = []

        def capture(request: httpx.Request) -> httpx.Response:
            requests.append(request)
            return respond(request)

        client = httpx.Client(transport=httpx.MockTransport(capture))
        clients.append(client)
        transport = transport_class("fhsc", source.spec.hosts, client=client)
        monkeypatch.setattr(type(source), "transport", property(lambda _: transport))
        return requests

    yield install
    for client in clients:
        client.close()


def _quarter_end(year: int, quarter: int) -> date:
    if quarter == 1:
        return date(year, 3, 31)
    if quarter == 2:
        return date(year, 6, 30)
    if quarter == 3:
        return date(year, 9, 30)
    return date(year, 12, 31)


def _quarter_meta(
    ticker: str,
    year: int,
    quarter: int,
    *,
    statement: StatementType = StatementType.BALANCE_SHEET,
) -> FilingMetadata:
    end = _quarter_end(year, quarter)
    start = date(year, (quarter - 1) * 3 + 1, 1)
    return FilingMetadata.from_mapping(
        {
            "issuer_id": f"VN_{ticker}",
            "ticker_at_filing": ticker,
            "statement_type": statement.value,
            "fiscal_year": year,
            "fiscal_quarter": quarter,
            "period_type": "QUARTER",
            "fiscal_year_start_date": date(year, 1, 1),
            "period_start_date": start,
            "period_end_date": end,
            "statement_scope": "CONSOLIDATED",
        }
    )


def _fhsc_ok(rows: Sequence[Mapping[str, object]]) -> httpx.Response:
    return httpx.Response(200, json={"error_code": "0", "data": list(rows)})


def test_fhsc_adapter_checkpoint_resumes_from_next_page_after_throttle(
    sdk: SdkStub, tmp_path: Path
) -> None:
    """Persist next_page on throttle and resume from that exact page on a new adapter."""
    ckpt_path = tmp_path / "metadata" / "fhsc_checkpoints" / "FPT__BS__QUARTER.json"
    attempt_page2 = 0

    def respond(req: httpx.Request) -> httpx.Response:
        nonlocal attempt_page2
        page = req.url.params["page"]
        if page == "1":
            return _fhsc_ok([{"year": 2026, "quarter": 3, "tongcongtaisan": 103.0}])
        if page == "2":
            attempt_page2 += 1
            if attempt_page2 == 1:
                return httpx.Response(429, headers={"Retry-After": "0"})
            return _fhsc_ok([{"year": 2026, "quarter": 2, "tongcongtaisan": 102.0}])
        if page == "3":
            return _fhsc_ok([{"year": 2026, "quarter": 1, "tongcongtaisan": 101.0}])
        return _fhsc_ok([])

    requests_run1 = sdk(respond)
    meta = tuple(_quarter_meta("FPT", 2026, q) for q in (1, 2, 3))

    adapter1 = FhscOapiAdapter(
        "FPT",
        StatementType.BALANCE_SHEET,
        PeriodType.QUARTER,
        metadata=meta,
        limit=1,
        checkpoint_path=ckpt_path,
        min_request_interval_seconds=0.0,
    )
    assert adapter1.next_page == 1

    statuses_run1: list[str | None] = []
    with pytest.raises(RateLimitOrCircuitOpenError):
        for bundle in adapter1.fetch():
            statuses_run1.append(bundle.pagination_status)

    assert statuses_run1 == ["IN_PROGRESS", "THROTTLED"]
    assert adapter1.next_page == 3
    assert ckpt_path.is_file()
    saved = json.loads(ckpt_path.read_text(encoding="utf-8"))
    assert saved["next_page"] == 3
    assert saved["seen"] == [[2026, 2], [2026, 3]]
    assert [req.url.params["page"] for req in requests_run1] == ["1", "2", "2"]

    requests_run2 = sdk(respond)
    adapter2 = FhscOapiAdapter(
        "FPT",
        StatementType.BALANCE_SHEET,
        PeriodType.QUARTER,
        metadata=meta,
        limit=1,
        checkpoint_path=ckpt_path,
        min_request_interval_seconds=0.0,
    )
    assert adapter2.next_page == 3

    bundles_run2 = list(adapter2.fetch())
    assert [b.pagination_status for b in bundles_run2] == ["IN_PROGRESS", "COMPLETE"]
    assert [f.metadata.fiscal_quarter for b in bundles_run2 for f in b.filings] == [1]
    assert [req.url.params["page"] for req in requests_run2] == ["3", "4"]
    assert adapter2.next_page == 1
    assert not ckpt_path.exists()


def test_fhsc_adapter_checkpoint_scope_mismatch_and_symlink_rejection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Reject mismatched scope checkpoints safely and forbid symlinked checkpoint paths."""
    ckpt_dir = tmp_path / "metadata" / "fhsc_checkpoints"
    ckpt_dir.mkdir(parents=True)
    ckpt_path = ckpt_dir / "scope_test.json"
    ckpt_path.write_text(
        json.dumps(
            {
                "version": 1,
                "scope": {
                    "ticker": "FPT",
                    "statement_type": "BALANCE_SHEET",
                    "period_type": "QUARTER",
                    "year": None,
                    "quarter": None,
                    "limit": 5,
                },
                "next_page": 4,
                "seen": [[2026, 1]],
            }
        ),
        encoding="utf-8",
    )

    other_adapter = FhscOapiAdapter(
        "FPT",
        StatementType.INCOME_STATEMENT,
        PeriodType.QUARTER,
        limit=5,
        checkpoint_path=ckpt_path,
        min_request_interval_seconds=0.0,
    )
    assert other_adapter.next_page == 1

    target_file = tmp_path / "outside.json"
    target_file.write_text("{}", encoding="utf-8")
    symlink_path = ckpt_dir / "link.json"
    try:
        symlink_path.symlink_to(target_file)
    except OSError:
        monkeypatch.setattr(
            Path,
            "is_symlink",
            lambda self: self.name == "simulated_link.json",
        )
        symlink_path = ckpt_dir / "simulated_link.json"

    with pytest.raises(ContractViolationError, match="symbolic links"):
        _validate_checkpoint_path(symlink_path)


def test_ingest_handler_resumes_after_throttle_across_restarts(
    sdk: SdkStub, tmp_path: Path
) -> None:
    """Restarted IngestHandler + StateStore resumes throttled FHSC pagination via disk checkpoint."""
    curated = tmp_path / "curated"
    curated.mkdir()
    pl.DataFrame({"issuer_id": ["VN_FPT"], "ticker": ["FPT"]}).write_parquet(
        curated / "issuers.parquet"
    )
    disclosures_dir = tmp_path / "disclosures"
    disclosures_dir.mkdir()
    (disclosures_dir / "FPT.json").write_text(
        json.dumps(
            {
                "data": {
                    "years": [
                        {
                            "ticker": "FPT",
                            "yearReport": 2025,
                            "lengthReport": 5,
                            "publicDate": "2026-03-20T00:00:00",
                        }
                    ],
                    "quarters": [
                        {
                            "ticker": "FPT",
                            "yearReport": 2025,
                            "lengthReport": q,
                            "publicDate": (
                                _quarter_end(2025, q) + timedelta(days=20)
                            ).isoformat()
                            + "T00:00:00",
                        }
                        for q in (1, 2, 3, 4)
                    ],
                }
            }
        ),
        encoding="utf-8",
    )

    throttled_once = False

    def respond(req: httpx.Request) -> httpx.Response:
        nonlocal throttled_once
        stmt = req.url.params["type"]
        period = req.url.params["period"]
        page = req.url.params["page"]
        if stmt == "balance-sheet" and period == "quarterly":
            if page == "1":
                return _fhsc_ok([{"year": 2025, "quarter": 4, "tongcongtaisan": 400.0}])
            if page == "2":
                if not throttled_once:
                    throttled_once = True
                    return httpx.Response(429, headers={"Retry-After": "0"})
                return _fhsc_ok([{"year": 2025, "quarter": 3, "tongcongtaisan": 300.0}])
            if page == "3":
                return _fhsc_ok(
                    [
                        {"year": 2025, "quarter": 2, "tongcongtaisan": 200.0},
                        {"year": 2025, "quarter": 1, "tongcongtaisan": 100.0},
                    ]
                )
            return _fhsc_ok([])
        if stmt == "balance-sheet" and period == "annual" and page == "1":
            return _fhsc_ok([{"year": 2025, "quarter": None, "tongcongtaisan": 400.0}])
        return _fhsc_ok([])

    req_run1 = sdk(respond)
    settings: dict[str, object] = {
        "raw_path": "raw",
        "infer_calendar_schedule": True,
        "default_statement_scope": "CONSOLIDATED",
        "issuers_path": "curated/issuers.parquet",
        "disclosure_enrichment": {
            "enabled": True,
            "raw_disclosures_dir": "disclosures",
            "on_error": "warn",
        },
    }
    data_root = tmp_path
    handler1 = IngestHandler(StateStore(data_root=data_root), tmp_path, settings)
    ctx = StepContext(
        run_id="run_restart_1",
        stage=Stage.INGEST,
        request=RunRequest(
            source="fhsc",
            tickers=("FPT",),
            stage=Stage.INGEST,
            trigger_mode=TriggerMode.BACKFILL,
        ),
        tickers=("FPT",),
        active_snapshot_id=None,
    )
    with pytest.raises(RateLimitOrCircuitOpenError):
        handler1(ctx)

    ckpt_file = (
        tmp_path / "metadata" / "fhsc_checkpoints" / "FPT__BALANCE_SHEET__QUARTER.json"
    )
    assert ckpt_file.is_file()
    assert json.loads(ckpt_file.read_text(encoding="utf-8"))["next_page"] == 3
    bs_q_pages_run1 = [
        r.url.params["page"]
        for r in req_run1
        if r.url.params["type"] == "balance-sheet"
        and r.url.params["period"] == "quarterly"
    ]
    assert bs_q_pages_run1 == ["1", "2", "2"]

    # Simulate fresh process restart with new StateStore and IngestHandler instances.
    req_run2 = sdk(respond)
    handler2 = IngestHandler(StateStore(data_root=data_root), tmp_path, settings)
    outcome = handler2(
        StepContext(
            run_id="run_restart_2",
            stage=Stage.INGEST,
            request=RunRequest(
                source="fhsc",
                tickers=("FPT",),
                stage=Stage.INGEST,
                trigger_mode=TriggerMode.BACKFILL,
            ),
            tickers=("FPT",),
            active_snapshot_id=None,
        )
    )
    assert outcome.status == StepStatus.SUCCEEDED
    assert not ckpt_file.exists()
    bs_q_pages_run2 = [
        r.url.params["page"]
        for r in req_run2
        if r.url.params["type"] == "balance-sheet"
        and r.url.params["period"] == "quarterly"
    ]
    assert bs_q_pages_run2 == ["3", "4"]

    with StateStore(data_root=data_root).connection() as conn:
        quarters_saved = {
            row["fiscal_quarter"]
            for row in conn.execute(
                "SELECT fiscal_quarter FROM filings_manifest WHERE statement_type='BALANCE_SHEET'"
            ).fetchall()
        }
    assert quarters_saved == {1, 2, 3, 4, None}


def test_ingest_auto_detects_non_calendar_fiscal_years_and_transitions(
    sdk: SdkStub, tmp_path: Path
) -> None:
    """Auto-detect 03-31(+1), 06-30(+1), 09-30(0), transitional FY changes, ties, and archive seeding."""
    curated = tmp_path / "curated"
    curated.mkdir()
    tickers = ("CMG", "SBT", "HSG", "HID", "CONST", "ISMETA")
    pl.DataFrame(
        {
            "issuer_id": [f"VN_{t}" for t in tickers],
            "ticker": list(tickers),
            "fiscal_year_end_month": [None, None, None, None, None, 9],
            "annual_year_offset": [None, None, None, None, None, 0],
        },
        schema={
            "issuer_id": pl.String,
            "ticker": pl.String,
            "fiscal_year_end_month": pl.Int64,
            "annual_year_offset": pl.Int64,
        },
    ).write_parquet(curated / "issuers.parquet")

    disclosures_dir = tmp_path / "disclosures"
    disclosures_dir.mkdir()
    # CMG & SBT receive premature VCI annual dates (before FY-end) that MUST be rejected once true FY-end is set;
    # HSG receives genuine 2025-11-28 EXACT_FILING date (after 2025-09-30, rejected under wrong 2025-12-31 calendar).
    (disclosures_dir / "CMG.json").write_text(
        json.dumps(
            {
                "data": {
                    "years": [
                        {
                            "ticker": "CMG",
                            "yearReport": 2025,
                            "lengthReport": 5,
                            "publicDate": "2026-01-25T00:00:00",
                        }
                    ],
                    "quarters": [],
                }
            }
        ),
        encoding="utf-8",
    )
    (disclosures_dir / "SBT.json").write_text(
        json.dumps(
            {
                "data": {
                    "years": [
                        {
                            "ticker": "SBT",
                            "yearReport": 2025,
                            "lengthReport": 5,
                            "publicDate": "2026-03-13T00:00:00",
                        }
                    ],
                    "quarters": [],
                }
            }
        ),
        encoding="utf-8",
    )
    (disclosures_dir / "HSG.json").write_text(
        json.dumps(
            {
                "data": {
                    "years": [
                        {
                            "ticker": "HSG",
                            "yearReport": 2025,
                            "lengthReport": 5,
                            "publicDate": "2025-11-28T00:00:00",
                        }
                    ],
                    "quarters": [],
                }
            }
        ),
        encoding="utf-8",
    )

    def _q_rows_assets(
        years_range: range, assets_fn: Callable[[int, int], float]
    ) -> list[dict[str, object]]:
        return [
            {
                "year": y,
                "quarter": q,
                "tongcongtaisan": assets_fn(y, q),
                "vonchusohuu": assets_fn(y, q) * 0.4,
            }
            for y in years_range
            for q in (1, 2, 3, 4)
        ]

    bs_quarters: dict[str, list[dict[str, object]]] = {
        "CMG": _q_rows_assets(range(2024, 2027), lambda y, q: float(y * 100 + q * 10)),
        "SBT": _q_rows_assets(range(2024, 2027), lambda y, q: float(y * 1000 + q * 25)),
        "HSG": _q_rows_assets(range(2024, 2026), lambda y, q: float(y * 500 + q * 17)),
        "HID": _q_rows_assets(range(2023, 2026), lambda y, q: float(y * 300 + q * 11)),
        "CONST": [
            {
                "year": 2025,
                "quarter": q,
                "tongcongtaisan": 5_000.0,
                "vonchusohuu": 2_000.0,
            }
            for q in (1, 2, 3, 4)
        ],
        "ISMETA": [],
    }
    bs_annual: dict[str, list[dict[str, object]]] = {
        # CMG: 03-31 offset +1 -> FY2024 matches (2025, Q1), FY2025 matches (2026, Q1)
        "CMG": [
            {
                "year": 2025,
                "quarter": None,
                "tongcongtaisan": 2026 * 100 + 10.0,
                "vonchusohuu": (2026 * 100 + 10.0) * 0.4,
            },
            {
                "year": 2024,
                "quarter": None,
                "tongcongtaisan": 2025 * 100 + 10.0,
                "vonchusohuu": (2025 * 100 + 10.0) * 0.4,
            },
        ],
        # SBT: 06-30 offset +1 -> FY2024 matches (2025, Q2), FY2025 matches (2026, Q2)
        "SBT": [
            {
                "year": 2025,
                "quarter": None,
                "tongcongtaisan": 2026 * 1000 + 50.0,
                "vonchusohuu": (2026 * 1000 + 50.0) * 0.4,
            },
            {
                "year": 2024,
                "quarter": None,
                "tongcongtaisan": 2025 * 1000 + 50.0,
                "vonchusohuu": (2025 * 1000 + 50.0) * 0.4,
            },
        ],
        # HSG: 09-30 offset 0 -> FY2025 matches (2025, Q3)
        "HSG": [
            {
                "year": 2025,
                "quarter": None,
                "tongcongtaisan": 2025 * 500 + 51.0,
                "vonchusohuu": (2025 * 500 + 51.0) * 0.4,
            },
        ],
        # HID: transitional change from 03-31(+1) in 2023-2024 to 12-31 in 2025
        "HID": [
            {
                "year": 2025,
                "quarter": None,
                "tongcongtaisan": 2025 * 300 + 44.0,
                "vonchusohuu": (2025 * 300 + 44.0) * 0.4,
            },
            {
                "year": 2024,
                "quarter": None,
                "tongcongtaisan": 2025 * 300 + 11.0,
                "vonchusohuu": (2025 * 300 + 11.0) * 0.4,
            },
            {
                "year": 2023,
                "quarter": None,
                "tongcongtaisan": 2024 * 300 + 11.0,
                "vonchusohuu": (2024 * 300 + 11.0) * 0.4,
            },
        ],
        # Ambiguous constant quarters must fall back to default calendar 12-31
        "CONST": [
            {
                "year": 2025,
                "quarter": None,
                "tongcongtaisan": 5_000.0,
                "vonchusohuu": 2_000.0,
            }
        ],
        # No BS quarter rows -> uses issuers.parquet metadata (09-30)
        "ISMETA": [
            {
                "year": 2025,
                "quarter": None,
                "tongcongtaisan": 999.0,
                "vonchusohuu": 400.0,
            }
        ],
    }
    is_quarters: dict[str, list[dict[str, object]]] = {
        "CMG": [
            {
                "year": y,
                "quarter": q,
                "doanhthuthuanvebanhangvacungcapdichvu": 100.0 + q,
            }
            for y in (2025, 2026)
            for q in (1, 2, 3, 4)
        ],
        "CONST": [
            {"year": 2025, "quarter": q, "doanhthuthuanvebanhangvacungcapdichvu": 250.0}
            for q in (1, 2, 3, 4)
        ],
    }
    cf_annual: dict[str, list[dict[str, object]]] = {
        "SBT": [{"year": 2025, "quarter": None, "luuchuyentientuhdkd": 888.0}],
    }

    def respond(req: httpx.Request) -> httpx.Response:
        if req.url.params["page"] != "1":
            return _fhsc_ok([])
        sym = req.url.params["symbol"]
        stmt = req.url.params["type"]
        period = req.url.params["period"]
        if stmt == "balance-sheet" and period == "quarterly":
            return _fhsc_ok(bs_quarters.get(sym, []))
        if stmt == "balance-sheet" and period == "annual":
            return _fhsc_ok(bs_annual.get(sym, []))
        if stmt == "income-statement" and period == "quarterly":
            return _fhsc_ok(is_quarters.get(sym, []))
        if stmt == "income-statement" and period == "annual" and sym == "CMG":
            return _fhsc_ok(
                [
                    {
                        "year": 2025,
                        "quarter": None,
                        "doanhthuthuanvebanhangvacungcapdichvu": 102
                        + 103
                        + 104
                        + 101.0,
                    }
                ]
            )
        if stmt == "cash-flow" and period == "annual":
            return _fhsc_ok(cf_annual.get(sym, []))
        return _fhsc_ok([])

    sdk(respond)
    data_root = tmp_path
    settings: dict[str, object] = {
        "raw_path": "raw",
        "infer_calendar_schedule": True,
        "default_statement_scope": "CONSOLIDATED",
        "issuers_path": "curated/issuers.parquet",
        "disclosure_enrichment": {
            "enabled": True,
            "raw_disclosures_dir": "disclosures",
            "on_error": "warn",
        },
    }
    handler = IngestHandler(
        StateStore(data_root=data_root),
        tmp_path,
        settings,
        enrichment_fetched_at=datetime(2099, 1, 1, 0, 0, 0, tzinfo=UTC),
    )
    outcome = handler(
        StepContext(
            run_id="run_auto_fy",
            stage=Stage.INGEST,
            request=RunRequest(
                source="fhsc",
                tickers=tickers,
                stage=Stage.INGEST,
                trigger_mode=TriggerMode.BACKFILL,
            ),
            tickers=tickers,
            active_snapshot_id=None,
        )
    )
    assert outcome.status == StepStatus.SUCCEEDED

    profiles: dict[str, FiscalCalendarProfile] = handler.detected_fiscal_calendars
    assert profiles["CMG"].fy_end_month == 3
    assert profiles["CMG"].annual_year_offset == 1
    assert profiles["SBT"].fy_end_month == 6
    assert profiles["SBT"].annual_year_offset == 1
    assert profiles["HSG"].fy_end_month == 9
    assert profiles["HSG"].annual_year_offset == 0
    assert profiles["HID"].fy_end_month == 3
    assert profiles["HID"].annual_year_offset == 1
    assert profiles["HID"].per_year_end_dates[2025] == date(2025, 12, 31)
    assert profiles["CONST"].source == "default_calendar"
    assert profiles["CONST"].fy_end_month == 12
    assert profiles["ISMETA"].source == "issuers_metadata"
    assert profiles["ISMETA"].fy_end_month == 9

    with StateStore(data_root=data_root).connection() as conn:
        annual_rows = {
            (r["ticker_at_filing"], r["statement_type"], r["fiscal_year"]): dict(r)
            for r in conn.execute(
                """SELECT ticker_at_filing, statement_type, fiscal_year,
                          fiscal_year_start_date, period_start_date, period_end_date,
                          published_at, published_at_basis
                   FROM filings_manifest
                   WHERE period_type = 'ANNUAL'"""
            ).fetchall()
        }

    cmg_2025 = annual_rows[("CMG", "BALANCE_SHEET", 2025)]
    assert cmg_2025["fiscal_year_start_date"] == "2025-04-01"
    assert cmg_2025["period_end_date"] == "2026-03-31"
    assert cmg_2025["published_at_basis"] == "STATUTORY_LAG"

    sbt_2025 = annual_rows[("SBT", "BALANCE_SHEET", 2025)]
    assert sbt_2025["fiscal_year_start_date"] == "2025-07-01"
    assert sbt_2025["period_end_date"] == "2026-06-30"
    assert sbt_2025["published_at_basis"] == "STATUTORY_LAG"
    # CASH_FLOW inherited BS detected FY without requiring CF-specific matching
    assert annual_rows[("SBT", "CASH_FLOW", 2025)]["period_end_date"] == "2026-06-30"

    hsg_2025 = annual_rows[("HSG", "BALANCE_SHEET", 2025)]
    assert hsg_2025["fiscal_year_start_date"] == "2024-10-01"
    assert hsg_2025["period_end_date"] == "2025-09-30"
    assert hsg_2025["published_at_basis"] == "EXACT_FILING"
    assert hsg_2025["published_at"] == "2025-11-28"

    hid_2024 = annual_rows[("HID", "BALANCE_SHEET", 2024)]
    assert hid_2024["period_start_date"] == "2024-04-01"
    assert hid_2024["period_end_date"] == "2025-03-31"
    hid_2025 = annual_rows[("HID", "BALANCE_SHEET", 2025)]
    assert hid_2025["fiscal_year_start_date"] == "2025-04-01"
    assert hid_2025["period_start_date"] == "2025-04-01"
    assert hid_2025["period_end_date"] == "2025-12-31"

    assert (
        annual_rows[("CONST", "BALANCE_SHEET", 2025)]["period_end_date"] == "2025-12-31"
    )
    assert (
        annual_rows[("ISMETA", "BALANCE_SHEET", 2025)]["period_end_date"]
        == "2025-09-30"
    )

    # Fresh IngestHandler running single-period 2025 CASH_FLOW for SBT reads archived BS via seed_from_archive
    def respond_single_period(req: httpx.Request) -> httpx.Response:
        if (
            req.url.params["symbol"] == "SBT"
            and req.url.params["type"] == "cash-flow"
            and req.url.params["period"] == "annual"
            and req.url.params["page"] == "1"
        ):
            return _fhsc_ok(
                [{"year": 2025, "quarter": None, "luuchuyentientuhdkd": 999.0}]
            )
        return _fhsc_ok([])

    sdk(respond_single_period)
    handler_fresh = IngestHandler(StateStore(data_root=data_root), tmp_path, settings)
    outcome_fresh = handler_fresh(
        StepContext(
            run_id="run_sbt_single_cf",
            stage=Stage.INGEST,
            request=RunRequest(source="fhsc", tickers=("SBT",), period="2025"),
            tickers=("SBT",),
            active_snapshot_id=None,
        )
    )
    assert outcome_fresh.status == StepStatus.SUCCEEDED
    assert handler_fresh.detected_fiscal_calendars["SBT"].fy_end_month == 6
    assert handler_fresh.detected_fiscal_calendars["SBT"].annual_year_offset == 1


def _build_23_feature_frame(
    n_rows: int,
    *,
    shift_features: Mapping[str, float] | None = None,
    constant_features: Mapping[str, float] | None = None,
    null_fraction_feature: tuple[str, int] | None = None,
) -> pl.DataFrame:
    """Build a deterministic real Polars DataFrame containing all 23 SECTOR_ADJUSTED_FEATURES."""
    import numpy as np

    from finintel.ml.supervised.train import SECTOR_ADJUSTED_FEATURES

    shifts = shift_features or {}
    constants = constant_features or {}
    idx = np.arange(n_rows, dtype=np.float64)
    grid = (idx + 0.5) / max(n_rows, 1)  # uniform on (0, 1) so quantiles align cleanly
    cols: dict[str, pl.Series] = {}
    for feat_idx, feat in enumerate(SECTOR_ADJUSTED_FEATURES):
        if feat in constants:
            vals: list[float | None] = [float(constants[feat])] * n_rows
            cols[feat] = pl.Series(feat, vals, dtype=pl.Float64)
            continue
        base = (grid - 0.5) * (2.0 + 0.15 * (feat_idx % 5)) + 0.1 * feat_idx
        shift = float(shifts.get(feat, 0.0))
        shifted = base + shift
        if null_fraction_feature is not None and feat == null_fraction_feature[0]:
            n_bad = null_fraction_feature[1]
            mixed: list[float | None] = [float(v) for v in shifted]
            # Distribute None, NaN, and +inf evenly across the quantile grid (MCAR) so
            # missingness shifts (+0.15) while the finite value distribution stays unchanged.
            step = max(1, n_rows // max(1, n_bad))
            for k in range(n_bad):
                pos = (k * step) % n_rows
                if k % 3 == 0:
                    mixed[pos] = None
                elif k % 3 == 1:
                    mixed[pos] = float("nan")
                else:
                    mixed[pos] = float("inf")
            cols[feat] = pl.Series(feat, mixed, dtype=pl.Float64)
        else:
            cols[feat] = pl.Series(feat, shifted.tolist(), dtype=pl.Float64)
    return pl.DataFrame(cols)


def test_train_test_feature_drift_summary_23_features_and_artifact_persistence(
    tmp_path: Path,
) -> None:
    """T3.5 (O2): 23-feature deciles, train-vs-test PSI summary, and 3 JSON run artifacts."""
    import numpy as np

    import finintel.ml as ml_pkg
    import scripts.run_ml_eval_685 as eval_mod
    from finintel.ml.supervised.train import (
        PSI_MODERATE_DRIFT_THRESHOLD,
        SECTOR_ADJUSTED_FEATURES,
        _population_stability_index,
        compute_feature_deciles,
        compute_train_test_feature_drift_summary,
    )

    assert len(SECTOR_ADJUSTED_FEATURES) == 23
    assert PSI_MODERATE_DRIFT_THRESHOLD == pytest.approx(0.10)
    assert ml_pkg.compute_feature_deciles is compute_feature_deciles
    assert (
        ml_pkg.compute_train_test_feature_drift_summary
        is compute_train_test_feature_drift_summary
    )
    assert ml_pkg.PSI_MODERATE_DRIFT_THRESHOLD == pytest.approx(0.10)
    assert eval_mod.compute_feature_deciles is compute_feature_deciles
    assert (
        eval_mod.compute_train_test_feature_drift_summary
        is compute_train_test_feature_drift_summary
    )

    train_df = _build_23_feature_frame(
        200,
        constant_features={"consecutive_loss_quarters": 0.0},
        null_fraction_feature=("net_debt_to_ebitda", 20),
    )
    test_df = _build_23_feature_frame(
        120,
        shift_features={
            "overdue_or_late_count_4q": 1.25,
            "revenue_growth_yoy": -1.10,
        },
        constant_features={"consecutive_loss_quarters": 0.0},
        null_fraction_feature=("net_debt_to_ebitda", 30),
    )

    summary = compute_train_test_feature_drift_summary(
        train_df, test_df, features=SECTOR_ADJUSTED_FEATURES
    )
    assert summary["feature_count"] == 23
    assert summary["train_rows"] == 200
    assert summary["test_rows"] == 120
    assert summary["n_bins"] == 10
    assert summary["alert_threshold"] == pytest.approx(0.10)
    assert set(summary["features"]) == set(SECTOR_ADJUSTED_FEATURES)

    # Verify DRY equivalence against _population_stability_index for every single feature.
    expected_psis: list[float] = []
    for feat in SECTOR_ADJUSTED_FEATURES:
        entry = summary["features"][feat]
        tr_arr = np.asarray(
            train_df.get_column(feat).cast(pl.Float64).to_numpy(), dtype=np.float64
        )
        te_arr = np.asarray(
            test_df.get_column(feat).cast(pl.Float64).to_numpy(), dtype=np.float64
        )
        direct_psi = _population_stability_index(tr_arr, te_arr, n_bins=10)
        assert direct_psi is not None
        assert entry["psi"] == pytest.approx(direct_psi, abs=1e-12)
        expected_psis.append(direct_psi)

    assert summary["mean_psi"] == pytest.approx(
        float(np.mean(expected_psis)), abs=1e-12
    )
    assert summary["max_psi"] == pytest.approx(float(np.max(expected_psis)), abs=1e-12)

    # Shifted features exceed 0.10, identical features stay near 0.0, constant feature is 0.0.
    assert summary["features_above_0_10"] == [
        "overdue_or_late_count_4q",
        "revenue_growth_yoy",
    ]
    assert summary["features_above_threshold"] == [
        "overdue_or_late_count_4q",
        "revenue_growth_yoy",
    ]
    assert summary["features"]["overdue_or_late_count_4q"]["psi"] > 0.10
    assert summary["features"]["revenue_growth_yoy"]["psi"] > 0.10
    assert summary["features"]["roa"]["psi"] < 0.01
    assert summary["features"]["consecutive_loss_quarters"]["psi"] == pytest.approx(0.0)

    # Missingness rates & finite counts include None, NaN, and Inf symmetrically.
    nd_entry = summary["features"]["net_debt_to_ebitda"]
    assert nd_entry["train_finite_count"] == 180
    assert nd_entry["test_finite_count"] == 90
    assert nd_entry["train_missing_rate"] == pytest.approx(0.10)
    assert nd_entry["test_missing_rate"] == pytest.approx(0.25)
    assert nd_entry["missing_rate_delta"] == pytest.approx(0.15)

    # Boundary check (Ruling R11): alert_threshold comparison is strictly greater (>),
    # while features_above_0_10 always stays anchored to PSI_MODERATE_DRIFT_THRESHOLD (0.10).
    boundary_summary = compute_train_test_feature_drift_summary(
        train_df,
        test_df,
        features=SECTOR_ADJUSTED_FEATURES,
        alert_threshold=summary["max_psi"],
    )
    assert boundary_summary["features_above_threshold"] == []
    assert boundary_summary["features_above_0_10"] == [
        "overdue_or_late_count_4q",
        "revenue_growth_yoy",
    ]

    # Feature deciles check (exact p00..p100 quantiles and missing rates).
    expected_decile_keys = [f"p{pct:02d}" for pct in range(0, 101, 10)]
    train_deciles = compute_feature_deciles(train_df, features=SECTOR_ADJUSTED_FEATURES)
    assert train_deciles["rows"] == 200
    assert train_deciles["feature_count"] == 23
    assert set(train_deciles["features"]) == set(SECTOR_ADJUSTED_FEATURES)
    nd_dec = train_deciles["features"]["net_debt_to_ebitda"]
    assert nd_dec["count_total"] == 200
    assert nd_dec["count_finite"] == 180
    assert nd_dec["missing_rate"] == pytest.approx(0.10)
    assert list(nd_dec["deciles"].keys()) == expected_decile_keys
    nd_raw = np.asarray(
        train_df.get_column("net_debt_to_ebitda").cast(pl.Float64).to_numpy(),
        dtype=np.float64,
    )
    nd_fin = nd_raw[np.isfinite(nd_raw)]
    for pct in range(0, 101, 10):
        key = f"p{pct:02d}"
        assert nd_dec["deciles"][key] == pytest.approx(
            float(np.quantile(nd_fin, pct / 100.0)), abs=1e-12
        )

    # Persist all 3 deterministic JSON artifacts into nested run directory.
    run_dir = tmp_path / "metadata" / "ml_runs" / "run_t35_test"
    persisted = eval_mod.persist_train_test_feature_drift_artifacts(
        run_dir, train_df, test_df, features=SECTOR_ADJUSTED_FEATURES
    )
    assert persisted == summary
    # Strict JSON validation (no NaN / Infinity tokens allowed).
    json.dumps(persisted, allow_nan=False)

    train_dec_path = run_dir / "train_feature_deciles.json"
    test_dec_path = run_dir / "test_feature_deciles.json"
    psi_path = run_dir / "train_vs_test_23feat_psi.json"
    assert train_dec_path.is_file()
    assert test_dec_path.is_file()
    assert psi_path.is_file()

    assert json.loads(train_dec_path.read_text(encoding="utf-8")) == train_deciles
    assert json.loads(test_dec_path.read_text(encoding="utf-8")) == (
        compute_feature_deciles(test_df, features=SECTOR_ADJUSTED_FEATURES)
    )
    assert json.loads(psi_path.read_text(encoding="utf-8")) == summary

    # Deterministic output: second write yields byte-identical JSON files.
    first_bytes = psi_path.read_bytes()
    eval_mod.persist_train_test_feature_drift_artifacts(
        run_dir, train_df, test_df, features=SECTOR_ADJUSTED_FEATURES
    )
    assert psi_path.read_bytes() == first_bytes


def test_feature_deciles_and_drift_edge_cases_and_fail_closed(tmp_path: Path) -> None:
    """T3.5 (O2): boolean/sparse/all-null/empty/constant edge cases & fail-closed guards."""
    import scripts.run_ml_eval_685 as eval_mod
    from finintel.ml.supervised.train import (
        compute_feature_deciles,
        compute_train_test_feature_drift_summary,
    )

    # 1. Boolean, sparse (<10 finite), all-null, and constant columns.
    edge_train = pl.DataFrame(
        {
            "bool_flag": pl.Series(
                [True, False, None] * 6 + [True, False], dtype=pl.Boolean
            ),
            "sparse_feat": pl.Series(
                [1.0, 2.0, 3.0, 4.0, 5.0] + [None] * 15, dtype=pl.Float64
            ),
            "all_null_feat": pl.Series([None] * 20, dtype=pl.Null),
            "const_feat": pl.Series([7.5] * 20, dtype=pl.Float64),
        }
    )
    edge_test = pl.DataFrame(
        {
            "bool_flag": pl.Series([False, True] * 10, dtype=pl.Boolean),
            "sparse_feat": pl.Series([1.0, 2.0, 3.0] + [None] * 17, dtype=pl.Float64),
            "all_null_feat": pl.Series([None] * 20, dtype=pl.Float64),
            "const_feat": pl.Series([7.5] * 20, dtype=pl.Float64),
        }
    )

    dec = compute_feature_deciles(
        edge_train,
        features=("bool_flag", "sparse_feat", "all_null_feat", "const_feat"),
    )
    assert dec["features"]["bool_flag"]["count_total"] == 20
    assert dec["features"]["bool_flag"]["count_finite"] == 14
    assert dec["features"]["bool_flag"]["missing_rate"] == pytest.approx(6 / 20)
    assert dec["features"]["bool_flag"]["deciles"]["p00"] == pytest.approx(0.0)
    assert dec["features"]["bool_flag"]["deciles"]["p100"] == pytest.approx(1.0)

    assert dec["features"]["sparse_feat"]["count_finite"] == 5
    assert dec["features"]["sparse_feat"]["deciles"]["p50"] == pytest.approx(3.0)

    assert dec["features"]["all_null_feat"]["count_finite"] == 0
    assert dec["features"]["all_null_feat"]["missing_rate"] == pytest.approx(1.0)
    assert all(v is None for v in dec["features"]["all_null_feat"]["deciles"].values())

    drift_edge = compute_train_test_feature_drift_summary(
        edge_train,
        edge_test,
        features=("bool_flag", "sparse_feat", "all_null_feat", "const_feat"),
    )
    assert drift_edge["features"]["bool_flag"]["psi"] == pytest.approx(0.0)
    assert drift_edge["features"]["sparse_feat"]["psi"] is None
    assert drift_edge["features"]["all_null_feat"]["psi"] is None
    assert drift_edge["features"]["const_feat"]["psi"] == pytest.approx(0.0)
    assert drift_edge["mean_psi"] == pytest.approx(0.0)
    assert drift_edge["max_psi"] == pytest.approx(0.0)
    assert drift_edge["features_above_0_10"] == []

    # All-None PSI yields mean_psi=None and max_psi=None.
    drift_all_none = compute_train_test_feature_drift_summary(
        edge_train, edge_test, features=("sparse_feat", "all_null_feat")
    )
    assert drift_all_none["mean_psi"] is None
    assert drift_all_none["max_psi"] is None
    assert drift_all_none["features_above_0_10"] == []

    # 2. Empty DataFrame handling.
    empty_df = pl.DataFrame(schema={"roa": pl.Float64})
    non_empty_df = pl.DataFrame({"roa": [float(i) for i in range(20)]})
    empty_dec = compute_feature_deciles(empty_df, features=("roa",))
    assert empty_dec["rows"] == 0
    assert empty_dec["features"]["roa"]["count_total"] == 0
    assert empty_dec["features"]["roa"]["count_finite"] == 0
    assert empty_dec["features"]["roa"]["missing_rate"] is None
    assert all(v is None for v in empty_dec["features"]["roa"]["deciles"].values())

    empty_drift = compute_train_test_feature_drift_summary(
        empty_df, non_empty_df, features=("roa",)
    )
    assert empty_drift["train_rows"] == 0
    assert empty_drift["test_rows"] == 20
    assert empty_drift["features"]["roa"]["train_missing_rate"] is None
    assert empty_drift["features"]["roa"]["test_missing_rate"] == pytest.approx(0.0)
    assert empty_drift["features"]["roa"]["missing_rate_delta"] is None
    assert empty_drift["features"]["roa"]["psi"] is None
    assert empty_drift["mean_psi"] is None
    assert empty_drift["max_psi"] is None

    # 3. Valid boundaries: n_bins=2, alert_threshold=0.0, and alert_threshold=-0.0 normalization.
    drift_2bins = compute_train_test_feature_drift_summary(
        non_empty_df, non_empty_df, features=("roa",), n_bins=2, alert_threshold=-0.0
    )
    assert drift_2bins["n_bins"] == 2
    assert drift_2bins["alert_threshold"] == 0.0
    assert math.copysign(1.0, drift_2bins["alert_threshold"]) == 1.0
    assert drift_2bins["features"]["roa"]["psi"] == pytest.approx(0.0)
    assert drift_2bins["features_above_0_10"] == []

    # 4. Fail-closed ContractViolationError guards.
    with pytest.raises(ContractViolationError, match="features"):
        compute_feature_deciles(non_empty_df, features=())
    with pytest.raises(ContractViolationError, match="features"):
        compute_feature_deciles(non_empty_df, features="roa")
    with pytest.raises(ContractViolationError, match="duplicate|unique"):
        compute_feature_deciles(non_empty_df, features=("roa", "roa"))
    with pytest.raises(ContractViolationError, match="missing"):
        compute_feature_deciles(non_empty_df, features=("roa", "not_a_col"))
    with pytest.raises(ContractViolationError, match="numeric|boolean"):
        compute_feature_deciles(
            pl.DataFrame({"label": ["a", "b"]}), features=("label",)
        )

    with pytest.raises(ContractViolationError, match="features"):
        compute_train_test_feature_drift_summary(
            non_empty_df, non_empty_df, features=()
        )
    with pytest.raises(ContractViolationError, match="features"):
        compute_train_test_feature_drift_summary(
            non_empty_df, non_empty_df, features="roa"
        )
    with pytest.raises(ContractViolationError, match="duplicate|unique"):
        compute_train_test_feature_drift_summary(
            non_empty_df, non_empty_df, features=("roa", "roa")
        )
    with pytest.raises(ContractViolationError, match="missing"):
        compute_train_test_feature_drift_summary(
            non_empty_df,
            pl.DataFrame({"other": [1.0]}),
            features=("roa",),
        )
    with pytest.raises(ContractViolationError, match="missing"):
        compute_train_test_feature_drift_summary(
            pl.DataFrame({"other": [1.0]}),
            non_empty_df,
            features=("roa",),
        )
    import numpy as np

    bad_bins_cases: tuple[Any, ...] = (1, 0, -3, True, False, np.bool_(True), 2.5)
    for bad_bins in bad_bins_cases:
        with pytest.raises(ContractViolationError, match="n_bins"):
            compute_train_test_feature_drift_summary(
                non_empty_df, non_empty_df, features=("roa",), n_bins=bad_bins
            )
    bad_thresh_cases: tuple[Any, ...] = (
        -0.01,
        float("nan"),
        float("inf"),
        float("-inf"),
        True,
        False,
        np.bool_(True),
    )
    for bad_thresh in bad_thresh_cases:
        with pytest.raises(ContractViolationError, match="alert_threshold"):
            compute_train_test_feature_drift_summary(
                non_empty_df,
                non_empty_df,
                features=("roa",),
                alert_threshold=bad_thresh,
            )

    # Failing persist_train_test_feature_drift_artifacts leaves zero partial artifacts.
    bad_dir = tmp_path / "should_not_exist"
    with pytest.raises(ContractViolationError):
        eval_mod.persist_train_test_feature_drift_artifacts(
            bad_dir, non_empty_df, non_empty_df, features=("missing_col",)
        )
    assert not bad_dir.exists()


def test_run_ml_eval_685_onset_alignment_and_both_artifact_paths() -> None:
    """T3.5 (O2): core helpers stay pure; run_ml_eval_685 aligns onset cohort in both publish & --skip-publish."""
    import inspect

    import scripts.run_ml_eval_685 as eval_mod
    from finintel.ml.supervised.train import (
        compute_feature_deciles,
        compute_train_test_feature_drift_summary,
    )

    # Construct train & test where onset rows are identical, while already_distressed_at_t=True,
    # already_distressed_at_t=None, and distress_target=None carry extreme shift values.
    onset_vals = [float(i) / 40.0 for i in range(40)]
    train_raw = pl.DataFrame(
        {
            "roa": onset_vals + [50.0] * 15,
            "already_distressed_at_t": [False] * 40 + [True] * 10 + [None] * 5,
            "distress_target": [0] * 35 + [1] * 5 + [0] * 15,
        }
    )
    test_raw = pl.DataFrame(
        {
            "roa": onset_vals + [-50.0] * 20,
            "already_distressed_at_t": [False] * 40 + [True] * 10 + [False] * 10,
            "distress_target": [0] * 35 + [1] * 5 + [0] * 10 + [None] * 10,
        }
    )

    # 1. Core helpers remain pure (no implicit filtering of already_distressed / null target).
    raw_dec = compute_feature_deciles(test_raw, features=("roa",))
    assert raw_dec["rows"] == 60
    raw_drift = compute_train_test_feature_drift_summary(
        train_raw, test_raw, features=("roa",)
    )
    assert raw_drift["train_rows"] == 55
    assert raw_drift["test_rows"] == 60
    assert raw_drift["features"]["roa"]["psi"] > 0.10

    # 2. _align_onset_cohort filters to ~already_distressed_at_t.fill_null(True) & distress_target.is_not_null().
    train_onset = eval_mod._align_onset_cohort(train_raw)
    test_onset = eval_mod._align_onset_cohort(test_raw)
    assert train_onset.height == 40
    assert test_onset.height == 40
    aligned_drift = compute_train_test_feature_drift_summary(
        train_onset, test_onset, features=("roa",)
    )
    assert aligned_drift["train_rows"] == 40
    assert aligned_drift["test_rows"] == 40
    assert aligned_drift["features"]["roa"]["psi"] == pytest.approx(0.0, abs=1e-12)

    # Pass-through when onset columns are absent.
    plain = pl.DataFrame({"roa": [0.1, 0.2, 0.3]})
    assert eval_mod._align_onset_cohort(plain).height == 3

    # 3. AST-verify BOTH publish_production_685_snapshot and main() (including --skip-publish)
    #    invoke _assert_safe_publish_root, wrap exact train/test splits in _align_onset_cohort(...),
    #    keep publish_info compact, and record full train_vs_test_23feat_psi in eval_summary_685.json.
    import ast
    import textwrap

    def _find_calls(node: ast.AST, func_name: str) -> list[ast.Call]:
        return [
            call
            for call in ast.walk(node)
            if isinstance(call, ast.Call)
            and isinstance(call.func, ast.Name)
            and call.func.id == func_name
        ]

    pub_src = inspect.getsource(eval_mod.publish_production_685_snapshot)
    pub_ast = ast.parse(textwrap.dedent(pub_src))
    pub_calls = _find_calls(pub_ast, "persist_train_test_feature_drift_artifacts")
    assert len(pub_calls) == 1
    assert len(pub_calls[0].args) >= 3
    assert ast.unparse(pub_calls[0].args[1]) == "_align_onset_cohort(splits['train'])"
    assert ast.unparse(pub_calls[0].args[2]) == "_align_onset_cohort(splits['test'])"
    assert len(_find_calls(pub_ast, "_assert_safe_publish_root")) >= 1
    assert '"artifacts_dir"' in pub_src

    main_src = inspect.getsource(eval_mod.main)
    main_ast = ast.parse(textwrap.dedent(main_src))
    safe_calls = _find_calls(main_ast, "_assert_safe_publish_root")
    assert len(safe_calls) >= 1
    skip_if_nodes = [
        stmt
        for stmt in ast.walk(main_ast)
        if isinstance(stmt, ast.If) and "skip_publish" in ast.unparse(stmt.test)
    ]
    assert len(skip_if_nodes) == 1
    skip_if = skip_if_nodes[0]
    assert safe_calls[0].lineno < skip_if.lineno
    # Polarity-agnostic selection of the skip_publish=True branch (works for `if not args.skip_publish`
    # and `if args.skip_publish` alike).
    is_negated = isinstance(skip_if.test, ast.UnaryOp) and isinstance(
        skip_if.test.op, ast.Not
    )
    skip_branch = skip_if.orelse if is_negated else skip_if.body
    skip_branch_calls = [
        call
        for branch_stmt in skip_branch
        for call in _find_calls(
            branch_stmt, "persist_train_test_feature_drift_artifacts"
        )
    ]
    assert len(skip_branch_calls) == 1
    assert len(skip_branch_calls[0].args) >= 3
    assert (
        ast.unparse(skip_branch_calls[0].args[1])
        == "_align_onset_cohort(prod_splits_ex['train'])"
    )
    assert (
        ast.unparse(skip_branch_calls[0].args[2])
        == "_align_onset_cohort(prod_splits_ex['test'])"
    )
    assert '"train_vs_test_23feat_psi": train_vs_test_23feat_psi' in main_src


def test_t35_fix_round1_discrete_point_mass_overflow_safety_threshold_and_mutants(
    tmp_path: Path,
) -> None:
    """T3.5 Fix Round 1 (F1-F5 & R11): discrete/point-mass/constant-shift PSI, overflow-safe
    quantiles, --skip-publish safety guard, decoupled threshold keys, and mutation killers."""
    import warnings

    import numpy as np

    import scripts.run_ml_eval_685 as eval_mod
    from finintel.ml.supervised.train import (
        compute_feature_deciles,
        compute_train_test_feature_drift_summary,
    )

    # F1a: Shifted boolean (95% False -> 5% False) produces PSI > 0.10 (no silent 0.0),
    # and n0=49,50,51 out of 100 progresses smoothly without cliff discontinuity.
    bool_tr = pl.DataFrame(
        {"is_filed_late": pl.Series([False] * 95 + [True] * 5, dtype=pl.Boolean)}
    )
    bool_te = pl.DataFrame(
        {"is_filed_late": pl.Series([False] * 5 + [True] * 95, dtype=pl.Boolean)}
    )
    bool_drift = compute_train_test_feature_drift_summary(
        bool_tr, bool_te, features=("is_filed_late",)
    )
    assert bool_drift["features"]["is_filed_late"]["psi"] is not None
    assert bool_drift["features"]["is_filed_late"]["psi"] > 0.10
    assert bool_drift["features_above_0_10"] == ["is_filed_late"]
    assert bool_drift["features_above_threshold"] == ["is_filed_late"]

    cliff_psis: list[float] = []
    for n0 in (49, 50, 51):
        tr_c = pl.DataFrame(
            {"b": pl.Series([False] * n0 + [True] * (100 - n0), dtype=pl.Boolean)}
        )
        te_c = pl.DataFrame(
            {"b": pl.Series([False] * 5 + [True] * 95, dtype=pl.Boolean)}
        )
        res_c = compute_train_test_feature_drift_summary(tr_c, te_c, features=("b",))
        psi_c = res_c["features"]["b"]["psi"]
        assert psi_c is not None and psi_c > 1.0
        cliff_psis.append(psi_c)
    assert cliff_psis[0] < cliff_psis[1] < cliff_psis[2]

    # F1b: >90%-zero discrete count feature AND >90% continuous point-mass (both low-end and
    # high-end point masses with >n_bins unique tail values) shifted to 50% yield PSI > 0.10.
    count_tr = pl.DataFrame({"overdue": [0.0] * 905 + [1.0] * 60 + [2.0] * 35})
    count_te = pl.DataFrame({"overdue": [0.0] * 500 + [2.0] * 500})
    count_drift = compute_train_test_feature_drift_summary(
        count_tr, count_te, features=("overdue",)
    )
    assert count_drift["features"]["overdue"]["psi"] is not None
    assert count_drift["features"]["overdue"]["psi"] > 0.10

    lo_mass_tr = pl.DataFrame(
        {
            "tail_lo": [0.0] * 905 + [float((i % 15) + 1) for i in range(95)],
            "tail_hi": [100.0] * 905 + [float(-((i % 15) + 1)) for i in range(95)],
        }
    )
    lo_mass_te = pl.DataFrame(
        {
            "tail_lo": [0.0] * 500 + [float((i % 15) + 1) for i in range(500)],
            "tail_hi": [100.0] * 500 + [float(-((i % 15) + 1)) for i in range(500)],
        }
    )
    mass_drift = compute_train_test_feature_drift_summary(
        lo_mass_tr, lo_mass_te, features=("tail_lo", "tail_hi")
    )
    assert mass_drift["features"]["tail_lo"]["psi"] > 0.10
    assert mass_drift["features"]["tail_hi"]["psi"] > 0.10

    # F1c: Constant train vs shifted test triggers PSI > 0.10, while identical constant stays 0.0.
    const_tr = pl.DataFrame({"c": [0.0] * 50})
    const_te_same = pl.DataFrame({"c": [0.0] * 50})
    const_te_shift = pl.DataFrame({"c": [100.0] * 50})
    assert compute_train_test_feature_drift_summary(
        const_tr, const_te_same, features=("c",)
    )["features"]["c"]["psi"] == pytest.approx(0.0)
    const_shift_res = compute_train_test_feature_drift_summary(
        const_tr, const_te_shift, features=("c",)
    )
    assert const_shift_res["features"]["c"]["psi"] is not None
    assert const_shift_res["features"]["c"]["psi"] > 0.10

    # F2: Extreme finite float64 [-1e308, 1e308] never overflows into NaN/Inf or emits
    # RuntimeWarning, persists all 3 valid JSON files; -0.0 normalizes to +0.0;
    # non-Sequence features (None, set) raise ContractViolationError.
    normal_tr = pl.DataFrame({"roa": [float(i) for i in range(20)]})
    extreme_te = pl.DataFrame({"roa": [-1e308, 1e308]})
    with warnings.catch_warnings():
        warnings.simplefilter("error", RuntimeWarning)
        ext_dec = compute_feature_deciles(extreme_te, features=("roa",))
        ext_dir = tmp_path / "extreme_run"
        eval_mod.persist_train_test_feature_drift_artifacts(
            ext_dir, normal_tr, extreme_te, features=("roa",)
        )
    assert all(
        v is not None and math.isfinite(v)
        for v in ext_dec["features"]["roa"]["deciles"].values()
    )
    assert ext_dec["features"]["roa"]["deciles"]["p00"] == -1e308
    assert ext_dec["features"]["roa"]["deciles"]["p50"] == 0.0
    assert ext_dec["features"]["roa"]["deciles"]["p100"] == 1e308
    for fname in (
        "train_feature_deciles.json",
        "test_feature_deciles.json",
        "train_vs_test_23feat_psi.json",
    ):
        assert (ext_dir / fname).is_file()
        json.loads((ext_dir / fname).read_text(encoding="utf-8"))

    neg_zero_df = pl.DataFrame({"roa": [-0.0] * 20})
    neg_zero_dec = compute_feature_deciles(neg_zero_df, features=("roa",))
    for val in neg_zero_dec["features"]["roa"]["deciles"].values():
        assert val == 0.0
        assert math.copysign(1.0, val) == 1.0

    bad_feature_containers: tuple[Any, ...] = (None, {"roa"})
    for bad_feats in bad_feature_containers:
        with pytest.raises(ContractViolationError, match="features"):
            compute_feature_deciles(normal_tr, features=bad_feats)
        with pytest.raises(ContractViolationError, match="features"):
            compute_train_test_feature_drift_summary(
                normal_tr, normal_tr, features=bad_feats
            )

    # F3: _assert_safe_publish_root blocks frozen source archive roots (live & go-live).
    for protected in (
        eval_mod.DEFAULT_MAIN_REPO / "data" / "live_fhsc_universe",
        eval_mod.DEFAULT_MAIN_REPO / "data" / "live_fhsc_universe" / "nested",
        eval_mod.DEFAULT_MAIN_REPO / "data" / "go_live_nfr_run",
    ):
        with pytest.raises(ContractViolationError, match="protected"):
            eval_mod._assert_safe_publish_root(protected)
    assert (
        eval_mod._assert_safe_publish_root(tmp_path / "safe_run")
        == (tmp_path / "safe_run").resolve()
    )

    # F4 (Ruling R11): Decouple features_above_0_10 (strictly > 0.10) from
    # features_above_threshold (strictly > alert_threshold).
    grid_100 = [float(i) for i in range(100)]
    r11_tr = pl.DataFrame({"mod_feat": grid_100, "big_feat": grid_100})
    r11_te = pl.DataFrame(
        {
            "mod_feat": [float(i) + 8.0 for i in range(100)],
            "big_feat": [float(i) + 35.0 for i in range(100)],
        }
    )
    r11_res = compute_train_test_feature_drift_summary(
        r11_tr,
        r11_te,
        features=("mod_feat", "big_feat"),
        alert_threshold=0.25,
    )
    mod_psi = r11_res["features"]["mod_feat"]["psi"]
    big_psi = r11_res["features"]["big_feat"]["psi"]
    assert mod_psi is not None and 0.10 < mod_psi < 0.25
    assert big_psi is not None and big_psi > 0.25
    assert r11_res["features_above_0_10"] == ["big_feat", "mod_feat"]
    assert r11_res["features_above_threshold"] == ["big_feat"]

    # F5 mutation killers:
    # (a) n_bins=2 vs n_bins=10 produce distinct PSI on shifted data.
    shift_tr = pl.DataFrame({"x": grid_100})
    shift_te = pl.DataFrame({"x": [float(i) + 15.0 for i in range(100)]})
    psi_2 = compute_train_test_feature_drift_summary(
        shift_tr, shift_te, features=("x",), n_bins=2
    )["features"]["x"]["psi"]
    psi_10 = compute_train_test_feature_drift_summary(
        shift_tr, shift_te, features=("x",), n_bins=10
    )["features"]["x"]["psi"]
    assert psi_2 is not None and psi_10 is not None
    assert abs(psi_10 - psi_2) > 0.20

    # (b) Unsorted features=("z_feat", "a_feat") both above threshold return sorted lists.
    unsorted_tr = pl.DataFrame({"z_feat": grid_100, "a_feat": grid_100})
    unsorted_te = pl.DataFrame(
        {
            "z_feat": [float(i) + 40.0 for i in range(100)],
            "a_feat": [float(i) + 40.0 for i in range(100)],
        }
    )
    unsorted_res = compute_train_test_feature_drift_summary(
        unsorted_tr, unsorted_te, features=("z_feat", "a_feat")
    )
    assert unsorted_res["features_above_0_10"] == ["a_feat", "z_feat"]
    assert unsorted_res["features_above_threshold"] == ["a_feat", "z_feat"]

    # (c) (non_empty, empty) and (empty, empty) DataFrame pairs.
    empty_x = pl.DataFrame(schema={"x": pl.Float64})
    ne_empty = compute_train_test_feature_drift_summary(
        shift_tr, empty_x, features=("x",)
    )
    assert ne_empty["train_rows"] == 100
    assert ne_empty["test_rows"] == 0
    assert ne_empty["features"]["x"]["train_missing_rate"] == pytest.approx(0.0)
    assert ne_empty["features"]["x"]["test_missing_rate"] is None
    assert ne_empty["features"]["x"]["missing_rate_delta"] is None
    assert ne_empty["features"]["x"]["psi"] is None
    assert ne_empty["mean_psi"] is None
    assert ne_empty["max_psi"] is None
    assert ne_empty["features_above_0_10"] == []
    assert ne_empty["features_above_threshold"] == []

    ee = compute_train_test_feature_drift_summary(empty_x, empty_x, features=("x",))
    assert ee["train_rows"] == 0
    assert ee["test_rows"] == 0
    assert ee["features"]["x"]["train_missing_rate"] is None
    assert ee["features"]["x"]["test_missing_rate"] is None
    assert ee["features"]["x"]["missing_rate_delta"] is None
    assert ee["mean_psi"] is None

    # (e) Valid NumPy scalar n_bins=np.int64(10), alert_threshold=np.float32(0.10), and -inf values.
    neginf_tr = pl.DataFrame(
        {"x": [float("-inf"), float("inf"), float("nan"), None, *grid_100[:16]]}
    )
    neginf_te = pl.DataFrame(
        {"x": [float("-inf"), None, *(v + 0.5 for v in grid_100[:18])]}
    )
    n_bins_np: Any = np.int64(10)
    thresh_np: Any = np.float32(0.10)
    np_scalar_res = compute_train_test_feature_drift_summary(
        neginf_tr,
        neginf_te,
        features=("x",),
        n_bins=n_bins_np,
        alert_threshold=thresh_np,
    )
    assert type(np_scalar_res["n_bins"]) is int
    assert np_scalar_res["n_bins"] == 10
    assert type(np_scalar_res["alert_threshold"]) is float
    assert np_scalar_res["alert_threshold"] == pytest.approx(0.10, abs=1e-6)
    assert np_scalar_res["features"]["x"]["train_finite_count"] == 16
    assert np_scalar_res["features"]["x"]["test_finite_count"] == 18
    assert np_scalar_res["features"]["x"]["train_missing_rate"] == pytest.approx(4 / 20)
    assert np_scalar_res["features"]["x"]["test_missing_rate"] == pytest.approx(2 / 20)
    assert np_scalar_res["features"]["x"]["psi"] is not None
    json.dumps(np_scalar_res, allow_nan=False)


def test_render_report_markdown_surfaces_v3_diagnostics_and_handles_none_bss() -> None:
    """Action 4: render_report_markdown surfaces all V1/V1.5 diagnostics, handles None BSS, and preserves strict JSON."""
    import scripts.run_ml_eval_685 as eval_mod
    from finintel.ml.supervised.train import MODEL_VERSION

    # Also verify T3.5-D1 hardening: _align_onset_cohort filters non-CORPORATE rows when column exists.
    mixed_regime = pl.DataFrame(
        {
            "accounting_regime": ["CORPORATE", "BANK", "SECURITIES", None, "CORPORATE"],
            "already_distressed_at_t": [False, False, False, False, True],
            "distress_target": [0, 1, 0, 1, 1],
            "roa": [0.05, 0.01, 0.02, 0.03, -0.10],
        }
    )
    corp_aligned = eval_mod._align_onset_cohort(mixed_regime)
    assert corp_aligned.height == 1
    assert corp_aligned["accounting_regime"].to_list() == ["CORPORATE"]

    # Verify fail-closed required walk-forward year guard rejects missing trainable years.
    assert eval_mod.REQUIRED_EXACT_WF_YEARS == (2022, 2023, 2024, 2025)
    with pytest.raises(ContractViolationError, match="2023"):
        eval_mod._assert_required_wf_years(
            {
                "evaluated_years": [2022, 2024, 2025],
                "skipped_year_reasons": {"2023": "InsufficientModelData: missing"},
            },
            eval_mod.REQUIRED_EXACT_WF_YEARS,
            label="wf_exact",
        )

    def _model_metrics(bss: float | None = 0.08) -> dict[str, float | None]:
        return {
            "roc_auc": 0.812,
            "pr_auc": 0.245,
            "brier_score": 0.0215,
            "brier_skill_score": bss,
            "f2_score": 0.362,
            "recall_at_top_5_percent": 0.340,
            "recall_at_top_10_percent": 0.520,
        }

    def _boot_block() -> dict[str, Any]:
        return {
            m: {
                "point": _model_metrics(0.085),
                "ci95": {
                    "roc_auc": [0.740, 0.875],
                    "pr_auc": [0.165, 0.335],
                    "brier_score": [0.0180, 0.0250],
                    "brier_skill_score": [0.015, 0.145],
                    "f2_score": [0.275, 0.445],
                    "recall_at_top_5_percent": [0.250, 0.430],
                    "recall_at_top_10_percent": [0.420, 0.620],
                },
                "n_bootstrap_valid": 1000,
                "n_clusters": 520,
            }
            for m in ("Baseline_1_AltmanZ", "Baseline_2_Logit", "XGBoost")
        }

    yr_summary = {
        m: {
            "roc_auc": {"mean": 0.812, "std": 0.031, "n_years": 4},
            "pr_auc": {"mean": 0.245, "std": 0.042, "n_years": 4},
        }
        for m in ("Baseline_1_AltmanZ", "Baseline_2_Logit", "XGBoost")
    }

    per_event_sample = {
        "total_positive_count": 20,
        "common_positive_count": 20,
        "attributed_positive_count": 20,
        "unattributed_positive_count": 0,
        "per_event_type": {
            "CONTROL": {
                "support": 6,
                "hits": {"Baseline_1_AltmanZ": 2, "Baseline_2_Logit": 3, "XGBoost": 4},
                "recall": {
                    "Baseline_1_AltmanZ": 2 / 6,
                    "Baseline_2_Logit": 3 / 6,
                    "XGBoost": 4 / 6,
                },
            },
            "TRADING_RESTRICTION": {
                "support": 5,
                "hits": {"Baseline_1_AltmanZ": 1, "Baseline_2_Logit": 3, "XGBoost": 4},
                "recall": {
                    "Baseline_1_AltmanZ": 1 / 5,
                    "Baseline_2_Logit": 3 / 5,
                    "XGBoost": 4 / 5,
                },
            },
            "SUSPENSION": {
                "support": 3,
                "hits": {"Baseline_1_AltmanZ": 1, "Baseline_2_Logit": 2, "XGBoost": 2},
                "recall": {
                    "Baseline_1_AltmanZ": 1 / 3,
                    "Baseline_2_Logit": 2 / 3,
                    "XGBoost": 2 / 3,
                },
            },
            "FORCED_DELISTING": {
                "support": 4,
                "hits": {"Baseline_1_AltmanZ": 2, "Baseline_2_Logit": 2, "XGBoost": 3},
                "recall": {
                    "Baseline_1_AltmanZ": 2 / 4,
                    "Baseline_2_Logit": 2 / 4,
                    "XGBoost": 3 / 4,
                },
            },
            "ADVERSE_OR_DISCLAIMER_AUDIT": {
                "support": 2,
                "hits": {"Baseline_1_AltmanZ": 0, "Baseline_2_Logit": 1, "XGBoost": 1},
                "recall": {
                    "Baseline_1_AltmanZ": 0.0,
                    "Baseline_2_Logit": 0.5,
                    "XGBoost": 0.5,
                },
            },
        },
    }

    def _make_per_year(years: Sequence[int], *, all_none_bss: bool) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for yr in years:
            bss_val = None if (all_none_bss or yr == 2025) else 0.075
            models_y = {
                m: _model_metrics(bss_val)
                for m in ("Baseline_1_AltmanZ", "Baseline_2_Logit", "XGBoost")
            }
            out[str(yr)] = {
                "oof_strategy": "PURGED_TEMPORAL_OOF",
                "best_n_estimators": 60 if yr == 2022 else 45,
                "platt_slope": 1.35,
                "train_rows": 4000 + (yr - 2021) * 1500,
                "train_positive_rows": 120 + (yr - 2021) * 60,
                "train_unique_positive_issuers": 45 + (yr - 2021) * 20,
                "train_models": models_y,
                "test": {
                    "common_sample_count": 1200,
                    "positive_count": 40,
                    "unique_positive_issuers": 18,
                    "unique_issuers": 412,
                    "calibration_ece": {
                        m: {
                            "ece_uniform": 0.014,
                            "ece_quantile": 0.011,
                            "mean_predicted_prob": 0.032,
                            "empirical_rate": 0.033,
                            "pred_to_emp_ratio": 0.97,
                        }
                        for m in ("Baseline_1_AltmanZ", "Baseline_2_Logit", "XGBoost")
                    },
                    "cluster_bootstrap_ci95": _boot_block(),
                    "models": models_y,
                },
                "true_unseen_issuers": {
                    "common_sample_count": 900,
                    "positive_count": 25,
                    "unique_positive_issuers": 12,
                    "unique_issuers": 350,
                    "models": models_y,
                },
                "per_event_type_recall": per_event_sample,
            }
        return out

    paired_block = {
        "XGBoost_vs_Logit": {
            "delta_point": {"pr_auc": 0.041, "roc_auc": 0.055, "brier_score": -0.0018},
            "delta_ci95": {
                "pr_auc": [0.012, 0.074],
                "roc_auc": [0.020, 0.091],
                "brier_score": [-0.0032, -0.0004],
            },
            "p_value_two_sided": {
                "pr_auc": 0.004,
                "roc_auc": 0.002,
                "brier_score": 0.012,
            },
            "n_bootstrap_valid": 1000,
            "n_clusters": 520,
        },
        "XGBoost_vs_AltmanZ": {
            "delta_point": {"pr_auc": 0.095, "roc_auc": 0.145, "brier_score": -0.0045},
            "delta_ci95": {
                "pr_auc": [0.048, 0.142],
                "roc_auc": [0.092, 0.198],
                "brier_score": [-0.0070, -0.0021],
            },
            "p_value_two_sided": {
                "pr_auc": 0.000,
                "roc_auc": 0.000,
                "brier_score": 0.001,
            },
            "n_bootstrap_valid": 1000,
            "n_clusters": 520,
        },
        "Logit_vs_AltmanZ": {
            "delta_point": {"pr_auc": 0.054, "roc_auc": 0.090, "brier_score": -0.0027},
            "delta_ci95": {
                "pr_auc": [0.015, 0.095],
                "roc_auc": [0.045, 0.135],
                "brier_score": [-0.0048, -0.0005],
            },
            "p_value_two_sided": {
                "pr_auc": 0.008,
                "roc_auc": 0.001,
                "brier_score": 0.018,
            },
            "n_bootstrap_valid": 1000,
            "n_clusters": 520,
        },
    }

    prior_shift_arm = {
        m: {
            "n_total_rows": 4800,
            "ece_raw_platt": 0.015,
            "ece_prior_adjusted_recent8q": 0.012,
            "ece_sld_em": 0.018,
            "ece_quantile_raw_platt": 0.011,
            "ece_quantile_prior_adjusted_recent8q": 0.009,
            "ece_quantile_sld_em": 0.014,
            "brier_raw_platt": 0.0221,
            "brier_prior_adjusted_recent8q": 0.0216,
            "brier_sld_em": 0.0228,
            "bss_raw_platt": 0.072,
            "bss_prior_adjusted_recent8q": 0.091,
            "bss_sld_em": 0.045,
        }
        for m in ("Baseline_1_AltmanZ", "Baseline_2_Logit", "XGBoost")
    }

    tiers_ok = [
        {
            "risk_tier": f"R{i}",
            "count": 200,
            "positive_count": i * 2,
            "empirical_event_rate": 0.01 * i,
        }
        for i in range(1, 6)
    ]

    wf_exact = {
        "test_years": [2021, 2022, 2023, 2024, 2025],
        "evaluated_years": [2022, 2023, 2024, 2025],
        "skipped_years": [2021],
        "skipped_year_reasons": {
            "2021": "InsufficientModelData: No temporal early-stopping window with both classes."
        },
        "per_year": _make_per_year((2022, 2023, 2024, 2025), all_none_bss=True),
        "yearly_summary_all_oos": yr_summary,
        "yearly_summary_true_unseen": yr_summary,
        "pooled_oos_cluster_bootstrap": _boot_block(),
        "pooled_true_unseen_cluster_bootstrap": _boot_block(),
        "paired_oos_comparisons": paired_block,
        "pooled_prior_shift_calibration_diagnostics": prior_shift_arm,
        "pooled_oos_risk_tier_reliability": {
            "tiers": tiers_ok,
            "is_monotone_non_decreasing": True,
        },
    }
    wf_expanded = {
        "test_years": [2021, 2022, 2023, 2024, 2025],
        "evaluated_years": [2021, 2022, 2023, 2024, 2025],
        "skipped_years": [],
        "skipped_year_reasons": {},
        "per_year": _make_per_year((2021, 2022, 2023, 2024, 2025), all_none_bss=False),
        "yearly_summary_all_oos": yr_summary,
        "yearly_summary_true_unseen": yr_summary,
        "pooled_oos_cluster_bootstrap": _boot_block(),
        "pooled_true_unseen_cluster_bootstrap": _boot_block(),
        "paired_oos_comparisons": paired_block,
        "pooled_prior_shift_calibration_diagnostics": prior_shift_arm,
        "pooled_oos_risk_tier_reliability": {
            "tiers": tiers_ok,
            "is_monotone_non_decreasing": True,
        },
    }

    psi_ok = {
        "reference_rows": 4000,
        "target_rows": 1200,
        "mean_feature_psi": 0.042,
        "max_feature_psi": 0.115,
        "features_psi_gt_0_25": [],
        "mean_ref_missing_rate": 0.020,
        "mean_tgt_missing_rate": 0.022,
        "score_drift": {
            "score_psi": 0.018,
            "ref_r4_r5_share": 0.10,
            "tgt_r4_r5_share": 0.11,
            "r4_r5_share_delta": 0.01,
        },
    }

    summary: dict[str, Any] = {
        "run_id": "ml03b_685_v3_test_run",
        "model_version": MODEL_VERSION,
        "code_commit_sha": "0e5f6a3abcde",
        "generated_at": "2026-12-04T06:30:00+00:00",
        "as_of": "2026-11-22",
        "issuers_count": 685,
        "exchange_counts": {"HOSE": 280, "HNX": 110, "UPCOM": 295},
        "facts_raw_rows": 100000,
        "stub_harmonized_rows": 4,
        "qg1_clean_facts": 99500,
        "qg1_critical_issuers": 2,
        "qg1_critical_ratio": 0.0029,
        "reg_events_count": 1902,
        "reg_positive_issuers": 255,
        "reg_provenance_complete": True,
        "industry_snapshot_backdated_count": 0,
        "onset_by_year": [],
        "walk_forward_exact": wf_exact,
        "walk_forward_expanded": wf_expanded,
        "walk_forward_expanded_delay37": wf_expanded,
        "walk_forward_mode_a": wf_exact,
        "model_selection_decision": {
            "exact": {
                "status": "XGB_WINS",
                "selected_model": "XGBoost",
                "baseline_challenger": "Baseline_2_Logit",
                "min_practical_delta": 0.01,
                "delta_pr_auc_point": 0.041,
                "delta_pr_auc_ci95": [0.012, 0.074],
                "p_value_two_sided": 0.004,
                "tie_break_metrics": {},
                "rationale": "XGBoost outperforms Baseline_2_Logit on pooled OOS PR-AUC.",
            },
            "expanded": {
                "status": "XGB_WINS",
                "selected_model": "XGBoost",
                "baseline_challenger": "Baseline_2_Logit",
                "min_practical_delta": 0.01,
                "delta_pr_auc_point": 0.039,
                "delta_pr_auc_ci95": [0.015, 0.068],
                "p_value_two_sided": 0.002,
                "tie_break_metrics": {},
                "rationale": "XGBoost outperforms Baseline_2_Logit on expanded pooled OOS PR-AUC.",
            },
        },
        "global_feature_importance": {
            "total_gain": 1245.5,
            "total_splits": 410,
            "reference_rows": 1200,
            "features": [
                {
                    "feature": "overdue_or_late_count_4q",
                    "gain_share": 0.285,
                    "split_share": 0.140,
                    "mean_abs_shap": 0.421,
                    "tree_coverage": 0.850,
                },
                {
                    "feature": "altman_z_double_prime",
                    "gain_share": 0.192,
                    "split_share": 0.165,
                    "mean_abs_shap": 0.318,
                    "tree_coverage": 0.780,
                },
            ],
        },
        "prior_shift_calibration_diagnostics": {
            "exact": prior_shift_arm,
            "expanded": prior_shift_arm,
        },
        "train_vs_test_23feat_psi": {
            "feature_count": 23,
            "train_rows": 9859,
            "test_rows": 1291,
            "n_bins": 10,
            "alert_threshold": 0.10,
            "mean_psi": 0.058,
            "max_psi": 0.184,
            "features_above_0_10": ["overdue_or_late_count_4q"],
            "features_above_threshold": ["overdue_or_late_count_4q"],
            "features": {
                "overdue_or_late_count_4q": {
                    "psi": 0.184,
                    "train_missing_rate": 0.000,
                    "test_missing_rate": 0.002,
                    "missing_rate_delta": 0.002,
                }
            },
        },
        "production_oof_reliability": {
            "tiers": tiers_ok,
            "is_monotone_non_decreasing": True,
        },
        "reliability_exact_2022_2025": {
            "tiers": tiers_ok,
            "is_monotone_non_decreasing": True,
        },
        "psi_exact": psi_ok,
        "psi_expanded": psi_ok,
        "case_studies": [],
        "publish_info": None,
    }

    # Strict JSON validation (zero NaN / Infinity).
    json.dumps(summary, allow_nan=False)

    md = eval_mod.render_report_markdown(summary)
    assert MODEL_VERSION in md
    assert "0e5f6a3abcde" in md
    assert "ml03b_685_v3_test_run" in md
    assert "Pooled F2 [95% CI]" in md
    assert "0.362 [0.275, 0.445]" in md
    assert "XGB_WINS" in md
    assert "XGBoost_vs_Logit" in md
    assert "XGBoost_vs_AltmanZ" in md
    assert "Logit_vs_AltmanZ" in md
    assert "raw_platt" in md
    assert "prior_adjusted_recent8q" in md
    assert "sld_em" in md
    assert "| **2025** | 412 |" in md  # Test 2025 unique_issuers
    assert "CONTROL" in md
    assert "TRADING_RESTRICTION" in md
    assert "SUSPENSION" in md
    assert "FORCED_DELISTING" in md
    assert "ADVERSE_OR_DISCLAIMER_AUDIT" in md
    assert "overdue_or_late_count_4q" in md
    assert "| 85.0% |" in md  # tree_coverage
    assert "0.058" in md and "0.184" in md  # train_vs_test_23feat_psi mean/max
    assert "No temporal early-stopping window with both classes." in md


def test_sanitize_json_payload_warns_on_non_finite_handles_sets_and_rejects_key_collisions(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Fix Round 1 (F3/I3): _sanitize_json_payload logs warning on NaN/Inf, sorts sets, rejects key collisions."""
    import logging

    import numpy as np

    import scripts.run_ml_eval_685 as eval_mod

    payload: dict[str, Any] = {
        "nan_val": float("nan"),
        "inf_val": float("inf"),
        "np_ninf": np.float64("-inf"),
        "ok_float": 1.25,
        "my_set": {3, 1, 2},
        "my_frozenset": frozenset({"b", "a"}),
        "arr": np.array([1.0, float("nan")]),
    }
    with caplog.at_level(logging.WARNING, logger="finintel.ml_eval_685"):
        cleaned = eval_mod._sanitize_json_payload(payload)

    assert cleaned["nan_val"] is None
    assert cleaned["inf_val"] is None
    assert cleaned["np_ninf"] is None
    assert cleaned["ok_float"] == pytest.approx(1.25)
    assert cleaned["my_set"] == [1, 2, 3]
    assert cleaned["my_frozenset"] == ["a", "b"]
    assert cleaned["arr"] == [1.0, None]
    json.dumps(cleaned, allow_nan=False)
    warn_msgs = [r.getMessage() for r in caplog.records if r.levelno >= logging.WARNING]
    assert len(warn_msgs) >= 4
    assert any("non-finite" in m.lower() for m in warn_msgs)

    # Stringified dict key collision MUST fail closed with ContractViolationError.
    with pytest.raises(ContractViolationError, match="collision"):
        eval_mod._sanitize_json_payload({2021: "int_val", "2021": "str_val"})


def test_render_report_markdown_degenerate_inputs_gfm_pipes_sec14_escaping_and_2021_case_fallback() -> (
    None
):
    """Fix Round 1 (F2/F4/I5): GFM pipes, Sec 14 sort & NaN delta, cell escaping, degenerate inputs, dynamic prose, 2021 fallback arm."""
    import scripts.run_ml_eval_685 as eval_mod
    from finintel.ml.supervised.train import (
        MODEL_VERSION,
        format_walk_forward_summary_table,
    )

    # 1. Case-study 2021 fallback arm-label contract (direct production helper).
    assert (
        eval_mod._resolve_case_study_arm_for_row(False, 2021, {2021}) == "STATUTORY_WF"
    )
    assert eval_mod._resolve_case_study_arm_for_row(False, 2022, {2021}) == "EXACT_WF"
    assert (
        eval_mod._resolve_case_study_arm_for_row(True, 2022, {2021}) == "STATUTORY_WF"
    )
    assert (
        eval_mod._resolve_case_study_arm_for_row(False, 2020, {2021})
        == "STATUTORY_PRE2020_WF"
    )

    # 2. format_walk_forward_summary_table handles explicit None sub-mappings without AttributeError.
    wf_none_sub = {
        "yearly_summary_all_oos": {"XGBoost": {"roc_auc": None, "pr_auc": None}},
        "pooled_oos_cluster_bootstrap": {"XGBoost": {"point": None, "ci95": None}},
        "yearly_summary_true_unseen": None,
        "pooled_true_unseen_cluster_bootstrap": None,
    }
    flat_none = format_walk_forward_summary_table(wf_none_sub)
    assert len(flat_none) == 6
    assert all(r["pooled_roc_auc"] is None for r in flat_none)

    # 3. Rich summary checking GFM Section 13 pipes, Section 14 sort & NaN delta, escaping,
    #    shumway_market Section 15 dedup, and honest dynamic prose when 2021 skipped / 0 positive BSS.
    tiers_ok = [
        {
            "risk_tier": f"R{i}",
            "count": 100,
            "positive_count": i,
            "empirical_event_rate": 0.01 * i,
        }
        for i in range(1, 6)
    ]
    m_none_bss = {
        "roc_auc": 0.80,
        "pr_auc": 0.25,
        "brier_score": 0.02,
        "brier_skill_score": None,
        "f2_score": 0.35,
        "recall_at_top_5_percent": 0.30,
        "recall_at_top_10_percent": 0.50,
    }
    models_none_bss = {
        m: dict(m_none_bss)
        for m in ("Baseline_1_AltmanZ", "Baseline_2_Logit", "XGBoost")
    }
    boot_ok = {
        m: {
            "point": dict(m_none_bss),
            "ci95": {
                "roc_auc": [0.70, 0.88],
                "pr_auc": [0.15, 0.35],
                "brier_skill_score": None,
                "f2_score": [0.25, 0.45],
            },
        }
        for m in ("Baseline_1_AltmanZ", "Baseline_2_Logit", "XGBoost")
    }
    yr_sum = {
        m: {
            "roc_auc": {"mean": 0.80, "std": 0.02},
            "pr_auc": {"mean": 0.25, "std": 0.03},
        }
        for m in ("Baseline_1_AltmanZ", "Baseline_2_Logit", "XGBoost")
    }
    per_year_ex = {
        str(yr): {
            "oof_strategy": "PURGED_TEMPORAL_OOF",
            "best_n_estimators": 60,
            "platt_slope": 1.4,
            "train_rows": 4000,
            "train_positive_rows": 120,
            "train_unique_positive_issuers": 40,
            "train_models": models_none_bss,
            "test": {
                "common_sample_count": 1000,
                "positive_count": 30,
                "unique_positive_issuers": 15,
                "unique_issuers": 412,
                "models": models_none_bss,
            },
            "true_unseen_issuers": {
                "common_sample_count": 800,
                "positive_count": 20,
                "unique_positive_issuers": 10,
                "models": models_none_bss,
            },
        }
        for yr in (2022, 2023, 2024, 2025)
    }
    wf_ex = {
        "evaluated_years": [2022, 2023, 2024, 2025],
        "skipped_years": [2021],
        "skipped_year_reasons": {"2021": "Line1 | pipe\nLine2"},
        "per_year": per_year_ex,
        "yearly_summary_all_oos": yr_sum,
        "yearly_summary_true_unseen": yr_sum,
        "pooled_oos_cluster_bootstrap": boot_ok,
        "pooled_true_unseen_cluster_bootstrap": boot_ok,
        "pooled_oos_risk_tier_reliability": {
            "tiers": tiers_ok,
            "is_monotone_non_decreasing": True,
        },
    }
    wf_merton = dict(wf_ex)
    psi_ok = {
        "reference_rows": 100,
        "target_rows": 50,
        "mean_feature_psi": 0.05,
        "max_feature_psi": 0.12,
        "features_psi_gt_0_25": [],
        "mean_ref_missing_rate": 0.01,
        "mean_tgt_missing_rate": 0.01,
        "score_drift": {
            "score_psi": 0.02,
            "ref_r4_r5_share": 0.10,
            "tgt_r4_r5_share": 0.11,
            "r4_r5_share_delta": 0.01,
        },
    }
    summary_rich: dict[str, Any] = {
        "run_id": "run_r1_fix",
        "model_version": MODEL_VERSION,
        "code_commit_sha": "bc3220c",
        "generated_at": "2026-12-04T07:00:00+00:00",
        "as_of": "2026-11-22",
        "issuers_count": 685,
        "exchange_counts": {"HOSE": 280, "HNX": 110, "UPCOM": 295},
        "facts_raw_rows": 100000,
        "stub_harmonized_rows": 0,
        "qg1_clean_facts": 99000,
        "qg1_critical_issuers": 0,
        "qg1_critical_ratio": 0.0,
        "reg_events_count": 1902,
        "reg_positive_issuers": 255,
        "reg_provenance_complete": True,
        "industry_snapshot_backdated_count": 0,
        "onset_by_year": [],
        "walk_forward_exact": wf_ex,
        "walk_forward_expanded": wf_ex,
        "walk_forward_expanded_delay37": wf_ex,
        "walk_forward_mode_a": wf_ex,
        "walk_forward_merton_ablation": wf_merton,
        "walk_forward_t25_ablations": {
            "shumway_market": dict(wf_merton),
        },
        "model_selection_decision": {
            "exact": {
                "status": None,
                "selected_model": "XGBoost",
                "baseline_challenger": "Baseline_2_Logit",
                "delta_pr_auc_point": None,
                "delta_pr_auc_ci95": None,
                "p_value_two_sided": None,
                "rationale": "Part A | Part B\nLine 2",
            }
        },
        "global_feature_importance": {
            "total_gain": 500.0,
            "total_splits": 100,
            "reference_rows": 500,
            "features": [
                {
                    "feature": "roa",
                    "gain_share": 0.50,
                    "split_share": 0.40,
                    "mean_abs_shap": 0.25,
                    "tree_coverage": 0.85,
                }
            ],
        },
        "train_vs_test_23feat_psi": {
            "train_rows": 1000,
            "test_rows": 500,
            "mean_psi": 0.0,
            "max_psi": 0.0,
            "alert_threshold": 0.10,
            "features_above_0_10": [],
            "features": {
                "a_none_psi": {
                    "psi": None,
                    "train_missing_rate": 0.10,
                    "test_missing_rate": 0.20,
                    "missing_rate_delta": float("nan"),
                },
                "b_none_delta": {
                    "psi": 0.05,
                    "train_missing_rate": None,
                    "test_missing_rate": None,
                    "missing_rate_delta": None,
                },
                "z_zero_psi": {
                    "psi": 0.0,
                    "train_missing_rate": 0.0,
                    "test_missing_rate": 0.0,
                    "missing_rate_delta": 0.0,
                },
            },
        },
        "production_oof_reliability": {
            "tiers": tiers_ok,
            "is_monotone_non_decreasing": True,
        },
        "reliability_exact_2022_2025": {
            "tiers": tiers_ok,
            "is_monotone_non_decreasing": True,
        },
        "psi_exact": psi_ok,
        "psi_expanded": psi_ok,
        "case_studies": [],
        "publish_info": None,
    }
    md_rich = eval_mod.render_report_markdown(summary_rich)
    # GFM Section 13 header pipe count must match delimiter pipe count (7 pipes = 6 cols).
    sec13_lines = md_rich.splitlines()
    sec13_hdr_idx = next(
        i for i, line in enumerate(sec13_lines) if "| Rank | Feature |" in line
    )
    assert sec13_lines[sec13_hdr_idx].count("|") == sec13_lines[
        sec13_hdr_idx + 1
    ].count("|")
    assert "| 1 | `roa` | 50.00% | 40.00% | 0.2500 | 85.0% |" in md_rich
    # Section 14: z_zero_psi (0.0) must sort BEFORE a_none_psi (None), and NaN/None delta must be "—" (not "+0.00 pp" or "— pp").
    assert md_rich.index("`z_zero_psi`") < md_rich.index("`a_none_psi`")
    assert "| `a_none_psi` | — | 10.00% | 20.00% | — |" in md_rich
    assert "| `b_none_delta` | 0.0500 | — | — | — |" in md_rich
    assert "— pp" not in md_rich
    # Cell escaping & None status guard & Section 15 shumway_market dedup.
    assert "`None`" not in md_rich
    assert r"Part A \| Part B Line 2" in md_rich
    assert r"Line1 \| pipe Line2" in md_rich
    assert "T2.5 `shumway_market`" not in md_rich
    # Honest dynamic prose: must NOT claim strictly positive BSS across 2021–2025 when 0/4 positive & 2021 skipped.
    assert (
        "strictly **positive Brier Skill Score across test years (`2021–2025`)"
        not in md_rich
    )
    assert "Branch 1 (`EXACT`, `2022–2025` Pooled)" in md_rich

    # 4. Degenerate summary (empty per_year, None reliability, None ci95/point, empty decision/paired/prior-shift,
    #    bad string global_feature_importance['features'], empty skipped_year_reasons) must NEVER crash
    #    and must NOT emit dangling empty table headers in Sections 10/11/13/15.
    wf_empty: dict[str, Any] = {
        "evaluated_years": [],
        "skipped_years": [],
        "skipped_year_reasons": {},
        "per_year": {},
        "yearly_summary_all_oos": {"XGBoost": {"roc_auc": None, "pr_auc": None}},
        "yearly_summary_true_unseen": None,
        "pooled_oos_cluster_bootstrap": {"XGBoost": {"point": None, "ci95": None}},
        "pooled_true_unseen_cluster_bootstrap": None,
        "paired_oos_comparisons": {"XGBoost_vs_Logit": None},
        "pooled_prior_shift_calibration_diagnostics": {"XGBoost": None},
        "pooled_oos_risk_tier_reliability": None,
    }
    summary_degen: dict[str, Any] = {
        **summary_rich,
        "walk_forward_exact": wf_empty,
        "walk_forward_expanded": wf_empty,
        "walk_forward_expanded_delay37": None,
        "walk_forward_mode_a": wf_empty,
        "walk_forward_merton_ablation": None,
        "walk_forward_t25_ablations": None,
        "model_selection_decision": {"exact": None, "expanded": None},
        "global_feature_importance": {"features": "not_a_list"},
        "prior_shift_calibration_diagnostics": {
            "exact": {"XGBoost": None},
            "expanded": {},
        },
        "train_vs_test_23feat_psi": None,
        "production_oof_reliability": None,
        "reliability_exact_2022_2025": None,
        "psi_exact": {
            "reference_rows": 0,
            "target_rows": 0,
            "mean_feature_psi": None,
            "max_feature_psi": None,
            "features_psi_gt_0_25": [],
            "mean_ref_missing_rate": None,
            "mean_tgt_missing_rate": None,
            "score_drift": None,
        },
        "psi_expanded": {
            "reference_rows": 0,
            "target_rows": 0,
            "mean_feature_psi": None,
            "max_feature_psi": None,
            "features_psi_gt_0_25": [],
            "mean_ref_missing_rate": None,
            "mean_tgt_missing_rate": None,
            "score_drift": None,
        },
    }
    md_degen = eval_mod.render_report_markdown(summary_degen)
    assert "## 10." not in md_degen
    assert "## 11." not in md_degen
    assert "## 12." not in md_degen
    assert "## 13." not in md_degen
    assert "## 14." not in md_degen
    assert "## 15." not in md_degen


def test_extension_ports_preservation_fresh_and_existing_catalogs() -> None:
    """T3.6 Hotfix #2 (B-03): preserve core + pre-existing optional extension ports only."""
    import duckdb

    import scripts.run_ml_eval_685 as eval_mod
    from finintel.storage.ducklake_store import EXTENSION_PORT_CATALOG_TABLES

    assert {
        "regulatory_events",
        "market_prices",
        "corporate_bond_signals",
        "fx_debt_exposure",
    } <= set(EXTENSION_PORT_CATALOG_TABLES)

    # 1. Fresh/sandbox catalog with only core ports (+ non-extension tables) PASSES
    #    and does NOT falsely demand absent V3 bond/FX tables.
    fresh_pre = {"issuers", "_snapshot_audit", "regulatory_events", "market_prices"}
    fresh_expected = eval_mod._expected_extension_ports_after_publish(fresh_pre)
    assert fresh_expected == frozenset({"regulatory_events", "market_prices"})
    eval_mod._verify_preserved_extension_ports(
        fresh_pre,
        {"issuers", "financial_facts", "regulatory_events", "market_prices"},
    )

    # 2. Production catalog with V3 optional bond/FX ports requires ALL pre-existing
    #    optional ports to survive publish_snapshot (B-03 invariant 100% preserved).
    prod_pre = {
        "issuers",
        "regulatory_events",
        "market_prices",
        "corporate_bond_signals",
        "fx_debt_exposure",
    }
    prod_expected = eval_mod._expected_extension_ports_after_publish(prod_pre)
    assert prod_expected == frozenset(
        {
            "regulatory_events",
            "market_prices",
            "corporate_bond_signals",
            "fx_debt_exposure",
        }
    )
    eval_mod._verify_preserved_extension_ports(prod_pre, set(prod_pre))

    with pytest.raises(
        ContractViolationError, match="corporate_bond_signals"
    ) as exc_bond:
        eval_mod._verify_preserved_extension_ports(
            prod_pre,
            {"issuers", "regulatory_events", "market_prices", "fx_debt_exposure"},
        )
    assert "fx_debt_exposure" not in str(exc_bond.value)

    with pytest.raises(ContractViolationError, match="fx_debt_exposure"):
        eval_mod._verify_preserved_extension_ports(
            prod_pre,
            {"issuers", "regulatory_events", "market_prices", "corporate_bond_signals"},
        )

    # Partial optional port catalog: only the pre-existing optional port is required.
    partial_pre = {"regulatory_events", "market_prices", "corporate_bond_signals"}
    assert eval_mod._expected_extension_ports_after_publish(partial_pre) == frozenset(
        {"regulatory_events", "market_prices", "corporate_bond_signals"}
    )
    eval_mod._verify_preserved_extension_ports(partial_pre, set(partial_pre))
    with pytest.raises(ContractViolationError, match="corporate_bond_signals"):
        eval_mod._verify_preserved_extension_ports(
            partial_pre,
            {"regulatory_events", "market_prices"},
        )

    # 3. Missing core port(s) post-publish MUST fail closed even when absent pre-publish.
    with pytest.raises(ContractViolationError, match="regulatory_events"):
        eval_mod._verify_preserved_extension_ports(set(), {"market_prices"})
    with pytest.raises(ContractViolationError, match="market_prices"):
        eval_mod._verify_preserved_extension_ports(set(), {"regulatory_events"})
    with pytest.raises(ContractViolationError) as exc_both:
        eval_mod._verify_preserved_extension_ports(set(), set())
    assert "market_prices" in str(exc_both.value)
    assert "regulatory_events" in str(exc_both.value)

    # 4. Non-extension table dropped post-publish does not trigger extension-port error.
    eval_mod._verify_preserved_extension_ports(
        {"regulatory_events", "market_prices", "ephemeral_staging"},
        {"regulatory_events", "market_prices"},
    )

    # 5. Real DuckDB catalog inspection via _list_ducklake_main_tables.
    con = duckdb.connect(":memory:")
    try:
        con.execute("CREATE TABLE regulatory_events (id INTEGER);")
        con.execute("CREATE TABLE market_prices (id INTEGER);")
        fresh_dl = eval_mod._list_ducklake_main_tables(con, "memory")
        assert fresh_dl == {"regulatory_events", "market_prices"}
        eval_mod._verify_preserved_extension_ports(fresh_dl, fresh_dl)

        con.execute("CREATE TABLE corporate_bond_signals (id INTEGER);")
        pre_dl = eval_mod._list_ducklake_main_tables(con, "memory")
        assert pre_dl == {
            "regulatory_events",
            "market_prices",
            "corporate_bond_signals",
        }
        con.execute("DROP TABLE corporate_bond_signals;")
        post_dl = eval_mod._list_ducklake_main_tables(con, "memory")
        with pytest.raises(ContractViolationError, match="corporate_bond_signals"):
            eval_mod._verify_preserved_extension_ports(pre_dl, post_dl)
    finally:
        con.close()

    # 6. Case-insensitive matching (DuckDB information_schema preserves creation case).
    mixed_pre = {"Regulatory_Events", "Market_Prices", "Corporate_Bond_Signals"}
    assert eval_mod._expected_extension_ports_after_publish(mixed_pre) == frozenset(
        {"regulatory_events", "market_prices", "corporate_bond_signals"}
    )
    eval_mod._verify_preserved_extension_ports(
        mixed_pre,
        {"REGULATORY_EVENTS", "market_prices", "Corporate_Bond_Signals"},
    )
    with pytest.raises(ContractViolationError, match="corporate_bond_signals"):
        eval_mod._verify_preserved_extension_ports(
            mixed_pre,
            {"Regulatory_Events", "Market_Prices"},
        )

    con_mc = duckdb.connect(":memory:")
    try:
        con_mc.execute("CREATE TABLE Regulatory_Events (id INTEGER);")
        con_mc.execute("CREATE TABLE Market_Prices (id INTEGER);")
        con_mc.execute("CREATE TABLE Corporate_Bond_Signals (id INTEGER);")
        mc_pre = eval_mod._list_ducklake_main_tables(con_mc, "memory")
        assert mc_pre == mixed_pre
        eval_mod._verify_preserved_extension_ports(mc_pre, mc_pre)

        con_mc.execute("DROP TABLE Corporate_Bond_Signals;")
        mc_post = eval_mod._list_ducklake_main_tables(con_mc, "memory")
        with pytest.raises(ContractViolationError, match="corporate_bond_signals"):
            eval_mod._verify_preserved_extension_ports(mc_pre, mc_post)
    finally:
        con_mc.close()


def test_extension_ports_wiring_and_peak_memory_hygiene() -> None:
    """T3.6 Hotfix #2: verify atomic B-03 lock wiring, no `_` frame leak & per-branch del/gc hygiene."""
    import ast
    import inspect
    import textwrap

    import scripts.run_ml_eval_685 as eval_mod

    def _find_name_calls(node: ast.AST, func_name: str) -> list[ast.Call]:
        return [
            call
            for call in ast.walk(node)
            if isinstance(call, ast.Call)
            and isinstance(call.func, ast.Name)
            and call.func.id == func_name
        ]

    def _find_attr_calls(node: ast.AST, attr_name: str) -> list[ast.Call]:
        return [
            call
            for call in ast.walk(node)
            if isinstance(call, ast.Call)
            and isinstance(call.func, ast.Attribute)
            and call.func.attr == attr_name
        ]

    def _find_gc_collect_calls(node: ast.AST) -> list[ast.Call]:
        return [
            call
            for call in ast.walk(node)
            if isinstance(call, ast.Call)
            and isinstance(call.func, ast.Attribute)
            and isinstance(call.func.value, ast.Name)
            and call.func.value.id == "gc"
            and call.func.attr == "collect"
        ]

    def _assert_per_path_last_load_before_delete(
        stmts: Sequence[ast.stmt],
    ) -> dict[str, tuple[int, int]]:
        """Assert every deleted name on this path has strictly last_Load < Delete and no double-delete."""
        deleted: dict[str, tuple[int, int]] = {}
        max_load: dict[str, int] = {}
        for top_stmt in stmts:
            for node in ast.walk(top_stmt):
                if isinstance(node, ast.Delete):
                    del_start = node.lineno
                    del_end = (
                        node.end_lineno if node.end_lineno is not None else del_start
                    )
                    for target in node.targets:
                        for sub in ast.walk(target):
                            if isinstance(sub, ast.Name):
                                assert sub.id not in deleted, (
                                    f"Duplicate del for {sub.id!r} on execution path"
                                )
                                deleted[sub.id] = (del_start, del_end)
                elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
                    prev = max_load.get(node.id, -1)
                    if node.lineno > prev:
                        max_load[node.id] = node.lineno
        for name, (del_start, _del_end) in deleted.items():
            assert name in max_load, f"Deleted variable {name!r} was never loaded"
            assert max_load[name] < del_start, (
                f"Variable {name!r} loaded at line {max_load[name]} >= del at line {del_start}"
            )
        return deleted

    def _assert_no_underscore_unpack(tree: ast.AST, callee_name: str) -> None:
        """Verify assignments calling `callee_name` never bind discarded DataFrames to local `_`."""
        matching: list[ast.Assign] = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign) and _find_name_calls(
                node.value, callee_name
            ):
                matching.append(node)
                for target in node.targets:
                    bound_names = {
                        sub.id for sub in ast.walk(target) if isinstance(sub, ast.Name)
                    }
                    assert "_" not in bound_names, (
                        f"{callee_name} unpacked into local `_` at line {node.lineno}"
                    )
        assert len(matching) >= 1, f"Expected assignment calling {callee_name}"

    def _assigned_name_for_call(tree: ast.AST, target_call: ast.Call) -> str | None:
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign) and target_call in list(
                ast.walk(node.value)
            ):
                if len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
                    return node.targets[0].id
        return None

    # --- 1. publish_production_685_snapshot ---
    pub_src = inspect.getsource(eval_mod.publish_production_685_snapshot)
    pub_ast = ast.parse(textwrap.dedent(pub_src))
    pub_func = pub_ast.body[0]
    assert isinstance(pub_func, ast.FunctionDef)

    # F1: compute_shap_explanations_float32_safe must NOT unpack dead frame into local `_`.
    _assert_no_underscore_unpack(pub_ast, "compute_shap_explanations_float32_safe")

    # Must NOT subtract raw EXTENSION_PORT_CATALOG_TABLES - ... inside publish function.
    raw_sub = [
        node
        for node in ast.walk(pub_ast)
        if isinstance(node, ast.BinOp)
        and isinstance(node.op, ast.Sub)
        and isinstance(node.left, ast.Name)
        and node.left.id == "EXTENSION_PORT_CATALOG_TABLES"
    ]
    assert raw_sub == []
    assert "EXTENSION_PORT_CATALOG_TABLES - dl_tables" not in pub_src

    # F2: ONE atomic pipeline_write_lock inside the try/FAILED block wrapping:
    #     port writes + pre_publish_tables -> del px_df; gc.collect() -> publish_snapshot
    #     -> _open_ro_connection + post_publish_tables + _verify_preserved_extension_ports,
    #     ALL BEFORE finish_run(run_id, "SUCCEEDED", ...).
    lock_withs = [
        node
        for node in ast.walk(pub_ast)
        if isinstance(node, ast.With)
        and any(
            isinstance(item.context_expr, ast.Call)
            and isinstance(item.context_expr.func, ast.Name)
            and item.context_expr.func.id == "pipeline_write_lock"
            for item in node.items
        )
    ]
    assert len(lock_withs) == 1
    lock_with = lock_withs[0]

    publish_snap_calls = _find_attr_calls(lock_with, "publish_snapshot")
    assert len(publish_snap_calls) == 1
    pub_snap_line = publish_snap_calls[0].lineno

    list_table_calls = _find_name_calls(lock_with, "_list_ducklake_main_tables")
    pre_list_calls = [c for c in list_table_calls if c.lineno < pub_snap_line]
    post_list_calls = [c for c in list_table_calls if c.lineno > pub_snap_line]
    assert len(pre_list_calls) == 1
    assert len(post_list_calls) == 1
    assert _assigned_name_for_call(lock_with, pre_list_calls[0]) == "pre_publish_tables"
    assert (
        _assigned_name_for_call(lock_with, post_list_calls[0]) == "post_publish_tables"
    )

    # F3: read-only post-publish connection inside lock_with after publish_snapshot.
    ro_conn_calls = [
        c
        for c in _find_attr_calls(lock_with, "_open_ro_connection")
        if c.lineno > pub_snap_line
    ]
    assert len(ro_conn_calls) == 1

    # F4b: exact argument order _verify_preserved_extension_ports(pre_publish_tables, post_publish_tables).
    verify_calls = _find_name_calls(lock_with, "_verify_preserved_extension_ports")
    assert len(verify_calls) == 1
    verify_call = verify_calls[0]
    assert verify_call.lineno > pub_snap_line
    if verify_call.args:
        assert len(verify_call.args) == 2
        assert ast.unparse(verify_call.args[0]) == "pre_publish_tables"
        assert ast.unparse(verify_call.args[1]) == "post_publish_tables"
    else:
        kw_map = {kw.arg: ast.unparse(kw.value) for kw in verify_call.keywords}
        assert kw_map == {
            "pre_publish_tables": "pre_publish_tables",
            "post_publish_tables": "post_publish_tables",
        }

    # F2 + F4d: B-03 verification runs inside try/FAILED block strictly BEFORE finish_run("SUCCEEDED").
    finish_calls = _find_attr_calls(pub_ast, "finish_run")
    succeeded_calls = [
        c
        for c in finish_calls
        if any(
            isinstance(arg, ast.Constant) and arg.value == "SUCCEEDED" for arg in c.args
        )
    ]
    assert len(succeeded_calls) == 1
    assert verify_call.lineno < succeeded_calls[0].lineno
    enclosing_tries = [
        node
        for node in ast.walk(pub_ast)
        if isinstance(node, ast.Try)
        and lock_with in list(ast.walk(ast.Module(body=node.body, type_ignores=[])))
        and any(
            any(isinstance(a, ast.Constant) and a.value == "FAILED" for a in fc.args)
            for handler in node.handlers
            for fc in _find_attr_calls(handler, "finish_run")
        )
    ]
    assert len(enclosing_tries) == 1

    # F4a: Per-path last_Load < Delete for ALL deleted variables in publish_production_685_snapshot
    #      (all 16 pre-latest_facts frames + px_df before publish_snapshot).
    pub_all_deleted = _assert_per_path_last_load_before_delete(pub_func.body)

    audit_calls = _find_name_calls(pub_ast, "run_blocking_publish_audits")
    latest_calls = _find_name_calls(pub_ast, "build_latest_facts_table")
    assert len(audit_calls) == 1 and len(latest_calls) == 1
    audit_line = audit_calls[0].lineno
    latest_line = latest_calls[0].lineno

    required_pub_freed = {
        "periods",
        "ratios_calc",
        "ratios_rich",
        "classical_as_of",
        "eligible_quarters",
        "eligible_with_z",
        "eligible",
        "unsupervised_out",
        "supervised_out",
        "shap_out",
        "supervised_join",
        "classical_flagged",
        "bundle",
    }
    assert required_pub_freed <= set(pub_all_deleted)
    for name in required_pub_freed:
        del_start, _del_end = pub_all_deleted[name]
        assert audit_line < del_start < latest_line
    max_pub_del_end = max(pub_all_deleted[name][1] for name in required_pub_freed)
    pub_gc_lines = [c.lineno for c in _find_gc_collect_calls(pub_ast)]
    assert any(max_pub_del_end < line < latest_line for line in pub_gc_lines)

    # px_df must be deleted + gc.collect() inside lock_with before publish_snapshot.
    assert "px_df" in pub_all_deleted
    px_del_start, px_del_end = pub_all_deleted["px_df"]
    assert lock_with.lineno < px_del_start < pub_snap_line
    lock_gc_lines = [c.lineno for c in _find_gc_collect_calls(lock_with)]
    assert any(px_del_end < line < pub_snap_line for line in lock_gc_lines)

    # --- 2. main() ---
    main_src = inspect.getsource(eval_mod.main)
    main_ast = ast.parse(textwrap.dedent(main_src))
    main_func = main_ast.body[0]
    assert isinstance(main_func, ast.FunctionDef)

    # F1: harmonize_stub_fiscal_year_start_dates must NOT unpack 689 MB frame into local `_`.
    _assert_no_underscore_unpack(main_ast, "harmonize_stub_fiscal_year_start_dates")

    pub_call_nodes = _find_name_calls(main_ast, "publish_production_685_snapshot")
    assert len(pub_call_nodes) == 1
    main_pub_line = pub_call_nodes[0].lineno

    gfi_calls = _find_name_calls(main_ast, "export_global_feature_importance")
    assert len(gfi_calls) == 1
    assert gfi_calls[0].lineno < main_pub_line

    skip_if_indices = [
        idx
        for idx, stmt in enumerate(main_func.body)
        if isinstance(stmt, ast.If) and "skip_publish" in ast.unparse(stmt.test)
    ]
    assert len(skip_if_indices) == 1
    skip_idx = skip_if_indices[0]
    skip_if = main_func.body[skip_idx]
    assert isinstance(skip_if, ast.If)
    is_negated = isinstance(skip_if.test, ast.UnaryOp) and isinstance(
        skip_if.test.op, ast.Not
    )
    publish_branch = skip_if.body if is_negated else skip_if.orelse
    skip_branch = skip_if.orelse if is_negated else skip_if.body
    before_stmts = main_func.body[:skip_idx]
    after_stmts = main_func.body[skip_idx + 1 :]

    required_main_freed = {
        "base_facts",
        "raw_facts",
        "qg1",
        "periods",
        "ratios_calc",
        "scored_as_of",
        "benchmarks_as_of",
        "px_for_merton",
        "scored_with_merton",
        "q_all",
        "q_exact",
        "prod_splits_exp",
        "prod_tr_exp",
        "prod_splits_ex",
        "prod_tr_ex",
    }

    # Full-publish path: every deleted variable has last_Load < Delete; all 15 freed + gc before publish.
    pub_path_deleted = _assert_per_path_last_load_before_delete(
        [*before_stmts, *publish_branch, *after_stmts]
    )
    assert required_main_freed <= set(pub_path_deleted)
    for name in required_main_freed:
        assert pub_path_deleted[name][0] < main_pub_line
    max_pub_path_del_end = max(
        pub_path_deleted[name][1] for name in required_main_freed
    )
    pub_branch_gc_lines = [
        c.lineno
        for stmt in (*before_stmts, *publish_branch)
        for c in _find_gc_collect_calls(stmt)
    ]
    assert any(
        max_pub_path_del_end < line < main_pub_line for line in pub_branch_gc_lines
    )

    # --skip-publish path: every deleted variable has last_Load < Delete; prod_splits_ex freed + gc
    # AFTER persist_train_test_feature_drift_artifacts inside skip_branch.
    skip_path_deleted = _assert_per_path_last_load_before_delete(
        [*before_stmts, *skip_branch, *after_stmts]
    )
    assert required_main_freed <= set(skip_path_deleted)
    skip_drift_calls = [
        c
        for stmt in skip_branch
        for c in _find_name_calls(stmt, "persist_train_test_feature_drift_artifacts")
    ]
    assert len(skip_drift_calls) == 1
    assert skip_path_deleted["prod_splits_ex"][0] > skip_drift_calls[0].lineno
    skip_branch_gc_lines = [
        c.lineno for stmt in skip_branch for c in _find_gc_collect_calls(stmt)
    ]
    assert any(
        line > skip_path_deleted["prod_splits_ex"][1] for line in skip_branch_gc_lines
    )


def test_reconcile_delisted_universe_identifies_missing_forced_delistings() -> None:
    """T5.6 (Shumway 1997 JF / O4): classify delistings and reconcile survivorship omission."""
    from scripts.audit_survivorship_delistings import (
        DELISTING_CATEGORIES,
        classify_delisting_reason,
        reconcile_delisted_universe,
    )

    assert set(DELISTING_CATEGORIES) == {
        "FORCED_DELISTING",
        "BOARD_TRANSFER",
        "MERGER_OR_RESTRUCTURE",
        "VOLUNTARY_OR_STATUS_CHANGE",
        "UNKNOWN",
    }

    # --- 1. Reason classifier unit coverage across all 5 categories ---
    assert (
        classify_delisting_reason(
            "Hủy niêm yết bắt buộc do kết quả sản xuất kinh doanh bị thua lỗ 3 năm liên tiếp"
        )
        == "FORCED_DELISTING"
    )
    assert (
        classify_delisting_reason(
            "Lỗ lũy kế vượt quá vốn điều lệ thực góp và vốn chủ sở hữu âm theo BCTC kiểm toán"
        )
        == "FORCED_DELISTING"
    )
    assert (
        classify_delisting_reason(
            "Tổ chức kiểm toán từ chối cho ý kiến đối với BCTC năm 2023"
        )
        == "FORCED_DELISTING"
    )
    assert (
        classify_delisting_reason(
            "Vi phạm nghiêm trọng nghĩa vụ công bố thông tin theo Điều 120 Nghị định 155/2020/NĐ-CP"
        )
        == "FORCED_DELISTING"
    )
    assert (
        classify_delisting_reason(
            "Hủy tư cách công ty đại chúng và hủy niêm yết bắt buộc do vi phạm nghiêm trọng nghĩa vụ CBTT"
        )
        == "FORCED_DELISTING"
    )
    # Non-forced categories MUST NEVER be classified as FORCED_DELISTING.
    assert (
        classify_delisting_reason(
            "Hủy niêm yết trên HNX để chuyển sàn niêm yết sang HOSE"
        )
        == "BOARD_TRANSFER"
    )
    assert (
        classify_delisting_reason(
            "Hủy đăng ký giao dịch trên UPCoM để niêm yết cổ phiếu tại HOSE"
        )
        == "BOARD_TRANSFER"
    )
    assert (
        classify_delisting_reason(
            "Hủy bỏ niêm yết bắt buộc do hợp nhất doanh nghiệp thành công ty hợp nhất"
        )
        == "MERGER_OR_RESTRUCTURE"
    )
    assert (
        classify_delisting_reason("Hủy niêm yết cổ phiếu do sáp nhập vào GTN/VLC")
        == "MERGER_OR_RESTRUCTURE"
    )
    assert (
        classify_delisting_reason(
            "Hủy niêm yết tự nguyện theo Nghị quyết Đại hội đồng cổ đông"
        )
        == "VOLUNTARY_OR_STATUS_CHANGE"
    )
    assert (
        classify_delisting_reason(
            "Hủy niêm yết bắt buộc do hủy tư cách công ty đại chúng, cơ cấu cổ đông < 100 người"
        )
        == "VOLUNTARY_OR_STATUS_CHANGE"
    )
    # Even if an explicit FORCED_DELISTING hint is passed, explicit non-forced text wins.
    assert (
        classify_delisting_reason(
            "Hủy niêm yết tự nguyện để tái cơ cấu sở hữu",
            event_type_hint="FORCED_DELISTING",
        )
        == "VOLUNTARY_OR_STATUS_CHANGE"
    )
    assert (
        classify_delisting_reason(
            "Chuyển sàn giao dịch từ HNX sang HOSE",
            event_type_hint="FORCED_DELISTING",
        )
        == "BOARD_TRANSFER"
    )
    # Missing / generic notice without reason MUST stay UNKNOWN (never inflated to FORCED).
    assert classify_delisting_reason(None) == "UNKNOWN"
    assert classify_delisting_reason("   ") == "UNKNOWN"
    assert (
        classify_delisting_reason(
            "IDN: Ngày 19/07/2019, ngày hủy ĐKGD cổ phiếu của CTCP In và Dịch vụ Đà Nẵng"
        )
        == "UNKNOWN"
    )
    # Real-data edge cases:
    # 1. "BCTC hợp nhất" (consolidated financial statements) MUST NOT match corporate merger.
    assert (
        classify_delisting_reason(
            "AGF: Công bố BCTC Hợp nhất năm 2019 ; Cổ phiếu AGF bị hủy niêm yết trên HOSE"
        )
        == "FORCED_DELISTING"
    )
    # 2. Demotion down to UPCOM ("chuyển sàn UPCOM") MUST NOT match BOARD_TRANSFER.
    assert (
        classify_delisting_reason(
            "DPC: CBTT Thông báo V/v CP DPC chuyển sàn UPCOM ; Thông báo hủy niêm yết bắt buộc"
        )
        == "FORCED_DELISTING"
    )
    # 3. Standalone pre-delisting risk warning stays UNKNOWN, while paired with an actual
    #    exchange delisting execution notice identifies a two-step forced delisting proceeding.
    assert (
        classify_delisting_reason(
            "HHG: Thông báo về việc cổ phiếu HHG có khả năng bị hủy bỏ niêm yết"
        )
        == "UNKNOWN"
    )
    assert (
        classify_delisting_reason(
            "HHG: Thông báo về việc cổ phiếu HHG có khả năng bị hủy bỏ niêm yết ; "
            "HHG: Ngày 25/04/2023, ngày hủy niêm yết cổ phiếu của CTCP Hoàng Hà"
        )
        == "FORCED_DELISTING"
    )
    # 4. Short-form SSC public-company cancellation ("bị hủy tư cách đại chúng").
    assert (
        classify_delisting_reason(
            "FLC bị huỷ tư cách đại chúng, không thể ở lại sàn chứng khoán"
        )
        == "VOLUNTARY_OR_STATUS_CHANGE"
    )
    # 5. "BCTC Tổng hợp và Hợp nhất Công ty" (PVL real disclosure) MUST NOT trigger MERGER,
    #    and paired HOSE/HNX warning + execution variants ("đối với cổ phiếu", empty date slot)
    #    classify cleanly as FORCED_DELISTING.
    assert (
        classify_delisting_reason(
            "PVL: Ngày 14/04/2023, ngày hủy niêm yết cổ phiếu của CTCP Đầu tư Nhà đất Việt ; "
            "PVL: Cổ phiếu PVL có khả năng bị hủy niêm yết ; "
            "PVL: Giải trình ý kiến của BCTC Tổng hợp và Hợp nhất Công ty đã được kiểm toán năm 2022"
        )
        == "FORCED_DELISTING"
    )
    assert (
        classify_delisting_reason(
            "PXI: Quyết định về việc hủy niêm yết đối với cổ phiếu PXI ; "
            "PXI: PXI có khả năng bị hủy niêm yết bắt buộc"
        )
        == "FORCED_DELISTING"
    )
    assert (
        classify_delisting_reason(
            "SD2: Ngày , ngày hủy niêm yết cổ phiếu của CTCP Sông Đà 2 ; "
            "SD2: Thông báo v/v cổ phiếu SD2 có khả năng bị hủy bỏ niêm yết"
        )
        == "FORCED_DELISTING"
    )

    # --- 2. Full reconciliation with mixed explicit categories + Vietnamese text ---
    historical_delistings = pl.DataFrame(
        {
            "ticker": [
                "  flc  ",  # 2023 HOSE forced (missing) - duplicate with UNKNOWN below
                "FLC",  # 2023 HOSE UNKNOWN duplicate -> FORCED_DELISTING must win
                "ros",  # 2022 HSX->HOSE forced via explicit category (missing)
                "ART",  # 2023 HNX forced (missing, non-corporate securities firm)
                "agm",  # 2025 HOSE forced (covered in catalog & V3)
                "ACM",  # 2022 HNX forced (covered in catalog & V3)
                "BSR",  # 2025 UPCOM board transfer to HOSE (excluded from forced)
                "TC6",  # 2024 HNX merger ("hủy bắt buộc do hợp nhất" -> MERGER!)
                "PME",  # 2021 HOSE voluntary / status change (excluded)
                "PME",  # 2021 HOSE BOARD_TRANSFER duplicate -> VOLUNTARY must win
                "IDN",  # 2019 UPCOM generic notice -> UNKNOWN (excluded)
                "OLD17",  # 2017 HOSE forced -> outside [2018, 2025] window!
                "NEW26",  # 2026 HNX forced -> outside [2018, 2025] window!
            ],
            "exchange": [
                "HOSE",
                "HOSE",
                "hsx",
                "HNX",
                "HOSE",
                "hnx",
                "UPCOM",
                "HNX",
                "HOSE",
                "HOSE",
                "UPCOM",
                "HOSE",
                "HNX",
            ],
            "delisting_date": [
                date(2023, 2, 20),
                date(2023, 2, 21),
                date(2022, 9, 5),
                date(2023, 8, 11),
                date(2025, 5, 9),
                date(2022, 7, 8),
                date(2025, 1, 7),
                date(2024, 6, 25),
                date(2021, 12, 6),
                date(2021, 12, 7),
                date(2019, 7, 19),
                date(2017, 6, 15),
                date(2026, 2, 10),
            ],
            "delisting_category": [
                None,
                "UNKNOWN",
                "FORCED_DELISTING",
                None,
                None,
                "FORCED_DELISTING",
                None,
                None,
                None,
                "BOARD_TRANSFER",
                None,
                "FORCED_DELISTING",
                "FORCED_DELISTING",
            ],
            "reason_text": [
                "Vi phạm nghiêm trọng nghĩa vụ công bố thông tin",
                None,
                None,
                "Hủy niêm yết bắt buộc do vi phạm nghiêm trọng nghĩa vụ CBTT",
                "Hủy niêm yết bắt buộc do lỗ lũy kế vượt vốn điều lệ",
                "Lỗ 3 năm liên tiếp",
                "Hủy ĐKGD trên UPCoM để chuyển sàn niêm yết trên HOSE",
                "Hủy bỏ niêm yết bắt buộc do hợp nhất doanh nghiệp",
                "Hủy tư cách công ty đại chúng do cơ cấu cổ đông < 100 cổ đông",
                None,
                "Ngày 19/07/2019, ngày hủy ĐKGD cổ phiếu của CTCP In Đà Nẵng",
                "Thua lỗ 3 năm liên tiếp",
                "Vốn chủ sở hữu âm",
            ],
            "company_name": [
                "Công ty Cổ phần Tập đoàn FLC",
                "Công ty Cổ phần Tập đoàn FLC",
                "Công ty Cổ phần Xây dựng FLC Faros",
                "Công ty Cổ phần Chứng khoán BOS",
                "Công ty Cổ phần Xuất Nhập Khẩu An Giang",
                "Công ty Cổ phần Tập đoàn Khoáng sản Á Cường",
                "Công ty Cổ phần Lọc Hóa dầu Bình Sơn",
                "Công ty Cổ phần Than Cọc Sáu - Vinacomin",
                "Công ty Cổ phần Pymepharco",
                "Công ty Cổ phần Pymepharco",
                "Công ty Cổ phần In và Dịch vụ Đà Nẵng",
                "Công ty Cổ phần Cũ 2017",
                "Công ty Cổ phần Mới 2026",
            ],
        }
    )

    catalog_issuers = pl.DataFrame(
        {
            "issuer_id": ["ACM", "AGM", "BSR", "FPT"],
            "ticker": [" acm ", "AGM", "BSR", "FPT"],
            "exchange": ["UPCOM", "UPCOM", "HOSE", "HOSE"],
            "accounting_regime": ["CORPORATE"] * 4,
        }
    )

    # V3 ledger includes ACM (2022), AGM (2025), EXTRA_V3 (2024, absent from external),
    # plus a 2026 forced delisting (counted in all-time, excluded from 2018-2025 window)
    # and a CONTROL event (must not be counted as FORCED_DELISTING).
    v3_ledger = pl.DataFrame(
        {
            "issuer_id": ["ACM", "AGM", "EXTRA_V3", "V3_2026", "FPT"],
            "event_date": [
                date(2022, 6, 15),
                date(2025, 4, 10),
                date(2024, 5, 1),
                date(2026, 3, 15),
                date(2024, 2, 1),
            ],
            "event_type": [
                "FORCED_DELISTING",
                "FORCED_DELISTING",
                "FORCED_DELISTING",
                "FORCED_DELISTING",
                "CONTROL",
            ],
        }
    )

    report = reconcile_delisted_universe(
        historical_delistings,
        catalog_issuers,
        start_year=2018,
        end_year=2025,
        v3_ledger=v3_ledger,
    )

    # Strict JSON compatibility (no NaN / Inf).
    serialized = json.dumps(report, allow_nan=False)
    assert isinstance(serialized, str) and len(serialized) > 0

    assert report["window"] == {"start_year": 2018, "end_year": 2025}
    assert report["catalog_issuer_count"] == 4
    # 13 input rows - 2 out-of-window (2017, 2026) - 2 duplicates (FLC 2023, PME 2021) = 9
    assert report["total_delisting_records_in_window"] == 9
    assert report["category_counts"] == {
        "FORCED_DELISTING": 5,
        "BOARD_TRANSFER": 1,
        "MERGER_OR_RESTRUCTURE": 1,
        "VOLUNTARY_OR_STATUS_CHANGE": 1,
        "UNKNOWN": 1,
    }

    forced = report["forced_delisting_summary"]
    assert forced["total_forced_delisted_tickers"] == 5
    assert forced["covered_in_catalog_count"] == 2
    assert forced["covered_in_catalog_tickers"] == ["ACM", "AGM"]
    assert forced["missing_from_catalog_count"] == 3
    assert forced["missing_delisted_tickers"] == ["ART", "FLC", "ROS"]
    assert forced["catalog_coverage_rate"] == pytest.approx(2 / 5)
    assert forced["survivorship_omission_rate"] == pytest.approx(3 / 5)
    # Non-corporate financial institution transparently noted without dropping from missing list.
    assert forced["non_corporate_missing_forced_tickers"] == ["ART"]

    # Ascending by year, exact counts.
    assert list(forced["by_year"].keys()) == ["2022", "2023", "2025"]
    assert forced["by_year"]["2022"] == {
        "total_forced": 2,
        "covered": 1,
        "missing": 1,
        "missing_tickers": ["ROS"],
    }
    assert forced["by_year"]["2023"] == {
        "total_forced": 2,
        "covered": 0,
        "missing": 2,
        "missing_tickers": ["ART", "FLC"],
    }
    assert forced["by_year"]["2025"] == {
        "total_forced": 1,
        "covered": 1,
        "missing": 0,
        "missing_tickers": [],
    }

    # Sorted by exchange (with HSX normalized to HOSE).
    assert list(forced["by_exchange"].keys()) == ["HNX", "HOSE"]
    assert forced["by_exchange"]["HNX"] == {
        "total_forced": 2,
        "covered": 1,
        "missing": 1,
        "missing_tickers": ["ART"],
    }
    assert forced["by_exchange"]["HOSE"] == {
        "total_forced": 3,
        "covered": 1,
        "missing": 2,
        "missing_tickers": ["FLC", "ROS"],
    }

    excluded = report["non_forced_excluded_summary"]
    assert excluded["total_non_forced_records"] == 4
    assert excluded["total_non_forced_unique_tickers"] == 4
    assert excluded["by_category"]["BOARD_TRANSFER"] == {
        "count": 1,
        "record_count": 1,
        "unique_ticker_count": 1,
        "tickers": ["BSR"],
    }
    assert excluded["by_category"]["MERGER_OR_RESTRUCTURE"] == {
        "count": 1,
        "record_count": 1,
        "unique_ticker_count": 1,
        "tickers": ["TC6"],
    }
    assert excluded["by_category"]["VOLUNTARY_OR_STATUS_CHANGE"] == {
        "count": 1,
        "record_count": 1,
        "unique_ticker_count": 1,
        "tickers": ["PME"],
    }
    assert excluded["by_category"]["UNKNOWN"] == {
        "count": 1,
        "record_count": 1,
        "unique_ticker_count": 1,
        "tickers": ["IDN"],
    }

    v3_check = report["v3_ledger_cross_check"]
    assert v3_check is not None
    assert v3_check["v3_forced_delisting_all_time_count"] == 4
    assert v3_check["v3_forced_delisting_in_window_count"] == 3
    assert v3_check["overlap_with_external_forced_count"] == 2
    assert v3_check["overlap_with_external_forced_tickers"] == ["ACM", "AGM"]
    assert v3_check["v3_in_window_absent_from_external_forced_tickers"] == ["EXTRA_V3"]

    limitation = report["model_card_limitation_summary"]
    assert isinstance(limitation, str)
    assert "Shumway (1997" in limitation
    assert "2018" in limitation and "2025" in limitation
    assert "60.0%" in limitation or "0.60" in limitation


def test_reconcile_delisted_universe_fail_closed_and_edge_cases() -> None:
    """T5.6 fail-closed ContractViolationError checks, empty table, and SSRF allowlist."""
    from scripts.audit_survivorship_delistings import (
        reconcile_delisted_universe,
        validate_survivorship_url,
    )

    valid_catalog = pl.DataFrame({"ticker": ["FPT", "VNM"]})
    valid_empty = pl.DataFrame(
        schema={
            "ticker": pl.String,
            "exchange": pl.String,
            "delisting_date": pl.Date,
            "delisting_category": pl.String,
        }
    )

    # Empty historical_delistings returns clean zeros + None rates + allow_nan=False JSON.
    empty_report = reconcile_delisted_universe(valid_empty, valid_catalog)
    json.dumps(empty_report, allow_nan=False)
    assert empty_report["catalog_issuer_count"] == 2
    assert empty_report["total_delisting_records_in_window"] == 0
    assert (
        empty_report["forced_delisting_summary"]["total_forced_delisted_tickers"] == 0
    )
    assert empty_report["forced_delisting_summary"]["missing_delisted_tickers"] == []
    assert empty_report["forced_delisting_summary"]["catalog_coverage_rate"] is None
    assert (
        empty_report["forced_delisting_summary"]["survivorship_omission_rate"] is None
    )
    assert empty_report["v3_ledger_cross_check"] is None

    # Invalid year window.
    with pytest.raises(ContractViolationError, match="start_year"):
        reconcile_delisted_universe(
            valid_empty, valid_catalog, start_year=2025, end_year=2018
        )

    # Missing required columns in historical_delistings.
    with pytest.raises(ContractViolationError, match="missing required columns"):
        reconcile_delisted_universe(
            pl.DataFrame({"ticker": ["FLC"], "delisting_date": [date(2023, 2, 20)]}),
            valid_catalog,
        )

    # Missing both delisting_category and reason_text.
    with pytest.raises(ContractViolationError, match="delisting_category"):
        reconcile_delisted_universe(
            pl.DataFrame(
                {
                    "ticker": ["FLC"],
                    "exchange": ["HOSE"],
                    "delisting_date": [date(2023, 2, 20)],
                }
            ),
            valid_catalog,
        )

    # Missing required ticker column in catalog_issuers.
    with pytest.raises(ContractViolationError, match="catalog_issuers"):
        reconcile_delisted_universe(
            valid_empty,
            pl.DataFrame({"issuer_id": ["FPT"]}),
        )

    # Invalid delisting_category value.
    with pytest.raises(ContractViolationError, match="delisting_category"):
        reconcile_delisted_universe(
            pl.DataFrame(
                {
                    "ticker": ["FLC"],
                    "exchange": ["HOSE"],
                    "delisting_date": [date(2023, 2, 20)],
                    "delisting_category": ["NOT_A_REAL_CATEGORY"],
                }
            ),
            valid_catalog,
        )

    # Null delisting_date MUST fail closed.
    with pytest.raises(ContractViolationError, match="delisting_date"):
        reconcile_delisted_universe(
            pl.DataFrame(
                {
                    "ticker": ["FLC"],
                    "exchange": ["HOSE"],
                    "delisting_date": [None],
                    "delisting_category": ["FORCED_DELISTING"],
                },
                schema={
                    "ticker": pl.String,
                    "exchange": pl.String,
                    "delisting_date": pl.Date,
                    "delisting_category": pl.String,
                },
            ),
            valid_catalog,
        )

    # Unparseable string date MUST fail closed.
    with pytest.raises(ContractViolationError, match="delisting_date"):
        reconcile_delisted_universe(
            pl.DataFrame(
                {
                    "ticker": ["FLC"],
                    "exchange": ["HOSE"],
                    "delisting_date": ["not-a-date"],
                    "delisting_category": ["FORCED_DELISTING"],
                }
            ),
            valid_catalog,
        )

    # Blank ticker MUST fail closed.
    with pytest.raises(ContractViolationError, match="ticker"):
        reconcile_delisted_universe(
            pl.DataFrame(
                {
                    "ticker": ["   "],
                    "exchange": ["HOSE"],
                    "delisting_date": [date(2023, 2, 20)],
                    "delisting_category": ["FORCED_DELISTING"],
                }
            ),
            valid_catalog,
        )

    # Invalid v3_ledger missing required columns MUST fail closed.
    with pytest.raises(ContractViolationError, match="v3_ledger"):
        reconcile_delisted_universe(
            valid_empty,
            valid_catalog,
            v3_ledger=pl.DataFrame({"issuer_id": ["FPT"]}),
        )

    # SSRF allowlist validation.
    assert (
        validate_survivorship_url(
            "https://api-finfo.vndirect.com.vn/v4/stocks?q=status:delisted"
        )
        == "https://api-finfo.vndirect.com.vn/v4/stocks?q=status:delisted"
    )
    assert validate_survivorship_url(
        "https://api.hsx.vn/l/api/v1/1/securities/cancel?pageIndex=1&pageSize=100&year=2024"
    ).startswith("https://api.hsx.vn/")
    with pytest.raises(ContractViolationError, match="HTTPS"):
        validate_survivorship_url("http://api.hsx.vn/l/api/v1/1/securities/cancel")
    with pytest.raises(ContractViolationError, match="allowlist"):
        validate_survivorship_url("https://169.254.169.254/latest/meta-data/")
    with pytest.raises(ContractViolationError, match="credentials"):
        validate_survivorship_url("https://user:pass@api.hsx.vn/test")
    with pytest.raises(ContractViolationError, match="443"):
        validate_survivorship_url("https://api.hsx.vn:8443/test")


def test_reconcile_delisted_universe_r20_classifier_and_security_hardening(
    tmp_path: Path,
) -> None:
    """T5.6 Fix Round 1 (C1-C4, I1-I6, R20): classifier FNs/FPs, R20 parity, ReDoS, security."""
    import time

    from scripts.audit_survivorship_delistings import (
        PoliteReceiptHttpClient,
        _extract_delisting_date_from_headlines,
        _guard_output_path,
        _guard_receipts_dir,
        _load_archived_regulatory_headlines,
        _parse_cafef_headlines_in_window,
        classify_delisting_reason,
        reconcile_delisted_universe,
        validate_survivorship_url,
    )

    # --- [C1] BOARD_TRANSFER demotion hijacking (CTX, DNM) & lateral transfer phrasing ---
    assert (
        classify_delisting_reason(
            'DNM: Thông báo chuyển sàn giao dịch ; Ngành dược "lên đời", '
            "vì sao cổ phiếu DNM sẽ bị hủy niêm yết bắt buộc? ; "
            "DNM: Ngày 24/07/2023, ngày hủy niêm yết cổ phiếu của TỔNG CÔNG TY CỔ PHẦN Y TẾ DANAMECO"
        )
        == "FORCED_DELISTING"
    )
    assert (
        classify_delisting_reason(
            "CTX: Thông báo chuyển sàn giao dịch ; "
            "Gần 79 triệu cổ phiếu CTX sẽ bị huỷ niêm yết từ ngày 12/12 ; "
            "CTX: Ngày 12/12/2023, ngày hủy niêm yết cổ phiếu"
        )
        == "FORCED_DELISTING"
    )
    assert (
        classify_delisting_reason(
            "chuyển sàn từ HOSE xuống UPCoM sau khi bị hủy niêm yết bắt buộc"
        )
        == "FORCED_DELISTING"
    )
    assert (
        classify_delisting_reason(
            "chuyển sàn giao dịch sang UPCoM sau khi bị hủy niêm yết bắt buộc"
        )
        == "FORCED_DELISTING"
    )
    assert (
        classify_delisting_reason(
            "Chuyển niêm yết từ sàn HNX sang sàn HOSE",
            event_type_hint="FORCED_DELISTING",
        )
        == "BOARD_TRANSFER"
    )
    assert (
        classify_delisting_reason(
            "Hủy niêm yết để chuyển sàn",
            event_type_hint="FORCED_DELISTING",
        )
        == "BOARD_TRANSFER"
    )

    # --- [C2] MERGER subsidiary hijacking (HLG, TEC) & consolidated FS / hợp nhất ---
    assert (
        classify_delisting_reason(
            "Vi phạm công bố thông tin, Tập đoàn Hoàng Long (HLG) bị hủy niêm yết cổ phiếu ; "
            "HLG: Quyết định về việc hủy niêm yết cổ phiếu HLG ; "
            "HLG: Quyết định của HĐQT về việc sáp nhập Công ty TNHH MTV Công nghệ &TM về HLG"
        )
        == "FORCED_DELISTING"
    )
    assert (
        classify_delisting_reason(
            "TEC: Ngày 11/07/2022, hủy ĐKGD cổ phiếu ; "
            "TEC: Thông báo về việc hủy tư cách công ty đại chúng ; "
            "TEC: Quyết định về việc sáp nhập đơn vị trực thuộc"
        )
        == "VOLUNTARY_OR_STATUS_CHANGE"
    )
    assert (
        classify_delisting_reason(
            "BCTC kiểm toán năm 2023 hợp nhất Công ty ; "
            "Cổ phiếu XYZ bị hủy niêm yết bắt buộc do lỗ lũy kế vượt vốn điều lệ"
        )
        == "FORCED_DELISTING"
    )
    assert (
        classify_delisting_reason("Hủy niêm yết bắt buộc do thực hiện hợp nhất")
        == "MERGER_OR_RESTRUCTURE"
    )
    assert (
        classify_delisting_reason("Hủy niêm yết bắt buộc do việc hợp nhất")
        == "MERGER_OR_RESTRUCTURE"
    )

    # --- [I2] Warning/negation FPs, voluntary phrasing FNs, 4+-year losses (LGM/RGC) ---
    assert (
        classify_delisting_reason("Cảnh báo nguy cơ cổ phiếu ABC bị hủy niêm yết")
        == "UNKNOWN"
    )
    assert classify_delisting_reason("Cảnh báo bị hủy niêm yết bắt buộc") == "UNKNOWN"
    assert classify_delisting_reason("Cổ phiếu ABC có thể bị hủy niêm yết") == "UNKNOWN"
    assert classify_delisting_reason("Cổ phiếu ABC không bị hủy niêm yết") == "UNKNOWN"
    assert classify_delisting_reason("Thoát án bị hủy niêm yết") == "UNKNOWN"
    assert (
        classify_delisting_reason(
            "Cảnh báo nguy cơ hủy niêm yết do thua lỗ 3 năm liên tiếp"
        )
        == "UNKNOWN"
    )
    assert (
        classify_delisting_reason(
            "Hủy niêm yết cổ phiếu tự nguyện theo Nghị quyết ĐHĐCĐ",
            event_type_hint="FORCED_DELISTING",
        )
        == "VOLUNTARY_OR_STATUS_CHANGE"
    )
    assert (
        classify_delisting_reason(
            "Tự nguyện xin hủy niêm yết trên HOSE",
            event_type_hint="FORCED_DELISTING",
        )
        == "VOLUNTARY_OR_STATUS_CHANGE"
    )
    assert (
        classify_delisting_reason(
            "LGM: Thông báo hủy tư cách công ty đại chúng ; "
            "Thua lỗ 6 năm liên tiếp, âm vốn gần 80 tỷ: Doanh nghiệp phải tạm ngừng sản xuất"
        )
        == "FORCED_DELISTING"
    )
    assert (
        classify_delisting_reason(
            "RGC: Lỗ liên tiếp 10 năm, ngừng hoạt động kinh doanh"
        )
        == "FORCED_DELISTING"
    )
    # Paired HNX explanation demand / "có thể bị rơi vào diện hủy niêm yết" + execution notice (SGO, NHP).
    assert (
        classify_delisting_reason(
            "SGO: Ngày 20/12/2019, ngày hủy niêm yết cổ phiếu của CTCP Dầu thực vật Sài Gòn ; "
            "SGO: Yêu cầu doanh nghiệp giải trình nguyên nhân hủy niêm yết"
        )
        == "FORCED_DELISTING"
    )
    assert (
        classify_delisting_reason(
            "NHP: Ngày 24/06/2021, ngày hủy niêm yết cổ phiếu của CTCP NHP ; "
            "NHP: Yêu cầu báo cáo giải trình tình trạng có thể bị rơi vào diện hủy niêm yết bắt buộc"
        )
        == "FORCED_DELISTING"
    )

    # --- [C3 / Ruling R20] Multi-year double-delisting parity, disjoint excluded,
    #     [I3] VN_<TICKER>, and [I6] boundary / precedence mutation killers ---
    r20_delistings = pl.DataFrame(
        {
            "ticker": [
                "AAA",  # 2021 HOSE forced (canonical earliest forced event)
                "AAA",  # 2024 UPCOM forced (2nd forced year -> MUST NOT double-count in by_year/by_exchange!)
                "FLC",  # 2023 HOSE forced
                "FLC",  # 2025 UPCOM voluntary -> MUST NOT appear in non_forced_excluded_summary!
                "KSA",  # 2018 start_year boundary forced (kills start_year < year mutation!)
                "PREC1",  # 2022 forced vs voluntary same year -> FORCED wins!
                "PREC1",
                "PREC2",  # 2022 merger vs board transfer same year -> MERGER wins!
                "PREC2",
                "DUPUNK",  # 2022 UNKNOWN
                "DUPUNK",  # 2024 UNKNOWN (2 records, 1 unique ticker!)
            ],
            "exchange": [
                "HOSE",
                "UPCOM",
                "HOSE",
                "UPCOM",
                "HOSE",
                "HNX",
                "HNX",
                "HNX",
                "HNX",
                "UPCOM",
                "UPCOM",
            ],
            "delisting_date": [
                date(2021, 5, 10),
                date(2024, 9, 1),
                date(2023, 2, 20),
                date(2025, 12, 31),
                date(2018, 8, 2),
                date(2022, 6, 1),
                date(2022, 6, 2),
                date(2022, 7, 1),
                date(2022, 7, 2),
                date(2022, 3, 1),
                date(2024, 3, 1),
            ],
            "delisting_category": [
                "FORCED_DELISTING",
                "FORCED_DELISTING",
                "FORCED_DELISTING",
                "VOLUNTARY_OR_STATUS_CHANGE",
                "FORCED_DELISTING",
                "VOLUNTARY_OR_STATUS_CHANGE",
                "FORCED_DELISTING",
                "BOARD_TRANSFER",
                "MERGER_OR_RESTRUCTURE",
                "UNKNOWN",
                "UNKNOWN",
            ],
        }
    )
    r20_catalog = pl.DataFrame({"ticker": ["KSA", "KSA", "FPT"]})
    r20_v3 = pl.DataFrame(
        {
            "issuer_id": ["VN_KSA", "VN_AAA"],
            "event_date": [date(2018, 7, 23), date(2021, 5, 1)],
            "event_type": ["FORCED_DELISTING", "FORCED_DELISTING"],
        }
    )

    rep_r20 = reconcile_delisted_universe(
        r20_delistings,
        r20_catalog,
        start_year=2018,
        end_year=2025,
        v3_ledger=r20_v3,
    )
    json.dumps(rep_r20, allow_nan=False)

    assert rep_r20["catalog_issuer_count"] == 2
    assert rep_r20["category_counts"]["FORCED_DELISTING"] == 5  # (ticker, year) records
    assert (
        rep_r20["category_counts"]["MERGER_OR_RESTRUCTURE"] == 1
    )  # PREC2: MERGER > BOARD
    assert rep_r20["category_counts"]["BOARD_TRANSFER"] == 0

    fsum = rep_r20["forced_delisting_summary"]
    assert fsum["total_forced_delisted_tickers"] == 4  # AAA, FLC, KSA, PREC1
    assert fsum["covered_in_catalog_tickers"] == ["KSA"]
    assert fsum["missing_delisted_tickers"] == ["AAA", "FLC", "PREC1"]
    # R20 mathematical parity invariants: sums across by_year AND by_exchange MUST match totals!
    assert sum(v["total_forced"] for v in fsum["by_year"].values()) == 4
    assert sum(v["missing"] for v in fsum["by_year"].values()) == 3
    assert sum(v["covered"] for v in fsum["by_year"].values()) == 1
    assert sum(v["total_forced"] for v in fsum["by_exchange"].values()) == 4
    assert sum(v["missing"] for v in fsum["by_exchange"].values()) == 3
    assert sum(v["covered"] for v in fsum["by_exchange"].values()) == 1
    # AAA canonical forced event is earliest (2021, HOSE), NOT 2024 UPCOM.
    assert "2024" not in fsum["by_year"]
    assert "UPCOM" not in fsum["by_exchange"]
    assert "2018" in fsum["by_year"]  # KSA start_year boundary

    # R20 disjoint non_forced_excluded_summary: FLC excluded completely; DUPUNK record_count=2, unique=1.
    excl = rep_r20["non_forced_excluded_summary"]
    all_excl_tickers = {
        t for cat_info in excl["by_category"].values() for t in cat_info["tickers"]
    }
    assert all_excl_tickers.isdisjoint({"AAA", "FLC", "KSA", "PREC1"})
    assert excl["by_category"]["VOLUNTARY_OR_STATUS_CHANGE"]["tickers"] == []
    assert excl["by_category"]["VOLUNTARY_OR_STATUS_CHANGE"]["record_count"] == 0
    assert excl["by_category"]["UNKNOWN"] == {
        "count": 1,
        "record_count": 2,
        "unique_ticker_count": 1,
        "tickers": ["DUPUNK"],
    }

    # [I3] VN_<TICKER> normalization & 2018 start_year boundary in v3_ledger_cross_check.
    v3c = rep_r20["v3_ledger_cross_check"]
    assert v3c is not None
    assert v3c["v3_forced_delisting_in_window_count"] == 2
    assert v3c["overlap_with_external_forced_tickers"] == ["AAA", "KSA"]

    # [I6] start_year == end_year single-year window works cleanly (kills > -> >= mutation).
    single_year_rep = reconcile_delisted_universe(
        r20_delistings, r20_catalog, start_year=2018, end_year=2018
    )
    assert (
        single_year_rep["forced_delisting_summary"]["total_forced_delisted_tickers"]
        == 1
    )
    assert single_year_rep["forced_delisting_summary"][
        "covered_in_catalog_tickers"
    ] == ["KSA"]

    # [I4 & I6] Strict ISO date validation (reject garbage suffix), bool years, null ticker/exchange.
    with pytest.raises(ContractViolationError, match="delisting_date"):
        reconcile_delisted_universe(
            pl.DataFrame(
                {
                    "ticker": ["FLC"],
                    "exchange": ["HOSE"],
                    "delisting_date": ["2023-02-20GARBAGE"],
                    "delisting_category": ["FORCED_DELISTING"],
                }
            ),
            r20_catalog,
        )
    # Full ISO datetime with Z is accepted cleanly.
    iso_dt_rep = reconcile_delisted_universe(
        pl.DataFrame(
            {
                "ticker": ["FLC"],
                "exchange": ["HOSE"],
                "delisting_date": ["2023-02-20T00:00:00Z"],
                "delisting_category": ["FORCED_DELISTING"],
            }
        ),
        r20_catalog,
    )
    assert iso_dt_rep["forced_delisting_summary"]["missing_delisted_tickers"] == ["FLC"]

    with pytest.raises(ContractViolationError, match="start_year"):
        reconcile_delisted_universe(
            r20_delistings, r20_catalog, start_year=True, end_year=2025
        )
    with pytest.raises(ContractViolationError, match="ticker"):
        reconcile_delisted_universe(
            pl.DataFrame(
                {
                    "ticker": [None],
                    "exchange": ["HOSE"],
                    "delisting_date": [date(2023, 2, 20)],
                    "delisting_category": ["FORCED_DELISTING"],
                },
                schema={
                    "ticker": pl.String,
                    "exchange": pl.String,
                    "delisting_date": pl.Date,
                    "delisting_category": pl.String,
                },
            ),
            r20_catalog,
        )
    with pytest.raises(ContractViolationError, match="exchange"):
        reconcile_delisted_universe(
            pl.DataFrame(
                {
                    "ticker": ["FLC"],
                    "exchange": [None],
                    "delisting_date": [date(2023, 2, 20)],
                    "delisting_category": ["FORCED_DELISTING"],
                },
                schema={
                    "ticker": pl.String,
                    "exchange": pl.String,
                    "delisting_date": pl.Date,
                    "delisting_category": pl.String,
                },
            ),
            r20_catalog,
        )

    # --- [C4] O(N) HTMLParser CafeF parsing (must stay fast on 4,000 unclosed tags!) ---
    adversarial_html = (
        ("<li><span class='timeTitle'>10/06/2024</span><a href='/x'>" * 4000)
        + "<li><span class='timeTitle'>10/06/2024 10:00</span>"
        "<a href='/ok'>CAV: Thông báo hủy tư cách công ty đại chúng</a></li>"
    ).encode("utf-8")
    t0 = time.monotonic()
    parsed_hits = _parse_cafef_headlines_in_window(
        adversarial_html,
        window_start=date(2024, 1, 1),
        window_end=date(2024, 12, 31),
        ticker="CAV",
    )
    elapsed = time.monotonic() - t0
    assert elapsed < 0.5, (
        f"CafeF HTML parser took {elapsed:.3f}s (possible quadratic ReDoS)"
    )
    assert "CAV: Thông báo hủy tư cách công ty đại chúng" in parsed_hits

    # --- [I1] HNX delisting date extraction prevents cross-year shift (VAT 2021 vs 2022) ---
    vat_date = _extract_delisting_date_from_headlines(
        [
            "VAT: Ngày 24/12/2021, ngày hủy niêm yết cổ phiếu của CTCP VT Vạn Xuân",
            "VAT: Quyết định chấp thuận đăng ký giao dịch trên UPCoM ngày 07/01/2022",
        ],
        fallback_date=date(2022, 1, 7),
    )
    assert vat_date == date(2021, 12, 24)

    # --- [I5] Security: write guards, .. traversal, glob injection, URL hardening, non-200 cache ---
    for forbidden_dir in (
        Path("data/universe_600_800/raw_regulatory"),
        Path("data/universe_600_800/curated"),
        Path("data/universe_600_800/metadata"),
        Path("data/raw"),
    ):
        with pytest.raises(ContractViolationError):
            _guard_receipts_dir(forbidden_dir)

    with pytest.raises(ContractViolationError):
        _guard_output_path(Path("data/universe_600_800/metadata/report.json"))
    # Explicitly opted-in metadata/ output is allowed, while curated/raw ALWAYS stay blocked.
    _guard_output_path(
        Path("data/universe_600_800/metadata/report.json"), allow_data_metadata=True
    )
    with pytest.raises(ContractViolationError):
        _guard_output_path(
            Path("data/universe_600_800/curated/report.json"), allow_data_metadata=True
        )

    # Malformed ports / IPv6 / control chars MUST raise ContractViolationError (not ValueError).
    for bad_url in (
        "https://api.hsx.vn:abc/test",
        "https://api.hsx.vn:99999/test",
        "https://[::1/test",
        "https://api.hsx.vn/test\x00evil",
    ):
        with pytest.raises(ContractViolationError):
            validate_survivorship_url(bad_url)

    # .. path traversal inside raw_receipts_dir MUST be blocked.
    client = PoliteReceiptHttpClient(
        tmp_path / "receipts", reuse_existing_receipts=True
    )
    with pytest.raises(ContractViolationError, match="traversal|escapes|\\.{2}"):
        client.fetch_and_record(
            "https://api.hsx.vn/l/api/v1/1/securities/cancel?pageIndex=1&pageSize=1&year=2024",
            "vietcap_news/../hsx/cancel_2024_p1.json",
        )

    # Glob injection on archived regulatory ticker lookup MUST fail closed.
    with pytest.raises(ContractViolationError, match="ticker"):
        _load_archived_regulatory_headlines(
            tmp_path, "*", window_start=date(2020, 1, 1), window_end=date(2025, 12, 31)
        )

    # Archived Vietcap JSONs MUST filter cross-ticker headlines via _is_other_ticker_headline.
    vc_arch = tmp_path / "raw_reg" / "vietcap_iq"
    vc_arch.mkdir(parents=True)
    (vc_arch / "BCO_news_p0.json").write_text(
        json.dumps(
            {
                "data": {
                    "content": [
                        {
                            "publicDate": "2024-12-27T10:00:00",
                            "newsTitle": "TKG và KTT bị hủy niêm yết bắt buộc từ ngày 27/12",
                        },
                        {
                            "publicDate": "2024-12-28T10:00:00",
                            "newsTitle": "TC6: Thông báo hủy niêm yết bắt buộc",
                        },
                        {
                            "publicDate": "2024-12-30T10:00:00",
                            "newsTitle": "BCO: Ngày 31/12/2024, ngày hủy ĐKGD cổ phiếu",
                        },
                    ]
                }
            }
        ),
        encoding="utf-8",
    )
    arch_hits = _load_archived_regulatory_headlines(
        tmp_path / "raw_reg",
        "BCO",
        window_start=date(2024, 1, 1),
        window_end=date(2025, 1, 31),
    )
    assert arch_hits == ["BCO: Ngày 31/12/2024, ngày hủy ĐKGD cổ phiếu"]

    # Non-200 cached file recorded in receipts_manifest.json MUST NOT be replayed as HTTP 200.
    cache_dir = tmp_path / "err_cache"
    (cache_dir / "cafef_events").mkdir(parents=True)
    (cache_dir / "cafef_events" / "BAD__HNX_2023-01-01.html").write_bytes(
        b"<html>500 Internal Server Error</html>"
    )
    (cache_dir / "receipts_manifest.json").write_text(
        json.dumps(
            {
                "receipt_count": 1,
                "fetch_error_count": 0,
                "generated_at_utc": "2026-12-05T00:00:00Z",
                "receipts": [
                    {
                        "receipt_file": "cafef_events/BAD__HNX_2023-01-01.html",
                        "source_url": "https://cafef.vn/du-lieu/Ajax/Events_RelatedNews_New.aspx?symbol=BAD",
                        "fetched_at_utc": "2026-12-05T00:00:00Z",
                        "http_status": 500,
                        "payload_sha256": "0" * 64,
                        "byte_length": 38,
                    }
                ],
                "fetch_errors": [],
            }
        ),
        encoding="utf-8",
    )
    err_client = PoliteReceiptHttpClient(cache_dir, reuse_existing_receipts=True)
    assert not err_client._is_reusable_cached_receipt(
        "cafef_events/BAD__HNX_2023-01-01.html",
        cache_dir / "cafef_events" / "BAD__HNX_2023-01-01.html",
    )
