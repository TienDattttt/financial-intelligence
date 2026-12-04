"""Explicit VAS blank-line conventions and borrowing-cost provenance.

Verified Sources:
    tasks/todo.md, T3.1: authorized VAS blank NCI/deferred-tax conventions.
    improve_ML_docs/01_SPEC_ML_IMPROVEMENT_V1.md: per-filing accounting intermediates.
"""

import polars as pl


def reported_capital_fields(
    corporate: pl.Expr,
    mixed_parent: pl.Expr,
    parent_earnings: str,
    short_term_debt: str,
) -> tuple[pl.Expr, pl.Expr]:
    """Expose actual parent earnings and the observed short-term repricing share."""
    return (
        pl.when(corporate & ~mixed_parent)
        .then(pl.col(parent_earnings))
        .alias("net_income_parent_ttm"),
        pl.when(pl.col("total_debt") > 0)
        .then(pl.col(short_term_debt) / pl.col("total_debt"))
        .when(pl.col("total_debt") == 0)
        .then(0.0)
        .alias("floating_debt_ratio"),
    )


def with_blank_deferred_tax(
    facts: pl.DataFrame, *, current_tax: str, deferred_tax: str
) -> pl.DataFrame:
    """Resolve blank deferred tax only with current-tax evidence in the same filing.

    Apply before quarter derivation/TTM, retaining nonzero tax in the other
    quarters. The copied filing identity records the evidence for this VAS rule.
    """
    keys = [
        "filing_id",
        "issuer_id",
        "statement_scope",
        "period_type",
        "period_end_date",
    ]
    blank = (
        facts.filter(
            (pl.col("metric_id") == current_tax) & pl.col("value").is_not_null()
        )
        .join(
            facts.filter(
                (pl.col("metric_id") == deferred_tax) & pl.col("value").is_not_null()
            ).select(keys),
            on=keys,
            how="anti",
            nulls_equal=True,
        )
        .with_columns(
            pl.lit(deferred_tax).alias("metric_id"), pl.lit(0.0).alias("value")
        )
    )
    return pl.concat([facts, blank], how="vertical_relaxed") if blank.height else facts


def borrowing_cost_provenance(cost: pl.Expr, borrowing_costs: str) -> pl.Expr:
    """Identify the explicit TT99 fallback to the legacy interest line."""
    return (
        pl.when(
            (pl.col("taxonomy_version") == "VAS_TT99_2025")
            & pl.col(borrowing_costs).is_null()
            & cost.is_not_null()
        )
        .then(pl.lit("MIXED_REGIME_BORROWING_COST"))
        .when(cost.is_null())
        .then(pl.lit("MISSING_INPUT"))
        .otherwise(pl.lit("VALID"))
        .alias("borrowing_cost_flag")
    )


def synthesize_missing_selling_expenses(
    facts: pl.DataFrame, terms: tuple[str, str, str, str]
) -> pl.DataFrame:
    """Synthesize IS_SELLING_EXPENSES = 0.0 per individual filing before TTM when GP, Admin, and OP (Code 30) exist."""
    GROSS_PROFIT, SELLING_EXPENSES, ADMIN_EXPENSES, OPERATING_PROFIT = terms
    METRIC = pl.col("metric_id")
    if facts.is_empty():
        return facts
    filing_key = [
        "issuer_id",
        "statement_scope",
        "period_type",
        "fiscal_year_start_date",
        "period_start_date",
        "period_end_date",
        "filing_id",
        "source_provider",
        "derivation_method",
    ]
    has_gp = (
        ((METRIC == GROSS_PROFIT) & pl.col("value").is_not_null())
        .any()
        .over(filing_key)
    )
    has_admin = (
        ((METRIC == ADMIN_EXPENSES) & pl.col("value").is_not_null())
        .any()
        .over(filing_key)
    )
    has_selling_row = (METRIC == SELLING_EXPENSES).any().over(filing_key)
    synthesized = (
        facts.filter(
            (METRIC == OPERATING_PROFIT)
            & pl.col("value").is_not_null()
            & has_gp
            & has_admin
            & ~has_selling_row
        )
        .unique(subset=filing_key, keep="last")
        .with_columns(
            pl.lit(SELLING_EXPENSES).alias("metric_id"),
            pl.lit(0.0, dtype=pl.Float64).alias("value"),
        )
    )
    if synthesized.is_empty():
        return facts
    return pl.concat([facts, synthesized], how="vertical_relaxed")
