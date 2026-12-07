"""Unit and API tests for additive ``roe_total_flag`` projection on ``ScreenerItem``.

Verified Sources:
- spec/v3/SPEC-v3-valuation-mart-and-screener.md (§5.2)
- Circular 200/2014/TT-BTC & Circular 99/2025/TT-BTC (negative/zero equity ratio guards)
"""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import polars as pl
import pytest

from finintel.analytics.tables import build_analytics_tables
from finintel.normalization.mapper import FACT_SCHEMA
from finintel.pipeline.state_store import StateStore
from finintel.storage.snapshot_publisher import SnapshotPublisher
from finintel.storage.schemas import (
    AUDIT_QUARANTINE_SCHEMA,
    AUDIT_QUARANTINE_TABLE,
    BENCHMARKS_TABLE,
    FILINGS_MANIFEST_TABLE,
    ML_SCORES_SCHEMA,
    ML_SCORES_TABLE,
    PIT_VALUATION_MART_SCHEMA,
    PIT_VALUATION_MART_TABLE,
    QUALITY_SUMMARY_SCHEMA,
    QUALITY_SUMMARY_TABLE,
    RATIOS_TABLE,
    RED_FLAGS_TABLE,
)


def _make_facts(
    periods: dict[tuple[int, int | None], dict[str, float | None]],
    *,
    issuer_id: str,
) -> pl.DataFrame:
    rows: list[dict[str, object]] = []
    for (year, quarter), values in periods.items():
        fiscal_start = date(year, 1, 1)
        start = date(year, 1 + 3 * ((quarter or 1) - 1), 1)
        ends = [
            date(year, 3, 31),
            date(year, 6, 30),
            date(year, 9, 30),
            date(year, 12, 31),
        ]
        end = ends[(quarter or 4) - 1]
        avail = date(year + 1, 3, 20) if quarter is None else end + timedelta(days=45)
        filing = f"{issuer_id}-{year}-{quarter}"
        for metric, value in values.items():
            rows.append(
                {
                    "issuer_id": issuer_id,
                    "statement_scope": "CONSOLIDATED",
                    "period_type": "ANNUAL" if quarter is None else "QUARTER",
                    "fiscal_year": year,
                    "fiscal_quarter": quarter,
                    "fiscal_year_start_date": fiscal_start,
                    "period_start_date": start,
                    "period_end_date": end,
                    "period_days": (end - start).days + 1,
                    "effective_available_at": avail,
                    "published_at_basis": "STATUTORY_LAG",
                    "revision_no": 1,
                    "filing_id": filing,
                    "source_filing_ids": [filing],
                    "source_provider": "fhsc",
                    "taxonomy_version": "VAS_TT200_2014",
                    "revision_reason": "ORIGINAL",
                    "audit_status": "AUDITED" if quarter is None else "UNAUDITED",
                    "audit_opinion": "UNMODIFIED",
                    "derivation_method": "REPORTED_DIRECTLY",
                    "metric_id": metric,
                    "value": value,
                    "value_type": "STOCK" if metric.startswith("BS_") else "FLOW",
                    "comparable_across_taxonomy": True,
                }
            )
    return pl.DataFrame(rows, schema=FACT_SCHEMA)


def _base_metrics(
    *, eq_24: float, eq_25: float, ni_25: float
) -> dict[tuple[int, int | None], dict[str, float | None]]:
    def _one(eq: float, ni: float) -> dict[str, float | None]:
        return {
            "BS_TOTAL_ASSETS": 1_000_000_000_000.0,
            "BS_CURRENT_ASSETS": 400_000_000_000.0,
            "BS_CURRENT_LIABILITIES": 200_000_000_000.0,
            "BS_TOTAL_LIABILITIES": 1_000_000_000_000.0 - eq,
            "BS_TOTAL_EQUITY": eq,
            "BS_MINORITY_INTEREST": 0.0,
            "BS_SHORT_TERM_BORROWINGS": 100_000_000_000.0,
            "BS_LONG_TERM_BORROWINGS": 0.0,
            "BS_ORDINARY_SHARES_CAPITAL": 100_000_000_000.0,
            "BS_TREASURY_SHARES": 0.0,
            "IS_NET_REVENUE": 800_000_000_000.0,
            "IS_GROSS_PROFIT": 240_000_000_000.0,
            "IS_OPERATING_PROFIT": 120_000_000_000.0,
            "IS_PROFIT_BEFORE_TAX": 100_000_000_000.0,
            "IS_INTEREST_EXPENSE": 5_000_000_000.0,
            "IS_NET_INCOME": ni,
            "IS_NET_INCOME_PARENT": ni,
            "CF_OPERATING_CASH_FLOW": 80_000_000_000.0,
            "CF_CAPITAL_EXPENDITURE": -10_000_000_000.0,
        }

    return {
        (2024, None): _one(eq_24, ni_25),
        (2025, None): _one(eq_25, ni_25),
    }


def _publish_snapshot(
    data_root: Path,
    *,
    snap_id: str,
    issuers: pl.DataFrame,
    facts: pl.DataFrame,
    ratios_df: pl.DataFrame,
    benchmarks_df: pl.DataFrame,
    red_flags_df: pl.DataFrame,
) -> Path:
    manifest_df = pl.DataFrame(
        [
            {
                "issuer_id": iid,
                "filing_id": f"{iid}-2025-None",
                "ticker_at_filing": iid.removeprefix("VN_"),
                "source_provider": "fhsc",
                "connector_name": "test",
                "statement_type": "CONSOLIDATED_PACK",
                "statement_scope": "CONSOLIDATED",
                "period_type": "ANNUAL",
                "period_end_date": date(2025, 12, 31),
                "published_at": date(2026, 3, 20),
                "published_at_basis": "EXACT_FILING",
                "effective_available_at": date(2026, 3, 20),
                "audit_status": "AUDITED",
                "audit_opinion": "UNMODIFIED",
                "revision_no": 1,
                "revision_reason": "ORIGINAL",
                "canonical_content_sha256": "a" * 64,
                "payload_file_sha256": "b" * 64,
            }
            for iid in issuers["issuer_id"].to_list()
        ]
    )
    state = StateStore(data_root=data_root)
    state.initialize()
    run_id = f"run_{snap_id}"
    state.start_run(run_id, "MANUAL", {"source": "test"}, None)
    publisher = SnapshotPublisher(
        data_root / "published" / "snapshots", state_store=state
    )
    snap_dir = publisher.publish(
        snap_id,
        {
            "issuers.parquet": issuers,
            "financial_facts.parquet": facts,
            "latest_facts.parquet": facts,
            RATIOS_TABLE: ratios_df,
            BENCHMARKS_TABLE: benchmarks_df,
            RED_FLAGS_TABLE: red_flags_df,
            ML_SCORES_TABLE: pl.DataFrame(schema=ML_SCORES_SCHEMA),
            PIT_VALUATION_MART_TABLE: pl.DataFrame(schema=PIT_VALUATION_MART_SCHEMA),
            QUALITY_SUMMARY_TABLE: pl.DataFrame(schema=QUALITY_SUMMARY_SCHEMA),
            AUDIT_QUARANTINE_TABLE: pl.DataFrame(schema=AUDIT_QUARANTINE_SCHEMA),
            FILINGS_MANIFEST_TABLE: manifest_df,
        },
        run_id=run_id,
    )
    state.finish_run(run_id, "SUCCEEDED", snap_id)
    return snap_dir


def test_screener_projects_roe_total_flag_for_negative_equity_and_null_flag(
    tmp_path: Path,
) -> None:
    """GET /api/v1/screener projects roe_total_flag='NEGATIVE_OR_ZERO_EQUITY' and handles null cleanly."""
    pytest.importorskip("fastapi")
    pytest.importorskip("pydantic")
    from fastapi.testclient import TestClient

    from finintel.serving.api import create_app

    issuers = pl.DataFrame(
        [
            {
                "issuer_id": "VN_NEG",
                "ticker": "NEG",
                "company_name_vn": "CTCP Negative Equity",
                "exchange": "HOSE",
                "accounting_regime": "CORPORATE",
                "icb_code_level2": "9500",
                "icb_name_level2": "Technology",
                "icb_code_level3": "9530",
                "icb_name_level3": "Software",
                "industry_snapshot_date": date(2026, 6, 1),
                "delisted_date": None,
            },
            {
                "issuer_id": "VN_NUL",
                "ticker": "NUL",
                "company_name_vn": "CTCP Null Flag",
                "exchange": "HOSE",
                "accounting_regime": "CORPORATE",
                "icb_code_level2": "9500",
                "icb_name_level2": "Technology",
                "icb_code_level3": "9530",
                "icb_name_level3": "Software",
                "industry_snapshot_date": date(2026, 6, 1),
                "delisted_date": None,
            },
            {
                "issuer_id": "VN_POS",
                "ticker": "POS",
                "company_name_vn": "CTCP Positive Equity",
                "exchange": "HOSE",
                "accounting_regime": "CORPORATE",
                "icb_code_level2": "9500",
                "icb_name_level2": "Technology",
                "icb_code_level3": "9530",
                "icb_name_level3": "Software",
                "industry_snapshot_date": date(2026, 6, 1),
                "delisted_date": None,
            },
        ]
    )
    facts = pl.concat(
        [
            _make_facts(
                _base_metrics(
                    eq_24=-100_000_000_000.0,
                    eq_25=-50_000_000_000.0,
                    ni_25=25_000_000_000.0,
                ),
                issuer_id="VN_NEG",
            ),
            _make_facts(
                _base_metrics(
                    eq_24=500_000_000_000.0,
                    eq_25=500_000_000_000.0,
                    ni_25=50_000_000_000.0,
                ),
                issuer_id="VN_NUL",
            ),
            _make_facts(
                _base_metrics(
                    eq_24=500_000_000_000.0,
                    eq_25=500_000_000_000.0,
                    ni_25=90_000_000_000.0,
                ),
                issuer_id="VN_POS",
            ),
        ]
    )
    analytics = build_analytics_tables(facts, issuers, as_of=date(2026, 6, 1))
    ratios_df = analytics[RATIOS_TABLE].with_columns(
        pl.when(pl.col("issuer_id") == "VN_NUL")
        .then(pl.lit(None, dtype=pl.Float64))
        .otherwise(pl.col("roe_total"))
        .alias("roe_total"),
        pl.when(pl.col("issuer_id") == "VN_NUL")
        .then(pl.lit(None, dtype=pl.String))
        .otherwise(pl.col("roe_total_flag"))
        .alias("roe_total_flag"),
    )
    _publish_snapshot(
        tmp_path,
        snap_id="snap_roe_flag_001",
        issuers=issuers,
        facts=facts,
        ratios_df=ratios_df,
        benchmarks_df=analytics[BENCHMARKS_TABLE],
        red_flags_df=analytics[RED_FLAGS_TABLE],
    )

    with TestClient(create_app(data_root=tmp_path)) as client:
        resp = client.get(
            "/api/v1/screener",
            params={"period_type": "ANNUAL", "as_of": "2026-06-01"},
        )
        assert resp.status_code == 200
        by_ticker = {item["ticker"]: item for item in resp.json()["items"]}
        assert set(by_ticker) == {"NEG", "NUL", "POS"}

        assert by_ticker["NEG"]["roe_total"] is None
        assert by_ticker["NEG"]["roe_total_flag"] == "NEGATIVE_OR_ZERO_EQUITY"

        assert by_ticker["NUL"]["roe_total"] is None
        assert by_ticker["NUL"]["roe_total_flag"] is None

        assert by_ticker["POS"]["roe_total"] == pytest.approx(0.18)
        assert by_ticker["POS"]["roe_total_flag"] == "VALID"


def test_screener_legacy_snapshot_lacking_roe_total_flag_defaults_to_none(
    tmp_path: Path,
) -> None:
    """Legacy snapshots without roe_total_flag column project roe_total_flag=None cleanly."""
    pytest.importorskip("fastapi")
    pytest.importorskip("pydantic")
    from fastapi.testclient import TestClient

    from finintel.serving.api import create_app

    issuers = pl.DataFrame(
        [
            {
                "issuer_id": "VN_LEG",
                "ticker": "LEG",
                "company_name_vn": "CTCP Legacy Snapshot",
                "exchange": "HNX",
                "accounting_regime": "CORPORATE",
                "icb_code_level2": "9500",
                "icb_name_level2": "Technology",
                "icb_code_level3": "9530",
                "icb_name_level3": "Software",
                "industry_snapshot_date": date(2026, 6, 1),
                "delisted_date": None,
            }
        ]
    )
    facts = _make_facts(
        _base_metrics(
            eq_24=-20_000_000_000.0,
            eq_25=-10_000_000_000.0,
            ni_25=10_000_000_000.0,
        ),
        issuer_id="VN_LEG",
    )
    analytics = build_analytics_tables(facts, issuers, as_of=date(2026, 6, 1))
    snap_dir = _publish_snapshot(
        tmp_path,
        snap_id="snap_roe_legacy_001",
        issuers=issuers,
        facts=facts,
        ratios_df=analytics[RATIOS_TABLE],
        benchmarks_df=analytics[BENCHMARKS_TABLE],
        red_flags_df=analytics[RED_FLAGS_TABLE],
    )
    legacy_ratios = analytics[RATIOS_TABLE].drop("roe_total_flag")
    assert "roe_total_flag" not in legacy_ratios.columns
    legacy_ratios.write_parquet(snap_dir / RATIOS_TABLE)

    with TestClient(create_app(data_root=tmp_path)) as client:
        resp = client.get(
            "/api/v1/screener",
            params={"period_type": "ANNUAL", "as_of": "2026-06-01"},
        )
        assert resp.status_code == 200
        items = resp.json()["items"]
        assert len(items) == 1
        assert items[0]["ticker"] == "LEG"
        assert items[0]["roe_total"] is None
        assert "roe_total_flag" in items[0]
        assert items[0]["roe_total_flag"] is None
