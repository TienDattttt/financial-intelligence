"""Additive Circular 99/2025/TT-BTC (TT99) pure-cash and reclassification diagnostics.

Verified Sources:
    - Circular 200/2014/TT-BTC (B01-DN codes 110, 120, 130, 135).
    - Circular 99/2025/TT-BTC (effective 2026-01-01): reclassifies short-term loans
      receivable (code 135) from Short-Term Receivables (code 130) into Short-Term
      Financial Investments (code 120), creating potential non-cash inflation in
      ``BS_SHORT_TERM_INVESTMENTS`` relative to TT200 periods.
    - docs/superpowers/specs/2026-12-08-forensic-early-warning-agent-design.md (§5.3, B-10).
"""

from __future__ import annotations

import polars as pl

from finintel.storage.schemas import (
    TT99_DIAGNOSTIC_COLUMNS as TT99_DIAGNOSTIC_COLUMNS,
)

TT99_TAXONOMY_VERSION = "VAS_TT99_2025"
TT99_RF03_COMPARABILITY_CONTEXT = "TT99_CODE_135_TO_120_RECLASSIFICATION"
TT99_RF03_RECLASSIFIED_CODES = "135->120"
TT99_RF03_COMPARABILITY_NOTE_VI = (
    "Thông tư 99/2025/TT-BTC chuyển khoản phải thu về cho vay ngắn hạn (Mã 135) "
    "sang Đầu tư tài chính ngắn hạn (Mã 120); tỷ lệ phải thu ngoài khách hàng kỳ "
    "TT99 không so sánh trực tiếp 1:1 với kỳ TT200."
)
_USABLE_RATIO_FLAGS = ("VALID", "DERIVED_Q4_INPUT")


def tt99_intermediate_fields(
    corporate: pl.Expr,
    cash_col: str = "BS_CASH_AND_EQUIVALENTS",
    investments_col: str = "BS_SHORT_TERM_INVESTMENTS",
) -> tuple[pl.Expr, pl.Expr]:
    """Compute additive ``net_debt_pure_cash`` and ``tt99_st_inv_reclass_flag``.

    Preserves canonical ``net_debt``, ``total_cash_and_st_investments``, and
    ``invested_capital`` untouched while exposing a pure-cash leverage baseline
    (excluding code 120 ``BS_SHORT_TERM_INVESTMENTS``) and flagging corporate
    TT99 periods where positive code 120 balances can include reclassified code
    135 short-term loans receivable.
    """
    c = pl.col
    mixed_cash = c(f"_mixed_{cash_col}").fill_null(False)
    mixed_investments = c(f"_mixed_{investments_col}").fill_null(False)
    raw_pure_net_debt = (
        pl.when(
            corporate
            & ~mixed_cash
            & c("total_debt").is_not_null()
            & c(cash_col).is_not_null()
        )
        .then(c("total_debt") - c(cash_col))
        .otherwise(pl.lit(None, dtype=pl.Float64))
    )
    net_debt_pure_cash = (
        pl.when(raw_pure_net_debt.is_finite())
        .then(raw_pure_net_debt)
        .otherwise(pl.lit(None, dtype=pl.Float64))
        .cast(pl.Float64)
        .alias("net_debt_pure_cash")
    )
    tt99_st_inv_reclass_flag = (
        (
            corporate
            & (c("taxonomy_version") == TT99_TAXONOMY_VERSION)
            & ~mixed_investments
            & c(investments_col).is_not_null()
            & c(investments_col).is_finite()
            & (c(investments_col) > 0.0)
        )
        .fill_null(False)
        .cast(pl.Boolean)
        .alias("tt99_st_inv_reclass_flag")
    )
    return net_debt_pure_cash, tt99_st_inv_reclass_flag


def tt99_ratio_fields(
    corporate: pl.Expr,
    cash_col: str,
    current_liabilities_col: str,
    mixed_inputs: pl.Expr,
    derived_inputs: pl.Expr,
) -> tuple[pl.Expr, pl.Expr]:
    """Compute additive ``pure_cash_ratio`` (code 110 / current liabilities) and flag.

    Mirrors canonical ``_ratio`` boundary semantics without modifying canonical
    ``cash_ratio`` or adding non-standard status flags.
    """
    numerator = pl.col(cash_col)
    denominator = pl.col(current_liabilities_col)
    quotient = numerator / denominator
    status = (
        pl.when(~corporate)
        .then(pl.lit("NOT_APPLICABLE_FOR_REGIME"))
        .when(mixed_inputs)
        .then(pl.lit("MIXED_TAXONOMY"))
        .when(numerator.is_null() | denominator.is_null())
        .then(pl.lit("MISSING_INPUT"))
        .when(~numerator.is_finite() | ~denominator.is_finite())
        .then(pl.lit("NUMERIC_OVERFLOW"))
        .when(denominator <= 0)
        .then(pl.lit("ZERO_OR_NEGATIVE_DENOMINATOR"))
        .when(~quotient.is_finite())
        .then(pl.lit("NUMERIC_OVERFLOW"))
        .when(derived_inputs)
        .then(pl.lit("DERIVED_Q4_INPUT"))
        .otherwise(pl.lit("VALID"))
    )
    pure_cash_ratio = (
        pl.when(status.is_in(_USABLE_RATIO_FLAGS))
        .then(quotient)
        .otherwise(pl.lit(None, dtype=pl.Float64))
        .cast(pl.Float64)
        .alias("pure_cash_ratio")
    )
    return pure_cash_ratio, status.cast(pl.String).alias("pure_cash_ratio_flag")


__all__ = [
    "TT99_DIAGNOSTIC_COLUMNS",
    "TT99_RF03_COMPARABILITY_CONTEXT",
    "TT99_RF03_COMPARABILITY_NOTE_VI",
    "TT99_RF03_RECLASSIFIED_CODES",
    "TT99_TAXONOMY_VERSION",
    "tt99_intermediate_fields",
    "tt99_ratio_fields",
]
