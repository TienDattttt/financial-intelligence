"""Live DuckLake + PostgreSQL integration tests for Phase 4 Task T4.3 (CLI/Dagster parity & alerts)."""

from __future__ import annotations

import logging
import os
import re
from datetime import UTC, date, datetime
from pathlib import Path
from uuid import uuid4

import dagster as dg
import polars as pl
import psycopg
import pytest

from finintel.alerts.detector import AlertEventType, detect_snapshot_alerts
from finintel.normalization.supplement_merge import VIETCAP_SUPPLEMENT_FILENAME
from finintel.ops._pg_store import PostgresOpsQaStore
from finintel.orchestration.assets import PublishMartsConfig, published_financial_marts
from finintel.orchestration.resources import (
    FinIntelPathsResource,
    StateStoreResource,
    StorageResource,
)
from finintel.pipeline.analytics import AnalyticsHandler
from finintel.pipeline.publish import PublishHandler
from finintel.pipeline.runner import RunRequest, StepContext, TriggerMode
from finintel.pipeline.state_store import StateStore
from finintel.storage.repository import ParquetRepository, clear_repository_caches
from finintel.storage.schemas import (
    AUDIT_QUARANTINE_TABLE,
    BENCHMARKS_TABLE,
    FILINGS_MANIFEST_TABLE,
    FINANCIAL_FACTS_SCHEMA,
    MARKET_PRICES_SCHEMA,
    ML_SCORES_TABLE,
    MODEL_CARD_META_TABLE,
    PIT_VALUATION_MART_TABLE,
    QUALITY_SUMMARY_TABLE,
    RATIOS_TABLE,
    RED_FLAGS_TABLE,
    REGULATORY_EVENTS_TABLE,
)
from finintel.transform.incremental import (
    TRANSFORM_STATE_FILENAME,
    load_transform_state,
)


def _write_settings(config_dir: Path) -> None:
    config_dir.mkdir(parents=True, exist_ok=True)
    (config_dir / "settings.yaml").write_text(
        """
as_of: "2026-04-01"
source: fhsc
quality_gate_1:
  bs_identity_rel_tol: 0.01
  subtotal_rel_tol: 0.02
  unit_scale_upper_factor: 1000000.0
  unit_scale_lower_factor: 0.000001
  cash_flow_rel_tol: 0.05
  max_critical_issuer_ratio: 0.8
  required_metrics:
    - BS_TOTAL_ASSETS
    - BS_TOTAL_EQUITY
storage:
  backend: ducklake
  catalog:
    driver: postgres
    postgres_dsn_env: FININTEL_DUCKLAKE_PG_DSN
  retention:
    keep_snapshots: 2
    min_snapshot_age_seconds: 0
    curated_keep_runs: 2
""".strip()
        + "\n",
        encoding="utf-8",
    )


def _seed_curated_dataset(data_root: Path) -> tuple[pl.DataFrame, pl.DataFrame]:
    curated = data_root / "curated"
    curated.mkdir(parents=True, exist_ok=True)

    issuers = pl.DataFrame(
        {
            "issuer_id": ["ISS_FPT", "ISS_VNM", "ISS_QRN"],
            "ticker": ["FPT", "VNM", "QRN"],
            "exchange": ["HOSE", "HOSE", "HOSE"],
            "company_name_vn": ["Công ty FPT", "Công ty VNM", "Công ty QRN"],
            "accounting_regime": ["CORPORATE", "CORPORATE", "CORPORATE"],
            "icb_code_level2": ["9500", "3500", "9500"],
            "icb_name_level2": ["Công nghệ", "Thực phẩm", "Công nghệ"],
            "icb_code_level3": ["9530", "3570", "9530"],
            "icb_name_level3": ["Phần mềm", "Sữa", "Phần mềm"],
            "industry_snapshot_date": [date(2025, 1, 1)] * 3,
            "delisted_date": [None, None, None],
        },
        schema_overrides={"delisted_date": pl.Date},
    )
    issuers.write_parquet(curated / "issuers.parquet")

    quarters = [
        (2025, 1, date(2025, 3, 31)),
        (2025, 2, date(2025, 6, 30)),
        (2025, 3, date(2025, 9, 30)),
        (2025, 4, date(2025, 12, 31)),
    ]
    fact_rows: list[dict[str, object]] = []
    supp_rows: list[dict[str, object]] = []
    for iid, tkr, ok_bs in (
        ("ISS_FPT", "FPT", True),
        ("ISS_VNM", "VNM", True),
        ("ISS_QRN", "QRN", False),
    ):
        for fy, fq, p_end in quarters:
            avail = date(
                p_end.year + (1 if fq == 4 else 0),
                2 if fq == 4 else p_end.month + 1,
                15,
            )
            filing_id = f"FIL_{tkr}_{fy}Q{fq}"
            liab = 400e9 if ok_bs else 400e9
            eq = 600e9 if ok_bs else 100e9  # QRN fails BS identity -> quarantined!
            metrics = [
                ("BALANCE_SHEET", "270", "BS_TOTAL_ASSETS", 1000e9),
                ("BALANCE_SHEET", "100", "BS_CURRENT_ASSETS", 500e9),
                ("BALANCE_SHEET", "110", "BS_CASH_AND_EQUIVALENTS", 120e9),
                ("BALANCE_SHEET", "140", "BS_INVENTORY", 100e9),
                ("BALANCE_SHEET", "300", "BS_TOTAL_LIABILITIES", liab),
                ("BALANCE_SHEET", "310", "BS_CURRENT_LIABILITIES", 250e9),
                ("BALANCE_SHEET", "320", "BS_SHORT_TERM_DEBT", 100e9),
                ("BALANCE_SHEET", "338", "BS_LONG_TERM_DEBT", 100e9),
                ("BALANCE_SHEET", "400", "BS_TOTAL_EQUITY", eq),
                ("INCOME_STATEMENT", "10", "IS_NET_REVENUE", 300e9),
                ("INCOME_STATEMENT", "11", "IS_COGS", 200e9),
                ("INCOME_STATEMENT", "20", "IS_GROSS_PROFIT", 100e9),
                ("INCOME_STATEMENT", "23", "IS_INTEREST_EXPENSE", 8e9),
                ("INCOME_STATEMENT", "30", "IS_OPERATING_PROFIT", 45e9),
                ("INCOME_STATEMENT", "50", "IS_PBT", 46e9),
                ("INCOME_STATEMENT", "60", "IS_NET_INCOME", 37e9),
                ("INCOME_STATEMENT", "61", "IS_NET_INCOME_PARENT", 36e9),
                ("CASH_FLOW", "20", "CF_CFO", 40e9),
            ]
            for _stype, _vcode, mid, val in metrics:
                fact_rows.append(
                    {
                        "issuer_id": iid,
                        "statement_scope": "CONSOLIDATED",
                        "period_type": "QUARTER",
                        "fiscal_year_start_date": date(fy, 1, 1),
                        "period_end_date": p_end,
                        "metric_id": mid,
                        "taxonomy_version": "VAS_TT200_2014",
                        "revision_no": 1,
                        "filing_id": filing_id,
                        "fiscal_year": fy,
                        "fiscal_quarter": fq,
                        "period_start_date": date(fy, (fq - 1) * 3 + 1, 1),
                        "published_at": avail,
                        "published_at_basis": "EXACT_FILING",
                        "effective_available_at": avail,
                        "revision_reason": "ORIGINAL",
                        "derivation_method": "REPORTED_DIRECTLY",
                        "audit_status": "UNAUDITED",
                        "audit_opinion": "UNKNOWN",
                        "value": float(val),
                        "ttm_value": None,
                        "computation_note": None,
                    }
                )
            if ok_bs and fq == 4:
                supp_rows.append(
                    {
                        "issuer_id": iid,
                        "statement_scope": "CONSOLIDATED",
                        "period_type": "QUARTER",
                        "fiscal_year_start_date": date(fy, 1, 1),
                        "period_end_date": p_end,
                        "metric_id": "CF_CAPEX",
                        "taxonomy_version": "VAS_TT200_2014",
                        "revision_no": 1,
                        "filing_id": filing_id,
                        "fiscal_year": fy,
                        "fiscal_quarter": fq,
                        "period_start_date": date(fy, (fq - 1) * 3 + 1, 1),
                        "published_at": avail,
                        "published_at_basis": "EXACT_FILING",
                        "effective_available_at": avail,
                        "revision_reason": "ORIGINAL",
                        "derivation_method": "REPORTED_DIRECTLY",
                        "audit_status": "UNAUDITED",
                        "audit_opinion": "UNKNOWN",
                        "value": -15e9,
                        "ttm_value": None,
                        "computation_note": None,
                    }
                )

    facts_df = pl.DataFrame(fact_rows, schema=FINANCIAL_FACTS_SCHEMA)
    supp_df = pl.DataFrame(supp_rows, schema=FINANCIAL_FACTS_SCHEMA)
    supp_df.write_parquet(curated / VIETCAP_SUPPLEMENT_FILENAME)

    mp_dir = data_root / "market_prices"
    mp_dir.mkdir(parents=True, exist_ok=True)
    mp_df = pl.DataFrame(
        {
            "issuer_id": ["ISS_FPT", "ISS_VNM"],
            "ticker": ["FPT", "VNM"],
            "trade_date": [date(2026, 3, 31), date(2026, 3, 31)],
            "close_raw": [100_000.0, 70_000.0],
            "close_adj": [100_000.0, 70_000.0],
            "volume": [1_000_000.0, 800_000.0],
            "shares_outstanding_market": [1_200_000_000.0, 2_000_000_000.0],
            "source_provider": ["vietstock", "vietstock"],
        },
        schema=MARKET_PRICES_SCHEMA,
    )
    mp_df.write_parquet(mp_dir / "market_prices.parquet")
    return facts_df, issuers


def test_cli_and_dagster_publish_parity_on_live_ducklake_and_postgres(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """T4.3: CLI and Dagster publish identical tables, snapshot ID format, state, and QA tickets."""
    pg_dsn = os.environ["FININTEL_APP_PG_DSN"]
    ducklake_dsn = os.environ["FININTEL_DUCKLAKE_PG_DSN"]
    monkeypatch.setenv("FININTEL_STORAGE_BACKEND", "ducklake")
    monkeypatch.setenv("FININTEL_DUCKLAKE_PG_DSN", ducklake_dsn)

    with psycopg.connect(pg_dsn) as conn:
        conn.execute(
            "TRUNCATE ops_revision_submissions, ops_quarantine_tickets CASCADE"
        )
        conn.commit()

    # 1. Dagster run
    dg_root = tmp_path / "dagster_ws"
    dg_cfg = dg_root / "config"
    dg_data = dg_root / "data"
    _write_settings(dg_cfg)
    dg_facts, _ = _seed_curated_dataset(dg_data)

    dg_run_dir = dg_data / "curated" / "financial_facts" / f"run_dg_{uuid4().hex[:6]}"
    dg_run_dir.mkdir(parents=True, exist_ok=True)
    dg_facts_path = dg_run_dir / "financial_facts.parquet"
    dg_facts.write_parquet(dg_facts_path)

    paths_res = FinIntelPathsResource(
        project_root=str(dg_root),
        config_dir=str(dg_cfg),
        data_root=str(dg_data),
    )
    state_res = StateStoreResource(data_root=str(dg_data))
    dg_alias = f"finintel_dg_{uuid4().hex[:6]}"
    cli_alias = f"finintel_cli_{uuid4().hex[:6]}"
    storage_res = StorageResource(backend="ducklake", catalog_alias=dg_alias)

    with dg.DagsterInstance.ephemeral() as instance:
        res = dg.materialize(
            [published_financial_marts],
            instance=instance,
            resources={
                "paths": paths_res,
                "state": state_res,
                "storage": storage_res,
            },
            run_config=dg.RunConfig(
                ops={
                    "published_financial_marts": PublishMartsConfig(
                        as_of="2026-04-01",
                        facts_path=str(dg_facts_path),
                        source="fhsc",
                        max_critical_issuer_ratio=0.5,
                    )
                }
            ),
        )
    assert res.success
    mat_events = res.asset_materializations_for_node("published_financial_marts")
    assert mat_events
    dg_snap_id = str(mat_events[0].metadata["snapshot_id"].value)
    assert re.fullmatch(r"snap_\d{8}T\d{6}Z_[A-Za-z0-9_-]+", dg_snap_id)

    dg_state = load_transform_state(paths_res.resolved_transform_state_path())
    assert dg_state is not None
    assert dg_state["snapshot_id"] == dg_snap_id

    qa_store = PostgresOpsQaStore(pg_dsn)
    tickets = qa_store.list_tickets()
    assert any(t.issuer_id == "ISS_QRN" and t.ticker == "QRN" for t in tickets)

    candidate_tables = (
        "issuers.parquet",
        "financial_facts.parquet",
        "latest_facts.parquet",
        FILINGS_MANIFEST_TABLE,
        RATIOS_TABLE,
        BENCHMARKS_TABLE,
        RED_FLAGS_TABLE,
        ML_SCORES_TABLE,
        MODEL_CARD_META_TABLE,
        QUALITY_SUMMARY_TABLE,
        AUDIT_QUARANTINE_TABLE,
        PIT_VALUATION_MART_TABLE,
        "unmapped_metrics.parquet",
    )

    def _collect_readable_tables(repo: ParquetRepository) -> set[str]:
        present: set[str] = set()
        with repo.snapshot_session() as pinned:
            for tbl in candidate_tables:
                try:
                    pinned.read_table(tbl)
                    present.add(tbl)
                except FileNotFoundError:
                    continue
        return present

    dg_repo = ParquetRepository(
        data_root=dg_data,
        lakehouse_data_path=dg_data / "lakehouse" / "data",
        catalog_alias=dg_alias,
        backend="ducklake",
    )
    with dg_repo.snapshot_session() as dp:
        assert dp.get_snapshot_metadata()["snapshot_id"] == dg_snap_id
        dg_capex = dp.read_table("financial_facts.parquet").filter(
            pl.col("metric_id") == "CF_CAPEX"
        )
    dg_tables = _collect_readable_tables(dg_repo)

    # Reset live DuckLake catalog between independent Dagster vs CLI workspaces
    clear_repository_caches()
    with psycopg.connect(ducklake_dsn) as dl_conn:
        dl_conn.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public;")
        dl_conn.commit()

    # 2. CLI AnalyticsHandler + PublishHandler run on identical inputs
    cli_root = tmp_path / "cli_ws"
    cli_cfg = cli_root / "config"
    cli_data = cli_root / "data"
    _write_settings(cli_cfg)
    cli_facts, _ = _seed_curated_dataset(cli_data)

    cli_state = StateStore(data_root=cli_data)
    cli_state.initialize()
    cli_run_id = f"run_cli_{uuid4().hex[:6]}"
    norm_dir = cli_data / "curated" / "financial_facts" / cli_run_id
    norm_dir.mkdir(parents=True, exist_ok=True)
    cli_facts.write_parquet(norm_dir / "financial_facts.parquet")

    req = RunRequest(source="fhsc", trigger_mode=TriggerMode.CLI_MANUAL)
    cli_state.start_run(
        cli_run_id, TriggerMode.CLI_MANUAL.value, {"source": "fhsc"}, None
    )

    analytics_handler = AnalyticsHandler(
        cli_state,
        cli_cfg,
        {
            "as_of": "2026-04-01",
            "facts_path": f"../data/curated/financial_facts/{cli_run_id}/financial_facts.parquet",
        },
        quality_settings={
            "bs_identity_rel_tol": 0.01,
            "subtotal_rel_tol": 0.02,
            "max_critical_issuer_ratio": 0.5,
            "required_metrics": ["BS_TOTAL_ASSETS", "BS_TOTAL_EQUITY"],
        },
    )
    analytics_handler(
        StepContext(
            run_id=cli_run_id,
            stage="analytics",
            request=req,
            tickers=(),
            active_snapshot_id=None,
        )
    )

    publish_handler = PublishHandler(
        cli_state,
        cli_cfg,
        {"as_of": "2026-04-01"},
        storage_settings={
            "backend": "ducklake",
            "catalog": {
                "driver": "postgres",
                "postgres_dsn_env": "FININTEL_DUCKLAKE_PG_DSN",
            },
            "catalog_alias": cli_alias,
        },
    )
    pub_out = publish_handler(
        StepContext(
            run_id=cli_run_id,
            stage="publish",
            request=req,
            tickers=(),
            active_snapshot_id=None,
        )
    )
    assert pub_out.snapshot_id is not None
    cli_snap_id = pub_out.snapshot_id
    assert re.fullmatch(r"snap_\d{8}T\d{6}Z_[A-Za-z0-9_-]+", cli_snap_id)

    cli_tstate = load_transform_state(cli_state.metadata_dir / TRANSFORM_STATE_FILENAME)
    assert cli_tstate is not None
    assert cli_tstate["snapshot_id"] == cli_snap_id

    cli_repo = ParquetRepository(
        data_root=cli_data,
        lakehouse_data_path=cli_data / "lakehouse" / "data",
        catalog_alias=cli_alias,
        backend="ducklake",
    )
    with cli_repo.snapshot_session() as cp:
        assert cp.get_snapshot_metadata()["snapshot_id"] == cli_snap_id
        cli_capex = cp.read_table("financial_facts.parquet").filter(
            pl.col("metric_id") == "CF_CAPEX"
        )
    cli_tables = _collect_readable_tables(cli_repo)

    assert dg_tables == cli_tables
    expected_subset = {
        "issuers.parquet",
        "financial_facts.parquet",
        "latest_facts.parquet",
        FILINGS_MANIFEST_TABLE,
        RATIOS_TABLE,
        BENCHMARKS_TABLE,
        RED_FLAGS_TABLE,
        ML_SCORES_TABLE,
        QUALITY_SUMMARY_TABLE,
        AUDIT_QUARANTINE_TABLE,
        PIT_VALUATION_MART_TABLE,
    }
    assert expected_subset.issubset(cli_tables)
    assert dg_capex.height > 0 and dg_capex.height == cli_capex.height


def test_alert_detector_guards_floods_retrain_suppression_and_merton_trade_date(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """T4.3: Missing prior table logs error without flood; retrains/suppressed/stale periods skipped."""
    issuers = pl.DataFrame(
        {
            "issuer_id": ["ISS_AAA", "ISS_BBB"],
            "ticker": ["AAA", "BBB"],
            "exchange": ["HOSE", "HOSE"],
            "company_name_vn": ["Công ty AAA", "Công ty BBB"],
            "accounting_regime": ["CORPORATE", "CORPORATE"],
            "icb_code_level2": ["9500", "9500"],
            "icb_name_level2": ["Công nghệ", "Công nghệ"],
            "icb_code_level3": ["9530", "9530"],
            "icb_name_level3": ["Phần mềm", "Phần mềm"],
            "industry_snapshot_date": [date(2025, 1, 1)] * 2,
            "delisted_date": [None, None],
        },
        schema_overrides={"delisted_date": pl.Date},
    )

    p1 = date(2025, 9, 30)
    prev_dir = tmp_path / "prev_snap"
    curr_dir = tmp_path / "curr_snap"
    prev_dir.mkdir()
    curr_dir.mkdir()
    issuers.write_parquet(prev_dir / "issuers.parquet")
    issuers.write_parquet(curr_dir / "issuers.parquet")

    # 1. Missing prior filings/red_flags/merton_dtd -> 0 flood alerts + error log
    pl.DataFrame(
        [
            {
                "filing_id": "FIL_AAA_1",
                "issuer_id": "ISS_AAA",
                "statement_scope": "CONSOLIDATED",
                "period_type": "QUARTER",
                "period_end_date": p1,
                "audit_status": "AUDITED",
                "audit_opinion": "UNMODIFIED",
                "revision_no": 1,
            }
        ]
    ).write_parquet(curr_dir / FILINGS_MANIFEST_TABLE)

    pl.DataFrame(
        [
            {
                "issuer_id": "ISS_AAA",
                "statement_scope": "CONSOLIDATED",
                "period_type": "QUARTER",
                "period_end_date": p1,
                "flag_code": "RF_01_NEGATIVE_OCF_PROFIT",
                "severity": "HIGH",
                "flag_title_vn": "Âm OCF",
                "filing_id": "FIL_AAA_1",
            }
        ]
    ).write_parquet(curr_dir / RED_FLAGS_TABLE)

    # Prev ml_scores has R2 on FIL_AAA_1 (p1), R2 on ISS_BBB (OUT_OF_SAMPLE_LIVE)
    pl.DataFrame(
        [
            {
                "issuer_id": "ISS_AAA",
                "statement_scope": "CONSOLIDATED",
                "period_type": "QUARTER",
                "period_end_date": p1,
                "filing_id": "FIL_AAA_1",
                "model_role": "OUT_OF_SAMPLE_LIVE",
                "pd_display_suppressed": False,
                "risk_tier": "R2",
                "calibrated_distress_prob": 0.08,
                "merton_dtd": 1.10,  # Must NOT trigger Merton DTD alert via ml_scores fallback
            },
            {
                "issuer_id": "ISS_BBB",
                "statement_scope": "CONSOLIDATED",
                "period_type": "QUARTER",
                "period_end_date": p1,
                "filing_id": "FIL_BBB_1",
                "model_role": "IN_SAMPLE_TRAIN",
                "pd_display_suppressed": False,
                "risk_tier": "R2",
                "calibrated_distress_prob": 0.07,
                "merton_dtd": 1.00,
            },
        ]
    ).write_parquet(prev_dir / ML_SCORES_TABLE)

    # Curr ml_scores:
    # - ISS_AAA same period & same filing_id (retrain only R2->R4) -> SKIPPED!
    # - ISS_BBB newer period p2, pd_display_suppressed=True -> SKIPPED!
    # - And merton_dtd.parquet absent while ml_scores has merton_dtd=0.8 -> SKIPPED!
    p2 = date(2025, 12, 31)
    pl.DataFrame(
        [
            {
                "issuer_id": "ISS_AAA",
                "statement_scope": "CONSOLIDATED",
                "period_type": "QUARTER",
                "period_end_date": p1,
                "filing_id": "FIL_AAA_1",
                "model_role": "public_live",
                "pd_display_suppressed": False,
                "risk_tier": "R4",
                "calibrated_distress_prob": 0.25,
                "merton_dtd": 0.80,
            },
            {
                "issuer_id": "ISS_BBB",
                "statement_scope": "CONSOLIDATED",
                "period_type": "QUARTER",
                "period_end_date": p2,
                "filing_id": "FIL_BBB_2",
                "model_role": "OUT_OF_SAMPLE_LIVE",
                "pd_display_suppressed": True,
                "risk_tier": "R5",
                "calibrated_distress_prob": None,
                "merton_dtd": 0.40,
            },
        ]
    ).write_parquet(curr_dir / ML_SCORES_TABLE)

    # Regulatory events: empty prev table exists, 2 curr rows on same event_date with different effective_from
    reg_schema = {
        "issuer_id": pl.String,
        "event_date": pl.Date,
        "effective_from": pl.Date,
        "resolution_date": pl.Date,
        "event_type": pl.String,
        "event_stage": pl.String,
    }
    pl.DataFrame(schema=reg_schema).write_parquet(prev_dir / REGULATORY_EVENTS_TABLE)
    pl.DataFrame(
        [
            {
                "issuer_id": "ISS_AAA",
                "event_date": date(2026, 4, 1),
                "effective_from": date(2026, 4, 2),
                "resolution_date": None,
                "event_type": "CONTROL",
                "event_stage": "FIRST_ENTRY",
            },
            {
                "issuer_id": "ISS_AAA",
                "event_date": date(2026, 4, 1),
                "effective_from": date(2026, 4, 15),
                "resolution_date": None,
                "event_type": "CONTROL",
                "event_stage": "FIRST_ENTRY",
            },
        ],
        schema=reg_schema,
    ).write_parquet(curr_dir / REGULATORY_EVENTS_TABLE)

    with caplog.at_level(logging.ERROR):
        events = detect_snapshot_alerts(
            prev_dir,
            curr_dir,
            snapshot_id="snap_curr",
            detected_at=datetime(2026, 4, 2, 8, 0, tzinfo=UTC),
        )

    assert any("Prior snapshot missing" in rec.message for rec in caplog.records)
    # Only the 2 regulatory events with distinct effective_from dedup_keys must emit
    assert len(events) == 2
    assert all(ev.event_type == AlertEventType.REGULATORY_EVENT_ISSUED for ev in events)
    assert len({ev.dedup_key for ev in events}) == 2
