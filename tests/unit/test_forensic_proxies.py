"""Unit tests for Task T5.3 PIT forensic accounting proxies (Q4 audit gap & Dechow F-Score).

Covers:
1. Exact Q4 audit-adjustment downward gap math, single-year vs 2-year average assets,
   strict PIT visibility (ann_avail <= a_t), post-audit revision isolation, upward-revision
   clamping to 0.0, DERIVED_ANNUAL_MINUS_9M_AUDITED_MIX exclusion, tiny-assets guard,
   staleness ceiling, and deterministic cross-provider coalescing.
2. Exact Dechow, Ge, Larson & Sloan (2011, CAR) Model 1 F-Score formula verified to 1e-9,
   t-8 fallback, service-company inventory fallback, directional monotonicity across all 7
   components (including all 4 ISSUE triggers), strict zero lookahead from post-a_t
   restatements, and ch_cs tiny-floor + [-5, 5] clip.
3. Fail-closed guards, as_of censoring, idempotency, row-order preservation, 0 NaN/inf on
   extreme inputs, B-06 PIT build_pit_two_way_split + Merton precomputed-cache parity,
   auto-enabled walk-forward evaluation, train_distress_model E2E, and run_ml_eval_685 report.
"""

from __future__ import annotations

import math
from datetime import date, timedelta
from typing import Any

import numpy as np
import polars as pl
import pytest
from polars.testing import assert_frame_equal

from finintel.analytics.forensic_proxies import (
    DECHOW_MODEL1_COEFFS,
    DECHOW_UNCONDITIONAL_PROB,
    FORENSIC_PROXY_FEATURES,
    MIN_AVG_ASSETS_VND,
    MIN_CASH_SALES_DENOM_VND,
    attach_pit_q4_audit_adjustment_and_fscore,
)
from finintel.analytics.intermediates import prepare_periods
from finintel.analytics.merton_dtd import attach_merton_dtd_to_periods
from finintel.analytics.ratios import calculate_ratios
from finintel.exceptions import ContractViolationError
from finintel.ml.classical_scores import add_classical_scores
from finintel.ml.supervised.temporal_split import build_pit_two_way_split
from finintel.ml.supervised.train import (
    FORENSIC_PROXY_ABLATION_FEATURES,
    run_expanding_walk_forward_evaluation,
    train_distress_model,
)

BILLION = 1_000_000_000.0


def _q_dates(year: int, quarter: int) -> tuple[date, date]:
    if quarter == 1:
        return date(year, 1, 1), date(year, 3, 31)
    if quarter == 2:
        return date(year, 4, 1), date(year, 6, 30)
    if quarter == 3:
        return date(year, 7, 1), date(year, 9, 30)
    return date(year, 10, 1), date(year, 12, 31)


def _fact_row(
    issuer_id: str,
    metric_id: str,
    value: float | None,
    *,
    period_type: str = "QUARTER",
    fiscal_year: int = 2022,
    fiscal_quarter: int | None = 4,
    period_start_date: date | None = None,
    period_end_date: date | None = None,
    fiscal_year_start_date: date | None = None,
    effective_available_at: date = date(2023, 1, 25),
    published_at: date | None = None,
    published_at_basis: str = "EXACT_FILING",
    statement_scope: str = "CONSOLIDATED",
    taxonomy_version: str = "VAS_TT200_2014",
    audit_status: str | None = None,
    derivation_method: str = "REPORTED_DIRECTLY",
    revision_reason: str = "ORIGINAL",
    revision_no: int = 1,
    filing_id: str = "F1",
    source_provider: str = "fhsc",
) -> dict[str, Any]:
    if period_type == "ANNUAL":
        p_start = period_start_date or date(fiscal_year, 1, 1)
        p_end = period_end_date or date(fiscal_year, 12, 31)
        fq: int | None = None
        default_audit = "AUDITED"
    else:
        q_num = fiscal_quarter if fiscal_quarter is not None else 4
        q_start, q_end = _q_dates(fiscal_year, q_num)
        p_start = period_start_date or q_start
        p_end = period_end_date or q_end
        fq = q_num
        default_audit = "REVIEWED" if q_num == 2 else "UNAUDITED"
    fy_start = fiscal_year_start_date or date(fiscal_year, 1, 1)
    eff_avail = effective_available_at
    pub_at = published_at if published_at is not None else eff_avail
    p_days = (p_end - p_start).days + 1
    return {
        "issuer_id": issuer_id,
        "statement_scope": statement_scope,
        "period_type": period_type,
        "fiscal_year_start_date": fy_start,
        "period_end_date": p_end,
        "metric_id": metric_id,
        "taxonomy_version": taxonomy_version,
        "revision_no": revision_no,
        "filing_id": filing_id,
        "fiscal_year": fiscal_year,
        "fiscal_quarter": fq,
        "period_start_date": p_start,
        "published_at": pub_at,
        "published_at_basis": published_at_basis,
        "effective_available_at": eff_avail,
        "revision_reason": revision_reason,
        "derivation_method": derivation_method,
        "audit_status": audit_status if audit_status is not None else default_audit,
        "audit_opinion": "UNMODIFIED",
        "value": value,
        "period_days": p_days,
        "source_provider": source_provider,
        "statement_type": (
            "BALANCE_SHEET"
            if metric_id.startswith("BS_")
            else ("CASH_FLOW" if metric_id.startswith("CF_") else "INCOME_STATEMENT")
        ),
        "value_type": "STOCK" if metric_id.startswith("BS_") else "FLOW",
        "comparable_across_taxonomy": True,
        "is_filed_late": False,
        "source_filing_ids": [filing_id],
    }


def _facts_df(rows: list[dict[str, Any]]) -> pl.DataFrame:
    return pl.DataFrame(
        rows,
        schema_overrides={
            "fiscal_year": pl.Int32,
            "fiscal_quarter": pl.Int32,
            "period_days": pl.Int32,
            "revision_no": pl.Int64,
            "value": pl.Float64,
            "fiscal_year_start_date": pl.Date,
            "period_start_date": pl.Date,
            "period_end_date": pl.Date,
            "published_at": pl.Date,
            "effective_available_at": pl.Date,
            "comparable_across_taxonomy": pl.Boolean,
            "is_filed_late": pl.Boolean,
            "source_filing_ids": pl.List(pl.String),
        },
    )


def _dechow_manual(
    *,
    rsst_acc: float,
    ch_rec: float,
    ch_inv: float,
    soft_assets: float,
    ch_cs: float,
    ch_roa: float,
    issue: float,
) -> float:
    pv = (
        -7.893
        + 0.790 * rsst_acc
        + 2.518 * ch_rec
        + 1.191 * ch_inv
        + 1.979 * soft_assets
        + 0.171 * ch_cs
        - 0.932 * ch_roa
        + 1.029 * issue
    )
    prob = (
        1.0 / (1.0 + math.exp(-pv))
        if pv >= 0.0
        else math.exp(pv) / (1.0 + math.exp(pv))
    )
    return prob / 0.0037


def _build_quarterly_dechow_facts(
    issuer_id: str,
    *,
    years: tuple[int, ...] = (2021, 2022, 2023),
    overrides: dict[tuple[int, int, str], float] | None = None,
    omit_metrics: set[str] | None = None,
    extra_rows: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Build deterministic clean 3-year quarterly facts for exact Dechow F-Score testing."""
    ov = overrides or {}
    omit = omit_metrics or set()
    rows: list[dict[str, Any]] = []
    # Smooth baseline trajectories by year index (0, 1, 2)
    year_base = {
        2021: {
            "BS_TOTAL_ASSETS": 1_000.0 * BILLION,
            "BS_CASH_AND_EQUIVALENTS": 100.0 * BILLION,
            "BS_TOTAL_LIABILITIES": 500.0 * BILLION,
            "BS_CURRENT_ASSETS": 450.0 * BILLION,
            "BS_TRADE_RECEIVABLES_ST": 150.0 * BILLION,
            "BS_INVENTORIES": 120.0 * BILLION,
            "BS_FIXED_ASSETS": 300.0 * BILLION,
            "BS_ORDINARY_SHARES_CAPITAL": 300.0 * BILLION,
            "BS_LONG_TERM_BORROWINGS": 200.0 * BILLION,
            "IS_NET_REVENUE": 200.0 * BILLION,  # quarterly -> 800B TTM
            "IS_NET_INCOME": 20.0 * BILLION,  # quarterly -> 80B TTM
            "CF_EQUITY_ISSUANCE_PROCEEDS": 0.0,
            "CF_PROCEEDS_FROM_BORROWINGS": 0.0,
        },
        2022: {
            "BS_TOTAL_ASSETS": 1_100.0 * BILLION,
            "BS_CASH_AND_EQUIVALENTS": 110.0 * BILLION,
            "BS_TOTAL_LIABILITIES": 540.0 * BILLION,
            "BS_CURRENT_ASSETS": 500.0 * BILLION,
            "BS_TRADE_RECEIVABLES_ST": 170.0 * BILLION,
            "BS_INVENTORIES": 135.0 * BILLION,
            "BS_FIXED_ASSETS": 320.0 * BILLION,
            "BS_ORDINARY_SHARES_CAPITAL": 300.0 * BILLION,
            "BS_LONG_TERM_BORROWINGS": 200.0 * BILLION,
            "IS_NET_REVENUE": 225.0 * BILLION,  # quarterly -> 900B TTM
            "IS_NET_INCOME": 22.0 * BILLION,  # quarterly -> 88B TTM
            "CF_EQUITY_ISSUANCE_PROCEEDS": 0.0,
            "CF_PROCEEDS_FROM_BORROWINGS": 0.0,
        },
        2023: {
            "BS_TOTAL_ASSETS": 1_300.0 * BILLION,
            "BS_CASH_AND_EQUIVALENTS": 90.0 * BILLION,
            "BS_TOTAL_LIABILITIES": 610.0 * BILLION,
            "BS_CURRENT_ASSETS": 620.0 * BILLION,
            "BS_TRADE_RECEIVABLES_ST": 230.0 * BILLION,
            "BS_INVENTORIES": 180.0 * BILLION,
            "BS_FIXED_ASSETS": 310.0 * BILLION,
            "BS_ORDINARY_SHARES_CAPITAL": 300.0 * BILLION,
            "BS_LONG_TERM_BORROWINGS": 200.0 * BILLION,
            "IS_NET_REVENUE": 260.0 * BILLION,  # quarterly -> 1040B TTM
            "IS_NET_INCOME": 25.0 * BILLION,  # quarterly -> 100B TTM
            "CF_EQUITY_ISSUANCE_PROCEEDS": 0.0,
            "CF_PROCEEDS_FROM_BORROWINGS": 0.0,
        },
    }
    for yr in years:
        base = year_base[yr]
        for q in (1, 2, 3, 4):
            _, q_end = _q_dates(yr, q)
            avail = q_end + timedelta(days=25)
            for metric, default_val in base.items():
                if metric in omit:
                    continue
                val = ov.get((yr, q, metric), default_val)
                rows.append(
                    _fact_row(
                        issuer_id,
                        metric,
                        val,
                        period_type="QUARTER",
                        fiscal_year=yr,
                        fiscal_quarter=q,
                        effective_available_at=avail,
                        filing_id=f"{issuer_id}_{yr}Q{q}_{metric}",
                    )
                )
    if extra_rows:
        rows.extend(extra_rows)
    return rows


def test_q4_audit_downward_gap_exact_math_and_strict_pit_visibility() -> None:
    """Verify exact Q4 downward audit gap, strict ann_avail <= a_t lag, clamping, derived Q4 exclusion, and tiny_floor."""
    assert FORENSIC_PROXY_FEATURES == (
        "q4_audit_ni_downward_gap_to_assets",
        "dechow_f_score_proxy",
    )
    assert MIN_AVG_ASSETS_VND == pytest.approx(1_000_000_000.0)
    assert MIN_CASH_SALES_DENOM_VND == pytest.approx(1_000_000_000.0)

    rows: list[dict[str, Any]] = []

    # --- Company A: PLAN_05 canonical example ---
    # 4Q NI sum = 10 + 12 + 13 + 15 = +50B; ANNUAL NI = +10B; assets = 500B (single year)
    # annual_avail = 2023-03-30 -> at a_t = 2023-04-20 => (50 - 10) / 500 = 0.08
    # at a_t = 2023-01-25 (BEFORE 2023-03-30) => None (strictly invisible!)
    for q, ni_val, av in (
        (1, 10.0 * BILLION, date(2022, 4, 25)),
        (2, 12.0 * BILLION, date(2022, 7, 25)),
        (3, 13.0 * BILLION, date(2022, 10, 25)),
        (4, 15.0 * BILLION, date(2023, 1, 25)),
    ):
        rows.append(
            _fact_row(
                "VN_A",
                "IS_NET_INCOME",
                ni_val,
                period_type="QUARTER",
                fiscal_year=2022,
                fiscal_quarter=q,
                effective_available_at=av,
                filing_id=f"A_2022Q{q}",
            )
        )
    rows.append(
        _fact_row(
            "VN_A",
            "IS_NET_INCOME",
            10.0 * BILLION,
            period_type="ANNUAL",
            fiscal_year=2022,
            effective_available_at=date(2023, 3, 30),
            filing_id="A_2022FY",
        )
    )
    rows.append(
        _fact_row(
            "VN_A",
            "BS_TOTAL_ASSETS",
            500.0 * BILLION,
            period_type="ANNUAL",
            fiscal_year=2022,
            effective_available_at=date(2023, 3, 30),
            filing_id="A_2022FY_BS",
        )
    )

    # --- Company B: FY2021 fallback before FY2022 annual + 2-year avg_assets + FY2022 restatement + post-audit Q4 ---
    # FY2021: sum_4Q = 30B, ANNUAL = 20B, assets_2021 = 400B -> gap = 10 / 400 = 0.025
    for q in (1, 2, 3, 4):
        _, q_end = _q_dates(2021, q)
        rows.append(
            _fact_row(
                "VN_B",
                "IS_NET_INCOME",
                7.5 * BILLION,
                period_type="QUARTER",
                fiscal_year=2021,
                fiscal_quarter=q,
                effective_available_at=q_end + timedelta(days=25),
                filing_id=f"B_2021Q{q}",
            )
        )
    rows.append(
        _fact_row(
            "VN_B",
            "IS_NET_INCOME",
            20.0 * BILLION,
            period_type="ANNUAL",
            fiscal_year=2021,
            effective_available_at=date(2022, 3, 30),
            filing_id="B_2021FY",
        )
    )
    rows.append(
        _fact_row(
            "VN_B",
            "BS_TOTAL_ASSETS",
            400.0 * BILLION,
            period_type="ANNUAL",
            fiscal_year=2021,
            effective_available_at=date(2022, 3, 30),
            filing_id="B_2021FY_BS",
        )
    )
    # FY2022: pre-audit 4Q sum = 60B, rev1 ANNUAL = 10B (avail 2023-03-30), assets_2022 = 600B
    # avg_assets = 0.5*(400 + 600) = 500B -> rev1 gap = (60 - 10) / 500 = 0.10
    # rev2 ANNUAL = 0B (avail 2023-08-15) -> rev2 gap = (60 - 0) / 500 = 0.12
    # Also post-audit Q4 (avail 2023-04-01, audit_status="AUDITED", NI=-35B) must NEVER replace pre-audit Q4!
    for q in (1, 2, 3, 4):
        _, q_end = _q_dates(2022, q)
        rows.append(
            _fact_row(
                "VN_B",
                "IS_NET_INCOME",
                15.0 * BILLION,
                period_type="QUARTER",
                fiscal_year=2022,
                fiscal_quarter=q,
                effective_available_at=q_end + timedelta(days=25),
                filing_id=f"B_2022Q{q}",
            )
        )
    rows.append(
        _fact_row(
            "VN_B",
            "IS_NET_INCOME",
            -35.0 * BILLION,
            period_type="QUARTER",
            fiscal_year=2022,
            fiscal_quarter=4,
            effective_available_at=date(2023, 4, 1),
            audit_status="AUDITED",
            revision_no=2,
            filing_id="B_2022Q4_POSTAUDIT",
        )
    )
    rows.append(
        _fact_row(
            "VN_B",
            "IS_NET_INCOME",
            10.0 * BILLION,
            period_type="ANNUAL",
            fiscal_year=2022,
            effective_available_at=date(2023, 3, 30),
            revision_no=1,
            filing_id="B_2022FY_R1",
        )
    )
    rows.append(
        _fact_row(
            "VN_B",
            "IS_NET_INCOME",
            0.0,
            period_type="ANNUAL",
            fiscal_year=2022,
            effective_available_at=date(2023, 8, 15),
            revision_no=2,
            filing_id="B_2022FY_R2",
        )
    )
    rows.append(
        _fact_row(
            "VN_B",
            "BS_TOTAL_ASSETS",
            600.0 * BILLION,
            period_type="ANNUAL",
            fiscal_year=2022,
            effective_available_at=date(2023, 3, 30),
            filing_id="B_2022FY_BS",
        )
    )

    # --- Company C: Upward audit revision (sum_4Q = +10B, ANNUAL = +50B) -> clamps cleanly to 0.0 ---
    # Also Company C2: sub-1-VND float64 rounding dust (0.05 VND) -> clamps cleanly to 0.0!
    for q in (1, 2, 3, 4):
        _, q_end = _q_dates(2022, q)
        rows.append(
            _fact_row(
                "VN_C",
                "IS_NET_INCOME",
                2.5 * BILLION,
                period_type="QUARTER",
                fiscal_year=2022,
                fiscal_quarter=q,
                effective_available_at=q_end + timedelta(days=25),
                filing_id=f"C_2022Q{q}",
            )
        )
        rows.append(
            _fact_row(
                "VN_C2",
                "IS_NET_INCOME",
                2.5 * BILLION + (0.05 if q == 4 else 0.0),
                period_type="QUARTER",
                fiscal_year=2022,
                fiscal_quarter=q,
                effective_available_at=q_end + timedelta(days=25),
                filing_id=f"C2_2022Q{q}",
            )
        )
    rows.append(
        _fact_row(
            "VN_C",
            "IS_NET_INCOME",
            50.0 * BILLION,
            period_type="ANNUAL",
            fiscal_year=2022,
            effective_available_at=date(2023, 3, 30),
            filing_id="C_2022FY",
        )
    )
    rows.append(
        _fact_row(
            "VN_C",
            "BS_TOTAL_ASSETS",
            500.0 * BILLION,
            period_type="ANNUAL",
            fiscal_year=2022,
            effective_available_at=date(2023, 3, 30),
            filing_id="C_2022FY_BS",
        )
    )
    rows.append(
        _fact_row(
            "VN_C2",
            "IS_NET_INCOME",
            10.0 * BILLION,
            period_type="ANNUAL",
            fiscal_year=2022,
            effective_available_at=date(2023, 3, 30),
            filing_id="C2_2022FY",
        )
    )
    rows.append(
        _fact_row(
            "VN_C2",
            "BS_TOTAL_ASSETS",
            500.0 * BILLION,
            period_type="ANNUAL",
            fiscal_year=2022,
            effective_available_at=date(2023, 3, 30),
            filing_id="C2_2022FY_BS",
        )
    )

    # --- Company D: DERIVED_ANNUAL_MINUS_9M_AUDITED_MIX Q4 -> MUST NOT fabricate fake 0.0 -> None ---
    for q, drv in (
        (1, "REPORTED_DIRECTLY"),
        (2, "REPORTED_DIRECTLY"),
        (3, "REPORTED_DIRECTLY"),
        (4, "DERIVED_ANNUAL_MINUS_9M_AUDITED_MIX"),
    ):
        _, q_end = _q_dates(2022, q)
        rows.append(
            _fact_row(
                "VN_D",
                "IS_NET_INCOME",
                10.0 * BILLION,
                period_type="QUARTER",
                fiscal_year=2022,
                fiscal_quarter=q,
                effective_available_at=q_end + timedelta(days=25),
                derivation_method=drv,
                filing_id=f"D_2022Q{q}",
            )
        )
    rows.append(
        _fact_row(
            "VN_D",
            "IS_NET_INCOME",
            40.0 * BILLION,
            period_type="ANNUAL",
            fiscal_year=2022,
            effective_available_at=date(2023, 3, 30),
            filing_id="D_2022FY",
        )
    )
    rows.append(
        _fact_row(
            "VN_D",
            "BS_TOTAL_ASSETS",
            500.0 * BILLION,
            period_type="ANNUAL",
            fiscal_year=2022,
            effective_available_at=date(2023, 3, 30),
            filing_id="D_2022FY_BS",
        )
    )

    # --- Company E: Tiny assets (< 1B VND) -> None ---
    for q in (1, 2, 3, 4):
        _, q_end = _q_dates(2022, q)
        rows.append(
            _fact_row(
                "VN_E",
                "IS_NET_INCOME",
                100_000_000.0,
                period_type="QUARTER",
                fiscal_year=2022,
                fiscal_quarter=q,
                effective_available_at=q_end + timedelta(days=25),
                filing_id=f"E_2022Q{q}",
            )
        )
    rows.append(
        _fact_row(
            "VN_E",
            "IS_NET_INCOME",
            50_000_000.0,
            period_type="ANNUAL",
            fiscal_year=2022,
            effective_available_at=date(2023, 3, 30),
            filing_id="E_2022FY",
        )
    )
    rows.append(
        _fact_row(
            "VN_E",
            "BS_TOTAL_ASSETS",
            500_000_000.0,  # 0.5B < 1B tiny floor
            period_type="ANNUAL",
            fiscal_year=2022,
            effective_available_at=date(2023, 3, 30),
            filing_id="E_2022FY_BS",
        )
    )

    # --- Company F: Cross-provider coalescing (fhsc beats vietcap_iq) ---
    for q in (1, 2, 3):
        _, q_end = _q_dates(2022, q)
        rows.append(
            _fact_row(
                "VN_F",
                "IS_NET_INCOME",
                10.0 * BILLION,
                period_type="QUARTER",
                fiscal_year=2022,
                fiscal_quarter=q,
                effective_available_at=q_end + timedelta(days=20),
                source_provider="fhsc",
                filing_id=f"F_2022Q{q}",
            )
        )
    # Q4 from fhsc (20B, earlier) vs vietcap_iq (999B, later but lower priority) -> fhsc wins -> sum=50B
    rows.append(
        _fact_row(
            "VN_F",
            "IS_NET_INCOME",
            20.0 * BILLION,
            period_type="QUARTER",
            fiscal_year=2022,
            fiscal_quarter=4,
            effective_available_at=date(2023, 1, 20),
            source_provider="fhsc",
            filing_id="F_2022Q4_FHSC",
        )
    )
    rows.append(
        _fact_row(
            "VN_F",
            "IS_NET_INCOME",
            999.0 * BILLION,
            period_type="QUARTER",
            fiscal_year=2022,
            fiscal_quarter=4,
            effective_available_at=date(2023, 2, 10),
            source_provider="vietcap_iq",
            filing_id="F_2022Q4_VCI",
        )
    )
    rows.append(
        _fact_row(
            "VN_F",
            "IS_NET_INCOME",
            10.0 * BILLION,
            period_type="ANNUAL",
            fiscal_year=2022,
            effective_available_at=date(2023, 3, 30),
            source_provider="fhsc",
            filing_id="F_2022FY",
        )
    )
    rows.append(
        _fact_row(
            "VN_F",
            "BS_TOTAL_ASSETS",
            500.0 * BILLION,
            period_type="ANNUAL",
            fiscal_year=2022,
            effective_available_at=date(2023, 3, 30),
            source_provider="fhsc",
            filing_id="F_2022FY_BS",
        )
    )

    periods = pl.DataFrame(
        [
            # A0: BEFORE annual avail -> None
            (
                "VN_A",
                "CONSOLIDATED",
                "QUARTER",
                date(2022, 12, 31),
                date(2023, 1, 25),
                "VAS_TT200_2014",
            ),
            # A1: AFTER annual avail (2023-Q1) -> 0.08
            (
                "VN_A",
                "CONSOLIDATED",
                "QUARTER",
                date(2023, 3, 31),
                date(2023, 4, 20),
                "VAS_TT200_2014",
            ),
            # A2: Late Q4 filed AFTER annual avail -> 0.08 (still causal)
            (
                "VN_A",
                "CONSOLIDATED",
                "QUARTER",
                date(2022, 12, 31),
                date(2023, 4, 20),
                "VAS_TT200_2014",
            ),
            # A3: Stale (> 540d after 2023-03-30) -> None
            (
                "VN_A",
                "CONSOLIDATED",
                "QUARTER",
                date(2024, 9, 30),
                date(2024, 10, 30),
                "VAS_TT200_2014",
            ),
            # B0: BEFORE FY2022 annual avail -> falls back strictly to FY2021 (0.025)
            (
                "VN_B",
                "CONSOLIDATED",
                "QUARTER",
                date(2022, 12, 31),
                date(2023, 1, 25),
                "VAS_TT200_2014",
            ),
            # B1: AFTER FY2022 rev1, BEFORE rev2 -> 0.10
            (
                "VN_B",
                "CONSOLIDATED",
                "QUARTER",
                date(2023, 3, 31),
                date(2023, 4, 20),
                "VAS_TT200_2014",
            ),
            # B2: AFTER FY2022 rev2 -> 0.12
            (
                "VN_B",
                "CONSOLIDATED",
                "QUARTER",
                date(2023, 9, 30),
                date(2023, 10, 20),
                "VAS_TT200_2014",
            ),
            # C0: Upward revision -> 0.0
            (
                "VN_C",
                "CONSOLIDATED",
                "QUARTER",
                date(2023, 3, 31),
                date(2023, 4, 20),
                "VAS_TT200_2014",
            ),
            # C2: Sub-1-VND rounding dust -> 0.0
            (
                "VN_C2",
                "CONSOLIDATED",
                "QUARTER",
                date(2023, 3, 31),
                date(2023, 4, 20),
                "VAS_TT200_2014",
            ),
            # D0: Derived Q4 excluded -> None
            (
                "VN_D",
                "CONSOLIDATED",
                "QUARTER",
                date(2023, 3, 31),
                date(2023, 4, 20),
                "VAS_TT200_2014",
            ),
            # E0: Tiny assets -> None
            (
                "VN_E",
                "CONSOLIDATED",
                "QUARTER",
                date(2023, 3, 31),
                date(2023, 4, 20),
                "VAS_TT200_2014",
            ),
            # F0: Cross-provider fhsc wins -> 0.08
            (
                "VN_F",
                "CONSOLIDATED",
                "QUARTER",
                date(2023, 3, 31),
                date(2023, 4, 20),
                "VAS_TT200_2014",
            ),
        ],
        schema={
            "issuer_id": pl.String,
            "statement_scope": pl.String,
            "period_type": pl.String,
            "period_end_date": pl.Date,
            "_period_available_at": pl.Date,
            "taxonomy_version": pl.String,
        },
        orient="row",
    )

    out = attach_pit_q4_audit_adjustment_and_fscore(periods, _facts_df(rows))
    gaps = out["q4_audit_ni_downward_gap_to_assets"].to_list()

    assert gaps[0] is None
    assert gaps[1] == pytest.approx(0.08, rel=1e-12)
    assert gaps[2] == pytest.approx(0.08, rel=1e-12)
    assert gaps[3] is None
    assert gaps[4] == pytest.approx(0.025, rel=1e-12)
    assert gaps[5] == pytest.approx(0.10, rel=1e-12)
    assert gaps[6] == pytest.approx(0.12, rel=1e-12)
    assert gaps[7] == pytest.approx(0.0, abs=1e-15)
    assert gaps[8] == pytest.approx(0.0, abs=1e-15)
    assert gaps[9] is None
    assert gaps[10] is None
    assert gaps[11] == pytest.approx(0.08, rel=1e-12)


def test_dechow_f_score_proxy_exact_model1_formula_and_monotonicity() -> None:
    """Verify exact Dechow (2011) Model 1 output to 1e-9, component monotonicity, fallbacks, and zero restatement lookahead."""
    assert DECHOW_UNCONDITIONAL_PROB == pytest.approx(0.0037)
    assert DECHOW_MODEL1_COEFFS == {
        "intercept": -7.893,
        "rsst_acc": 0.790,
        "ch_rec": 2.518,
        "ch_inv": 1.191,
        "soft_assets": 1.979,
        "ch_cs": 0.171,
        "ch_roa": -0.932,
        "issue": 1.029,
    }

    # --- 1. Exact 3-year (t-8, t-4, t) hand calculation on 2023-Q4 ---
    base_rows = _build_quarterly_dechow_facts("VN_BASE")
    target_period = pl.DataFrame(
        [
            (
                "VN_BASE",
                "CONSOLIDATED",
                "QUARTER",
                date(2023, 12, 31),
                date(2024, 1, 25),
            ),
            # Also 2022-Q4 (no t-8 available -> tests t-8 fallback cleanly!)
            (
                "VN_BASE",
                "CONSOLIDATED",
                "QUARTER",
                date(2022, 12, 31),
                date(2023, 1, 25),
            ),
        ],
        schema={
            "issuer_id": pl.String,
            "statement_scope": pl.String,
            "period_type": pl.String,
            "period_end_date": pl.Date,
            "_period_available_at": pl.Date,
        },
        orient="row",
    )

    out_base = attach_pit_q4_audit_adjustment_and_fscore(
        target_period, _facts_df(base_rows)
    )
    f_2023 = out_base["dechow_f_score_proxy"][0]
    f_2022 = out_base["dechow_f_score_proxy"][1]

    # Hand-verify 2023-Q4 (with full t-8 = 2021-Q4, t-4 = 2022-Q4, t = 2023-Q4):
    avg_a_23 = 0.5 * (1300.0 + 1100.0) * BILLION  # 1200B
    avg_a_22 = 0.5 * (1100.0 + 1000.0) * BILLION  # 1050B
    rsst_23 = ((1300.0 - 90.0 - 610.0) - (1100.0 - 110.0 - 540.0)) * BILLION / avg_a_23
    ch_rec_23 = (230.0 - 170.0) * BILLION / avg_a_23
    ch_inv_23 = (180.0 - 135.0) * BILLION / avg_a_23
    soft_23 = (1300.0 - 310.0 - 90.0) / 1300.0
    cs_23 = (1040.0 - (230.0 - 170.0)) * BILLION  # 980B
    cs_22 = (900.0 - (170.0 - 150.0)) * BILLION  # 880B
    ch_cs_23 = (cs_23 - cs_22) / abs(cs_22)
    ch_roa_23 = (100.0 * BILLION / avg_a_23) - (88.0 * BILLION / avg_a_22)
    expected_2023 = _dechow_manual(
        rsst_acc=rsst_23,
        ch_rec=ch_rec_23,
        ch_inv=ch_inv_23,
        soft_assets=soft_23,
        ch_cs=ch_cs_23,
        ch_roa=ch_roa_23,
        issue=0.0,
    )
    assert f_2023 == pytest.approx(expected_2023, rel=1e-9, abs=1e-12)

    # Hand-verify 2022-Q4 (t-8 unavailable -> cash_sales_{t-4}=rev_ttm_{t-4}=800B, avg_assets_{t-4}=assets_{t-4}=1000B):
    rsst_22 = ((1100.0 - 110.0 - 540.0) - (1000.0 - 100.0 - 500.0)) * BILLION / avg_a_22
    ch_rec_22 = (170.0 - 150.0) * BILLION / avg_a_22
    ch_inv_22 = (135.0 - 120.0) * BILLION / avg_a_22
    soft_22 = (1100.0 - 320.0 - 110.0) / 1100.0
    cs_22_fb = (900.0 - (170.0 - 150.0)) * BILLION  # 880B
    cs_21_fb = 800.0 * BILLION
    ch_cs_22 = (cs_22_fb - cs_21_fb) / abs(cs_21_fb)
    ch_roa_22 = (88.0 * BILLION / avg_a_22) - (80.0 * BILLION / (1000.0 * BILLION))
    expected_2022 = _dechow_manual(
        rsst_acc=rsst_22,
        ch_rec=ch_rec_22,
        ch_inv=ch_inv_22,
        soft_assets=soft_22,
        ch_cs=ch_cs_22,
        ch_roa=ch_roa_22,
        issue=0.0,
    )
    assert f_2022 == pytest.approx(expected_2022, rel=1e-9, abs=1e-12)

    # --- 2. Strict zero lookahead from post-a_t restatements (t, t-4, and TTM quarter) ---
    leaked_rows = list(base_rows) + [
        # Restatement of 2023-Q4 receivables 1 day AFTER a_t = 2024-01-25
        _fact_row(
            "VN_BASE",
            "BS_TRADE_RECEIVABLES_ST",
            999.0 * BILLION,
            period_type="QUARTER",
            fiscal_year=2023,
            fiscal_quarter=4,
            effective_available_at=date(2024, 1, 26),
            revision_no=2,
            filing_id="LEAK_REC",
        ),
        # Restatement of t-4 (2022-Q4) liabilities AFTER a_t
        _fact_row(
            "VN_BASE",
            "BS_TOTAL_LIABILITIES",
            50.0 * BILLION,
            period_type="QUARTER",
            fiscal_year=2022,
            fiscal_quarter=4,
            effective_available_at=date(2024, 2, 1),
            revision_no=2,
            filing_id="LEAK_LIAB",
        ),
        # Restatement of 2023-Q2 net income AFTER a_t
        _fact_row(
            "VN_BASE",
            "IS_NET_INCOME",
            -500.0 * BILLION,
            period_type="QUARTER",
            fiscal_year=2023,
            fiscal_quarter=2,
            effective_available_at=date(2024, 3, 15),
            revision_no=2,
            filing_id="LEAK_NI",
        ),
    ]
    out_with_post_restatements = attach_pit_q4_audit_adjustment_and_fscore(
        target_period, _facts_df(leaked_rows), as_of=date(2025, 12, 31)
    )
    assert out_with_post_restatements["dechow_f_score_proxy"][0] == f_2023
    assert out_with_post_restatements["dechow_f_score_proxy"][1] == f_2022

    # --- 3. Directional monotonicity for RSST, ch_rec, soft_assets, ch_roa, and all 4 ISSUE triggers ---
    single_p = target_period.head(1)

    def _eval_with(
        overrides: dict[tuple[int, int, str], float] | None = None,
        omit: set[str] | None = None,
    ) -> float | None:
        r = _build_quarterly_dechow_facts(
            "VN_BASE", overrides=overrides, omit_metrics=omit
        )
        res = attach_pit_q4_audit_adjustment_and_fscore(single_p, _facts_df(r))
        val = res["dechow_f_score_proxy"][0]
        return float(val) if val is not None else None

    # Higher rsst_acc (lower liabilities_t) -> strictly higher F-Score
    f_high_rsst = _eval_with({(2023, 4, "BS_TOTAL_LIABILITIES"): 450.0 * BILLION})
    assert f_high_rsst is not None and f_high_rsst > f_2023

    # Higher ch_rec (higher rec_t) -> strictly higher F-Score (2.518 >> 0.171 offset)
    f_high_rec = _eval_with({(2023, 4, "BS_TRADE_RECEIVABLES_ST"): 350.0 * BILLION})
    assert f_high_rec is not None and f_high_rec > f_2023

    # Higher soft_assets (lower ppe_t) -> strictly higher F-Score
    f_high_soft = _eval_with({(2023, 4, "BS_FIXED_ASSETS"): 50.0 * BILLION})
    assert f_high_soft is not None and f_high_soft > f_2023

    # Higher ch_roa (higher ni_t) -> strictly LOWER F-Score (coeff = -0.932)
    f_high_roa = _eval_with({(2023, 4, "IS_NET_INCOME"): 125.0 * BILLION})
    assert f_high_roa is not None and f_high_roa < f_2023

    # All 3 Ruling R17 ISSUE = 1 triggers strictly increase F-Score by exact exp(1.029) ratio in odds,
    # whereas VAS B03-DN Code 33 (CF_PROCEEDS_FROM_BORROWINGS) ST working-capital rollover keeps issue = 0.0!
    for trigger_ov in (
        {(2023, 4, "BS_ORDINARY_SHARES_CAPITAL"): 305.0 * BILLION},
        {(2023, 4, "CF_EQUITY_ISSUANCE_PROCEEDS"): 10.0 * BILLION},
        {(2023, 4, "BS_LONG_TERM_BORROWINGS"): 220.0 * BILLION},
    ):
        f_iss = _eval_with(trigger_ov)
        assert f_iss is not None and f_iss > f_2023
        expected_iss = _dechow_manual(
            rsst_acc=rsst_23,
            ch_rec=ch_rec_23,
            ch_inv=ch_inv_23,
            soft_assets=soft_23,
            ch_cs=ch_cs_23,
            ch_roa=ch_roa_23,
            issue=1.0,
        )
        assert f_iss == pytest.approx(expected_iss, rel=1e-9, abs=1e-12)

    f_st_rollover = _eval_with(
        {(2023, 4, "CF_PROCEEDS_FROM_BORROWINGS"): 500.0 * BILLION}
    )
    assert f_st_rollover == pytest.approx(f_2023, rel=1e-12, abs=1e-15)

    # --- 4. Service-company inventory fallback & ch_cs clip + tiny floor ---
    f_service = _eval_with(omit={"BS_INVENTORIES"})
    assert f_service is not None and math.isfinite(f_service) and f_service > 0.0
    # Missing BOTH BS_INVENTORIES and BS_CURRENT_ASSETS -> None
    assert _eval_with(omit={"BS_INVENTORIES", "BS_CURRENT_ASSETS"}) is None

    # Huge cash sales jump -> ch_cs clipped to +5.0 exactly
    f_clipped = _eval_with({(2023, 4, "IS_NET_REVENUE"): 20_000.0 * BILLION})
    expected_clipped = _dechow_manual(
        rsst_acc=rsst_23,
        ch_rec=ch_rec_23,
        ch_inv=ch_inv_23,
        soft_assets=soft_23,
        ch_cs=5.0,
        ch_roa=ch_roa_23,
        issue=0.0,
    )
    assert f_clipped == pytest.approx(expected_clipped, rel=1e-9, abs=1e-12)

    # Tiny cash_sales_{t-4} (< 1B VND) -> None
    tiny_cs_ov = {
        (2022, 1, "IS_NET_REVENUE"): 5.0 * BILLION,
        (2022, 2, "IS_NET_REVENUE"): 5.0 * BILLION,
        (2022, 3, "IS_NET_REVENUE"): 5.0 * BILLION,
        (2022, 4, "IS_NET_REVENUE"): 5.0 * BILLION,
        # rev_ttm_22 = 20B; rec_22 - rec_21 = 170B - 150B = 20B -> cash_sales_22 = 0 < 1B!
    }
    assert _eval_with(tiny_cs_ov) is None


def test_forensic_proxies_edge_cases_and_fail_closed() -> None:
    """Verify fail-closed guards, censoring, idempotency, row-order preservation, 0 NaN/inf, and E2E pipeline wiring."""
    base_rows = _build_quarterly_dechow_facts("VN_E1")
    facts = _facts_df(base_rows)

    valid_periods = pl.DataFrame(
        [
            (
                "VN_E1",
                "CONSOLIDATED",
                "QUARTER",
                date(2023, 12, 31),
                date(2024, 1, 25),
                "keep_b",
            ),
            (
                "VN_E1",
                "CONSOLIDATED",
                "QUARTER",
                date(2022, 12, 31),
                date(2023, 1, 25),
                "keep_a",
            ),
        ],
        schema={
            "issuer_id": pl.String,
            "statement_scope": pl.String,
            "period_type": pl.String,
            "period_end_date": pl.Date,
            "_period_available_at": pl.Date,
            "caller_tag": pl.String,
        },
        orient="row",
    )

    # 1. Fail-closed post-distress_target guard
    with pytest.raises(ContractViolationError, match="distress_target"):
        attach_pit_q4_audit_adjustment_and_fscore(
            valid_periods.with_columns(
                pl.lit(0, dtype=pl.Int8).alias("distress_target")
            ),
            facts,
        )

    # 2. Fail-closed missing required columns & negative statutory_delay_days
    with pytest.raises(ContractViolationError):
        attach_pit_q4_audit_adjustment_and_fscore(
            valid_periods.drop("_period_available_at"), facts
        )
    with pytest.raises(ContractViolationError):
        attach_pit_q4_audit_adjustment_and_fscore(
            valid_periods, facts.drop("effective_available_at")
        )
    with pytest.raises(ContractViolationError):
        attach_pit_q4_audit_adjustment_and_fscore(
            valid_periods, facts, statutory_delay_days=-1
        )

    # 3. Empty periods & empty facts return exact Float64 columns cleanly
    empty_out = attach_pit_q4_audit_adjustment_and_fscore(valid_periods.head(0), facts)
    assert empty_out.height == 0
    for feat in FORENSIC_PROXY_FEATURES:
        assert feat in empty_out.columns
        assert empty_out.schema[feat] == pl.Float64

    empty_facts_out = attach_pit_q4_audit_adjustment_and_fscore(
        valid_periods, facts.head(0)
    )
    assert empty_facts_out.height == 2
    for feat in FORENSIC_PROXY_FEATURES:
        assert empty_facts_out[feat].null_count() == 2

    # 4. Idempotency & row-order preservation
    once = attach_pit_q4_audit_adjustment_and_fscore(valid_periods, facts)
    twice = attach_pit_q4_audit_adjustment_and_fscore(once, facts)
    assert_frame_equal(once, twice)
    assert once["caller_tag"].to_list() == ["keep_b", "keep_a"]

    # 5. as_of censoring hides 2023-Q4 facts (avail 2024-01-25) when as_of = 2023-12-31
    censored = attach_pit_q4_audit_adjustment_and_fscore(
        valid_periods, facts, as_of=date(2023, 12, 31)
    )
    assert censored["dechow_f_score_proxy"][0] is None
    assert censored["dechow_f_score_proxy"][1] is not None

    # 6. Extreme / corrupt inputs -> 0 NaN and 0 +/-inf
    extreme_rows = _build_quarterly_dechow_facts(
        "VN_EXT",
        overrides={
            (2023, 4, "BS_TOTAL_ASSETS"): 1e18,
            (2023, 4, "BS_TOTAL_LIABILITIES"): 1e15,
            (2023, 4, "BS_INVENTORIES"): -10.0 * BILLION,  # negative inventory -> None
        },
    ) + _build_quarterly_dechow_facts(
        "VN_HUGE",
        overrides={
            (2023, 4, "BS_TOTAL_ASSETS"): 1e16,
            (2023, 4, "BS_CASH_AND_EQUIVALENTS"): 0.0,
            (2023, 4, "BS_TOTAL_LIABILITIES"): 0.0,
            (2023, 4, "BS_TRADE_RECEIVABLES_ST"): 9e15,
            (2023, 4, "BS_INVENTORIES"): 9e15,
            (2023, 4, "IS_NET_INCOME"): -5e15,
        },
    )
    ext_periods = pl.DataFrame(
        [
            (
                "VN_EXT",
                "CONSOLIDATED",
                "QUARTER",
                date(2023, 12, 31),
                date(2024, 1, 25),
            ),
            (
                "VN_HUGE",
                "CONSOLIDATED",
                "QUARTER",
                date(2023, 12, 31),
                date(2024, 1, 25),
            ),
        ],
        schema={
            "issuer_id": pl.String,
            "statement_scope": pl.String,
            "period_type": pl.String,
            "period_end_date": pl.Date,
            "_period_available_at": pl.Date,
        },
        orient="row",
    )
    ext_out = attach_pit_q4_audit_adjustment_and_fscore(
        ext_periods, _facts_df(extreme_rows)
    )
    for feat in FORENSIC_PROXY_FEATURES:
        arr = ext_out[feat].drop_nulls().to_numpy()
        assert np.all(np.isfinite(arr))
    assert ext_out["dechow_f_score_proxy"][0] is None  # negative inventory rejected
    assert ext_out["dechow_f_score_proxy"][1] is not None
    assert ext_out["dechow_f_score_proxy"][1] > 0.0


def test_forensic_proxies_e2e_temporal_split_merton_parity_and_training() -> None:
    """Verify E2E build_pit_two_way_split(..., include_forensic_proxies=True), Merton parity, WF auto-enable, train_distress_model, and eval report."""
    # Build a realistic 16-issuer multi-year corporate panel (2018-2024) so train_distress_model
    # and run_expanding_walk_forward_evaluation run cleanly with real XGBoost + Logit + AltmanZ.
    n_issuers = 16
    issuer_ids = [f"VN_F{i:02d}" for i in range(n_issuers)]
    issuers = pl.DataFrame(
        {
            "issuer_id": issuer_ids,
            "ticker": [f"F{i:02d}" for i in range(n_issuers)],
            "accounting_regime": ["CORPORATE"] * n_issuers,
            "exchange": ["HOSE"] * n_issuers,
            "industry_snapshot_date": [date(2026, 11, 19)] * n_issuers,
        }
    )

    fact_rows: list[dict[str, Any]] = []
    for idx, iss in enumerate(issuer_ids):
        distressed = (
            idx < 7
        )  # 7 distressed issuers across 2020..2024 for inner Purged Temporal OOF
        scale = (1.0 + 0.25 * idx) * BILLION
        for yr in range(2018, 2025):
            stress = 0.45 if (distressed and yr >= 2020) else 1.0
            for q in (1, 2, 3, 4):
                _, q_end = _q_dates(yr, q)
                # Deliberately make Q4 2023 fall on a Saturday (2024-01-27) to test Merton weekend-shift parity!
                avail = (
                    date(2024, 1, 27)
                    if (yr == 2023 and q == 4)
                    else q_end + timedelta(days=25)
                )
                assets = 1000.0 * scale
                liab = (780.0 if distressed else 420.0) * scale
                equity = assets - liab
                ca = (300.0 if distressed else 520.0) * scale
                cl = (360.0 if distressed else 240.0) * scale
                cash = (40.0 if distressed else 140.0) * scale
                rec = (140.0 + 10.0 * (yr - 2019)) * scale
                inv = (100.0 + 5.0 * (yr - 2019)) * scale
                ppe = 300.0 * scale
                st_debt = (200.0 if distressed else 80.0) * scale
                lt_debt = (220.0 if distressed else 140.0) * scale
                rev = (180.0 * stress + 5.0 * q) * scale
                cogs = -120.0 * stress * scale
                gp = rev + cogs
                ebt = (-12.0 if (distressed and yr >= 2021) else 25.0) * scale
                interest = (15.0 if distressed else 4.0) * scale
                ni = ebt * 0.8
                cfo = (-5.0 if (distressed and yr >= 2021) else 22.0) * scale
                capex = -8.0 * scale
                dep = 10.0 * scale
                q_metrics = {
                    "BS_TOTAL_ASSETS": assets,
                    "BS_TOTAL_EQUITY": equity,
                    "BS_TOTAL_LIABILITIES": liab,
                    "BS_CURRENT_ASSETS": ca,
                    "BS_CURRENT_LIABILITIES": cl,
                    "BS_CASH_AND_EQUIVALENTS": cash,
                    "BS_TRADE_RECEIVABLES_ST": rec,
                    "BS_SHORT_TERM_RECEIVABLES": rec,
                    "BS_INVENTORIES": inv,
                    "BS_TRADE_PAYABLES_ST": 90.0 * scale,
                    "BS_FIXED_ASSETS": ppe,
                    "BS_TANGIBLE_FIXED_ASSETS": ppe,
                    "BS_SHORT_TERM_BORROWINGS": st_debt,
                    "BS_LONG_TERM_BORROWINGS": lt_debt,
                    "BS_ORDINARY_SHARES_CAPITAL": 250.0 * scale,
                    "BS_RETAINED_EARNINGS": (20.0 if not distressed else -80.0) * scale,
                    "IS_NET_REVENUE": rev,
                    "IS_COST_OF_GOODS_SOLD": cogs,
                    "IS_GROSS_PROFIT": gp,
                    "IS_OPERATING_PROFIT": ebt + interest,
                    "IS_PROFIT_BEFORE_TAX": ebt,
                    "IS_INTEREST_EXPENSE": interest,
                    "IS_CURRENT_INCOME_TAX": max(0.0, ebt * 0.2),
                    "IS_NET_INCOME": ni,
                    "IS_NET_INCOME_PARENT": ni,
                    "CF_OPERATING_CASH_FLOW": cfo,
                    "CF_CAPITAL_EXPENDITURE": capex,
                    "CF_DEPRECIATION_AMORTIZATION": dep,
                    "CF_EQUITY_ISSUANCE_PROCEEDS": 0.0,
                    "CF_PROCEEDS_FROM_BORROWINGS": (
                        15.0 * scale if distressed else 0.0
                    ),
                }
                for m_id, m_val in q_metrics.items():
                    fact_rows.append(
                        _fact_row(
                            iss,
                            m_id,
                            m_val,
                            period_type="QUARTER",
                            fiscal_year=yr,
                            fiscal_quarter=q,
                            effective_available_at=avail,
                            filing_id=f"{iss}_{yr}Q{q}_{m_id}",
                        )
                    )
            # Annual audited filing on next year Mar 30 (with downward audit adjustment for distressed firms)
            # Also put one annual on Monday 2024-01-29 (right between Saturday 2024-01-27 and Monday!)
            # to verify Merton weekend-shift cannot leak Monday's annual into Saturday's Q4!
            ann_avail = (
                date(2024, 1, 29) if (yr == 2023 and idx == 0) else date(yr + 1, 3, 30)
            )
            q_ni_sum = 4.0 * (
                (-12.0 if (distressed and yr >= 2021) else 25.0) * 0.8 * scale
            )
            # Distinct gap for VN_F00 FY2023 (0.15 vs FY2022 0.06) so any Saturday->Monday
            # Merton weekend-shift leak on 2023-Q4 (avail 2024-01-27 vs annual 2024-01-29) fails loudly!
            gap_amount = (
                150.0 * scale
                if (yr == 2023 and idx == 0)
                else (60.0 * scale if distressed else 0.0)
            )
            ann_ni = q_ni_sum - gap_amount
            fact_rows.append(
                _fact_row(
                    iss,
                    "IS_NET_INCOME",
                    ann_ni,
                    period_type="ANNUAL",
                    fiscal_year=yr,
                    effective_available_at=ann_avail,
                    filing_id=f"{iss}_{yr}FY_NI",
                )
            )
            fact_rows.append(
                _fact_row(
                    iss,
                    "BS_TOTAL_ASSETS",
                    1000.0 * scale,
                    period_type="ANNUAL",
                    fiscal_year=yr,
                    effective_available_at=ann_avail,
                    filing_id=f"{iss}_{yr}FY_BS",
                )
            )

    facts = _facts_df(fact_rows)
    # Regulatory events for 7 distressed issuers spread across 2021..2024 so inner Purged Temporal OOF
    # has >= 2 unique positive issuers before validation windows and test 2024 has positives too.
    reg_events = pl.DataFrame(
        [
            (
                "VN_F00",
                "F00",
                date(2024, 5, 15),
                "CONTROL",
                "FIRST_ENTRY",
                None,
                "vietcap_iq",
                "https://example.com/0",
                "h0",
                "s0",
            ),
            (
                "VN_F01",
                "F01",
                date(2021, 5, 15),
                "CONTROL",
                "FIRST_ENTRY",
                None,
                "vietcap_iq",
                "https://example.com/1",
                "h1",
                "s1",
            ),
            (
                "VN_F02",
                "F02",
                date(2021, 9, 15),
                "CONTROL",
                "FIRST_ENTRY",
                None,
                "vietcap_iq",
                "https://example.com/2",
                "h2",
                "s2",
            ),
            (
                "VN_F03",
                "F03",
                date(2022, 6, 15),
                "CONTROL",
                "FIRST_ENTRY",
                None,
                "vietcap_iq",
                "https://example.com/3",
                "h3",
                "s3",
            ),
            (
                "VN_F04",
                "F04",
                date(2022, 10, 15),
                "CONTROL",
                "FIRST_ENTRY",
                None,
                "vietcap_iq",
                "https://example.com/4",
                "h4",
                "s4",
            ),
            (
                "VN_F05",
                "F05",
                date(2023, 6, 15),
                "CONTROL",
                "FIRST_ENTRY",
                None,
                "vietcap_iq",
                "https://example.com/5",
                "h5",
                "s5",
            ),
            (
                "VN_F06",
                "F06",
                date(2024, 8, 15),
                "TRADING_RESTRICTION",
                "FIRST_ENTRY",
                None,
                "vietcap_iq",
                "https://example.com/6",
                "h6",
                "s6",
            ),
        ],
        schema={
            "issuer_id": pl.String,
            "ticker": pl.String,
            "event_date": pl.Date,
            "event_type": pl.String,
            "event_stage": pl.String,
            "resolution_date": pl.Date,
            "source_provider": pl.String,
            "source_url": pl.String,
            "raw_headline": pl.String,
            "payload_sha256": pl.String,
        },
        orient="row",
    )

    as_of = date(2025, 12, 31)
    # 1. build_pit_two_way_split(..., include_forensic_proxies=True) + train_distress_model (25 features)
    split = build_pit_two_way_split(
        facts,
        issuers,
        test_start=date(2024, 1, 1),
        test_end=date(2025, 1, 1),
        as_of=as_of,
        require_exact_filing=True,
        regulatory_events=reg_events,
        include_forensic_proxies=True,
    )
    for part in ("train", "test"):
        for feat in FORENSIC_PROXY_FEATURES:
            assert feat in split[part].columns
            assert split[part][feat].null_count() < split[part].height

    trained = train_distress_model(
        split["train"],
        validation=None,
        features=FORENSIC_PROXY_ABLATION_FEATURES,
        min_unique_positive_issuers=2,
    )
    assert len(FORENSIC_PROXY_ABLATION_FEATURES) == 25
    assert set(FORENSIC_PROXY_FEATURES).issubset(set(trained.features))

    # 2. Precomputed Merton-only cache parity guard (Saturday 2024-01-27 Q4 vs Monday 2024-01-29 annual!)
    # Minimal daily market prices covering weekdays 2022-01-03..2024-12-31
    px_rows: list[dict[str, Any]] = []
    cur_d = date(2022, 1, 3)
    while cur_d <= date(2024, 12, 31):
        if cur_d.weekday() < 5:
            for iss in ("VN_F00", "VN_F05"):
                px_rows.append(
                    {
                        "issuer_id": iss,
                        "ticker": iss.replace("VN_", ""),
                        "trade_date": cur_d,
                        "close_raw": 15_000.0,
                        "close_adj": 15_000.0,
                        "volume": 10_000.0,
                        "shares_outstanding_market": 25_000_000.0,
                        "source_provider": "vietcap_iq",
                    }
                )
        cur_d += timedelta(days=1)
    prices = pl.DataFrame(px_rows)
    sub_issuers = issuers.filter(pl.col("issuer_id").is_in(["VN_F00", "VN_F05"]))
    sub_facts = facts.filter(pl.col("issuer_id").is_in(["VN_F00", "VN_F05"]))
    sub_reg = reg_events.filter(pl.col("issuer_id").is_in(["VN_F00", "VN_F05"]))

    scored_merton_only = attach_merton_dtd_to_periods(
        add_classical_scores(
            calculate_ratios(
                prepare_periods(
                    sub_facts, sub_issuers, as_of=as_of, include_ml_inputs=True
                )
            )
        ),
        prices,
        financial_facts=sub_facts,
        as_of=as_of,
    )
    fresh = build_pit_two_way_split(
        sub_facts,
        sub_issuers,
        test_start=date(2023, 10, 1),
        test_end=None,
        as_of=as_of,
        require_exact_filing=True,
        regulatory_events=sub_reg,
        precomputed_as_of_scored=None,
        market_prices=prices,
        include_forensic_proxies=True,
    )
    with_pre = build_pit_two_way_split(
        sub_facts,
        sub_issuers,
        test_start=date(2023, 10, 1),
        test_end=None,
        as_of=as_of,
        require_exact_filing=True,
        regulatory_events=sub_reg,
        precomputed_as_of_scored=scored_merton_only,
        market_prices=prices,
        include_forensic_proxies=True,
    )
    cols_check = ("issuer_id", "period_end_date", *FORENSIC_PROXY_FEATURES)
    assert_frame_equal(
        fresh["test"].select(*cols_check).sort(["issuer_id", "period_end_date"]),
        with_pre["test"].select(*cols_check).sort(["issuer_id", "period_end_date"]),
    )
    # Specifically confirm VN_F00 2023-Q4 (Saturday 2024-01-27) did NOT leak Monday 2024-01-29 annual!
    f00_q4 = fresh["test"].filter(
        (pl.col("issuer_id") == "VN_F00")
        & (pl.col("period_end_date") == date(2023, 12, 31))
    )
    assert f00_q4.height == 1
    assert f00_q4["q4_audit_ni_downward_gap_to_assets"][0] == pytest.approx(
        0.06, rel=1e-9
    )

    # 3. Auto-enabled in run_expanding_walk_forward_evaluation without explicit flag
    wf = run_expanding_walk_forward_evaluation(
        facts,
        issuers,
        as_of=as_of,
        test_years=(2024,),
        features=FORENSIC_PROXY_ABLATION_FEATURES,
        require_exact_filing=True,
        regulatory_events=reg_events,
        min_unique_positive_issuers=2,
        n_bootstrap=10,
        strict_years=True,
        return_pooled_scores=True,
    )
    assert wf["evaluated_years"] == [2024]
    assert wf["pooled_oos_scores"] is not None

    # 4. scripts/run_ml_eval_685.py Markdown report renders forensic_proxies cleanly
    import scripts.run_ml_eval_685 as eval_mod

    tiers_ok = [
        {
            "risk_tier": f"R{i}",
            "count": 100,
            "positive_count": i,
            "empirical_event_rate": 0.01 * i,
        }
        for i in range(1, 6)
    ]
    m_ok = {
        "roc_auc": 0.78,
        "pr_auc": 0.22,
        "brier_score": 0.04,
        "brier_skill_score": 0.10,
        "f2_score": 0.40,
        "recall_at_top_5_percent": 0.28,
        "recall_at_top_10_percent": 0.46,
    }
    boot_ok = {
        m: {
            "point": dict(m_ok),
            "ci95": {
                "roc_auc": [0.72, 0.84],
                "pr_auc": [0.16, 0.28],
                "brier_skill_score": [0.05, 0.15],
                "f2_score": [0.35, 0.45],
            },
        }
        for m in ("Baseline_1_AltmanZ", "Baseline_2_Logit", "XGBoost")
    }
    yr_sum = {
        m: {
            "roc_auc": {"mean": 0.78, "std": 0.03},
            "pr_auc": {"mean": 0.22, "std": 0.04},
        }
        for m in ("Baseline_1_AltmanZ", "Baseline_2_Logit", "XGBoost")
    }
    wf_stub = {
        "evaluated_years": [2022, 2023, 2024, 2025],
        "skipped_years": [],
        "skipped_year_reasons": {},
        "per_year": {},
        "yearly_summary_all_oos": yr_sum,
        "yearly_summary_true_unseen": yr_sum,
        "pooled_oos_cluster_bootstrap": boot_ok,
        "pooled_true_unseen_cluster_bootstrap": boot_ok,
        "pooled_oos_risk_tier_reliability": {
            "tiers": tiers_ok,
            "is_monotone_non_decreasing": True,
        },
    }
    psi_ok = {
        "base_rows": 100,
        "target_rows": 50,
        "max_feature_psi": 0.05,
        "overall_status": "GREEN",
        "features": {},
        "score_psi": {"psi": 0.02, "r4_r5_share_delta": 0.01},
    }
    md = eval_mod.render_report_markdown(
        {
            "run_id": "test_run",
            "model_version": "xgboost-layer4b-v3",
            "code_commit_sha": "abcdef123456",
            "generated_at": "2026-12-05T00:00:00Z",
            "as_of": "2026-11-22",
            "issuers_count": 10,
            "exchange_counts": {"HOSE": 10},
            "facts_raw_rows": 100,
            "stub_harmonized_rows": 0,
            "qg1_clean_facts": 100,
            "qg1_critical_issuers": 0,
            "qg1_critical_ratio": 0.0,
            "reg_events_count": 5,
            "reg_positive_issuers": 2,
            "reg_provenance_complete": True,
            "industry_snapshot_backdated_count": 0,
            "onset_by_year": [],
            "walk_forward_exact": wf_stub,
            "walk_forward_expanded": wf_stub,
            "walk_forward_mode_a": wf_stub,
            "psi_exact": psi_ok,
            "psi_expanded": psi_ok,
            "production_oof_reliability": {
                "tiers": tiers_ok,
                "is_monotone_non_decreasing": True,
            },
            "reliability_exact_2022_2025": {
                "tiers": tiers_ok,
                "is_monotone_non_decreasing": True,
            },
            "case_studies": [],
            "walk_forward_t25_ablations": {
                "forensic_proxies": {
                    "features": list(FORENSIC_PROXY_ABLATION_FEATURES),
                    "pooled_oos_cluster_bootstrap": {
                        "XGBoost": {
                            "point": {"pr_auc": 0.2310},
                            "ci95": {"pr_auc": [0.1750, 0.2950]},
                        }
                    },
                    "paired_delta_pr_auc_vs_base_xgb": {
                        "point": 0.0132,
                        "ci95": [0.0010, 0.0250],
                    },
                }
            },
        }
    )
    assert "FORENSIC-PROXIES" in md
    assert "`forensic_proxies`" in md
    assert "25" in md


# ---------------------------------------------------------------------------
# Fix Round 1 Regression & Mutation-Killer Tests (C1-C3, I1-I7, M1-M4)
# ---------------------------------------------------------------------------


def test_fix_round1_c1_pit_future_date_shadowing() -> None:
    """C1: future-filed period_end_date closer to ideal lag must NEVER shadow an earlier visible date."""
    # (a) Q4 gap: FY2021 BS at 2021-12-30 (avail 2022-03-30, assets=400B) + FY2022 BS at 2022-12-31 (600B)
    # -> avg_assets = 500B, gap = (50 - 10) / 500 = 0.08.
    # Add future-filed 2021-12-31 BS (avail 2024-03-30, assets=900B) closer to 2022-12-31 - 365:
    # must NOT shadow 2021-12-30 when evaluating 2023-Q1 (a_t = 2023-04-20) even at as_of=2025-12-31!
    q4_rows: list[dict[str, Any]] = [
        _fact_row(
            "VN_SH1",
            "IS_NET_INCOME",
            12.5 * BILLION,
            period_type="QUARTER",
            fiscal_year=2022,
            fiscal_quarter=q,
            effective_available_at=_q_dates(2022, q)[1] + timedelta(days=25),
            filing_id=f"SH1_Q{q}",
        )
        for q in (1, 2, 3, 4)
    ] + [
        _fact_row(
            "VN_SH1",
            "IS_NET_INCOME",
            10.0 * BILLION,
            period_type="ANNUAL",
            fiscal_year=2022,
            effective_available_at=date(2023, 3, 30),
            filing_id="SH1_FY22_NI",
        ),
        _fact_row(
            "VN_SH1",
            "BS_TOTAL_ASSETS",
            600.0 * BILLION,
            period_type="ANNUAL",
            fiscal_year=2022,
            effective_available_at=date(2023, 3, 30),
            filing_id="SH1_FY22_BS",
        ),
        _fact_row(
            "VN_SH1",
            "BS_TOTAL_ASSETS",
            400.0 * BILLION,
            period_type="ANNUAL",
            fiscal_year=2021,
            period_end_date=date(2021, 12, 30),
            effective_available_at=date(2022, 3, 30),
            filing_id="SH1_FY21_BS_VIS",
        ),
        # Future-filed closer date 2021-12-31 (avail 2024-03-30 > a_t 2023-04-20)
        _fact_row(
            "VN_SH1",
            "BS_TOTAL_ASSETS",
            900.0 * BILLION,
            period_type="ANNUAL",
            fiscal_year=2021,
            period_end_date=date(2021, 12, 31),
            effective_available_at=date(2024, 3, 30),
            filing_id="SH1_FY21_BS_FUTURE",
        ),
    ]
    p_q4 = pl.DataFrame(
        [
            (
                "VN_SH1",
                "CONSOLIDATED",
                "QUARTER",
                date(2023, 3, 31),
                date(2023, 4, 20),
                "VAS_TT200_2014",
            )
        ],
        schema={
            "issuer_id": pl.String,
            "statement_scope": pl.String,
            "period_type": pl.String,
            "period_end_date": pl.Date,
            "_period_available_at": pl.Date,
            "taxonomy_version": pl.String,
        },
        orient="row",
    )
    g_early = attach_pit_q4_audit_adjustment_and_fscore(
        p_q4, _facts_df(q4_rows), as_of=date(2023, 6, 30)
    )["q4_audit_ni_downward_gap_to_assets"][0]
    g_late = attach_pit_q4_audit_adjustment_and_fscore(
        p_q4, _facts_df(q4_rows), as_of=date(2025, 12, 31)
    )["q4_audit_ni_downward_gap_to_assets"][0]
    assert g_early == pytest.approx(0.08, rel=1e-12)
    assert g_late == pytest.approx(0.08, rel=1e-12)

    # (b) Dechow: shift 2023-Q3 end date to 2023-09-29 and add a future-filed 2023-09-30
    # CF_EQUITY_ISSUANCE_PROCEEDS (avail 2025-06-01) — must NOT shadow 2023-09-29 at a_t=2024-01-25!
    dechow_rows = _build_quarterly_dechow_facts("VN_SH2")
    for r in dechow_rows:
        if r["period_end_date"] == date(2023, 9, 30):
            r["period_end_date"] = date(2023, 9, 29)
            r["period_days"] = (date(2023, 9, 29) - r["period_start_date"]).days + 1
    dechow_rows.append(
        _fact_row(
            "VN_SH2",
            "CF_EQUITY_ISSUANCE_PROCEEDS",
            0.0,
            period_type="QUARTER",
            fiscal_year=2023,
            fiscal_quarter=3,
            period_start_date=date(2023, 7, 1),
            period_end_date=date(2023, 9, 30),
            effective_available_at=date(2025, 6, 1),
            filing_id="SH2_FUTURE_CF",
        )
    )
    p_d = pl.DataFrame(
        [
            (
                "VN_SH2",
                "CONSOLIDATED",
                "QUARTER",
                date(2023, 12, 31),
                date(2024, 1, 25),
                "VAS_TT200_2014",
            )
        ],
        schema={
            "issuer_id": pl.String,
            "statement_scope": pl.String,
            "period_type": pl.String,
            "period_end_date": pl.Date,
            "_period_available_at": pl.Date,
            "taxonomy_version": pl.String,
        },
        orient="row",
    )
    f_early = attach_pit_q4_audit_adjustment_and_fscore(
        p_d, _facts_df(dechow_rows), as_of=date(2024, 6, 30)
    )["dechow_f_score_proxy"][0]
    f_late = attach_pit_q4_audit_adjustment_and_fscore(
        p_d, _facts_df(dechow_rows), as_of=date(2026, 1, 1)
    )["dechow_f_score_proxy"][0]
    assert f_early is not None and math.isfinite(f_early)
    assert f_late == pytest.approx(f_early, rel=1e-12)


def test_fix_round1_c2_cross_taxonomy_isolation_and_deterministic_tiebreak() -> None:
    """C2: matching taxonomy beats later mismatched taxonomy; Dechow isolates taxonomies & respects comparability."""
    # (a) Q4 gap: TT200 FY2022 (gap=0.08, avail 2023-03-30) + later TT99 FY2022 (gap=None, avail 2023-05-01)
    q4_rows: list[dict[str, Any]] = [
        _fact_row(
            "VN_TX",
            "IS_NET_INCOME",
            12.5 * BILLION,
            period_type="QUARTER",
            fiscal_year=2022,
            fiscal_quarter=q,
            effective_available_at=_q_dates(2022, q)[1] + timedelta(days=25),
            taxonomy_version="VAS_TT200_2014",
            filing_id=f"TX_Q{q}",
        )
        for q in (1, 2, 3, 4)
    ] + [
        _fact_row(
            "VN_TX",
            "IS_NET_INCOME",
            10.0 * BILLION,
            period_type="ANNUAL",
            fiscal_year=2022,
            effective_available_at=date(2023, 3, 30),
            taxonomy_version="VAS_TT200_2014",
            filing_id="TX_FY22_TT200",
        ),
        _fact_row(
            "VN_TX",
            "BS_TOTAL_ASSETS",
            500.0 * BILLION,
            period_type="ANNUAL",
            fiscal_year=2022,
            effective_available_at=date(2023, 3, 30),
            taxonomy_version="VAS_TT200_2014",
            filing_id="TX_BS22_TT200",
        ),
        # Later TT99 annual comparative on the same ann_end with no TT99 quarters -> gap=None
        _fact_row(
            "VN_TX",
            "IS_NET_INCOME",
            5.0 * BILLION,
            period_type="ANNUAL",
            fiscal_year=2022,
            effective_available_at=date(2023, 5, 1),
            taxonomy_version="VAS_TT99_2025",
            filing_id="TX_FY22_TT99",
        ),
    ]
    p_tt200 = pl.DataFrame(
        [
            (
                "VN_TX",
                "CONSOLIDATED",
                "QUARTER",
                date(2023, 6, 30),
                date(2023, 7, 25),
                "VAS_TT200_2014",
            )
        ],
        schema={
            "issuer_id": pl.String,
            "statement_scope": pl.String,
            "period_type": pl.String,
            "period_end_date": pl.Date,
            "_period_available_at": pl.Date,
            "taxonomy_version": pl.String,
        },
        orient="row",
    )
    out_tt200 = attach_pit_q4_audit_adjustment_and_fscore(p_tt200, _facts_df(q4_rows))
    assert out_tt200["q4_audit_ni_downward_gap_to_assets"][0] == pytest.approx(
        0.08, rel=1e-12
    )

    # (b) Deterministic tie-break when periods omits taxonomy_version and two taxonomies share (ann_end, ann_avail)
    tie_rows: list[dict[str, Any]] = []
    for tax, ann_ni in (("VAS_TT200_2014", 10.0 * BILLION), ("VAS_TT99_2025", 0.0)):
        for q in (1, 2, 3, 4):
            tie_rows.append(
                _fact_row(
                    "VN_TIE",
                    "IS_NET_INCOME",
                    12.5 * BILLION,
                    period_type="QUARTER",
                    fiscal_year=2022,
                    fiscal_quarter=q,
                    effective_available_at=_q_dates(2022, q)[1] + timedelta(days=25),
                    taxonomy_version=tax,
                    filing_id=f"TIE_{tax}_Q{q}",
                )
            )
        tie_rows.append(
            _fact_row(
                "VN_TIE",
                "IS_NET_INCOME",
                ann_ni,
                period_type="ANNUAL",
                fiscal_year=2022,
                effective_available_at=date(2023, 3, 30),
                taxonomy_version=tax,
                filing_id=f"TIE_{tax}_FY",
            )
        )
        tie_rows.append(
            _fact_row(
                "VN_TIE",
                "BS_TOTAL_ASSETS",
                500.0 * BILLION,
                period_type="ANNUAL",
                fiscal_year=2022,
                effective_available_at=date(2023, 3, 30),
                taxonomy_version=tax,
                filing_id=f"TIE_{tax}_BS",
            )
        )
    p_notax = pl.DataFrame(
        [("VN_TIE", "CONSOLIDATED", "QUARTER", date(2023, 3, 31), date(2023, 4, 20))],
        schema={
            "issuer_id": pl.String,
            "statement_scope": pl.String,
            "period_type": pl.String,
            "period_end_date": pl.Date,
            "_period_available_at": pl.Date,
        },
        orient="row",
    )
    g_fwd = attach_pit_q4_audit_adjustment_and_fscore(p_notax, _facts_df(tie_rows))[
        "q4_audit_ni_downward_gap_to_assets"
    ][0]
    g_rev = attach_pit_q4_audit_adjustment_and_fscore(
        p_notax, _facts_df(list(reversed(tie_rows)))
    )["q4_audit_ni_downward_gap_to_assets"][0]
    assert g_fwd is not None and g_fwd == g_rev

    # (c) Dechow: TT99 fact on same period_end_date must NEVER overwrite TT200 period row
    d_rows = _build_quarterly_dechow_facts("VN_DTX")
    p_d = pl.DataFrame(
        [
            (
                "VN_DTX",
                "CONSOLIDATED",
                "QUARTER",
                date(2023, 12, 31),
                date(2024, 1, 25),
                "VAS_TT200_2014",
            )
        ],
        schema={
            "issuer_id": pl.String,
            "statement_scope": pl.String,
            "period_type": pl.String,
            "period_end_date": pl.Date,
            "_period_available_at": pl.Date,
            "taxonomy_version": pl.String,
        },
        orient="row",
    )
    f_clean = attach_pit_q4_audit_adjustment_and_fscore(p_d, _facts_df(d_rows))[
        "dechow_f_score_proxy"
    ][0]
    d_with_tt99 = list(d_rows) + [
        _fact_row(
            "VN_DTX",
            "BS_TRADE_RECEIVABLES_ST",
            950.0 * BILLION,
            period_type="QUARTER",
            fiscal_year=2023,
            fiscal_quarter=4,
            effective_available_at=date(2024, 1, 25),
            taxonomy_version="VAS_TT99_2025",
            revision_no=5,
            filing_id="DTX_TT99_COLLISION",
        )
    ]
    f_with_tt99 = attach_pit_q4_audit_adjustment_and_fscore(
        p_d, _facts_df(d_with_tt99)
    )["dechow_f_score_proxy"][0]
    assert f_clean is not None and f_with_tt99 == pytest.approx(f_clean, rel=1e-12)

    # (d) Dechow cross-taxonomy YoY: 2023-Q4 in TT99 vs 2022/2021 in TT200 respects comparable_across_taxonomy
    d_bridge_ok = [dict(r) for r in d_rows]
    for r in d_bridge_ok:
        if r["period_end_date"] == date(2023, 12, 31):
            r["taxonomy_version"] = "VAS_TT99_2025"
            r["comparable_across_taxonomy"] = True
    p_d_tt99 = p_d.with_columns(pl.lit("VAS_TT99_2025").alias("taxonomy_version"))
    f_bridged = attach_pit_q4_audit_adjustment_and_fscore(
        p_d_tt99, _facts_df(d_bridge_ok)
    )["dechow_f_score_proxy"][0]
    assert f_bridged == pytest.approx(f_clean, rel=1e-12)

    d_bridge_blocked = [dict(r) for r in d_bridge_ok]
    for r in d_bridge_blocked:
        if (
            r["period_end_date"] == date(2023, 12, 31)
            and r["metric_id"] == "BS_TOTAL_ASSETS"
        ):
            r["comparable_across_taxonomy"] = False
    f_blocked = attach_pit_q4_audit_adjustment_and_fscore(
        p_d_tt99, _facts_df(d_bridge_blocked)
    )["dechow_f_score_proxy"][0]
    assert f_blocked is None


def test_fix_round1_c3_null_fy_start_and_null_fiscal_year_no_crash() -> None:
    """C3: null fiscal_year_start_date + null fiscal_year (and null statement_scope) never crashes with TypeError."""
    rows: list[dict[str, Any]] = [
        _fact_row(
            "VN_NUL",
            "IS_NET_INCOME",
            12.5 * BILLION,
            period_type="QUARTER",
            fiscal_year=2022,
            fiscal_quarter=q,
            effective_available_at=_q_dates(2022, q)[1] + timedelta(days=25),
            filing_id=f"NUL_Q{q}",
        )
        for q in (1, 2, 3, 4)
    ] + [
        _fact_row(
            "VN_NUL",
            "IS_NET_INCOME",
            10.0 * BILLION,
            period_type="ANNUAL",
            fiscal_year=2022,
            effective_available_at=date(2023, 3, 30),
            filing_id="NUL_FY",
        ),
        _fact_row(
            "VN_NUL",
            "BS_TOTAL_ASSETS",
            500.0 * BILLION,
            period_type="ANNUAL",
            fiscal_year=2022,
            effective_available_at=date(2023, 3, 30),
            filing_id="NUL_BS",
        ),
    ]
    for r in rows:
        r["fiscal_year_start_date"] = None
        r["fiscal_year"] = None
    # Add a corrupt null-statement_scope row to verify clean filtering
    corrupt = dict(rows[-1])
    corrupt["statement_scope"] = None
    rows.append(corrupt)

    p = pl.DataFrame(
        [("VN_NUL", "CONSOLIDATED", "QUARTER", date(2023, 3, 31), date(2023, 4, 20))],
        schema={
            "issuer_id": pl.String,
            "statement_scope": pl.String,
            "period_type": pl.String,
            "period_end_date": pl.Date,
            "_period_available_at": pl.Date,
        },
        orient="row",
    )
    out = attach_pit_q4_audit_adjustment_and_fscore(p, _facts_df(rows))
    assert out["q4_audit_ni_downward_gap_to_assets"][0] == pytest.approx(
        0.08, rel=1e-12
    )


def test_fix_round1_i1_unknown_audit_status_annual_rejected() -> None:
    """I1: audit_status='UNKNOWN' / 'REVIEWED' / 'UNAUDITED' annuals are rejected; omitted audit_status still works."""
    rows: list[dict[str, Any]] = [
        _fact_row(
            "VN_UNK",
            "IS_NET_INCOME",
            12.5 * BILLION,
            period_type="QUARTER",
            fiscal_year=2022,
            fiscal_quarter=q,
            effective_available_at=_q_dates(2022, q)[1] + timedelta(days=25),
            filing_id=f"UNK_Q{q}",
        )
        for q in (1, 2, 3, 4)
    ] + [
        _fact_row(
            "VN_UNK",
            "IS_NET_INCOME",
            10.0 * BILLION,
            period_type="ANNUAL",
            fiscal_year=2022,
            audit_status="UNKNOWN",
            published_at_basis="STATUTORY_LAG",
            effective_available_at=date(2023, 3, 30),
            filing_id="UNK_FY",
        ),
        _fact_row(
            "VN_UNK",
            "BS_TOTAL_ASSETS",
            500.0 * BILLION,
            period_type="ANNUAL",
            fiscal_year=2022,
            audit_status="UNKNOWN",
            effective_available_at=date(2023, 3, 30),
            filing_id="UNK_BS",
        ),
    ]
    p = pl.DataFrame(
        [("VN_UNK", "CONSOLIDATED", "QUARTER", date(2023, 3, 31), date(2023, 4, 20))],
        schema={
            "issuer_id": pl.String,
            "statement_scope": pl.String,
            "period_type": pl.String,
            "period_end_date": pl.Date,
            "_period_available_at": pl.Date,
        },
        orient="row",
    )
    out_unk = attach_pit_q4_audit_adjustment_and_fscore(p, _facts_df(rows))
    assert out_unk["q4_audit_ni_downward_gap_to_assets"][0] is None

    # Synthetic facts omitting audit_status column entirely still compute cleanly
    out_no_col = attach_pit_q4_audit_adjustment_and_fscore(
        p, _facts_df(rows).drop("audit_status")
    )
    assert out_no_col["q4_audit_ni_downward_gap_to_assets"][0] == pytest.approx(
        0.08, rel=1e-12
    )


def test_fix_round1_i2_non_calendar_fy_matches_four_contiguous_quarters() -> None:
    """I2: non-calendar Sep-30 FY (HSG-style) matches 4 contiguous pre-audit quarters despite YYYY-01-01 quarter stamps."""
    # FY2023 runs 2022-10-01 -> 2023-09-30 (annual avail 2023-12-20).
    # FHSC stamps each quarter with calendar fiscal_year_start_date YYYY-01-01!
    q_specs = (
        (
            2022,
            4,
            date(2022, 10, 1),
            date(2022, 12, 31),
            date(2022, 1, 1),
            date(2023, 1, 25),
        ),
        (
            2023,
            1,
            date(2023, 1, 1),
            date(2023, 3, 31),
            date(2023, 1, 1),
            date(2023, 4, 25),
        ),
        (
            2023,
            2,
            date(2023, 4, 1),
            date(2023, 6, 30),
            date(2023, 1, 1),
            date(2023, 7, 25),
        ),
        (
            2023,
            3,
            date(2023, 7, 1),
            date(2023, 9, 30),
            date(2023, 1, 1),
            date(2023, 10, 25),
        ),
    )
    rows: list[dict[str, Any]] = [
        _fact_row(
            "VN_HSG",
            "IS_NET_INCOME",
            12.5 * BILLION,
            period_type="QUARTER",
            fiscal_year=fy,
            fiscal_quarter=fq,
            period_start_date=p_s,
            period_end_date=p_e,
            fiscal_year_start_date=fy_s,
            effective_available_at=av,
            filing_id=f"HSG_{fy}Q{fq}",
        )
        for fy, fq, p_s, p_e, fy_s, av in q_specs
    ] + [
        _fact_row(
            "VN_HSG",
            "IS_NET_INCOME",
            10.0 * BILLION,
            period_type="ANNUAL",
            fiscal_year=2023,
            period_start_date=date(2022, 10, 1),
            period_end_date=date(2023, 9, 30),
            fiscal_year_start_date=date(2022, 10, 1),
            effective_available_at=date(2023, 12, 20),
            filing_id="HSG_FY23",
        ),
        _fact_row(
            "VN_HSG",
            "BS_TOTAL_ASSETS",
            500.0 * BILLION,
            period_type="ANNUAL",
            fiscal_year=2023,
            period_start_date=date(2022, 10, 1),
            period_end_date=date(2023, 9, 30),
            fiscal_year_start_date=date(2022, 10, 1),
            effective_available_at=date(2023, 12, 20),
            filing_id="HSG_FY23_BS",
        ),
    ]
    p = pl.DataFrame(
        [
            (
                "VN_HSG",
                "CONSOLIDATED",
                "QUARTER",
                date(2023, 9, 30),
                date(2023, 10, 25),
            ),
            (
                "VN_HSG",
                "CONSOLIDATED",
                "QUARTER",
                date(2023, 12, 31),
                date(2024, 1, 25),
            ),
        ],
        schema={
            "issuer_id": pl.String,
            "statement_scope": pl.String,
            "period_type": pl.String,
            "period_end_date": pl.Date,
            "_period_available_at": pl.Date,
        },
        orient="row",
    )
    out = attach_pit_q4_audit_adjustment_and_fscore(p, _facts_df(rows))
    assert (
        out["q4_audit_ni_downward_gap_to_assets"][0] is None
    )  # before 2023-12-20 annual
    assert out["q4_audit_ni_downward_gap_to_assets"][1] == pytest.approx(
        0.08, rel=1e-12
    )


def test_fix_round1_i3_assets_at_row_avail_and_comparative_staleness_guard() -> None:
    """I3: (a) BS arriving +1d after IS is visible at a_t; (b) 2024 comparative restatement of FY2019 blocked."""
    # (a) IS annual on Mar 30, BS annual on Mar 31 (1 day later!)
    rows_a: list[dict[str, Any]] = [
        _fact_row(
            "VN_BS1",
            "IS_NET_INCOME",
            12.5 * BILLION,
            period_type="QUARTER",
            fiscal_year=2022,
            fiscal_quarter=q,
            effective_available_at=_q_dates(2022, q)[1] + timedelta(days=25),
            filing_id=f"BS1_Q{q}",
        )
        for q in (1, 2, 3, 4)
    ] + [
        _fact_row(
            "VN_BS1",
            "IS_NET_INCOME",
            10.0 * BILLION,
            period_type="ANNUAL",
            fiscal_year=2022,
            effective_available_at=date(2023, 3, 30),
            filing_id="BS1_FY_IS",
        ),
        _fact_row(
            "VN_BS1",
            "BS_TOTAL_ASSETS",
            500.0 * BILLION,
            period_type="ANNUAL",
            fiscal_year=2022,
            effective_available_at=date(2023, 3, 31),  # +1 day after IS
            filing_id="BS1_FY_BS",
        ),
    ]
    p_a = pl.DataFrame(
        [
            (
                "VN_BS1",
                "CONSOLIDATED",
                "QUARTER",
                date(2022, 12, 31),
                date(2023, 3, 30),
            ),  # BS not yet public
            (
                "VN_BS1",
                "CONSOLIDATED",
                "QUARTER",
                date(2023, 3, 31),
                date(2023, 4, 20),
            ),  # BS public!
        ],
        schema={
            "issuer_id": pl.String,
            "statement_scope": pl.String,
            "period_type": pl.String,
            "period_end_date": pl.Date,
            "_period_available_at": pl.Date,
        },
        orient="row",
    )
    out_a = attach_pit_q4_audit_adjustment_and_fscore(p_a, _facts_df(rows_a))
    assert out_a["q4_audit_ni_downward_gap_to_assets"][0] is None
    assert out_a["q4_audit_ni_downward_gap_to_assets"][1] == pytest.approx(
        0.08, rel=1e-12
    )

    # (b) 2024 comparative restatement of FY2019 MUST NOT reset staleness onto 2024-Q1!
    rows_b: list[dict[str, Any]] = [
        _fact_row(
            "VN_OLD",
            "IS_NET_INCOME",
            12.5 * BILLION,
            period_type="QUARTER",
            fiscal_year=2019,
            fiscal_quarter=q,
            effective_available_at=_q_dates(2019, q)[1] + timedelta(days=25),
            filing_id=f"OLD_Q{q}",
        )
        for q in (1, 2, 3, 4)
    ] + [
        _fact_row(
            "VN_OLD",
            "IS_NET_INCOME",
            10.0 * BILLION,
            period_type="ANNUAL",
            fiscal_year=2019,
            effective_available_at=date(2020, 3, 30),
            revision_no=1,
            filing_id="OLD_FY19_R1",
        ),
        _fact_row(
            "VN_OLD",
            "IS_NET_INCOME",
            5.0 * BILLION,
            period_type="ANNUAL",
            fiscal_year=2019,
            effective_available_at=date(2024, 3, 30),
            revision_no=2,
            filing_id="OLD_FY19_R2_COMP",
        ),
        _fact_row(
            "VN_OLD",
            "BS_TOTAL_ASSETS",
            500.0 * BILLION,
            period_type="ANNUAL",
            fiscal_year=2019,
            effective_available_at=date(2020, 3, 30),
            filing_id="OLD_FY19_BS",
        ),
    ]
    p_b = pl.DataFrame(
        [("VN_OLD", "CONSOLIDATED", "QUARTER", date(2024, 3, 31), date(2024, 4, 20))],
        schema={
            "issuer_id": pl.String,
            "statement_scope": pl.String,
            "period_type": pl.String,
            "period_end_date": pl.Date,
            "_period_available_at": pl.Date,
        },
        orient="row",
    )
    out_b = attach_pit_q4_audit_adjustment_and_fscore(p_b, _facts_df(rows_b))
    assert out_b["q4_audit_ni_downward_gap_to_assets"][0] is None


def test_fix_round1_i4_flow_derivation_priority_and_null_tombstones() -> None:
    """I4: DERIVED_ANNUAL_MINUS_9M_AUDITED_MIX never overwrites REPORTED_DIRECTLY; same-provider null tombstones retract."""
    base_rows = _build_quarterly_dechow_facts("VN_DRV")
    p = pl.DataFrame(
        [
            (
                "VN_DRV",
                "CONSOLIDATED",
                "QUARTER",
                date(2023, 12, 31),
                date(2024, 1, 28),
            ),
            ("VN_DRV", "CONSOLIDATED", "QUARTER", date(2023, 12, 31), date(2024, 4, 5)),
        ],
        schema={
            "issuer_id": pl.String,
            "statement_scope": pl.String,
            "period_type": pl.String,
            "period_end_date": pl.Date,
            "_period_available_at": pl.Date,
        },
        orient="row",
    )
    f_ref = attach_pit_q4_audit_adjustment_and_fscore(p.head(1), _facts_df(base_rows))[
        "dechow_f_score_proxy"
    ][0]
    assert f_ref is not None

    # (a) Add a later DERIVED_ANNUAL_MINUS_9M_AUDITED_MIX row on 2024-03-30 for 2023-Q4 IS_NET_INCOME
    with_derived = list(base_rows) + [
        _fact_row(
            "VN_DRV",
            "IS_NET_INCOME",
            -900.0 * BILLION,
            period_type="QUARTER",
            fiscal_year=2023,
            fiscal_quarter=4,
            effective_available_at=date(2024, 3, 30),
            derivation_method="DERIVED_ANNUAL_MINUS_9M_AUDITED_MIX",
            revision_no=2,
            filing_id="DRV_DERIVED_Q4",
        )
    ]
    out_drv = attach_pit_q4_audit_adjustment_and_fscore(p, _facts_df(with_derived))
    assert out_drv["dechow_f_score_proxy"][0] == pytest.approx(f_ref, rel=1e-12)
    assert out_drv["dechow_f_score_proxy"][1] == pytest.approx(f_ref, rel=1e-12)

    # (b) Same-provider null tombstone retraction on 2024-02-15 retracts 2023-Q4 IS_NET_INCOME
    with_tombstone = list(base_rows) + [
        _fact_row(
            "VN_DRV",
            "IS_NET_INCOME",
            None,
            period_type="QUARTER",
            fiscal_year=2023,
            fiscal_quarter=4,
            effective_available_at=date(2024, 2, 15),
            derivation_method="REPORTED_DIRECTLY",
            revision_no=2,
            filing_id="DRV_RETRACT_Q4",
        )
    ]
    out_tomb = attach_pit_q4_audit_adjustment_and_fscore(p, _facts_df(with_tombstone))
    assert out_tomb["dechow_f_score_proxy"][0] == pytest.approx(f_ref, rel=1e-12)
    assert out_tomb["dechow_f_score_proxy"][1] is None


def test_fix_round1_i5_consistent_receivables_metric_pair() -> None:
    """I5: never mix code 131 (BS_TRADE_RECEIVABLES_ST) with code 130 (BS_SHORT_TERM_RECEIVABLES)."""
    rows = _build_quarterly_dechow_facts("VN_REC")
    # Add BS_SHORT_TERM_RECEIVABLES (code 130) everywhere = code 131 + 100B
    for yr, st_val in (
        (2021, 250.0 * BILLION),
        (2022, 270.0 * BILLION),
        (2023, 330.0 * BILLION),
    ):
        for q in (1, 2, 3, 4):
            _, q_end = _q_dates(yr, q)
            rows.append(
                _fact_row(
                    "VN_REC",
                    "BS_SHORT_TERM_RECEIVABLES",
                    st_val,
                    period_type="QUARTER",
                    fiscal_year=yr,
                    fiscal_quarter=q,
                    effective_available_at=q_end + timedelta(days=25),
                    filing_id=f"REC_{yr}Q{q}_ST",
                )
            )
    # Remove code 131 ONLY at t-4 (2022-Q4) so naive per-endpoint fallback would subtract 270B from 230B (-40B)!
    # Consistent pair MUST fall back to code 130 at BOTH t (330B) and t-4 (270B) -> exact +60B change!
    rows_drop_t4_131 = [
        r
        for r in rows
        if not (
            r["metric_id"] == "BS_TRADE_RECEIVABLES_ST"
            and r["period_end_date"] == date(2022, 12, 31)
        )
    ]
    p = pl.DataFrame(
        [("VN_REC", "CONSOLIDATED", "QUARTER", date(2023, 12, 31), date(2024, 1, 25))],
        schema={
            "issuer_id": pl.String,
            "statement_scope": pl.String,
            "period_type": pl.String,
            "period_end_date": pl.Date,
            "_period_available_at": pl.Date,
        },
        orient="row",
    )
    f_all_131 = attach_pit_q4_audit_adjustment_and_fscore(p, _facts_df(rows))[
        "dechow_f_score_proxy"
    ][0]
    f_consistent_130 = attach_pit_q4_audit_adjustment_and_fscore(
        p, _facts_df(rows_drop_t4_131)
    )["dechow_f_score_proxy"][0]
    # Because code 130 has the exact same deltas (330-270=60B and 270-250=20B), F-Score MUST match exactly!
    assert f_all_131 is not None
    assert f_consistent_130 == pytest.approx(f_all_131, rel=1e-12)

    # If code 130 is ALSO removed at t (2023-Q4), neither code 131 nor code 130 has both endpoints -> None!
    rows_no_pair = [
        r
        for r in rows_drop_t4_131
        if not (
            r["metric_id"] == "BS_SHORT_TERM_RECEIVABLES"
            and r["period_end_date"] == date(2023, 12, 31)
        )
    ]
    assert (
        attach_pit_q4_audit_adjustment_and_fscore(p, _facts_df(rows_no_pair))[
            "dechow_f_score_proxy"
        ][0]
        is None
    )


def test_fix_round1_i7_boundaries_decoupled_guards_and_minor_polish() -> None:
    """I7 & M1-M3: decouple Q4 guards, test exact boundaries, ANNUAL Dechow, delay, ch_inv, -5 ch_cs clip & polish."""
    # --- M3: DECHOW_MODEL1_COEFFS is immutable MappingProxyType ---
    from types import MappingProxyType

    assert isinstance(DECHOW_MODEL1_COEFFS, MappingProxyType)
    mutable_view: Any = DECHOW_MODEL1_COEFFS
    with pytest.raises(TypeError):
        mutable_view["intercept"] = 0.0

    # --- 1. Decoupled Q4 pre-audit guards ---
    # (a) AUDITED quarter with avail STRICTLY BEFORE first_ann_avail -> MUST be excluded!
    # (b) UNAUDITED quarter with avail == first_ann_avail (exact boundary) -> MUST be excluded!
    def _q4_case(
        iss: str,
        *,
        q4_audit: str = "UNAUDITED",
        q4_avail: date = date(2023, 1, 25),
        ann_avail: date = date(2023, 3, 30),
        extra: list[dict[str, Any]] | None = None,
    ) -> list[dict[str, Any]]:
        out_r = [
            _fact_row(
                iss,
                "IS_NET_INCOME",
                12.5 * BILLION,
                period_type="QUARTER",
                fiscal_year=2022,
                fiscal_quarter=q,
                audit_status=(q4_audit if q == 4 else "UNAUDITED"),
                effective_available_at=(
                    q4_avail if q == 4 else _q_dates(2022, q)[1] + timedelta(days=25)
                ),
                filing_id=f"{iss}_Q{q}",
            )
            for q in (1, 2, 3, 4)
        ] + [
            _fact_row(
                iss,
                "IS_NET_INCOME",
                10.0 * BILLION,
                period_type="ANNUAL",
                fiscal_year=2022,
                effective_available_at=ann_avail,
                filing_id=f"{iss}_FY",
            ),
            _fact_row(
                iss,
                "BS_TOTAL_ASSETS",
                500.0 * BILLION,
                period_type="ANNUAL",
                fiscal_year=2022,
                effective_available_at=ann_avail,
                filing_id=f"{iss}_BS",
            ),
        ]
        if extra:
            out_r.extend(extra)
        return out_r

    guard_rows = (
        _q4_case("VN_G_AUD", q4_audit="AUDITED", q4_avail=date(2023, 1, 25))
        + _q4_case("VN_G_EQ", q4_audit="UNAUDITED", q4_avail=date(2023, 3, 30))
        + _q4_case(
            "VN_G_OK",
            extra=[
                # RESTATED_REGIME_CHANGE annual with NI=-999B must be ignored!
                _fact_row(
                    "VN_G_OK",
                    "IS_NET_INCOME",
                    -999.0 * BILLION,
                    period_type="ANNUAL",
                    fiscal_year=2022,
                    effective_available_at=date(2023, 4, 1),
                    revision_reason="RESTATED_REGIME_CHANGE",
                    revision_no=9,
                    filing_id="G_OK_REGIME",
                )
            ],
        )
    )
    p_guards = pl.DataFrame(
        [
            # Decoupled AUDITED quarter before first_ann_avail -> None
            (
                "VN_G_AUD",
                "CONSOLIDATED",
                "QUARTER",
                date(2023, 3, 31),
                date(2023, 4, 20),
            ),
            # Decoupled UNAUDITED quarter at exact avail == first_ann_avail -> None
            (
                "VN_G_EQ",
                "CONSOLIDATED",
                "QUARTER",
                date(2023, 3, 31),
                date(2023, 4, 20),
            ),
            # Exact boundary: ann_avail == a_t (2023-03-30) -> VISIBLE (0.08)
            (
                "VN_G_OK",
                "CONSOLIDATED",
                "QUARTER",
                date(2022, 12, 31),
                date(2023, 3, 30),
            ),
            # Exact boundary: ann_avail == a_t + 1d (a_t=2023-03-29) -> INVISIBLE (None)
            (
                "VN_G_OK",
                "CONSOLIDATED",
                "QUARTER",
                date(2022, 12, 31),
                date(2023, 3, 29),
            ),
            # ann_end > period_end_date (2022-12-31 > 2022-09-30) even though ann_avail <= a_t -> None
            (
                "VN_G_OK",
                "CONSOLIDATED",
                "QUARTER",
                date(2022, 9, 30),
                date(2023, 4, 20),
            ),
            # Exact staleness boundary: 540d -> VISIBLE, 541d -> None (keep end_d - ann_end <= 540!)
            (
                "VN_G_OK",
                "CONSOLIDATED",
                "QUARTER",
                date(2024, 6, 20),
                date(2023, 3, 30) + timedelta(days=540),
            ),
            (
                "VN_G_OK",
                "CONSOLIDATED",
                "QUARTER",
                date(2024, 6, 20),
                date(2023, 3, 30) + timedelta(days=541),
            ),
        ],
        schema={
            "issuer_id": pl.String,
            "statement_scope": pl.String,
            "period_type": pl.String,
            "period_end_date": pl.Date,
            "_period_available_at": pl.Date,
        },
        orient="row",
    )
    out_g = attach_pit_q4_audit_adjustment_and_fscore(p_guards, _facts_df(guard_rows))
    gv = out_g["q4_audit_ni_downward_gap_to_assets"].to_list()
    assert gv[0] is None
    assert gv[1] is None
    assert gv[2] == pytest.approx(0.08, rel=1e-12)
    assert gv[3] is None
    assert gv[4] is None
    assert gv[5] == pytest.approx(0.08, rel=1e-12)
    assert gv[6] is None

    # as_of censoring on q4_audit_ni_downward_gap_to_assets (as_of=2023-03-29 hides 2023-03-30 annual!)
    out_asof = attach_pit_q4_audit_adjustment_and_fscore(
        p_guards.slice(2, 1), _facts_df(guard_rows), as_of=date(2023, 3, 29)
    )
    assert out_asof["q4_audit_ni_downward_gap_to_assets"][0] is None

    # statutory_delay_days > 0 shifts STATUTORY_LAG availability cleanly
    stat_rows = _q4_case("VN_STAT", ann_avail=date(2023, 3, 30))
    for r in stat_rows:
        r["published_at_basis"] = "STATUTORY_LAG"
    p_stat = pl.DataFrame(
        [("VN_STAT", "CONSOLIDATED", "QUARTER", date(2023, 3, 31), date(2023, 4, 20))],
        schema={
            "issuer_id": pl.String,
            "statement_scope": pl.String,
            "period_type": pl.String,
            "period_end_date": pl.Date,
            "_period_available_at": pl.Date,
        },
        orient="row",
    )
    assert attach_pit_q4_audit_adjustment_and_fscore(
        p_stat, _facts_df(stat_rows), statutory_delay_days=0
    )["q4_audit_ni_downward_gap_to_assets"][0] == pytest.approx(0.08, rel=1e-12)
    # +30d delay pushes annual avail from Mar 30 to Apr 29 > a_t (Apr 20) -> None!
    assert (
        attach_pit_q4_audit_adjustment_and_fscore(
            p_stat, _facts_df(stat_rows), statutory_delay_days=30
        )["q4_audit_ni_downward_gap_to_assets"][0]
        is None
    )

    # --- 2. Dechow ANNUAL period_type exact calculation + ch_inv monotonicity + negative -5.0 ch_cs clip + M2 soft_assets < 0 ---
    ann_rows: list[dict[str, Any]] = []
    for yr, vals in (
        (
            2021,
            {
                "BS_TOTAL_ASSETS": 1000.0 * BILLION,
                "BS_CASH_AND_EQUIVALENTS": 100.0 * BILLION,
                "BS_TOTAL_LIABILITIES": 500.0 * BILLION,
                "BS_CURRENT_ASSETS": 450.0 * BILLION,
                "BS_TRADE_RECEIVABLES_ST": 150.0 * BILLION,
                "BS_INVENTORIES": 100.0 * BILLION,
                "BS_FIXED_ASSETS": 300.0 * BILLION,
                "BS_ORDINARY_SHARES_CAPITAL": 300.0 * BILLION,
                "BS_LONG_TERM_BORROWINGS": 200.0 * BILLION,
                "IS_NET_REVENUE": 800.0 * BILLION,
                "IS_NET_INCOME": 80.0 * BILLION,
                "CF_EQUITY_ISSUANCE_PROCEEDS": 0.0,
            },
        ),
        (
            2022,
            {
                "BS_TOTAL_ASSETS": 1200.0 * BILLION,
                "BS_CASH_AND_EQUIVALENTS": 120.0 * BILLION,
                "BS_TOTAL_LIABILITIES": 580.0 * BILLION,
                "BS_CURRENT_ASSETS": 550.0 * BILLION,
                "BS_TRADE_RECEIVABLES_ST": 190.0 * BILLION,
                "BS_INVENTORIES": 140.0 * BILLION,
                "BS_FIXED_ASSETS": 320.0 * BILLION,
                "BS_ORDINARY_SHARES_CAPITAL": 300.0 * BILLION,
                "BS_LONG_TERM_BORROWINGS": 200.0 * BILLION,
                "IS_NET_REVENUE": 960.0 * BILLION,
                "IS_NET_INCOME": 96.0 * BILLION,
                "CF_EQUITY_ISSUANCE_PROCEEDS": 0.0,
            },
        ),
    ):
        for m, v in vals.items():
            ann_rows.append(
                _fact_row(
                    "VN_ANN",
                    m,
                    v,
                    period_type="ANNUAL",
                    fiscal_year=yr,
                    effective_available_at=date(yr + 1, 3, 30),
                    filing_id=f"ANN_{yr}_{m}",
                )
            )
    p_ann = pl.DataFrame(
        [("VN_ANN", "CONSOLIDATED", "ANNUAL", date(2022, 12, 31), date(2023, 3, 30))],
        schema={
            "issuer_id": pl.String,
            "statement_scope": pl.String,
            "period_type": pl.String,
            "period_end_date": pl.Date,
            "_period_available_at": pl.Date,
        },
        orient="row",
    )
    f_ann = attach_pit_q4_audit_adjustment_and_fscore(p_ann, _facts_df(ann_rows))[
        "dechow_f_score_proxy"
    ][0]
    avg_a = 1100.0 * BILLION
    exp_ann = _dechow_manual(
        rsst_acc=((1200 - 120 - 580) - (1000 - 100 - 500)) * BILLION / avg_a,
        ch_rec=(190 - 150) * BILLION / avg_a,
        ch_inv=(140 - 100) * BILLION / avg_a,
        soft_assets=(1200 - 320 - 120) / 1200.0,
        ch_cs=((960 - 40) - 800) / 800.0,
        ch_roa=(96 * BILLION / avg_a) - (80 * BILLION / (1000 * BILLION)),
        issue=0.0,
    )
    assert f_ann == pytest.approx(exp_ann, rel=1e-9, abs=1e-12)

    # ch_inv monotonicity: higher inventory_t -> strictly higher F-Score
    ann_hi_inv = [
        (
            {**r, "value": 240.0 * BILLION}
            if (r["fiscal_year"] == 2022 and r["metric_id"] == "BS_INVENTORIES")
            else r
        )
        for r in ann_rows
    ]
    f_hi_inv = attach_pit_q4_audit_adjustment_and_fscore(p_ann, _facts_df(ann_hi_inv))[
        "dechow_f_score_proxy"
    ][0]
    assert f_hi_inv is not None and f_ann is not None and f_hi_inv > f_ann

    # Negative ch_cs -5.0 clip (massive revenue plunge -> cash_sales_t = -8000B vs +800B -> raw -11 -> clipped -5.0)
    ann_neg_cs = [
        (
            {**r, "value": -7960.0 * BILLION}
            if (r["fiscal_year"] == 2022 and r["metric_id"] == "IS_NET_REVENUE")
            else r
        )
        for r in ann_rows
    ]
    f_neg_cs = attach_pit_q4_audit_adjustment_and_fscore(p_ann, _facts_df(ann_neg_cs))[
        "dechow_f_score_proxy"
    ][0]
    exp_neg_cs = _dechow_manual(
        rsst_acc=((1200 - 120 - 580) - (1000 - 100 - 500)) * BILLION / avg_a,
        ch_rec=(190 - 150) * BILLION / avg_a,
        ch_inv=(140 - 100) * BILLION / avg_a,
        soft_assets=(1200 - 320 - 120) / 1200.0,
        ch_cs=-5.0,
        ch_roa=(96 * BILLION / avg_a) - (80 * BILLION / (1000 * BILLION)),
        issue=0.0,
    )
    assert f_neg_cs == pytest.approx(exp_neg_cs, rel=1e-9, abs=1e-12)

    # M2: corrupt BS with ppe + cash > assets (soft_assets < 0) returns None
    ann_bad_soft = [
        (
            {**r, "value": 1150.0 * BILLION}
            if (r["fiscal_year"] == 2022 and r["metric_id"] == "BS_FIXED_ASSETS")
            else r
        )
        for r in ann_rows
    ]
    assert (
        attach_pit_q4_audit_adjustment_and_fscore(p_ann, _facts_df(ann_bad_soft))[
            "dechow_f_score_proxy"
        ][0]
        is None
    )

    # M1: unparseable period date column raises ContractViolationError (not raw Polars InvalidOperationError)
    bad_p = pl.DataFrame(
        [("VN_ANN", "CONSOLIDATED", "ANNUAL", "not-a-date", date(2023, 3, 30))],
        schema={
            "issuer_id": pl.String,
            "statement_scope": pl.String,
            "period_type": pl.String,
            "period_end_date": pl.String,
            "_period_available_at": pl.Date,
        },
        orient="row",
    )
    with pytest.raises(ContractViolationError):
        attach_pit_q4_audit_adjustment_and_fscore(bad_p, _facts_df(ann_rows))


def _q4_days_rows(iss: str, q_period_days: int | None) -> list[dict[str, Any]]:
    rows = [
        {
            **_fact_row(
                iss,
                "IS_NET_INCOME",
                12.5 * BILLION,
                period_type="QUARTER",
                fiscal_year=2022,
                fiscal_quarter=q,
                audit_status="UNAUDITED",
                effective_available_at=_q_dates(2022, q)[1] + timedelta(days=25),
                filing_id=f"{iss}_Q{q}",
            ),
            "period_days": q_period_days,
            **({"period_start_date": None} if q_period_days is None else {}),
        }
        for q in (1, 2, 3, 4)
    ]
    rows.append(
        _fact_row(
            iss,
            "IS_NET_INCOME",
            10.0 * BILLION,
            period_type="ANNUAL",
            fiscal_year=2022,
            audit_status="AUDITED",
            effective_available_at=date(2023, 3, 30),
            filing_id=f"{iss}_FY",
        )
    )
    rows.append(
        _fact_row(
            iss,
            "BS_TOTAL_ASSETS",
            500.0 * BILLION,
            period_type="ANNUAL",
            fiscal_year=2022,
            audit_status="AUDITED",
            effective_available_at=date(2023, 3, 30),
            filing_id=f"{iss}_BS",
        )
    )
    return rows


def test_fix_round2_c1_q_days_pit_invariance() -> None:
    """Fix Round 2 C1: quarter _period_days MUST be resolved strictly PIT at <= first_ann_avail - 1."""
    # C1a: Q1..Q4 have period_days=None pre-audit; post-a_t future revision adds period_days=80 (sum=320 < 350).
    c1a_rows = _q4_days_rows("VN_C1A", None) + [
        {
            **_fact_row(
                "VN_C1A",
                "IS_NET_INCOME",
                12.5 * BILLION,
                period_type="QUARTER",
                fiscal_year=2022,
                fiscal_quarter=q,
                audit_status="UNAUDITED",
                effective_available_at=date(2024, 6, 1),
                revision_no=2,
                filing_id=f"VN_C1A_Q{q}_FUT",
            ),
            "period_days": 80,
        }
        for q in (1, 2, 3, 4)
    ]
    # C1b: Q1..Q4 have period_days=85 (sum=340 < 350) pre-audit; future revision adds period_days=92 (sum=368).
    c1b_rows = _q4_days_rows("VN_C1B", 85) + [
        {
            **_fact_row(
                "VN_C1B",
                "IS_NET_INCOME",
                12.5 * BILLION,
                period_type="QUARTER",
                fiscal_year=2022,
                fiscal_quarter=q,
                audit_status="UNAUDITED",
                effective_available_at=date(2024, 6, 1),
                revision_no=2,
                filing_id=f"VN_C1B_Q{q}_FUT",
            ),
            "period_days": 92,
        }
        for q in (1, 2, 3, 4)
    ]
    # C1c: Legitimate pre-audit revision (2023-02-15 < 2023-03-30) correcting period_days 85 -> 92 IS visible.
    c1c_rows = _q4_days_rows("VN_C1C", 85) + [
        {
            **_fact_row(
                "VN_C1C",
                "IS_NET_INCOME",
                12.5 * BILLION,
                period_type="QUARTER",
                fiscal_year=2022,
                fiscal_quarter=q,
                audit_status="UNAUDITED",
                effective_available_at=date(2023, 2, 15),
                revision_no=2,
                filing_id=f"VN_C1C_Q{q}_PRE",
            ),
            "period_days": 92,
        }
        for q in (1, 2, 3, 4)
    ]
    p_c1 = pl.DataFrame(
        [
            ("VN_C1A", "CONSOLIDATED", "QUARTER", date(2023, 3, 31), date(2023, 4, 20)),
            ("VN_C1B", "CONSOLIDATED", "QUARTER", date(2023, 3, 31), date(2023, 4, 20)),
            ("VN_C1C", "CONSOLIDATED", "QUARTER", date(2023, 3, 31), date(2023, 4, 20)),
        ],
        schema={
            "issuer_id": pl.String,
            "statement_scope": pl.String,
            "period_type": pl.String,
            "period_end_date": pl.Date,
            "_period_available_at": pl.Date,
        },
        orient="row",
    )
    f_c1 = _facts_df(c1a_rows + c1b_rows + c1c_rows)
    out_c1_early = attach_pit_q4_audit_adjustment_and_fscore(
        p_c1, f_c1, as_of=date(2023, 6, 30)
    )["q4_audit_ni_downward_gap_to_assets"].to_list()
    out_c1_late = attach_pit_q4_audit_adjustment_and_fscore(
        p_c1, f_c1, as_of=date(2025, 12, 31)
    )["q4_audit_ni_downward_gap_to_assets"].to_list()
    assert out_c1_early[0] == pytest.approx(0.08, rel=1e-12)
    assert out_c1_late[0] == pytest.approx(0.08, rel=1e-12)
    assert out_c1_early[1] is None
    assert out_c1_late[1] is None
    assert out_c1_early[2] == pytest.approx(0.08, rel=1e-12)
    assert out_c1_late[2] == pytest.approx(0.08, rel=1e-12)


def _dechow_issuer_8q(iss: str, tax: str = "VAS_CORP_TT200") -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for yr in (2022, 2023):
        scale = 1.0 if yr == 2022 else 1.2
        for q in (1, 2, 3, 4):
            av = _q_dates(yr, q)[1] + timedelta(days=25)
            stocks = {
                "BS_TOTAL_ASSETS": 1000.0 * scale * BILLION,
                "BS_CASH_AND_EQUIVALENTS": 100.0 * scale * BILLION,
                "BS_TOTAL_LIABILITIES": 500.0 * scale * BILLION,
                "BS_CURRENT_ASSETS": 450.0 * scale * BILLION,
                "BS_TRADE_RECEIVABLES_ST": 150.0 * scale * BILLION,
                "BS_INVENTORIES": 100.0 * scale * BILLION,
                "BS_FIXED_ASSETS": 300.0 * scale * BILLION,
                "BS_ORDINARY_SHARES_CAPITAL": 300.0 * BILLION,
                "BS_LONG_TERM_BORROWINGS": 200.0 * BILLION,
            }
            flows = {
                "IS_NET_REVENUE": 200.0 * scale * BILLION,
                "IS_NET_INCOME": 20.0 * scale * BILLION,
                "CF_EQUITY_ISSUANCE_PROCEEDS": 0.0,
            }
            for m, v in {**stocks, **flows}.items():
                rows.append(
                    _fact_row(
                        iss,
                        m,
                        v,
                        period_type="QUARTER",
                        fiscal_year=yr,
                        fiscal_quarter=q,
                        effective_available_at=av,
                        taxonomy_version=tax,
                        filing_id=f"{iss}_{yr}Q{q}_{m}",
                    )
                )
    return rows


def test_fix_round2_i1_direct_null_vs_retraction() -> None:
    """Fix Round 2 I1: initial REPORTED_DIRECTLY=None must not block DERIVED_*; true retraction still blocks."""
    # I1a: Q4 IS_NET_INCOME has initial REPORTED_DIRECTLY=None (Jan 25) + DERIVED_YTD_DIFF (Mar 30).
    base_i1 = _dechow_issuer_8q("VN_I1A")
    i1a_rows = [
        r
        for r in base_i1
        if not (
            r["fiscal_year"] == 2023
            and r["fiscal_quarter"] == 4
            and r["metric_id"] == "IS_NET_INCOME"
        )
    ] + [
        _fact_row(
            "VN_I1A",
            "IS_NET_INCOME",
            None,
            period_type="QUARTER",
            fiscal_year=2023,
            fiscal_quarter=4,
            source_provider="fhsc",
            derivation_method="REPORTED_DIRECTLY",
            effective_available_at=date(2024, 1, 25),
            taxonomy_version="VAS_CORP_TT200",
            filing_id="I1A_DIRECT_NONE",
        ),
        _fact_row(
            "VN_I1A",
            "IS_NET_INCOME",
            24.0 * BILLION,
            period_type="QUARTER",
            fiscal_year=2023,
            fiscal_quarter=4,
            source_provider="fhsc",
            derivation_method="DERIVED_YTD_DIFF",
            effective_available_at=date(2024, 3, 30),
            taxonomy_version="VAS_CORP_TT200",
            revision_no=2,
            filing_id="I1A_DERIVED_OK",
        ),
    ]
    # I1b: True retraction: REPORTED_DIRECTLY=24B (Jan 25) + DERIVED_YTD_DIFF=24B (Feb 10)
    #      + REPORTED_DIRECTLY=None retraction (Mar 15) -> MUST NOT resurrect DERIVED_YTD_DIFF!
    base_i1b = _dechow_issuer_8q("VN_I1B")
    i1b_rows = [
        r
        for r in base_i1b
        if not (
            r["fiscal_year"] == 2023
            and r["fiscal_quarter"] == 4
            and r["metric_id"] == "IS_NET_INCOME"
        )
    ] + [
        _fact_row(
            "VN_I1B",
            "IS_NET_INCOME",
            24.0 * BILLION,
            period_type="QUARTER",
            fiscal_year=2023,
            fiscal_quarter=4,
            source_provider="fhsc",
            derivation_method="REPORTED_DIRECTLY",
            effective_available_at=date(2024, 1, 25),
            taxonomy_version="VAS_CORP_TT200",
            filing_id="I1B_DIRECT_VAL",
        ),
        _fact_row(
            "VN_I1B",
            "IS_NET_INCOME",
            24.0 * BILLION,
            period_type="QUARTER",
            fiscal_year=2023,
            fiscal_quarter=4,
            source_provider="fhsc",
            derivation_method="DERIVED_YTD_DIFF",
            effective_available_at=date(2024, 2, 10),
            taxonomy_version="VAS_CORP_TT200",
            revision_no=2,
            filing_id="I1B_DERIVED",
        ),
        _fact_row(
            "VN_I1B",
            "IS_NET_INCOME",
            None,
            period_type="QUARTER",
            fiscal_year=2023,
            fiscal_quarter=4,
            source_provider="fhsc",
            derivation_method="REPORTED_DIRECTLY",
            effective_available_at=date(2024, 3, 15),
            taxonomy_version="VAS_CORP_TT200",
            revision_no=3,
            filing_id="I1B_DIRECT_RETRACT",
        ),
    ]
    # I1c: Mirror of the 4 real ml03b_full slots (CF_EQUITY_ISSUANCE_PROCEEDS: initial REPORTED_DIRECTLY=None
    #      + DERIVED_ANNUAL_MINUS_9M_AUDITED_MIX=50B -> ISSUE flips from 0 to 1!).
    base_i1c = _dechow_issuer_8q("VN_I1C")
    i1c_rows = [
        r
        for r in base_i1c
        if not (
            r["fiscal_year"] == 2023
            and r["fiscal_quarter"] == 4
            and r["metric_id"] == "CF_EQUITY_ISSUANCE_PROCEEDS"
        )
    ] + [
        _fact_row(
            "VN_I1C",
            "CF_EQUITY_ISSUANCE_PROCEEDS",
            None,
            period_type="QUARTER",
            fiscal_year=2023,
            fiscal_quarter=4,
            source_provider="fhsc",
            derivation_method="REPORTED_DIRECTLY",
            effective_available_at=date(2024, 1, 25),
            taxonomy_version="VAS_CORP_TT200",
            filing_id="I1C_CF_DIRECT_NONE",
        ),
        _fact_row(
            "VN_I1C",
            "CF_EQUITY_ISSUANCE_PROCEEDS",
            50.0 * BILLION,
            period_type="QUARTER",
            fiscal_year=2023,
            fiscal_quarter=4,
            source_provider="fhsc",
            derivation_method="DERIVED_ANNUAL_MINUS_9M_AUDITED_MIX",
            effective_available_at=date(2024, 3, 30),
            taxonomy_version="VAS_CORP_TT200",
            revision_no=2,
            filing_id="I1C_CF_DERIVED",
        ),
    ]
    p_i1 = pl.DataFrame(
        [
            (
                "VN_I1A",
                "CONSOLIDATED",
                "QUARTER",
                date(2023, 12, 31),
                date(2024, 4, 5),
                "VAS_CORP_TT200",
            ),
            (
                "VN_I1B",
                "CONSOLIDATED",
                "QUARTER",
                date(2023, 12, 31),
                date(2024, 4, 5),
                "VAS_CORP_TT200",
            ),
            (
                "VN_I1C",
                "CONSOLIDATED",
                "QUARTER",
                date(2023, 12, 31),
                date(2024, 4, 5),
                "VAS_CORP_TT200",
            ),
        ],
        schema={
            "issuer_id": pl.String,
            "statement_scope": pl.String,
            "period_type": pl.String,
            "period_end_date": pl.Date,
            "_period_available_at": pl.Date,
            "taxonomy_version": pl.String,
        },
        orient="row",
    )
    f_base_ref = attach_pit_q4_audit_adjustment_and_fscore(
        p_i1.slice(0, 1), _facts_df(base_i1)
    )["dechow_f_score_proxy"][0]
    out_i1 = attach_pit_q4_audit_adjustment_and_fscore(
        p_i1, _facts_df(i1a_rows + i1b_rows + i1c_rows)
    )["dechow_f_score_proxy"].to_list()
    assert f_base_ref is not None
    assert out_i1[0] == pytest.approx(f_base_ref, rel=1e-12)
    assert out_i1[1] is None
    assert out_i1[2] is not None and out_i1[2] > f_base_ref


def test_fix_round2_i2_unaudited_null_does_not_erase_audited() -> None:
    """Fix Round 2 I2: UNAUDITED/UNKNOWN None or NaN must not erase AUDITED non-null when prefer_audited=True."""
    i2_un_null = _q4_days_rows("VN_I2A", None) + [
        _fact_row(
            "VN_I2A",
            "BS_TOTAL_ASSETS",
            None,
            period_type="ANNUAL",
            fiscal_year=2022,
            audit_status="UNAUDITED",
            effective_available_at=date(2023, 4, 10),
            revision_no=2,
            filing_id="VN_I2A_BS_UN_NONE",
        )
    ]
    i2_unk_nan = _q4_days_rows("VN_I2B", None) + [
        _fact_row(
            "VN_I2B",
            "BS_TOTAL_ASSETS",
            float("nan"),
            period_type="ANNUAL",
            fiscal_year=2022,
            audit_status="UNKNOWN",
            effective_available_at=date(2023, 4, 10),
            revision_no=2,
            filing_id="VN_I2B_BS_UNK_NAN",
        )
    ]
    # Same-level AUDITED -> AUDITED retraction MUST still erase!
    i2_aud_retract = _q4_days_rows("VN_I2C", None) + [
        _fact_row(
            "VN_I2C",
            "BS_TOTAL_ASSETS",
            None,
            period_type="ANNUAL",
            fiscal_year=2022,
            audit_status="AUDITED",
            effective_available_at=date(2023, 4, 10),
            revision_no=2,
            filing_id="VN_I2C_BS_AUD_NONE",
        )
    ]
    # Same-level UNAUDITED -> UNAUDITED retraction MUST still erase!
    i2_un_retract = [
        (
            {**r, "audit_status": "UNAUDITED"}
            if r["metric_id"] == "BS_TOTAL_ASSETS"
            else r
        )
        for r in _q4_days_rows("VN_I2D", None)
    ] + [
        _fact_row(
            "VN_I2D",
            "BS_TOTAL_ASSETS",
            None,
            period_type="ANNUAL",
            fiscal_year=2022,
            audit_status="UNAUDITED",
            effective_available_at=date(2023, 4, 10),
            revision_no=2,
            filing_id="VN_I2D_BS_UN_RETRACT",
        )
    ]
    p_i2 = pl.DataFrame(
        [
            ("VN_I2A", "CONSOLIDATED", "QUARTER", date(2023, 3, 31), date(2023, 4, 20)),
            ("VN_I2B", "CONSOLIDATED", "QUARTER", date(2023, 3, 31), date(2023, 4, 20)),
            ("VN_I2C", "CONSOLIDATED", "QUARTER", date(2023, 3, 31), date(2023, 4, 20)),
            ("VN_I2D", "CONSOLIDATED", "QUARTER", date(2023, 3, 31), date(2023, 4, 20)),
        ],
        schema={
            "issuer_id": pl.String,
            "statement_scope": pl.String,
            "period_type": pl.String,
            "period_end_date": pl.Date,
            "_period_available_at": pl.Date,
        },
        orient="row",
    )
    out_i2 = attach_pit_q4_audit_adjustment_and_fscore(
        p_i2, _facts_df(i2_un_null + i2_unk_nan + i2_aud_retract + i2_un_retract)
    )["q4_audit_ni_downward_gap_to_assets"].to_list()
    assert out_i2[0] == pytest.approx(0.08, rel=1e-12)
    assert out_i2[1] == pytest.approx(0.08, rel=1e-12)
    assert out_i2[2] is None
    assert out_i2[3] is None


def test_fix_round2_m1_null_taxonomy_cell_and_m3_decoupled_staleness() -> None:
    """Fix Round 2 M1 & M3: null taxonomy_version cell falls back to visible taxonomy; decoupled 540d bounds."""
    # M1: taxonomy_version column exists on periods, but row 1 has None cell -> must resolve visible taxonomy!
    m1_rows = _dechow_issuer_8q("VN_M1", tax="VAS_CORP_TT200")
    p_m1 = pl.DataFrame(
        [
            (
                "VN_M1",
                "CONSOLIDATED",
                "QUARTER",
                date(2023, 12, 31),
                date(2024, 4, 5),
                "VAS_CORP_TT200",
            ),
            (
                "VN_M1",
                "CONSOLIDATED",
                "QUARTER",
                date(2023, 12, 31),
                date(2024, 4, 5),
                None,
            ),
        ],
        schema={
            "issuer_id": pl.String,
            "statement_scope": pl.String,
            "period_type": pl.String,
            "period_end_date": pl.Date,
            "_period_available_at": pl.Date,
            "taxonomy_version": pl.String,
        },
        orient="row",
    )
    out_m1 = attach_pit_q4_audit_adjustment_and_fscore(p_m1, _facts_df(m1_rows))[
        "dechow_f_score_proxy"
    ].to_list()
    assert out_m1[0] is not None
    assert out_m1[1] == pytest.approx(out_m1[0], rel=1e-12)

    # M3: Decoupled dual 540d staleness boundaries (kills single-guard mutants independently)
    m3_rows = _q4_days_rows("VN_M3", None)
    # ann_end = 2022-12-31, first_ann_avail = 2023-03-30
    p_m3 = pl.DataFrame(
        [
            # (a) avail_d - first_ann_avail == 540 while end_d - ann_end == 537 <= 540 -> VISIBLE
            (
                "VN_M3",
                "CONSOLIDATED",
                "QUARTER",
                date(2024, 6, 20),
                date(2023, 3, 30) + timedelta(days=540),
            ),
            # (b) avail_d - first_ann_avail == 541 while end_d - ann_end == 537 <= 540 -> INVISIBLE
            (
                "VN_M3",
                "CONSOLIDATED",
                "QUARTER",
                date(2024, 6, 20),
                date(2023, 3, 30) + timedelta(days=541),
            ),
            # (c) end_d - ann_end == 540 while avail_d - first_ann_avail == 478 <= 540 -> VISIBLE
            (
                "VN_M3",
                "CONSOLIDATED",
                "QUARTER",
                date(2022, 12, 31) + timedelta(days=540),
                date(2024, 7, 20),
            ),
            # (d) end_d - ann_end == 541 while avail_d - first_ann_avail == 478 <= 540 -> INVISIBLE
            (
                "VN_M3",
                "CONSOLIDATED",
                "QUARTER",
                date(2022, 12, 31) + timedelta(days=541),
                date(2024, 7, 20),
            ),
        ],
        schema={
            "issuer_id": pl.String,
            "statement_scope": pl.String,
            "period_type": pl.String,
            "period_end_date": pl.Date,
            "_period_available_at": pl.Date,
        },
        orient="row",
    )
    out_m3 = attach_pit_q4_audit_adjustment_and_fscore(p_m3, _facts_df(m3_rows))[
        "q4_audit_ni_downward_gap_to_assets"
    ].to_list()
    assert out_m3[0] == pytest.approx(0.08, rel=1e-12)
    assert out_m3[1] is None
    assert out_m3[2] == pytest.approx(0.08, rel=1e-12)
    assert out_m3[3] is None
