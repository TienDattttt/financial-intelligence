"""Unit tests for Wave 1A (Phase 0 Core Analytics, Alerts & Ops Remediations)."""

from __future__ import annotations

from datetime import UTC, date, datetime
from pathlib import Path
from uuid import UUID, uuid4

import duckdb
from fastapi import FastAPI
from fastapi.testclient import TestClient
import polars as pl
import pytest

from finintel.alerts._pg_store import PostgresAlertStore
from finintel.alerts._store import InMemoryAlertStore
from finintel.alerts.detector import AlertEventType, detect_snapshot_alerts
from finintel.alerts.router import _to_notif_item, create_alerts_router
from finintel.alerts.schemas import AlertNotificationItem
from finintel.auth.dependencies import (
    AuthenticatedUser,
    UserRole,
    require_authenticated_user,
)
from finintel.ops.router import create_analyst_depth_router
from finintel.serving.dependencies import get_db_cursor, get_query_service
from finintel.serving.queries import DashboardQueryService
from finintel.storage.repository import ParquetRepository
from finintel.storage.schemas import (
    ANALYTICS_SCHEMAS,
    BENCHMARKS_TABLE,
    ML_SCORES_TABLE,
    PIT_VALUATION_MART_TABLE,
    RATIOS_TABLE,
)


def _make_issuers(tickers: list[str]) -> pl.DataFrame:
    return pl.DataFrame(
        {
            "issuer_id": [f"ISS_{t}" for t in tickers],
            "ticker": tickers,
            "exchange": ["HOSE" for _ in tickers],
            "company_name_vn": [f"CTCP {t}" for t in tickers],
            "accounting_regime": ["CORPORATE" for _ in tickers],
            "icb_code_level2": ["1700" for _ in tickers],
            "icb_name_level2": ["Tài nguyên" for _ in tickers],
            "icb_code_level3": ["1750" for _ in tickers],
            "icb_name_level3": ["Thép" for _ in tickers],
            "industry_snapshot_date": [date(2025, 1, 1) for _ in tickers],
            "delisted_date": [None for _ in tickers],
        },
        schema_overrides={"delisted_date": pl.Date},
    )


def _make_rf_row(
    ticker: str,
    *,
    period_end: date,
    flag_code: str,
    severity: str,
    title_vn: str,
    filing_id: str,
) -> dict[str, object]:
    return {
        "issuer_id": f"ISS_{ticker}",
        "statement_scope": "CONSOLIDATED",
        "period_type": "QUARTER",
        "period_end_date": period_end,
        "flag_code": flag_code,
        "severity": severity,
        "flag_title_vn": title_vn,
        "explanation_text_vn": "Chi tiết tầm soát.",
        "evidence_json": "{}",
        "filing_id": filing_id,
    }


def test_detector_preserves_critical_severity_for_rf05_rf06_rf07() -> None:
    """Phase 0.1: RF_05/06/07 with raw severity CRITICAL must emit CRITICAL (not INFO)."""
    issuers = _make_issuers(["AAA", "BBB", "CCC", "DDD", "EEE"])
    p_curr = date(2026, 3, 31)
    empty_rf = pl.DataFrame(
        schema={
            "issuer_id": pl.String,
            "statement_scope": pl.String,
            "period_type": pl.String,
            "period_end_date": pl.Date,
            "flag_code": pl.String,
            "severity": pl.String,
            "flag_title_vn": pl.String,
            "explanation_text_vn": pl.String,
            "evidence_json": pl.String,
            "filing_id": pl.String,
        }
    )
    curr_rf = pl.DataFrame(
        [
            _make_rf_row(
                "AAA",
                period_end=p_curr,
                flag_code="RF_05_DEBT_SERVICE_DISTRESS",
                severity="CRITICAL",
                title_vn="Áp lực trả nợ",
                filing_id="FIL_AAA",
            ),
            _make_rf_row(
                "BBB",
                period_end=p_curr,
                flag_code="RF_06_NEGATIVE_EQUITY",
                severity="CRITICAL",
                title_vn="Vốn chủ sở hữu không dương",
                filing_id="FIL_BBB",
            ),
            _make_rf_row(
                "CCC",
                period_end=p_curr,
                flag_code="RF_07_AUDIT_OR_FILING_WARNING",
                severity="critical",
                title_vn="Cảnh báo kiểm toán hoặc công bố",
                filing_id="FIL_CCC",
            ),
            _make_rf_row(
                "DDD",
                period_end=p_curr,
                flag_code="RF_03_OTHER_RECEIVABLES_ANOMALY",
                severity="HIGH",
                title_vn="Phải thu ngoài khách hàng ở mức cao",
                filing_id="FIL_DDD",
            ),
            _make_rf_row(
                "EEE",
                period_end=p_curr,
                flag_code="RF_04_INVENTORY_BLOAT",
                severity="MEDIUM",
                title_vn="Tồn kho luân chuyển chậm",
                filing_id="FIL_EEE",
            ),
        ]
    )

    events = detect_snapshot_alerts(
        {"issuers.parquet": issuers, "accounting_red_flags.parquet": empty_rf},
        {"issuers.parquet": issuers, "accounting_red_flags.parquet": curr_rf},
        snapshot_id="snap_phase0_rf_crit",
        detected_at=datetime(2026, 4, 25, 10, 0, tzinfo=UTC),
    )

    by_flag = {str(e.evidence["flag_code"]): e for e in events}
    assert by_flag["RF_05_DEBT_SERVICE_DISTRESS"].severity == "CRITICAL"
    assert by_flag["RF_06_NEGATIVE_EQUITY"].severity == "CRITICAL"
    assert by_flag["RF_07_AUDIT_OR_FILING_WARNING"].severity == "CRITICAL"
    assert by_flag["RF_03_OTHER_RECEIVABLES_ANOMALY"].severity == "HIGH"
    assert by_flag["RF_04_INVENTORY_BLOAT"].severity == "MEDIUM"


def test_alert_notification_item_exposes_event_id_from_inmemory_and_pg_stores() -> None:
    """Phase 0.2: AlertNotificationItem exposes additive event_id from both stores."""
    user_id = uuid4()
    event_id = uuid4()
    now = datetime(2026, 4, 25, 12, 0, tzinfo=UTC)

    # 1. InMemoryAlertStore -> _to_notif_item preserves event_id
    mem_store = InMemoryAlertStore()
    rec, created = mem_store.create_notification_if_new(
        user_id=user_id,
        event_id=event_id,
        dedup_key="dedup-phase0-event-id",
        ticker="HVN",
        event_type=AlertEventType.NEW_RED_FLAG_TRIGGERED,
        severity="CRITICAL",
        title_vi="HVN: Phát sinh dấu hiệu cảnh báo kế toán mới",
        company_url="/companies/HVN",
        evidence={"flag_code": "RF_06_NEGATIVE_EQUITY"},
        created_at=now,
    )
    assert created is True
    assert rec is not None
    listed, total, unread = mem_store.list_notifications(user_id)
    assert total == 1 and unread == 1
    item_mem = _to_notif_item(listed[0])
    assert isinstance(item_mem, AlertNotificationItem)
    assert item_mem.event_id == event_id

    # 2. PostgresAlertStore._row_to_notification -> _to_notif_item preserves event_id
    notif_id = uuid4()
    pg_row = (
        notif_id,
        user_id,
        event_id,
        "dedup-phase0-pg",
        "NVL",
        AlertEventType.NEW_RED_FLAG_TRIGGERED.value,
        "CRITICAL",
        "NVL: Phát sinh dấu hiệu cảnh báo kế toán mới",
        "/companies/NVL",
        {"flag_code": "RF_05_DEBT_SERVICE_DISTRESS"},
        False,
        None,
        now,
    )
    pg_rec = PostgresAlertStore._row_to_notification(pg_row)
    item_pg = _to_notif_item(pg_rec)
    assert item_pg.event_id == event_id
    assert item_pg.notification_id == notif_id

    # 3. Additive default: omitting event_id remains valid and defaults to None
    legacy_item = AlertNotificationItem(
        notification_id=uuid4(),
        ticker="FPT",
        event_type=AlertEventType.NEW_FILING_PUBLISHED,
        severity="INFO",
        title_vi="FPT: Công bố BCTC mới",
        company_url="/companies/FPT",
        evidence={},
        is_read=False,
        created_at=now,
    )
    assert legacy_item.event_id is None
    assert isinstance(item_pg.event_id, UUID)


def test_alerts_notifications_http_endpoint_returns_event_id() -> None:
    """Phase 0.2: GET /api/v3/alerts/notifications serializes event_id in HTTP JSON."""
    user_id = uuid4()
    event_id = uuid4()
    store = InMemoryAlertStore()
    store.create_notification_if_new(
        user_id=user_id,
        event_id=event_id,
        dedup_key="dedup-http-event-id",
        ticker="HVN",
        event_type=AlertEventType.NEW_RED_FLAG_TRIGGERED,
        severity="CRITICAL",
        title_vi="HVN: Phát sinh dấu hiệu cảnh báo kế toán mới",
        company_url="/companies/HVN",
        evidence={"flag_code": "RF_06_NEGATIVE_EQUITY"},
        created_at=datetime(2026, 4, 25, 13, 0, tzinfo=UTC),
    )

    app = FastAPI()
    app.include_router(create_alerts_router(get_alert_store=lambda: store))
    fake_user = AuthenticatedUser(
        user_id=user_id,
        email="analyst@example.com",
        role=UserRole.RESEARCHER,
        session_id=uuid4(),
        consents=frozenset(),
    )
    app.dependency_overrides[require_authenticated_user] = lambda: fake_user

    with TestClient(app) as client:
        resp = client.get("/api/v3/alerts/notifications")
        assert resp.status_code == 200
        body = resp.json()
        assert body["total"] == 1
        assert body["items"][0]["event_id"] == str(event_id)


def _conform_frame(frame: pl.DataFrame, schema: pl.Schema) -> pl.DataFrame:
    return frame.select(
        [
            pl.col(col).cast(dtype)
            if col in frame.columns
            else pl.lit(None, dtype=dtype).alias(col)
            for col, dtype in schema.items()
        ]
    )


def _ml_score_entry(
    ticker: str,
    *,
    period_end: date,
    filing_id: str,
    model_role: str,
    risk_tier: str | None,
    calibrated_pd: float | None,
    pd_suppressed: bool = False,
    anomaly_pct: float | None = 40.0,
    outlier: bool = False,
) -> dict[str, object]:
    return {
        "issuer_id": f"ISS_{ticker}",
        "statement_scope": "CONSOLIDATED",
        "period_type": "QUARTER",
        "period_end_date": period_end,
        "filing_id": filing_id,
        "model_role": model_role,
        "anomaly_percentile_rank": anomaly_pct,
        "statistical_outlier_flag": outlier,
        "calibrated_distress_prob": calibrated_pd,
        "pd_display_suppressed": pd_suppressed,
        "risk_tier": risk_tier,
        "model_version": "v3.1",
        "shap_top_drivers_json": "{}",
    }


def test_ops_suggested_peers_and_anomaly_drivers_rank_model_roles_and_suppress_pd(
    tmp_path: Path,
) -> None:
    """Phase 0.3: Replace dead PRIMARY filter with ranked non-screening roles & PD suppression."""
    snap_dir = tmp_path / "snap_phase0_ops"
    snap_dir.mkdir(parents=True)
    p_old = date(2025, 12, 31)
    p_new = date(2026, 3, 31)

    tickers = ["TGT", "P01", "P02", "P03", "P04", "P05", "P06"]
    issuers_df = _make_issuers(tickers)
    mart_rows = [
        {
            "issuer_id": f"ISS_{t}",
            "ticker": t,
            "statement_scope": "CONSOLIDATED",
            "period_type": "QUARTER",
            "period_end_date": p_old,
            "effective_trade_date": date(2026, 1, 30),
            "close_raw_vnd": 20_000.0,
            "pit_shares_outstanding": 50_000_000.0 + idx * 1_000_000.0,
            "market_cap_vnd": (1_000.0 + idx * 20.0) * 1_000_000_000.0,
            "pe_ttm": 10.0,
            "pb_ratio": 1.2,
            "pe_flag": "OK",
            "pb_flag": "OK",
            "market_cap_flag": "OK",
        }
        for idx, t in enumerate(tickers)
    ]
    ratios_rows = [
        {
            "issuer_id": f"ISS_{t}",
            "ticker": t,
            "accounting_regime": "CORPORATE",
            "statement_scope": "CONSOLIDATED",
            "period_type": "QUARTER",
            "fiscal_year": 2025,
            "fiscal_quarter": 4,
            "period_end_date": p_old,
            "filing_id": f"FIL_{t}",
            "taxonomy_version": "VAS_TT200_2014",
            "source_filing_ids": [f"FIL_{t}"],
        }
        for t in tickers
    ]

    ml_rows = [
        # Target TGT: newer SCREENING_INDICATOR (null anomaly) must be excluded;
        # on p_old, OUT_OF_SAMPLE_LIVE (97.5, outlier=True, pd_suppressed=True) must beat IN_SAMPLE_TRAIN (40.0)
        _ml_score_entry(
            "TGT",
            period_end=p_new,
            filing_id="FIL_TGT_SCR",
            model_role="SCREENING_INDICATOR",
            risk_tier=None,
            calibrated_pd=None,
            anomaly_pct=None,
            outlier=False,
        ),
        _ml_score_entry(
            "TGT",
            period_end=p_old,
            filing_id="FIL_TGT_TRAIN",
            model_role="IN_SAMPLE_TRAIN",
            risk_tier="R1",
            calibrated_pd=0.02,
            anomaly_pct=40.0,
            outlier=False,
        ),
        _ml_score_entry(
            "TGT",
            period_end=p_old,
            filing_id="FIL_TGT_LIVE",
            model_role="OUT_OF_SAMPLE_LIVE",
            risk_tier="R4",
            calibrated_pd=0.22,
            pd_suppressed=True,
            anomaly_pct=97.5,
            outlier=True,
        ),
        # P01: OUT_OF_SAMPLE_LIVE beats public_live
        _ml_score_entry(
            "P01",
            period_end=p_old,
            filing_id="FIL_P01_PUB",
            model_role="public_live",
            risk_tier="R2",
            calibrated_pd=0.05,
        ),
        _ml_score_entry(
            "P01",
            period_end=p_old,
            filing_id="FIL_P01_LIVE",
            model_role="OUT_OF_SAMPLE_LIVE",
            risk_tier="R4",
            calibrated_pd=0.21,
        ),
        # P02: public_live beats PRIMARY
        _ml_score_entry(
            "P02",
            period_end=p_old,
            filing_id="FIL_P02_PRIM",
            model_role="PRIMARY",
            risk_tier="R1",
            calibrated_pd=0.02,
        ),
        _ml_score_entry(
            "P02",
            period_end=p_old,
            filing_id="FIL_P02_PUB",
            model_role="public_live",
            risk_tier="R3",
            calibrated_pd=0.11,
        ),
        # P03: PRIMARY beats OUT_OF_SAMPLE_WALK_FORWARD
        _ml_score_entry(
            "P03",
            period_end=p_old,
            filing_id="FIL_P03_WF",
            model_role="OUT_OF_SAMPLE_WALK_FORWARD",
            risk_tier="R5",
            calibrated_pd=0.40,
        ),
        _ml_score_entry(
            "P03",
            period_end=p_old,
            filing_id="FIL_P03_PRIM",
            model_role="PRIMARY",
            risk_tier="R2",
            calibrated_pd=0.06,
        ),
        # P04: OUT_OF_SAMPLE_WALK_FORWARD beats IN_SAMPLE_TRAIN
        _ml_score_entry(
            "P04",
            period_end=p_old,
            filing_id="FIL_P04_TRAIN",
            model_role="IN_SAMPLE_TRAIN",
            risk_tier="R1",
            calibrated_pd=0.01,
        ),
        _ml_score_entry(
            "P04",
            period_end=p_old,
            filing_id="FIL_P04_WF",
            model_role="OUT_OF_SAMPLE_WALK_FORWARD",
            risk_tier="R3",
            calibrated_pd=0.14,
        ),
        # P05: Only IN_SAMPLE_TRAIN + newer SCREENING_INDICATOR -> IN_SAMPLE_TRAIN selected
        _ml_score_entry(
            "P05",
            period_end=p_old,
            filing_id="FIL_P05_TRAIN",
            model_role="IN_SAMPLE_TRAIN",
            risk_tier="R2",
            calibrated_pd=0.07,
        ),
        _ml_score_entry(
            "P05",
            period_end=p_new,
            filing_id="FIL_P05_SCR",
            model_role="SCREENING_INDICATOR",
            risk_tier=None,
            calibrated_pd=None,
        ),
        # P06: pd_display_suppressed=True must suppress calibrated_distress_prob to None
        _ml_score_entry(
            "P06",
            period_end=p_old,
            filing_id="FIL_P06_SUPP",
            model_role="OUT_OF_SAMPLE_LIVE",
            risk_tier="R4",
            calibrated_pd=0.35,
            pd_suppressed=True,
        ),
    ]

    bench_rows = [
        {
            "issuer_id": "ISS_TGT",
            "accounting_regime": "CORPORATE",
            "statement_scope": "CONSOLIDATED",
            "period_type": "QUARTER",
            "period_end_date": p_old,
            "metric_or_ratio_name": metric,
            "icb_code_used": "1750",
            "peer_group_level": "ICB_LEVEL_3",
            "peer_count": 7,
            "value": val,
            "peer_median": med,
            "peer_p25": med * 0.7,
            "peer_p75": med * 1.3,
            "peer_iqr": med * 0.6,
            "percentile_rank": 92.0,
            "robust_z_score": z,
        }
        for metric, val, med, z in (
            ("debt_to_equity", 4.5, 0.9, 3.8),
            ("accruals_to_assets", 0.28, 0.02, 4.4),
            ("current_ratio", 0.50, 1.50, -2.7),
        )
    ]

    issuers_df.write_parquet(snap_dir / "issuers.parquet")
    _conform_frame(
        pl.DataFrame(mart_rows), ANALYTICS_SCHEMAS[PIT_VALUATION_MART_TABLE]
    ).write_parquet(snap_dir / PIT_VALUATION_MART_TABLE)
    _conform_frame(
        pl.DataFrame(ratios_rows), ANALYTICS_SCHEMAS[RATIOS_TABLE]
    ).write_parquet(snap_dir / RATIOS_TABLE)
    _conform_frame(
        pl.DataFrame(ml_rows), ANALYTICS_SCHEMAS[ML_SCORES_TABLE]
    ).write_parquet(snap_dir / ML_SCORES_TABLE)
    _conform_frame(
        pl.DataFrame(bench_rows), ANALYTICS_SCHEMAS[BENCHMARKS_TABLE]
    ).write_parquet(snap_dir / BENCHMARKS_TABLE)

    repo = ParquetRepository(path=snap_dir, backend="parquet")
    service = DashboardQueryService(repository=repo)
    conn = duckdb.connect(":memory:")

    app = FastAPI()
    app.include_router(create_analyst_depth_router())
    app.dependency_overrides[get_query_service] = lambda: service
    app.dependency_overrides[get_db_cursor] = lambda: conn.cursor()

    try:
        with TestClient(app) as client:
            r_peers = client.get("/api/v3/companies/TGT/suggested-peers?limit=6")
            assert r_peers.status_code == 200
            peers_by_ticker = {p["ticker"]: p for p in r_peers.json()["peers"]}
            assert set(peers_by_ticker) == {"P01", "P02", "P03", "P04", "P05", "P06"}

            assert peers_by_ticker["P01"]["risk_tier"] == "R4"
            assert peers_by_ticker["P01"]["calibrated_distress_prob"] == pytest.approx(
                0.21
            )
            assert peers_by_ticker["P02"]["risk_tier"] == "R3"
            assert peers_by_ticker["P02"]["calibrated_distress_prob"] == pytest.approx(
                0.11
            )
            assert peers_by_ticker["P03"]["risk_tier"] == "R2"
            assert peers_by_ticker["P03"]["calibrated_distress_prob"] == pytest.approx(
                0.06
            )
            assert peers_by_ticker["P04"]["risk_tier"] == "R3"
            assert peers_by_ticker["P04"]["calibrated_distress_prob"] == pytest.approx(
                0.14
            )
            assert peers_by_ticker["P05"]["risk_tier"] == "R2"
            assert peers_by_ticker["P05"]["calibrated_distress_prob"] == pytest.approx(
                0.07
            )
            assert peers_by_ticker["P06"]["risk_tier"] == "R4"
            assert peers_by_ticker["P06"]["calibrated_distress_prob"] is None

            r_anom = client.get("/api/v3/companies/TGT/anomaly-drivers?top_k=3")
            assert r_anom.status_code == 200
            anom = r_anom.json()
            assert anom["is_multivariate_outlier"] is True
            assert anom["statistical_outlier_flag"] is True
            assert anom["anomaly_percentile_rank"] == pytest.approx(97.5)
            assert [d["metric_name"] for d in anom["drivers"]] == [
                "accruals_to_assets",
                "debt_to_equity",
                "current_ratio",
            ]
    finally:
        conn.close()


def _make_fact_rows(
    issuer_id: str,
    period_specs: list[tuple[int, int, date, date, str, dict[str, float | None]]],
) -> pl.DataFrame:
    from finintel.normalization.mapper import FACT_SCHEMA

    rows: list[dict[str, object]] = []
    for fy, fq, p_start, p_end, taxonomy, metrics in period_specs:
        filing_id = f"FIL_{issuer_id}_{fy}Q{fq}"
        avail = date(p_end.year, p_end.month, p_end.day)
        for metric_id, val in metrics.items():
            rows.append(
                {
                    "issuer_id": issuer_id,
                    "metric_id": metric_id,
                    "statement_scope": "CONSOLIDATED",
                    "period_type": "QUARTER",
                    "fiscal_year": fy,
                    "fiscal_quarter": fq,
                    "fiscal_year_start_date": date(fy, 1, 1),
                    "period_start_date": p_start,
                    "period_end_date": p_end,
                    "period_days": (p_end - p_start).days + 1,
                    "value": val,
                    "unit": "VND",
                    "taxonomy_version": taxonomy,
                    "derivation_method": "REPORTED_DIRECTLY",
                    "comparable_across_taxonomy": True,
                    "filing_id": filing_id,
                    "source_provider": "fhsc",
                    "audit_status": "UNAUDITED",
                    "audit_opinion": "UNMODIFIED",
                    "published_at": avail,
                    "published_at_basis": "EXACT_FILING",
                    "effective_available_at": avail,
                    "is_filed_late": False,
                    "revision_no": 1,
                    "revision_reason": "ORIGINAL",
                    "source_filing_ids": [filing_id],
                }
            )
    return pl.DataFrame(rows, schema=FACT_SCHEMA)


def test_tt99_additive_diagnostics_preserve_canonical_ratios_and_40_ratio_contract() -> (
    None
):
    """Phase 0.4: Additive TT99 diagnostics compute pure-cash metrics without altering canonical ratios."""
    from finintel.analytics.tables import (
        BENCHMARKS_TABLE as TABLE_BENCHMARKS,
        RATIOS_TABLE as TABLE_RATIOS,
        TT99_DIAGNOSTIC_COLUMNS as TABLES_TT99_COLS,
        build_analytics_tables,
    )
    from finintel.analytics.tt99_diagnostics import (
        TT99_DIAGNOSTIC_COLUMNS as DIAG_TT99_COLS,
    )
    from finintel.storage.schemas import (
        CORE_RATIOS,
        EXTRA_RATIOS,
        FINANCIAL_RATIOS_SCHEMA,
        FORENSIC_RATIOS,
        TT99_DIAGNOSTIC_COLUMNS,
        V3_RATIOS,
        validate_analytics_table,
    )

    # 1. Schema contract: TT99_DIAGNOSTIC_COLUMNS is outside CORE/EXTRA/FORENSIC/V3 (40 ratios)
    assert TT99_DIAGNOSTIC_COLUMNS == TABLES_TT99_COLS == DIAG_TT99_COLS
    assert list(TT99_DIAGNOSTIC_COLUMNS.items()) == [
        ("net_debt_pure_cash", pl.Float64),
        ("pure_cash_ratio", pl.Float64),
        ("pure_cash_ratio_flag", pl.String),
        ("tt99_st_inv_reclass_flag", pl.Boolean),
    ]
    all_40 = set((*CORE_RATIOS, *EXTRA_RATIOS, *FORENSIC_RATIOS, *V3_RATIOS))
    assert len(all_40) == 40
    assert set(TT99_DIAGNOSTIC_COLUMNS.names()).isdisjoint(all_40)
    for col_name, dtype in TT99_DIAGNOSTIC_COLUMNS.items():
        assert FINANCIAL_RATIOS_SCHEMA[col_name] == dtype

    issuers = pl.DataFrame(
        [
            {
                "issuer_id": "ISS_CORP",
                "ticker": "CORP",
                "accounting_regime": "CORPORATE",
                "icb_code_level2": "1700",
                "icb_code_level3": "1750",
                "industry_snapshot_date": date(2025, 1, 1),
            },
            {
                "issuer_id": "ISS_BANK",
                "ticker": "BANK",
                "accounting_regime": "BANK",
                "icb_code_level2": "8300",
                "icb_code_level3": "8350",
                "industry_snapshot_date": date(2025, 1, 1),
            },
        ]
    )
    facts = pl.concat(
        [
            _make_fact_rows(
                "ISS_CORP",
                [
                    # Q4/2025 TT200 with ST investments -> tt99_st_inv_reclass_flag is False
                    (
                        2025,
                        4,
                        date(2025, 10, 1),
                        date(2025, 12, 31),
                        "VAS_TT200_2014",
                        {
                            "BS_TOTAL_ASSETS": 3000.0,
                            "BS_TOTAL_EQUITY": 1200.0,
                            "BS_TOTAL_LIABILITIES": 1800.0,
                            "BS_CURRENT_ASSETS": 1500.0,
                            "BS_CURRENT_LIABILITIES": 1000.0,
                            "BS_CASH_AND_EQUIVALENTS": 300.0,
                            "BS_SHORT_TERM_INVESTMENTS": 500.0,
                            "BS_SHORT_TERM_BORROWINGS": 900.0,
                        },
                    ),
                    # Q1/2026 TT99 with ST investments > 0 -> tt99_st_inv_reclass_flag is True
                    (
                        2026,
                        1,
                        date(2026, 1, 1),
                        date(2026, 3, 31),
                        "VAS_TT99_2025",
                        {
                            "BS_TOTAL_ASSETS": 3000.0,
                            "BS_TOTAL_EQUITY": 1200.0,
                            "BS_TOTAL_LIABILITIES": 1800.0,
                            "BS_CURRENT_ASSETS": 1500.0,
                            "BS_CURRENT_LIABILITIES": 1000.0,
                            "BS_CASH_AND_EQUIVALENTS": 300.0,
                            "BS_SHORT_TERM_INVESTMENTS": 500.0,
                            "BS_SHORT_TERM_BORROWINGS": 900.0,
                        },
                    ),
                    # Q2/2026 TT99 with ST investments == 0 -> tt99_st_inv_reclass_flag is False
                    (
                        2026,
                        2,
                        date(2026, 4, 1),
                        date(2026, 6, 30),
                        "VAS_TT99_2025",
                        {
                            "BS_TOTAL_ASSETS": 3000.0,
                            "BS_TOTAL_EQUITY": 1200.0,
                            "BS_TOTAL_LIABILITIES": 1800.0,
                            "BS_CURRENT_ASSETS": 1500.0,
                            "BS_CURRENT_LIABILITIES": 1000.0,
                            "BS_CASH_AND_EQUIVALENTS": 300.0,
                            "BS_SHORT_TERM_INVESTMENTS": 0.0,
                            "BS_SHORT_TERM_BORROWINGS": 900.0,
                        },
                    ),
                    # Q3/2026 TT99 missing pure cash -> pure_cash_ratio None (MISSING_INPUT), net_debt_pure_cash None
                    (
                        2026,
                        3,
                        date(2026, 7, 1),
                        date(2026, 9, 30),
                        "VAS_TT99_2025",
                        {
                            "BS_TOTAL_ASSETS": 3000.0,
                            "BS_TOTAL_EQUITY": 1200.0,
                            "BS_TOTAL_LIABILITIES": 1800.0,
                            "BS_CURRENT_ASSETS": 1500.0,
                            "BS_CURRENT_LIABILITIES": 1000.0,
                            "BS_SHORT_TERM_INVESTMENTS": 500.0,
                            "BS_SHORT_TERM_BORROWINGS": 900.0,
                        },
                    ),
                    # Q4/2026 TT99 zero current liabilities -> ZERO_OR_NEGATIVE_DENOMINATOR
                    (
                        2026,
                        4,
                        date(2026, 10, 1),
                        date(2026, 12, 31),
                        "VAS_TT99_2025",
                        {
                            "BS_TOTAL_ASSETS": 3000.0,
                            "BS_TOTAL_EQUITY": 1200.0,
                            "BS_TOTAL_LIABILITIES": 1800.0,
                            "BS_CURRENT_ASSETS": 1500.0,
                            "BS_CURRENT_LIABILITIES": 0.0,
                            "BS_CASH_AND_EQUIVALENTS": 300.0,
                            "BS_SHORT_TERM_INVESTMENTS": 500.0,
                            "BS_SHORT_TERM_BORROWINGS": 900.0,
                        },
                    ),
                ],
            ),
            _make_fact_rows(
                "ISS_BANK",
                [
                    (
                        2026,
                        1,
                        date(2026, 1, 1),
                        date(2026, 3, 31),
                        "VAS_TT99_2025",
                        {
                            "BS_TOTAL_ASSETS": 5000.0,
                            "BS_TOTAL_EQUITY": 1000.0,
                            "BS_TOTAL_LIABILITIES": 4000.0,
                            "BS_CURRENT_LIABILITIES": 1000.0,
                            "BS_CASH_AND_EQUIVALENTS": 400.0,
                            "BS_SHORT_TERM_INVESTMENTS": 200.0,
                            "BS_SHORT_TERM_BORROWINGS": 600.0,
                        },
                    )
                ],
            ),
        ]
    )

    tables = build_analytics_tables(facts, issuers, as_of=date(2027, 1, 31))
    ratios_df = tables[TABLE_RATIOS]
    benchmarks_df = tables[TABLE_BENCHMARKS]
    validate_analytics_table(TABLE_RATIOS, ratios_df)

    # Pure cash ratio must NOT leak into benchmark_ratios
    assert "pure_cash_ratio" not in set(benchmarks_df["metric_or_ratio_name"].to_list())

    by_key = {(r["issuer_id"], r["period_end_date"]): r for r in ratios_df.to_dicts()}

    # Q4/2025 TT200
    r_25q4 = by_key[("ISS_CORP", date(2025, 12, 31))]
    assert r_25q4["cash_ratio"] == pytest.approx(0.80)
    assert r_25q4["cash_ratio_flag"] == "VALID"
    assert r_25q4["net_debt"] == pytest.approx(100.0)
    assert r_25q4["invested_capital"] == pytest.approx(1300.0)
    assert r_25q4["pure_cash_ratio"] == pytest.approx(0.30)
    assert r_25q4["pure_cash_ratio_flag"] == "VALID"
    assert r_25q4["net_debt_pure_cash"] == pytest.approx(600.0)
    assert r_25q4["tt99_st_inv_reclass_flag"] is False

    # Q1/2026 TT99 with ST inv > 0: canonical unchanged, additive pure-cash & reclass flag set
    r_26q1 = by_key[("ISS_CORP", date(2026, 3, 31))]
    assert r_26q1["cash_ratio"] == pytest.approx(0.80)
    assert r_26q1["cash_ratio_flag"] == "VALID"
    assert r_26q1["net_debt"] == pytest.approx(100.0)
    assert r_26q1["invested_capital"] == pytest.approx(1300.0)
    assert r_26q1["pure_cash_ratio"] == pytest.approx(0.30)
    assert r_26q1["pure_cash_ratio_flag"] == "VALID"
    assert r_26q1["net_debt_pure_cash"] == pytest.approx(600.0)
    assert r_26q1["tt99_st_inv_reclass_flag"] is True

    # Q2/2026 TT99 with ST inv == 0
    r_26q2 = by_key[("ISS_CORP", date(2026, 6, 30))]
    assert r_26q2["cash_ratio"] == pytest.approx(0.30)
    assert r_26q2["pure_cash_ratio"] == pytest.approx(0.30)
    assert r_26q2["net_debt"] == pytest.approx(600.0)
    assert r_26q2["net_debt_pure_cash"] == pytest.approx(600.0)
    assert r_26q2["tt99_st_inv_reclass_flag"] is False

    # Q3/2026 TT99 missing BS_CASH_AND_EQUIVALENTS -> never zero-filled!
    r_26q3 = by_key[("ISS_CORP", date(2026, 9, 30))]
    assert r_26q3["pure_cash_ratio"] is None
    assert r_26q3["pure_cash_ratio_flag"] == "MISSING_INPUT"
    assert r_26q3["net_debt_pure_cash"] is None
    assert r_26q3["tt99_st_inv_reclass_flag"] is True

    # Q4/2026 TT99 zero current liabilities
    r_26q4 = by_key[("ISS_CORP", date(2026, 12, 31))]
    assert r_26q4["pure_cash_ratio"] is None
    assert r_26q4["pure_cash_ratio_flag"] == "ZERO_OR_NEGATIVE_DENOMINATOR"
    assert r_26q4["net_debt_pure_cash"] == pytest.approx(600.0)

    # BANK: non-corporate regime -> NOT_APPLICABLE_FOR_REGIME, False reclass flag
    r_bank = by_key[("ISS_BANK", date(2026, 3, 31))]
    assert r_bank["pure_cash_ratio"] is None
    assert r_bank["pure_cash_ratio_flag"] == "NOT_APPLICABLE_FOR_REGIME"
    assert r_bank["net_debt_pure_cash"] is None
    assert r_bank["tt99_st_inv_reclass_flag"] is False


def test_rf03_attaches_tt99_code_135_to_120_comparability_context_in_evidence_json() -> (
    None
):
    """Phase 0.4: RF_03 attaches TT99 code 135->120 comparability context for VAS_TT99_2025 periods."""
    import json

    from finintel.analytics.tables import (
        RED_FLAGS_TABLE as TABLE_RED_FLAGS,
        build_analytics_tables,
    )

    issuers = pl.DataFrame(
        [
            {
                "issuer_id": "ISS_RF3",
                "ticker": "RF3",
                "accounting_regime": "CORPORATE",
                "icb_code_level2": "1700",
                "icb_code_level3": "1750",
                "industry_snapshot_date": date(2025, 1, 1),
            }
        ]
    )
    rf03_metrics: dict[str, float | None] = {
        "BS_TOTAL_ASSETS": 1000.0,
        "BS_SHORT_TERM_RECEIVABLES": 450.0,
        "BS_TRADE_RECEIVABLES_ST": 100.0,
        "BS_BAD_DEBT_PROVISION_ST": -10.0,
        "BS_LT_RECEIVABLES": 50.0,
        "BS_TRADE_RECEIVABLES_LT": 50.0,
        "BS_BAD_DEBT_PROVISION_LT": 0.0,
    }
    facts = _make_fact_rows(
        "ISS_RF3",
        [
            (
                2025,
                4,
                date(2025, 10, 1),
                date(2025, 12, 31),
                "VAS_TT200_2014",
                rf03_metrics,
            ),
            (
                2026,
                1,
                date(2026, 1, 1),
                date(2026, 3, 31),
                "VAS_TT99_2025",
                rf03_metrics,
            ),
        ],
    )

    flags_df = build_analytics_tables(facts, issuers, as_of=date(2026, 6, 1))[
        TABLE_RED_FLAGS
    ].filter(pl.col("flag_code") == "RF_03_OTHER_RECEIVABLES_ANOMALY")
    assert flags_df.height == 2

    ev_by_date = {
        r["period_end_date"]: json.loads(str(r["evidence_json"]))
        for r in flags_df.to_dicts()
    }
    ev_tt200 = ev_by_date[date(2025, 12, 31)]
    ev_tt99 = ev_by_date[date(2026, 3, 31)]

    assert ev_tt200["tt99_comparability_context"] is None
    assert ev_tt200["tt99_reclassified_line_codes"] is None
    assert ev_tt200["tt99_comparability_note_vi"] is None

    assert (
        ev_tt99["tt99_comparability_context"] == "TT99_CODE_135_TO_120_RECLASSIFICATION"
    )
    assert ev_tt99["tt99_reclassified_line_codes"] == "135->120"
    note = str(ev_tt99["tt99_comparability_note_vi"])
    assert "135" in note and "120" in note


def test_tt99_diagnostics_explicit_zero_cash_missing_debt_and_mixed_taxonomy() -> None:
    """Phase 0.4 edge cases: explicit 0 cash, absent debt, NaN overflow, and MIXED_TAXONOMY provenance."""
    from finintel.analytics.intermediates import _aggregates, prepare_periods
    from finintel.analytics.ratios import calculate_ratios
    from finintel.analytics.tables import (
        RATIOS_TABLE as TABLE_RATIOS,
        build_analytics_tables,
    )

    issuers = pl.DataFrame(
        [
            {
                "issuer_id": "ISS_EDGE",
                "ticker": "EDGE",
                "accounting_regime": "CORPORATE",
                "icb_code_level2": "1700",
                "icb_code_level3": "1750",
                "industry_snapshot_date": date(2025, 1, 1),
            }
        ]
    )
    facts = _make_fact_rows(
        "ISS_EDGE",
        [
            # Explicit 0.0 cash and absent debt -> pure_cash_ratio == 0.0, net_debt_pure_cash is None
            (
                2026,
                1,
                date(2026, 1, 1),
                date(2026, 3, 31),
                "VAS_TT99_2025",
                {
                    "BS_TOTAL_ASSETS": 1000.0,
                    "BS_TOTAL_EQUITY": 600.0,
                    "BS_TOTAL_LIABILITIES": 400.0,
                    "BS_CURRENT_LIABILITIES": 200.0,
                    "BS_CASH_AND_EQUIVALENTS": 0.0,
                    "BS_SHORT_TERM_INVESTMENTS": 100.0,
                },
            ),
            # Valid cash + debt period for mixed-taxonomy override test below
            (
                2026,
                2,
                date(2026, 4, 1),
                date(2026, 6, 30),
                "VAS_TT99_2025",
                {
                    "BS_TOTAL_ASSETS": 1000.0,
                    "BS_TOTAL_EQUITY": 600.0,
                    "BS_TOTAL_LIABILITIES": 400.0,
                    "BS_CURRENT_LIABILITIES": 200.0,
                    "BS_CASH_AND_EQUIVALENTS": 50.0,
                    "BS_SHORT_TERM_INVESTMENTS": 100.0,
                    "BS_SHORT_TERM_BORROWINGS": 300.0,
                },
            ),
        ],
    )

    ratios_df = build_analytics_tables(facts, issuers, as_of=date(2026, 9, 1))[
        TABLE_RATIOS
    ]
    by_date = {r["period_end_date"]: r for r in ratios_df.to_dicts()}

    r_q1 = by_date[date(2026, 3, 31)]
    assert r_q1["pure_cash_ratio"] == pytest.approx(0.0)
    assert r_q1["pure_cash_ratio_flag"] == "VALID"
    assert r_q1["net_debt_pure_cash"] is None
    assert r_q1["tt99_st_inv_reclass_flag"] is True

    # Simulate MIXED_TAXONOMY provenance on BS_CASH_AND_EQUIVALENTS for Q2
    periods = prepare_periods(facts, issuers, as_of=date(2026, 9, 1)).with_columns(
        pl.when(pl.col("period_end_date") == date(2026, 6, 30))
        .then(pl.lit(True))
        .otherwise(pl.col("_mixed_BS_CASH_AND_EQUIVALENTS"))
        .alias("_mixed_BS_CASH_AND_EQUIVALENTS")
    )
    mixed_ratios = calculate_ratios(_aggregates(periods))
    r_q2 = mixed_ratios.filter(pl.col("period_end_date") == date(2026, 6, 30)).row(
        0, named=True
    )
    assert r_q2["pure_cash_ratio"] is None
    assert r_q2["pure_cash_ratio_flag"] == "MIXED_TAXONOMY"
    assert r_q2["net_debt_pure_cash"] is None
    assert r_q2["tt99_st_inv_reclass_flag"] is True
