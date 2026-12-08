"""Calculate the Layer 4 ratio catalog with VAS boundary flags.

Verified Sources:
    https://github.com/JerBouma/FinanceToolkit/blob/main/financetoolkit/ratios/profitability_model.py
    https://github.com/JerBouma/FinanceToolkit/blob/main/financetoolkit/ratios/liquidity_model.py
    https://github.com/JerBouma/FinanceToolkit/blob/main/financetoolkit/ratios/solvency_model.py
    https://github.com/JerBouma/FinanceToolkit/blob/main/financetoolkit/ratios/efficiency_model.py
    Rouen, E., So, E. C., & Wang, C. C. Y. (2021). "Core Earnings: New Data and Evidence."
    Journal of Financial Economics, Vol. 142, Issue 3, pp. 1068-1091.
    Schilit, H. M., Perler, J., & Engelhart, Y. (2018). Financial Shenanigans (4th Ed., McGraw-Hill).
    Dechow, P. M., Ge, W., Larson, C. R., & Sloan, R. G. (2011). "Predicting Material Accounting
    Misstatements." Contemporary Accounting Research, Vol. 28, Issue 1, pp. 17-82.
    Chow, J. T. S. (2015). "Stress Testing Corporate Balance Sheets in Emerging Markets."
    IMF Working Paper WP/15/216 (https://www.elibrary.imf.org).
    Reuse independent formula expressions. VAS rules require both equity
    endpoints to be positive for ROE; point-in-time leverage requires
    positive current equity. Zero interest produces
    a dedicated flag. TT200/TT99 comparability comes from normalized facts.
    https://vanban.chinhphu.vn/?docid=178998&lang=vi&pageid=27160
    https://congbao.chinhphu.vn/van-ban/thong-tu-so-99-2025-tt-btc-46529/59658.htm
    docs/layers/LAYER_2_NORMALIZATION.md (L138 SIGNED_EXPENSE convention).
"""

from enum import StrEnum

import polars as pl

from finintel.analytics.intermediates import (
    ASSETS,
    CAPITAL_INPUTS,
    CASH,
    CASH_INPUTS,
    CFO,
    COGS,
    CORE_PROFIT_INPUTS,
    CORPORATE,
    CURRENT_ASSETS,
    CURRENT_LIABILITIES,
    DEBT_INPUTS,
    EARNINGS,
    EBITDA_INPUTS,
    EBIT_INPUTS,
    EBT,
    EPS_INPUTS,
    EQUITY,
    FCF_INPUTS,
    GROSS_PROFIT,
    INVENTORY,
    LIABILITIES,
    NOPAT_INPUTS,
    OPERATING_PROFIT,
    PARENT_EARNINGS,
    PARENT_INPUTS,
    PAYABLES,
    REVENUE,
    TRADE_RECEIVABLES,
    average,
    cross_taxonomy,
    input_has,
)
from finintel.analytics.tt99_diagnostics import tt99_ratio_fields
from finintel.storage.schemas import (
    CORE_RATIOS as CORE_RATIOS,
    EXTRA_RATIOS as EXTRA_RATIOS,
    FORENSIC_RATIOS as FORENSIC_RATIOS,
    V3_RATIOS as V3_RATIOS,
)


class RatioStatusFlag(StrEnum):
    MISSING_INPUT = "MISSING_INPUT"
    MISSING_PRIOR_YEAR_BASE = "MISSING_PRIOR_YEAR_BASE"
    MIXED_TAXONOMY = "MIXED_TAXONOMY"
    NEGATIVE_OR_ZERO_EQUITY = "NEGATIVE_OR_ZERO_EQUITY"
    NON_POSITIVE_INVESTED_CAPITAL = "NON_POSITIVE_INVESTED_CAPITAL"
    NON_POSITIVE_EBITDA = "NON_POSITIVE_EBITDA"
    NO_INTEREST_EXPENSE = "NO_INTEREST_EXPENSE"
    ZERO_OR_NEGATIVE_DENOMINATOR = "ZERO_OR_NEGATIVE_DENOMINATOR"
    TINY_DENOMINATOR = "TINY_DENOMINATOR"
    DERIVED_Q4_INPUT = "DERIVED_Q4_INPUT"
    VALID = "VALID"
    NOT_APPLICABLE_FOR_REGIME = "NOT_APPLICABLE_FOR_REGIME"
    NON_POSITIVE_BASE_PERIOD = "NON_POSITIVE_BASE_PERIOD"
    MISSING_DEPRECIATION_DIRECT_CF = "MISSING_DEPRECIATION_DIRECT_CF"
    NUMERIC_OVERFLOW = "NUMERIC_OVERFLOW"


Flag = RatioStatusFlag
USABLE_FLAGS = [Flag.VALID.value, Flag.DERIVED_Q4_INPUT.value]
MIN_REVENUE_DENOMINATOR_VND = 1_000_000_000.0
MIN_INTEREST_DENOMINATOR_VND = 100_000_000.0
# Minimum annual turnover (0.01x/year = 100-year / 36,500-day ceiling per
# component) required to convert inventory/receivables/payables turnover into
# DIO/DSO/DPO days. With each valid component bounded in (0, 36,500],
# cash_conversion_cycle = DIO + DSO - DPO satisfies |CCC| <= 73,000 (< 100,000).
MIN_TURNOVER_FOR_DAYS: float = 0.01


def _has_bad_endpoint(name: str) -> pl.Expr:
    return pl.col(name).is_not_null() & (
        (pl.col(name) <= 0) | (pl.col(f"{name}_prior") <= 0).fill_null(False)
    )


def _ratio(
    name: str,
    numerator: pl.Expr,
    denominator: pl.Expr,
    *inputs: str,
    prior: tuple[str, ...] = (),
    current_input: pl.Expr | None = None,
    universal: bool = False,
    boundary: tuple[pl.Expr, Flag] | None = None,
    depreciation_guard: pl.Expr | None = None,
    cross_guard: pl.Expr | None = None,
    tiny_floor: float | None = None,
) -> list[pl.Expr]:
    """Return N/D and its status. Never divide by a nonpositive denominator.

    Inputs identify the canonical amounts used. A missing opening fiscal
    period has its own status. Known incompatible amounts can be null due to
    the taxonomy guard and retain that reason.
    """
    c = pl.col
    operands = (*inputs, *(f"{metric}_prior" for metric in prior))
    mixed = input_has("mixed", *operands)
    missing_prior = pl.lit(False)
    if prior:
        mixed = mixed | (
            cross_guard if cross_guard is not None else cross_taxonomy(*prior)
        )
        current = numerator if current_input is None else current_input
        missing_prior = c("_prior_end").is_null() & current.is_not_null()
    special, special_flag = boundary or (
        pl.lit(False),
        Flag.ZERO_OR_NEGATIVE_DENOMINATOR,
    )
    missing_dep = (
        depreciation_guard if depreciation_guard is not None else pl.lit(False)
    )
    quotient = numerator / denominator
    status = (
        pl.when(pl.lit(not universal) & ~CORPORATE)
        .then(pl.lit(Flag.NOT_APPLICABLE_FOR_REGIME.value))
        .when(mixed)
        .then(pl.lit(Flag.MIXED_TAXONOMY.value))
        .when(
            pl.lit(special_flag == Flag.NEGATIVE_OR_ZERO_EQUITY)
            & special
            & numerator.is_not_null()
        )
        .then(pl.lit(Flag.NEGATIVE_OR_ZERO_EQUITY.value))
        .when(missing_dep)
        .then(pl.lit(Flag.MISSING_DEPRECIATION_DIRECT_CF.value))
        .when(missing_prior)
        .then(pl.lit(Flag.MISSING_PRIOR_YEAR_BASE.value))
        .when(numerator.is_null() | denominator.is_null())
        .then(pl.lit(Flag.MISSING_INPUT.value))
        .when(~numerator.is_finite() | ~denominator.is_finite())
        .then(pl.lit(Flag.NUMERIC_OVERFLOW.value))
        .when(special)
        .then(pl.lit(special_flag.value))
        .when(denominator <= 0)
        .then(pl.lit(Flag.ZERO_OR_NEGATIVE_DENOMINATOR.value))
        .when(
            pl.lit(tiny_floor is not None)
            & (denominator < (tiny_floor if tiny_floor is not None else 0.0))
        )
        .then(pl.lit(Flag.TINY_DENOMINATOR.value))
        .when(~quotient.is_finite())
        .then(pl.lit(Flag.NUMERIC_OVERFLOW.value))
        .when(input_has("derived", *operands))
        .then(pl.lit(Flag.DERIVED_Q4_INPUT.value))
        .otherwise(pl.lit(Flag.VALID.value))
    )
    return [
        pl.when(status.is_in(USABLE_FLAGS)).then(quotient).cast(pl.Float64).alias(name),
        status.alias(f"{name}_flag"),
    ]


def _growth(
    name: str,
    amount: str,
    *inputs: str,
    universal: bool = False,
    cross_guard: pl.Expr | None = None,
    tiny_floor: float | None = None,
) -> list[pl.Expr]:
    """Compute (current − prior)/prior from a known positive same-slot base."""
    current, prior = pl.col(amount), pl.col(f"{amount}_prior")
    return _ratio(
        name,
        current - prior,
        prior,
        *inputs,
        prior=inputs,
        current_input=current,
        universal=universal,
        boundary=(prior <= 0, Flag.NON_POSITIVE_BASE_PERIOD),
        cross_guard=cross_guard,
        tiny_floor=tiny_floor,
    )


def _days_and_cycle(frame: pl.DataFrame) -> pl.DataFrame:
    """Convert turnovers to 365/turnover and compute DIO + DSO − DPO.

    Preserve upstream non-usable turnover flags first. Missing, non-finite,
    nonpositive, or sub-floor (< MIN_TURNOVER_FOR_DAYS) turnovers produce null
    days and cascade the offending status to cash_conversion_cycle.
    """
    c = pl.col
    days: list[pl.Expr] = []
    for name, turnover in (
        ("dio", "inventory_turnover"),
        ("dso", "receivables_turnover"),
        ("dpo", "payables_turnover"),
    ):
        turnover_flag = c(f"{turnover}_flag")
        value = c(turnover).cast(pl.Float64)
        quotient = 365.0 / value
        status = (
            pl.when(turnover_flag.is_not_null() & ~turnover_flag.is_in(USABLE_FLAGS))
            .then(turnover_flag)
            .when(turnover_flag.is_null() | value.is_null())
            .then(pl.lit(Flag.MISSING_INPUT.value))
            .when(~value.is_finite())
            .then(pl.lit(Flag.NUMERIC_OVERFLOW.value))
            .when(value <= 0)
            .then(pl.lit(Flag.ZERO_OR_NEGATIVE_DENOMINATOR.value))
            .when(value < MIN_TURNOVER_FOR_DAYS)
            .then(pl.lit(Flag.TINY_DENOMINATOR.value))
            .when(~quotient.is_finite())
            .then(pl.lit(Flag.NUMERIC_OVERFLOW.value))
            .otherwise(turnover_flag)
        )
        days.extend(
            [
                pl.when(status.is_in(USABLE_FLAGS))
                .then(quotient)
                .cast(pl.Float64)
                .alias(name),
                status.alias(f"{name}_flag"),
            ]
        )
    flags = [c(f"{name}_flag") for name in ("dio", "dso", "dpo")]
    errors = [pl.when(~flag.is_in(USABLE_FLAGS)).then(flag) for flag in flags]
    cycle = c("dio") + c("dso") - c("dpo")
    return frame.with_columns(days).with_columns(
        pl.when(cycle.is_finite())
        .then(cycle)
        .cast(pl.Float64)
        .alias("cash_conversion_cycle"),
        pl.coalesce(
            *errors,
            pl.when(~cycle.is_finite()).then(pl.lit(Flag.NUMERIC_OVERFLOW.value)),
            pl.when(
                pl.any_horizontal(
                    *(flag == Flag.DERIVED_Q4_INPUT.value for flag in flags)
                )
            ).then(pl.lit(Flag.DERIVED_Q4_INPUT.value)),
            pl.lit(Flag.VALID.value),
        ).alias("cash_conversion_cycle_flag"),
    )


def calculate_ratios(periods: pl.DataFrame) -> pl.DataFrame:
    """Add the 29 value/flag pairs, day counts and YoY growth to accounting periods.

    Canonical metric IDs and formulas are paired below. Missing inputs and
    nonpositive denominators are handled consistently by the ratio helper.
    """
    c = pl.col
    equity_guard = (_has_bad_endpoint(EQUITY), Flag.NEGATIVE_OR_ZERO_EQUITY)
    leverage_equity_guard = (
        c(EQUITY) <= 0,
        Flag.NEGATIVE_OR_ZERO_EQUITY,
    )
    missing_ebitda_dep = c("ebitda_flag") == Flag.MISSING_DEPRECIATION_DIRECT_CF.value
    net_debt_inputs = (*DEBT_INPUTS, *CASH_INPUTS)
    revenue, earnings, cfo = c(REVENUE), c(EARNINGS), c(CFO)
    ebit, ebitda = c("ebit_ttm"), c("ebitda_ttm")
    debt, net_debt = c("total_debt"), c("net_debt")
    interest, cogs = c("_borrowing_cost_ttm"), c(COGS).abs()
    return _days_and_cycle(
        periods.with_columns(
            *_ratio("gross_margin", c(GROSS_PROFIT), revenue, GROSS_PROFIT, REVENUE),
            *_ratio(
                "ebit_margin",
                ebit,
                revenue,
                *EBIT_INPUTS,
                REVENUE,
                tiny_floor=MIN_REVENUE_DENOMINATOR_VND,
            ),
            *_ratio(
                "ebitda_margin",
                ebitda,
                revenue,
                *EBITDA_INPUTS,
                REVENUE,
                depreciation_guard=missing_ebitda_dep & revenue.is_not_null(),
            ),
            *_ratio(
                "operating_margin",
                c(OPERATING_PROFIT),
                revenue,
                OPERATING_PROFIT,
                REVENUE,
            ),
            *_ratio("net_profit_margin", earnings, revenue, EARNINGS, REVENUE),
            *_ratio(
                "roa",
                earnings,
                average(ASSETS),
                EARNINGS,
                ASSETS,
                prior=(ASSETS,),
                universal=True,
            ),
            *_ratio(
                "roe_total",
                earnings,
                average(EQUITY),
                EARNINGS,
                EQUITY,
                prior=(EQUITY,),
                boundary=equity_guard,
                universal=True,
            ),
            *_ratio(
                "roe_parent",
                c(PARENT_EARNINGS),
                average("parent_equity"),
                PARENT_EARNINGS,
                *PARENT_INPUTS,
                prior=PARENT_INPUTS,
                universal=True,
                boundary=(
                    _has_bad_endpoint("parent_equity"),
                    Flag.NEGATIVE_OR_ZERO_EQUITY,
                ),
            ),
            *_ratio(
                "roic",
                c("nopat_ttm"),
                average("invested_capital"),
                *NOPAT_INPUTS,
                *CAPITAL_INPUTS,
                prior=CAPITAL_INPUTS,
                boundary=(
                    _has_bad_endpoint("invested_capital"),
                    Flag.NON_POSITIVE_INVESTED_CAPITAL,
                ),
            ),
            *_ratio(
                "current_ratio",
                c(CURRENT_ASSETS),
                c(CURRENT_LIABILITIES),
                CURRENT_ASSETS,
                CURRENT_LIABILITIES,
            ),
            *_ratio(
                "quick_ratio",
                c("total_cash_and_st_investments") + c(TRADE_RECEIVABLES).fill_null(0),
                c(CURRENT_LIABILITIES),
                *CASH_INPUTS,
                TRADE_RECEIVABLES,
                CURRENT_LIABILITIES,
            ),
            *_ratio(
                "cash_ratio",
                c("total_cash_and_st_investments"),
                c(CURRENT_LIABILITIES),
                *CASH_INPUTS,
                CURRENT_LIABILITIES,
            ),
            *_ratio(
                "ocf_to_current_liabilities",
                cfo,
                average(CURRENT_LIABILITIES),
                CFO,
                CURRENT_LIABILITIES,
                prior=(CURRENT_LIABILITIES,),
            ),
            *_ratio(
                "ocf_to_total_liabilities",
                cfo,
                c(LIABILITIES),
                CFO,
                LIABILITIES,
                universal=True,
            ),
            *_ratio(
                # T2.5 (Beaver 1966 #1): OCF / total debt. Point-in-time
                # denominator (no averaging), same universal pattern as
                # ocf_to_total_liabilities. total_debt <= 0 yields the
                # ZERO_OR_NEGATIVE_DENOMINATOR guard from the helper
                # (PLAN_03 writes NO_FINANCIAL_DEBT, but no such flag
                # exists — the existing member is used instead).
                "ocf_to_total_debt",
                cfo,
                debt,
                CFO,
                *DEBT_INPUTS,
                universal=True,
            ),
            *_ratio(
                "liabilities_to_assets",
                c(LIABILITIES),
                c(ASSETS),
                LIABILITIES,
                ASSETS,
                universal=True,
            ),
            *_ratio("financial_debt_to_assets", debt, c(ASSETS), *DEBT_INPUTS, ASSETS),
            *_ratio(
                "debt_to_equity",
                debt,
                c(EQUITY),
                *DEBT_INPUTS,
                EQUITY,
                boundary=leverage_equity_guard,
            ),
            *_ratio(
                "net_debt_to_equity",
                net_debt,
                c(EQUITY),
                *net_debt_inputs,
                EQUITY,
                boundary=leverage_equity_guard,
            ),
            *_ratio(
                "net_debt_to_ebitda",
                net_debt,
                ebitda,
                *net_debt_inputs,
                *EBITDA_INPUTS,
                boundary=(ebitda <= 0, Flag.NON_POSITIVE_EBITDA),
                depreciation_guard=missing_ebitda_dep & net_debt.is_not_null(),
            ),
            *_ratio(
                "interest_coverage",
                ebit,
                interest,
                *EBIT_INPUTS,
                boundary=(interest == 0, Flag.NO_INTEREST_EXPENSE),
                tiny_floor=MIN_INTEREST_DENOMINATOR_VND,
            ),
            *_ratio(
                "asset_turnover",
                revenue,
                average(ASSETS),
                REVENUE,
                ASSETS,
                prior=(ASSETS,),
            ),
            *_ratio(
                "inventory_turnover",
                cogs,
                average(INVENTORY),
                COGS,
                INVENTORY,
                prior=(INVENTORY,),
            ),
            *_ratio(
                "receivables_turnover",
                revenue,
                average(TRADE_RECEIVABLES),
                REVENUE,
                TRADE_RECEIVABLES,
                prior=(TRADE_RECEIVABLES,),
            ),
            *_ratio(
                "payables_turnover",
                cogs,
                average(PAYABLES),
                COGS,
                PAYABLES,
                prior=(PAYABLES,),
            ),
            *_ratio("ocf_to_net_income", cfo, earnings, CFO, EARNINGS),
            *_ratio(
                "fcf_to_revenue",
                c("fcf_ttm"),
                revenue,
                *FCF_INPUTS,
                REVENUE,
                tiny_floor=MIN_REVENUE_DENOMINATOR_VND,
            ),
            *_ratio(
                "accruals_to_assets",
                earnings - cfo,
                average(ASSETS),
                EARNINGS,
                CFO,
                ASSETS,
                prior=(ASSETS,),
            ),
            *_ratio(
                "eps_ttm_estimated",
                c(PARENT_EARNINGS),
                c("_eps_shares"),
                *EPS_INPUTS,
                universal=True,
            ),
            *_ratio(
                "equity_to_assets", c(EQUITY), c(ASSETS), EQUITY, ASSETS, universal=True
            ),
            *_growth(
                "revenue_growth_yoy",
                REVENUE,
                REVENUE,
                tiny_floor=MIN_REVENUE_DENOMINATOR_VND,
            ),
            *_growth(
                "ebit_growth_yoy",
                "ebit_ttm",
                *EBIT_INPUTS,
                cross_guard=pl.when(c("_bridged_debt_cost").fill_null(False))
                .then(cross_taxonomy(EBT))
                .otherwise(cross_taxonomy(*EBIT_INPUTS)),
            ),
            *_growth(
                "net_income_parent_growth_yoy",
                PARENT_EARNINGS,
                PARENT_EARNINGS,
                universal=True,
            ),
            *_ratio(
                "core_operating_margin",
                c("core_operating_profit_ttm"),
                revenue,
                *CORE_PROFIT_INPUTS,
                REVENUE,
            ),
            *_ratio(
                "non_core_distortion_to_assets",
                c(EBT) - (c("core_operating_profit_ttm") - interest),
                average(ASSETS),
                *CORE_PROFIT_INPUTS,
                *EBIT_INPUTS,
                ASSETS,
                prior=(ASSETS,),
            ),
            *_ratio(
                "core_to_ebt_ratio",
                c("core_operating_profit_ttm") - interest,
                c(EBT),
                *CORE_PROFIT_INPUTS,
                *EBIT_INPUTS,
            ),
            *tt99_ratio_fields(
                CORPORATE,
                CASH,
                CURRENT_LIABILITIES,
                input_has("mixed", CASH, CURRENT_LIABILITIES),
                input_has("derived", CASH, CURRENT_LIABILITIES),
            ),
        ).with_columns(
            # T2.2: explicit insolvency binaries, disentangled from the
            # direct-CF missing-depreciation artefact. This second
            # with_columns runs after net_debt_to_ebitda_flag exists.
            # T2.2 fix loop round 1 (F1): only a FINITE measurement <= 0
            # asserts negative equity. A non-finite input is unknown, never
            # evidence — without the is_finite() gate, -inf satisfied
            # `<= 0` and NaN/+inf fell through to false-healthy 0.0.
            pl.when(
                (c(EQUITY).is_finite() & (c(EQUITY) <= 0))
                | (c("parent_equity").is_finite() & (c("parent_equity") <= 0))
            )
            .then(pl.lit(1.0))
            .when(c(EQUITY).is_null() & c("parent_equity").is_null())
            .then(pl.lit(None, dtype=pl.Float64))
            # A non-finite input is unknown, never false-healthy — Polars
            # evaluates NaN <= 0 as False, so without this branch NaN/+inf
            # equity fell through to 0.0.
            .when(~c(EQUITY).is_finite() | ~c("parent_equity").is_finite())
            .then(pl.lit(None, dtype=pl.Float64))
            .otherwise(pl.lit(0.0))
            .alias("is_negative_equity"),
            pl.when(c("net_debt_to_ebitda_flag") == Flag.NON_POSITIVE_EBITDA.value)
            .then(pl.lit(1.0))
            .when(
                c("net_debt_to_ebitda_flag").is_in(
                    [
                        Flag.MISSING_DEPRECIATION_DIRECT_CF.value,
                        Flag.MISSING_INPUT.value,
                    ]
                )
            )
            .then(pl.lit(None, dtype=pl.Float64))
            # T2.2 fix loop round 1 (F1): gate the healthy branch on finiteness
            # — NaN/+inf ebitda_ttm must fall through to None (unknown),
            # never 0.0 (Polars evaluates NaN > 0 as True).
            .when(c("ebitda_ttm").is_finite() & (c("ebitda_ttm") > 0))
            .then(pl.lit(0.0))
            .otherwise(pl.lit(None, dtype=pl.Float64))
            .alias("is_non_positive_ebitda"),
        )
    )
