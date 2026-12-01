"""Private metadata and model-frequency contracts over actual archived amounts."""

from datetime import date
from pathlib import Path
from types import SimpleNamespace

import polars as pl

from finintel.analytics.ratios import calculate_ratios
from finintel.private_credit._qg1 import ParsedFactRow, facts_to_canonical_polars
from finintel.private_credit.scorer import _score_accounting_only_ml
from finintel.ml.classical_scores import add_classical_scores
from tests.real_financial import real_periods


def test_private_default_metadata_does_not_invent_audit_evidence() -> None:
    original = (
        real_periods(("FPT",))
        .filter((pl.col("period_type") == "ANNUAL") & (pl.col("fiscal_year") == 2025))
        .row(0, named=True)
    )
    facts, _ = facts_to_canonical_polars(
        [
            ParsedFactRow(
                "BALANCE_SHEET",
                "270",
                "BS_TOTAL_ASSETS",
                "Assets",
                original["period_end_date"],
                2025,
                original["BS_TOTAL_ASSETS"],
            )
        ],
        issuer_id="PRIVATE_FPT",
        ticker="PRIVATE",
        company_name="FPT archive",
        icb_code_level2=None,
        statement_scope="CONSOLIDATED",
        taxonomy_version="VAS_TT200_2014",
    )
    assert facts["audit_status"][0] == "UNAUDITED_PRIVATE"
    assert facts["audit_opinion"][0] == "UNKNOWN"
    assert facts["effective_available_at"][0] > original["period_end_date"]


def test_altman_heuristic_has_no_calibrated_pd_or_probability_tier() -> None:
    latest = add_classical_scores(
        calculate_ratios(real_periods(("FPT",), include_ml_inputs=True))
    ).filter((pl.col("period_type") == "ANNUAL") & (pl.col("fiscal_year") == 2025))
    result = _score_accounting_only_ml(
        latest, altman_z=latest["altman_z_double_prime"][0]
    )
    assert result.model_version == "altman-zpp-heuristic-uncalibrated"
    assert result.calibrated_distress_prob is None
    assert result.risk_tier is None
    assert result.is_calibrated is False
    assert result.heuristic_distress_score is not None


def test_non_calendar_annual_start_is_derived_from_declared_period_end() -> None:
    actual_amount = real_periods(("FPT",))["BS_TOTAL_ASSETS"][0]
    facts, _ = facts_to_canonical_polars(
        [
            ParsedFactRow(
                "BALANCE_SHEET",
                "270",
                "BS_TOTAL_ASSETS",
                "Assets",
                date(2025, 9, 30),
                2025,
                actual_amount,
            )
        ],
        issuer_id="PRIVATE",
        ticker="PRIVATE",
        company_name="Declared September year end",
        icb_code_level2=None,
        statement_scope="SEPARATE",
        taxonomy_version="VAS_TT200_2014",
    )
    assert facts["fiscal_year_start_date"][0] == date(2024, 10, 1)


def test_artifact_miss_is_retried_at_the_shared_dagster_directory(
    tmp_path: Path,
) -> None:
    import shutil
    from finintel.private_credit.router import _resolve_ml_training_result
    from tests.real_financial import SOURCE
    from finintel.transform.incremental import (
        ML_ARTIFACT_FILENAME,
        ML_MANIFEST_FILENAME,
    )

    state = SimpleNamespace(
        query_service=SimpleNamespace(repository=SimpleNamespace(_source=tmp_path))
    )
    assert _resolve_ml_training_result(state) is None
    models = tmp_path / "metadata/ml_models"
    models.mkdir(parents=True)
    for name in (ML_ARTIFACT_FILENAME, ML_MANIFEST_FILENAME):
        shutil.copy2(SOURCE / "metadata/ml_models" / name, models / name)
    # The real checksum-verifying loader also verifies versioned components.
    shutil.copytree(SOURCE / "metadata/ml_models/runs", models / "runs")
    assert _resolve_ml_training_result(state) is not None


def test_declared_quarter_and_audit_metadata_are_preserved() -> None:
    original = (
        real_periods(("FPT",))
        .filter(
            (pl.col("period_type") == "QUARTER")
            & (pl.col("period_end_date") == date(2025, 3, 31))
        )
        .row(0, named=True)
    )
    facts, _ = facts_to_canonical_polars(
        [
            ParsedFactRow(
                "BALANCE_SHEET",
                "270",
                "BS_TOTAL_ASSETS",
                "Assets",
                original["period_end_date"],
                2025,
                original["BS_TOTAL_ASSETS"],
            )
        ],
        issuer_id="PRIVATE",
        ticker="PRIVATE",
        company_name="Declared original Q1",
        icb_code_level2=None,
        statement_scope="CONSOLIDATED",
        taxonomy_version="VAS_TT200_2014",
        audit_status="REVIEWED",
        audit_opinion="EXCEPT_FOR",
        period_type="QUARTER",
        fiscal_year_start_month=1,
    )
    assert facts["period_type"][0] == "QUARTER"
    assert facts["fiscal_quarter"][0] == 1
    assert facts["audit_status"][0] == "REVIEWED"
    assert facts["audit_opinion"][0] == "EXCEPT_FOR"
    assert facts["ttm_value"][0] is None
