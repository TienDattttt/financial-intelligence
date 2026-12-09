"""Unit tests for Group A Task 1: R2/S3 DuckLake attach unification & Dagster alert delivery parity (A5, B5)."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import dagster as dg
import duckdb
import polars as pl
import pytest

from finintel.orchestration.alert_delivery import (
    AlertPublication,
    _snapshot_inputs,
    dispatch_snapshot_alerts,
)
from finintel.storage.ducklake_store import (
    SNAPSHOT_AUDIT_TABLE,
    PostgresActiveSnapshotPointer,
)
from finintel.storage.object_store import (
    ObjectStoreConfig,
    attach_ducklake_with_object_store,
)
from finintel.storage.repository import ParquetRepository, clear_repository_caches


def test_attach_ducklake_with_object_store_routes_remote_vs_local(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[tuple[str, dict[str, Any]]] = []
    monkeypatch.setattr(
        ObjectStoreConfig,
        "attach_remote_ducklake",
        lambda self, con, **kw: calls.append(("remote", {"bucket": self.bucket, **kw})),
    )
    monkeypatch.setattr(
        "finintel.storage.ducklake_store.ensure_ducklake_attached",
        lambda con, **kw: calls.append(("local", kw)),
    )
    with duckdb.connect(":memory:") as con:
        monkeypatch.setenv("FININTEL_OBJECT_STORE_BACKEND", "r2")
        monkeypatch.setenv("FININTEL_OBJECT_STORE_BUCKET", "finintel-prod")
        monkeypatch.setenv(
            "FININTEL_R2_ENDPOINT_URL", "https://acc123.r2.cloudflarestorage.com"
        )
        attach_ducklake_with_object_store(
            con, data_path=tmp_path / "lake", catalog_alias="finintel_lake"
        )

        monkeypatch.setenv("FININTEL_OBJECT_STORE_BACKEND", "local")
        attach_ducklake_with_object_store(
            con, data_path=tmp_path / "lake", catalog_alias="finintel_lake"
        )

    assert calls[0][0] == "remote"
    assert calls[0][1]["bucket"] == "finintel-prod"
    assert calls[0][1]["read_only"] is True
    assert calls[1][0] == "local"


def test_parquet_repository_self_opened_connections_use_remote_object_store(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clear_repository_caches()
    monkeypatch.setenv("FININTEL_DUCKLAKE_PG_DSN", "postgresql://u:p@127.0.0.1:5432/dl")
    monkeypatch.setenv("FININTEL_OBJECT_STORE_BACKEND", "s3")
    monkeypatch.setenv("FININTEL_OBJECT_STORE_BUCKET", "finintel-s3-lake")
    monkeypatch.setenv("FININTEL_S3_REGION", "ap-southeast-1")

    remote_attaches: list[str] = []

    def _fake_remote_attach(
        self: ObjectStoreConfig, con: duckdb.DuckDBPyConnection, **kwargs: Any
    ) -> None:
        remote_attaches.append(str(kwargs["catalog_alias"]))
        alias = str(kwargs["catalog_alias"])
        con.execute(f"ATTACH ':memory:' AS \"{alias}\"")
        con.execute(
            f'CREATE TABLE "{alias}"."{SNAPSHOT_AUDIT_TABLE}" '
            "(snapshot_id VARCHAR, ducklake_version BIGINT, published_at VARCHAR, metadata_json VARCHAR)"
        )
        con.execute(
            f'INSERT INTO "{alias}"."{SNAPSHOT_AUDIT_TABLE}" VALUES '
            "('snap_r2_01', 1, '2026-04-01T00:00:00Z', '{}')"
        )

    monkeypatch.setattr(
        "finintel.storage.repository._read_postgres_active_snapshot_pointer_cached",
        lambda *_a, **_k: PostgresActiveSnapshotPointer(
            snapshot_id="snap_r2_01",
            ducklake_version=1,
            run_id="run_r2_01",
            published_at="2026-04-01T00:00:00Z",
        ),
    )
    monkeypatch.setattr(
        ObjectStoreConfig, "attach_remote_ducklake", _fake_remote_attach
    )

    repo = ParquetRepository(data_root=tmp_path, backend="ducklake")
    binding = repo._discover_ducklake_binding()
    assert binding is not None
    assert binding.snapshot_id == "snap_r2_01"
    assert remote_attaches == ["finintel_lake"]


def test_alert_delivery_uses_remote_attach_6_tables_b2b_and_agent_enqueue(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data_root = tmp_path / "data"
    for snap in ("snap_prev", "snap_curr"):
        sdir = data_root / "published" / "snapshots" / snap
        sdir.mkdir(parents=True)
        pl.DataFrame({"issuer_id": ["FPT"], "ticker": ["FPT"]}).write_parquet(
            sdir / "issuers.parquet"
        )
        pl.DataFrame({"filing_id": ["f1"], "issuer_id": ["FPT"]}).write_parquet(
            sdir / "filings_manifest.parquet"
        )
        pl.DataFrame({"issuer_id": ["FPT"], "risk_tier": ["R2"]}).write_parquet(
            sdir / "ml_scores_and_explanations.parquet"
        )
        pl.DataFrame({"issuer_id": ["FPT"], "flag_code": ["RF_01"]}).write_parquet(
            sdir / "accounting_red_flags.parquet"
        )
        pl.DataFrame(
            {
                "issuer_id": ["FPT", "FPT", "FPT"],
                "statement_scope": ["CONSOLIDATED", "CONSOLIDATED", "CONSOLIDATED"],
                "period_type": ["QUARTER", "QUARTER", "QUARTER"],
                "period_end_date": [date(2025, 12, 31)] * 3,
                "effective_available_at": [date(2026, 1, 25)] * 3,
                "metric_id": [
                    "BS_TOTAL_ASSETS",
                    "BS_TOTAL_LIABILITIES",
                    "BS_ORDINARY_SHARES_CAPITAL",
                ],
                "value": [
                    50_000_000_000_000.0,
                    20_000_000_000_000.0,
                    10_000_000_000_000.0,
                ],
            }
        ).write_parquet(sdir / "latest_facts.parquet")
    reg_dir = data_root / "regulatory_ledger"
    reg_dir.mkdir(parents=True)
    pl.DataFrame(
        {"issuer_id": ["FPT"], "event_date": [date(2026, 4, 1)]}
    ).write_parquet(reg_dir / "regulatory_events.parquet")

    # Do NOT pre-write merton_dtd.parquet; instead provide EOD market_prices.parquet
    # so _snapshot_inputs exercises derive_snapshot_merton_dtd_frame end-to-end!
    mp_dir = data_root / "market_prices"
    mp_dir.mkdir(parents=True)
    trade_days = [date.fromordinal(date(2025, 6, 1).toordinal() + i) for i in range(90)]
    pl.DataFrame(
        {
            "issuer_id": ["FPT"] * len(trade_days),
            "ticker": ["FPT"] * len(trade_days),
            "trade_date": trade_days,
            "close_raw": [
                100_000.0 + (i % 7) * 1_500.0 for i in range(len(trade_days))
            ],
            "close_adj": [
                100_000.0 + (i % 7) * 1_500.0 for i in range(len(trade_days))
            ],
            "volume": [1_000_000.0] * len(trade_days),
            "shares_outstanding_market": [1_000_000_000.0] * len(trade_days),
            "source_provider": ["vndirect_finfo"] * len(trade_days),
        }
    ).write_parquet(mp_dir / "market_prices.parquet")

    monkeypatch.setenv("FININTEL_DATA_ROOT", str(data_root))
    monkeypatch.setenv("FININTEL_STORAGE_BACKEND", "parquet")
    monkeypatch.setenv("FININTEL_APP_PG_DSN", "postgresql://u:p@127.0.0.1:5432/app")
    monkeypatch.setenv("FININTEL_AGENT_ALERT_ENQUEUE_ENABLED", "1")

    inputs = _snapshot_inputs("snap_curr")
    assert set(inputs) >= {
        "issuers.parquet",
        "filings_manifest.parquet",
        "ml_scores_and_explanations.parquet",
        "accounting_red_flags.parquet",
        "regulatory_events.parquet",
        "merton_dtd.parquet",
    }
    assert not inputs["merton_dtd.parquet"].is_empty()

    captured: dict[str, Any] = {}
    fake_b2b = MagicMock()
    monkeypatch.setattr(
        "finintel.orchestration.alert_delivery.PostgresAlertStore",
        lambda dsn: ("alert_store", dsn),
    )
    monkeypatch.setattr(
        "finintel.orchestration.alert_delivery.PostgresApiGatewayStore",
        lambda dsn: fake_b2b,
    )
    monkeypatch.setattr(
        "finintel.orchestration.alert_delivery.ExpoPushAdapter",
        lambda: "expo_adapter",
    )

    def _fake_detect(
        prev: Any, curr: Any, *, snapshot_id: str, scan_all_thresholds: bool = False
    ) -> list[str]:
        _ = (prev, curr, snapshot_id)
        captured["scan_all_thresholds"] = scan_all_thresholds
        return ["ev_1"]

    monkeypatch.setattr(
        "finintel.orchestration.alert_delivery.detect_snapshot_alerts",
        _fake_detect,
    )

    class _FakeDispatcher:
        def __init__(self, **kwargs: Any) -> None:
            captured["dispatcher_kwargs"] = kwargs

        def dispatch_events(
            self, events: Any, *, entry_point: str = "unknown"
        ) -> dict[str, int]:
            captured["events"] = list(events)
            captured["entry_point"] = entry_point
            return {"delivered": 1}

    monkeypatch.setattr(
        "finintel.orchestration.alert_delivery.AlertDispatcher", _FakeDispatcher
    )
    monkeypatch.setattr(
        "finintel.orchestration.alert_delivery._enqueue_forensic_alerts_for_snapshot",
        lambda dsn, snap_id: captured.update({"enqueued": (dsn, snap_id)}),
    )

    ctx = dg.build_op_context()
    dispatch_snapshot_alerts(
        ctx,
        AlertPublication(previous_snapshot_id="snap_prev", snapshot_id="snap_curr"),
    )

    assert captured["dispatcher_kwargs"]["b2b_webhook_store"] is fake_b2b
    assert captured["dispatcher_kwargs"]["expo_push_adapter"] == "expo_adapter"
    assert captured["scan_all_thresholds"] is True
    assert captured["entry_point"] == "dagster_sensor"
    assert captured["enqueued"] == (
        "postgresql://u:p@127.0.0.1:5432/app?connect_timeout=3",
        "snap_curr",
    )
    fake_b2b.close.assert_called_once()

    # Verify FININTEL_AGENT_ALERT_ENQUEUE_ENABLED=0 skips opening enqueue PG connection
    captured.pop("enqueued", None)
    monkeypatch.setenv("FININTEL_AGENT_ALERT_ENQUEUE_ENABLED", "0")
    ctx_disabled = dg.build_op_context()
    dispatch_snapshot_alerts(
        ctx_disabled,
        AlertPublication(previous_snapshot_id="snap_prev", snapshot_id="snap_curr"),
    )
    assert "enqueued" not in captured
