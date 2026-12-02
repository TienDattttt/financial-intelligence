"""Unit tests for remote DuckLake local mirror, extended L1B caches, startup prewarm, and opt-in edge Cache-Control.

Verified Sources:
- DuckDB COPY TO Parquet & httpfs documentation:
  https://duckdb.org/docs/stable/sql/statements/copy
- RFC 9111 HTTP Caching (s-maxage, stale-while-revalidate, private no-store):
  https://httpwg.org/specs/rfc9111.html
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import duckdb
import polars as pl
import pytest
from fastapi.testclient import TestClient

from finintel.serving._api_helpers import resolve_public_cache_control
from finintel.serving.api import create_app
from finintel.serving.prewarm import run_startup_prewarm_once
from finintel.serving.queries import DashboardQueryService, clear_query_caches
from finintel.serving.queries._extra_caches import (
    _BENCHMARKS_SUMMARY_CACHE,
    _FILINGS_CACHE,
    _META_PERIODS_CACHE,
    _SECTOR_RISK_SUMMARY_CACHE,
    _STATEMENTS_CACHE,
)
from finintel.storage._remote_cache import (
    is_remote_local_cache_enabled,
    is_remote_parquet_uri,
    mirror_remote_ducklake_files,
)
from finintel.storage.repository import ParquetRepository
from finintel.storage.schemas import (
    BENCHMARKS_TABLE,
    FILINGS_MANIFEST_SCHEMA,
    FILINGS_MANIFEST_TABLE,
    FINANCIAL_FACTS_SCHEMA,
    FINANCIAL_RATIOS_SCHEMA,
    ISSUERS_SCHEMA,
    ML_SCORES_SCHEMA,
    ML_SCORES_TABLE,
    OPTIONAL_ANALYTICS_SCHEMAS,
    QUALITY_SUMMARY_SCHEMA,
    QUALITY_SUMMARY_TABLE,
    RATIOS_TABLE,
    RED_FLAGS_TABLE,
)


def _write_minimal_snapshot(
    tmp_path: Path, snap_id: str = "snap_20261202T000000Z_perf"
) -> Path:
    snap_dir = tmp_path / "published" / "snapshots" / snap_id
    snap_dir.mkdir(parents=True, exist_ok=True)
    (snap_dir / "_snapshot_meta.json").write_text(
        f'{{"snapshot_id": "{snap_id}", "published_at": "2026-12-02T00:00:00Z"}}',
        encoding="utf-8",
    )

    issuers = pl.DataFrame(
        [
            {
                "issuer_id": "ISS_FPT",
                "ticker": "FPT",
                "exchange": "HOSE",
                "company_name_vn": "CTCP FPT",
                "accounting_regime": "CORPORATE",
                "icb_code_level2": "9500",
                "icb_name_level2": "Công nghệ thông tin",
                "icb_code_level3": "9530",
                "icb_name_level3": "Phần mềm",
                "industry_snapshot_date": date(2026, 1, 1),
                "delisted_date": None,
            }
        ],
        schema=ISSUERS_SCHEMA,
    )
    issuers.write_parquet(snap_dir / "issuers.parquet")

    ratio_row: dict[str, object] = {k: None for k in FINANCIAL_RATIOS_SCHEMA}
    ratio_row.update(
        {
            "issuer_id": "ISS_FPT",
            "ticker": "FPT",
            "statement_scope": "CONSOLIDATED",
            "period_type": "QUARTER",
            "fiscal_year": 2026,
            "fiscal_quarter": 3,
            "period_end_date": date(2026, 9, 30),
            "taxonomy_version": "VAS_TT99_2025",
            "filing_id": "FIL_FPT_2026Q3",
            "net_revenue_ttm": 60_000_000_000_000.0,
            "roe_total": 0.24,
            "roa": 0.12,
            "ebit_margin": 0.18,
            "total_debt": 12_000_000_000_000.0,
            "ebit_ttm": 10_800_000_000_000.0,
            "borrowing_cost_ttm": 500_000_000_000.0,
            "interest_coverage": 21.6,
            "cfo_ttm": 11_000_000_000_000.0,
            "gross_profit_ttm": 22_000_000_000_000.0,
            "total_assets": 65_000_000_000_000.0,
            "total_equity": 32_000_000_000_000.0,
            "cash_and_st_investments": 25_000_000_000_000.0,
            "total_cash_and_st_investments": 25_000_000_000_000.0,
            "current_liabilities": 24_000_000_000_000.0,
            "receivables_st": 9_000_000_000_000.0,
            "inventories": 2_000_000_000_000.0,
            "cogs_ttm": 38_000_000_000_000.0,
        }
    )
    pl.DataFrame([ratio_row], schema=FINANCIAL_RATIOS_SCHEMA).write_parquet(
        snap_dir / RATIOS_TABLE
    )

    fact_row: dict[str, object] = {k: None for k in FINANCIAL_FACTS_SCHEMA}
    fact_row.update(
        {
            "issuer_id": "ISS_FPT",
            "statement_scope": "CONSOLIDATED",
            "period_type": "QUARTER",
            "fiscal_year_start_date": date(2026, 1, 1),
            "period_end_date": date(2026, 9, 30),
            "metric_id": "IS_NET_REVENUE",
            "taxonomy_version": "VAS_TT99_2025",
            "revision_no": 1,
            "filing_id": "FIL_FPT_2026Q3",
            "fiscal_year": 2026,
            "fiscal_quarter": 3,
            "period_start_date": date(2026, 7, 1),
            "published_at": date(2026, 10, 20),
            "published_at_basis": "EXACT_FILING",
            "effective_available_at": date(2026, 10, 20),
            "revision_reason": "ORIGINAL",
            "derivation_method": "REPORTED_DIRECTLY",
            "audit_status": "UNAUDITED",
            "audit_opinion": "NOT_APPLICABLE",
            "value": 16_000_000_000_000.0,
            "ttm_value": 60_000_000_000_000.0,
        }
    )
    facts_df = pl.DataFrame([fact_row], schema=FINANCIAL_FACTS_SCHEMA)
    facts_df.write_parquet(snap_dir / "financial_facts.parquet")
    facts_df.write_parquet(snap_dir / "latest_facts.parquet")

    filing_row: dict[str, object] = {k: None for k in FILINGS_MANIFEST_SCHEMA}
    filing_row.update(
        {
            "filing_id": "FIL_FPT_2026Q3",
            "issuer_id": "ISS_FPT",
            "statement_type": "INCOME_STATEMENT",
            "statement_scope": "CONSOLIDATED",
            "period_type": "QUARTER",
            "period_end_date": date(2026, 9, 30),
            "taxonomy_version": "VAS_TT99_2025",
            "published_at": date(2026, 10, 20),
            "published_at_basis": "EXACT_FILING",
            "effective_available_at": date(2026, 10, 20),
            "audit_status": "UNAUDITED",
            "audit_opinion": "NOT_APPLICABLE",
            "revision_no": 1,
            "revision_reason": "ORIGINAL",
            "source_provider": "FHSC",
        }
    )
    pl.DataFrame([filing_row], schema=FILINGS_MANIFEST_SCHEMA).write_parquet(
        snap_dir / FILINGS_MANIFEST_TABLE
    )

    bench_schema = OPTIONAL_ANALYTICS_SCHEMAS[BENCHMARKS_TABLE]
    bench_row: dict[str, object] = {k: None for k in bench_schema}
    bench_row.update(
        {
            "issuer_id": "ISS_FPT",
            "statement_scope": "CONSOLIDATED",
            "period_type": "QUARTER",
            "period_end_date": date(2026, 9, 30),
            "metric_or_ratio_name": "roe_total",
            "value": 0.24,
            "peer_median": 0.14,
            "peer_p25": 0.08,
            "peer_p75": 0.20,
            "peer_iqr": 0.12,
            "percentile_rank": 0.85,
            "robust_z_score": 1.12,
            "peer_group_level": "ICB_LEVEL_2",
            "icb_code_used": "9500",
            "peer_count": 18,
        }
    )
    pl.DataFrame([bench_row], schema=bench_schema).write_parquet(
        snap_dir / BENCHMARKS_TABLE
    )

    pl.DataFrame(schema=OPTIONAL_ANALYTICS_SCHEMAS[RED_FLAGS_TABLE]).write_parquet(
        snap_dir / RED_FLAGS_TABLE
    )
    pl.DataFrame(schema=ML_SCORES_SCHEMA).write_parquet(snap_dir / ML_SCORES_TABLE)
    pl.DataFrame(schema=QUALITY_SUMMARY_SCHEMA).write_parquet(
        snap_dir / QUALITY_SUMMARY_TABLE
    )
    return snap_dir


def test_remote_cache_uri_detection_and_env_toggle(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert is_remote_parquet_uri("s3://finintel-bucket/lakehouse/a.parquet") is True
    assert is_remote_parquet_uri("r2://finintel-bucket/lakehouse/a.parquet") is True
    assert is_remote_parquet_uri("/app/data/lakehouse/a.parquet") is False

    monkeypatch.delenv("FININTEL_REMOTE_LOCAL_CACHE", raising=False)
    assert is_remote_local_cache_enabled() is True
    monkeypatch.setenv("FININTEL_REMOTE_LOCAL_CACHE", "0")
    assert is_remote_local_cache_enabled() is False
    monkeypatch.setenv("FININTEL_REMOTE_LOCAL_CACHE", "true")
    assert is_remote_local_cache_enabled() is True


def test_remote_cache_mirrors_parquet_atomically_and_prunes_old_snapshots(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source_pq = tmp_path / "src_issuers.parquet"
    pl.DataFrame({"ticker": ["FPT", "HPG"], "val": [1, 2]}).write_parquet(source_pq)

    cache_root = tmp_path / "mirror_cache"
    monkeypatch.setenv("FININTEL_REMOTE_LOCAL_CACHE", "1")
    monkeypatch.setenv("FININTEL_REMOTE_LOCAL_CACHE_DIR", str(cache_root))

    stale_dir = cache_root / "snap_old_0001__v1"
    stale_dir.mkdir(parents=True, exist_ok=True)
    (stale_dir / "stale.parquet").write_bytes(b"PAR1")

    con = duckdb.connect(":memory:")
    try:
        # Exercise mirror path with a synthetic URI reader override by passing a local file
        # via allow_local_for_test=True while also verifying non-remote rows return () by default.
        non_remote = mirror_remote_ducklake_files(
            con,
            [(str(source_pq), None, None)],
            snapshot_id="snap_new_0002",
            ducklake_version=2,
            filename="issuers.parquet",
        )
        assert non_remote == ()

        mirrored = mirror_remote_ducklake_files(
            con,
            [(str(source_pq), None, None)],
            snapshot_id="snap_new_0002",
            ducklake_version=2,
            filename="issuers.parquet",
            _allow_local_uri_for_tests=True,
        )
        assert len(mirrored) == 1
        mirrored_path = Path(mirrored[0])
        assert mirrored_path.is_file()
        assert mirrored_path.read_bytes()[:4] == b"PAR1"
        assert pl.read_parquet(mirrored_path).to_dicts() == [
            {"ticker": "FPT", "val": 1},
            {"ticker": "HPG", "val": 2},
        ]
        # Second call reuses existing local mirrored file without error.
        mirrored_again = mirror_remote_ducklake_files(
            con,
            [(str(source_pq), None, None)],
            snapshot_id="snap_new_0002",
            ducklake_version=2,
            filename="issuers.parquet",
            _allow_local_uri_for_tests=True,
        )
        assert mirrored_again == mirrored
        # Stale snapshot directory gets pruned when newer snapshot mirrors.
        assert not stale_dir.exists()
    finally:
        con.close()


def test_extended_l1b_caches_hit_isolate_mutations_and_clear(tmp_path: Path) -> None:
    clear_query_caches()
    snap_dir = _write_minimal_snapshot(tmp_path)
    repo = ParquetRepository(snap_dir, backend="parquet")
    svc = DashboardQueryService(repo)

    summary_1 = svc.get_sector_risk_summary()
    assert summary_1["total_issuers"] == 1
    assert len(_SECTOR_RISK_SUMMARY_CACHE) == 1
    summary_1["sectors"].clear()
    summary_2 = svc.get_sector_risk_summary()
    assert len(summary_2["sectors"]) == 1

    pub1, periods1, sectors1 = svc.get_meta_periods_and_sectors()
    assert pub1 == "2026-12-02T00:00:00Z"
    assert len(periods1["CONSOLIDATED"]["QUARTER"]) == 1
    assert len(sectors1) == 1
    assert len(_META_PERIODS_CACHE) == 1
    sectors1.clear()
    _, _, sectors2 = svc.get_meta_periods_and_sectors()
    assert len(sectors2) == 1

    issuer_s1, st_periods1, st_rows1 = svc.get_company_statements("FPT")
    assert issuer_s1 == "ISS_FPT"
    assert len(st_periods1) == 1
    assert len(st_rows1) >= 1
    assert len(_STATEMENTS_CACHE) == 1
    st_rows1.clear()
    _, _, st_rows2 = svc.get_company_statements("FPT")
    assert len(st_rows2) >= 1

    issuer_b1, _, bench_items1 = svc.get_company_benchmarks_summary("FPT")
    assert issuer_b1 == "ISS_FPT"
    assert len(bench_items1) >= 1
    assert len(_BENCHMARKS_SUMMARY_CACHE) == 1
    bench_items1.clear()
    _, _, bench_items2 = svc.get_company_benchmarks_summary("FPT")
    assert len(bench_items2) >= 1

    issuer_f1, filings1 = svc.get_company_filings("FPT")
    assert issuer_f1 == "ISS_FPT"
    assert len(filings1) == 1
    assert len(_FILINGS_CACHE) == 1
    filings1.clear()
    _, filings2 = svc.get_company_filings("FPT")
    assert len(filings2) == 1

    clear_query_caches()
    assert len(_SECTOR_RISK_SUMMARY_CACHE) == 0
    assert len(_META_PERIODS_CACHE) == 0
    assert len(_STATEMENTS_CACHE) == 0
    assert len(_BENCHMARKS_SUMMARY_CACHE) == 0
    assert len(_FILINGS_CACHE) == 0


def test_opt_in_public_edge_cache_control_and_stress_stays_private(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("FININTEL_PUBLIC_EDGE_CACHE_SECONDS", raising=False)
    assert resolve_public_cache_control() == "private, max-age=0, must-revalidate"

    monkeypatch.setenv("FININTEL_PUBLIC_EDGE_CACHE_SECONDS", "0")
    assert resolve_public_cache_control() == "private, max-age=0, must-revalidate"

    monkeypatch.setenv("FININTEL_PUBLIC_EDGE_CACHE_SECONDS", "3600")
    assert (
        resolve_public_cache_control()
        == "public, max-age=60, s-maxage=3600, stale-while-revalidate=86400"
    )

    snap_dir = _write_minimal_snapshot(tmp_path)
    repo = ParquetRepository(snap_dir, backend="parquet")
    app = create_app(repository=repo)
    with TestClient(app) as client:
        r_overview = client.get("/api/v1/snapshot/overview")
        assert r_overview.status_code == 200
        assert (
            r_overview.headers["Cache-Control"]
            == "public, max-age=60, s-maxage=3600, stale-while-revalidate=86400"
        )

        r_stress = client.post("/api/v1/stress-test", json={"scenario_name": "test"})
        assert r_stress.status_code == 200
        assert r_stress.headers["Cache-Control"] == "private, no-store"


def test_startup_prewarm_populates_l1b_caches_safely(tmp_path: Path) -> None:
    clear_query_caches()
    snap_dir = _write_minimal_snapshot(tmp_path)
    repo = ParquetRepository(snap_dir, backend="parquet")
    svc = DashboardQueryService(repo)
    con = duckdb.connect(":memory:")
    try:
        stats = run_startup_prewarm_once(
            svc,
            connection=con,
            tickers=("FPT", "NONEXISTENT_TICKER"),
        )
    finally:
        con.close()

    assert stats["overview"] is True
    assert stats["meta_periods"] is True
    assert stats["sector_risk"] is True
    assert stats["screener"] is True
    assert stats["warmed_tickers"] == 1
    assert len(_META_PERIODS_CACHE) >= 1
    assert len(_SECTOR_RISK_SUMMARY_CACHE) >= 1
