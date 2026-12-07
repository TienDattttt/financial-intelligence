"""Unit and integration tests for Wave 5 Serving API: GET /api/v2/meta/model-card and POST /api/v1/stress-test tickers filter."""

from __future__ import annotations

import shutil
from datetime import date
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("fastapi")


from finintel.ml.tables import build_ml_artifacts  # noqa: E402
from finintel.pipeline.state_store import StateStore  # noqa: E402
from finintel.serving.schemas import ModelCardResponse, StressScenarioRequest  # noqa: E402
from finintel.storage.ducklake_store import DuckLakeStore
from finintel.storage.repository import ParquetRepository
from tests.live_http import live_api
from uuid import uuid4
from finintel.storage.schemas import (
    BENCHMARKS_TABLE,
    ML_SCORES_TABLE,
    MODEL_CARD_META_TABLE,
    RATIOS_TABLE,
    RED_FLAGS_TABLE,
)
from finintel.storage.snapshot_publisher import SnapshotPublisher
from tests.unit.test_ml08_model_card import build_ml08_real_shape_fixture


@pytest.fixture()
def ml08_ducklake_root(tmp_path: Path) -> tuple[Path, str, str]:
    """Build a DuckLake snapshot containing real analytics + ML + model_card_meta (no data/metadata/ml_runs)."""
    from finintel.analytics.tables import build_analytics_tables

    facts, issuers, regulatory_events = build_ml08_real_shape_fixture()
    as_of = date(2026, 8, 15)
    run_id = "run_serving_ml08_001"
    snapshot_id = f"snap_serving_ml08_{uuid4().hex}"

    analytics = build_analytics_tables(facts, issuers, as_of=as_of)
    ml_artifacts = build_ml_artifacts(
        facts,
        issuers,
        as_of=as_of,
        validation_start=None,
        test_start=date(2025, 1, 1),
        approved_target=True,
        require_exact_filing=True,
        feature_set="sector_adjusted",
        target_mode="REGULATORY_DISTRESS",
        regulatory_events=regulatory_events,
        min_unique_positive_issuers=2,
        peer_benchmarks=analytics[BENCHMARKS_TABLE],
        run_id=run_id,
        walk_forward_n_bootstrap=60,
    )
    assert ml_artifacts.model_card_meta is not None

    data_root = tmp_path / "lake_data_root"
    state = StateStore(data_root=data_root)
    state.initialize()
    state.start_run(run_id, "MANUAL", {"source": "test"}, "abcdef123456")

    store = DuckLakeStore(
        data_path=data_root / "lakehouse" / "data",
        state_store=state,
    )
    tables = {
        "issuers.parquet": issuers,
        "financial_facts.parquet": facts,
        RATIOS_TABLE: analytics[RATIOS_TABLE],
        BENCHMARKS_TABLE: analytics[BENCHMARKS_TABLE],
        RED_FLAGS_TABLE: analytics[RED_FLAGS_TABLE],
        ML_SCORES_TABLE: ml_artifacts.scores_table,
        MODEL_CARD_META_TABLE: ml_artifacts.model_card_meta,
    }
    store.publish_snapshot(
        snapshot_id,
        tables,
        run_id=run_id,
        metadata={"dagster_run_id": run_id, "git_commit_sha": "abcdef123456"},
    )
    state.finish_run(run_id, "SUCCEEDED", snapshot_id)

    # Confirm no data/metadata/ml_runs or ml_models exist on disk (H-04)
    assert not (data_root / "metadata" / "ml_runs").exists()
    assert not (data_root / "metadata" / "ml_models").exists()
    return data_root, snapshot_id, run_id


def test_v2_meta_model_card_valkey_etag_lineage_and_metadata_independence(
    ml08_ducklake_root: tuple[Path, str, str],
) -> None:
    """GET /api/v2/meta/model-card serves full real DuckLake payload with Valkey L2, ETag 304, and lineage."""
    data_root, snapshot_id, run_id = ml08_ducklake_root

    with live_api(data_root) as client:
        r1 = client.get("/api/v2/meta/model-card")
        assert r1.status_code == 200
        assert r1.headers.get("X-Cache") == "MISS"
        assert r1.headers.get("X-Snapshot-ID") == snapshot_id
        assert r1.headers.get("X-Dagster-Run-ID") == run_id
        assert r1.headers.get("X-Git-Commit-SHA") == "abcdef123456"
        etag = r1.headers.get("ETag")
        assert etag is not None

        # Second call hits Valkey L2
        r2 = client.get("/api/v2/meta/model-card")
        assert r2.status_code == 200
        assert r2.headers.get("X-Cache") == "HIT"
        assert r2.json() == r1.json()

        # Conditional ETag -> 304
        r304 = client.get("/api/v2/meta/model-card", headers={"If-None-Match": etag})
        assert r304.status_code == 304

        parsed = ModelCardResponse(**r1.json())
        assert parsed.snapshot_id == snapshot_id
        assert parsed.run_id == run_id
        assert parsed.feature_count == 23
        walk_forward = r1.json()["walk_forward"]
        assert sorted(
            [*walk_forward["test_years"], *walk_forward["skipped_years"]]
        ) == [2021, 2022, 2023, 2024, 2025]
        assert list(walk_forward["skipped_year_reasons"].keys()) == [
            str(y) for y in walk_forward["skipped_years"]
        ]
        assert (
            parsed.walk_forward.skipped_year_reasons
            == walk_forward["skipped_year_reasons"]
        )
        # Legacy snapshot compatibility: omitted or explicit null skipped_year_reasons defaults to {}
        legacy_card_json = dict(r1.json())
        legacy_card_json["walk_forward"] = {
            k: v for k, v in walk_forward.items() if k != "skipped_year_reasons"
        }
        assert (
            ModelCardResponse(**legacy_card_json).walk_forward.skipped_year_reasons
            == {}
        )
        null_reasons_card_json = dict(r1.json())
        null_reasons_card_json["walk_forward"] = {
            **walk_forward,
            "skipped_year_reasons": None,
        }
        assert (
            ModelCardResponse(
                **null_reasons_card_json
            ).walk_forward.skipped_year_reasons
            == {}
        )
        assert [item["year"] for item in walk_forward["per_year"]] == (
            parsed.walk_forward.test_years
        )
        assert {m.model for m in parsed.walk_forward.summary_all_oos} == {
            "Baseline_1_AltmanZ",
            "Baseline_2_Logit",
            "XGBoost",
        }
        assert {m.model for m in parsed.walk_forward.summary_true_unseen} == {
            "Baseline_1_AltmanZ",
            "Baseline_2_Logit",
            "XGBoost",
        }
        # Actions 5 & 6: f2_score CI95 and per_event_type_recall flow through /api/v2/meta/model-card.
        for s_item in walk_forward["summary_all_oos"]:
            assert "f2_score" in s_item["pooled_ci95"]
        for yr_item, parsed_yr in zip(
            walk_forward["per_year"], parsed.walk_forward.per_year, strict=True
        ):
            assert "per_event_type_recall" in yr_item
            assert parsed_yr.per_event_type_recall == yr_item["per_event_type_recall"]
            if yr_item["per_event_type_recall"] is not None:
                assert "per_event_type" in yr_item["per_event_type_recall"]
        assert len(parsed.risk_tier_reliability.tiers) == 5
        assert parsed.taxonomy_drift_psi.reference_taxonomy == "VAS_TT200_2014"
        assert parsed.taxonomy_drift_psi.target_taxonomy == "VAS_TT99_2025"
        assert parsed.taxonomy_drift_psi.reference_rows > 0
        assert parsed.taxonomy_drift_psi.target_rows > 0
        assert len(parsed.case_studies) >= 6
        assert any(
            cs.ticker == "HBC" and cs.top_3_shap_drivers for cs in parsed.case_studies
        )
        # T3.3 (F7): ModelCardResponse preserves global_feature_importance end-to-end.
        raw_payload = r1.json()
        assert "global_feature_importance" in raw_payload
        assert parsed.global_feature_importance is not None
        assert len(parsed.global_feature_importance.features) == 23
        assert parsed.global_feature_importance.total_splits > 0
        assert parsed.global_feature_importance.total_gain > 0.0
        assert parsed.global_feature_importance.reference_rows > 0
        for item in parsed.global_feature_importance.features:
            assert 0.0 <= item.gain_share <= 1.0
            assert 0.0 <= item.split_share <= 1.0
            assert 0.0 <= item.tree_coverage <= 1.0
            assert item.mean_abs_shap >= 0.0


def test_model_card_response_preserves_global_feature_importance_and_legacy_default(
    ml08_ducklake_root: tuple[Path, str, str],
) -> None:
    """T3.3 (F7): ModelCardResponse validates and preserves global_feature_importance
    while remaining backward-compatible (default None) for legacy snapshots."""
    from finintel.serving.queries import DashboardQueryService
    from finintel.serving.schemas import (
        GlobalFeatureImportanceEntryItem,
        GlobalFeatureImportanceItem,
    )

    data_root, snapshot_id, _ = ml08_ducklake_root
    repo = ParquetRepository(data_root=data_root, backend="ducklake")
    card_payload = DashboardQueryService(repo).get_model_card()

    parsed = ModelCardResponse(snapshot_id=snapshot_id, **card_payload)
    assert isinstance(parsed.global_feature_importance, GlobalFeatureImportanceItem)
    assert len(parsed.global_feature_importance.features) == 23
    assert all(
        isinstance(entry, GlobalFeatureImportanceEntryItem)
        for entry in parsed.global_feature_importance.features
    )

    legacy_payload = {
        k: v for k, v in card_payload.items() if k != "global_feature_importance"
    }
    legacy_parsed = ModelCardResponse(snapshot_id=snapshot_id, **legacy_payload)
    assert legacy_parsed.global_feature_importance is None


def test_model_card_response_preserves_model_selection_decision_and_ml_score_flag(
    ml08_ducklake_root: tuple[Path, str, str],
) -> None:
    """T3.4 (B-09): ModelCardResponse validates & preserves model_selection_decision
    (defaulting to None for legacy snapshots), rejects corrupt CIs, and MLScoreItem
    preserves active_regulatory_distress (defaulting to None for legacy snapshots)."""
    from pydantic import ValidationError

    from finintel.serving.queries import DashboardQueryService
    from finintel.serving.schemas import MLScoreItem, ModelSelectionDecisionItem

    data_root, snapshot_id, _ = ml08_ducklake_root
    repo = ParquetRepository(data_root=data_root, backend="ducklake")
    card_payload = DashboardQueryService(repo).get_model_card()

    parsed = ModelCardResponse(snapshot_id=snapshot_id, **card_payload)
    assert isinstance(parsed.model_selection_decision, ModelSelectionDecisionItem)
    assert parsed.model_selection_decision.status in {
        "XGB_WINS",
        "LOGIT_WINS",
        "STATISTICAL_TIE",
        "INSUFFICIENT_EVIDENCE",
    }
    assert parsed.model_selection_decision.selected_model in {
        "XGBoost",
        "Baseline_2_Logit",
    }
    assert parsed.model_selection_decision.baseline_challenger == "Baseline_2_Logit"
    assert parsed.model_selection_decision.min_practical_delta == pytest.approx(0.01)
    assert parsed.model_selection_decision.rationale.strip()

    # Live HTTP route preserves model_selection_decision end-to-end
    with live_api(data_root, backend="ducklake") as client:
        resp = client.get("/api/v2/meta/model-card")
        assert resp.status_code == 200
        body = resp.json()
        assert "model_selection_decision" in body
        assert body["model_selection_decision"]["status"] == (
            parsed.model_selection_decision.status
        )

    # Backward-compatible with legacy snapshots lacking model_selection_decision
    legacy_payload = {
        k: v for k, v in card_payload.items() if k != "model_selection_decision"
    }
    legacy_parsed = ModelCardResponse(snapshot_id=snapshot_id, **legacy_payload)
    assert legacy_parsed.model_selection_decision is None

    # Corrupt inverted CI and boolean CI rejected by ModelSelectionDecisionItem (F4)
    bad_ci_cases: tuple[Any, ...] = ([0.05, 0.01], [False, True])
    for bad_ci in bad_ci_cases:
        with pytest.raises(ValidationError):
            ModelSelectionDecisionItem(
                status="XGB_WINS",
                selected_model="XGBoost",
                baseline_challenger="Baseline_2_Logit",
                min_practical_delta=0.01,
                delta_pr_auc_point=0.03,
                delta_pr_auc_ci95=bad_ci,
                p_value_two_sided=0.02,
                tie_break_metrics={},
                rationale="invalid bounds",
            )

    # MLScoreItem and ScreenerItem preserve active_regulatory_distress and default to None (F3)
    from finintel.serving.schemas import ScreenerItem

    score_active = MLScoreItem(
        issuer_id="HBC",
        statement_scope="CONSOLIDATED",
        period_type="QUARTER",
        period_end_date=date(2025, 3, 31),
        filing_id="FIL_HBC_2025Q1",
        active_regulatory_distress=True,
    )
    assert score_active.active_regulatory_distress is True
    score_legacy = MLScoreItem(
        issuer_id="FPT",
        statement_scope="CONSOLIDATED",
        period_type="QUARTER",
        period_end_date=date(2025, 3, 31),
        filing_id="FIL_FPT_2025Q1",
    )
    assert score_legacy.active_regulatory_distress is None

    scr_active = ScreenerItem(
        issuer_id="HBC",
        ticker="HBC",
        accounting_regime="CORPORATE",
        statement_scope="CONSOLIDATED",
        period_type="QUARTER",
        period_end_date=date(2025, 3, 31),
        red_flag_count=0,
        critical_red_flag_count=0,
        active_regulatory_distress=True,
    )
    assert scr_active.active_regulatory_distress is True
    scr_legacy = ScreenerItem(
        issuer_id="FPT",
        ticker="FPT",
        accounting_regime="CORPORATE",
        statement_scope="CONSOLIDATED",
        period_type="QUARTER",
        period_end_date=date(2025, 3, 31),
        red_flag_count=0,
        critical_red_flag_count=0,
    )
    assert scr_legacy.active_regulatory_distress is None

    # Live HTTP /api/v1/companies/{ticker}/profile and /api/v1/screener preserve
    # active_regulatory_distress end-to-end (F3 + F5)
    with live_api(data_root, backend="ducklake") as client:
        hbc_prof = client.get("/api/v1/companies/HBC/profile?period_view=TTM")
        assert hbc_prof.status_code == 200
        hbc_ml = hbc_prof.json()["ml_scores"]
        assert hbc_ml
        assert all("active_regulatory_distress" in row for row in hbc_ml)
        assert any(row["active_regulatory_distress"] is True for row in hbc_ml)

        fpt_prof = client.get("/api/v1/companies/FPT/profile?period_view=TTM")
        assert fpt_prof.status_code == 200
        fpt_ml = fpt_prof.json()["ml_scores"]
        assert fpt_ml
        assert all(row["active_regulatory_distress"] is False for row in fpt_ml)

        scr_resp = client.get(
            "/api/v1/screener",
            params={
                "statement_scope": "CONSOLIDATED",
                "period_type": "QUARTER",
                "limit": 100,
            },
        )
        assert scr_resp.status_code == 200
        scr_body = scr_resp.json()
        scr_items = scr_body["items"]
        assert scr_items
        assert all("active_regulatory_distress" in item for item in scr_items)
        flags_by_ticker = {
            item["ticker"]: item["active_regulatory_distress"] for item in scr_items
        }
        assert any(val is False for val in flags_by_ticker.values())
        assert any(val is True for val in flags_by_ticker.values())
        # Verify 1:1 parity against ml_scores_and_explanations for the screened period
        import polars as pl
        from finintel.storage.schemas import ML_SCORES_TABLE

        scr_period = date.fromisoformat(scr_body["period_end_date"])
        ml_period_flags = {
            row["issuer_id"]: row["active_regulatory_distress"]
            for row in repo.read_table(ML_SCORES_TABLE)
            .filter(
                (pl.col("statement_scope") == "CONSOLIDATED")
                & (pl.col("period_type") == "QUARTER")
                & (pl.col("period_end_date") == scr_period)
            )
            .iter_rows(named=True)
        }
        for item in scr_items:
            if item["issuer_id"] in ml_period_flags:
                assert (
                    item["active_regulatory_distress"]
                    == ml_period_flags[item["issuer_id"]]
                )


def test_v2_meta_model_card_returns_404_when_table_absent(tmp_path: Path) -> None:
    """Snapshots without model_card_meta.parquet return 404 cleanly without reading data/metadata/."""
    from finintel.analytics.tables import build_analytics_tables

    facts, issuers, _ = build_ml08_real_shape_fixture()
    analytics = build_analytics_tables(facts, issuers, as_of=date(2026, 8, 15))
    data_root = tmp_path / "no_card_root"
    state = StateStore(data_root=data_root)
    state.initialize()
    state.start_run("run_nocard", "MANUAL", {"source": "test"}, None)
    publisher = SnapshotPublisher(
        data_root / "published" / "snapshots", state_store=state
    )
    publisher.publish(
        "snap_nocard_001",
        {
            "issuers.parquet": issuers,
            "financial_facts.parquet": facts,
            RATIOS_TABLE: analytics[RATIOS_TABLE],
            BENCHMARKS_TABLE: analytics[BENCHMARKS_TABLE],
            RED_FLAGS_TABLE: analytics[RED_FLAGS_TABLE],
        },
        run_id="run_nocard",
    )
    state.finish_run("run_nocard", "SUCCEEDED", "snap_nocard_001")

    with live_api(data_root, backend="parquet") as client:
        resp = client.get("/api/v2/meta/model-card")
        assert resp.status_code == 404


def test_stress_test_tickers_filter_single_watchlist_nonexistent_and_backward_compat(
    ml08_ducklake_root: tuple[Path, str, str],
) -> None:
    """UI-06: POST /api/v1/stress-test supports tickers=None, 1 company, multi-ticker watchlist, empty, non-existent, and 422 invalid."""
    data_root, _, _ = ml08_ducklake_root
    # Also ensure removing any extra metadata dirs doesn't affect stress test
    ml_dir = data_root / "metadata" / "ml_models"
    if ml_dir.exists():
        shutil.rmtree(ml_dir)

    repo = ParquetRepository(data_root=data_root, backend="ducklake")
    import polars as pl

    ratios = repo.read_table(RATIOS_TABLE)
    common_period = (
        ratios.filter(
            (pl.col("statement_scope") == "CONSOLIDATED")
            & (pl.col("period_type") == "QUARTER")
            & pl.col("ticker").is_in(["FPT", "VNM", "HPG"])
        )
        .group_by("period_end_date")
        .agg(pl.col("ticker").n_unique().alias("count"))
        .filter(pl.col("count") == 3)["period_end_date"]
        .max()
    )
    assert isinstance(common_period, date)

    # Request DTO normalization & validation
    req_norm = StressScenarioRequest(
        scenario_name="Watchlist Test",
        revenue_shock_pct=-0.25,
        gross_margin_shock_pp=-0.05,
        interest_rate_shock_bps=300.0,
        dso_shock_days=15.0,
        dio_shock_days=10.0,
        top_n=10,
        tickers=[" fpt ", "vnm", "FPT"],
    )
    assert req_norm.tickers == ["FPT", "VNM"]

    with live_api(data_root) as client:
        base_payload = {
            "scenario_name": "Macro Shock",
            "statement_scope": "CONSOLIDATED",
            "period_type": "QUARTER",
            "period_end_date": common_period.isoformat(),
            "revenue_shock_pct": -0.25,
            "gross_margin_shock_pp": -0.05,
            "interest_rate_shock_bps": 300.0,
            "dso_shock_days": 15.0,
            "dio_shock_days": 10.0,
            "top_n": 50,
        }

        # Omitted tickers evaluate the actual published corporate-quarter slice.
        r_all = client.post("/api/v1/stress-test", json=base_payload)
        assert r_all.status_code == 200
        all_json = r_all.json()
        eligible = ratios.filter(
            (pl.col("statement_scope") == "CONSOLIDATED")
            & (pl.col("period_type") == "QUARTER")
            & (pl.col("period_end_date") == common_period)
            & (pl.col("accounting_regime") == "CORPORATE")
        )
        assert eligible.height > 0
        assert all_json["total_issuers_evaluated"] == eligible["issuer_id"].n_unique()
        r_none = client.post(
            "/api/v1/stress-test", json={**base_payload, "tickers": None}
        )
        assert r_none.status_code == 200
        assert r_none.json() == all_json

        # 2. Single company (normalized lowercase -> uppercase)
        r_one = client.post(
            "/api/v1/stress-test",
            json={**base_payload, "tickers": ["  fpt "]},
        )
        assert r_one.status_code == 200
        one_json = r_one.json()
        assert one_json["total_issuers_evaluated"] == 1
        assert len(one_json["top_stressed_issuers"]) == 1
        assert one_json["top_stressed_issuers"][0]["ticker"] == "FPT"
        hbc_debt = one_json["top_stressed_issuers"][0]["total_debt"]
        assert one_json["total_debt_sum"] == pytest.approx(hbc_debt)
        assert len(one_json["sector_summary"]) == 1
        assert one_json["sector_summary"][0]["issuer_count"] == 1

        # 3. Multi-ticker watchlist (mixed case + duplicate)
        r_watch = client.post(
            "/api/v1/stress-test",
            json={**base_payload, "tickers": ["fpt", "vnm", "FPT", "HPG"]},
        )
        assert r_watch.status_code == 200
        watch_json = r_watch.json()
        assert watch_json["total_issuers_evaluated"] == 3
        watch_tickers = {row["ticker"] for row in watch_json["top_stressed_issuers"]}
        assert watch_tickers == {"FPT", "VNM", "HPG"}
        expected_sum = sum(
            row["total_debt"]
            for row in watch_json["top_stressed_issuers"]
            if row["total_debt"] is not None
        )
        assert watch_json["total_debt_sum"] == pytest.approx(expected_sum)

        # 4. Non-existent ticker -> clean 200 OK with 0 issuers evaluated
        r_missing = client.post(
            "/api/v1/stress-test",
            json={**base_payload, "tickers": ["NOPE999"]},
        )
        assert r_missing.status_code == 200
        missing_json = r_missing.json()
        assert missing_json["total_issuers_evaluated"] == 0
        assert missing_json["total_debt_sum"] == 0.0
        assert missing_json["baseline_debt_at_risk_pct"] == 0.0
        assert missing_json["stressed_debt_at_risk_pct"] == 0.0
        assert missing_json["newly_distressed_count"] == 0
        assert missing_json["sector_summary"] == []
        assert missing_json["newly_distressed_issuers"] == []
        assert missing_json["top_stressed_issuers"] == []

        # 5. Explicit empty list -> clean 200 OK with 0 issuers evaluated
        r_empty = client.post(
            "/api/v1/stress-test",
            json={**base_payload, "tickers": []},
        )
        assert r_empty.status_code == 200
        assert r_empty.json()["total_issuers_evaluated"] == 0

        # 6. Invalid ticker format -> 422 validation error
        for bad_tickers in ([""], ["BAD$!"], ["TOOLONGTICKER123"]):
            r_bad = client.post(
                "/api/v1/stress-test",
                json={**base_payload, "tickers": bad_tickers},
            )
            assert r_bad.status_code == 422
