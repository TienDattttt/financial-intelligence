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

    assert summary["mean_psi"] == pytest.approx(float(np.mean(expected_psis)), abs=1e-12)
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
    assert all(
        v is None for v in dec["features"]["all_null_feat"]["deciles"].values()
    )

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
        compute_train_test_feature_drift_summary(non_empty_df, non_empty_df, features=())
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
        for call in _find_calls(branch_stmt, "persist_train_test_feature_drift_artifacts")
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
    count_tr = pl.DataFrame(
        {"overdue": [0.0] * 905 + [1.0] * 60 + [2.0] * 35}
    )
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
    assert (
        compute_train_test_feature_drift_summary(
            const_tr, const_te_same, features=("c",)
        )["features"]["c"]["psi"]
        == pytest.approx(0.0)
    )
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
    assert eval_mod._assert_safe_publish_root(tmp_path / "safe_run") == (
        tmp_path / "safe_run"
    ).resolve()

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
