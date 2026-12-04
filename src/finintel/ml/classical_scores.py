"""Corporate accounting screens calculated from annual or annualized inputs.

Verified Sources:
    https://www.blackwellpublishing.com/content/BPL_images/Content_Store/Sample_Chapter/9780631225638/altman.pdf
    https://www.ivey.uwo.ca/media/3775523/value_investing_the_use_of_historical_financial_statement_information.pdf
    https://bpb-us-w2.wpmucdn.com/sites.udel.edu/dist/a/855/files/2020/07/Earnings-Manipulation-and-Expected-Returns.pdf
    https://github.com/JerBouma/FinanceToolkit/tree/main/financetoolkit/models
    Layer 4 uses book equity for Altman Z'', a filing-note check and average
    assets for Piotroski, and the 2013 cash-flow variant of Beneish accruals.
    TT99 Appendix IV renumbers retained earnings and long-term investments.
"""

import polars as pl

from finintel.analytics.intermediates import (
    ADMIN_EXPENSES,
    ASSETS,
    CFO,
    CONTINUING_EARNINGS,
    CORPORATE,
    CURRENT_ASSETS,
    CURRENT_LIABILITIES,
    DEPRECIATION,
    EARNINGS,
    EQUITY,
    EQUITY_PROCEEDS,
    GROSS_PROFIT,
    LIABILITIES,
    LT_DEBT,
    LT_INVESTMENTS,
    MIXED,
    NONCASH_ISSUANCE,
    RETAINED_EARNINGS,
    REVENUE,
    SELLING_EXPENSES,
    SHARES,
    TANGIBLE_ASSETS,
    TRADE_RECEIVABLES,
    average,
    cross_taxonomy,
    input_has,
    with_prior_year,
)

c = pl.col

# T2.4 (B-05): a Piotroski F-score is computed only when at least this many
# of the 9 signals are valid; below the minimum the score stays None
# (fail-closed) instead of silently dropping to a partial sum.
PIOTROSKI_MIN_VALID_COMPONENTS = 6


def _divide(numerator: pl.Expr, denominator: pl.Expr) -> pl.Expr:
    result = numerator / denominator
    return pl.when((denominator > 0) & result.is_finite()).then(result)


def _altman(frame: pl.DataFrame) -> pl.DataFrame:
    """Weight working capital, retained earnings and EBIT/assets, plus book equity/debt."""
    assets, equity, liabilities = c(ASSETS), c(EQUITY), c(LIABILITIES)
    valid_x1 = _divide(c("working_capital"), assets)
    valid_x2 = _divide(c(RETAINED_EARNINGS), assets)
    valid_x3 = _divide(c("ebit_ttm"), assets)
    valid_x4 = (
        pl.when((liabilities == 0) & (equity > 0))
        .then(10.0)
        .otherwise(_divide(equity, liabilities))
    )
    mixed = input_has(
        "mixed",
        ASSETS,
        CURRENT_ASSETS,
        CURRENT_LIABILITIES,
        RETAINED_EARNINGS,
        EQUITY,
        LIABILITIES,
    ) | (c("ebit_flag") == MIXED)
    z = pl.when(~mixed).then(
        6.56 * valid_x1 + 3.26 * valid_x2 + 6.72 * valid_x3 + 1.05 * valid_x4
    )
    score_valid = pl.all_horizontal(
        valid_x1.is_not_null(),
        valid_x2.is_not_null(),
        valid_x3.is_not_null(),
        valid_x4.is_not_null(),
    )
    return frame.with_columns(
        pl.when(score_valid & z.is_finite()).then(z).alias("altman_z_double_prime")
    ).with_columns(
        pl.when(c("altman_z_double_prime").is_not_null())
        .then(c("altman_z_double_prime") + 3.25)
        .alias("altman_em_score"),
        pl.when(c("altman_z_double_prime") > 2.60)
        .then(pl.lit("SAFE_ZONE"))
        .when(c("altman_z_double_prime") >= 1.10)
        .then(pl.lit("GREY_ZONE"))
        .when(c("altman_z_double_prime") < 1.10)
        .then(pl.lit("DISTRESS_ZONE"))
        .alias("altman_zone"),
    )


def _safe_avail_expr(
    frame: pl.DataFrame, col_name: str, fallback_dtype: pl.DataType
) -> pl.Expr:
    return (
        c(col_name).cast(fallback_dtype)
        if frame.schema[col_name] == pl.Null
        else c(col_name)
    )


def _piotroski(frame: pl.DataFrame) -> pl.DataFrame:
    """Sum nine known signals using same-regime annual comparisons and filing evidence."""
    if "_prior_end" in frame.columns:
        frame = frame.drop("_prior_end")
    has_pit = "_period_available_at" in frame.columns
    temp_cols: list[str] = []
    if has_pit:
        raw_dtype = frame.schema["_period_available_at"]
        avail_dtype: pl.DataType = pl.Date() if raw_dtype == pl.Null else raw_dtype
        cur_avail = _safe_avail_expr(frame, "_period_available_at", avail_dtype)
        if (
            "_amounts_available_at" in frame.columns
            and "_period_available_at_prior" in frame.columns
        ):
            amt_avail = _safe_avail_expr(frame, "_amounts_available_at", avail_dtype)
            prior_amt_avail = _safe_avail_expr(
                frame, "_period_available_at_prior", avail_dtype
            )
            expected_prepared = (
                pl.when(amt_avail.is_not_null())
                .then(pl.max_horizontal(amt_avail, prior_amt_avail))
                .otherwise(None)
            )
            own_avail = (
                pl.when(cur_avail.eq_missing(expected_prepared))
                .then(amt_avail)
                .otherwise(cur_avail)
            )
        else:
            own_avail = cur_avail
        frame = (
            with_prior_year(
                frame.with_columns(
                    cur_avail.alias("_piotroski_avail"),
                    own_avail.alias("_piotroski_own_avail"),
                ),
                "_piotroski_own_avail",
            )
            .drop("_prior_end")
            .rename({"_piotroski_own_avail_prior": "_piotroski_t4_avail"})
        )
        temp_cols = [
            "_piotroski_avail",
            "_piotroski_own_avail",
            "_piotroski_t4_avail",
            "_piotroski_t4_avail_prior",
        ]
    leverage = pl.when(
        (c(ASSETS) > 0)
        & (c(f"{ASSETS}_prior") > 0)
        & ~cross_taxonomy(ASSETS)
        & ~input_has("mixed", ASSETS, LT_DEBT, f"{ASSETS}_prior", f"{LT_DEBT}_prior")
    ).then(_divide(c(LT_DEBT), average(ASSETS)))
    prior_cols = [
        "roa",
        "_lt_leverage",
        "current_ratio",
        "gross_margin",
        "asset_turnover",
        *(("_piotroski_t4_avail",) if has_pit else ()),
    ]
    frame = with_prior_year(
        frame.with_columns(leverage.alias("_lt_leverage")),
        *prior_cols,
    )
    prior_pit_ok = (
        (c("_piotroski_t4_avail") <= c("_piotroski_avail")).fill_null(False)
        if has_pit
        else pl.lit(True)
    )
    avg_assets_prior_pit_ok = (
        (
            prior_pit_ok
            & (c("_piotroski_t4_avail_prior") <= c("_piotroski_avail")).fill_null(False)
        )
        if has_pit
        else pl.lit(True)
    )
    proceeds, noncash = c(EQUITY_PROCEEDS), c(NONCASH_ISSUANCE)
    shares, shares_prior = c(SHARES), c(f"{SHARES}_prior")
    unchanged_charter_shares = (
        prior_pit_ok
        & (shares > 0)
        & (shares_prior > 0)
        & (shares <= shares_prior)
        & ~cross_taxonomy(SHARES)
        & ~input_has("mixed", SHARES, f"{SHARES}_prior")
    ).fill_null(False)
    signals = (
        pl.when((c("roa_flag") != "MIXED_TAXONOMY") & prior_pit_ok).then(c("roa") > 0),
        pl.when(~input_has("mixed", CFO)).then(c(CFO) > 0),
        pl.when(~cross_taxonomy(ASSETS, EARNINGS) & avg_assets_prior_pit_ok).then(
            c("roa") > c("roa_prior")
        ),
        pl.when(~input_has("mixed", CFO, EARNINGS)).then(c(CFO) > c(EARNINGS)),
        pl.when(~cross_taxonomy(ASSETS, LT_DEBT) & avg_assets_prior_pit_ok).then(
            c("_lt_leverage") <= c("_lt_leverage_prior")
        ),
        pl.when(
            ~cross_taxonomy(CURRENT_ASSETS, CURRENT_LIABILITIES) & prior_pit_ok
        ).then(c("current_ratio") > c("current_ratio_prior")),
        pl.when(input_has("mixed", EQUITY_PROCEEDS, NONCASH_ISSUANCE))
        .then(None)
        .when((proceeds > 0) | (noncash > 0))
        .then(False)
        .when(
            (proceeds == 0)
            & ((noncash == 0).fill_null(False) | unchanged_charter_shares)
        )
        .then(True),
        pl.when(~cross_taxonomy(GROSS_PROFIT, REVENUE) & prior_pit_ok).then(
            c("gross_margin") > c("gross_margin_prior")
        ),
        pl.when(~input_has("mixed", REVENUE) & avg_assets_prior_pit_ok).then(
            c("asset_turnover") > c("asset_turnover_prior")
        ),
    )
    names = [f"_f_signal_{index}" for index in range(1, 10)]
    return (
        frame.with_columns(
            signal.alias(name) for name, signal in zip(names, signals, strict=True)
        )
        .with_columns(
            pl.sum_horizontal(*(c(name).is_not_null().cast(pl.Int8) for name in names))
            .cast(pl.Int8)
            .alias("piotroski_valid_components_count"),
        )
        .with_columns(
            # T2.4 (B-05): scale the partial sum back to the 0..9 scale so a
            # firm with 6–8 valid signals is scored like one with 9/9 — it
            # must NOT lose a point just because one signal is missing (e.g.
            # no share-issuance cash-flow line). Below the minimum the score
            # stays None (fail-closed). The valid sum ignores nulls; the
            # count column (first with_columns above) is visible here.
            pl.when(
                c("piotroski_valid_components_count") >= PIOTROSKI_MIN_VALID_COMPONENTS
            )
            .then(
                (
                    9.0
                    * pl.sum_horizontal(
                        *(c(name).cast(pl.Int8) for name in names),
                        ignore_nulls=True,
                    )
                    / c("piotroski_valid_components_count")
                ).round(0)
            )
            .otherwise(None)
            .cast(pl.Int8)
            .alias("piotroski_f_score"),
        )
        .drop([*names, *temp_cols])
    )


def _beneish(frame: pl.DataFrame) -> pl.DataFrame:
    """Clip seven relative indices and continuing earnings less CFO/assets before weighting."""

    def inputs(suffix: str) -> tuple[pl.Expr, ...]:
        (
            assets,
            current,
            tangible,
            investments,
            dep,
            revenue,
            trade,
            sell,
            admin,
            debt,
        ) = (
            c(f"{name}{suffix}")
            for name in (
                ASSETS,
                CURRENT_ASSETS,
                TANGIBLE_ASSETS,
                LT_INVESTMENTS,
                DEPRECIATION,
                REVENUE,
                TRADE_RECEIVABLES,
                SELLING_EXPENSES,
                ADMIN_EXPENSES,
                LIABILITIES,
            )
        )
        return (
            _divide(trade, revenue),
            1 - _divide(current + tangible + investments.fill_null(0), assets),
            _divide(dep.abs(), dep.abs() + tangible),
            _divide(sell.abs() + admin.abs(), revenue),
            _divide(debt, assets),
        )

    dsr, quality, dep, sga, leverage = inputs("")
    dsr_prior, quality_prior, dep_prior, sga_prior, leverage_prior = inputs("_prior")
    dsri, gmi, aqi, sgi, depi, sgai, lvgi = (
        _divide(n, d).clip(0.1, 10.0)
        for n, d in (
            (dsr, dsr_prior),
            (c("gross_margin_prior"), c("gross_margin")),
            (quality, quality_prior),
            (c(REVENUE), c(f"{REVENUE}_prior")),
            (dep_prior, dep),
            (sga, sga_prior),
            (leverage, leverage_prior),
        )
    )
    # The normalized contract has no discontinued-operations metric. A missing
    # continuing-operations filing note therefore falls back to total net income,
    # which is the VAS presentation when all earnings are continuing.
    tata_earnings = pl.coalesce(c(CONTINUING_EARNINGS), c(EARNINGS))
    tata = _divide(tata_earnings - c(CFO), c(ASSETS)).clip(-1, 1)
    m = (
        -4.84
        + 0.920 * dsri
        + 0.528 * gmi
        + 0.404 * aqi
        + 0.892 * sgi
        + 0.115 * depi
        - 0.172 * sgai
        + 4.679 * tata
        - 0.327 * lvgi
    )
    inputs_used = (
        ASSETS,
        CURRENT_ASSETS,
        TANGIBLE_ASSETS,
        LT_INVESTMENTS,
        DEPRECIATION,
        REVENUE,
        TRADE_RECEIVABLES,
        GROSS_PROFIT,
        SELLING_EXPENSES,
        ADMIN_EXPENSES,
        LIABILITIES,
    )
    fallback_mixed = (
        c(CONTINUING_EARNINGS).is_null() & input_has("mixed", EARNINGS)
    ) | (
        c(f"{CONTINUING_EARNINGS}_prior").is_null()
        & input_has("mixed", f"{EARNINGS}_prior")
    )
    mixed = (
        cross_taxonomy(*inputs_used)
        | input_has(
            "mixed",
            *(f"{name}{suffix}" for name in inputs_used for suffix in ("", "_prior")),
            CONTINUING_EARNINGS,
            CFO,
        )
        | fallback_mixed
    )
    return frame.with_columns(
        pl.when(~mixed & m.is_finite()).then(m).alias("beneish_m8_score"),
        pl.when(mixed)
        .then(pl.lit("MIXED_TAXONOMY"))
        .when(c("_prior_end").is_null())
        .then(pl.lit("MISSING_PRIOR_YEAR_BASE"))
        .when(c(DEPRECIATION).is_null() | c(f"{DEPRECIATION}_prior").is_null())
        .then(pl.lit("MISSING_DEPRECIATION_DIRECT_CF"))
        .when(~m.is_finite().fill_null(False))
        .then(pl.lit("MISSING_OR_INVALID_INPUT"))
        .when(m > -1.78)
        .then(pl.lit("HIGH_MANIPULATION_RISK_SCREEN"))
        .otherwise(pl.lit("VALID"))
        .alias("beneish_flag"),
    )


def add_classical_scores(ratios: pl.DataFrame) -> pl.DataFrame:
    """Append classical screening values and statuses for corporate fiscal periods."""
    return _beneish(_piotroski(_altman(ratios.filter(CORPORATE)))).with_columns(
        pl.lit("SCREENING_INDICATOR").alias("model_role")
    )
