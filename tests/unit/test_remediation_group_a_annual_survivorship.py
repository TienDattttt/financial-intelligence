"""Unit tests for Group A remediation Task 7: A9 and A15."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import dagster as dg
import polars as pl
import pytest

from finintel.ml.supervised.annual_scoring import build_annual_only_ml_artifacts
from finintel.ml.survivorship_bounds import (
    ensure_local_survivorship_audit_report,
    load_survivorship_sensitivity_for_card,
    resolve_audit_path,
)
from finintel.orchestration.annual_ml import (
    annual_ml_retrain_schedule,
    annual_only_ml_scores_asset,
)
from finintel.orchestration.definitions import defs
from finintel.storage.schemas import ISSUERS_SCHEMA, ML_SCORES_SCHEMA
from tests.unit.test_annual_685_model import _build_walk_forward_panel


def test_annual_only_ml_track_scores_upcom_annual_issuers_without_touching_quarter_contract() -> (
    None
):
    facts, issuers, reg_events = _build_walk_forward_panel(include_annual_only=True)
    artifacts = build_annual_only_ml_artifacts(
        facts,
        issuers,
        reg_events,
        as_of=date(2025, 12, 31),
        test_year=2023,
        walk_forward_n_bootstrap=20,
    )
    assert len(artifacts.annual_only_issuer_ids) > 0
    assert artifacts.scores_table.schema == ML_SCORES_SCHEMA
    assert set(artifacts.scores_table["period_type"].unique().to_list()) <= {"ANNUAL"}
    assert set(artifacts.scores_table["issuer_id"].unique().to_list()) <= set(
        artifacts.annual_only_issuer_ids
    )
    assert artifacts.scores_table["calibrated_distress_prob"].drop_nulls().len() > 0
    assert artifacts.walk_forward_report["model_track"] == "ANNUAL-685"

    asset_keys = {
        k.to_user_string() for k in defs.resolve_asset_graph().get_all_asset_keys()
    }
    assert annual_only_ml_scores_asset.key.to_user_string() in asset_keys
    assert annual_ml_retrain_schedule.default_status == dg.DefaultScheduleStatus.RUNNING


def test_ensure_local_survivorship_audit_report_generates_valid_manski_json(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data_root = tmp_path / "fresh_data"
    issuers = pl.DataFrame(
        {
            "issuer_id": ["FPT", "DEL1", "BANK1"],
            "ticker": ["FPT", "DEL1", "BANK1"],
            "exchange": ["HOSE", "DELISTED", "DELISTED"],
            "company_name_vn": ["FPT", "Delisted Corp", "Bank"],
            "accounting_regime": ["CORPORATE", "CORPORATE", "BANK"],
            "icb_code_level2": ["9500", "2000", "8300"],
            "icb_name_level2": ["Tech", "Ind", "Bank"],
            "icb_code_level3": ["9530", "2350", "8350"],
            "icb_name_level3": ["Soft", "Const", "Bank"],
            "industry_snapshot_date": [date(2025, 1, 1)] * 3,
            "delisted_date": [None, date(2023, 6, 15), date(2022, 5, 10)],
        },
        schema=ISSUERS_SCHEMA,
    )
    reg_events = pl.DataFrame(
        {
            "issuer_id": ["DEL1"],
            "ticker": ["DEL1"],
            "event_date": [date(2023, 6, 15)],
            "event_type": ["FORCED_DELISTING"],
            "event_stage": ["TERMINAL"],
        }
    )
    out_path = ensure_local_survivorship_audit_report(
        data_root=data_root,
        issuers=issuers,
        regulatory_events=reg_events,
        start_year=2018,
        end_year=2025,
    )
    assert (
        out_path
        == (data_root / "metadata" / "survivorship_audit_report.json").resolve()
    )
    assert out_path.is_file()
    bounds = load_survivorship_sensitivity_for_card(
        out_path,
        evaluated_years=[2022, 2023, 2024],
        observed_rows=500,
        observed_positives=25,
        regulatory_events=reg_events,
    )
    assert bounds is not None
    assert bounds["full_window_total_forced"] >= 1

    # Custom FININTEL_ML_ARTIFACT_DIR outside data_root still resolves data_root/metadata report
    custom_models = tmp_path / "external_ml_artifacts"
    custom_models.mkdir()
    monkeypatch.setenv("FININTEL_DATA_ROOT", str(data_root))

    class _StubCfg:
        survivorship_audit_path = None
        model_artifact_dir = custom_models

    assert resolve_audit_path(_StubCfg()) == out_path.resolve()
