"""Unit tests for ML-08 (GATE-ML-6): versioned ML artifacts, model_card_meta in DuckLake, and metadata-dir independence."""

from __future__ import annotations

import hashlib
import json
import shutil
from datetime import date
from pathlib import Path
from typing import Any

import duckdb
import polars as pl
import pytest

from finintel.ml.supervised.train import SECTOR_ADJUSTED_FEATURES
from finintel.ml.tables import build_ml_artifacts
from finintel.pipeline.state_store import StateStore
from finintel.serving.queries import DashboardQueryService
from finintel.storage.ducklake_store import (
    MANAGED_MART_CATALOG_TABLES,
    MANAGED_MART_TABLES,
    OPTIONAL_MANAGED_MART_TABLES,
    DuckLakeStore,
)
from finintel.storage.repository import ParquetRepository
from finintel.storage.schemas import (
    BENCHMARKS_TABLE,
    EXTENSION_PORT_TABLES,
    ML_SCORES_SCHEMA,
    ML_SCORES_TABLE,
    MODEL_CARD_META_SCHEMA,
    MODEL_CARD_META_TABLE,
    RATIOS_TABLE,
    RED_FLAGS_TABLE,
    canonicalize_financial_facts,
)
from finintel.storage.snapshot_publisher import KNOWN_TABLES
from finintel.transform.incremental import (
    ML_ARTIFACT_FILENAME,
    ML_MANIFEST_FILENAME,
    TRANSFORM_STATE_FILENAME,
    MLTransformConfig,
    load_ml_artifact_bundle,
    run_incremental_analytics_transform,
    write_ml_artifact_bundle,
    write_transform_state,
)


def build_ml08_real_shape_fixture() -> tuple[pl.DataFrame, pl.DataFrame, pl.DataFrame]:
    """Read original financial/regulatory evidence; never manufacture distress histories."""
    from tests.real_financial import SOURCE, VN30_CORPORATES

    tickers = (
        *VN30_CORPORATES,
        "HBC",
        "HVN",
        "PVX",
        "PVL",
        "TTF",
        "HNG",
        "POM",
        "QBS",
        "DLG",
        "NVL",
        "SMC",
        "SJF",
        "ITA",
        "OGC",
        "HAG",
        "AAM",
        "AAT",
    )
    facts = (
        pl.scan_parquet(
            SOURCE / "curated/financial_facts/ml03b_full/financial_facts.parquet"
        )
        .filter(
            pl.col("issuer_id").is_in(tickers)
            & (pl.col("fiscal_year") >= 2010)
            & (pl.col("period_end_date") <= date(2026, 6, 30))
        )
        .collect()
    )
    issuers = pl.read_parquet(SOURCE / "curated/issuers.parquet").filter(
        pl.col("issuer_id").is_in(tickers)
    )
    regulatory = pl.read_parquet(
        SOURCE / "regulatory_ledger/regulatory_events.parquet"
    ).filter(pl.col("issuer_id").is_in(tickers))
    return canonicalize_financial_facts(facts), issuers, regulatory


def test_ml08_schema_and_b03_table_boundary_preserved() -> None:
    """model_card_meta belongs to KNOWN_TABLES & OPTIONAL_MANAGED_MART_TABLES without breaking B-03."""
    assert len(MANAGED_MART_TABLES) == 10
    assert MODEL_CARD_META_TABLE in OPTIONAL_MANAGED_MART_TABLES
    assert "model_card_meta" in MANAGED_MART_CATALOG_TABLES
    assert MODEL_CARD_META_TABLE in KNOWN_TABLES
    assert MANAGED_MART_TABLES.isdisjoint(EXTENSION_PORT_TABLES)


def test_ml08_versioned_artifact_persistence_incremental_link_and_ducklake_model_card(
    tmp_path: Path,
) -> None:
    """GATE-ML-6: Persist XGBoost JSON + Preprocessor + Calibrator + R1-R5 cutoffs + SHA-256 + model_card_meta in DuckLake independent of data/metadata/."""
    facts, issuers, regulatory_events = build_ml08_real_shape_fixture()
    as_of = date(2026, 8, 15)
    run_id = "ml08_retrain_run_001"
    data_root = tmp_path / "data"
    model_dir = data_root / "metadata" / "ml_models"
    state_path = data_root / "metadata" / TRANSFORM_STATE_FILENAME

    # 1. Retrain with ML-05 23-feature set & REGULATORY_DISTRESS
    bundle = run_incremental_analytics_transform(
        facts,
        issuers,
        as_of=as_of,
        run_id=run_id,
        state_path=state_path,
        ml_config=MLTransformConfig(
            enabled=True,
            mode="retrain",
            model_artifact_dir=model_dir,
            approved_target=True,
            require_exact_filing=True,
            validation_start=None,
            test_start=date(2025, 1, 1),
            target_mode="REGULATORY_DISTRESS",
            regulatory_events=regulatory_events,
            min_unique_positive_issuers=2,
        ),
        persist_state=True,
    )
    assert bundle.ml_artifact_payload is not None
    assert bundle.ml_artifact_payload.training.tt99_mrm_gate, (
        "Gate must be attached before persisting retrained artifacts."
    )
    assert bundle.model_card_meta is not None
    assert bundle.model_card_meta.schema == MODEL_CARD_META_SCHEMA
    assert bundle.model_card_meta.height == 1

    write_ml_artifact_bundle(model_dir, bundle.ml_artifact_payload)
    write_transform_state(
        state_path, bundle.next_transform_state, snapshot_id="snap_ml08_1"
    )

    # 2. Verify versioned artifact layout tagged by run_id (XGBoost JSON + Preprocessor + Calibrator + R1-R5 + SHA-256)
    assert (model_dir / ML_ARTIFACT_FILENAME).is_file()
    assert (model_dir / ML_MANIFEST_FILENAME).is_file()
    run_artifact_dir = model_dir / "runs" / run_id
    for fname in (
        "xgboost_model.json",
        "preprocessor.pkl",
        "preprocessor_spec.json",
        "calibrator.json",
        "risk_tier_cutoffs.json",
        "bundle.pkl",
        "artifact_manifest.json",
    ):
        assert (run_artifact_dir / fname).is_file(), f"Missing {fname}"

    manifest_json = json.loads(
        (run_artifact_dir / "artifact_manifest.json").read_text(encoding="utf-8")
    )
    assert manifest_json["run_id"] == run_id
    assert set(manifest_json["files"].keys()) == {
        "xgboost_model.json",
        "preprocessor.pkl",
        "preprocessor_spec.json",
        "calibrator.json",
        "risk_tier_cutoffs.json",
        "bundle.pkl",
    }
    for fname, meta in manifest_json["files"].items():
        actual_sha = hashlib.sha256((run_artifact_dir / fname).read_bytes()).hexdigest()
        assert actual_sha == meta["sha256"]

    # XGBoost native JSON is valid & loadable directly by XGBClassifier
    from xgboost import XGBClassifier

    reloaded_xgb = XGBClassifier()
    reloaded_xgb.load_model(str(run_artifact_dir / "xgboost_model.json"))
    calibrator_json = json.loads(
        (run_artifact_dir / "calibrator.json").read_text(encoding="utf-8")
    )
    cutoffs_json = json.loads(
        (run_artifact_dir / "risk_tier_cutoffs.json").read_text(encoding="utf-8")
    )
    assert (
        cutoffs_json["R2_min_pd"]
        < cutoffs_json["R3_min_pd"]
        < cutoffs_json["R4_min_pd"]
        < cutoffs_json["R5_min_pd"]
    )
    assert calibrator_json["platt_slope"] > 0.0

    # Loading by explicit run_id works; tampering with xgboost_model.json fails checksum verification
    loaded_by_run = load_ml_artifact_bundle(model_dir, run_id=run_id)
    assert loaded_by_run is not None
    assert loaded_by_run.trained_run_id == run_id

    orig_xgb_bytes = (run_artifact_dir / "xgboost_model.json").read_bytes()
    (run_artifact_dir / "xgboost_model.json").write_bytes(orig_xgb_bytes + b"\n")
    assert load_ml_artifact_bundle(model_dir, run_id=run_id) is None
    assert load_ml_artifact_bundle(model_dir) is None
    (run_artifact_dir / "xgboost_model.json").write_bytes(orig_xgb_bytes)
    assert load_ml_artifact_bundle(model_dir, run_id=run_id) is not None

    # 3. Verify Model Card real contents (23-feature, Walk-Forward 2021-2025, Bootstrap CI, True Unseen, R1-R5, TT200->TT99 PSI, Case Studies)
    card_row = bundle.model_card_meta.row(0, named=True)
    assert card_row["run_id"] == run_id
    assert card_row["feature_count"] == len(SECTOR_ADJUSTED_FEATURES) == 23
    card = json.loads(str(card_row["model_card_json"]))
    assert card["feature_count"] == 23
    wf = card["walk_forward"]
    assert sorted([*wf["test_years"], *wf["skipped_years"]]) == [
        2021,
        2022,
        2023,
        2024,
        2025,
    ]
    assert list(wf["skipped_year_reasons"].keys()) == [
        str(y) for y in wf["skipped_years"]
    ]
    assert all(
        isinstance(reason, str) and reason.strip()
        for reason in wf["skipped_year_reasons"].values()
    )
    assert [row["year"] for row in wf["per_year"]] == wf["test_years"]
    assert {s["model"] for s in wf["summary_all_oos"]} == {
        "Baseline_1_AltmanZ",
        "Baseline_2_Logit",
        "XGBoost",
    }
    assert {s["model"] for s in wf["summary_true_unseen"]} == {
        "Baseline_1_AltmanZ",
        "Baseline_2_Logit",
        "XGBoost",
    }
    xgb_summary = next(s for s in wf["summary_all_oos"] if s["model"] == "XGBoost")
    assert "f2_score" in xgb_summary["pooled_ci95"]
    if xgb_summary["n_bootstrap_valid"] >= 10:
        assert xgb_summary["pooled_ci95"]["roc_auc"] is not None
        assert xgb_summary["pooled_ci95"]["f2_score"] is not None
    else:
        assert xgb_summary["pooled_ci95"]["roc_auc"] is None
        assert xgb_summary["pooled_ci95"]["f2_score"] is None
    for yr_item in wf["per_year"]:
        assert "per_event_type_recall" in yr_item
        assert isinstance(yr_item["per_event_type_recall"], dict)
        assert "per_event_type" in yr_item["per_event_type_recall"]
    assert len(card["risk_tier_reliability"]["tiers"]) == 5
    psi = card["taxonomy_drift_psi"]
    assert psi["reference_taxonomy"] == "VAS_TT200_2014"
    assert psi["target_taxonomy"] == "VAS_TT99_2025"
    assert psi["reference_rows"] > 0
    assert psi["target_rows"] > 0
    assert psi["mean_feature_psi"] is not None
    assert len(card["case_studies"]) >= 6
    hbc_case = next(c for c in card["case_studies"] if c["ticker"] == "HBC")
    hbc_events = regulatory_events.filter(pl.col("issuer_id") == "HBC")
    first_warning = hbc_events.filter(
        pl.col("event_type").is_in(["CONTROL", "TRADING_RESTRICTION"])
    )["event_date"].min()
    first_delisting = hbc_events.filter(
        pl.col("event_type").is_in(["FORCED_DELISTING", "SUSPENSION"])
    )["event_date"].min()
    assert isinstance(first_warning, date)
    assert isinstance(first_delisting, date)
    assert hbc_case["first_warning_or_control_date"] == first_warning.isoformat()
    assert (
        hbc_case["forced_delisting_or_suspension_date"] == first_delisting.isoformat()
    )
    hbc_public_risk = bundle.ml_scores.filter(
        (pl.col("issuer_id") == "HBC")
        & pl.col("model_role").str.starts_with("OUT_OF_SAMPLE")
        & pl.col("risk_tier").is_in(["R4", "R5"])
    )
    if hbc_public_risk.is_empty():
        assert hbc_case["first_r4_r5_risk_tier"] is None
    else:
        assert (
            hbc_case["first_r4_r5_risk_tier"] in hbc_public_risk["risk_tier"].to_list()
        )
        assert len(hbc_case["top_3_shap_drivers"]) > 0
    original_drivers = [
        driver
        for raw in bundle.ml_scores.filter(pl.col("issuer_id") == "HBC")[
            "shap_top_drivers_json"
        ]
        .drop_nulls()
        .to_list()
        for driver in json.loads(raw).get("top_risk_increasing", [])
    ]
    for driver in hbc_case["top_3_shap_drivers"]:
        assert any(
            item["feature"] == driver["feature"]
            and item["shap_delta"] == pytest.approx(driver["shap_delta"])
            for item in original_drivers
        )

    # 4. Publish to DuckLake, then run incremental_score (ARCH-06) using run_id artifact without retraining
    state = StateStore(data_root=data_root)
    state.initialize()
    state.start_run(run_id, "MANUAL", {"mode": "retrain"}, None)
    store = DuckLakeStore(
        data_path=data_root / "lakehouse" / "data",
        state_store=state,
    )
    tables_1 = {
        "issuers.parquet": bundle.issuers,
        "financial_facts.parquet": bundle.clean_facts,
        RATIOS_TABLE: bundle.financial_ratios,
        BENCHMARKS_TABLE: bundle.industry_benchmarks,
        RED_FLAGS_TABLE: bundle.accounting_red_flags,
        ML_SCORES_TABLE: bundle.ml_scores,
        MODEL_CARD_META_TABLE: bundle.model_card_meta,
    }
    try:
        store.publish_snapshot("snap_ml08_1", tables_1, run_id=run_id)
    except duckdb.Error as exc:
        pytest.skip(f"DuckLake extension unavailable in this environment: {exc}")
    state.finish_run(run_id, "SUCCEEDED", "snap_ml08_1")

    from tests.real_financial import SOURCE

    new_quarter = (
        pl.scan_parquet(
            SOURCE / "curated/financial_facts/ml03b_full/financial_facts.parquet"
        )
        .filter(
            (pl.col("issuer_id") == "FPT")
            & (pl.col("period_end_date") == date(2026, 9, 30))
        )
        .collect()
    )
    assert new_quarter.height > 0
    facts_v2 = canonicalize_financial_facts(
        pl.concat(
            [facts, canonicalize_financial_facts(new_quarter).select(facts.columns)]
        )
    )
    inc_bundle = run_incremental_analytics_transform(
        facts_v2,
        issuers,
        as_of=date(2026, 11, 1),
        run_id="ml08_inc_run_002",
        previous_ratios=bundle.financial_ratios,
        previous_benchmarks=bundle.industry_benchmarks,
        previous_red_flags=bundle.accounting_red_flags,
        previous_ml_scores=bundle.ml_scores,
        previous_model_card_meta=bundle.model_card_meta,
        previous_snapshot_id="snap_ml08_1",
        state_path=state_path,
        ml_config=MLTransformConfig(
            enabled=False,
            mode="incremental_score",
            model_artifact_dir=model_dir,
            model_run_id=run_id,
        ),
        persist_state=False,
    )
    assert inc_bundle.ml_run_manifest is not None
    assert inc_bundle.ml_run_manifest["trained_run_id"] == run_id
    assert inc_bundle.model_card_meta is not None

    state.start_run("ml08_inc_run_002", "MANUAL", {"mode": "incremental_score"}, None)
    store.publish_snapshot(
        "snap_ml08_2",
        {
            "issuers.parquet": inc_bundle.issuers,
            "financial_facts.parquet": inc_bundle.clean_facts,
            RATIOS_TABLE: inc_bundle.financial_ratios,
            BENCHMARKS_TABLE: inc_bundle.industry_benchmarks,
            RED_FLAGS_TABLE: inc_bundle.accounting_red_flags,
            ML_SCORES_TABLE: inc_bundle.ml_scores,
            MODEL_CARD_META_TABLE: inc_bundle.model_card_meta,
        },
        run_id="ml08_inc_run_002",
    )
    state.finish_run("ml08_inc_run_002", "SUCCEEDED", "snap_ml08_2")

    # 5. H-04 Metadata-dir independence: delete ml_models/ and ml_runs/ completely,
    #    then read Model Card exclusively from DuckLake snapshot!
    shutil.rmtree(model_dir)
    ml_runs_dir = data_root / "metadata" / "ml_runs"
    if ml_runs_dir.exists():
        shutil.rmtree(ml_runs_dir)

    repo = ParquetRepository(data_root=data_root, backend="ducklake")
    served_card = DashboardQueryService(repo).get_model_card()
    assert served_card["run_id"] == run_id
    assert served_card["artifact_sha256"] == card["artifact_sha256"]
    assert (
        served_card["walk_forward"]["test_years"] == card["walk_forward"]["test_years"]
    )
    assert (
        served_card["walk_forward"]["skipped_years"]
        == card["walk_forward"]["skipped_years"]
    )
    assert (
        served_card["walk_forward"]["skipped_year_reasons"]
        == card["walk_forward"]["skipped_year_reasons"]
    )
    assert len(served_card["case_studies"]) >= 6


def test_build_ml_artifacts_direct_emits_model_card_and_meta() -> None:
    """build_ml_artifacts() returns populated model_card and validated model_card_meta."""
    facts, issuers, regulatory_events = build_ml08_real_shape_fixture()
    artifacts = build_ml_artifacts(
        facts,
        issuers,
        as_of=date(2026, 8, 15),
        validation_start=None,
        test_start=date(2025, 1, 1),
        approved_target=True,
        require_exact_filing=True,
        feature_set="sector_adjusted",
        target_mode="REGULATORY_DISTRESS",
        regulatory_events=regulatory_events,
        min_unique_positive_issuers=2,
        run_id="direct_ml08_run",
        walk_forward_n_bootstrap=60,
    )
    assert artifacts.model_card is not None
    assert artifacts.model_card_meta is not None
    assert artifacts.model_card["run_id"] == "direct_ml08_run"
    assert artifacts.model_card["feature_count"] == 23
    assert artifacts.model_card_meta.height == 1


def test_build_model_card_payload_requires_reference_frame_and_all_callers_pass_it() -> (
    None
):
    """T3.3 (B-11, F1): build_model_card_payload requires reference_frame as a
    required keyword-only argument, rejects None at runtime with
    ContractViolationError, and every in-repo call site supplies it."""
    import ast
    import inspect

    from finintel.exceptions import ContractViolationError
    from finintel.ml.supervised.train import train_distress_model
    from finintel.ml.tables import build_model_card_payload
    from tests.real_financial import real_ml_panel

    param = inspect.signature(build_model_card_payload).parameters["reference_frame"]
    assert param.kind is inspect.Parameter.KEYWORD_ONLY
    assert param.default is inspect.Parameter.empty

    # Runtime guard for untyped callers passing reference_frame=None explicitly.
    panel = real_ml_panel().filter(pl.col("taxonomy_version") == "VAS_TT200_2014")
    train = panel.filter(
        (pl.col("label_available_at") <= date(2025, 1, 1))
        & pl.col("distress_target").is_not_null()
    )
    training = train_distress_model(train, features=("roa", "interest_coverage"))
    empty = pl.DataFrame()
    none_frame: Any = None
    with pytest.raises(ContractViolationError, match="reference_frame"):
        build_model_card_payload(
            training=training,
            evaluation_report={},
            facts=empty,
            issuers=empty,
            eligible_scored_quarters=empty,
            scores_table=empty,
            as_of=date(2026, 8, 15),
            run_id="test_missing_ref_frame",
            feature_set="sector_adjusted",
            selected_features=SECTOR_ADJUSTED_FEATURES,
            statement_scope="CONSOLIDATED",
            taxonomy_version="VAS_TT200_2014",
            target_mode="REGULATORY_DISTRESS",
            peer_standardization_mode="PIT_REGIME_SYMMETRIC",
            require_exact_filing=True,
            reference_frame=none_frame,
        )

    # AST-verify every in-repo production call site supplies reference_frame.
    repo_root = Path(__file__).resolve().parents[2]
    call_sites: dict[str, list[bool]] = {}
    for directory in (repo_root / "src", repo_root / "scripts"):
        for py_path in sorted(directory.rglob("*.py")):
            tree = ast.parse(py_path.read_text(encoding="utf-8"), filename=str(py_path))
            rel = py_path.relative_to(repo_root).as_posix()
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                func = node.func
                callee = (
                    func.id
                    if isinstance(func, ast.Name)
                    else func.attr
                    if isinstance(func, ast.Attribute)
                    else None
                )
                if callee != "build_model_card_payload":
                    continue
                has_ref = any(kw.arg == "reference_frame" for kw in node.keywords)
                call_sites.setdefault(rel, []).append(has_ref)

    expected_callers = {
        "src/finintel/ml/tables.py",
        "src/finintel/transform/incremental.py",
        "scripts/run_ml_eval_685.py",
    }
    assert expected_callers <= set(call_sites)
    missing_callers = [rel for rel, flags in call_sites.items() if not all(flags)]
    assert missing_callers == [], (
        f"Call sites omitting reference_frame: {missing_callers}"
    )


def test_model_card_persists_global_booster_gain_and_treeshap() -> None:
    """T3.3 (B-11, F2/F4): model_card persists global booster gain + exact
    TreeSHAP importance for the full 23-feature contract, tree_coverage is a
    unique-tree fraction in [0, 1], reference_rows excludes already-distressed
    rows to match evaluation_report['test']['total_sample_count'], and the
    meta-table JSON carries the exact same payload."""
    from finintel.ml.supervised.train import BASE_FEATURES

    facts, issuers, regulatory_events = build_ml08_real_shape_fixture()
    artifacts = build_ml_artifacts(
        facts,
        issuers,
        as_of=date(2026, 8, 15),
        validation_start=None,
        test_start=date(2025, 1, 1),
        approved_target=True,
        require_exact_filing=True,
        feature_set="sector_adjusted",
        target_mode="REGULATORY_DISTRESS",
        regulatory_events=regulatory_events,
        min_unique_positive_issuers=2,
        run_id="t33_gfi_run",
        walk_forward_n_bootstrap=60,
    )
    assert artifacts.model_card is not None
    assert artifacts.model_card_meta is not None
    gfi = artifacts.model_card["global_feature_importance"]
    features = gfi["features"]
    assert len(features) == 23
    assert len(features) == len(BASE_FEATURES) == len(SECTOR_ADJUSTED_FEATURES)
    assert {entry["feature"] for entry in features} == set(SECTOR_ADJUSTED_FEATURES)
    assert not any(entry["feature"].endswith("_missing") for entry in features)
    for entry in features:
        assert {
            "feature",
            "gain_share",
            "split_share",
            "mean_abs_shap",
            "tree_coverage",
        } <= set(entry)
        assert 0.0 <= entry["gain_share"] <= 1.0
        assert 0.0 <= entry["split_share"] <= 1.0
        assert entry["mean_abs_shap"] >= 0.0
        assert 0.0 <= entry["tree_coverage"] <= 1.0
    sort_keys = [(-entry["gain_share"], entry["feature"]) for entry in features]
    assert sort_keys == sorted(sort_keys)
    assert sum(entry["gain_share"] for entry in features) == pytest.approx(1.0)
    assert sum(entry["split_share"] for entry in features) == pytest.approx(1.0)
    assert gfi["total_splits"] > 0

    # F4 precondition & contract: raw test split contains already-distressed /
    # ineligible rows, and global_feature_importance filters to the exact
    # onset evaluation cohort used by evaluation_report["test"].
    raw_test_rows = artifacts.run_manifest["split_counts"]["test"]["rows"]
    eval_test_rows = artifacts.evaluation_report["test"]["total_sample_count"]
    assert raw_test_rows > eval_test_rows
    assert gfi["reference_rows"] == eval_test_rows

    meta_json = json.loads(artifacts.model_card_meta["model_card_json"][0])
    assert meta_json["global_feature_importance"] == gfi


def test_ml08_scores_schema_includes_run_id() -> None:
    """T0.2: ML_SCORES_SCHEMA carries run_id and build_ml_artifacts stamps it on every scored row."""
    assert "run_id" in ML_SCORES_SCHEMA.names()
    facts, issuers, regulatory_events = build_ml08_real_shape_fixture()
    artifacts = build_ml_artifacts(
        facts,
        issuers,
        as_of=date(2026, 8, 15),
        validation_start=None,
        test_start=date(2025, 1, 1),
        approved_target=True,
        require_exact_filing=True,
        feature_set="sector_adjusted",
        target_mode="REGULATORY_DISTRESS",
        regulatory_events=regulatory_events,
        min_unique_positive_issuers=2,
        run_id="t02_run_id_001",
        walk_forward_n_bootstrap=60,
    )
    scores = artifacts.scores_table
    assert "run_id" in scores.columns
    assert scores["run_id"].null_count() == 0
    assert scores["run_id"].unique().to_list() == ["t02_run_id_001"]


def test_model_version_is_layer4b_v3_and_run_manifest_records_code_commit_sha() -> None:
    """T0.5: MODEL_VERSION bumped to v3 and build_ml_artifacts records the code commit."""
    from finintel.ml.supervised.train import MODEL_VERSION

    assert MODEL_VERSION == "xgboost-layer4b-v3"
    facts, issuers, regulatory_events = build_ml08_real_shape_fixture()
    artifacts = build_ml_artifacts(
        facts,
        issuers,
        as_of=date(2026, 8, 15),
        validation_start=None,
        test_start=date(2025, 1, 1),
        approved_target=True,
        require_exact_filing=True,
        feature_set="sector_adjusted",
        target_mode="REGULATORY_DISTRESS",
        regulatory_events=regulatory_events,
        min_unique_positive_issuers=2,
        run_id="t05_version_sha_001",
        walk_forward_n_bootstrap=60,
    )
    sha = artifacts.run_manifest.get("code_commit_sha")
    assert isinstance(sha, str) and sha


def test_resolve_git_commit_sha_returns_short_hex_or_unknown() -> None:
    """T0.5: resolve_git_commit_sha never crashes; returns a short hex SHA or "unknown"."""
    from finintel.ml.supervised.train import resolve_git_commit_sha

    sha = resolve_git_commit_sha()
    assert sha == "unknown" or (
        7 <= len(sha) <= 40 and all(c in "0123456789abcdef" for c in sha)
    )


def test_model_card_selection_decision_and_live_active_regulatory_distress() -> None:
    """T3.4 (B-09): build_ml_artifacts attaches model_selection_decision in the
    model card (persisted into model_card_meta JSON) and populates
    active_regulatory_distress in ML_SCORES_SCHEMA, while staying backward-safe
    (all-None Boolean) when regulatory_events is None."""
    import ast

    from finintel.analytics.intermediates import prepare_periods
    from finintel.ml.supervised.target import attach_active_regulatory_distress

    assert "active_regulatory_distress" in ML_SCORES_SCHEMA.names()
    assert ML_SCORES_SCHEMA["active_regulatory_distress"] == pl.Boolean

    facts, issuers, regulatory_events = build_ml08_real_shape_fixture()
    as_of = date(2026, 8, 15)
    artifacts = build_ml_artifacts(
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
        run_id="t34_decision_and_flag_run",
        walk_forward_n_bootstrap=60,
    )
    assert artifacts.model_card is not None
    assert artifacts.model_card_meta is not None

    decision = artifacts.model_card["model_selection_decision"]
    assert decision["status"] in {
        "XGB_WINS",
        "LOGIT_WINS",
        "STATISTICAL_TIE",
        "INSUFFICIENT_EVIDENCE",
    }
    assert decision["selected_model"] in {"XGBoost", "Baseline_2_Logit"}
    assert decision["baseline_challenger"] == "Baseline_2_Logit"
    assert decision["min_practical_delta"] == pytest.approx(0.01)
    assert isinstance(decision["rationale"], str) and decision["rationale"].strip()
    meta_json = json.loads(artifacts.model_card_meta["model_card_json"][0])
    assert meta_json["model_selection_decision"] == decision

    scores = artifacts.scores_table
    assert scores.schema == ML_SCORES_SCHEMA
    assert scores["active_regulatory_distress"].dtype == pl.Boolean
    assert int(scores["active_regulatory_distress"].eq(True).sum()) > 0
    assert int(scores["active_regulatory_distress"].eq(False).sum()) > 0

    # Exact row-by-row parity with attach_active_regulatory_distress on corporate periods
    periods = prepare_periods(facts, issuers, as_of=as_of, include_ml_inputs=True)
    corp_flagged = attach_active_regulatory_distress(
        periods.filter(pl.col("accounting_regime") == "CORPORATE"),
        regulatory_events,
        as_of=as_of,
    )
    keys = [
        "issuer_id",
        "statement_scope",
        "period_type",
        "period_end_date",
        "filing_id",
    ]
    joined = scores.select([*keys, "active_regulatory_distress"]).join(
        corp_flagged.select(
            [*keys, pl.col("active_regulatory_distress").alias("expected_flag")]
        ),
        on=keys,
        how="inner",
        validate="1:1",
    )
    assert joined.height == scores.height
    assert (
        joined["active_regulatory_distress"].to_list()
        == joined["expected_flag"].to_list()
    )

    # Backward-compatible when regulatory_events=None (Mode A): all-None pl.Boolean
    artifacts_no_reg = build_ml_artifacts(
        facts,
        issuers,
        as_of=as_of,
        validation_start=None,
        test_start=date(2025, 1, 1),
        approved_target=True,
        require_exact_filing=True,
        feature_set="sector_adjusted",
        target_mode="FUNDAMENTAL_DISTRESS",
        regulatory_events=None,
        min_unique_positive_issuers=2,
        run_id="t34_no_reg_run",
        include_model_card=False,
    )
    assert (
        artifacts_no_reg.scores_table["active_regulatory_distress"].dtype == pl.Boolean
    )
    assert (
        artifacts_no_reg.scores_table["active_regulatory_distress"].null_count()
        == artifacts_no_reg.scores_table.height
    )

    # Verify scripts/run_ml_eval_685.py wires attach_active_regulatory_distress
    repo_root = Path(__file__).resolve().parents[2]
    eval_script = (repo_root / "scripts" / "run_ml_eval_685.py").read_text(
        encoding="utf-8"
    )
    tree = ast.parse(eval_script)
    called_names = {
        node.func.id
        if isinstance(node.func, ast.Name)
        else node.func.attr
        if isinstance(node.func, ast.Attribute)
        else ""
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
    }
    assert "attach_active_regulatory_distress" in called_names


def test_resolve_git_commit_sha_returns_unknown_without_git_repo(
    tmp_path: Path,
) -> None:
    """T0.5: no .git above the start path means "unknown", without spawning git."""
    from finintel.ml.supervised.train import resolve_git_commit_sha

    assert resolve_git_commit_sha(start=tmp_path) == "unknown"
