"""Layer 4B acceptance tests.

Verified Sources:
    improve_ML_docs/01_SPEC_ML_IMPROVEMENT_V1.md.
    docs/v2_specs/06_STREAM_A4_LAYER4B_ML_REMEDIATION_SECTOR_ADJ_AND_REGULATORY_TARGET.md.
"""

from datetime import date

import numpy as np
import polars as pl
import pytest

from finintel.analytics.intermediates import prepare_periods
from finintel.analytics.ratios import calculate_ratios
from finintel.exceptions import ContractViolationError
from finintel.ml.classical_scores import add_classical_scores
from tests.unit.test_layer4_analytics import facts, issuer


def test_classical_scores_exactness_and_missing_note_evidence() -> None:
    baseline: dict[str, float | None] = {
        "BS_TOTAL_ASSETS": 100,
        "BS_TOTAL_EQUITY": 60,
        "BS_TOTAL_LIABILITIES": 40,
        "BS_CURRENT_ASSETS": 40,
        "BS_CURRENT_LIABILITIES": 20,
        "BS_RETAINED_EARNINGS": 20,
        "BS_LONG_TERM_BORROWINGS": 20,
        "BS_TRADE_RECEIVABLES_ST": 10,
        "BS_TANGIBLE_FIXED_ASSETS": 30,
        "IS_PROFIT_BEFORE_TAX": 10,
        "IS_INTEREST_EXPENSE": 0,
        "IS_NET_REVENUE": 50,
        "IS_GROSS_PROFIT": 15,
        "IS_NET_INCOME": 5,
        "IS_SELLING_EXPENSES": 2,
        "IS_ADMINISTRATIVE_EXPENSES": 3,
        "IS_CONTINUING_OPERATIONS_NET_INCOME": 5,
        "CF_OPERATING_CASH_FLOW": 8,
        "CF_DEPRECIATION_AMORTIZATION": 3,
    }
    current: dict[str, float | None] = {
        **baseline,
        "BS_CURRENT_LIABILITIES": 10,
        "IS_NET_REVENUE": 100,
        "IS_GROSS_PROFIT": 40,
        "IS_NET_INCOME": 10,
        "IS_CONTINUING_OPERATIONS_NET_INCOME": 10,
        "CF_OPERATING_CASH_FLOW": 15,
        "CF_EQUITY_ISSUANCE_PROCEEDS": 0,
        "IS_DILUTIVE_NONCASH_EQUITY_ISSUANCE": 0,
    }

    def score(updates: dict[str, float | None]) -> dict[str, object]:
        source = facts(
            {(2023, None): baseline, (2024, None): baseline, (2025, None): updates}
        )
        periods = prepare_periods(
            source, issuer(), as_of=date(2026, 6, 1), include_ml_inputs=True
        )
        return add_classical_scores(calculate_ratios(periods)).row(-1, named=True)

    row = score(current)
    assert row["altman_z_double_prime"] == pytest.approx(4.867)
    assert row["altman_em_score"] == pytest.approx(8.117)
    assert row["altman_zone"] == "SAFE_ZONE"
    assert row["piotroski_f_score"] == 9
    assert row["piotroski_valid_components_count"] == 9
    assert row["beneish_m8_score"] == pytest.approx(-2.32795)
    assert row["model_role"] == "SCREENING_INDICATOR"
    missing = score(
        {
            **current,
            "CF_DEPRECIATION_AMORTIZATION": None,
            "IS_DILUTIVE_NONCASH_EQUITY_ISSUANCE": None,
        }
    )
    assert missing["beneish_m8_score"] is None
    assert missing["beneish_flag"] == "MISSING_DEPRECIATION_DIRECT_CF"
    # T2.4: 8/9 valid, all valid True — the scaled partial sum is 9*8/8 = 9,
    # not None (the pre-T2.4 assertion pinned the old all-or-nothing rule).
    assert missing["piotroski_f_score"] == 9
    assert missing["piotroski_valid_components_count"] == 8
    assert (
        score({**current, "IS_DILUTIVE_NONCASH_EQUITY_ISSUANCE": 2})[
            "piotroski_f_score"
        ]
        == 8
    )
    assert score({**current, "BS_TOTAL_LIABILITIES": 0})[
        "altman_z_double_prime"
    ] == pytest.approx(13.792)

    fallback = score(
        {
            **current,
            "IS_CONTINUING_OPERATIONS_NET_INCOME": None,
        }
    )
    assert fallback["beneish_m8_score"] == pytest.approx(-2.32795)

    with_charter_shares = facts(
        {
            (2023, None): {**baseline, "BS_ORDINARY_SHARES_CAPITAL": 100_000},
            (2024, None): {**baseline, "BS_ORDINARY_SHARES_CAPITAL": 100_000},
            (2025, None): {
                **current,
                "BS_ORDINARY_SHARES_CAPITAL": 100_000,
                "IS_DILUTIVE_NONCASH_EQUITY_ISSUANCE": None,
            },
        }
    )
    unchanged_row = add_classical_scores(
        calculate_ratios(
            prepare_periods(
                with_charter_shares,
                issuer(),
                as_of=date(2026, 6, 1),
                include_ml_inputs=True,
            )
        )
    ).row(-1, named=True)
    assert unchanged_row["piotroski_valid_components_count"] == 9
    assert unchanged_row["piotroski_f_score"] == 9

    increased_shares_no_cash = facts(
        {
            (2023, None): {**baseline, "BS_ORDINARY_SHARES_CAPITAL": 100_000},
            (2024, None): {**baseline, "BS_ORDINARY_SHARES_CAPITAL": 100_000},
            (2025, None): {
                **current,
                "BS_ORDINARY_SHARES_CAPITAL": 115_000,
                "IS_DILUTIVE_NONCASH_EQUITY_ISSUANCE": None,
            },
        }
    )
    ambiguous_row = add_classical_scores(
        calculate_ratios(
            prepare_periods(
                increased_shares_no_cash,
                issuer(),
                as_of=date(2026, 6, 1),
                include_ml_inputs=True,
            )
        )
    ).row(-1, named=True)
    assert ambiguous_row["piotroski_valid_components_count"] == 8
    # T2.4: 8/9 valid, all valid True — the scaled partial sum is 9*8/8 = 9,
    # not None (the pre-T2.4 assertion pinned the old all-or-nothing rule).
    assert ambiguous_row["piotroski_f_score"] == 9

    cash_issuance_no_note = score(
        {
            **current,
            "CF_EQUITY_ISSUANCE_PROCEEDS": 50,
            "IS_DILUTIVE_NONCASH_EQUITY_ISSUANCE": None,
        }
    )
    assert cash_issuance_no_note["piotroski_valid_components_count"] == 9
    assert cash_issuance_no_note["piotroski_f_score"] == 8


def test_piotroski_f_score_computes_scaled_partial_score_at_6_to_8_signals() -> None:
    baseline: dict[str, float | None] = {
        "BS_TOTAL_ASSETS": 100,
        "BS_TOTAL_EQUITY": 60,
        "BS_TOTAL_LIABILITIES": 40,
        "BS_CURRENT_ASSETS": 40,
        "BS_CURRENT_LIABILITIES": 20,
        "BS_RETAINED_EARNINGS": 20,
        "BS_LONG_TERM_BORROWINGS": 20,
        "BS_TRADE_RECEIVABLES_ST": 10,
        "BS_TANGIBLE_FIXED_ASSETS": 30,
        "IS_PROFIT_BEFORE_TAX": 10,
        "IS_INTEREST_EXPENSE": 0,
        "IS_NET_REVENUE": 50,
        "IS_GROSS_PROFIT": 15,
        "IS_NET_INCOME": 5,
        "IS_SELLING_EXPENSES": 2,
        "IS_ADMINISTRATIVE_EXPENSES": 3,
        "IS_CONTINUING_OPERATIONS_NET_INCOME": 5,
        "CF_OPERATING_CASH_FLOW": 8,
        "CF_DEPRECIATION_AMORTIZATION": 3,
    }
    current: dict[str, float | None] = {
        **baseline,
        "BS_CURRENT_LIABILITIES": 10,
        "IS_NET_REVENUE": 100,
        "IS_GROSS_PROFIT": 40,
        "IS_NET_INCOME": 10,
        "IS_CONTINUING_OPERATIONS_NET_INCOME": 10,
        "CF_OPERATING_CASH_FLOW": 15,
        "CF_EQUITY_ISSUANCE_PROCEEDS": 0,
        "IS_DILUTIVE_NONCASH_EQUITY_ISSUANCE": 0,
    }

    def score(updates: dict[str, float | None]) -> dict[str, object]:
        source = facts(
            {(2023, None): baseline, (2024, None): baseline, (2025, None): updates}
        )
        periods = prepare_periods(
            source, issuer(), as_of=date(2026, 6, 1), include_ml_inputs=True
        )
        return add_classical_scores(calculate_ratios(periods)).row(-1, named=True)

    # T2.4: 8/9 valid, all valid True — the missing share-issuance signal
    # (noncash issuance note absent) must NOT cost a point: scaled 9*8/8 = 9.
    eight_of_nine = score(
        {
            **current,
            "CF_DEPRECIATION_AMORTIZATION": None,
            "IS_DILUTIVE_NONCASH_EQUITY_ISSUANCE": None,
        }
    )
    assert eight_of_nine["piotroski_valid_components_count"] == 8
    assert eight_of_nine["piotroski_f_score"] == 9

    # T2.4: 6/9 valid, 4 True / 2 False — CFO None nulls signals 2 and 4,
    # the absent noncash note nulls signal 7, and negative net income makes
    # signals 1 (ROA > 0) and 3 (ROA > prior ROA) False. Scaled 9*4/6 = 6.
    six_of_nine = score(
        {
            **current,
            "CF_OPERATING_CASH_FLOW": None,
            "IS_DILUTIVE_NONCASH_EQUITY_ISSUANCE": None,
            "IS_NET_INCOME": -5,
        }
    )
    assert six_of_nine["piotroski_valid_components_count"] == 6
    assert six_of_nine["piotroski_f_score"] == 6

    # T2.4: 5/9 valid — fail-closed below the minimum of 6 components.
    # CFO None nulls signals 2 and 4, the absent noncash note nulls
    # signal 7, and missing current assets nulls signal 6.
    five_of_nine = score(
        {
            **current,
            "CF_OPERATING_CASH_FLOW": None,
            "IS_DILUTIVE_NONCASH_EQUITY_ISSUANCE": None,
            "BS_CURRENT_ASSETS": None,
        }
    )
    assert five_of_nine["piotroski_valid_components_count"] == 5
    assert five_of_nine["piotroski_f_score"] is None


def test_classical_scores_exclude_noncorporate_regimes() -> None:
    source = facts({(2025, None): {"BS_TOTAL_ASSETS": 100}})
    periods = prepare_periods(
        source, issuer(regime="BANK"), as_of=date(2026, 6, 1), include_ml_inputs=True
    )
    assert add_classical_scores(calculate_ratios(periods)).is_empty()


def test_preprocessor_treats_profitable_tiny_denominator_same_as_no_interest_expense() -> (
    None
):
    """Eliminates non-monotone cliff (153.71 -> 4.85) on interest_coverage (#2 booster feature)."""
    from finintel.ml.unsupervised import (
        INTEREST_COVERAGE_FAVORABLE_CAP,
        CrossSectionalPreprocessor,
    )

    train = pl.DataFrame(
        {
            "interest_coverage": [
                1.0,
                2.0,
                3.0,
                4.0,
                5.0,
                200.0,
                None,
                None,
                None,
                None,
                None,
                None,
                None,
                1.0,
                2.0,
            ],
            "interest_coverage_flag": ["VALID"] * 6
            + [
                "NO_INTEREST_EXPENSE",
                "TINY_DENOMINATOR",
                "TINY_DENOMINATOR",
                "TINY_DENOMINATOR",
                "TINY_DENOMINATOR",
                "NO_INTEREST_EXPENSE",
                "TINY_DENOMINATOR",
                "VALID",
                "VALID",
            ],
            "ebit_ttm": [1.0] * 8
            + [-1.0, None, float("nan"), float("nan"), 0.0, 1.0, 1.0],
            "roa": [
                0.1,
                0.2,
                0.3,
                0.1,
                0.2,
                0.3,
                0.1,
                0.2,
                0.1,
                0.2,
                0.1,
                0.2,
                0.1,
                0.2,
                0.1,
            ],
            "icb_code_level2": [
                "A",
                "A",
                "A",
                "B",
                "B",
                "B",
                "A",
                "A",
                "A",
                "A",
                "A",
                "A",
                "A",
                "A",
                "A",
            ],
            "accounting_regime": ["CORPORATE"] * 15,
        }
    )
    processor = CrossSectionalPreprocessor(("interest_coverage", "roa")).fit(train)
    raw = processor.impute(train)
    # p95 of [1, 2, 3, 4, 5, 200, 1, 2] is 131.75, so the favorable cap binds.
    # Rows 13-14 are plain VALID "A" rows: they anchor the "A" industry median
    # below the cap so the loss/null/NaN/zero rows impute below 30.0 instead of
    # inheriting a median polluted by favorable 30.0 values (imputation is
    # coalesce(value, industry median, global median)).
    assert INTEREST_COVERAGE_FAVORABLE_CAP == 30.0
    no_interest = raw["interest_coverage"][6]
    tiny_profitable = raw["interest_coverage"][7]
    assert tiny_profitable == no_interest
    assert no_interest == pytest.approx(INTEREST_COVERAGE_FAVORABLE_CAP)
    assert raw["interest_coverage_missing"][6] == 0.0
    assert raw["interest_coverage_missing"][7] == 0.0
    # Loss-making (ebit_ttm <= 0) and null-ebit TINY_DENOMINATOR rows must NOT
    # receive the favorable cap: they stay missing and impute to a median below it.
    assert raw["interest_coverage"][8] < 30.0
    assert raw["interest_coverage_missing"][8] == 1.0
    assert raw["interest_coverage"][9] < 30.0
    assert raw["interest_coverage_missing"][9] == 1.0
    # NaN ebit_ttm is unknown profitability, exactly like null: a NaN-EBIT
    # TINY_DENOMINATOR / NO_INTEREST_EXPENSE row must NOT receive the
    # favorable cap (Polars evaluates NaN > 0 as True, so the gate alone
    # cannot be trusted to exclude it).
    assert raw["interest_coverage"][10] < 30.0
    assert raw["interest_coverage_missing"][10] == 1.0
    assert raw["interest_coverage"][11] < 30.0
    assert raw["interest_coverage_missing"][11] == 1.0
    # The zero boundary: ebit_ttm == 0.0 must NOT receive the favorable cap.
    assert raw["interest_coverage"][12] < 30.0
    assert raw["interest_coverage_missing"][12] == 1.0


def test_preprocessor_casts_boolean_features_to_float64() -> None:
    """T2.5 fix loop round 1 (F1): a Boolean feature (is_filed_late) must not
    crash CrossSectionalPreprocessor._clean — Polars is_finite() raises
    InvalidOperationError on bool. _clean must cast True/False to 1.0/0.0
    with null preserved; fit must succeed; impute must flag the null row
    with the missing indicator. (The imputed False value is winsor-clipped
    to the 1% quantile bound ~0.02, so exact 0.0 is pinned at the _clean
    level and approx at the impute level.)"""
    from finintel.ml.unsupervised import CrossSectionalPreprocessor

    train = pl.DataFrame(
        {
            "roa": [0.10, 0.20, 0.05, 0.15],
            "is_filed_late": [True, False, None, True],
            "icb_code_level2": ["A", "A", "B", "B"],
            "accounting_regime": ["CORPORATE"] * 4,
        }
    )
    processor = CrossSectionalPreprocessor(("roa", "is_filed_late")).fit(train)
    clean = processor._clean(train)
    assert clean["is_filed_late"].to_list() == [1.0, 0.0, None, 1.0]
    raw = processor.impute(train)
    assert raw["is_filed_late"].to_list() == pytest.approx(
        [1.0, 0.0, 1.0, 1.0], abs=0.05
    )
    assert raw["is_filed_late_missing"].to_list() == [0.0, 0.0, 1.0, 0.0]


def test_preprocessor_favorable_value_follows_low_train_p95() -> None:
    """The favorable value is min(train p95, cap): with p95 below the cap it follows p95."""
    from finintel.ml.unsupervised import CrossSectionalPreprocessor

    train = pl.DataFrame(
        {
            "interest_coverage": [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, None, None],
            "interest_coverage_flag": ["VALID"] * 6
            + ["NO_INTEREST_EXPENSE", "TINY_DENOMINATOR"],
            "ebit_ttm": [1.0] * 8,
            "roa": [0.1, 0.2, 0.3, 0.1, 0.2, 0.3, 0.1, 0.2],
            "icb_code_level2": ["A", "A", "A", "B", "B", "B", "A", "A"],
            "accounting_regime": ["CORPORATE"] * 8,
        }
    )
    processor = CrossSectionalPreprocessor(("interest_coverage", "roa")).fit(train)
    raw = processor.impute(train)
    # p95 of [1..6] is 5.75 < cap, so the favorable value follows p95, not 30.0.
    assert raw["interest_coverage"][6] == pytest.approx(5.75)
    assert raw["interest_coverage"][7] == pytest.approx(5.75)
    assert raw["interest_coverage_missing"][6] == 0.0
    assert raw["interest_coverage_missing"][7] == 0.0


def test_negative_equity_and_non_positive_ebitda_flags_separate_from_direct_cf_missingness() -> (
    None
):
    """Insolvency flags are explicit binaries, disentangled from direct-CF missing depreciation (T2.2)."""
    baseline: dict[str, float | None] = {
        "BS_TOTAL_ASSETS": 100,
        "BS_TOTAL_EQUITY": 60,
        "BS_TOTAL_LIABILITIES": 40,
        "BS_CURRENT_ASSETS": 40,
        "BS_CURRENT_LIABILITIES": 20,
        "BS_RETAINED_EARNINGS": 20,
        "BS_LONG_TERM_BORROWINGS": 20,
        "BS_TRADE_RECEIVABLES_ST": 10,
        "BS_TANGIBLE_FIXED_ASSETS": 30,
        "BS_CASH_AND_EQUIVALENTS": 5,
        "IS_PROFIT_BEFORE_TAX": 10,
        "IS_INTEREST_EXPENSE": 0,
        "IS_NET_REVENUE": 50,
        "IS_GROSS_PROFIT": 15,
        "IS_NET_INCOME": 5,
        "IS_SELLING_EXPENSES": 2,
        "IS_ADMINISTRATIVE_EXPENSES": 3,
        "IS_CONTINUING_OPERATIONS_NET_INCOME": 5,
        "CF_OPERATING_CASH_FLOW": 8,
        "CF_DEPRECIATION_AMORTIZATION": 3,
    }
    current: dict[str, float | None] = {
        **baseline,
        "BS_CURRENT_LIABILITIES": 10,
        "IS_NET_REVENUE": 100,
        "IS_GROSS_PROFIT": 40,
        "IS_NET_INCOME": 10,
        "IS_CONTINUING_OPERATIONS_NET_INCOME": 10,
        "CF_OPERATING_CASH_FLOW": 15,
        "CF_EQUITY_ISSUANCE_PROCEEDS": 0,
        "IS_DILUTIVE_NONCASH_EQUITY_ISSUANCE": 0,
    }

    def score(
        updates: dict[str, float | None],
        base: dict[str, float | None] | None = None,
    ) -> dict[str, object]:
        prior = base if base is not None else baseline
        source = facts(
            {(2023, None): prior, (2024, None): prior, (2025, None): updates}
        )
        periods = prepare_periods(
            source, issuer(), as_of=date(2026, 6, 1), include_ml_inputs=True
        )
        return calculate_ratios(periods).row(-1, named=True)

    healthy = score(current)
    assert healthy["is_negative_equity"] == 0.0
    assert healthy["is_non_positive_ebitda"] == 0.0

    negative_equity = score({**current, "BS_TOTAL_EQUITY": -10})
    assert negative_equity["is_negative_equity"] == 1.0
    assert negative_equity["is_non_positive_ebitda"] == 0.0

    # parent_equity < 0 while total equity stays positive: the OR branch.
    negative_parent = score({**current, "BS_MINORITY_INTEREST": 70})
    assert negative_parent["is_negative_equity"] == 1.0

    # F2 (fix loop round 1): the zero-equity boundary is pinned — equity
    # exactly 0.0 counts as negative-or-zero equity on either leg.
    zero_total_equity = score({**current, "BS_TOTAL_EQUITY": 0})
    assert zero_total_equity["is_negative_equity"] == 1.0
    zero_parent_equity = score({**current, "BS_MINORITY_INTEREST": 60})
    assert zero_parent_equity["is_negative_equity"] == 1.0
    assert zero_parent_equity["parent_equity"] == 0.0

    non_positive_ebitda = score({**current, "IS_PROFIT_BEFORE_TAX": -50})
    assert non_positive_ebitda["is_non_positive_ebitda"] == 1.0
    assert non_positive_ebitda["is_negative_equity"] == 0.0

    zero_ebitda = score({**current, "IS_PROFIT_BEFORE_TAX": -3})
    assert zero_ebitda["is_non_positive_ebitda"] == 1.0

    # Direct-CF statement missing depreciation: the firm is NOT flagged as
    # negative EBITDA — the flag is None, fully separated from insolvency.
    missing_dep = score({**current, "CF_DEPRECIATION_AMORTIZATION": None})
    assert missing_dep["is_non_positive_ebitda"] is None
    assert missing_dep["is_negative_equity"] == 0.0

    missing_equity = score({**current, "BS_TOTAL_EQUITY": None})
    assert missing_equity["is_negative_equity"] is None
    assert missing_equity["is_non_positive_ebitda"] == 0.0

    # net_debt uncomputable (no cash) -> net_debt_to_ebitda_flag MISSING_INPUT.
    no_cash_base = {k: v for k, v in baseline.items() if k != "BS_CASH_AND_EQUIVALENTS"}
    no_cash_current = {
        k: v for k, v in current.items() if k != "BS_CASH_AND_EQUIVALENTS"
    }
    no_cash = score(no_cash_current, base=no_cash_base)
    assert no_cash["is_non_positive_ebitda"] is None
    assert no_cash["is_negative_equity"] == 0.0

    # F1 (fix loop round 1): non-finite inputs are unknown, never
    # false-healthy. facts() refuses non-finite values upstream, so the
    # values are injected directly into the periods frame — the same
    # technique the T2.2 debate used for its probes.
    injection_frame = prepare_periods(
        facts({(2023, None): baseline, (2024, None): baseline, (2025, None): current}),
        issuer(),
        as_of=date(2026, 6, 1),
        include_ml_inputs=True,
    )
    non_finite_cases = [
        ("BS_TOTAL_EQUITY", float("nan"), "is_negative_equity"),
        ("BS_TOTAL_EQUITY", float("inf"), "is_negative_equity"),
        ("BS_TOTAL_EQUITY", float("-inf"), "is_negative_equity"),
        ("parent_equity", float("nan"), "is_negative_equity"),
        ("ebitda_ttm", float("nan"), "is_non_positive_ebitda"),
        ("ebitda_ttm", float("inf"), "is_non_positive_ebitda"),
    ]
    for column, value, flag in non_finite_cases:
        injected = calculate_ratios(
            injection_frame.with_columns(pl.lit(value).alias(column))
        ).row(-1, named=True)
        assert injected[flag] is None, (column, value, flag)
    # The other chain is untouched by a non-finite input on its own chain.
    nan_equity = calculate_ratios(
        injection_frame.with_columns(pl.lit(float("nan")).alias("BS_TOTAL_EQUITY"))
    ).row(-1, named=True)
    assert nan_equity["is_non_positive_ebitda"] == 0.0
    nan_ebitda = calculate_ratios(
        injection_frame.with_columns(pl.lit(float("nan")).alias("ebitda_ttm"))
    ).row(-1, named=True)
    assert nan_ebitda["is_negative_equity"] == 0.0
    assert nan_ebitda["net_debt_to_ebitda_flag"] == "NUMERIC_OVERFLOW"

    # F3 (fix loop round 1): the otherwise -> None default and the third
    # branch's `>` operator. The unlisted-flag + ebitda_ttm == 0.0 state is
    # pinned by injecting the _mixed_ provenance marker into the
    # zero-EBITDA pipeline row: the pipeline route (comparable=False on
    # the source facts) cannot express this state — the TTM value is
    # disallowed when mixed, so ebitda_ttm comes out None, not 0.0
    # (verified by probe; see fix1 report §6). The injected marker is
    # exactly the input the flag chain reads, and the production chain
    # (not a copy) is what runs here.
    zero_ebitda_periods = prepare_periods(
        facts(
            {
                (2023, None): baseline,
                (2024, None): baseline,
                (2025, None): {**current, "IS_PROFIT_BEFORE_TAX": -3},
            }
        ),
        issuer(),
        as_of=date(2026, 6, 1),
        include_ml_inputs=True,
    )
    mixed_row = calculate_ratios(
        zero_ebitda_periods.with_columns(
            pl.lit(True).alias("_mixed_IS_PROFIT_BEFORE_TAX")
        )
    ).row(-1, named=True)
    assert mixed_row["ebitda_ttm"] == 0.0
    assert mixed_row["net_debt_to_ebitda_flag"] == "MIXED_TAXONOMY"
    assert mixed_row["is_non_positive_ebitda"] is None

    # Both flags are Float64.
    frame = calculate_ratios(
        prepare_periods(
            facts(
                {(2023, None): baseline, (2024, None): baseline, (2025, None): current}
            ),
            issuer(),
            as_of=date(2026, 6, 1),
            include_ml_inputs=True,
        )
    )
    assert frame.schema["is_negative_equity"] == pl.Float64
    assert frame.schema["is_non_positive_ebitda"] == pl.Float64


def test_calculate_ratios_computes_ocf_to_total_debt_and_flags_zero_debt() -> None:
    """Beaver (1966) #1 ratio: OCF / total debt, with a zero-debt guard (T2.5)."""
    baseline: dict[str, float | None] = {
        "BS_TOTAL_ASSETS": 100,
        "BS_TOTAL_EQUITY": 60,
        "BS_TOTAL_LIABILITIES": 40,
        "BS_CURRENT_ASSETS": 40,
        "BS_CURRENT_LIABILITIES": 20,
        "BS_RETAINED_EARNINGS": 20,
        "BS_LONG_TERM_BORROWINGS": 20,
        "BS_TRADE_RECEIVABLES_ST": 10,
        "BS_TANGIBLE_FIXED_ASSETS": 30,
        "IS_PROFIT_BEFORE_TAX": 10,
        "IS_INTEREST_EXPENSE": 0,
        "IS_NET_REVENUE": 50,
        "IS_GROSS_PROFIT": 15,
        "IS_NET_INCOME": 5,
        "IS_SELLING_EXPENSES": 2,
        "IS_ADMINISTRATIVE_EXPENSES": 3,
        "IS_CONTINUING_OPERATIONS_NET_INCOME": 5,
        "CF_OPERATING_CASH_FLOW": 8,
        "CF_DEPRECIATION_AMORTIZATION": 3,
    }
    current: dict[str, float | None] = {
        **baseline,
        "BS_CURRENT_LIABILITIES": 10,
        "IS_NET_REVENUE": 100,
        "IS_NET_INCOME": 10,
        "IS_CONTINUING_OPERATIONS_NET_INCOME": 10,
        "CF_OPERATING_CASH_FLOW": 15,
    }

    def score(updates: dict[str, float | None]) -> dict[str, object]:
        source = facts(
            {(2023, None): baseline, (2024, None): baseline, (2025, None): updates}
        )
        periods = prepare_periods(
            source, issuer(), as_of=date(2026, 6, 1), include_ml_inputs=True
        )
        return calculate_ratios(periods).row(-1, named=True)

    # CFO 15 / total debt 20 (long-term borrowings; no short-term debt or
    # bonds in the fixture) = 0.75.
    healthy = score(current)
    assert healthy["ocf_to_total_debt"] == pytest.approx(0.75)
    assert healthy["ocf_to_total_debt_flag"] == "VALID"

    # Zero financial debt: no ratio to compute — the guard flag, not a
    # fabricated 0.0 and not a division error.
    zero_debt = score({**current, "BS_LONG_TERM_BORROWINGS": 0})
    assert zero_debt["ocf_to_total_debt"] is None
    assert zero_debt["ocf_to_total_debt_flag"] == "ZERO_OR_NEGATIVE_DENOMINATOR"

    # Negative debt (a data error, not a real balance): the same guard.
    negative_debt = score({**current, "BS_LONG_TERM_BORROWINGS": -5})
    assert negative_debt["ocf_to_total_debt"] is None
    assert negative_debt["ocf_to_total_debt_flag"] == "ZERO_OR_NEGATIVE_DENOMINATOR"


def test_ratios_guard_blocks_astronomical_ccc_fcf_and_rev_growth_outliers() -> None:
    """T4.1 (B-14): tiny-denominator floors guard CCC days, fcf_to_revenue, and revenue_growth_yoy."""
    from finintel.analytics.ratios import _days_and_cycle

    healthy_base: dict[str, float | None] = {
        "IS_NET_REVENUE": 40_000_000_000.0,
        "IS_COST_OF_GOODS_SOLD": -30_000_000_000.0,
        "BS_INVENTORIES": 7_500_000_000.0,
        "BS_TRADE_RECEIVABLES_ST": 12_500_000_000.0,
        "BS_TRADE_PAYABLES_ST": 6_000_000_000.0,
        "CF_OPERATING_CASH_FLOW": 8_000_000_000.0,
        "CF_CAPITAL_EXPENDITURE": -3_000_000_000.0,
    }
    healthy_current: dict[str, float | None] = {
        **healthy_base,
        "IS_NET_REVENUE": 50_000_000_000.0,
    }

    def run_pair(
        prior_vals: dict[str, float | None],
        current_vals: dict[str, float | None],
        *,
        regime: str = "CORPORATE",
    ) -> pl.DataFrame:
        source = facts({(2024, None): prior_vals, (2025, None): current_vals})
        periods = prepare_periods(source, issuer(regime=regime), as_of=date(2026, 6, 1))
        return calculate_ratios(periods)

    # 1. LCM Q3/2026 pattern: revenue = 600 VND, avg_receivables = 1.7e10 VND ->
    # receivables_turnover ~ 3.53e-8 stays VALID & finite, while dso & CCC are
    # nulled with TINY_DENOMINATOR; fcf_to_revenue & revenue_growth_yoy also guarded.
    lcm_prior: dict[str, float | None] = {
        "IS_NET_REVENUE": 500.0,
        "IS_COST_OF_GOODS_SOLD": -40_000_000_000.0,
        "BS_INVENTORIES": 10_000_000_000.0,
        "BS_TRADE_RECEIVABLES_ST": 17_000_000_000.0,
        "BS_TRADE_PAYABLES_ST": 10_000_000_000.0,
        "CF_OPERATING_CASH_FLOW": 5_000_000_000.0,
        "CF_CAPITAL_EXPENDITURE": -1_000_000_000.0,
    }
    lcm_current: dict[str, float | None] = {
        **lcm_prior,
        "IS_NET_REVENUE": 600.0,
        "CF_OPERATING_CASH_FLOW": -10_000_000_000_000.0,
        "CF_CAPITAL_EXPENDITURE": -3_000_000_000_000.0,
    }
    lcm_frame = run_pair(lcm_prior, lcm_current)
    lcm_row = lcm_frame.row(-1, named=True)
    assert lcm_row["receivables_turnover"] == pytest.approx(
        600.0 / 17_000_000_000.0, rel=1e-9
    )
    assert lcm_row["receivables_turnover_flag"] == "VALID"
    assert lcm_row["dso"] is None
    assert lcm_row["dso_flag"] == "TINY_DENOMINATOR"
    assert lcm_row["dio"] == pytest.approx(365.0 / 4.0, rel=1e-9)
    assert lcm_row["dio_flag"] == "VALID"
    assert lcm_row["dpo"] == pytest.approx(365.0 / 4.0, rel=1e-9)
    assert lcm_row["dpo_flag"] == "VALID"
    assert lcm_row["cash_conversion_cycle"] is None
    assert lcm_row["cash_conversion_cycle_flag"] == "TINY_DENOMINATOR"
    assert lcm_row["fcf_to_revenue"] is None
    assert lcm_row["fcf_to_revenue_flag"] == "TINY_DENOMINATOR"
    assert lcm_row["revenue_growth_yoy"] is None
    assert lcm_row["revenue_growth_yoy_flag"] == "TINY_DENOMINATOR"
    for col in ("dio", "dso", "dpo", "cash_conversion_cycle"):
        assert lcm_frame.schema[col] == pl.Float64

    # 2. dio and dpo tiny turnover (0 < turnover < 0.01) cascade TINY_DENOMINATOR to CCC.
    tiny_dio_vals: dict[str, float | None] = {
        "IS_NET_REVENUE": 50_000_000_000.0,
        "IS_COST_OF_GOODS_SOLD": -10_000_000.0,
        "BS_INVENTORIES": 2_000_000_000.0,  # inventory_turnover = 0.005 < 0.01
        "BS_TRADE_RECEIVABLES_ST": 12_500_000_000.0,  # receivables_turnover = 4.0
        "BS_TRADE_PAYABLES_ST": 2_000_000.0,  # payables_turnover = 5.0
    }
    tiny_dio = run_pair(tiny_dio_vals, tiny_dio_vals).row(-1, named=True)
    assert tiny_dio["inventory_turnover"] == pytest.approx(0.005, rel=1e-9)
    assert tiny_dio["inventory_turnover_flag"] == "VALID"
    assert tiny_dio["dio"] is None
    assert tiny_dio["dio_flag"] == "TINY_DENOMINATOR"
    assert tiny_dio["dso"] == pytest.approx(365.0 / 4.0, rel=1e-9)
    assert tiny_dio["dpo"] == pytest.approx(365.0 / 5.0, rel=1e-9)
    assert tiny_dio["cash_conversion_cycle"] is None
    assert tiny_dio["cash_conversion_cycle_flag"] == "TINY_DENOMINATOR"

    tiny_dpo_vals: dict[str, float | None] = {
        "IS_NET_REVENUE": 50_000_000_000.0,
        "IS_COST_OF_GOODS_SOLD": -10_000_000.0,
        "BS_INVENTORIES": 2_000_000.0,  # inventory_turnover = 5.0
        "BS_TRADE_RECEIVABLES_ST": 12_500_000_000.0,  # receivables_turnover = 4.0
        "BS_TRADE_PAYABLES_ST": 2_000_000_000.0,  # payables_turnover = 0.005 < 0.01
    }
    tiny_dpo = run_pair(tiny_dpo_vals, tiny_dpo_vals).row(-1, named=True)
    assert tiny_dpo["payables_turnover"] == pytest.approx(0.005, rel=1e-9)
    assert tiny_dpo["payables_turnover_flag"] == "VALID"
    assert tiny_dpo["dpo"] is None
    assert tiny_dpo["dpo_flag"] == "TINY_DENOMINATOR"
    assert tiny_dpo["dio"] == pytest.approx(365.0 / 5.0, rel=1e-9)
    assert tiny_dpo["dso"] == pytest.approx(365.0 / 4.0, rel=1e-9)
    assert tiny_dpo["cash_conversion_cycle"] is None
    assert tiny_dpo["cash_conversion_cycle_flag"] == "TINY_DENOMINATOR"

    # 3. Exact turnover boundaries: == 0.01 is VALID (36,500.0 days), < 0.01 is
    # TINY_DENOMINATOR, <= 0.0 is ZERO_OR_NEGATIVE_DENOMINATOR.
    exact_floor_vals: dict[str, float | None] = {
        "IS_NET_REVENUE": 1_000_000_000.0,
        "IS_COST_OF_GOODS_SOLD": -1_000_000_000.0,
        "BS_INVENTORIES": 100_000_000_000.0,  # turnover = 0.01
        "BS_TRADE_RECEIVABLES_ST": 100_000_000_000.0,  # turnover = 0.01
        "BS_TRADE_PAYABLES_ST": 100_000_000_000.0,  # turnover = 0.01
    }
    exact_floor = run_pair(exact_floor_vals, exact_floor_vals).row(-1, named=True)
    assert exact_floor["dio"] == pytest.approx(36_500.0, rel=1e-9)
    assert exact_floor["dio_flag"] == "VALID"
    assert exact_floor["dso"] == pytest.approx(36_500.0, rel=1e-9)
    assert exact_floor["dso_flag"] == "VALID"
    assert exact_floor["dpo"] == pytest.approx(36_500.0, rel=1e-9)
    assert exact_floor["dpo_flag"] == "VALID"
    assert exact_floor["cash_conversion_cycle"] == pytest.approx(36_500.0, rel=1e-9)
    assert exact_floor["cash_conversion_cycle_flag"] == "VALID"

    below_floor = run_pair(
        exact_floor_vals,
        {**exact_floor_vals, "IS_NET_REVENUE": 999_900_000.0},  # turnover = 0.009999
    ).row(-1, named=True)
    assert below_floor["dso"] is None
    assert below_floor["dso_flag"] == "TINY_DENOMINATOR"
    assert below_floor["cash_conversion_cycle"] is None
    assert below_floor["cash_conversion_cycle_flag"] == "TINY_DENOMINATOR"

    zero_turnover = run_pair(
        healthy_base, {**healthy_current, "IS_NET_REVENUE": 0.0}
    ).row(-1, named=True)
    assert zero_turnover["receivables_turnover"] == 0.0
    assert zero_turnover["dso"] is None
    assert zero_turnover["dso_flag"] == "ZERO_OR_NEGATIVE_DENOMINATOR"
    assert zero_turnover["cash_conversion_cycle"] is None
    assert zero_turnover["cash_conversion_cycle_flag"] == "ZERO_OR_NEGATIVE_DENOMINATOR"
    assert zero_turnover["fcf_to_revenue"] is None
    assert zero_turnover["fcf_to_revenue_flag"] == "ZERO_OR_NEGATIVE_DENOMINATOR"

    negative_turnover = run_pair(
        healthy_base, {**healthy_current, "IS_NET_REVENUE": -5_000_000_000.0}
    ).row(-1, named=True)
    assert negative_turnover["dso"] is None
    assert negative_turnover["dso_flag"] == "ZERO_OR_NEGATIVE_DENOMINATOR"
    assert negative_turnover["fcf_to_revenue"] is None
    assert negative_turnover["fcf_to_revenue_flag"] == "ZERO_OR_NEGATIVE_DENOMINATOR"

    # 4. Upstream flag preservation in _days_and_cycle (MIXED_TAXONOMY, MISSING_INPUT,
    # NOT_APPLICABLE_FOR_REGIME, DERIVED_Q4_INPUT, plus direct non-finite / null guards).
    healthy_periods = prepare_periods(
        facts({(2024, None): healthy_base, (2025, None): healthy_current}),
        issuer(),
        as_of=date(2026, 6, 1),
    )
    mixed_dio = calculate_ratios(
        healthy_periods.with_columns(pl.lit(True).alias("_mixed_IS_COST_OF_GOODS_SOLD"))
    ).row(-1, named=True)
    assert mixed_dio["dio"] is None
    assert mixed_dio["dio_flag"] == "MIXED_TAXONOMY"
    assert mixed_dio["cash_conversion_cycle"] is None
    assert mixed_dio["cash_conversion_cycle_flag"] == "MIXED_TAXONOMY"

    missing_inv = run_pair(
        {k: v for k, v in healthy_base.items() if k != "BS_INVENTORIES"},
        {k: v for k, v in healthy_current.items() if k != "BS_INVENTORIES"},
    ).row(-1, named=True)
    assert missing_inv["dio"] is None
    assert missing_inv["dio_flag"] == "MISSING_INPUT"
    assert missing_inv["cash_conversion_cycle"] is None
    assert missing_inv["cash_conversion_cycle_flag"] == "MISSING_INPUT"

    bank_row = run_pair(healthy_base, healthy_current, regime="BANK").row(
        -1, named=True
    )
    for col in ("dio", "dso", "dpo", "cash_conversion_cycle"):
        assert bank_row[col] is None
        assert bank_row[f"{col}_flag"] == "NOT_APPLICABLE_FOR_REGIME"

    direct_probe = _days_and_cycle(
        pl.DataFrame(
            {
                "inventory_turnover": [
                    0.0,
                    4.0,
                    None,
                    float("nan"),
                    float("inf"),
                    float("-inf"),
                    0.005,
                    4.0,
                    4.0,
                ],
                "inventory_turnover_flag": [
                    "MIXED_TAXONOMY",
                    "DERIVED_Q4_INPUT",
                    "VALID",
                    "VALID",
                    "VALID",
                    "VALID",
                    "DERIVED_Q4_INPUT",
                    None,
                    "DERIVED_Q4_INPUT",
                ],
                "receivables_turnover": [4.0] * 8 + [0.005],
                "receivables_turnover_flag": ["VALID"] * 9,
                "payables_turnover": [5.0] * 9,
                "payables_turnover_flag": ["VALID"] * 9,
            }
        )
    )
    assert direct_probe["dio"].to_list() == [
        None,
        pytest.approx(91.25),
        None,
        None,
        None,
        None,
        None,
        None,
        pytest.approx(91.25),
    ]
    assert direct_probe["dio_flag"].to_list() == [
        "MIXED_TAXONOMY",
        "DERIVED_Q4_INPUT",
        "MISSING_INPUT",
        "NUMERIC_OVERFLOW",
        "NUMERIC_OVERFLOW",
        "NUMERIC_OVERFLOW",
        "TINY_DENOMINATOR",
        "MISSING_INPUT",
        "DERIVED_Q4_INPUT",
    ]
    assert direct_probe["dso"][8] is None
    assert direct_probe["dso_flag"][8] == "TINY_DENOMINATOR"
    assert direct_probe["cash_conversion_cycle"][8] is None
    assert direct_probe["cash_conversion_cycle_flag"].to_list() == [
        "MIXED_TAXONOMY",
        "DERIVED_Q4_INPUT",
        "MISSING_INPUT",
        "NUMERIC_OVERFLOW",
        "NUMERIC_OVERFLOW",
        "NUMERIC_OVERFLOW",
        "TINY_DENOMINATOR",
        "MISSING_INPUT",
        "TINY_DENOMINATOR",
    ]
    for col in ("dio", "dso", "dpo", "cash_conversion_cycle"):
        assert direct_probe.schema[col] == pl.Float64

    # 5. revenue_growth_yoy outlier & exact boundaries (prior = 500, 999_999_999, 0, -500, 1e9).
    rev_outlier = run_pair(
        {**healthy_base, "IS_NET_REVENUE": 500.0},
        {**healthy_current, "IS_NET_REVENUE": 1_300_000_000_000.0},
    ).row(-1, named=True)
    assert rev_outlier["revenue_growth_yoy"] is None
    assert rev_outlier["revenue_growth_yoy_flag"] == "TINY_DENOMINATOR"
    assert rev_outlier["fcf_to_revenue_flag"] == "VALID"

    rev_below_floor = run_pair(
        {**healthy_base, "IS_NET_REVENUE": 999_999_999.0},
        {**healthy_current, "IS_NET_REVENUE": 1_500_000_000.0},
    ).row(-1, named=True)
    assert rev_below_floor["revenue_growth_yoy"] is None
    assert rev_below_floor["revenue_growth_yoy_flag"] == "TINY_DENOMINATOR"

    rev_zero_base = run_pair(
        {**healthy_base, "IS_NET_REVENUE": 0.0},
        {**healthy_current, "IS_NET_REVENUE": 1_300_000_000_000.0},
    ).row(-1, named=True)
    assert rev_zero_base["revenue_growth_yoy"] is None
    assert rev_zero_base["revenue_growth_yoy_flag"] == "NON_POSITIVE_BASE_PERIOD"

    rev_neg_base = run_pair(
        {**healthy_base, "IS_NET_REVENUE": -500.0},
        {**healthy_current, "IS_NET_REVENUE": 1_300_000_000_000.0},
    ).row(-1, named=True)
    assert rev_neg_base["revenue_growth_yoy"] is None
    assert rev_neg_base["revenue_growth_yoy_flag"] == "NON_POSITIVE_BASE_PERIOD"

    rev_exact_floor = run_pair(
        {**healthy_base, "IS_NET_REVENUE": 1_000_000_000.0},
        {**healthy_current, "IS_NET_REVENUE": 1_500_000_000.0},
    ).row(-1, named=True)
    assert rev_exact_floor["revenue_growth_yoy"] == pytest.approx(0.5, rel=1e-9)
    assert rev_exact_floor["revenue_growth_yoy_flag"] == "VALID"

    # Derived-Q4 provenance must NOT override TINY_DENOMINATOR in _ratio for
    # fcf_to_revenue or revenue_growth_yoy (while healthy derived rows retain DERIVED_Q4_INPUT).
    lcm_periods = prepare_periods(
        facts({(2024, None): lcm_prior, (2025, None): lcm_current}),
        issuer(),
        as_of=date(2026, 6, 1),
    )
    derived_tiny = calculate_ratios(
        lcm_periods.with_columns(
            pl.lit(True).alias("_derived_IS_NET_REVENUE"),
            pl.lit(True).alias("_derived_IS_NET_REVENUE_prior"),
        )
    ).row(-1, named=True)
    assert derived_tiny["fcf_to_revenue"] is None
    assert derived_tiny["fcf_to_revenue_flag"] == "TINY_DENOMINATOR"
    assert derived_tiny["revenue_growth_yoy"] is None
    assert derived_tiny["revenue_growth_yoy_flag"] == "TINY_DENOMINATOR"

    derived_healthy = calculate_ratios(
        healthy_periods.with_columns(
            pl.lit(True).alias("_derived_IS_NET_REVENUE"),
            pl.lit(True).alias("_derived_IS_NET_REVENUE_prior"),
        )
    ).row(-1, named=True)
    assert derived_healthy["fcf_to_revenue"] == pytest.approx(0.1, rel=1e-9)
    assert derived_healthy["fcf_to_revenue_flag"] == "DERIVED_Q4_INPUT"
    assert derived_healthy["revenue_growth_yoy"] == pytest.approx(0.25, rel=1e-9)
    assert derived_healthy["revenue_growth_yoy_flag"] == "DERIVED_Q4_INPUT"

    # 6. fcf_to_revenue exact boundary at revenue == 1e9 VND vs < 1e9 VND.
    fcf_below_floor = run_pair(
        healthy_base,
        {
            **healthy_current,
            "IS_NET_REVENUE": 999_999_999.0,
            "CF_OPERATING_CASH_FLOW": 300_000_000.0,
            "CF_CAPITAL_EXPENDITURE": -100_000_000.0,
        },
    ).row(-1, named=True)
    assert fcf_below_floor["fcf_to_revenue"] is None
    assert fcf_below_floor["fcf_to_revenue_flag"] == "TINY_DENOMINATOR"

    fcf_exact_floor = run_pair(
        healthy_base,
        {
            **healthy_current,
            "IS_NET_REVENUE": 1_000_000_000.0,
            "CF_OPERATING_CASH_FLOW": 300_000_000.0,
            "CF_CAPITAL_EXPENDITURE": -100_000_000.0,
        },
    ).row(-1, named=True)
    assert fcf_exact_floor["fcf_to_revenue"] == pytest.approx(0.2, rel=1e-9)
    assert fcf_exact_floor["fcf_to_revenue_flag"] == "VALID"

    # 7. Normal healthy firm (revenue = 50e9, turnover = 4.0/4.0/5.0) unchanged to 1e-9.
    healthy = run_pair(healthy_base, healthy_current).row(-1, named=True)
    assert healthy["dio"] == pytest.approx(365.0 / 4.0, rel=1e-9)
    assert healthy["dio_flag"] == "VALID"
    assert healthy["dso"] == pytest.approx(365.0 / 4.0, rel=1e-9)
    assert healthy["dso_flag"] == "VALID"
    assert healthy["dpo"] == pytest.approx(365.0 / 5.0, rel=1e-9)
    assert healthy["dpo_flag"] == "VALID"
    assert healthy["cash_conversion_cycle"] == pytest.approx(
        365.0 / 4.0 + 365.0 / 4.0 - 365.0 / 5.0, rel=1e-9
    )
    assert healthy["cash_conversion_cycle_flag"] == "VALID"
    assert healthy["fcf_to_revenue"] == pytest.approx(0.1, rel=1e-9)
    assert healthy["fcf_to_revenue_flag"] == "VALID"
    assert healthy["revenue_growth_yoy"] == pytest.approx(0.25, rel=1e-9)
    assert healthy["revenue_growth_yoy_flag"] == "VALID"

    # 8. Pin locked R12 floor constants.
    from finintel.analytics.ratios import (
        MIN_REVENUE_DENOMINATOR_VND,
        MIN_TURNOVER_FOR_DAYS,
    )

    assert MIN_REVENUE_DENOMINATOR_VND == 1_000_000_000.0
    assert MIN_TURNOVER_FOR_DAYS == 0.01


def test_preprocessor_uses_only_training_statistics() -> None:
    from finintel.ml.unsupervised import CrossSectionalPreprocessor

    train = pl.DataFrame(
        {
            "interest_coverage": [1.0, 2.0, 3.0, 4.0, None, None],
            "interest_coverage_flag": ["VALID"] * 4
            + ["NO_INTEREST_EXPENSE", "MISSING_INPUT"],
            "ebit_ttm": [1.0] * 6,
            "roa": [0.1, 0.2, 0.3, None, 0.4, None],
            "icb_code_level2": ["A", "A", "B", "A", "B", "C"],
            "accounting_regime": ["CORPORATE"] * 6,
        }
    )
    processor = CrossSectionalPreprocessor(("interest_coverage", "roa")).fit(train)
    original = processor.transform(train)
    raw = processor.impute(train)
    assert raw["interest_coverage"][4] == pytest.approx(3.85)
    assert raw["interest_coverage_missing"].to_list() == [0.0, 0.0, 0.0, 0.0, 0.0, 1.0]
    assert raw["roa"][3] == pytest.approx((0.103 + 0.2) / 2)
    assert raw["roa_missing"].to_list() == [0, 0, 0, 1, 0, 1]
    processor.transform(train.with_columns(pl.lit(1e15).alias("roa")))
    assert processor.transform(train).equals(original)


def test_unsupervised_exports_names_and_scales_anomaly_by_training_rank() -> None:
    from finintel.ml.unsupervised import UNSUPERVISED_FEATURE_SET, FinancialArchetypes

    source = pl.DataFrame(
        {
            "accounting_regime": ["CORPORATE"] * 30,
            **{
                name: [float((i * (j + 7) + i * i * (j + 1)) % 97) for i in range(30)]
                for j, name in enumerate(UNSUPERVISED_FEATURE_SET)
            },
        }
    )
    model = FinancialArchetypes().fit(source)
    scored = model.transform(source)
    assert 3 <= len(model.component_names) <= 5
    assert 3 <= scored["cluster_id"].n_unique() <= 6
    assert scored["anomaly_percentile_rank"].max() == 100.0
    assert scored["statistical_outlier_flag"].sum() >= 1
    outlier_flags = scored.filter(pl.col("statistical_outlier_flag"))[
        "anomaly_flag"
    ].to_list()
    assert all(
        isinstance(flag, str) and flag.startswith("Hồ sơ tài chính đặc thù")
        for flag in outlier_flags
    )
    assert (
        scored.filter(~pl.col("statistical_outlier_flag"))["anomaly_flag"].null_count()
        == scored.filter(~pl.col("statistical_outlier_flag")).height
    )

    safe_and_distressed = pl.concat(
        [
            source.head(1).with_columns(
                pl.lit("SAFE_ZONE").alias("altman_zone"),
                pl.lit(500.0).alias("roa"),
                pl.lit(500.0).alias("ebit_margin"),
                pl.lit(500.0).alias("roic"),
                pl.lit(500.0).alias("current_ratio"),
                pl.lit(-500.0).alias("liabilities_to_assets"),
                pl.lit(-500.0).alias("financial_debt_to_assets"),
            ),
            source.head(1).with_columns(
                pl.lit("SAFE_ZONE").alias("altman_zone"),
                pl.lit(-500.0).alias("roa"),
                pl.lit(-500.0).alias("ebit_margin"),
                pl.lit(0.1).alias("current_ratio"),
                pl.lit(500.0).alias("liabilities_to_assets"),
            ),
            source.head(1).with_columns(
                pl.lit("DISTRESS_ZONE").alias("altman_zone"),
                pl.lit(-500.0).alias("roa"),
                pl.lit(-500.0).alias("ebit_margin"),
                pl.lit(0.1).alias("current_ratio"),
                pl.lit(500.0).alias("liabilities_to_assets"),
                pl.lit(500.0).alias("financial_debt_to_assets"),
            ),
        ]
    )
    directional_scored = model.transform(safe_and_distressed)
    assert directional_scored["statistical_outlier_flag"].to_list() == [
        True,
        True,
        True,
    ]
    safe_pos_flag, safe_neutral_flag, distress_flag = directional_scored[
        "anomaly_flag"
    ].to_list()
    assert safe_pos_flag == "Hồ sơ tài chính đặc thù (Ngoại lai đa biến — Tích cực)"
    assert safe_neutral_flag == "Hồ sơ tài chính đặc thù (Ngoại lai đa biến)"
    assert "Tiêu cực" not in safe_pos_flag and "Tiêu cực" not in safe_neutral_flag
    assert distress_flag == "Hồ sơ tài chính đặc thù (Ngoại lai đa biến — Tiêu cực)"
    keyed = source.with_columns(
        pl.Series("issuer_id", [f"ISS_{i:02d}" for i in range(30)]),
        pl.lit("CONSOLIDATED").alias("statement_scope"),
        pl.lit("QUARTER").alias("period_type"),
        pl.lit(date(2025, 12, 31)).alias("period_end_date"),
        pl.Series("filing_id", [f"FIL_{i:02d}" for i in range(30)]),
    )
    scored_keyed = model.transform(keyed)
    assert scored_keyed["issuer_id"].to_list() == [f"ISS_{i:02d}" for i in range(30)]
    assert scored_keyed["filing_id"].to_list() == [f"FIL_{i:02d}" for i in range(30)]


def test_preprocessor_clip_range_clips_unsupervised_and_preserves_default_none() -> (
    None
):
    from finintel.ml.unsupervised import CrossSectionalPreprocessor

    train = pl.DataFrame(
        {
            "roa": [0.05, 0.06, 0.07, 0.08, 0.09, 0.10, 0.11, 0.12],
            "cash_conversion_cycle": [
                30.0,
                35.0,
                40.0,
                45.0,
                50.0,
                55.0,
                60.0,
                5000.0,
            ],
            "accounting_regime": ["CORPORATE"] * 8,
        }
    )
    probe = pl.DataFrame(
        {
            "roa": [0.08],
            "cash_conversion_cycle": [5000.0],
            "accounting_regime": ["CORPORATE"],
        }
    )
    unclipped = CrossSectionalPreprocessor(("roa", "cash_conversion_cycle")).fit(train)
    clipped = CrossSectionalPreprocessor(
        ("roa", "cash_conversion_cycle"), clip_range=(-5.0, 5.0)
    ).fit(train)

    out_unclipped = unclipped.transform(probe)
    out_clipped = clipped.transform(probe)
    assert out_unclipped["cash_conversion_cycle"].item() > 5.0
    assert out_clipped["cash_conversion_cycle"].item() == pytest.approx(5.0)

    with pytest.raises(ContractViolationError, match="clip_range"):
        CrossSectionalPreprocessor(("roa",), clip_range=(5.0, -5.0))


def test_financial_archetypes_unique_cluster_names_including_neutral_and_outlier_resistance() -> (
    None
):
    from finintel.ml.unsupervised import (
        UNSUPERVISED_FEATURE_SET,
        FinancialArchetypes,
        _build_unique_archetype_names,
    )

    width = len(UNSUPERVISED_FEATURE_SET)
    neutral_centers = np.zeros((4, width), dtype=np.float64)
    neutral_centers[1, 0] = 0.10
    neutral_centers[2, 0] = 0.10
    neutral_centers[3, 1] = -0.20
    neutral_names = _build_unique_archetype_names(neutral_centers)
    assert len(neutral_names) == 4
    assert len(set(neutral_names)) == 4

    duplicate_signal_centers = np.zeros((3, width), dtype=np.float64)
    duplicate_signal_centers[0, 0] = 1.5
    duplicate_signal_centers[0, 1] = 1.2
    duplicate_signal_centers[0, 2] = 0.8
    duplicate_signal_centers[1, 0] = 2.0
    duplicate_signal_centers[1, 1] = 1.4
    duplicate_signal_centers[1, 2] = -0.9
    duplicate_signal_centers[2, 0] = 2.0
    duplicate_signal_centers[2, 1] = 1.4
    duplicate_signal_centers[2, 2] = -0.9
    dup_names = _build_unique_archetype_names(duplicate_signal_centers)
    assert len(dup_names) == 3
    assert len(set(dup_names)) == 3

    rows: dict[str, list[float]] = {
        name: [float((i * (j + 5) + (i % 7) * (j + 3)) % 41) for i in range(36)]
        for j, name in enumerate(UNSUPERVISED_FEATURE_SET)
    }
    rows["cash_conversion_cycle"][-1] = 5000.0
    rows["interest_coverage"][-2] = 200.0
    source = pl.DataFrame(
        {
            "accounting_regime": ["CORPORATE"] * 36,
            **rows,
        }
    )
    model = FinancialArchetypes().fit(source)
    assert len(set(model._archetypes)) == len(model._archetypes)
    scaled_matrix = (
        model.preprocessor.transform(source).select(UNSUPERVISED_FEATURE_SET).to_numpy()
    )
    assert float(np.max(np.abs(scaled_matrix))) <= 5.0 + 1e-12
    scored = model.transform(source)
    assert (
        scored["cluster_archetype_name"].n_unique() == scored["cluster_id"].n_unique()
    )


def test_build_ml_artifacts_scores_tt200_and_tt99_quarters_while_keeping_annual_classical_only() -> (
    None
):
    from finintel.ml.tables import build_ml_artifacts
    from tests.real_financial import AS_OF
    from tests.unit.test_ml08_model_card import build_ml08_real_shape_fixture

    actual_facts, actual_issuers, actual_events = build_ml08_real_shape_fixture()
    artifacts = build_ml_artifacts(
        actual_facts,
        actual_issuers,
        as_of=AS_OF,
        validation_start=None,
        test_start=date(2025, 1, 1),
        approved_target=True,
        require_exact_filing=True,
        target_mode="REGULATORY_DISTRESS",
        regulatory_events=actual_events,
        include_model_card=False,
    )
    scores = artifacts.scores_table
    quarters = scores.filter(pl.col("period_type") == "QUARTER")
    tt99 = (
        quarters.filter(pl.col("taxonomy_version") == "VAS_TT99_2025")
        if "taxonomy_version" in quarters.columns
        else quarters.filter(pl.col("period_end_date") >= date(2026, 1, 1))
    )
    assert tt99.height > 0
    assert tt99["pd_display_suppressed"].all()
    assert tt99["calibrated_distress_prob"].null_count() == tt99.height
    assert quarters["pca_pc1"].drop_nulls().len() > 0
    assert quarters["shap_top_drivers_json"].drop_nulls().len() > 0
    annual = scores.filter(pl.col("period_type") == "ANNUAL")
    assert annual.height > 0
    assert annual["altman_z_double_prime"].drop_nulls().len() > 0
    for name in ("pca_pc1", "calibrated_distress_prob", "shap_top_drivers_json"):
        assert annual[name].null_count() == annual.height
    assert artifacts.run_manifest["peer_standardization_mode"] == "PIT_REGIME_SYMMETRIC"
    assert artifacts.run_manifest["scored_taxonomies"] == [
        "VAS_TT200_2014",
        "VAS_TT99_2025",
    ]
    assert artifacts.run_manifest["scored_period_types"] == ["QUARTER"]
    assert artifacts.run_manifest["oof_strategy"] == "PURGED_TEMPORAL_OOF"
    assert artifacts.evaluation_report["validation"]["evaluation_role"] == (
        "INNER_PURGED_OOF_CALIBRATION"
    )


def test_consecutive_loss_quarters_survives_later_restatement_of_prior_quarter() -> (
    None
):
    """T4.2: historical NI revisions remain visible at earlier a_t without future leakage."""
    from finintel.analytics.intermediates import _compute_consecutive_loss_quarters

    def _set_avail(
        frame: pl.DataFrame,
        avail_map: dict[tuple[int, int | None], date],
    ) -> pl.DataFrame:
        expr = pl.col("effective_available_at")
        pub_expr = pl.col("published_at")
        for (yr, q), dt in avail_map.items():
            cond = (
                (pl.col("fiscal_year") == yr) & pl.col("fiscal_quarter").is_null()
                if q is None
                else (pl.col("fiscal_year") == yr) & (pl.col("fiscal_quarter") == q)
            )
            expr = pl.when(cond).then(pl.lit(dt)).otherwise(expr)
            pub_expr = pl.when(cond).then(pl.lit(dt)).otherwise(pub_expr)
        return frame.with_columns(
            expr.alias("effective_available_at"),
            pub_expr.alias("published_at"),
            pl.lit("EXACT_FILING").alias("published_at_basis"),
        )

    def _restated_q1(
        base: pl.DataFrame, *, new_ni: float, avail: date, filing_id: str
    ) -> pl.DataFrame:
        return base.filter(
            (pl.col("fiscal_year") == 2021)
            & (pl.col("fiscal_quarter") == 1)
            & (pl.col("metric_id") == "IS_NET_INCOME")
        ).with_columns(
            pl.lit(new_ni, dtype=pl.Float64).alias("value"),
            pl.lit(2, dtype=pl.Int64).alias("revision_no"),
            pl.lit(filing_id).alias("filing_id"),
            pl.lit([filing_id]).alias("source_filing_ids"),
            pl.lit(avail).alias("published_at"),
            pl.lit(avail).alias("effective_available_at"),
            pl.lit("EXACT_FILING").alias("published_at_basis"),
            pl.lit("AUDITED_UPDATE").alias("revision_reason"),
        )

    # Sub-case A: 2021Q1 rev1 = -10B (2021-04-20), rev2 = -8B (2022-04-15);
    # 2021Q2 = -12B (2021-07-25). At 2021Q2 (a_t=2021-07-25), streak must be 2.0.
    base_two_q = _set_avail(
        facts(
            {
                (2021, 1): {"BS_TOTAL_ASSETS": 100e9, "IS_NET_INCOME": -10e9},
                (2021, 2): {"BS_TOTAL_ASSETS": 100e9, "IS_NET_INCOME": -12e9},
            },
            issuer_id="LOSS_REV",
        ),
        {(2021, 1): date(2021, 4, 20), (2021, 2): date(2021, 7, 25)},
    )
    loss_to_loss = pl.concat(
        [
            base_two_q,
            _restated_q1(
                base_two_q,
                new_ni=-8e9,
                avail=date(2022, 4, 15),
                filing_id="LOSS_REV-2021-1-R2",
            ),
        ]
    )
    p_after_rev2 = prepare_periods(
        loss_to_loss,
        issuer("LOSS_REV"),
        as_of=date(2022, 12, 31),
        include_ml_inputs=True,
    )
    p_before_rev2 = prepare_periods(
        loss_to_loss,
        issuer("LOSS_REV"),
        as_of=date(2021, 8, 1),
        include_ml_inputs=True,
    )
    assert p_after_rev2.schema["consecutive_loss_quarters"] == pl.Float64
    q2_after = p_after_rev2.filter(
        (pl.col("fiscal_year") == 2021) & (pl.col("fiscal_quarter") == 2)
    ).row(0, named=True)
    q2_before = p_before_rev2.filter(
        (pl.col("fiscal_year") == 2021) & (pl.col("fiscal_quarter") == 2)
    ).row(0, named=True)
    q1_before = p_before_rev2.filter(
        (pl.col("fiscal_year") == 2021) & (pl.col("fiscal_quarter") == 1)
    ).row(0, named=True)
    assert q2_after["_period_available_at"] == date(2021, 7, 25)
    assert q2_after["consecutive_loss_quarters"] == pytest.approx(2.0)
    assert q2_before["consecutive_loss_quarters"] == pytest.approx(2.0)
    assert q1_before["consecutive_loss_quarters"] == pytest.approx(1.0)

    # Sub-case B: 2021Q1 rev1 = -10B (2021-04-20) restated to PROFIT +5B (2022-04-15).
    # At 2021Q2 (a_t=2021-07-25), 2021Q1 must still be seen as -10B (streak == 2.0).
    # At 2022Q2 (a_t=2022-07-25), 2021Q1 rev2 (+5B) is visible and breaks the streak (5.0, not 6.0).
    base_six_q = _set_avail(
        facts(
            {
                (2021, 1): {"BS_TOTAL_ASSETS": 100e9, "IS_NET_INCOME": -10e9},
                (2021, 2): {"BS_TOTAL_ASSETS": 100e9, "IS_NET_INCOME": -12e9},
                (2021, 3): {"BS_TOTAL_ASSETS": 100e9, "IS_NET_INCOME": -6e9},
                (2021, 4): {"BS_TOTAL_ASSETS": 100e9, "IS_NET_INCOME": -7e9},
                (2022, 1): {"BS_TOTAL_ASSETS": 100e9, "IS_NET_INCOME": -9e9},
                (2022, 2): {"BS_TOTAL_ASSETS": 100e9, "IS_NET_INCOME": -4e9},
            },
            issuer_id="LOSS_REV",
        ),
        {
            (2021, 1): date(2021, 4, 20),
            (2021, 2): date(2021, 7, 25),
            (2021, 3): date(2021, 10, 25),
            (2021, 4): date(2022, 1, 25),
            (2022, 1): date(2022, 4, 25),
            (2022, 2): date(2022, 7, 25),
        },
    )
    loss_to_profit = pl.concat(
        [
            base_six_q,
            _restated_q1(
                base_six_q,
                new_ni=5e9,
                avail=date(2022, 4, 15),
                filing_id="LOSS_REV-2021-1-PROFIT-R2",
            ),
        ]
    )
    p_profit = prepare_periods(
        loss_to_profit,
        issuer("LOSS_REV"),
        as_of=date(2022, 12, 31),
        include_ml_inputs=True,
    )
    row_21q2 = p_profit.filter(
        (pl.col("fiscal_year") == 2021) & (pl.col("fiscal_quarter") == 2)
    ).row(0, named=True)
    row_21q3 = p_profit.filter(
        (pl.col("fiscal_year") == 2021) & (pl.col("fiscal_quarter") == 3)
    ).row(0, named=True)
    row_22q2 = p_profit.filter(
        (pl.col("fiscal_year") == 2022) & (pl.col("fiscal_quarter") == 2)
    ).row(0, named=True)
    assert row_21q2["_period_available_at"] == date(2021, 7, 25)
    assert row_21q2["consecutive_loss_quarters"] == pytest.approx(2.0)
    assert row_21q3["consecutive_loss_quarters"] == pytest.approx(3.0)
    assert row_22q2["_period_available_at"] == date(2022, 7, 25)
    assert row_22q2["consecutive_loss_quarters"] == pytest.approx(5.0)

    # Sub-case C: Direct check on 2021Q1 itself at a_t=2021-04-20 (not None!),
    # at a_t=2022-04-15 (sees profit rev2 -> 0.0), and at a_t=2021-04-19 (None),
    # plus null availability, non-finite value, non-corporate, annual, null quarter.
    dirty_facts = pl.concat(
        [
            loss_to_profit,
            loss_to_profit.head(1).with_columns(
                pl.lit("IS_NET_INCOME").alias("metric_id"),
                pl.lit(None, dtype=pl.Date).alias("effective_available_at"),
                pl.lit(3, dtype=pl.Int64).alias("revision_no"),
                pl.lit("LOSS_REV-NULL-AVAIL").alias("filing_id"),
            ),
            loss_to_profit.head(1).with_columns(
                pl.lit("IS_NET_INCOME").alias("metric_id"),
                pl.lit(float("nan")).alias("value"),
                pl.lit(4, dtype=pl.Int64).alias("revision_no"),
                pl.lit("LOSS_REV-NAN").alias("filing_id"),
                pl.lit(date(2022, 5, 1)).alias("effective_available_at"),
            ),
        ]
    )
    probe_frame = pl.DataFrame(
        {
            "issuer_id": ["LOSS_REV"] * 7,
            "statement_scope": ["CONSOLIDATED"] * 7,
            "accounting_regime": ["CORPORATE"] * 4 + ["BANK", "CORPORATE", "CORPORATE"],
            "period_type": ["QUARTER"] * 5 + ["ANNUAL", "QUARTER"],
            "fiscal_year": [2021, 2021, 2021, 2021, 2021, 2021, 2021],
            "fiscal_quarter": [1, 1, 1, 1, 1, None, None],
            "_period_available_at": [
                date(2021, 4, 20),
                date(2022, 4, 15),
                date(2021, 4, 19),
                None,
                date(2021, 4, 20),
                date(2022, 4, 15),
                date(2021, 4, 20),
            ],
        }
    )
    direct_out = _compute_consecutive_loss_quarters(dirty_facts, probe_frame)
    assert direct_out.schema["consecutive_loss_quarters"] == pl.Float64
    assert direct_out["consecutive_loss_quarters"].to_list() == [
        pytest.approx(1.0),
        pytest.approx(0.0),
        None,
        None,
        None,
        None,
        None,
    ]

    # Sub-case D: Q4-derived (AUDITED ANNUAL - 9M) revision preservation.
    # 2021Q1..Q3 = -5B each; 2021 ANNUAL rev1 = -20B (avail=2022-03-25 -> Q4 = -5B);
    # 2021 ANNUAL rev2 = +10B (avail=2023-03-25 -> Q4 = +25B); 2022Q1..2023Q1 = -4B each.
    q4_base = _set_avail(
        facts(
            {
                (2021, 1): {"BS_TOTAL_ASSETS": 100e9, "IS_NET_INCOME": -5e9},
                (2021, 2): {"BS_TOTAL_ASSETS": 100e9, "IS_NET_INCOME": -5e9},
                (2021, 3): {"BS_TOTAL_ASSETS": 100e9, "IS_NET_INCOME": -5e9},
                (2021, None): {"BS_TOTAL_ASSETS": 100e9, "IS_NET_INCOME": -20e9},
                (2022, 1): {"BS_TOTAL_ASSETS": 100e9, "IS_NET_INCOME": -4e9},
                (2022, 2): {"BS_TOTAL_ASSETS": 100e9, "IS_NET_INCOME": -4e9},
                (2022, 3): {"BS_TOTAL_ASSETS": 100e9, "IS_NET_INCOME": -4e9},
                (2022, 4): {"BS_TOTAL_ASSETS": 100e9, "IS_NET_INCOME": -4e9},
                (2023, 1): {"BS_TOTAL_ASSETS": 100e9, "IS_NET_INCOME": -4e9},
            },
            issuer_id="Q4_REV",
        ),
        {
            (2021, 1): date(2021, 4, 20),
            (2021, 2): date(2021, 7, 20),
            (2021, 3): date(2021, 10, 20),
            (2021, None): date(2022, 3, 25),
            (2022, 1): date(2022, 4, 25),
            (2022, 2): date(2022, 7, 25),
            (2022, 3): date(2022, 10, 25),
            (2022, 4): date(2023, 1, 25),
            (2023, 1): date(2023, 4, 25),
        },
    )
    annual_rev2 = q4_base.filter(
        (pl.col("fiscal_year") == 2021)
        & (pl.col("period_type") == "ANNUAL")
        & (pl.col("metric_id") == "IS_NET_INCOME")
    ).with_columns(
        pl.lit(10e9, dtype=pl.Float64).alias("value"),
        pl.lit(2, dtype=pl.Int64).alias("revision_no"),
        pl.lit("Q4_REV-2021-ANN-R2").alias("filing_id"),
        pl.lit(["Q4_REV-2021-ANN-R2"]).alias("source_filing_ids"),
        pl.lit(date(2023, 3, 25)).alias("published_at"),
        pl.lit(date(2023, 3, 25)).alias("effective_available_at"),
        pl.lit("AUDITED_UPDATE").alias("revision_reason"),
    )
    q4_facts = pl.concat([q4_base, annual_rev2])
    q4_probe = pl.DataFrame(
        {
            "issuer_id": ["Q4_REV", "Q4_REV"],
            "statement_scope": ["CONSOLIDATED", "CONSOLIDATED"],
            "accounting_regime": ["CORPORATE", "CORPORATE"],
            "period_type": ["QUARTER", "QUARTER"],
            "fiscal_year": [2022, 2023],
            "fiscal_quarter": [1, 1],
            "_period_available_at": [date(2022, 4, 25), date(2023, 4, 25)],
        }
    )
    q4_out = _compute_consecutive_loss_quarters(q4_facts, q4_probe)
    # At 2022Q1 (2022-04-25), derived 2021Q4 rev1 (-5B) is visible -> 5 consecutive losses.
    # At 2023Q1 (2023-04-25), derived 2021Q4 rev2 (+25B) is visible -> stops at 2021Q4 -> 5 losses (2022Q1..2023Q1), not 9.
    assert q4_out["consecutive_loss_quarters"].to_list() == [
        pytest.approx(5.0),
        pytest.approx(5.0),
    ]

    # Direct unit checks on _latest_visible_ni boundaries & revision priority.
    from finintel.analytics.intermediates import _latest_visible_ni

    revs = [
        (-10e9, date(2021, 4, 20)),
        (-8e9, date(2021, 4, 20)),
        (5e9, date(2022, 4, 15)),
    ]
    assert _latest_visible_ni((), date(2022, 1, 1)) is None
    assert _latest_visible_ni(revs, date(2021, 4, 19)) is None
    assert _latest_visible_ni(revs, date(2021, 4, 20)) == pytest.approx(-8e9)
    assert _latest_visible_ni(revs, date(2022, 4, 14)) == pytest.approx(-8e9)
    assert _latest_visible_ni(revs, date(2022, 4, 15)) == pytest.approx(5e9)


def test_consecutive_loss_quarters_retractions_semiannual_and_mutation_edges() -> None:
    """T4.2 Fix Round 1 (F1, F2, F5): retraction tombstones, mixed SEMI_ANNUAL/ANNUAL slots, and edge mutants."""
    from finintel.analytics.intermediates import (
        _compute_consecutive_loss_quarters,
        _latest_visible_ni,
    )
    from finintel.normalization.mapper import FACT_SCHEMA

    def _set_avail(
        frame: pl.DataFrame,
        avail_map: dict[tuple[int, int | None], date],
    ) -> pl.DataFrame:
        expr = pl.col("effective_available_at")
        pub_expr = pl.col("published_at")
        for (yr, q), dt in avail_map.items():
            cond = (
                (pl.col("fiscal_year") == yr) & pl.col("fiscal_quarter").is_null()
                if q is None
                else (pl.col("fiscal_year") == yr) & (pl.col("fiscal_quarter") == q)
            )
            expr = pl.when(cond).then(pl.lit(dt)).otherwise(expr)
            pub_expr = pl.when(cond).then(pl.lit(dt)).otherwise(pub_expr)
        return frame.with_columns(
            expr.alias("effective_available_at"),
            pub_expr.alias("published_at"),
            pl.lit("EXACT_FILING").alias("published_at_basis"),
        )

    def _probe(
        issuer_id: str,
        rows: list[tuple[int | None, int | None, date | None]],
    ) -> pl.DataFrame:
        return pl.DataFrame(
            {
                "issuer_id": [issuer_id] * len(rows),
                "statement_scope": ["CONSOLIDATED"] * len(rows),
                "accounting_regime": ["CORPORATE"] * len(rows),
                "period_type": ["QUARTER"] * len(rows),
                "fiscal_year": [r[0] for r in rows],
                "fiscal_quarter": [r[1] for r in rows],
                "_period_available_at": [r[2] for r in rows],
            },
            schema={
                "issuer_id": pl.String,
                "statement_scope": pl.String,
                "accounting_regime": pl.String,
                "period_type": pl.String,
                "fiscal_year": pl.Int32,
                "fiscal_quarter": pl.Int32,
                "_period_available_at": pl.Date,
            },
        )

    # F1a: Single-provider null restatement (tombstone must prevent resurrecting rev1 loss).
    f1a_base = _set_avail(
        facts(
            {
                (2021, 1): {"IS_NET_INCOME": -10e9},
                (2021, 2): {"IS_NET_INCOME": -12e9},
            },
            issuer_id="F1A",
        ),
        {(2021, 1): date(2021, 4, 20), (2021, 2): date(2021, 7, 25)},
    )
    f1a_retract = f1a_base.filter(pl.col("fiscal_quarter") == 1).with_columns(
        pl.lit(None, dtype=pl.Float64).alias("value"),
        pl.lit(2, dtype=pl.Int64).alias("revision_no"),
        pl.lit("F1A-2021-1-R2").alias("filing_id"),
        pl.lit(["F1A-2021-1-R2"]).alias("source_filing_ids"),
        pl.lit(date(2022, 4, 15)).alias("published_at"),
        pl.lit(date(2022, 4, 15)).alias("effective_available_at"),
        pl.lit("AUDITED_UPDATE").alias("revision_reason"),
    )
    f1a_out = _compute_consecutive_loss_quarters(
        pl.concat([f1a_base, f1a_retract]),
        _probe(
            "F1A",
            [
                (2021, 2, date(2021, 7, 25)),
                (2021, 2, date(2022, 7, 25)),
                (2021, 1, date(2022, 7, 25)),
            ],
        ),
    )
    assert f1a_out["consecutive_loss_quarters"].to_list() == [
        pytest.approx(2.0),
        pytest.approx(1.0),
        None,
    ]
    assert _latest_visible_ni(
        [(-10e9, date(2021, 4, 20)), (None, date(2022, 4, 15))],
        date(2021, 7, 25),
    ) == pytest.approx(-10e9)
    assert (
        _latest_visible_ni(
            [(-10e9, date(2021, 4, 20)), (None, date(2022, 4, 15))],
            date(2022, 4, 15),
        )
        is None
    )

    # F1b: Retracted ANNUAL behind derived Q4 must emit None post-retraction.
    f1b_base = _set_avail(
        facts(
            {
                (2021, 1): {"IS_NET_INCOME": -5e9},
                (2021, 2): {"IS_NET_INCOME": -5e9},
                (2021, 3): {"IS_NET_INCOME": -5e9},
                (2021, None): {"IS_NET_INCOME": -20e9},
            },
            issuer_id="F1B",
        ),
        {
            (2021, 1): date(2021, 4, 20),
            (2021, 2): date(2021, 7, 20),
            (2021, 3): date(2021, 10, 20),
            (2021, None): date(2022, 3, 25),
        },
    )
    f1b_retract = f1b_base.filter(pl.col("period_type") == "ANNUAL").with_columns(
        pl.lit(None, dtype=pl.Float64).alias("value"),
        pl.lit(2, dtype=pl.Int64).alias("revision_no"),
        pl.lit("F1B-2021-ANN-R2").alias("filing_id"),
        pl.lit(["F1B-2021-ANN-R2"]).alias("source_filing_ids"),
        pl.lit(date(2022, 6, 1)).alias("published_at"),
        pl.lit(date(2022, 6, 1)).alias("effective_available_at"),
        pl.lit("AUDITED_UPDATE").alias("revision_reason"),
    )
    f1b_out = _compute_consecutive_loss_quarters(
        pl.concat([f1b_base, f1b_retract]),
        _probe(
            "F1B",
            [
                (2021, 4, date(2022, 4, 1)),
                (2021, 4, date(2022, 7, 1)),
            ],
        ),
    )
    assert f1b_out["consecutive_loss_quarters"].to_list() == [
        pytest.approx(4.0),
        None,
    ]

    # F1c: Cross-provider fallback when higher-priority provider retracts to null.
    f1c_vc = _set_avail(
        facts({(2021, 1): {"IS_NET_INCOME": 5e9}}, issuer_id="F1C"),
        {(2021, 1): date(2021, 4, 18)},
    ).with_columns(
        pl.lit("vietcap_iq").alias("source_provider"),
        pl.lit("F1C-VC-1").alias("filing_id"),
        pl.lit(["F1C-VC-1"]).alias("source_filing_ids"),
    )
    f1c_fhsc_r1 = _set_avail(
        facts({(2021, 1): {"IS_NET_INCOME": -10e9}}, issuer_id="F1C"),
        {(2021, 1): date(2021, 4, 20)},
    ).with_columns(
        pl.lit("fhsc").alias("source_provider"),
        pl.lit("F1C-FHSC-1").alias("filing_id"),
        pl.lit(["F1C-FHSC-1"]).alias("source_filing_ids"),
    )
    f1c_fhsc_r2 = f1c_fhsc_r1.with_columns(
        pl.lit(None, dtype=pl.Float64).alias("value"),
        pl.lit(2, dtype=pl.Int64).alias("revision_no"),
        pl.lit("F1C-FHSC-2").alias("filing_id"),
        pl.lit(["F1C-FHSC-2"]).alias("source_filing_ids"),
        pl.lit(date(2022, 4, 15)).alias("published_at"),
        pl.lit(date(2022, 4, 15)).alias("effective_available_at"),
    )
    f1c_out = _compute_consecutive_loss_quarters(
        pl.concat([f1c_vc, f1c_fhsc_r1, f1c_fhsc_r2]),
        _probe(
            "F1C",
            [
                (2021, 1, date(2021, 4, 18)),
                (2021, 1, date(2021, 4, 20)),
                (2021, 1, date(2022, 4, 14)),
                (2021, 1, date(2022, 7, 25)),
            ],
        ),
    )
    assert f1c_out["consecutive_loss_quarters"].to_list() == [
        pytest.approx(0.0),
        pytest.approx(1.0),
        pytest.approx(1.0),
        pytest.approx(0.0),
    ]

    # F1d (A-M2): Null-erasure of direct Q4 unmasks earlier audited ANNUAL only at retraction date.
    f1d_base = _set_avail(
        facts(
            {
                (2021, 1): {"IS_NET_INCOME": -5e9},
                (2021, 2): {"IS_NET_INCOME": -5e9},
                (2021, 3): {"IS_NET_INCOME": -5e9},
                (2021, 4): {"IS_NET_INCOME": 5e9},
                (2021, None): {"IS_NET_INCOME": -20e9},
            },
            issuer_id="F1D",
        ),
        {
            (2021, 1): date(2021, 4, 20),
            (2021, 2): date(2021, 7, 20),
            (2021, 3): date(2021, 10, 20),
            (2021, 4): date(2022, 1, 25),
            (2021, None): date(2022, 3, 25),
        },
    )
    f1d_q4_retract = f1d_base.filter(pl.col("fiscal_quarter") == 4).with_columns(
        pl.lit(None, dtype=pl.Float64).alias("value"),
        pl.lit(2, dtype=pl.Int64).alias("revision_no"),
        pl.lit("F1D-Q4-R2").alias("filing_id"),
        pl.lit(["F1D-Q4-R2"]).alias("source_filing_ids"),
        pl.lit(date(2022, 4, 15)).alias("published_at"),
        pl.lit(date(2022, 4, 15)).alias("effective_available_at"),
        pl.lit("AUDITED_UPDATE").alias("revision_reason"),
    )
    f1d_out = _compute_consecutive_loss_quarters(
        pl.concat([f1d_base, f1d_q4_retract]),
        _probe(
            "F1D",
            [
                (2021, 4, date(2022, 4, 1)),
                (2021, 4, date(2022, 4, 15)),
            ],
        ),
    )
    assert f1d_out["consecutive_loss_quarters"].to_list() == [
        pytest.approx(0.0),
        pytest.approx(4.0),
    ]

    # F2a: Multi-revision SEMI_ANNUAL with mixed fiscal_quarter (None vs 2).
    f2a_q = _set_avail(
        facts(
            {
                (2021, 1): {"IS_NET_INCOME": -5e9},
                (2021, 3): {"IS_NET_INCOME": -4e9},
            },
            issuer_id="F2A",
        ),
        {(2021, 1): date(2021, 4, 20), (2021, 3): date(2021, 10, 20)},
    )
    sa_rows = pl.DataFrame(
        [
            {
                "issuer_id": "F2A",
                "statement_scope": "CONSOLIDATED",
                "period_type": "SEMI_ANNUAL",
                "fiscal_year": 2021,
                "fiscal_quarter": None,
                "fiscal_year_start_date": date(2021, 1, 1),
                "period_start_date": date(2021, 1, 1),
                "period_end_date": date(2021, 6, 30),
                "period_days": 181,
                "effective_available_at": date(2021, 8, 15),
                "published_at": date(2021, 8, 15),
                "published_at_basis": "EXACT_FILING",
                "revision_no": 1,
                "filing_id": "F2A-SA-R1",
                "source_filing_ids": ["F2A-SA-R1"],
                "source_provider": "file",
                "taxonomy_version": "VAS_TT200_2014",
                "revision_reason": "ORIGINAL",
                "audit_status": "UNAUDITED",
                "audit_opinion": "UNMODIFIED",
                "derivation_method": "REPORTED_DIRECTLY",
                "metric_id": "IS_NET_INCOME",
                "value": -15e9,
                "value_type": "FLOW",
                "comparable_across_taxonomy": True,
                "is_filed_late": False,
            },
            {
                "issuer_id": "F2A",
                "statement_scope": "CONSOLIDATED",
                "period_type": "SEMI_ANNUAL",
                "fiscal_year": 2021,
                "fiscal_quarter": 2,
                "fiscal_year_start_date": date(2021, 1, 1),
                "period_start_date": date(2021, 1, 1),
                "period_end_date": date(2021, 6, 30),
                "period_days": 181,
                "effective_available_at": date(2022, 3, 25),
                "published_at": date(2022, 3, 25),
                "published_at_basis": "EXACT_FILING",
                "revision_no": 2,
                "filing_id": "F2A-SA-R2",
                "source_filing_ids": ["F2A-SA-R2"],
                "source_provider": "file",
                "taxonomy_version": "VAS_TT200_2014",
                "revision_reason": "AUDITED_UPDATE",
                "audit_status": "UNAUDITED",
                "audit_opinion": "UNMODIFIED",
                "derivation_method": "REPORTED_DIRECTLY",
                "metric_id": "IS_NET_INCOME",
                "value": 20e9,
                "value_type": "FLOW",
                "comparable_across_taxonomy": True,
                "is_filed_late": False,
            },
        ],
        schema=FACT_SCHEMA,
    )
    f2a_out = _compute_consecutive_loss_quarters(
        pl.concat([f2a_q, sa_rows]),
        _probe(
            "F2A",
            [
                (2021, 3, date(2021, 10, 20)),
                (2021, 3, date(2022, 4, 1)),
            ],
        ),
    )
    assert f2a_out["consecutive_loss_quarters"].to_list() == [
        pytest.approx(3.0),
        pytest.approx(1.0),
    ]

    # F2b: Multi-revision ANNUAL with mixed fiscal_quarter (None vs 4).
    f2b_base = _set_avail(
        facts(
            {
                (2021, 1): {"IS_NET_INCOME": -5e9},
                (2021, 2): {"IS_NET_INCOME": -5e9},
                (2021, 3): {"IS_NET_INCOME": -5e9},
                (2021, None): {"IS_NET_INCOME": -20e9},
                (2022, 1): {"IS_NET_INCOME": -4e9},
            },
            issuer_id="F2B",
        ),
        {
            (2021, 1): date(2021, 4, 20),
            (2021, 2): date(2021, 7, 20),
            (2021, 3): date(2021, 10, 20),
            (2021, None): date(2022, 3, 25),
            (2022, 1): date(2022, 4, 25),
        },
    )
    f2b_ann_r2 = f2b_base.filter(pl.col("period_type") == "ANNUAL").with_columns(
        pl.lit(4, dtype=pl.Int32).alias("fiscal_quarter"),
        pl.lit(20e9, dtype=pl.Float64).alias("value"),
        pl.lit(2, dtype=pl.Int64).alias("revision_no"),
        pl.lit("F2B-ANN-R2").alias("filing_id"),
        pl.lit(["F2B-ANN-R2"]).alias("source_filing_ids"),
        pl.lit(date(2023, 3, 25)).alias("published_at"),
        pl.lit(date(2023, 3, 25)).alias("effective_available_at"),
        pl.lit("AUDITED_UPDATE").alias("revision_reason"),
    )
    f2b_out = _compute_consecutive_loss_quarters(
        pl.concat([f2b_base, f2b_ann_r2]),
        _probe(
            "F2B",
            [
                (2022, 1, date(2022, 4, 25)),
                (2022, 1, date(2023, 4, 25)),
            ],
        ),
    )
    assert f2b_out["consecutive_loss_quarters"].to_list() == [
        pytest.approx(5.0),
        pytest.approx(1.0),
    ]

    # F5: Mutation killers & edge guards:
    # (1) fiscal_year=None -> None without TypeError
    # (2) RESTATED_REGIME_CHANGE ignored (does not break loss streak)
    # (3) exact 0.0 NI is not a loss (both current and prior)
    # (4) quarter gap breaks streak (Q1 loss, Q2 missing, Q3 loss -> 1.0)
    # (5) +inf / -inf NI ignored cleanly
    # (6) rev2 with earlier effective_available_at than rev1
    # (7) single ANNUAL arriving before direct Q4
    f5_facts = _set_avail(
        facts(
            {
                (2021, 1): {"IS_NET_INCOME": -5e9},
                (2021, 2): {"IS_NET_INCOME": 0.0},
                (2021, 3): {"IS_NET_INCOME": -3e9},
                # 2021Q4 missing -> gap before 2022Q1
                (2022, 1): {"IS_NET_INCOME": -4e9},
                (2022, 2): {"IS_NET_INCOME": -6e9},
            },
            issuer_id="F5_EDGE",
        ),
        {
            (2021, 1): date(2021, 4, 20),
            (2021, 2): date(2021, 7, 20),
            (2021, 3): date(2021, 10, 20),
            (2022, 1): date(2022, 4, 20),
            (2022, 2): date(2022, 7, 20),
        },
    )
    f5_regime_change = f5_facts.filter(
        (pl.col("fiscal_year") == 2022) & (pl.col("fiscal_quarter") == 1)
    ).with_columns(
        pl.lit(99e9, dtype=pl.Float64).alias("value"),
        pl.lit(2, dtype=pl.Int64).alias("revision_no"),
        pl.lit("F5-REGIME-CHG").alias("filing_id"),
        pl.lit(["F5-REGIME-CHG"]).alias("source_filing_ids"),
        pl.lit(date(2022, 5, 1)).alias("effective_available_at"),
        pl.lit("RESTATED_REGIME_CHANGE").alias("revision_reason"),
    )
    f5_infs = pl.concat(
        [
            f5_facts.head(1).with_columns(
                pl.lit(float("inf")).alias("value"),
                pl.lit(3, dtype=pl.Int64).alias("revision_no"),
                pl.lit("F5-POS-INF").alias("filing_id"),
                pl.lit(date(2021, 5, 1)).alias("effective_available_at"),
            ),
            f5_facts.head(1).with_columns(
                pl.lit(float("-inf")).alias("value"),
                pl.lit(4, dtype=pl.Int64).alias("revision_no"),
                pl.lit("F5-NEG-INF").alias("filing_id"),
                pl.lit(date(2021, 5, 2)).alias("effective_available_at"),
            ),
        ]
    )
    f5_out = _compute_consecutive_loss_quarters(
        pl.concat([f5_facts, f5_regime_change, f5_infs]),
        _probe(
            "F5_EDGE",
            [
                (None, 1, date(2021, 4, 20)),
                (2021, 2, date(2021, 7, 20)),
                (2021, 3, date(2021, 10, 20)),
                (2022, 1, date(2022, 4, 20)),
                (2022, 2, date(2022, 7, 20)),
            ],
        ),
    )
    assert f5_out["consecutive_loss_quarters"].to_list() == [
        None,
        pytest.approx(0.0),
        pytest.approx(1.0),
        pytest.approx(1.0),
        pytest.approx(2.0),
    ]

    # rev2 with earlier effective_available_at than rev1:
    f5_ooo_r1 = _set_avail(
        facts({(2021, 1): {"IS_NET_INCOME": 5e9}}, issuer_id="F5_OOO"),
        {(2021, 1): date(2022, 4, 15)},
    )
    f5_ooo_r2 = f5_ooo_r1.with_columns(
        pl.lit(-10e9, dtype=pl.Float64).alias("value"),
        pl.lit(2, dtype=pl.Int64).alias("revision_no"),
        pl.lit("F5_OOO-R2").alias("filing_id"),
        pl.lit(["F5_OOO-R2"]).alias("source_filing_ids"),
        pl.lit(date(2021, 4, 20)).alias("published_at"),
        pl.lit(date(2021, 4, 20)).alias("effective_available_at"),
    )
    f5_ooo_out = _compute_consecutive_loss_quarters(
        pl.concat([f5_ooo_r1, f5_ooo_r2]),
        _probe(
            "F5_OOO",
            [
                (2021, 1, date(2021, 7, 25)),
                (2021, 1, date(2022, 4, 15)),
            ],
        ),
    )
    assert f5_ooo_out["consecutive_loss_quarters"].to_list() == [
        pytest.approx(1.0),
        pytest.approx(0.0),
    ]

    # Single ANNUAL arriving BEFORE direct Q4 (tests branch 3 without _slot_count > 1):
    f5_ann_first = _set_avail(
        facts(
            {
                (2021, 1): {"IS_NET_INCOME": -5e9},
                (2021, 2): {"IS_NET_INCOME": -5e9},
                (2021, 3): {"IS_NET_INCOME": -5e9},
                (2021, None): {"IS_NET_INCOME": -20e9},
                (2021, 4): {"IS_NET_INCOME": 5e9},
                (2022, 1): {"IS_NET_INCOME": -4e9},
            },
            issuer_id="F5_ANN_Q4",
        ),
        {
            (2021, 1): date(2021, 4, 20),
            (2021, 2): date(2021, 7, 20),
            (2021, 3): date(2021, 10, 20),
            (2021, None): date(2022, 3, 25),
            (2021, 4): date(2022, 6, 1),
            (2022, 1): date(2022, 4, 25),
        },
    )
    f5_ann_q4_out = _compute_consecutive_loss_quarters(
        f5_ann_first,
        _probe(
            "F5_ANN_Q4",
            [
                (2022, 1, date(2022, 4, 25)),
                (2022, 1, date(2022, 7, 1)),
            ],
        ),
    )
    assert f5_ann_q4_out["consecutive_loss_quarters"].to_list() == [
        pytest.approx(5.0),
        pytest.approx(1.0),
    ]


def test_piotroski_prior_signal_nulls_if_prior_period_available_after_current() -> None:
    """T4.2: Piotroski guards t-4 and t-8 prior-period availability against future restatements."""

    def _quarter_vals(
        *,
        assets: float,
        curr_liab: float,
        lt_debt: float,
        rev_ttm: float,
        gp_ttm: float,
        ni_ttm: float,
        cfo_ttm: float,
        noncash: float | None = 0.0,
    ) -> dict[str, float | None]:
        return {
            "BS_TOTAL_ASSETS": assets,
            "BS_TOTAL_EQUITY": 60.0,
            "BS_TOTAL_LIABILITIES": 40.0,
            "BS_CURRENT_ASSETS": 40.0,
            "BS_CURRENT_LIABILITIES": curr_liab,
            "BS_RETAINED_EARNINGS": 20.0,
            "BS_LONG_TERM_BORROWINGS": lt_debt,
            "BS_TRADE_RECEIVABLES_ST": 10.0,
            "BS_TANGIBLE_FIXED_ASSETS": 30.0,
            "BS_ORDINARY_SHARES_CAPITAL": 100_000.0,
            "IS_PROFIT_BEFORE_TAX": ni_ttm / 4.0,
            "IS_INTEREST_EXPENSE": 0.0,
            "IS_NET_REVENUE": rev_ttm / 4.0,
            "IS_GROSS_PROFIT": gp_ttm / 4.0,
            "IS_NET_INCOME": ni_ttm / 4.0,
            "IS_SELLING_EXPENSES": 0.5,
            "IS_ADMINISTRATIVE_EXPENSES": 0.5,
            "IS_CONTINUING_OPERATIONS_NET_INCOME": ni_ttm / 4.0,
            "CF_OPERATING_CASH_FLOW": cfo_ttm / 4.0,
            "CF_DEPRECIATION_AMORTIZATION": 0.75,
            "CF_EQUITY_ISSUANCE_PROCEEDS": 0.0,
            "IS_DILUTIVE_NONCASH_EQUITY_ISSUANCE": noncash,
        }

    def _build_ratios(*, noncash: float | None = 0.0) -> pl.DataFrame:
        tier_2020_2021 = _quarter_vals(
            assets=100.0,
            curr_liab=20.0,
            lt_debt=20.0,
            rev_ttm=50.0,
            gp_ttm=15.0,
            ni_ttm=5.0,
            cfo_ttm=8.0,
            noncash=noncash,
        )
        tier_2022 = _quarter_vals(
            assets=100.0,
            curr_liab=15.0,
            lt_debt=18.0,
            rev_ttm=80.0,
            gp_ttm=28.0,
            ni_ttm=8.0,
            cfo_ttm=12.0,
            noncash=noncash,
        )
        tier_2023 = _quarter_vals(
            assets=100.0,
            curr_liab=10.0,
            lt_debt=15.0,
            rev_ttm=100.0,
            gp_ttm=40.0,
            ni_ttm=10.0,
            cfo_ttm=15.0,
            noncash=noncash,
        )
        period_map: dict[tuple[int, int | None], dict[str, float | None]] = {
            (2020, 1): tier_2020_2021,
            (2020, 2): tier_2020_2021,
            (2020, 3): tier_2020_2021,
            (2020, 4): tier_2020_2021,
            (2021, 1): tier_2020_2021,
            (2021, 2): tier_2022,
            (2021, 3): tier_2022,
            (2021, 4): tier_2022,
            (2022, 1): tier_2022,
            (2022, 2): tier_2023,
            (2022, 3): tier_2023,
            (2022, 4): tier_2023,
            (2023, 1): tier_2023,
        }
        src = facts(period_map, issuer_id="PIO_PIT")
        periods = prepare_periods(
            src, issuer("PIO_PIT"), as_of=date(2024, 1, 1), include_ml_inputs=True
        )
        return calculate_ratios(periods)

    def _override_q1_avail(
        frame: pl.DataFrame, overrides: dict[int, date | None]
    ) -> pl.DataFrame:
        expr = pl.col("_period_available_at")
        for yr, dt in overrides.items():
            cond = (pl.col("fiscal_year") == yr) & (pl.col("fiscal_quarter") == 1)
            expr = pl.when(cond).then(pl.lit(dt, dtype=pl.Date)).otherwise(expr)
        return frame.with_columns(expr.alias("_period_available_at"))

    def _q1_row(scored: pl.DataFrame, year: int) -> dict[str, object]:
        return scored.filter(
            (pl.col("fiscal_year") == year) & (pl.col("fiscal_quarter") == 1)
        ).row(0, named=True)

    ratios_clean = _override_q1_avail(
        _build_ratios(noncash=0.0),
        {
            2020: date(2020, 4, 20),
            2021: date(2021, 4, 20),
            2022: date(2022, 4, 20),
            2023: date(2023, 4, 20),
        },
    )
    clean_scored = add_classical_scores(ratios_clean)
    for stray in (
        "_piotroski_avail",
        "_piotroski_own_avail",
        "_piotroski_t4_avail",
        "_piotroski_t4_avail_prior",
        "_piotroski_avail_prior",
        "_lt_leverage_avail",
        "_lt_leverage_avail_prior",
    ):
        assert stray not in clean_scored.columns
    assert _q1_row(clean_scored, 2022)["piotroski_valid_components_count"] == 9
    assert _q1_row(clean_scored, 2022)["piotroski_f_score"] == 9
    assert _q1_row(clean_scored, 2023)["piotroski_valid_components_count"] == 9
    assert _q1_row(clean_scored, 2023)["piotroski_f_score"] == 9

    # Sub-case A (t-4 late restatement, Ruling R13 / F3): 2021Q1 avail = 2022-08-01 > 2022Q1 avail = 2022-04-20.
    # _f_signal_1 (roa > 0 uses average(ASSETS) -> t-4) plus all 5 prior-year delta signals
    # (_f_signal_3, 5, 6, 8, 9) are nulled -> count drops from 9 to 3 (< 6 -> f_score None).
    ratios_t4_late = _override_q1_avail(
        ratios_clean, {2021: date(2022, 8, 1), 2022: date(2022, 4, 20)}
    )
    t4_late_2022 = _q1_row(add_classical_scores(ratios_t4_late), 2022)
    assert t4_late_2022["piotroski_valid_components_count"] == 3
    assert t4_late_2022["piotroski_f_score"] is None

    # Signal 7 (unchanged_charter_shares) guard when noncash note is absent:
    # count drops to 2 (only CFO > 0 and CFO > NI remain valid).
    ratios_charter_clean = _override_q1_avail(
        _build_ratios(noncash=None),
        {
            2020: date(2020, 4, 20),
            2021: date(2021, 4, 20),
            2022: date(2022, 4, 20),
            2023: date(2023, 4, 20),
        },
    )
    assert (
        _q1_row(add_classical_scores(ratios_charter_clean), 2022)[
            "piotroski_valid_components_count"
        ]
        == 9
    )
    ratios_charter_t4_late = _override_q1_avail(
        ratios_charter_clean, {2021: date(2022, 8, 1), 2022: date(2022, 4, 20)}
    )
    charter_t4_row = _q1_row(add_classical_scores(ratios_charter_t4_late), 2022)
    assert charter_t4_row["piotroski_valid_components_count"] == 2
    assert charter_t4_row["piotroski_f_score"] is None

    # Sub-case B (t-8 late restatement, Ruling R13 / F3):
    # t = 2023Q1 (2023-04-20), t-4 = 2022Q1 (2022-04-20 <= 2023-04-20),
    # t-8 = 2021Q1 (2023-09-01 > 2023-04-20).
    # All 3 signals using average(ASSETS) at t-4 (_f_signal_3 roa_prior, _f_signal_5 _lt_leverage_prior,
    # _f_signal_9 asset_turnover_prior) are nulled -> count drops from 9 to 6, while t-4-only signals
    # (_f_signal_1, _f_signal_6 current_ratio, _f_signal_7, _f_signal_8 gross_margin) remain valid.
    ratios_t8_late = _override_q1_avail(
        ratios_clean,
        {
            2021: date(2023, 9, 1),
            2022: date(2022, 4, 20),
            2023: date(2023, 4, 20),
        },
    )
    t8_late_2023 = _q1_row(add_classical_scores(ratios_t8_late), 2023)
    assert t8_late_2023["piotroski_valid_components_count"] == 6
    assert t8_late_2023["piotroski_f_score"] == 9

    # Adversarial F3 probe: weaker 2023Q1 vs 2022Q1 (ni_ttm 8 vs 10, rev_ttm 80 vs 100);
    # mutating ONLY BS_TOTAL_ASSETS(2021Q1) (t-8, avail 2023-09-01 > 2023-04-20) from 100 to 400
    # flips roa_prior & asset_turnover_prior on clean data (f_score 7 -> 9), but MUST NOT affect
    # 2023Q1 when t-8 is late (both assets=100 and assets=400 yield count == 6 and identical f_score == 9).
    def _weaker_2023_ratios(assets_2021: float) -> pl.DataFrame:
        t20_21 = _quarter_vals(
            assets=assets_2021,
            curr_liab=20.0,
            lt_debt=20.0,
            rev_ttm=50.0,
            gp_ttm=15.0,
            ni_ttm=5.0,
            cfo_ttm=8.0,
        )
        t22 = _quarter_vals(
            assets=100.0,
            curr_liab=15.0,
            lt_debt=18.0,
            rev_ttm=100.0,
            gp_ttm=28.0,
            ni_ttm=10.0,
            cfo_ttm=12.0,
        )
        t23 = _quarter_vals(
            assets=100.0,
            curr_liab=10.0,
            lt_debt=5.0,
            rev_ttm=80.0,
            gp_ttm=40.0,
            ni_ttm=8.0,
            cfo_ttm=15.0,
        )
        src = facts(
            {
                (2020, 1): t20_21,
                (2020, 2): t20_21,
                (2020, 3): t20_21,
                (2020, 4): t20_21,
                (2021, 1): t20_21,
                (2021, 2): t22,
                (2021, 3): t22,
                (2021, 4): t22,
                (2022, 1): t22,
                (2022, 2): t23,
                (2022, 3): t23,
                (2022, 4): t23,
                (2023, 1): t23,
            },
            issuer_id="PIO_F3",
        )
        return calculate_ratios(
            prepare_periods(
                src, issuer("PIO_F3"), as_of=date(2024, 1, 1), include_ml_inputs=True
            )
        )

    w100_clean = _override_q1_avail(
        _weaker_2023_ratios(100.0),
        {
            2020: date(2020, 4, 20),
            2021: date(2021, 4, 20),
            2022: date(2022, 4, 20),
            2023: date(2023, 4, 20),
        },
    )
    w400_clean = _override_q1_avail(
        _weaker_2023_ratios(400.0),
        {
            2020: date(2020, 4, 20),
            2021: date(2021, 4, 20),
            2022: date(2022, 4, 20),
            2023: date(2023, 4, 20),
        },
    )
    assert _q1_row(add_classical_scores(w100_clean), 2023)["piotroski_f_score"] == 7
    assert _q1_row(add_classical_scores(w400_clean), 2023)["piotroski_f_score"] == 9
    w100_late = _q1_row(
        add_classical_scores(_override_q1_avail(w100_clean, {2021: date(2023, 9, 1)})),
        2023,
    )
    w400_late = _q1_row(
        add_classical_scores(_override_q1_avail(w400_clean, {2021: date(2023, 9, 1)})),
        2023,
    )
    assert w100_late["piotroski_valid_components_count"] == 6
    assert w400_late["piotroski_valid_components_count"] == 6
    assert w100_late["piotroski_f_score"] == w400_late["piotroski_f_score"] == 9

    # t-8 late vs t-4 (2023-01-01 > 2022-04-20) but already available by t (2023-01-01 <= 2023-04-20):
    # 2022Q1 nulls prior signals (3 valid), while 2023Q1 keeps all 9 signals valid!
    ratios_t8_resolved_by_t = _override_q1_avail(
        ratios_clean,
        {
            2021: date(2023, 1, 1),
            2022: date(2022, 4, 20),
            2023: date(2023, 4, 20),
        },
    )
    resolved_scored = add_classical_scores(ratios_t8_resolved_by_t)
    assert _q1_row(resolved_scored, 2022)["piotroski_valid_components_count"] == 3
    assert _q1_row(resolved_scored, 2023)["piotroski_valid_components_count"] == 9
    assert _q1_row(resolved_scored, 2023)["piotroski_f_score"] == 9

    # Sub-case C (boundary avail_prior == avail_current): inclusive <= remains valid.
    ratios_equal_avail = _override_q1_avail(
        ratios_clean,
        {
            2021: date(2023, 4, 20),
            2022: date(2023, 4, 20),
            2023: date(2023, 4, 20),
        },
    )
    eq_row = _q1_row(add_classical_scores(ratios_equal_avail), 2023)
    assert eq_row["piotroski_valid_components_count"] == 9
    assert eq_row["piotroski_f_score"] == 9

    # Sub-case D: Null _period_available_at fails closed (on t-8, t-4, t, or all-null column);
    # missing _period_available_at column preserves backward compatibility without crashing.
    t8_null_2023 = _q1_row(
        add_classical_scores(_override_q1_avail(ratios_clean, {2021: None})), 2023
    )
    assert t8_null_2023["piotroski_valid_components_count"] == 6
    t4_null_2023 = _q1_row(
        add_classical_scores(_override_q1_avail(ratios_clean, {2022: None})), 2023
    )
    assert t4_null_2023["piotroski_valid_components_count"] == 3
    assert t4_null_2023["piotroski_f_score"] is None
    t_null_2023 = _q1_row(
        add_classical_scores(_override_q1_avail(ratios_clean, {2023: None})), 2023
    )
    assert t_null_2023["piotroski_valid_components_count"] == 3
    assert t_null_2023["piotroski_f_score"] is None
    all_null_pit_2023 = _q1_row(
        add_classical_scores(
            ratios_clean.with_columns(pl.lit(None).alias("_period_available_at"))
        ),
        2023,
    )
    assert all_null_pit_2023["piotroski_valid_components_count"] == 3
    assert all_null_pit_2023["piotroski_f_score"] is None

    no_pit_scored = add_classical_scores(ratios_clean.drop("_period_available_at"))
    assert _q1_row(no_pit_scored, 2023)["piotroski_valid_components_count"] == 9
    assert _q1_row(no_pit_scored, 2023)["piotroski_f_score"] == 9

    # Sub-case E (F4): End-to-end prepare_periods -> calculate_ratios -> add_classical_scores:
    # (1) Late t-12 (ONLY 2020Q1 = 2023-09-01) MUST NOT falsely poison 2023Q1 (9/9 valid!),
    #     while 2022Q1 (for which 2020Q1 IS t-8) drops only the 3 average(ASSETS) signals (6/9).
    # (2) Late t-8 (ONLY 2021Q1 = 2023-09-01) drops ONLY the 3 average(ASSETS) signals on 2023Q1
    #     (count == 6, preserving current_ratio & gross_margin, with zero _period_available_at_prior collision).
    tier_base = _quarter_vals(
        assets=100.0,
        curr_liab=20.0,
        lt_debt=20.0,
        rev_ttm=50.0,
        gp_ttm=15.0,
        ni_ttm=5.0,
        cfo_ttm=8.0,
    )
    tier_mid = _quarter_vals(
        assets=100.0,
        curr_liab=15.0,
        lt_debt=18.0,
        rev_ttm=80.0,
        gp_ttm=28.0,
        ni_ttm=8.0,
        cfo_ttm=12.0,
    )
    tier_hi = _quarter_vals(
        assets=100.0,
        curr_liab=10.0,
        lt_debt=15.0,
        rev_ttm=100.0,
        gp_ttm=40.0,
        ni_ttm=10.0,
        cfo_ttm=15.0,
    )
    e2e_base = facts(
        {
            (2020, 1): tier_base,
            (2020, 2): tier_base,
            (2020, 3): tier_base,
            (2020, 4): tier_base,
            (2021, 1): tier_base,
            (2021, 2): tier_mid,
            (2021, 3): tier_mid,
            (2021, 4): tier_mid,
            (2022, 1): tier_mid,
            (2022, 2): tier_hi,
            (2022, 3): tier_hi,
            (2022, 4): tier_hi,
            (2023, 1): tier_hi,
        },
        issuer_id="PIO_E2E",
    )

    e2e_t12_facts = e2e_base.with_columns(
        pl.when((pl.col("fiscal_year") == 2020) & (pl.col("fiscal_quarter") == 1))
        .then(pl.lit(date(2023, 9, 1)))
        .otherwise(pl.col("effective_available_at"))
        .alias("effective_available_at")
    )
    e2e_t12_scored = add_classical_scores(
        calculate_ratios(
            prepare_periods(
                e2e_t12_facts,
                issuer("PIO_E2E"),
                as_of=date(2023, 12, 31),
                include_ml_inputs=True,
            )
        )
    )
    assert _q1_row(e2e_t12_scored, 2023)["_period_available_at"] == date(2023, 5, 15)
    assert _q1_row(e2e_t12_scored, 2023)["piotroski_valid_components_count"] == 9
    assert _q1_row(e2e_t12_scored, 2023)["piotroski_f_score"] == 9
    assert _q1_row(e2e_t12_scored, 2022)["piotroski_valid_components_count"] == 6

    e2e_t8_facts = e2e_base.with_columns(
        pl.when((pl.col("fiscal_year") == 2021) & (pl.col("fiscal_quarter") == 1))
        .then(pl.lit(date(2023, 9, 1)))
        .otherwise(pl.col("effective_available_at"))
        .alias("effective_available_at")
    )
    e2e_t8_periods = prepare_periods(
        e2e_t8_facts,
        issuer("PIO_E2E"),
        as_of=date(2023, 12, 31),
        include_ml_inputs=True,
    )
    assert "_period_available_at_prior" in e2e_t8_periods.columns
    e2e_t8_scored = add_classical_scores(calculate_ratios(e2e_t8_periods))
    e2e_2023 = _q1_row(e2e_t8_scored, 2023)
    assert e2e_2023["_period_available_at"] == date(2023, 5, 15)
    assert e2e_2023["piotroski_valid_components_count"] == 6
    assert e2e_2023["piotroski_f_score"] == 9
    assert set(e2e_t8_scored.columns) == set(clean_scored.columns)


def test_preprocessor_peer_group_col_custom_blank_fallback_and_fail_closed() -> None:
    """T5.4: CrossSectionalPreprocessor supports custom peer_group_col while preserving INDUSTRY default."""
    from typing import Any

    from finintel.ml.unsupervised import INDUSTRY, CrossSectionalPreprocessor

    default_prep = CrossSectionalPreprocessor(("roa",))
    assert default_prep.peer_group_col == INDUSTRY

    # Invalid peer_group_col must fail closed.
    for bad_col in ("", "   ", "roa"):
        with pytest.raises(ContractViolationError):
            CrossSectionalPreprocessor(("roa",), peer_group_col=bad_col)
    bad_non_str: Any = 123
    with pytest.raises(ContractViolationError):
        CrossSectionalPreprocessor(("roa",), peer_group_col=bad_non_str)

    # PIT-realistic train frame: icb_code_level2 is all None, custom cluster column is populated.
    train = pl.DataFrame(
        {
            "accounting_regime": ["CORPORATE"] * 12,
            "icb_code_level2": pl.Series([None] * 12, dtype=pl.String),
            "pit_peer_cluster_id": [
                "cluster_0",
                "  cluster_0  ",
                "cluster_0",
                "cluster_1",
                "cluster_1",
                "cluster_1",
                "cluster_2",
                "cluster_2",
                "cluster_2",
                "",
                "   ",
                None,
            ],
            "roa": [
                0.02,
                0.04,
                0.06,  # cluster_0 median = 0.04
                0.20,
                0.22,
                0.24,  # cluster_1 median = 0.22
                0.50,
                0.52,
                0.54,  # cluster_2 median = 0.52
                0.90,  # blank group: excluded from _industry
                0.92,  # whitespace-only group: excluded from _industry
                0.94,  # null group: excluded from _industry
            ],
        }
    )

    # Default INDUSTRY path still has 0 rows in _industry when icb_code_level2 is all null.
    icb_prep = CrossSectionalPreprocessor(("roa",)).fit(train)
    assert icb_prep._industry is not None
    assert icb_prep._industry.height == 0

    # Custom peer_group_col builds 3 non-empty cluster medians (blank/whitespace/null excluded).
    cluster_prep = CrossSectionalPreprocessor(
        ("roa",), peer_group_col="pit_peer_cluster_id"
    ).fit(train)
    assert cluster_prep.peer_group_col == "pit_peer_cluster_id"
    assert cluster_prep._industry is not None
    assert cluster_prep._industry.height == 3
    assert sorted(cluster_prep._industry["pit_peer_cluster_id"].to_list()) == [
        "cluster_0",
        "cluster_1",
        "cluster_2",
    ]
    global_median = cluster_prep._medians["roa"]
    assert global_median is not None

    test_probe = pl.DataFrame(
        {
            "accounting_regime": ["CORPORATE"] * 7,
            "pit_peer_cluster_id": [
                "cluster_0",
                "  cluster_0  ",
                "cluster_1",
                "cluster_2",
                "",
                "   ",
                "unseen_cluster",
            ],
            "roa": pl.Series([None] * 7, dtype=pl.Float64),
        }
    )
    imputed = cluster_prep.impute(test_probe)
    vals = imputed["roa"].to_list()
    assert vals[0] == pytest.approx(0.04, abs=1e-6)
    assert vals[1] == pytest.approx(0.04, abs=1e-6)
    assert vals[2] == pytest.approx(0.22, abs=1e-6)
    assert vals[3] == pytest.approx(0.52, abs=1e-6)
    # Blank, whitespace, and unseen clusters must fall back to global median.
    assert vals[4] == pytest.approx(global_median, abs=1e-6)
    assert vals[5] == pytest.approx(global_median, abs=1e-6)
    assert vals[6] == pytest.approx(global_median, abs=1e-6)
    assert vals[0] != pytest.approx(global_median, abs=1e-2)
    assert imputed["roa_missing"].to_list() == [1.0] * 7

    # Missing peer_group_col column on test frame degrades gracefully to global median.
    no_peer_test = pl.DataFrame(
        {
            "accounting_regime": ["CORPORATE"],
            "roa": pl.Series([None], dtype=pl.Float64),
        }
    )
    assert cluster_prep.impute(no_peer_test)["roa"][0] == pytest.approx(
        global_median, abs=1e-6
    )

    # Non-string peer column (e.g. integer IDs) normalizes cleanly to pl.String.
    int_train = pl.DataFrame(
        {
            "accounting_regime": ["CORPORATE"] * 6,
            "peer_int": [0, 0, 1, 1, 2, 2],
            "roa": [0.05, 0.07, 0.25, 0.27, 0.45, 0.47],
        }
    )
    int_prep = CrossSectionalPreprocessor(("roa",), peer_group_col="peer_int").fit(
        int_train
    )
    assert int_prep._industry is not None
    assert int_prep._industry.height == 3
    int_test = pl.DataFrame(
        {
            "accounting_regime": ["CORPORATE"],
            "peer_int": [1],
            "roa": pl.Series([None], dtype=pl.Float64),
        }
    )
    assert int_prep.impute(int_test)["roa"][0] == pytest.approx(0.26, abs=1e-6)

    # Reserved preprocessing columns must be rejected fail-closed.
    for reserved in (
        "accounting_regime",
        "interest_coverage_flag",
        "ebit_ttm",
        "roa_industry_median",
        "roa_missing",
    ):
        with pytest.raises(ContractViolationError):
            CrossSectionalPreprocessor(("roa",), peer_group_col=reserved)

    # Float peer_group_col non-finite values (NaN / ±inf) must map to None, not literal "NaN"/"inf" groups.
    float_train = pl.DataFrame(
        {
            "accounting_regime": ["CORPORATE"] * 9,
            "peer_float": [
                1.0,
                1.0,
                1.0,
                2.0,
                2.0,
                2.0,
                float("nan"),
                float("inf"),
                float("-inf"),
            ],
            "roa": [0.02, 0.04, 0.06, 0.30, 0.32, 0.34, 0.90, 0.92, 0.94],
        }
    )
    float_prep = CrossSectionalPreprocessor(
        ("roa",), peer_group_col="peer_float"
    ).fit(float_train)
    assert float_prep._industry is not None
    assert float_prep._industry["peer_float"].to_list() == ["1.0", "2.0"]
    float_global_med = float_prep._medians["roa"]
    assert float_global_med is not None
    float_probe = pl.DataFrame(
        {
            "accounting_regime": ["CORPORATE"] * 4,
            "peer_float": [1.0, float("nan"), float("inf"), float("-inf")],
            "roa": pl.Series([None] * 4, dtype=pl.Float64),
        }
    )
    float_imputed = float_prep.impute(float_probe)["roa"].to_list()
    assert float_imputed[0] == pytest.approx(0.04, abs=1e-6)
    assert float_imputed[1] == pytest.approx(float_global_med, abs=1e-6)
    assert float_imputed[2] == pytest.approx(float_global_med, abs=1e-6)
    assert float_imputed[3] == pytest.approx(float_global_med, abs=1e-6)

    # Nested dtypes (List, Struct, Array) for peer_group_col must fail closed with ContractViolationError.
    for nested_series in (
        pl.Series("nested_peer", [["a"], ["b"], ["a"]], dtype=pl.List(pl.String)),
        pl.Series("nested_peer", [{"k": "a"}, {"k": "b"}, {"k": "a"}]),
        pl.Series("nested_peer", [[1, 2], [3, 4], [1, 2]], dtype=pl.Array(pl.Int64, 2)),
    ):
        nested_df = pl.DataFrame(
            {
                "accounting_regime": ["CORPORATE"] * 3,
                "roa": [0.1, 0.2, 0.3],
            }
        ).with_columns(nested_series)
        with pytest.raises(ContractViolationError):
            CrossSectionalPreprocessor(("roa",), peer_group_col="nested_peer").fit(
                nested_df
            )


