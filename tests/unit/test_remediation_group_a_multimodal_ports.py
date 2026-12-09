"""Unit tests for Group A remediation Task 3: A1 and A4."""

from __future__ import annotations

from contextlib import nullcontext
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import time

import dagster as dg
import polars as pl
import pytest

from finintel.analytics.disclosure_signals import LEADING_DISCLOSURE_EVENTS_SCHEMA
from finintel.orchestration.assets import (
    PublishMartsConfig,
    _resolve_ml_config,
    downstream_publish_sensor,
    market_prices_eod_asset,
    quarterly_ml_retrain_schedule,
    regulatory_events_ledger_asset,
)
from finintel.orchestration.definitions import defs
from finintel.orchestration.orphan_pipelines import (
    corporate_bond_signals_asset,
    vietcap_supplement_asset,
)
from finintel.orchestration.resources import (
    DisclosureFetcherResource,
    FinIntelPathsResource,
    StateStoreResource,
    StorageResource,
)
from finintel.pipeline.analytics import AnalyticsHandler
from finintel.pipeline.state_store import StateStore


def test_quarterly_retrain_schedule_wires_v2_parsimonious_multimodal_from_settings() -> (
    None
):
    paths = FinIntelPathsResource()
    with dg.DagsterInstance.ephemeral() as instance:
        ctx = dg.build_schedule_context(
            instance=instance,
            scheduled_execution_time=datetime(
                2026, 7, 1, 2, 0, tzinfo=timezone(timedelta(hours=7))
            ),
            resources={"paths": paths},
            repository_def=defs.get_repository_def(),
        )
        tick = quarterly_ml_retrain_schedule.evaluate_tick(ctx)
        assert tick.run_requests is not None and len(tick.run_requests) == 1
        req = tick.run_requests[0]
        cfg = req.run_config["ops"]["published_financial_marts"]["config"]
        assert cfg["ml_feature_set"] == "v2_parsimonious_multimodal"
        assert cfg["ml_prior_shift_calibration"] == "prior_adjusted_recent8q"

    # Direct PublishMartsConfig() keeps synthetic-safe defaults
    direct = PublishMartsConfig()
    assert direct.ml_feature_set == "sector_adjusted"
    assert direct.ml_prior_shift_calibration == "none"


def test_regulatory_events_ledger_asset_generates_leading_disclosure_events_and_prefers_fresher_mtime(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FININTEL_APP_PG_DSN", "postgresql://u:p@127.0.0.1:5432/app")
    data_root = tmp_path / "data"
    (data_root / "curated").mkdir(parents=True)
    pl.DataFrame(
        {
            "issuer_id": ["FPT"],
            "ticker": ["FPT"],
            "exchange": ["HOSE"],
            "accounting_regime": ["CORPORATE"],
        }
    ).write_parquet(data_root / "curated" / "issuers.parquet")
    raw_vci = data_root / "regulatory_ledger" / "raw" / "vietcap_iq"
    raw_vci.mkdir(parents=True)
    (raw_vci / "FPT_news_p1.json").write_text(
        json.dumps(
            {
                "data": {
                    "totalPages": 1,
                    "content": [
                        {
                            "newsTitle": "FPT: Xin gia hạn nộp BCTC năm 2025",
                            "publicDate": "2026-03-15",
                        },
                        {
                            "newsTitle": "HOSE đưa cổ phiếu FPT vào diện kiểm soát từ 20/03/2026",
                            "publicDate": "2026-03-18",
                        },
                    ],
                }
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    monkeypatch.setattr(
        StateStoreResource,
        "pipeline_write_lock",
        lambda self, timeout=30.0: nullcontext(),
    )

    paths = FinIntelPathsResource(project_root=str(tmp_path), data_root=str(data_root))
    state = StateStoreResource(data_root=str(data_root))
    storage = StorageResource(backend="parquet")
    fetcher = DisclosureFetcherResource(fetch_online=False)

    # Plant an older static _685 file with 0 rows to verify mtime priority
    lde_685 = data_root / "regulatory_ledger" / "leading_disclosure_events_685.parquet"
    pl.DataFrame(schema=LEADING_DISCLOSURE_EVENTS_SCHEMA).write_parquet(lde_685)
    old_ts = time.time() - 3600
    os.utime(lde_685, (old_ts, old_ts))

    with dg.DagsterInstance.ephemeral() as instance:
        res = dg.materialize(
            [regulatory_events_ledger_asset],
            instance=instance,
            resources={
                "paths": paths,
                "state": state,
                "storage": storage,
                "disclosure_fetcher": fetcher,
            },
        )
        assert res.success

    lde_live = data_root / "regulatory_ledger" / "leading_disclosure_events.parquet"
    assert lde_live.is_file()
    live_df = pl.read_parquet(lde_live)
    assert live_df.schema == LEADING_DISCLOSURE_EVENTS_SCHEMA
    assert live_df.height >= 1

    resolved_ml = _resolve_ml_config(
        PublishMartsConfig(ml_mode="incremental_score"), paths=paths
    )
    assert resolved_ml.leading_disclosure_events is not None
    assert resolved_ml.leading_disclosure_events.height == live_df.height
    assert resolved_ml.regulatory_events is not None
    assert resolved_ml.regulatory_events.height >= 1

    cli_handler = AnalyticsHandler(
        state=StateStore(data_root=data_root),
        config_dir=tmp_path,
        settings={"ml": {"enabled": False, "mode": "incremental_score"}},
    )
    cli_ml = cli_handler._build_ml_config()
    assert cli_ml.regulatory_events is not None
    assert cli_ml.regulatory_events.height >= 1
    assert cli_ml.leading_disclosure_events is not None
    assert cli_ml.leading_disclosure_events.height == live_df.height


def test_downstream_publish_sensor_triggers_on_extension_port_materialization() -> None:
    cases: tuple[tuple[dg.AssetsDefinition, dict[str, str | int]], ...] = (
        (
            market_prices_eod_asset,
            {"status": "SYNCED", "rows": 120, "changed_rows": 5},
        ),
        (
            regulatory_events_ledger_asset,
            {"status": "SYNCED", "rows": 14},
        ),
        (
            vietcap_supplement_asset,
            {"status": "REBUILT", "rows": 42},
        ),
        (
            corporate_bond_signals_asset,
            {"status": "SYNCED", "rows": 9},
        ),
    )
    for port_asset, meta in cases:
        with dg.DagsterInstance.ephemeral() as instance:
            instance.report_runless_asset_event(
                dg.AssetMaterialization(asset_key=port_asset.key, metadata=meta)
            )
            ctx = dg.build_sensor_context(
                instance=instance, repository_def=defs.get_repository_def()
            )
            res = downstream_publish_sensor.evaluate_tick(ctx)
            assert res.run_requests is not None and len(res.run_requests) == 1
            cfg = res.run_requests[0].run_config["ops"]["published_financial_marts"][
                "config"
            ]
            assert cfg["ml_mode"] == "incremental_score"

    # Zero-change SYNCED or SKIPPED_OFFLINE does not trigger redundant publish
    with dg.DagsterInstance.ephemeral() as instance:
        instance.report_runless_asset_event(
            dg.AssetMaterialization(
                asset_key=market_prices_eod_asset.key,
                metadata={"status": "SYNCED", "rows": 120, "changed_rows": 0},
            )
        )
        instance.report_runless_asset_event(
            dg.AssetMaterialization(
                asset_key=regulatory_events_ledger_asset.key,
                metadata={"status": "SKIPPED_OFFLINE", "rows": 10},
            )
        )
        ctx = dg.build_sensor_context(
            instance=instance, repository_def=defs.get_repository_def()
        )
        res_skip = downstream_publish_sensor.evaluate_tick(ctx)
        assert not res_skip.run_requests
