"""Deterministic TT99 reclassification bridge (T2) and IMF reverse stress probe (T5).

Extracted from ``finintel.agents.tools`` to keep every module cleanly below
the 1,000 LOC mechanical ceiling (``CONSTRAINTS.md``). Re-exported publicly from
``finintel.agents.tools``.

Verified Sources:
- IMF Working Paper WP/15/216 (``src/finintel/analytics/stress_test.py``).
- Circular 99/2025/TT-BTC (``src/finintel/analytics/tt99_diagnostics.py``).
- Spec v3 §6.3, B-09, B-10.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date
from pathlib import Path
from typing import Any

import duckdb
import polars as pl

from finintel.agents.state import json_safe
from finintel.analytics.stress_fx import (
    attach_fx_debt_exposure_pit,
    load_fx_debt_exposure_from_roots,
)
from finintel.analytics.stress_test import (
    REQUIRED_STRESS_COLUMNS,
    StressScenario,
    simulate_financial_stress,
)
from finintel.analytics.tt99_diagnostics import (
    TT99_RF03_COMPARABILITY_NOTE_VI,
    TT99_TAXONOMY_VERSION,
)
from finintel.serving.queries import DashboardQueryService
from finintel.serving.queries._cache import (
    _available_table_columns,
    _select_existing_columns,
)
from finintel.serving.queries._helpers import (
    build_port_candidate_roots,
    opt_finite_float,
)
from finintel.storage.repository import ParquetRepository
from finintel.storage.schemas import RATIOS_TABLE

_TT99_FACT_METRICS: tuple[str, ...] = (
    "BS_CASH_AND_EQUIVALENTS",
    "BS_SHORT_TERM_INVESTMENTS",
    "BS_SHORT_TERM_RECEIVABLES",
    "BS_TRADE_RECEIVABLES_ST",
    "BS_OTHER_RECEIVABLES_ST",
    "BS_SHORT_TERM_LOANS_RECEIVABLE",
    "BS_CURRENT_LIABILITIES",
    "BS_SHORT_TERM_BORROWINGS",
    "BS_LONG_TERM_BORROWINGS",
    "BS_CONVERTIBLE_BONDS",
)

_STRESS_FLOAT_COLS: frozenset[str] = frozenset(
    {
        "net_revenue_ttm",
        "gross_profit_ttm",
        "cogs_ttm",
        "cfo_ttm",
        "borrowing_cost_ttm",
        "total_debt",
        "ebit_ttm",
        "gross_margin",
        "effective_tax_rate",
        "interest_coverage",
        "floating_debt_ratio",
        "net_fx_debt_vnd",
    }
)


def read_optional_table(
    pinned: ParquetRepository,
    table_name: str,
    *,
    columns: Sequence[str] | None = None,
    filters: dict[str, Any] | None = None,
    connection: duckdb.DuckDBPyConnection | None = None,
) -> pl.DataFrame:
    """Read an optional Parquet/DuckLake table with zero-row schema check."""
    avail = _available_table_columns(pinned, table_name, connection=connection)
    if not avail:
        return pl.DataFrame()
    selected = _select_existing_columns(columns, avail) if columns else sorted(avail)
    if not selected:
        return pl.DataFrame()
    try:
        return pinned.read_table(
            table_name,
            columns=selected,
            filters=filters,
            connection=connection,
        )
    except FileNotFoundError:
        return pl.DataFrame()


def _extract_period_fact_map(
    facts: pl.DataFrame, target_date: date
) -> tuple[dict[str, float | None], list[str]]:
    sub = facts.filter(pl.col("period_end_date") == target_date)
    if sub.is_empty():
        return {}, []
    sort_cols = [
        c for c in ("metric_id", "revision_no", "filing_id") if c in sub.columns
    ]
    dedup = sub.sort(sort_cols).unique(subset=["metric_id"], keep="last")
    values: dict[str, float | None] = {}
    filing_ids: list[str] = []
    for row in dedup.to_dicts():
        mid = str(row.get("metric_id") or "")
        if mid:
            values[mid] = opt_finite_float(row.get("value"))
        fid = row.get("filing_id")
        if isinstance(fid, str) and fid and fid not in filing_ids:
            filing_ids.append(fid)
    return values, filing_ids


def _compute_bridge_snapshot(
    values: Mapping[str, float | None],
) -> dict[str, float | None]:
    cash = values.get("BS_CASH_AND_EQUIVALENTS")
    st_inv = values.get("BS_SHORT_TERM_INVESTMENTS")
    st_rec = values.get("BS_SHORT_TERM_RECEIVABLES")
    if st_rec is None:
        trade_rec = values.get("BS_TRADE_RECEIVABLES_ST")
        other_rec = values.get("BS_OTHER_RECEIVABLES_ST")
        if trade_rec is not None and other_rec is not None:
            st_rec = trade_rec + other_rec
        else:
            st_rec = trade_rec
    curr_liab = values.get("BS_CURRENT_LIABILITIES")
    debt_parts: list[float] = []
    for m in (
        "BS_SHORT_TERM_BORROWINGS",
        "BS_LONG_TERM_BORROWINGS",
        "BS_CONVERTIBLE_BONDS",
    ):
        v = values.get(m)
        if v is not None:
            debt_parts.append(v)
    total_debt = sum(debt_parts) if debt_parts else None

    pure_cash_ratio = (
        cash / curr_liab
        if (curr_liab is not None and curr_liab > 0.0 and cash is not None)
        else None
    )
    canonical_cash_ratio = (
        (cash + st_inv) / curr_liab
        if (
            curr_liab is not None
            and curr_liab > 0.0
            and cash is not None
            and st_inv is not None
        )
        else pure_cash_ratio
    )
    cash_ratio_gap = (
        canonical_cash_ratio - pure_cash_ratio
        if canonical_cash_ratio is not None and pure_cash_ratio is not None
        else None
    )
    net_debt_pure_cash = (
        total_debt - cash if (total_debt is not None and cash is not None) else None
    )
    canonical_net_debt = (
        total_debt - (cash + st_inv)
        if (total_debt is not None and cash is not None and st_inv is not None)
        else net_debt_pure_cash
    )
    net_debt_gap = (
        net_debt_pure_cash - canonical_net_debt
        if net_debt_pure_cash is not None and canonical_net_debt is not None
        else None
    )
    return {
        "cash_vnd": cash,
        "st_investments_vnd": st_inv,
        "st_receivables_vnd": st_rec,
        "st_loans_receivable_vnd": values.get("BS_SHORT_TERM_LOANS_RECEIVABLE"),
        "current_liabilities_vnd": curr_liab,
        "total_debt_vnd": total_debt,
        "pure_cash_ratio": pure_cash_ratio,
        "canonical_cash_ratio": canonical_cash_ratio,
        "cash_ratio_gap": cash_ratio_gap,
        "net_debt_pure_cash_vnd": net_debt_pure_cash,
        "canonical_net_debt_vnd": canonical_net_debt,
        "net_debt_gap_vnd": net_debt_gap,
    }


def check_tt99_reclassification(
    pinned: ParquetRepository,
    *,
    issuer_id: str,
    statement_scope: str,
    as_of: date,
    has_rf03: bool = False,
    connection: duckdb.DuckDBPyConnection | None = None,
) -> dict[str, object]:
    """T2: Dynamic TT99 (2025Q4 -> 2026Q1+) pure-cash vs ST-investments/receivables bridge."""
    facts_table = "financial_facts.parquet"
    avail = _available_table_columns(pinned, facts_table, connection=connection)
    if not avail:
        facts_table = "latest_facts.parquet"
        avail = _available_table_columns(pinned, facts_table, connection=connection)
    facts = pl.DataFrame()
    if avail:
        facts = read_optional_table(
            pinned,
            facts_table,
            columns=(
                "period_end_date",
                "period_type",
                "metric_id",
                "taxonomy_version",
                "revision_no",
                "filing_id",
                "value",
            ),
            filters={
                "issuer_id": issuer_id,
                "statement_scope": statement_scope,
                "metric_id": list(_TT99_FACT_METRICS),
            },
            connection=connection,
        )
        if not facts.is_empty() and "period_end_date" in facts.columns:
            facts = facts.filter(
                pl.col("period_end_date").is_not_null()
                & (pl.col("period_end_date") <= as_of)
            )

    if facts.is_empty():
        return {
            "has_tt99_period": False,
            "baseline_period_end_date": None,
            "current_period_end_date": None,
            "baseline": {},
            "current": {},
            "deltas": {},
            "reclassification_artifact_suspected": False,
            "rf03_comparability_warning": False,
            "comparability_note_vi": None,
            "filing_ids": [],
        }

    tt99_cut = date(2026, 1, 1)
    tt99_mask = (
        (pl.col("taxonomy_version") == TT99_TAXONOMY_VERSION)
        | (pl.col("period_end_date") >= tt99_cut)
        if "taxonomy_version" in facts.columns
        else (pl.col("period_end_date") >= tt99_cut)
    )
    tt99_dates = (
        facts.filter(tt99_mask)
        .get_column("period_end_date")
        .drop_nulls()
        .unique()
        .sort()
        .to_list()
    )
    pre_dates = (
        facts.filter(~tt99_mask)
        .get_column("period_end_date")
        .drop_nulls()
        .unique()
        .sort()
        .to_list()
    )
    has_tt99 = bool(tt99_dates)
    cur_date: date | None = (
        tt99_dates[-1] if tt99_dates else (pre_dates[-1] if pre_dates else None)
    )
    base_date: date | None = (
        pre_dates[-1]
        if (tt99_dates and pre_dates)
        else (pre_dates[-2] if len(pre_dates) >= 2 else None)
    )

    cur_vals, cur_fids = (
        _extract_period_fact_map(facts, cur_date)
        if isinstance(cur_date, date)
        else ({}, [])
    )
    base_vals, base_fids = (
        _extract_period_fact_map(facts, base_date)
        if isinstance(base_date, date)
        else ({}, [])
    )
    cur_bridge = _compute_bridge_snapshot(cur_vals) if cur_vals else {}
    base_bridge = _compute_bridge_snapshot(base_vals) if base_vals else {}

    def _diff(k: str) -> float | None:
        cv, bv = cur_bridge.get(k), base_bridge.get(k)
        return (cv - bv) if (cv is not None and bv is not None) else None

    st_inv_delta = _diff("st_investments_vnd")
    st_rec_delta = _diff("st_receivables_vnd")
    pure_cash_delta = _diff("cash_vnd")
    cash_gap = cur_bridge.get("cash_ratio_gap")
    cur_st_inv = cur_bridge.get("st_investments_vnd")
    suspected = bool(
        has_tt99
        and cur_st_inv is not None
        and cur_st_inv > 0.0
        and (
            (
                st_inv_delta is not None
                and st_inv_delta > 0.0
                and st_rec_delta is not None
                and st_rec_delta < 0.0
            )
            or (
                cash_gap is not None
                and cash_gap >= 0.15
                and (
                    st_inv_delta is None
                    or st_inv_delta > max(0.0, pure_cash_delta or 0.0)
                )
            )
        )
    )
    return {
        "has_tt99_period": has_tt99,
        "baseline_period_end_date": (
            base_date.isoformat() if isinstance(base_date, date) else None
        ),
        "current_period_end_date": (
            cur_date.isoformat() if isinstance(cur_date, date) else None
        ),
        "baseline": base_bridge,
        "current": cur_bridge,
        "deltas": {
            "st_investments_delta_vnd": st_inv_delta,
            "st_receivables_delta_vnd": st_rec_delta,
            "pure_cash_delta_vnd": pure_cash_delta,
            "pure_cash_ratio_delta": _diff("pure_cash_ratio"),
            "canonical_cash_ratio_delta": _diff("canonical_cash_ratio"),
        },
        "reclassification_artifact_suspected": suspected,
        "rf03_comparability_warning": bool(has_tt99 and has_rf03),
        "comparability_note_vi": TT99_RF03_COMPARABILITY_NOTE_VI if has_tt99 else None,
        "filing_ids": list(dict.fromkeys([*cur_fids, *base_fids])),
    }


def run_in_memory_stress(
    stress_inputs: Mapping[str, object],
    scenario: StressScenario,
) -> dict[str, object]:
    """Run IMF WP/15/216 ``simulate_financial_stress`` purely in memory (zero DuckLake read)."""
    if not stress_inputs:
        return {
            "scenario_name": scenario.name,
            "evaluable": False,
            "stressed_interest_coverage": None,
            "stressed_interest_coverage_flag": "MISSING_INPUT",
            "baseline_debt_at_risk": None,
            "stressed_debt_at_risk": None,
            "newly_distressed_under_shock": None,
            "fx_coverage_status": "NOT_DISCLOSED",
        }
    row_dict: dict[str, object] = {}
    schema_map: dict[str, pl.DataType] = {}
    for col in (*REQUIRED_STRESS_COLUMNS, "floating_debt_ratio", "net_fx_debt_vnd"):
        raw = stress_inputs.get(col)
        if col == "period_end_date":
            row_dict[col] = (
                raw
                if isinstance(raw, date)
                else (date.fromisoformat(raw) if isinstance(raw, str) and raw else None)
            )
            schema_map[col] = pl.Date()
        elif col in _STRESS_FLOAT_COLS:
            row_dict[col] = opt_finite_float(raw)
            schema_map[col] = pl.Float64()
        else:
            row_dict[col] = str(raw) if raw is not None else None
            schema_map[col] = pl.String()

    out = simulate_financial_stress(
        pl.DataFrame([row_dict], schema=schema_map), scenario
    ).row(0, named=True)
    return {
        "scenario_name": scenario.name,
        "evaluable": True,
        "interest_rate_shock_bps": float(scenario.interest_rate_shock_bps),
        "revenue_shock_pct": float(scenario.revenue_shock_pct),
        "gross_margin_shock_pp": float(scenario.gross_margin_shock_pp),
        "dso_shock_days": float(scenario.dso_shock_days),
        "dio_shock_days": float(scenario.dio_shock_days),
        "fx_depreciation_pct": float(scenario.fx_depreciation_pct),
        "stressed_interest_coverage": opt_finite_float(
            out.get("stressed_interest_coverage")
        ),
        "stressed_interest_coverage_flag": (
            str(out["stressed_interest_coverage_flag"])
            if out.get("stressed_interest_coverage_flag") is not None
            else None
        ),
        "stressed_ebit_ttm": opt_finite_float(out.get("stressed_ebit_ttm")),
        "stressed_borrowing_cost_ttm": opt_finite_float(
            out.get("stressed_borrowing_cost_ttm")
        ),
        "stressed_cfo_ttm": opt_finite_float(out.get("stressed_cfo_ttm")),
        "stressed_total_debt": opt_finite_float(out.get("stressed_total_debt")),
        "baseline_debt_at_risk": (
            bool(out["baseline_debt_at_risk"])
            if out.get("baseline_debt_at_risk") is not None
            else None
        ),
        "stressed_debt_at_risk": (
            bool(out["stressed_debt_at_risk"])
            if out.get("stressed_debt_at_risk") is not None
            else None
        ),
        "newly_distressed_under_shock": (
            bool(out["newly_distressed_under_shock"])
            if out.get("newly_distressed_under_shock") is not None
            else None
        ),
        "fx_coverage_status": str(out.get("fx_coverage_status") or "NOT_DISCLOSED"),
    }


def _is_icr_breached(res: Mapping[str, object]) -> bool:
    icr = opt_finite_float(res.get("stressed_interest_coverage"))
    return (
        (icr < 1.0)
        if icr is not None
        else bool(res.get("stressed_debt_at_risk") is True)
    )


def run_reverse_stress_probe(
    service: DashboardQueryService,
    pinned: ParquetRepository,
    *,
    issuer_id: str,
    ticker: str,
    statement_scope: str,
    period_type: str,
    as_of: date,
    port_data_root: Path | None = None,
    connection: duckdb.DuckDBPyConnection | None = None,
) -> tuple[dict[str, object], dict[str, object]]:
    """T5: Binary-search reverse stress probe + freeze 15 REQUIRED_STRESS_COLUMNS."""
    cols = list(
        dict.fromkeys(
            ("issuer_id", "ticker", *REQUIRED_STRESS_COLUMNS, "floating_debt_ratio")
        )
    )
    ratios = read_optional_table(
        pinned,
        RATIOS_TABLE,
        columns=cols,
        filters={
            "issuer_id": issuer_id,
            "statement_scope": statement_scope,
            "period_type": period_type,
        },
        connection=connection,
    )
    if not ratios.is_empty() and "period_end_date" in ratios.columns:
        ratios = ratios.filter(
            pl.col("period_end_date").is_not_null()
            & (pl.col("period_end_date") <= as_of)
        ).sort("period_end_date")
    if ratios.is_empty() or not all(
        col in ratios.columns for col in REQUIRED_STRESS_COLUMNS
    ):
        return (
            {
                "evaluable": False,
                "reason": "MISSING_STRESS_INPUTS",
                "fx_depreciation_pct_status": "ABSTAIN: NOT_DISCLOSED",
            },
            {},
        )

    latest_df = ratios.tail(1)
    resolved_date = latest_df.row(0, named=True).get("period_end_date")
    roots = build_port_candidate_roots(
        service.repository._source, pinned._source, port_data_root=port_data_root
    )
    fx_df = load_fx_debt_exposure_from_roots(roots, issuer_ids=[issuer_id])
    latest_df = (
        attach_fx_debt_exposure_pit(
            latest_df,
            fx_df,
            as_of=resolved_date,
            statement_scope=statement_scope,
            period_type=period_type,
        )
        if isinstance(resolved_date, date)
        else latest_df.with_columns(
            pl.lit(None, dtype=pl.Float64).alias("net_fx_debt_vnd")
        )
    )
    raw_row = latest_df.row(0, named=True)
    frozen: dict[str, object] = {"issuer_id": issuer_id, "ticker": ticker}
    for col in (*REQUIRED_STRESS_COLUMNS, "floating_debt_ratio", "net_fx_debt_vnd"):
        frozen[col] = json_safe(raw_row.get(col))

    raw_floating = opt_finite_float(frozen.get("floating_debt_ratio"))
    floating_used = raw_floating if raw_floating is not None else 0.5
    baseline = run_in_memory_stress(
        frozen, StressScenario(name="baseline", floating_debt_ratio=floating_used)
    )
    standard = run_in_memory_stress(
        frozen,
        StressScenario(
            name="standard_probe",
            interest_rate_shock_bps=200.0,
            revenue_shock_pct=-0.15,
            floating_debt_ratio=floating_used,
        ),
    )

    ir_breakeven: float | None = None
    if _is_icr_breached(baseline):
        ir_breakeven = 0.0
    elif _is_icr_breached(
        run_in_memory_stress(
            frozen,
            StressScenario(
                name="ir_max",
                interest_rate_shock_bps=800.0,
                floating_debt_ratio=floating_used,
            ),
        )
    ):
        lo, hi = 0.0, 800.0
        for _ in range(12):
            mid = (lo + hi) / 2.0
            probe = run_in_memory_stress(
                frozen,
                StressScenario(
                    name="ir_mid",
                    interest_rate_shock_bps=mid,
                    floating_debt_ratio=floating_used,
                ),
            )
            if _is_icr_breached(probe):
                hi = mid
            else:
                lo = mid
        ir_breakeven = round(hi, 1)

    rev_breakeven: float | None = None
    if _is_icr_breached(baseline):
        rev_breakeven = 0.0
    elif _is_icr_breached(
        run_in_memory_stress(
            frozen,
            StressScenario(
                name="rev_max",
                revenue_shock_pct=-0.40,
                floating_debt_ratio=floating_used,
            ),
        )
    ):
        lo_d, hi_d = 0.0, 0.40
        for _ in range(12):
            mid_d = (lo_d + hi_d) / 2.0
            probe = run_in_memory_stress(
                frozen,
                StressScenario(
                    name="rev_mid",
                    revenue_shock_pct=-mid_d,
                    floating_debt_ratio=floating_used,
                ),
            )
            if _is_icr_breached(probe):
                hi_d = mid_d
            else:
                lo_d = mid_d
        rev_breakeven = round(-hi_d, 4)

    has_fx = opt_finite_float(frozen.get("net_fx_debt_vnd")) is not None
    return (
        {
            "evaluable": True,
            "period_end_date": frozen.get("period_end_date"),
            "floating_debt_ratio_used": floating_used,
            "baseline": baseline,
            "standard_probe": standard,
            "breakeven_interest_rate_shock_bps": ir_breakeven,
            "breakeven_revenue_shock_pct": rev_breakeven,
            "fx_depreciation_pct_status": (
                "AVAILABLE" if has_fx else "ABSTAIN: NOT_DISCLOSED"
            ),
        },
        frozen,
    )


__all__ = [
    "check_tt99_reclassification",
    "read_optional_table",
    "run_in_memory_stress",
    "run_reverse_stress_probe",
]
