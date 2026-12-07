"""Strict TDD unit tests for Task T5.5a ANNUAL-685 walk-forward model (Sub-track A).

Covers:
1. ANNUAL_SECTOR_ADJUSTED_FEATURES (21 features, canonical sorted order, monotone constraints,
   and untouched 23-feature QUARTER contracts).
2. identify_annual_only_issuers strict PIT visibility, corporate regime, statement_scope,
   taxonomy_version filtering, and fail-closed validation.
3. build_annual_distress_targets Mode B FIRST_ENTRY semantics, strict ANNUAL separation,
   active-state [event_date, resolution_date) non-retroactivity, symmetric 365-day
   right-censoring, and fail-closed duplicate-key checks.
4. build_annual_pit_splits retention of annual-only issuers, 0% QUARTER leakage,
   symmetric 365-day purging (including exact boundary), already_distressed_at_t exclusion
   from both train and test, B-06 test_feature_cutoff restatement & ICB isolation while
   preserving labels at as_of, and EXACT vs STATUTORY_LAG gating.
5. evaluate_annual_walk_forward end-to-end training/evaluation reporting BOTH all_issuers
   and annual_only_issuers cohorts separately with 3 models, cluster bootstrap CIs,
   calibration ECE, paired deltas, champion selection, strict_years=False skipping,
   empty annual-only slice fail-closed behavior, and global ContractViolationError propagation.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

import polars as pl
import pytest

from finintel.exceptions import ContractViolationError
from finintel.ml.supervised.annual_model import (
    ANNUAL_SECTOR_ADJUSTED_FEATURES,
    build_annual_distress_targets,
    build_annual_pit_splits,
    evaluate_annual_walk_forward,
    identify_annual_only_issuers,
)
from finintel.ml.supervised.train import (
    BASE_FEATURES,
    SECTOR_ADJUSTED_FEATURES,
    _constraints,
)

BILLION = 1_000_000_000.0
_MODEL_NAMES = ("Baseline_1_AltmanZ", "Baseline_2_Logit", "XGBoost")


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
    period_type: str = "ANNUAL",
    fiscal_year: int = 2021,
    fiscal_quarter: int | None = None,
    period_start_date: date | None = None,
    period_end_date: date | None = None,
    fiscal_year_start_date: date | None = None,
    effective_available_at: date | None = None,
    published_at: date | None = None,
    published_at_basis: str = "EXACT_FILING",
    statement_scope: str = "CONSOLIDATED",
    taxonomy_version: str = "VAS_TT200_2014",
    audit_status: str | None = None,
    revision_no: int = 1,
    filing_id: str | None = None,
) -> dict[str, Any]:
    if period_type == "ANNUAL":
        p_start = period_start_date or date(fiscal_year, 1, 1)
        p_end = period_end_date or date(fiscal_year, 12, 31)
        fq: int | None = None
        default_avail = date(fiscal_year + 1, 3, 25)
        default_audit = "AUDITED"
    else:
        q_num = fiscal_quarter if fiscal_quarter is not None else 4
        q_start, q_end = _q_dates(fiscal_year, q_num)
        p_start = period_start_date or q_start
        p_end = period_end_date or q_end
        fq = q_num
        default_avail = p_end + timedelta(days=25)
        default_audit = "REVIEWED" if q_num == 2 else "UNAUDITED"
    fy_start = fiscal_year_start_date or date(fiscal_year, 1, 1)
    eff_avail = (
        effective_available_at if effective_available_at is not None else default_avail
    )
    pub_at = (
        published_at
        if published_at is not None
        else (eff_avail if published_at_basis == "EXACT_FILING" else None)
    )
    fid = (
        filing_id or f"{issuer_id}_{period_type}_{fiscal_year}_{fq or 0}_r{revision_no}"
    )
    return {
        "issuer_id": issuer_id,
        "statement_scope": statement_scope,
        "period_type": period_type,
        "fiscal_year_start_date": fy_start,
        "period_end_date": p_end,
        "metric_id": metric_id,
        "taxonomy_version": taxonomy_version,
        "revision_no": revision_no,
        "filing_id": fid,
        "fiscal_year": fiscal_year,
        "fiscal_quarter": fq,
        "period_start_date": p_start,
        "published_at": pub_at,
        "published_at_basis": published_at_basis,
        "effective_available_at": eff_avail,
        "revision_reason": "ORIGINAL" if revision_no == 1 else "CORRECTION",
        "derivation_method": "REPORTED_DIRECTLY",
        "audit_status": audit_status if audit_status is not None else default_audit,
        "audit_opinion": "UNMODIFIED",
        "value": value,
        "period_days": (p_end - p_start).days + 1,
        "source_provider": "fhsc",
        "statement_type": (
            "BALANCE_SHEET"
            if metric_id.startswith("BS_")
            else ("CASH_FLOW" if metric_id.startswith("CF_") else "INCOME_STATEMENT")
        ),
        "value_type": "STOCK" if metric_id.startswith("BS_") else "FLOW",
        "comparable_across_taxonomy": True,
        "is_filed_late": False,
        "source_filing_ids": [fid],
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


def _metric_bundle(
    *,
    assets: float,
    distressed_profile: bool = False,
    scale_jitter: float = 1.0,
) -> dict[str, float]:
    """Build a complete corporate VAS balance-sheet, income, and cash-flow fact bundle."""
    a = assets * scale_jitter
    if distressed_profile:
        equity = a * 0.12
        liab = a * 0.88
        curr_assets = a * 0.22
        curr_liab = a * 0.55
        cash = a * 0.02
        st_debt = a * 0.32
        lt_debt = a * 0.30
        retained = -a * 0.18
        inv = a * 0.09
        rec = a * 0.08
        pay = a * 0.14
        rev = a * 0.45
        cogs = rev * 0.92
        gp = rev - cogs
        sga = rev * 0.12
        ebit = gp - 2.0 * sga
        interest = a * 0.06
        ebt = ebit - interest
        tax = 0.0
        ni = ebt
        cfo = -a * 0.07
        capex = -a * 0.01
        dep = a * 0.02
    else:
        equity = a * 0.62
        liab = a * 0.38
        curr_assets = a * 0.50
        curr_liab = a * 0.20
        cash = a * 0.16
        st_debt = a * 0.06
        lt_debt = a * 0.10
        retained = a * 0.22
        inv = a * 0.14
        rec = a * 0.12
        pay = a * 0.09
        rev = a * 1.15
        cogs = rev * 0.68
        gp = rev - cogs
        sga = rev * 0.06
        ebit = gp - 2.0 * sga
        interest = a * 0.01
        ebt = ebit - interest
        tax = max(0.0, ebt * 0.20)
        ni = ebt - tax
        cfo = a * 0.14
        capex = -a * 0.03
        dep = a * 0.03
    return {
        "BS_TOTAL_ASSETS": a,
        "BS_TOTAL_EQUITY": equity,
        "BS_MINORITY_INTEREST": 0.0,
        "BS_TOTAL_LIABILITIES": liab,
        "BS_CURRENT_ASSETS": curr_assets,
        "BS_CURRENT_LIABILITIES": curr_liab,
        "BS_CASH_AND_EQUIVALENTS": cash,
        "BS_SHORT_TERM_INVESTMENTS": 0.0,
        "BS_SHORT_TERM_BORROWINGS": st_debt,
        "BS_LONG_TERM_BORROWINGS": lt_debt,
        "BS_CONVERTIBLE_BONDS": 0.0,
        "BS_RETAINED_EARNINGS": retained,
        "BS_INVENTORIES": inv,
        "BS_TRADE_RECEIVABLES_ST": rec,
        "BS_SHORT_TERM_RECEIVABLES": rec,
        "BS_TRADE_PAYABLES_ST": pay,
        "BS_TANGIBLE_FIXED_ASSETS": a * 0.30,
        "BS_ORDINARY_SHARES_CAPITAL": a * 0.25,
        "BS_TREASURY_SHARES": 0.0,
        "IS_NET_REVENUE": rev,
        "IS_COST_OF_GOODS_SOLD": cogs,
        "IS_GROSS_PROFIT": gp,
        "IS_SELLING_EXPENSES": sga,
        "IS_ADMINISTRATIVE_EXPENSES": sga,
        "IS_OPERATING_PROFIT": ebit,
        "IS_PROFIT_BEFORE_TAX": ebt,
        "IS_INTEREST_EXPENSE": interest,
        "IS_CURRENT_INCOME_TAX": tax,
        "IS_DEFERRED_INCOME_TAX": 0.0,
        "IS_NET_INCOME": ni,
        "IS_NET_INCOME_PARENT": ni,
        "CF_OPERATING_CASH_FLOW": cfo,
        "CF_CAPITAL_EXPENDITURE": capex,
        "CF_DEPRECIATION_AMORTIZATION": dep,
    }


def _append_period_facts(
    rows: list[dict[str, Any]],
    *,
    issuer_id: str,
    period_type: str,
    fiscal_year: int,
    fiscal_quarter: int | None,
    metrics: dict[str, float],
    effective_available_at: date,
    published_at_basis: str = "EXACT_FILING",
    statement_scope: str = "CONSOLIDATED",
    taxonomy_version: str = "VAS_TT200_2014",
    revision_no: int = 1,
    filing_id: str | None = None,
) -> None:
    for metric_id, val in metrics.items():
        rows.append(
            _fact_row(
                issuer_id,
                metric_id,
                val,
                period_type=period_type,
                fiscal_year=fiscal_year,
                fiscal_quarter=fiscal_quarter,
                effective_available_at=effective_available_at,
                published_at_basis=published_at_basis,
                statement_scope=statement_scope,
                taxonomy_version=taxonomy_version,
                revision_no=revision_no,
                filing_id=filing_id,
            )
        )


def _reg_events_df(rows: list[dict[str, Any]]) -> pl.DataFrame:
    if not rows:
        return pl.DataFrame(
            schema={
                "issuer_id": pl.String,
                "event_date": pl.Date,
                "effective_from": pl.Date,
                "resolution_date": pl.Date,
                "event_type": pl.String,
                "event_stage": pl.String,
            }
        )
    return pl.DataFrame(
        rows,
        schema_overrides={
            "issuer_id": pl.String,
            "event_date": pl.Date,
            "effective_from": pl.Date,
            "resolution_date": pl.Date,
            "event_type": pl.String,
            "event_stage": pl.String,
        },
    )


def _build_walk_forward_panel(
    *, include_annual_only: bool = True
) -> tuple[pl.DataFrame, pl.DataFrame, pl.DataFrame]:
    """Build a multi-year synthetic panel with healthy & distressed issuers across FY2015..FY2023."""
    n_quarterly = 18
    n_annual_only = 10 if include_annual_only else 0
    issuer_rows: list[dict[str, Any]] = []
    fact_rows: list[dict[str, Any]] = []
    reg_rows: list[dict[str, Any]] = []

    # Define issuer metadata: quarterly+annual on HOSE/HNX, annual-only on UPCOM.
    specs: list[tuple[str, str, bool]] = []
    for i in range(n_quarterly):
        iid = f"QA{i:02d}"
        exch = "HOSE" if i % 2 == 0 else "HNX"
        specs.append((iid, exch, False))
        issuer_rows.append(
            {
                "issuer_id": iid,
                "ticker": iid,
                "accounting_regime": "CORPORATE",
                "exchange": exch,
                "industry_snapshot_date": date(2025, 11, 19),
                "icb_code_level2": "2700",
                "icb_code_level3": "2720",
            }
        )
    for j in range(n_annual_only):
        iid = f"AO{j:02d}"
        specs.append((iid, "UPCOM", True))
        issuer_rows.append(
            {
                "issuer_id": iid,
                "ticker": iid,
                "accounting_regime": "CORPORATE",
                "exchange": "UPCOM",
                "industry_snapshot_date": date(2025, 11, 19),
                "icb_code_level2": "2700",
                "icb_code_level3": "2720",
            }
        )

    # Assign distress events across distinct issuers & years so inner OOF folds and
    # test folds (2021, 2022, 2023) all have genuine positives and negatives.
    # Remember: FY Y annual filing has a_t = date(Y+1, 3, 25), so a FIRST_ENTRY on
    # date(Y+1, 7, 15) lies strictly inside (a_t, a_t + 365d] for FY Y, and with
    # resolution_date = date(Y+1, 12, 15) the issuer is clean again for later years.
    distress_schedule: dict[tuple[str, int], tuple[date, date]] = {
        # FY2015 onsets (events in 2016) -> mature in 2017-03-25
        ("QA00", 2015): (date(2016, 7, 10), date(2016, 12, 10)),
        ("QA01", 2015): (date(2016, 8, 10), date(2016, 12, 10)),
        ("QA02", 2015): (date(2016, 9, 10), date(2016, 12, 10)),
        # FY2016 onsets (events in 2017) -> mature in 2018-03-25
        ("QA03", 2016): (date(2017, 7, 10), date(2017, 12, 10)),
        ("QA04", 2016): (date(2017, 8, 10), date(2017, 12, 10)),
        ("QA05", 2016): (date(2017, 9, 10), date(2017, 12, 10)),
        # FY2017 onsets (events in 2018) -> mature in 2019-03-25
        ("QA06", 2017): (date(2018, 7, 10), date(2018, 12, 10)),
        ("QA07", 2017): (date(2018, 8, 10), date(2018, 12, 10)),
        # FY2018 onsets (events in 2019) -> mature in 2020-03-25
        ("QA08", 2018): (date(2019, 7, 10), date(2019, 12, 10)),
        ("QA09", 2018): (date(2019, 8, 10), date(2019, 12, 10)),
        # FY2019 onsets (events in 2020) -> mature in 2021-03-25
        ("QA10", 2019): (date(2020, 7, 10), date(2020, 12, 10)),
        ("QA11", 2019): (date(2020, 8, 10), date(2020, 12, 10)),
        # FY2020 onsets (events in 2021) -> mature in 2022-03-25
        ("QA12", 2020): (date(2021, 7, 10), date(2021, 12, 10)),
        ("QA13", 2020): (date(2021, 8, 10), date(2021, 12, 10)),
        # FY2021 test onsets (events in 2022)
        ("QA11", 2021): (date(2022, 7, 10), date(2022, 12, 10)),
        ("QA12", 2021): (date(2022, 8, 10), date(2022, 12, 10)),
        # FY2022 test onsets (events in 2023)
        ("QA13", 2022): (date(2023, 7, 10), date(2023, 12, 10)),
        ("QA14", 2022): (date(2023, 8, 10), date(2023, 12, 10)),
        # FY2023 test onsets (events in 2024)
        ("QA15", 2023): (date(2024, 7, 10), date(2024, 12, 10)),
        ("QA16", 2023): (date(2024, 8, 10), date(2024, 12, 10)),
    }
    if include_annual_only:
        distress_schedule.update(
            {
                ("AO00", 2015): (date(2016, 7, 15), date(2016, 12, 15)),
                ("AO01", 2016): (date(2017, 7, 15), date(2017, 12, 15)),
                ("AO02", 2017): (date(2018, 7, 15), date(2018, 12, 15)),
                ("AO03", 2018): (date(2019, 7, 15), date(2019, 12, 15)),
                ("AO04", 2019): (date(2020, 7, 15), date(2020, 12, 15)),
                ("AO05", 2021): (date(2022, 7, 15), date(2022, 12, 15)),
                ("AO06", 2021): (date(2022, 8, 15), date(2022, 12, 15)),
                ("AO07", 2022): (date(2023, 7, 15), date(2023, 12, 15)),
                ("AO08", 2023): (date(2024, 7, 15), date(2024, 12, 15)),
            }
        )

    for (iid, _fy), (ev_date, res_date) in distress_schedule.items():
        reg_rows.append(
            {
                "issuer_id": iid,
                "event_date": ev_date,
                "effective_from": ev_date,
                "resolution_date": res_date,
                "event_type": "CONTROL",
                "event_stage": "FIRST_ENTRY",
            }
        )

    for idx, (iid, _exch, is_annual_only) in enumerate(specs):
        base_assets = (100.0 + idx * 15.0) * BILLION
        for yr in range(2014, 2024):
            is_distressed = (iid, yr) in distress_schedule
            # Vary scale slightly across years & issuers so all ratios/z-scores have non-zero variance.
            jitter = 1.0 + 0.03 * (yr - 2014) + 0.01 * (idx % 5)
            bundle = _metric_bundle(
                assets=base_assets,
                distressed_profile=is_distressed,
                scale_jitter=jitter,
            )
            # Stagger filing dates slightly across March 20..28 so PIT peer pools are non-empty.
            avail_day = 20 + (idx % 7)
            _append_period_facts(
                fact_rows,
                issuer_id=iid,
                period_type="ANNUAL",
                fiscal_year=yr,
                fiscal_quarter=None,
                metrics=bundle,
                effective_available_at=date(yr + 1, 3, avail_day),
            )
            if not is_annual_only and yr in (2021, 2022):
                # Add a QUARTER filing so QA* issuers are genuinely quarterly+annual
                # while AO* issuers have strictly 0 QUARTER rows.
                _append_period_facts(
                    fact_rows,
                    issuer_id=iid,
                    period_type="QUARTER",
                    fiscal_year=yr,
                    fiscal_quarter=1,
                    metrics=bundle,
                    effective_available_at=date(yr, 4, 25),
                )

    return _facts_df(fact_rows), pl.DataFrame(issuer_rows), _reg_events_df(reg_rows)


def test_annual_sector_adjusted_features_contract_and_monotone_constraints() -> None:
    expected = tuple(
        sorted(
            set(SECTOR_ADJUSTED_FEATURES)
            - {"consecutive_loss_quarters", "overdue_or_late_count_4q"}
        )
    )
    assert len(ANNUAL_SECTOR_ADJUSTED_FEATURES) == 21
    assert ANNUAL_SECTOR_ADJUSTED_FEATURES == expected
    assert "consecutive_loss_quarters" not in ANNUAL_SECTOR_ADJUSTED_FEATURES
    assert "overdue_or_late_count_4q" not in ANNUAL_SECTOR_ADJUSTED_FEATURES
    # QUARTER pipeline contracts must remain strictly untouched (23 features).
    assert len(BASE_FEATURES) == 23
    assert len(SECTOR_ADJUSTED_FEATURES) == 23
    constraints = _constraints(ANNUAL_SECTOR_ADJUSTED_FEATURES)
    assert len(constraints) == 21


def test_identify_annual_only_issuers_strict_pit_regime_scope_and_taxonomy() -> None:
    issuers = pl.DataFrame(
        {
            "issuer_id": [
                "AO_CORP",
                "AO_LATER_Q",
                "QA_CORP",
                "AO_BANK",
                "AO_SEP_ONLY",
                "AO_TT99_ONLY",
            ],
            "ticker": ["AOC", "AOL", "QAC", "AOB", "AOS", "AOT"],
            "accounting_regime": [
                "CORPORATE",
                "CORPORATE",
                "CORPORATE",
                "BANK",
                "CORPORATE",
                "CORPORATE",
            ],
            "exchange": ["UPCOM", "UPCOM", "HOSE", "UPCOM", "UPCOM", "UPCOM"],
        }
    )
    rows = [
        # Strictly annual-only corporate CONSOLIDATED VAS_TT200_2014
        _fact_row(
            "AO_CORP",
            "BS_TOTAL_ASSETS",
            100.0,
            period_type="ANNUAL",
            fiscal_year=2022,
            effective_available_at=date(2023, 3, 30),
        ),
        # Annual-only at 2023-06-30, but files a QUARTER on 2023-07-01 (future PIT!)
        _fact_row(
            "AO_LATER_Q",
            "BS_TOTAL_ASSETS",
            100.0,
            period_type="ANNUAL",
            fiscal_year=2022,
            effective_available_at=date(2023, 3, 30),
        ),
        _fact_row(
            "AO_LATER_Q",
            "BS_TOTAL_ASSETS",
            105.0,
            period_type="QUARTER",
            fiscal_year=2023,
            fiscal_quarter=1,
            effective_available_at=date(2023, 7, 1),
        ),
        # Quarterly + Annual corporate
        _fact_row(
            "QA_CORP",
            "BS_TOTAL_ASSETS",
            100.0,
            period_type="ANNUAL",
            fiscal_year=2022,
            effective_available_at=date(2023, 3, 30),
        ),
        _fact_row(
            "QA_CORP",
            "BS_TOTAL_ASSETS",
            102.0,
            period_type="QUARTER",
            fiscal_year=2022,
            fiscal_quarter=4,
            effective_available_at=date(2023, 1, 25),
        ),
        # Non-corporate BANK with only ANNUAL
        _fact_row(
            "AO_BANK",
            "BS_TOTAL_ASSETS",
            500.0,
            period_type="ANNUAL",
            fiscal_year=2022,
            effective_available_at=date(2023, 3, 30),
        ),
        # Corporate with only SEPARATE ANNUAL (no CONSOLIDATED)
        _fact_row(
            "AO_SEP_ONLY",
            "BS_TOTAL_ASSETS",
            100.0,
            period_type="ANNUAL",
            fiscal_year=2022,
            statement_scope="SEPARATE",
            effective_available_at=date(2023, 3, 30),
        ),
        # Corporate with only VAS_TT99_2025 ANNUAL
        _fact_row(
            "AO_TT99_ONLY",
            "BS_TOTAL_ASSETS",
            100.0,
            period_type="ANNUAL",
            fiscal_year=2022,
            taxonomy_version="VAS_TT99_2025",
            effective_available_at=date(2023, 3, 30),
        ),
    ]
    facts = _facts_df(rows)

    at_june = identify_annual_only_issuers(facts, issuers, as_of=date(2023, 6, 30))
    assert at_june == frozenset({"AO_CORP", "AO_LATER_Q"})

    at_july = identify_annual_only_issuers(facts, issuers, as_of=date(2023, 7, 1))
    assert at_july == frozenset({"AO_CORP"})

    all_tax = identify_annual_only_issuers(
        facts, issuers, as_of=date(2023, 7, 1), taxonomy_version=None
    )
    assert all_tax == frozenset({"AO_CORP", "AO_TT99_ONLY"})

    # Fail-closed checks: datetime rejected for as_of; missing column rejected.
    with pytest.raises(ContractViolationError):
        identify_annual_only_issuers(facts, issuers, as_of=datetime(2023, 6, 30, 12, 0))
    with pytest.raises(ContractViolationError):
        identify_annual_only_issuers(
            facts.drop("effective_available_at"), issuers, as_of=date(2023, 6, 30)
        )


def test_build_annual_distress_targets_mode_b_semantics_and_fail_closed() -> None:
    periods = pl.DataFrame(
        {
            "issuer_id": [
                "POS_EXACT_365",
                "NEG_DAY_366",
                "RETRO_EFF",
                "ESC_ACTIVE",
                "CENSORED_POS",
                "Q_ROW",
                "BANK_ROW",
            ],
            "statement_scope": ["CONSOLIDATED"] * 7,
            "period_type": [
                "ANNUAL",
                "ANNUAL",
                "ANNUAL",
                "ANNUAL",
                "ANNUAL",
                "QUARTER",
                "ANNUAL",
            ],
            "fiscal_year": [2021, 2021, 2021, 2021, 2024, 2021, 2021],
            "period_end_date": [
                date(2021, 12, 31),
                date(2021, 12, 31),
                date(2021, 12, 31),
                date(2021, 12, 31),
                date(2024, 12, 31),
                date(2021, 12, 31),
                date(2021, 12, 31),
            ],
            "accounting_regime": [
                "CORPORATE",
                "CORPORATE",
                "CORPORATE",
                "CORPORATE",
                "CORPORATE",
                "CORPORATE",
                "BANK",
            ],
            "_period_available_at": [
                date(2022, 3, 30),
                date(2022, 3, 30),
                date(2022, 3, 30),
                date(2022, 3, 30),
                date(2025, 3, 30),
                date(2022, 1, 25),
                date(2022, 3, 30),
            ],
            "_exact_filing_basis": [True] * 7,
        }
    )
    reg = _reg_events_df(
        [
            # Exact a_t + 365d boundary -> positive
            {
                "issuer_id": "POS_EXACT_365",
                "event_date": date(2022, 3, 30) + timedelta(days=365),
                "effective_from": date(2022, 3, 30) + timedelta(days=365),
                "resolution_date": None,
                "event_type": "CONTROL",
                "event_stage": "FIRST_ENTRY",
            },
            # a_t + 366d -> outside 365d horizon -> negative
            {
                "issuer_id": "NEG_DAY_366",
                "event_date": date(2022, 3, 30) + timedelta(days=366),
                "effective_from": date(2022, 3, 30) + timedelta(days=366),
                "resolution_date": None,
                "event_type": "CONTROL",
                "event_stage": "FIRST_ENTRY",
            },
            # Retroactive effective_from < a_t, but announced AFTER a_t -> NOT already_distressed, IS positive
            {
                "issuer_id": "RETRO_EFF",
                "event_date": date(2022, 6, 1),
                "effective_from": date(2022, 1, 1),
                "resolution_date": None,
                "event_type": "TRADING_RESTRICTION",
                "event_stage": "FIRST_ENTRY",
            },
            # Active ESCALATION at a_t, plus future ESCALATION -> already_distressed=True, target=0 (not FIRST_ENTRY)
            {
                "issuer_id": "ESC_ACTIVE",
                "event_date": date(2022, 1, 15),
                "effective_from": date(2022, 1, 15),
                "resolution_date": date(2023, 1, 15),
                "event_type": "CONTROL",
                "event_stage": "ESCALATION",
            },
            {
                "issuer_id": "ESC_ACTIVE",
                "event_date": date(2022, 7, 15),
                "effective_from": date(2022, 7, 15),
                "resolution_date": None,
                "event_type": "SUSPENSION",
                "event_stage": "ESCALATION",
            },
            # Event happens BEFORE as_of=2025-10-01, but a_t + 365d = 2026-03-30 > as_of -> MUST be right-censored!
            {
                "issuer_id": "CENSORED_POS",
                "event_date": date(2025, 6, 1),
                "effective_from": date(2025, 6, 1),
                "resolution_date": None,
                "event_type": "FORCED_DELISTING",
                "event_stage": "FIRST_ENTRY",
            },
        ]
    )

    out = build_annual_distress_targets(
        periods, regulatory_events=reg, as_of=date(2025, 10, 1)
    )
    assert set(out["period_type"].to_list()) == {"ANNUAL"}
    assert set(out["accounting_regime"].to_list()) == {"CORPORATE"}
    assert "Q_ROW" not in out["issuer_id"].to_list()
    assert "BANK_ROW" not in out["issuer_id"].to_list()

    by_id = {row["issuer_id"]: row for row in out.to_dicts()}
    assert by_id["POS_EXACT_365"]["distress_target"] == 1
    assert by_id["POS_EXACT_365"]["label_available_at"] == date(
        2022, 3, 30
    ) + timedelta(days=365)
    assert by_id["POS_EXACT_365"]["already_distressed_at_t"] is False
    assert by_id["POS_EXACT_365"]["_label_exact_filing_basis"] is True

    assert by_id["NEG_DAY_366"]["distress_target"] == 0
    assert by_id["NEG_DAY_366"]["label_available_at"] == date(2022, 3, 30) + timedelta(
        days=365
    )
    assert by_id["NEG_DAY_366"]["already_distressed_at_t"] is False

    assert by_id["RETRO_EFF"]["already_distressed_at_t"] is False
    assert by_id["RETRO_EFF"]["distress_target"] == 1

    assert by_id["ESC_ACTIVE"]["already_distressed_at_t"] is True
    assert by_id["ESC_ACTIVE"]["distress_target"] == 0

    assert by_id["CENSORED_POS"]["distress_target"] is None
    assert by_id["CENSORED_POS"]["label_available_at"] is None
    assert by_id["CENSORED_POS"]["_label_exact_filing_basis"] is None

    # Duplicate (issuer_id, statement_scope, fiscal_year) fails closed.
    dup_periods = pl.concat([periods.head(1), periods.head(1)])
    with pytest.raises(ContractViolationError):
        build_annual_distress_targets(
            dup_periods, regulatory_events=reg, as_of=date(2025, 10, 1)
        )
    # datetime as_of fails closed.
    with pytest.raises(ContractViolationError):
        build_annual_distress_targets(
            periods, regulatory_events=reg, as_of=datetime(2025, 10, 1, 0, 0)
        )


def test_build_annual_pit_splits_retains_annual_only_issuers_and_enforces_365d_purge() -> (
    None
):
    issuers = pl.DataFrame(
        {
            "issuer_id": [
                "AO_BOUND_KEEP",
                "AO_BOUND_PURGE",
                "AO_ALREADY_DIST",
                "QA_B06_RESTATE",
                "AO_STATUTORY",
            ],
            "ticker": ["AOK", "AOP", "AOD", "QAR", "AOS"],
            "accounting_regime": ["CORPORATE"] * 5,
            "exchange": ["UPCOM", "UPCOM", "UPCOM", "HOSE", "UPCOM"],
            # Post-cutoff ICB snapshot (2025-06-30) must NOT leak into 2022 test features.
            "industry_snapshot_date": [date(2025, 6, 30)] * 5,
            "icb_code_level2": ["2700"] * 5,
            "icb_code_level3": ["2720"] * 5,
        }
    )
    fact_rows: list[dict[str, Any]] = []
    # 1. AO_BOUND_KEEP: annual-only (0 QUARTER rows).
    #    FY2020 filed on 2021-01-01 -> label_available_at = 2022-01-01 == test_start -> KEPT in 2022 train.
    #    FY2022 filed on 2023-03-25 -> KEPT in 2022 test.
    for yr, avail in (
        (2019, date(2020, 3, 25)),
        (2020, date(2021, 1, 1)),
        (2021, date(2022, 3, 25)),
        (2022, date(2023, 3, 25)),
    ):
        _append_period_facts(
            fact_rows,
            issuer_id="AO_BOUND_KEEP",
            period_type="ANNUAL",
            fiscal_year=yr,
            fiscal_quarter=None,
            metrics=_metric_bundle(assets=200.0 * BILLION),
            effective_available_at=avail,
        )

    # 2. AO_BOUND_PURGE: annual-only (0 QUARTER rows).
    #    FY2020 filed on 2021-01-02 -> label_available_at = 2022-01-02 > test_start (2022-01-01),
    #    EVEN THOUGH its FIRST_ENTRY event occurs on 2021-06-01 (< test_start)! MUST be purged from 2022 train!
    for yr, avail in (
        (2019, date(2020, 3, 25)),
        (2020, date(2021, 1, 2)),
        (2021, date(2022, 3, 25)),
        (2022, date(2023, 3, 25)),
    ):
        _append_period_facts(
            fact_rows,
            issuer_id="AO_BOUND_PURGE",
            period_type="ANNUAL",
            fiscal_year=yr,
            fiscal_quarter=None,
            metrics=_metric_bundle(assets=150.0 * BILLION, distressed_profile=True),
            effective_available_at=avail,
        )

    # 3. AO_ALREADY_DIST: active distress throughout 2020-2023 -> excluded from BOTH train and test.
    for yr, avail in (
        (2019, date(2020, 3, 25)),
        (2020, date(2021, 1, 1)),
        (2022, date(2023, 3, 25)),
    ):
        _append_period_facts(
            fact_rows,
            issuer_id="AO_ALREADY_DIST",
            period_type="ANNUAL",
            fiscal_year=yr,
            fiscal_quarter=None,
            metrics=_metric_bundle(assets=120.0 * BILLION, distressed_profile=True),
            effective_available_at=avail,
        )

    # 4. QA_B06_RESTATE: quarterly+annual issuer.
    #    Original FY2022 ANNUAL filed 2023-03-30 (healthy), PLUS a post-cutoff restatement
    #    (revision_no=2, filed 2023-08-15 > test_feature_cutoff 2023-05-01) turning NI deeply negative!
    #    Also has QUARTER rows that MUST NEVER enter train or test.
    for yr, avail in (
        (2019, date(2020, 3, 25)),
        (2020, date(2021, 1, 1)),
        (2021, date(2022, 3, 25)),
        (2022, date(2023, 3, 30)),
    ):
        _append_period_facts(
            fact_rows,
            issuer_id="QA_B06_RESTATE",
            period_type="ANNUAL",
            fiscal_year=yr,
            fiscal_quarter=None,
            metrics=_metric_bundle(assets=300.0 * BILLION, distressed_profile=False),
            effective_available_at=avail,
            revision_no=1,
        )
        for q in (1, 2, 3, 4):
            q_end = _q_dates(yr, q)[1]
            _append_period_facts(
                fact_rows,
                issuer_id="QA_B06_RESTATE",
                period_type="QUARTER",
                fiscal_year=yr,
                fiscal_quarter=q,
                metrics=_metric_bundle(assets=300.0 * BILLION),
                effective_available_at=q_end + timedelta(days=25),
            )
    # Post-B-06-cutoff restatement on FY2022 (2023-08-15 > 2023-05-01)
    _append_period_facts(
        fact_rows,
        issuer_id="QA_B06_RESTATE",
        period_type="ANNUAL",
        fiscal_year=2022,
        fiscal_quarter=None,
        metrics=_metric_bundle(assets=300.0 * BILLION, distressed_profile=True),
        effective_available_at=date(2023, 8, 15),
        revision_no=2,
        filing_id="QA_B06_RESTATE_FY2022_RESTATED",
    )

    # 5. AO_STATUTORY: STATUTORY_LAG annual-only issuer (excluded when require_exact_filing=True,
    #    retained when require_exact_filing=False).
    for yr, avail in ((2019, date(2020, 3, 31)), (2022, date(2023, 3, 31))):
        _append_period_facts(
            fact_rows,
            issuer_id="AO_STATUTORY",
            period_type="ANNUAL",
            fiscal_year=yr,
            fiscal_quarter=None,
            metrics=_metric_bundle(assets=180.0 * BILLION),
            effective_available_at=avail,
            published_at_basis="STATUTORY_LAG",
        )

    reg = _reg_events_df(
        [
            # Event BEFORE test_start (2022-01-01) for AO_BOUND_PURGE, whose FY2020 label_available_at is 2022-01-02
            {
                "issuer_id": "AO_BOUND_PURGE",
                "event_date": date(2021, 6, 1),
                "effective_from": date(2021, 6, 1),
                "resolution_date": date(2021, 12, 1),
                "event_type": "CONTROL",
                "event_stage": "FIRST_ENTRY",
            },
            # Continuous active distress for AO_ALREADY_DIST across 2020..2024
            {
                "issuer_id": "AO_ALREADY_DIST",
                "event_date": date(2020, 1, 10),
                "effective_from": date(2020, 1, 10),
                "resolution_date": None,
                "event_type": "SUSPENSION",
                "event_stage": "FIRST_ENTRY",
            },
            # Post-test_feature_cutoff (2023-11-15 > 2023-05-01) onset for QA_B06_RESTATE FY2022
            # Must STILL be labeled distress_target == 1 using label_as_of = as_of (2026-11-22).
            {
                "issuer_id": "QA_B06_RESTATE",
                "event_date": date(2023, 11, 15),
                "effective_from": date(2023, 11, 15),
                "resolution_date": None,
                "event_type": "CONTROL",
                "event_stage": "FIRST_ENTRY",
            },
        ]
    )

    facts = _facts_df(fact_rows)
    as_of = date(2026, 11, 22)

    splits_exact = build_annual_pit_splits(
        facts,
        issuers,
        reg,
        test_years=(2022,),
        as_of=as_of,
        require_exact_filing=True,
    )
    train_2022 = splits_exact[2022]["train"]
    test_2022 = splits_exact[2022]["test"]

    # 100% ANNUAL separation (0 QUARTER rows in train or test).
    assert train_2022.height > 0
    assert test_2022.height > 0
    assert set(train_2022["period_type"].to_list()) == {"ANNUAL"}
    assert set(test_2022["period_type"].to_list()) == {"ANNUAL"}

    # Annual-only issuers retained in BOTH train and test.
    assert "AO_BOUND_KEEP" in train_2022["issuer_id"].to_list()
    assert "AO_BOUND_KEEP" in test_2022["issuer_id"].to_list()

    # Exact symmetric 365-day boundary check in train (test_start = 2022-01-01):
    # - AO_BOUND_KEEP FY2020 (a_t=2021-01-01, label_available_at=2022-01-01) -> RETAINED
    # - AO_BOUND_PURGE FY2020 (a_t=2021-01-02, label_available_at=2022-01-02) -> PURGED despite event on 2021-06-01!
    train_keys = set(
        zip(
            train_2022["issuer_id"].to_list(),
            train_2022["fiscal_year"].to_list(),
            strict=True,
        )
    )
    assert ("AO_BOUND_KEEP", 2020) in train_keys
    assert ("AO_BOUND_PURGE", 2020) not in train_keys
    assert ("AO_BOUND_PURGE", 2019) in train_keys
    max_train_label = train_2022["label_available_at"].max()
    assert isinstance(max_train_label, date) and max_train_label <= date(2022, 1, 1)

    # already_distressed_at_t excluded from BOTH train and test.
    assert "AO_ALREADY_DIST" not in train_2022["issuer_id"].to_list()
    assert "AO_ALREADY_DIST" not in test_2022["issuer_id"].to_list()
    assert not train_2022["already_distressed_at_t"].any()
    assert not test_2022["already_distressed_at_t"].any()

    # B-06 test_feature_cutoff (min(as_of, 2023-05-01)) blocks 2023-08-15 restatement & 2025 ICB,
    # while preserving label_as_of=as_of distress_target == 1 for the 2023-11-15 event.
    qa_test = test_2022.filter(pl.col("issuer_id") == "QA_B06_RESTATE").row(
        0, named=True
    )
    assert (
        qa_test["roa"] > 0.0
    )  # original healthy FY2022 filing, NOT restated negative NI!
    assert qa_test["icb_code_level2"] is None
    assert qa_test["icb_code_level3"] is None
    assert qa_test["distress_target"] == 1
    assert qa_test["label_available_at"] == date(2023, 3, 30) + timedelta(days=365)

    # EXACT vs EXPANDED check for AO_STATUTORY.
    assert "AO_STATUTORY" not in train_2022["issuer_id"].to_list()
    assert "AO_STATUTORY" not in test_2022["issuer_id"].to_list()
    splits_expanded = build_annual_pit_splits(
        facts,
        issuers,
        reg,
        test_years=(2022,),
        as_of=as_of,
        require_exact_filing=False,
    )
    assert "AO_STATUTORY" in splits_expanded[2022]["train"]["issuer_id"].to_list()
    assert "AO_STATUTORY" in splits_expanded[2022]["test"]["issuer_id"].to_list()

    # Quarter-only facts (zero ANNUAL rows) produce empty splits without crashing.
    q_only_facts = facts.filter(pl.col("period_type") == "QUARTER")
    q_only_splits = build_annual_pit_splits(
        q_only_facts,
        issuers,
        reg,
        test_years=(2022,),
        as_of=as_of,
        require_exact_filing=True,
    )
    assert q_only_splits[2022]["train"].is_empty()
    assert q_only_splits[2022]["test"].is_empty()

    # Fail-closed when test_start > as_of.
    with pytest.raises(ContractViolationError):
        build_annual_pit_splits(
            facts,
            issuers,
            reg,
            test_years=(2027,),
            as_of=as_of,
            require_exact_filing=True,
        )


def test_evaluate_annual_walk_forward_reports_all_issuers_and_annual_only_slice_separately() -> (
    None
):
    facts, issuers, reg = _build_walk_forward_panel(include_annual_only=True)
    report = evaluate_annual_walk_forward(
        facts,
        issuers,
        reg,
        test_years=(2019, 2021, 2022, 2023, 2027),
        as_of=date(2025, 12, 31),
        features=ANNUAL_SECTOR_ADJUSTED_FEATURES,
        require_exact_filing=True,
        min_unique_positive_issuers=3,
        n_bootstrap=40,
        seed=42,
        strict_years=False,
    )

    assert report["evaluated_years"] == [2021, 2022, 2023]
    assert report["skipped_years"] == [2019, 2027]
    assert "2019" in report["skipped_year_reasons"]
    assert "InsufficientModelData" in report["skipped_year_reasons"]["2019"]
    assert "2027" in report["skipped_year_reasons"]
    assert "as_of" in report["skipped_year_reasons"]["2027"]

    all_sec = report["all_issuers"]
    ao_sec = report["annual_only_issuers"]

    # Cohort sizes & exchange breakdown.
    assert all_sec["unique_issuers"] == 28
    assert all_sec["n_rows"] == 28 * 3
    assert all_sec["n_positives"] == 10
    assert all_sec["unique_positive_issuers"] == 10

    assert ao_sec["issuer_count"] == 10
    assert ao_sec["evaluated_issuer_count"] == 10
    assert ao_sec["exchange_breakdown"] == {"UPCOM": 10}
    assert ao_sec["unique_issuers"] == 10
    assert ao_sec["n_rows"] == 10 * 3
    assert ao_sec["n_positives"] == 4
    assert ao_sec["unique_positive_issuers"] == 4
    assert ao_sec["n_rows"] < all_sec["n_rows"]

    # Per-year and pooled OOS structures on BOTH cohorts.
    for yr in ("2021", "2022", "2023"):
        assert yr in all_sec["per_year"]
        assert yr in ao_sec["per_year"]
        assert all_sec["per_year"][yr]["test"]["common_sample_count"] == 28
        assert ao_sec["per_year"][yr]["test"]["common_sample_count"] == 10

    for sec in (all_sec, ao_sec):
        pooled = sec["pooled_oos"]
        for model in _MODEL_NAMES:
            m_metrics = pooled["models"][model]
            assert m_metrics["pr_auc"] is not None and 0.0 <= m_metrics["pr_auc"] <= 1.0
            assert (
                m_metrics["roc_auc"] is not None and 0.0 <= m_metrics["roc_auc"] <= 1.0
            )
            assert m_metrics["brier_score"] is not None
            assert m_metrics["brier_skill_score"] is not None
            assert m_metrics["f2_score"] is not None
            assert m_metrics["recall_at_top_10_percent"] is not None
            boot = pooled["cluster_bootstrap_ci95"][model]
            assert boot["n_bootstrap_valid"] > 0
            assert boot["ci95"]["pr_auc"] is not None
            ece = pooled["calibration_ece"][model]
            assert ece["ece_uniform"] is not None
            assert ece["ece_quantile"] is not None
        for pair in ("XGBoost_vs_Logit", "XGBoost_vs_AltmanZ", "Logit_vs_AltmanZ"):
            assert pair in sec["paired_oos_comparisons"]
            assert (
                sec["paired_oos_comparisons"][pair]["delta_point"]["pr_auc"] is not None
            )

    # Champion selection on all_issuers via select_champion_model.
    champ = all_sec["champion_selection"]
    assert champ["status"] in {
        "XGB_WINS",
        "LOGIT_WINS",
        "STATISTICAL_TIE",
        "INSUFFICIENT_EVIDENCE",
    }
    assert champ["selected_model"] in {"XGBoost", "Baseline_2_Logit"}


def test_evaluate_annual_walk_forward_empty_annual_only_slice_and_strict_years_errors() -> (
    None
):
    facts, issuers, reg = _build_walk_forward_panel(include_annual_only=False)
    report = evaluate_annual_walk_forward(
        facts,
        issuers,
        reg,
        test_years=(2021, 2022),
        as_of=date(2025, 12, 31),
        features=ANNUAL_SECTOR_ADJUSTED_FEATURES,
        require_exact_filing=True,
        min_unique_positive_issuers=3,
        n_bootstrap=20,
        seed=42,
        strict_years=False,
    )
    assert report["evaluated_years"] == [2021, 2022]
    assert report["all_issuers"]["n_rows"] == 18 * 2

    # Empty annual_only_issuers slice must fail closed cleanly (0 counts, None metrics, no crash).
    ao = report["annual_only_issuers"]
    assert ao["issuer_count"] == 0
    assert ao["evaluated_issuer_count"] == 0
    assert ao["exchange_breakdown"] == {}
    assert ao["n_rows"] == 0
    assert ao["n_positives"] == 0
    assert ao["unique_issuers"] == 0
    assert ao["unique_positive_issuers"] == 0
    for model in _MODEL_NAMES:
        assert ao["pooled_oos"]["models"][model]["pr_auc"] is None
        assert ao["pooled_oos"]["calibration_ece"][model]["ece_uniform"] is None
    assert (
        ao["paired_oos_comparisons"]["XGBoost_vs_Logit"]["delta_point"]["pr_auc"]
        is None
    )
    assert ao["champion_selection"]["status"] == "INSUFFICIENT_EVIDENCE"

    # strict_years=True rejects test_start > as_of with ContractViolationError.
    with pytest.raises(ContractViolationError):
        evaluate_annual_walk_forward(
            facts,
            issuers,
            reg,
            test_years=(2027,),
            as_of=date(2025, 12, 31),
            strict_years=True,
        )

    # strict_years=False MUST NEVER swallow global ContractViolationError (Ruling R14).
    with pytest.raises(ContractViolationError):
        evaluate_annual_walk_forward(
            facts,
            issuers,
            reg.drop("event_type"),
            test_years=(2021,),
            as_of=date(2025, 12, 31),
            strict_years=False,
        )
    with pytest.raises(ContractViolationError):
        evaluate_annual_walk_forward(
            facts,
            issuers,
            reg,
            test_years=(2021,),
            as_of=date(2025, 12, 31),
            features=("nonexistent_feature_xyz",),
            strict_years=False,
        )


def test_annual_model_resolution_boundaries_all_skipped_and_parameter_guards() -> None:
    # 1. Active-state resolution boundaries in build_annual_distress_targets:
    #    - a_t == resolution_date (<= as_of) -> resolved -> already_distressed_at_t is False
    #    - resolution_date > as_of -> censored to None at as_of -> already_distressed_at_t is True
    periods = pl.DataFrame(
        {
            "issuer_id": ["RES_EXACT", "RES_FUTURE"],
            "statement_scope": ["CONSOLIDATED", "CONSOLIDATED"],
            "period_type": ["ANNUAL", "ANNUAL"],
            "fiscal_year": [2021, 2021],
            "period_end_date": [date(2021, 12, 31), date(2021, 12, 31)],
            "accounting_regime": ["CORPORATE", "CORPORATE"],
            "_period_available_at": [date(2022, 3, 30), date(2022, 3, 30)],
            "_exact_filing_basis": [True, True],
        }
    )
    reg = _reg_events_df(
        [
            {
                "issuer_id": "RES_EXACT",
                "event_date": date(2021, 6, 1),
                "effective_from": date(2021, 6, 1),
                "resolution_date": date(2022, 3, 30),
                "event_type": "CONTROL",
                "event_stage": "FIRST_ENTRY",
            },
            {
                "issuer_id": "RES_FUTURE",
                "event_date": date(2021, 6, 1),
                "effective_from": date(2021, 6, 1),
                "resolution_date": date(2023, 6, 1),
                "event_type": "CONTROL",
                "event_stage": "FIRST_ENTRY",
            },
        ]
    )
    targets = build_annual_distress_targets(
        periods, regulatory_events=reg, as_of=date(2023, 5, 1)
    )
    by_id = {r["issuer_id"]: r for r in targets.to_dicts()}
    assert by_id["RES_EXACT"]["already_distressed_at_t"] is False
    assert by_id["RES_FUTURE"]["already_distressed_at_t"] is True

    # 2. EXACT_FILING published_at > as_of blocks future QUARTER disqualification even if
    #    effective_available_at <= as_of.
    issuers = pl.DataFrame(
        {
            "issuer_id": ["PUB_GUARD"],
            "ticker": ["PBG"],
            "accounting_regime": ["CORPORATE"],
            "exchange": ["UPCOM"],
        }
    )
    facts_pub = _facts_df(
        [
            _fact_row(
                "PUB_GUARD",
                "BS_TOTAL_ASSETS",
                100.0,
                period_type="ANNUAL",
                fiscal_year=2022,
                effective_available_at=date(2023, 3, 30),
                published_at=date(2023, 3, 30),
                published_at_basis="EXACT_FILING",
            ),
            _fact_row(
                "PUB_GUARD",
                "BS_TOTAL_ASSETS",
                105.0,
                period_type="QUARTER",
                fiscal_year=2023,
                fiscal_quarter=1,
                effective_available_at=date(2023, 4, 20),
                published_at=date(2023, 8, 1),
                published_at_basis="EXACT_FILING",
            ),
        ]
    )
    assert identify_annual_only_issuers(
        facts_pub, issuers, as_of=date(2023, 5, 1)
    ) == frozenset({"PUB_GUARD"})
    assert (
        identify_annual_only_issuers(facts_pub, issuers, as_of=date(2023, 8, 1))
        == frozenset()
    )

    # 3. Single-class train fold and all-years-skipped fail closed cleanly under strict_years=False.
    facts_panel, issuers_panel, _ = _build_walk_forward_panel(include_annual_only=True)
    empty_reg = _reg_events_df([])
    all_skipped = evaluate_annual_walk_forward(
        facts_panel,
        issuers_panel,
        empty_reg,
        test_years=(2021, 2027),
        as_of=date(2025, 12, 31),
        n_bootstrap=0,
        strict_years=False,
    )
    assert all_skipped["evaluated_years"] == []
    assert all_skipped["skipped_years"] == [2021, 2027]
    assert "both distress target classes" in all_skipped["skipped_year_reasons"]["2021"]
    assert "as_of" in all_skipped["skipped_year_reasons"]["2027"]
    for cohort_key in ("all_issuers", "annual_only_issuers"):
        cohort = all_skipped[cohort_key]
        assert cohort["n_rows"] == 0
        assert cohort["n_positives"] == 0
        assert cohort["champion_selection"]["status"] == "INSUFFICIENT_EVIDENCE"
        for model in _MODEL_NAMES:
            assert cohort["pooled_oos"]["models"][model]["pr_auc"] is None

    # 4. Non-bool integer & parameter guards fail closed with ContractViolationError.
    with pytest.raises(ContractViolationError):
        build_annual_pit_splits(
            facts_panel,
            issuers_panel,
            empty_reg,
            test_years=(True,),
            as_of=date(2025, 12, 31),
        )
    with pytest.raises(ContractViolationError):
        build_annual_pit_splits(
            facts_panel,
            issuers_panel,
            empty_reg,
            test_years=(2021,),
            as_of=date(2025, 12, 31),
            statutory_delay_days=-1,
        )
    with pytest.raises(ContractViolationError):
        evaluate_annual_walk_forward(
            facts_panel,
            issuers_panel,
            empty_reg,
            test_years=(2021,),
            as_of=date(2025, 12, 31),
            min_unique_positive_issuers=0,
        )
    with pytest.raises(ContractViolationError):
        evaluate_annual_walk_forward(
            facts_panel,
            issuers_panel,
            empty_reg,
            test_years=(2021,),
            as_of=date(2025, 12, 31),
            n_bootstrap=-5,
        )
    with pytest.raises(ContractViolationError):
        evaluate_annual_walk_forward(
            facts_panel,
            issuers_panel,
            empty_reg,
            test_years=(2021,),
            as_of=date(2025, 12, 31),
            seed=False,
        )


def test_fix_r1_i1_i2_m3_fail_closed_keys_empty_issuers_and_pit_parity() -> None:
    """Fix Round 1 [I1, I2, M3]: fail-closed key guards, empty/null issuers, PIT parity & input validation."""
    reg_pos = _reg_events_df(
        [
            {
                "issuer_id": "K1",
                "event_date": date(2022, 6, 1),
                "effective_from": date(2022, 6, 1),
                "resolution_date": None,
                "event_type": "CONTROL",
                "event_stage": "FIRST_ENTRY",
            }
        ]
    )
    # I1(a): pl.Null-typed issuer_id on corporate ANNUAL row must fail closed with ContractViolationError.
    null_id_periods = pl.DataFrame(
        {
            "issuer_id": [None],
            "statement_scope": ["CONSOLIDATED"],
            "period_type": ["ANNUAL"],
            "fiscal_year": [2021],
            "period_end_date": [date(2021, 12, 31)],
            "accounting_regime": ["CORPORATE"],
            "_period_available_at": [date(2022, 3, 30)],
        }
    )
    with pytest.raises(ContractViolationError):
        build_annual_distress_targets(
            null_id_periods, regulatory_events=reg_pos, as_of=date(2025, 1, 1)
        )

    # I1(b): String-typed statement_scope=None or blank must fail closed (never flip 1 -> 0!).
    for bad_scope in (None, "", "   "):
        bad_scope_periods = pl.DataFrame(
            {
                "issuer_id": ["K1"],
                "statement_scope": pl.Series([bad_scope], dtype=pl.String),
                "period_type": ["ANNUAL"],
                "fiscal_year": [2021],
                "period_end_date": [date(2021, 12, 31)],
                "accounting_regime": ["CORPORATE"],
                "_period_available_at": [date(2022, 3, 30)],
            }
        )
        with pytest.raises(ContractViolationError):
            build_annual_distress_targets(
                bad_scope_periods, regulatory_events=reg_pos, as_of=date(2025, 1, 1)
            )

    # I1(c): String-typed issuer_id=None or blank must fail closed.
    for bad_id in (None, "", "   "):
        bad_id_periods = pl.DataFrame(
            {
                "issuer_id": pl.Series([bad_id], dtype=pl.String),
                "statement_scope": ["CONSOLIDATED"],
                "period_type": ["ANNUAL"],
                "fiscal_year": [2021],
                "period_end_date": [date(2021, 12, 31)],
                "accounting_regime": ["CORPORATE"],
                "_period_available_at": [date(2022, 3, 30)],
            }
        )
        with pytest.raises(ContractViolationError):
            build_annual_distress_targets(
                bad_id_periods, regulatory_events=reg_pos, as_of=date(2025, 1, 1)
            )

    # I2(a): Untyped empty issuers and all-null issuer_id must return frozenset() cleanly (no SchemaError).
    sample_facts = _facts_df(
        [
            _fact_row(
                "A1",
                "BS_TOTAL_ASSETS",
                100.0,
                period_type="ANNUAL",
                fiscal_year=2022,
                effective_available_at=date(2023, 3, 30),
            )
        ]
    )
    empty_untyped_issuers = pl.DataFrame({"issuer_id": [], "accounting_regime": []})
    assert (
        identify_annual_only_issuers(
            sample_facts, empty_untyped_issuers, as_of=date(2024, 1, 1)
        )
        == frozenset()
    )
    all_null_issuers = pl.DataFrame(
        {"issuer_id": [None], "accounting_regime": ["CORPORATE"]}
    )
    assert (
        identify_annual_only_issuers(
            sample_facts, all_null_issuers, as_of=date(2024, 1, 1)
        )
        == frozenset()
    )

    # I2(b): Non-String revision_reason fails closed with ContractViolationError (not Polars ComputeError).
    bad_rev_facts = sample_facts.with_columns(
        pl.lit(123, dtype=pl.Int64).alias("revision_reason")
    )
    valid_issuers = pl.DataFrame(
        {
            "issuer_id": [
                "A1",
                "A_EXACT_NULL",
                "A_DELAY",
                "A_RESTATE_RC",
                "A_FUT_PEND",
            ],
            "ticker": ["A1", "AEN", "AD", "ARC", "AFP"],
            "accounting_regime": ["CORPORATE"] * 5,
            "exchange": ["UPCOM"] * 5,
        }
    )
    with pytest.raises(ContractViolationError):
        identify_annual_only_issuers(
            bad_rev_facts, valid_issuers, as_of=date(2024, 1, 1)
        )

    # I2(c) + I5(M3/M4): EXACT_FILING with published_at=None -> not visible;
    # STATUTORY_LAG + statutory_delay_days > 0 shifts visibility;
    # RESTATED_REGIME_CHANGE QUARTER does not disqualify;
    # period_end_date > as_of (even if effective_available_at <= as_of) does not qualify/disqualify.
    pit_rows = [
        # A_EXACT_NULL: valid ANNUAL + EXACT_FILING QUARTER with published_at=None -> QUARTER invisible!
        _fact_row(
            "A_EXACT_NULL",
            "BS_TOTAL_ASSETS",
            100.0,
            period_type="ANNUAL",
            fiscal_year=2022,
            effective_available_at=date(2023, 3, 30),
        ),
        {
            **_fact_row(
                "A_EXACT_NULL",
                "BS_TOTAL_ASSETS",
                105.0,
                period_type="QUARTER",
                fiscal_year=2023,
                fiscal_quarter=1,
                effective_available_at=date(2023, 4, 20),
                published_at_basis="EXACT_FILING",
            ),
            "published_at": None,
        },
        # A_DELAY: ANNUAL on 2023-03-30, STATUTORY_LAG QUARTER effective_available_at=2023-06-20
        # -> visible at as_of=2023-06-30 with delay=0, pushed to 2023-07-20 (> as_of) with delay=30!
        _fact_row(
            "A_DELAY",
            "BS_TOTAL_ASSETS",
            100.0,
            period_type="ANNUAL",
            fiscal_year=2022,
            effective_available_at=date(2023, 3, 30),
        ),
        _fact_row(
            "A_DELAY",
            "BS_TOTAL_ASSETS",
            105.0,
            period_type="QUARTER",
            fiscal_year=2023,
            fiscal_quarter=1,
            effective_available_at=date(2023, 6, 20),
            published_at_basis="STATUTORY_LAG",
        ),
        # A_RESTATE_RC: ANNUAL + RESTATED_REGIME_CHANGE QUARTER -> QUARTER ignored -> stays annual-only.
        _fact_row(
            "A_RESTATE_RC",
            "BS_TOTAL_ASSETS",
            100.0,
            period_type="ANNUAL",
            fiscal_year=2022,
            effective_available_at=date(2023, 3, 30),
        ),
        {
            **_fact_row(
                "A_RESTATE_RC",
                "BS_TOTAL_ASSETS",
                105.0,
                period_type="QUARTER",
                fiscal_year=2023,
                fiscal_quarter=1,
                effective_available_at=date(2023, 4, 20),
            ),
            "revision_reason": "RESTATED_REGIME_CHANGE",
        },
        # A_FUT_PEND: ANNUAL with period_end_date=2023-12-31 (> as_of=2023-06-30) even though
        # effective_available_at=2023-05-01 <= as_of -> MUST NOT qualify!
        _fact_row(
            "A_FUT_PEND",
            "BS_TOTAL_ASSETS",
            100.0,
            period_type="ANNUAL",
            fiscal_year=2023,
            period_end_date=date(2023, 12, 31),
            effective_available_at=date(2023, 5, 1),
        ),
    ]
    pit_facts = _facts_df(pit_rows)
    ao_delay0 = identify_annual_only_issuers(
        pit_facts, valid_issuers, as_of=date(2023, 6, 30), statutory_delay_days=0
    )
    assert ao_delay0 == frozenset({"A_EXACT_NULL", "A_RESTATE_RC"})
    ao_delay30 = identify_annual_only_issuers(
        pit_facts, valid_issuers, as_of=date(2023, 6, 30), statutory_delay_days=30
    )
    assert ao_delay30 == frozenset({"A_EXACT_NULL", "A_DELAY", "A_RESTATE_RC"})

    # M3 Polish: non-iterable test_years/features, yr >= 9999, non-bool flags -> ContractViolationError.
    bad_years: Any = 2022
    with pytest.raises(ContractViolationError):
        build_annual_pit_splits(
            sample_facts,
            valid_issuers,
            reg_pos,
            test_years=bad_years,
            as_of=date(2025, 1, 1),
        )
    bad_feats: Any = 123
    with pytest.raises(ContractViolationError):
        evaluate_annual_walk_forward(
            sample_facts,
            valid_issuers,
            reg_pos,
            test_years=(2022,),
            as_of=date(2025, 1, 1),
            features=bad_feats,
        )
    with pytest.raises(ContractViolationError):
        build_annual_pit_splits(
            sample_facts,
            valid_issuers,
            reg_pos,
            test_years=(9999,),
            as_of=date(9999, 12, 31),
        )
    bad_bool: Any = "false"
    with pytest.raises(ContractViolationError):
        build_annual_pit_splits(
            sample_facts,
            valid_issuers,
            reg_pos,
            test_years=(2022,),
            as_of=date(2025, 1, 1),
            require_exact_filing=bad_bool,
        )
    with pytest.raises(ContractViolationError):
        evaluate_annual_walk_forward(
            sample_facts,
            valid_issuers,
            reg_pos,
            test_years=(2022,),
            as_of=date(2025, 1, 1),
            strict_years=bad_bool,
        )


def test_fix_r1_i5_mutation_killers_boundaries_continuation_b06_tight_and_r14_loop() -> (
    None
):
    """Fix Round 1 [I5]: kill M1 (event_date==a_t), M2 (CONTINUATION), M6 (B-06 120d vs 121d), M9 (R14 inside loop)."""
    # M1 & M2: FIRST_ENTRY at exact event_date == a_t + CONTINUATION (active and future).
    a_t = date(2022, 3, 30)
    periods = pl.DataFrame(
        {
            "issuer_id": ["FE_SAME_DAY", "CONT_ACTIVE_AND_FUT", "CONT_FUT_ONLY"],
            "statement_scope": ["CONSOLIDATED"] * 3,
            "period_type": ["ANNUAL"] * 3,
            "fiscal_year": [2021, 2021, 2021],
            "period_end_date": [date(2021, 12, 31)] * 3,
            "accounting_regime": ["CORPORATE"] * 3,
            "_period_available_at": [a_t] * 3,
            "_exact_filing_basis": [True] * 3,
        }
    )
    reg = _reg_events_df(
        [
            # M1: FIRST_ENTRY on exact a_t -> active distress, NOT future onset (window is (a_t, a_t+365d]).
            {
                "issuer_id": "FE_SAME_DAY",
                "event_date": a_t,
                "effective_from": a_t,
                "resolution_date": None,
                "event_type": "CONTROL",
                "event_stage": "FIRST_ENTRY",
            },
            # M2(a): Active CONTINUATION at a_t + future CONTINUATION in (a_t, a_t+365d].
            {
                "issuer_id": "CONT_ACTIVE_AND_FUT",
                "event_date": date(2022, 1, 10),
                "effective_from": date(2022, 1, 10),
                "resolution_date": date(2023, 1, 10),
                "event_type": "CONTROL",
                "event_stage": "CONTINUATION",
            },
            {
                "issuer_id": "CONT_ACTIVE_AND_FUT",
                "event_date": date(2022, 8, 10),
                "effective_from": date(2022, 8, 10),
                "resolution_date": None,
                "event_type": "CONTROL",
                "event_stage": "CONTINUATION",
            },
            # M2(b): Future CONTINUATION ONLY in (a_t, a_t+365d] -> already_distressed=False, distress_target=0!
            {
                "issuer_id": "CONT_FUT_ONLY",
                "event_date": date(2022, 9, 1),
                "effective_from": date(2022, 9, 1),
                "resolution_date": None,
                "event_type": "TRADING_RESTRICTION",
                "event_stage": "CONTINUATION",
            },
        ]
    )
    out = build_annual_distress_targets(
        periods, regulatory_events=reg, as_of=date(2025, 1, 1)
    )
    by_id = {r["issuer_id"]: r for r in out.to_dicts()}
    assert by_id["FE_SAME_DAY"]["already_distressed_at_t"] is True
    assert by_id["FE_SAME_DAY"]["distress_target"] == 0
    assert by_id["CONT_ACTIVE_AND_FUT"]["already_distressed_at_t"] is True
    assert by_id["CONT_ACTIVE_AND_FUT"]["distress_target"] == 0
    assert by_id["CONT_FUT_ONLY"]["already_distressed_at_t"] is False
    assert by_id["CONT_FUT_ONLY"]["distress_target"] == 0

    # M6: Tight B-06 boundary on test_year=2022 (test_end = 2023-01-01 -> cutoff = 2023-05-01 = +120d).
    #   - Restatement at test_end + 120d (2023-05-01) MUST be visible.
    #   - Restatement at test_end + 121d (2023-05-02) MUST be blocked!
    b06_issuers = pl.DataFrame(
        {
            "issuer_id": ["B06_TIGHT"],
            "ticker": ["B06T"],
            "accounting_regime": ["CORPORATE"],
            "exchange": ["UPCOM"],
        }
    )
    b06_rows: list[dict[str, Any]] = []
    # FY2021 opening base
    _append_period_facts(
        b06_rows,
        issuer_id="B06_TIGHT",
        period_type="ANNUAL",
        fiscal_year=2021,
        fiscal_quarter=None,
        metrics=_metric_bundle(assets=100.0 * BILLION),
        effective_available_at=date(2022, 3, 25),
        revision_no=1,
    )
    # FY2022 rev 1 (2023-03-25): healthy NI
    _append_period_facts(
        b06_rows,
        issuer_id="B06_TIGHT",
        period_type="ANNUAL",
        fiscal_year=2022,
        fiscal_quarter=None,
        metrics=_metric_bundle(assets=100.0 * BILLION),
        effective_available_at=date(2023, 3, 25),
        revision_no=1,
    )
    # FY2022 rev 2 (exact test_end + 120d = 2023-05-01): distinct higher assets (200B) -> MUST be visible!
    _append_period_facts(
        b06_rows,
        issuer_id="B06_TIGHT",
        period_type="ANNUAL",
        fiscal_year=2022,
        fiscal_quarter=None,
        metrics=_metric_bundle(assets=200.0 * BILLION, distressed_profile=False),
        effective_available_at=date(2023, 5, 1),
        revision_no=2,
        filing_id="B06_REV2_120D",
    )
    # FY2022 rev 3 (test_end + 121d = 2023-05-02): distressed profile (negative NI) -> MUST be blocked!
    _append_period_facts(
        b06_rows,
        issuer_id="B06_TIGHT",
        period_type="ANNUAL",
        fiscal_year=2022,
        fiscal_quarter=None,
        metrics=_metric_bundle(assets=200.0 * BILLION, distressed_profile=True),
        effective_available_at=date(2023, 5, 2),
        revision_no=3,
        filing_id="B06_REV3_121D",
    )
    b06_splits = build_annual_pit_splits(
        _facts_df(b06_rows),
        b06_issuers,
        _reg_events_df([]),
        test_years=(2022,),
        as_of=date(2026, 11, 22),
        require_exact_filing=True,
    )
    b06_row = b06_splits[2022]["test"].row(0, named=True)
    assert b06_row["BS_TOTAL_ASSETS"] == pytest.approx(200.0 * BILLION)
    assert b06_row["roa"] > 0.0  # rev 2 (120d) visible; rev 3 (121d) blocked!
    assert b06_row["_period_available_at"] == date(2023, 5, 1)

    # M9: Ruling R14 — ContractViolationError raised INSIDE train_distress_model under strict_years=False
    # MUST propagate (never swallowed!). Passing taxonomy_version=None with mixed TT200 + TT99 rows in
    # train passes all upfront guards & build_annual_pit_splits, then fails inside train_distress_model.
    facts_p, issuers_p, reg_p = _build_walk_forward_panel(include_annual_only=False)
    mixed_tax_facts = facts_p.with_columns(
        pl.when((pl.col("issuer_id") == "QA00") & (pl.col("fiscal_year") == 2018))
        .then(pl.lit("VAS_TT99_2025"))
        .otherwise(pl.col("taxonomy_version"))
        .alias("taxonomy_version")
    )
    with pytest.raises(ContractViolationError, match="taxonomy_version"):
        evaluate_annual_walk_forward(
            mixed_tax_facts,
            issuers_p,
            reg_p,
            test_years=(2022,),
            as_of=date(2025, 12, 31),
            taxonomy_version=None,
            n_bootstrap=0,
            strict_years=False,
        )


def test_fix_r1_i3_i4_ruling_r19_pit_graduation_and_missing_altman_unique_issuers() -> (
    None
):
    """Fix Round 1 [I3, I4 / Ruling R19]: PIT per-fold annual-only graduation + common-sample unique_issuers parity."""
    facts_base, issuers_base, reg_base = _build_walk_forward_panel(
        include_annual_only=True
    )

    # I4 (Ruling R19): Add GRAD_AO — strictly annual-only through FY2023 (2024-05-01 cutoff),
    # then graduates to QUARTER reporting on 2024-07-25 (before FY2024 cutoff 2025-05-01 & terminal as_of).
    # Also add FY2024 ANNUAL rows for all existing issuers so test_years=(2022, 2023, 2024) all evaluate!
    extra_issuer = pl.DataFrame(
        {
            "issuer_id": ["GRAD_AO"],
            "ticker": ["GRAD"],
            "accounting_regime": ["CORPORATE"],
            "exchange": ["UPCOM"],
            "industry_snapshot_date": [date(2025, 11, 19)],
            "icb_code_level2": ["2700"],
            "icb_code_level3": ["2720"],
        }
    )
    issuers_grad = pl.concat([issuers_base, extra_issuer])

    extra_rows: list[dict[str, Any]] = []
    # Add FY2024 ANNUAL rows for existing 28 issuers.
    for idx, row in enumerate(issuers_base.to_dicts()):
        iid = str(row["issuer_id"])
        _append_period_facts(
            extra_rows,
            issuer_id=iid,
            period_type="ANNUAL",
            fiscal_year=2024,
            fiscal_quarter=None,
            metrics=_metric_bundle(
                assets=(100.0 + idx * 15.0) * BILLION,
                distressed_profile=(iid in {"QA17", "AO09"}),
                scale_jitter=1.35 + 0.01 * (idx % 5),
            ),
            effective_available_at=date(2025, 3, 20 + (idx % 7)),
        )
    # Add GRAD_AO FY2014..FY2024 ANNUAL rows + Q2 FY2024 QUARTER filing on 2024-07-25.
    for yr in range(2014, 2025):
        _append_period_facts(
            extra_rows,
            issuer_id="GRAD_AO",
            period_type="ANNUAL",
            fiscal_year=yr,
            fiscal_quarter=None,
            metrics=_metric_bundle(
                assets=250.0 * BILLION,
                distressed_profile=(yr == 2022),
                scale_jitter=1.0 + 0.03 * (yr - 2014),
            ),
            effective_available_at=date(yr + 1, 3, 24),
        )
    _append_period_facts(
        extra_rows,
        issuer_id="GRAD_AO",
        period_type="QUARTER",
        fiscal_year=2024,
        fiscal_quarter=2,
        metrics=_metric_bundle(assets=250.0 * BILLION),
        effective_available_at=date(2024, 7, 25),
    )

    extra_reg = _reg_events_df(
        [
            {
                "issuer_id": "GRAD_AO",
                "event_date": date(2023, 8, 1),
                "effective_from": date(2023, 8, 1),
                "resolution_date": date(2023, 12, 1),
                "event_type": "CONTROL",
                "event_stage": "FIRST_ENTRY",
            },
            {
                "issuer_id": "QA17",
                "event_date": date(2025, 7, 10),
                "effective_from": date(2025, 7, 10),
                "resolution_date": date(2025, 12, 10),
                "event_type": "CONTROL",
                "event_stage": "FIRST_ENTRY",
            },
            {
                "issuer_id": "AO09",
                "event_date": date(2025, 7, 15),
                "effective_from": date(2025, 7, 15),
                "resolution_date": date(2025, 12, 15),
                "event_type": "CONTROL",
                "event_stage": "FIRST_ENTRY",
            },
        ]
    )
    facts_grad = pl.concat([facts_base, _facts_df(extra_rows)])
    reg_grad = pl.concat([reg_base, extra_reg])

    # I3: Also drop BS_RETAINED_EARNINGS on AO00 & AO01 in FY2022 so Altman Z'' is missing on 2 AO rows!
    facts_grad = facts_grad.filter(
        ~(
            pl.col("issuer_id").is_in(["AO00", "AO01"])
            & (pl.col("period_type") == "ANNUAL")
            & (pl.col("fiscal_year") == 2022)
            & (pl.col("metric_id") == "BS_RETAINED_EARNINGS")
        )
    )

    report = evaluate_annual_walk_forward(
        facts_grad,
        issuers_grad,
        reg_grad,
        test_years=(2022, 2023, 2024),
        as_of=date(2026, 11, 22),
        features=ANNUAL_SECTOR_ADJUSTED_FEATURES,
        require_exact_filing=True,
        min_unique_positive_issuers=3,
        n_bootstrap=20,
        seed=42,
        strict_years=False,
    )
    assert report["evaluated_years"] == [2022, 2023, 2024]

    ao = report["annual_only_issuers"]
    # Terminal as_of (2026-11-22) excludes GRAD_AO (10 issuers), while PIT union includes GRAD_AO (11 issuers)!
    assert ao["issuer_count"] == 10
    assert ao["pit_union_issuer_count"] == 11
    assert ao["evaluated_issuer_count"] == 11

    # FY2022 (cutoff 2023-05-01): 11 PIT annual-only issuers (10 AO* + GRAD_AO); 2 missing Altman -> 9 common!
    ao_2022 = ao["per_year"]["2022"]
    assert ao_2022["pit_annual_only_issuer_count"] == 11
    assert ao_2022["total_rows"] == 11
    assert ao_2022["n_rows"] == 9
    assert (
        ao_2022["unique_issuers"] == 9
    )  # I3: common-sample unique_issuers <= n_rows (never 11!)
    assert ao_2022["unique_issuers"] <= ao_2022["n_rows"]
    assert ao_2022["n_positives"] == 2  # AO07 + GRAD_AO

    # FY2023 (cutoff 2024-05-01): GRAD_AO has not filed Q2 2024 yet (2024-07-25) -> still 11 PIT annual-only!
    ao_2023 = ao["per_year"]["2023"]
    assert ao_2023["pit_annual_only_issuer_count"] == 11
    assert ao_2023["n_rows"] == 11
    assert ao_2023["unique_issuers"] == 11

    # FY2024 (cutoff 2025-05-01): GRAD_AO filed Q2 2024 on 2024-07-25 -> graduated! Excluded from FY2024 AO slice!
    ao_2024 = ao["per_year"]["2024"]
    assert ao_2024["pit_annual_only_issuer_count"] == 10
    assert ao_2024["n_rows"] == 10
    assert ao_2024["unique_issuers"] == 10

    # All-issuers FY2022 also enforces common-sample unique_issuers <= n_rows (29 total - 2 missing Altman = 27).
    all_2022 = report["all_issuers"]["per_year"]["2022"]
    assert all_2022["total_rows"] == 29
    assert all_2022["n_rows"] == 27
    assert all_2022["unique_issuers"] == 27
    assert all_2022["unique_issuers"] <= all_2022["n_rows"]
