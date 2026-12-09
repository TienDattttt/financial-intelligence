"""Unit tests for Group A remediation Task 6: A8, A10, and A11."""

from __future__ import annotations

from contextlib import nullcontext
from datetime import UTC, date, datetime
import json
import os
from pathlib import Path
import time
from typing import Any
from uuid import uuid4

import dagster as dg
import polars as pl
import pytest

from finintel.exceptions import TransientSourceError
from finintel.ingestion.market_prices_collector import TickerPriceCollectionOutcome
from finintel.ops.qa_service import IssuerLifecycleEventRecord
from finintel.orchestration.assets import (
    lakehouse_maintenance_schedule,
    market_prices_eod_asset,
)
from finintel.orchestration.orphan_pipelines import issuer_lifecycle_sync_sensor
from finintel.orchestration.partitions import (
    CORPORATE_TICKERS_PARTITION_NAME,
    load_corporate_tickers,
)
from finintel.orchestration.resources import (
    DisclosureFetcherResource,
    FinIntelPathsResource,
    StateStoreResource,
    StorageResource,
)
from finintel.ports.market_prices import MARKET_PRICES_SCHEMA
from finintel.storage.schemas import ISSUERS_SCHEMA


def test_lakehouse_maintenance_schedule_defaults_to_running() -> None:
    assert (
        lakehouse_maintenance_schedule.default_status
        == dg.DefaultScheduleStatus.RUNNING
    )


def test_load_corporate_tickers_excludes_delisted_and_lifecycle_sensor_syncs_partitions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    issuers_path = tmp_path / "data" / "curated" / "issuers.parquet"
    issuers_path.parent.mkdir(parents=True)
    pl.DataFrame(
        {
            "issuer_id": ["FPT", "OLD1", "OLD2"],
            "ticker": ["FPT", "OLD1", "OLD2"],
            "exchange": ["HOSE", "DELISTED", "UPCOM"],
            "company_name_vn": ["FPT", "Old 1", "Old 2"],
            "accounting_regime": ["CORPORATE", "CORPORATE", "CORPORATE"],
            "icb_code_level2": ["9500", "2000", "2000"],
            "icb_name_level2": ["Tech", "Ind", "Ind"],
            "icb_code_level3": ["9530", "2350", "2350"],
            "icb_name_level3": ["Soft", "Const", "Const"],
            "industry_snapshot_date": [date(2025, 1, 1)] * 3,
            "delisted_date": [None, date(2025, 6, 1), date(2025, 8, 1)],
        },
        schema=ISSUERS_SCHEMA,
    ).write_parquet(issuers_path)

    assert load_corporate_tickers(issuers_path) == ("FPT",)
    assert load_corporate_tickers(issuers_path, include_delisted=True) == (
        "FPT",
        "OLD1",
        "OLD2",
    )

    events = [
        IssuerLifecycleEventRecord(
            event_id=uuid4(),
            issuer_id="VN_NEWIPO",
            ticker="NEWIPO",
            exchange="HOSE",
            event_type="IPO_LISTING",
            effective_date=date(2026, 5, 1),
            fy_end_month=12,
            previous_exchange=None,
            source_url="https://www.hsx.vn/ipo/newipo",
            notes=json.dumps(
                {
                    "company_name_vn": "CTCP Công nghệ Mới",
                    "icb_code_level2": "9500",
                    "icb_name_level2": "Công nghệ",
                    "icb_code_level3": "9530",
                    "icb_name_level3": "Phần mềm",
                }
            ),
            status="QUEUED_FOR_SYNC",
            recorded_by_user_id=None,
            created_at=datetime(2026, 5, 1, tzinfo=UTC),
        ),
        IssuerLifecycleEventRecord(
            event_id=uuid4(),
            issuer_id="FPT",
            ticker="FPT",
            exchange="DELISTED",
            event_type="DELISTING",
            effective_date=date(2026, 5, 2),
            fy_end_month=12,
            previous_exchange="HOSE",
            source_url="https://www.hsx.vn/delist/fpt",
            notes="Delisted",
            status="QUEUED_FOR_SYNC",
            recorded_by_user_id=None,
            created_at=datetime(2026, 5, 2, tzinfo=UTC),
        ),
    ]

    class _StubLifecycleStore:
        def list_queued_lifecycle_events(self, *, limit: int = 100) -> Any:
            _ = limit
            return list(events)

        def update_lifecycle_event_status(self, **kwargs: Any) -> Any:
            _ = kwargs
            return None

    monkeypatch.setenv("FININTEL_APP_PG_DSN", "postgresql://u:p@127.0.0.1:5432/app")
    monkeypatch.setattr(
        "finintel.ops._pg_store.PostgresOpsQaStore", lambda _dsn: _StubLifecycleStore()
    )
    monkeypatch.setattr(
        StateStoreResource,
        "pipeline_write_lock",
        lambda self, timeout=30.0: nullcontext(),
    )

    state_res = StateStoreResource(data_root=str(tmp_path / "data"))
    paths_res = FinIntelPathsResource(
        project_root=str(tmp_path), data_root=str(tmp_path / "data")
    )
    storage_res = StorageResource(backend="parquet")

    with dg.DagsterInstance.ephemeral() as instance:
        instance.add_dynamic_partitions(
            CORPORATE_TICKERS_PARTITION_NAME, ["FPT", "OLD1"]
        )
        ctx = dg.build_sensor_context(instance=instance)
        req = issuer_lifecycle_sync_sensor(
            ctx, paths=paths_res, state=state_res, storage=storage_res
        )
        assert isinstance(req, dg.RunRequest)
        active_parts = set(
            instance.get_dynamic_partitions(CORPORATE_TICKERS_PARTITION_NAME)
        )
        assert active_parts == {"NEWIPO"}

    updated = pl.read_parquet(issuers_path)
    ipo_row = updated.filter(pl.col("ticker") == "NEWIPO").row(0, named=True)
    assert ipo_row["company_name_vn"] == "CTCP Công nghệ Mới"
    assert ipo_row["icb_code_level2"] == "9500"


def test_market_prices_eod_asset_raises_on_outage_and_preserves_mtime_when_unchanged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data_root = tmp_path / "data"
    (data_root / "curated").mkdir(parents=True)
    pl.DataFrame(
        {
            "issuer_id": ["FPT", "HPG"],
            "ticker": ["FPT", "HPG"],
            "exchange": ["HOSE", "HOSE"],
            "accounting_regime": ["CORPORATE", "CORPORATE"],
        }
    ).write_parquet(data_root / "curated" / "issuers.parquet")

    mp_path = data_root / "market_prices" / "market_prices.parquet"
    mp_path.parent.mkdir(parents=True)
    pl.DataFrame(
        {
            "issuer_id": ["FPT"],
            "ticker": ["FPT"],
            "trade_date": [date(2026, 4, 1)],
            "close_raw": [120000.0],
            "close_adj": [120000.0],
            "volume": [1000000.0],
            "shares_outstanding_market": [1250000000.0],
            "source_provider": ["vndirect_finfo"],
        },
        schema=MARKET_PRICES_SCHEMA,
    ).write_parquet(mp_path)
    old_ts = time.time() - 7200
    os.utime(mp_path, (old_ts, old_ts))
    before_mtime = mp_path.stat().st_mtime_ns

    def _failing_collect(
        **kwargs: Any,
    ) -> tuple[list[Any], TickerPriceCollectionOutcome]:
        return [], TickerPriceCollectionOutcome(
            ticker=kwargs["ticker"],
            issuer_id=kwargs["issuer_id"],
            current_exchange=kwargs["current_exchange"],
            primary_provider="vndirect_finfo",
            vndirect_price_pages=0,
            vndirect_marketcap_pages=0,
            cafef_pages=0,
            raw_bars_parsed=0,
            valid_bars_kept=0,
            dropped_non_positive_bars=0,
            marketcap_points=0,
            min_trade_date=None,
            max_trade_date=None,
            errors=("HTTP 503",),
        )

    monkeypatch.setattr(
        "finintel.ingestion.market_prices_collector.collect_ticker_market_prices",
        _failing_collect,
    )
    paths = FinIntelPathsResource(project_root=str(tmp_path), data_root=str(data_root))
    state = StateStoreResource(data_root=str(data_root))
    monkeypatch.setattr(StateStoreResource, "initialize", lambda self: None)
    monkeypatch.setattr(
        StateStoreResource,
        "pipeline_write_lock",
        lambda self, timeout=30.0: nullcontext(),
    )
    storage = StorageResource(backend="parquet")
    fetcher = DisclosureFetcherResource(fetch_online=True)

    # 1. >= 80% ticker failure raises TransientSourceError and never touches mp_path
    with dg.DagsterInstance.ephemeral() as instance:
        with pytest.raises(TransientSourceError):
            dg.materialize(
                [market_prices_eod_asset],
                instance=instance,
                resources={
                    "paths": paths,
                    "state": state,
                    "storage": storage,
                    "disclosure_fetcher": fetcher,
                },
            )
    assert mp_path.stat().st_mtime_ns == before_mtime

    # 2. Healthy holiday/weekend check (0 errors, 0 new rows) returns UNCHANGED & preserves mtime
    def _healthy_noop_collect(
        **kwargs: Any,
    ) -> tuple[list[Any], TickerPriceCollectionOutcome]:
        return [], TickerPriceCollectionOutcome(
            ticker=kwargs["ticker"],
            issuer_id=kwargs["issuer_id"],
            current_exchange=kwargs["current_exchange"],
            primary_provider="vndirect_finfo",
            vndirect_price_pages=1,
            vndirect_marketcap_pages=1,
            cafef_pages=0,
            raw_bars_parsed=0,
            valid_bars_kept=0,
            dropped_non_positive_bars=0,
            marketcap_points=0,
            min_trade_date=None,
            max_trade_date=None,
            errors=(),
        )

    monkeypatch.setattr(
        "finintel.ingestion.market_prices_collector.collect_ticker_market_prices",
        _healthy_noop_collect,
    )
    with dg.DagsterInstance.ephemeral() as instance:
        res_noop = dg.materialize(
            [market_prices_eod_asset],
            instance=instance,
            resources={
                "paths": paths,
                "state": state,
                "storage": storage,
                "disclosure_fetcher": fetcher,
            },
        )
        assert res_noop.success
        mats = res_noop.asset_materializations_for_node("market_prices_eod_asset")
        assert mats[0].metadata["status"].value == "UNCHANGED"
        assert mats[0].metadata["changed_rows"].value == 0
    assert mp_path.stat().st_mtime_ns == before_mtime
