"""TASK-09: Serving p95 latency budgets, Composite ETag, Forward Pointer, Freshness/DTD & OTel spans.

Verified Sources:
- CONSTRAINTS.md (Staged -> Enforced p95 latency budgets: Warm <= 50ms, Cold DuckLake <= 200ms, Stress <= 300ms).
- spec/SPEC-v2-autonomous-institutional-finintel.md (§3.D Merton DTD, §3.E Composite ETag & Forward Pointer, §3.F Observability).
"""

from __future__ import annotations

import math
import sys
import time
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import polars as pl
import pytest

from finintel.pipeline.state_store import StateStore
from finintel.serving.observability import (
    SPAN_INGEST_FETCH,
    SPAN_SERVING_QUERY,
    SPAN_STORAGE_PUBLISH,
    SPAN_TRANSFORM_INCREMENTAL,
    bind_telemetry_context,
    record_snapshot_freshness_age,
    record_wap_publish,
    trace_span,
)
from finintel.serving.queries import clear_query_caches
from finintel.storage import DuckLakeStore, repository as repo_mod
from finintel.storage.ducklake_store import (
    POSTGRES_SERVING_POINTER_TABLE,
)
from finintel.storage.repository import clear_repository_caches


def _percentile(samples_ms: list[float], pct: float) -> float:
    ordered = sorted(samples_ms)
    idx = max(0, min(len(ordered) - 1, math.ceil((pct / 100.0) * len(ordered)) - 1))
    return ordered[idx]


def test_serving_p95_latency_budgets_warm_cold_ducklake_and_stress(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Enforce CONSTRAINTS.md p95 latency budgets:
    - L1/Valkey warm <= 50 ms
    - DuckLake cold <= 200 ms
    - Stress-Test <= 300 ms
    """
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from finintel.serving.api import create_app
    from tests.unit.test_ui09b_serving_overlay import _publish_fixture

    clear_repository_caches()
    clear_query_caches()

    # 1. Build real overlay + stress snapshot fixture on tmp_path AND publish into DuckLake
    parquet_root, _, _ = _publish_fixture(tmp_path / "pq_src", include_port_files=True)
    snap_dir = next((parquet_root / "published" / "snapshots").glob("snap_*"))
    tables: dict[str, pl.DataFrame] = {
        pq.name: pl.read_parquet(pq) for pq in sorted(snap_dir.glob("*.parquet"))
    }

    lake_root = tmp_path / "lake_root"
    state = StateStore(data_root=lake_root)
    state.initialize()
    store = DuckLakeStore(
        data_path=lake_root / "lakehouse" / "data",
        state_store=state,
    )
    state.start_run("run-lat-001", "CLI_MANUAL", {"source": "fhsc"}, "abc1234")
    store.publish_snapshot("snap_lat_001", tables, run_id="run-lat-001")
    state.finish_run("run-lat-001", "SUCCEEDED", "snap_lat_001")

    kv_store: dict[str, bytes] = {}

    class _FastValkeyStub:
        def ping(self) -> bool:
            return True

        def get(self, key: str) -> bytes | None:
            return kv_store.get(key)

        def setex(self, key: str, _ttl: int, payload: bytes) -> bool:
            kv_store[key] = bytes(payload)
            return True

        def close(self) -> None:
            return None

    try:
        import redis

        monkeypatch.setattr(
            redis.Redis,
            "from_url",
            classmethod(lambda _cls, *_a, **_kw: _FastValkeyStub()),
        )
    except ImportError:

        class _StubRedis:
            @classmethod
            def from_url(cls, *_a: object, **_kw: object) -> _FastValkeyStub:
                return _FastValkeyStub()

        monkeypatch.setitem(sys.modules, "redis", SimpleNamespace(Redis=_StubRedis))

    app = create_app(
        data_root=lake_root,
        duckdb_threads=2,
        valkey_url="redis://127.0.0.1:6379/0",
    )
    with TestClient(app) as client:
        # Measure DuckLake cold reads (clearing L1 + L1B + Valkey before each sample)
        cold_routes = [
            "/api/v1/snapshot/overview",
            "/api/v1/screener",
            "/api/v1/companies/FPT/profile",
            "/api/v2/sectors/risk-summary",
        ]
        # Prime DuckLake catalog attachment once before measuring cold table scan latency
        assert client.get("/api/v1/health").status_code == 200
        cold_samples_ms: list[float] = []
        for idx in range(12):
            repo_mod._SNAPSHOT_TABLE_DATA_CACHE.clear()
            clear_query_caches()
            kv_store.clear()
            route = cold_routes[idx % len(cold_routes)]
            t0 = time.perf_counter()
            resp = client.get(route)
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            assert resp.status_code == 200
            cold_samples_ms.append(elapsed_ms)

        cold_p95 = _percentile(cold_samples_ms, 95.0)
        assert cold_p95 <= 200.0, f"DuckLake cold p95={cold_p95:.2f}ms exceeded 200ms"

        # Measure L1/Valkey warm reads (20 samples)
        warm_samples_ms: list[float] = []
        for idx in range(20):
            route = cold_routes[idx % len(cold_routes)]
            t0 = time.perf_counter()
            resp = client.get(route)
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            assert resp.status_code == 200
            warm_samples_ms.append(elapsed_ms)

        warm_p95 = _percentile(warm_samples_ms, 95.0)
        assert warm_p95 <= 50.0, f"L1/Valkey warm p95={warm_p95:.2f}ms exceeded 50ms"

        # Measure Stress-Test uncached computation p95 (10 distinct scenarios so Valkey misses)
        stress_samples_ms: list[float] = []
        for idx in range(10):
            t0 = time.perf_counter()
            resp = client.post(
                "/api/v1/stress-test",
                json={
                    "scenario_name": f"Shock_{idx}",
                    "revenue_shock_pct": -0.05 - (idx * 0.01),
                    "interest_rate_shock_bps": 100.0 + (idx * 10.0),
                },
            )
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            assert resp.status_code == 200
            stress_samples_ms.append(elapsed_ms)

        stress_p95 = _percentile(stress_samples_ms, 95.0)
        assert stress_p95 <= 300.0, f"Stress-Test p95={stress_p95:.2f}ms exceeded 300ms"


def test_composite_etag_freshness_dtd_query_guard_and_sanitizer(tmp_path: Path) -> None:
    from finintel.serving.freshness import (
        compute_extension_ports_digest,
        format_composite_etag,
        sanitize_error_detail,
    )
    from finintel.serving.schemas import (
        CompanyMarketOverlayResponse,
        MetaPeriodsResponse,
    )
    from tests.live_http import live_api
    from tests.unit.test_ui09b_serving_overlay import _publish_original_overlay

    root, snapshot_id, _, original_prices = _publish_original_overlay(
        tmp_path, withhold_latest_price=True
    )
    digest = compute_extension_ports_digest(root)
    etag = format_composite_etag(snapshot_id, root)
    assert etag == f'"{snapshot_id}:{digest}"'
    with live_api(root) as client:
        for url in (
            "/api/v1/snapshot/overview?snapshot_id=snap_old",
            "/api/v1/snapshot/overview?snapshot%5Fid=snap_old",
        ):
            rejected = client.get(url)
            assert rejected.status_code == 422 and "snap_old" not in rejected.text
        metrics = client.get("/metrics")
        assert metrics.status_code == 200
        for port in ("bctc_snapshot", "market_prices"):
            assert (
                f'finintel_snapshot_freshness_age_seconds{{port="{port}"}}'
                in metrics.text
            )
        response = client.get("/api/v2/companies/FPT/market-overlay")
        assert response.status_code == 200
        assert response.headers["X-Snapshot-ID"] == snapshot_id
        assert response.headers["ETag"] == etag
        overlay = CompanyMarketOverlayResponse(**response.json())
        latest = overlay.latest_valuation
        assert latest is not None
        assert latest.dtd_flag == "VALID"
        assert latest.merton_dtd is not None and math.isfinite(latest.merton_dtd)
        assert latest.equity_volatility_1y is not None
        assert latest.naive_edf is not None
        valid_points = [
            point for point in overlay.price_series if point.dtd_flag == "VALID"
        ]
        assert valid_points, "Original complete debt disclosures must yield valid DTD."
        assert all(
            point.merton_dtd is not None
            and math.isfinite(point.merton_dtd)
            and point.equity_volatility_1y is not None
            and point.naive_edf is not None
            for point in valid_points
        )
        meta_response = client.get("/api/v2/meta/periods")
        assert meta_response.status_code == 200
        meta = MetaPeriodsResponse(**meta_response.json())
        assert meta.freshness is not None
        assert meta.freshness.bctc_snapshot_id == snapshot_id
        assert meta.freshness.market_prices_latest_trade_date is not None
        actual_events = pl.read_parquet(
            root / "regulatory_ledger/regulatory_events.parquet"
        )
        assert (
            meta.freshness.regulatory_latest_event_date
            == actual_events["event_date"].max()
        )
        assert meta.freshness.extension_ports_digest == digest
        # Restore the withheld original price row; never invent a price/date update.
        original_prices.write_parquet(root / "market_prices/market_prices.parquet")
        updated_digest = compute_extension_ports_digest(root)
        assert updated_digest != digest
        updated = client.get(
            "/api/v2/companies/FPT/market-overlay", headers={"If-None-Match": etag}
        )
        assert updated.status_code == 200
        assert updated.headers["X-Cache"] == "MISS"
        assert updated.headers["X-Snapshot-ID"] == snapshot_id
        assert updated.headers["ETag"] == f'"{snapshot_id}:{updated_digest}"'
    for leaked in (
        "postgresql://finintel:secret@127.0.0.1:5432/ducklake_catalog failed",
        "Column BS_TOTAL_ASSETS missing in quality_summary",
        "Peer fallback REGIME_FALLBACK for issuer_id=FPT",
        r"C:\Users\dat\data\issuers.parquet not found",
    ):
        assert (
            sanitize_error_detail(leaked, fallback="Safe fallback.") == "Safe fallback."
        )


def test_forward_only_postgres_serving_pointer_and_otel_metrics(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify forward-only ducklake_version reconcile never regresses a newer Postgres pointer,
    and verify V2 OTel spans + Prometheus freshness/WAP metrics."""
    data_root = tmp_path / "pg_fwd"
    state = StateStore(data_root=data_root)
    state.initialize()
    real_archive = Path(__file__).resolve().parents[2] / "data/universe_600_800/curated"
    issuers = pl.read_parquet(real_archive / "issuers.parquet").filter(
        pl.col("ticker") == "FPT"
    )
    facts = (
        pl.scan_parquet(
            real_archive / "financial_facts/ml03b_full/financial_facts.parquet"
        )
        .filter(pl.col("issuer_id") == "FPT")
        .collect()
    )
    store = DuckLakeStore(data_path=data_root / "lakehouse/data", state_store=state)
    state.start_run("run-1", "CLI_MANUAL", {"source": "fhsc"}, None)
    v1 = store.publish_snapshot(
        "snap_fwd_001",
        {
            "issuers.parquet": issuers,
            "financial_facts.parquet": facts.filter(pl.col("fiscal_year") <= 2024),
        },
        run_id="run-1",
    )
    state.finish_run("run-1", "SUCCEEDED", "snap_fwd_001")

    state.start_run("run-2", "CLI_MANUAL", {"source": "fhsc"}, None)
    v2 = store.publish_snapshot(
        "snap_fwd_002",
        {"issuers.parquet": issuers, "financial_facts.parquet": facts},
        run_id="run-2",
    )
    state.finish_run("run-2", "SUCCEEDED", "snap_fwd_002")
    assert v2 > v1
    assert POSTGRES_SERVING_POINTER_TABLE == "public.finintel_serving_pointer"

    # Simulate stale pipeline journal pointing at snap_fwd_001 while Postgres is already at v2:
    # reconcile_unpromoted_snapshots MUST NOT regress Postgres from v2 back to v1!
    with state.connection() as sconn:
        sconn.execute(
            "UPDATE active_snapshot SET snapshot_id = 'snap_fwd_001' WHERE singleton = 1"
        )
    store.reconcile_unpromoted_snapshots()
    store.maintain(keep_snapshots=2, min_snapshot_age_seconds=0)
    from finintel.storage.ducklake_store import read_postgres_active_snapshot

    pointer = read_postgres_active_snapshot(
        postgres_dsn_env=store.postgres_dsn_env, catalog_alias=store.catalog_alias
    )
    assert pointer is not None and pointer.ducklake_version == v2

    # Verify parent-data/ Extension Port fallback for nested universe_600_800 roots
    import finintel.serving.freshness as freshness_mod

    fake_default_data = tmp_path / "parent_data"
    nested_root = fake_default_data / "universe_600_800"
    nested_root.mkdir(parents=True, exist_ok=True)
    parent_mp = fake_default_data / "market_prices" / "market_prices.parquet"
    parent_mp.parent.mkdir(parents=True, exist_ok=True)
    pl.DataFrame({"trade_date": [date(2026, 11, 24)]}).write_parquet(parent_mp)
    monkeypatch.setattr(freshness_mod, "DEFAULT_DATA_ROOT", fake_default_data)
    nested_fresh = freshness_mod.collect_data_freshness(
        snapshot_id="snap_fwd_002",
        published_at="2026-11-25T00:00:00Z",
        data_root=nested_root,
    )
    assert nested_fresh["market_prices_latest_trade_date"] == date(2026, 11, 24)
    assert nested_fresh["extension_ports_digest"] != freshness_mod._EMPTY_PORTS_DIGEST

    # Verify OTel canonical spans + context propagation + Prometheus freshness/WAP metrics
    pytest.importorskip("opentelemetry")
    from opentelemetry import trace
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import (
        InMemorySpanExporter,
    )

    monkeypatch.setenv("FININTEL_OTEL_ENABLED", "1")
    exporter = InMemorySpanExporter()
    provider = TracerProvider(
        resource=Resource.create({"service.name": "finintel-test"})
    )
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    monkeypatch.setattr(trace, "get_tracer", provider.get_tracer)

    with bind_telemetry_context(
        entry_point="dagster_sensor", run_id="run-otel-1", snapshot_id="snap_fwd_002"
    ):
        for span_name in (
            SPAN_INGEST_FETCH,
            SPAN_TRANSFORM_INCREMENTAL,
            SPAN_STORAGE_PUBLISH,
            SPAN_SERVING_QUERY,
        ):
            with trace_span(span_name):
                pass

    finished = exporter.get_finished_spans()
    names = {s.name for s in finished}
    assert {
        "finintel.ingest.fetch",
        "finintel.transform.incremental",
        "finintel.storage.publish_snapshot",
        "finintel.serving.query",
    } <= names
    sample_attrs: dict[str, Any] = dict(finished[0].attributes or {})
    assert sample_attrs.get("finintel.entry_point") == "dagster_sensor"
    assert sample_attrs.get("finintel.run_id") == "run-otel-1"

    record_snapshot_freshness_age("bctc_snapshot", 120.5)
    record_wap_publish("published")
    record_wap_publish("quarantined")

    monkeypatch.setenv("FININTEL_OTEL_ENABLED", "0")
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from finintel.serving.api import create_app

    app = create_app(data_root=data_root)
    with TestClient(app) as client:
        metrics_text = client.get("/metrics").text
        assert (
            'finintel_snapshot_freshness_age_seconds{port="bctc_snapshot"}'
            in metrics_text
        )
        assert 'finintel_wap_publish_total{outcome="published"}' in metrics_text
        assert 'finintel_wap_publish_total{outcome="quarantined"}' in metrics_text
