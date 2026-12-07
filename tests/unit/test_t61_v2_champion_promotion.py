"""Unit tests for Task T6.1: V2_PARSIMONIOUS_MULTIMODAL 28-feature promotion & Saerens recent-8Q calibration.

Covers all 5 parts of T6.1 on real archived Vietnamese corporate financials, market prices,
and leading disclosure receipts (no synthetic distress histories, no mocks):
1. Feature contract (V2_PARSIMONIOUS_MULTIMODAL_FEATURES, resolve_feature_set,
   validate_prior_shift_calibration) & backward compatibility of BASE_FEATURES / SECTOR_ADJUSTED_FEATURES.
2. Truthful Vietnamese TreeSHAP labels for all 12 Batch 2 features & 28-feature float32 additivity.
3. Saerens (2002) prior_adjusted_recent8q calibration: rank invariance, PD/base-rate/tier/threshold
   anchoring, zero double-shifting in walk-forward diagnostics, degenerate recent-8Q fallback,
   and legacy pickle safety.
4. Multimodal feature attachment, fail-closed guards, build_ml_artifacts, ModelCardResponse,
   DBSP incremental_score parity on a dirty issuer, and optional leading_disclosure_events auto-loading.
5. scripts/run_ml_eval_685.py CLI args (--serving-feature-set, --prior-shift-calibration,
   --publish-only) & publish_production_685_snapshot 28-feature DuckLake round-trip.
"""

from __future__ import annotations

import dataclasses
import inspect
import json
import pickle
import shutil
from datetime import date, datetime
from functools import lru_cache
from pathlib import Path
from typing import Any, cast

import numpy as np
import polars as pl
import pytest

import finintel.ml as finintel_ml
from finintel.analytics.disclosure_signals import (
    DISCLOSURE_SIGNAL_FEATURES,
    LEADING_DISCLOSURE_EVENTS_SCHEMA,
    extract_leading_disclosure_events,
    validate_leading_disclosure_events,
)
from finintel.analytics.forensic_proxies import FORENSIC_PROXY_FEATURES
from finintel.analytics.intermediates import prepare_periods
from finintel.analytics.market_signals import MARKET_SIGNAL_FEATURES
from finintel.analytics.ratios import calculate_ratios
from finintel.exceptions import ContractViolationError
from finintel.ingestion.regulatory_events_collector import (
    RawHeadlineCandidate,
    compute_payload_sha256,
    parse_cafef_events_candidates,
    parse_vietcap_news_candidates,
)
from finintel.ml.classical_scores import add_classical_scores
from finintel.ml.supervised.explain import (
    explain_distress,
    get_feature_display_names,
)
from finintel.ml.supervised.temporal_split import (
    attach_multimodal_features_for_serving,
    attach_pit_sector_z_features,
    build_pit_ml_splits,
    resolve_multimodal_inputs_for_features,
)
from finintel.ml.supervised.train import (
    BASE_FEATURES,
    MODEL_VERSION,
    PARSIMONIOUS_VN_CORE_FEATURES,
    SECTOR_ADJUSTED_FEATURES,
    V2_PARSIMONIOUS_MULTIMODAL_FEATURES,
    MarginPlattCalibrator,
    TrainingResult,
    adjust_prior_shift_probabilities,
    compute_calibration_ece,
    evaluate_distress_models,
    resolve_feature_set,
    run_expanding_walk_forward_evaluation,
    score_distress_model,
    train_distress_model,
    validate_prior_shift_calibration,
)
from finintel.ml.tables import (
    _compute_training_artifact_sha256,
    build_ml_artifacts,
    build_model_card_payload,
    score_and_explain_with_pit_roles,
)
from finintel.orchestration.assets import (
    PublishMartsConfig,
    _load_optional_leading_disclosure_events_from_data_root,
    _resolve_ml_config,
)
from finintel.orchestration.resources import FinIntelPathsResource
from finintel.pipeline.analytics import AnalyticsHandler
from finintel.pipeline.state_store import StateStore
from finintel.ports.market_prices import validate_market_prices
from finintel.serving._schema_extensions import ModelCardResponse
from finintel.storage.repository import ParquetRepository
from finintel.storage.schemas import (
    ML_SCORES_KEY,
    PIT_VALUATION_MART_TABLE,
    canonicalize_financial_facts,
)
from finintel.transform.incremental import (
    TRANSFORM_STATE_FILENAME,
    MLTransformConfig,
    PersistedMLArtifactBundle,
    _hash_ml_config,
    _validate_ml_config,
    load_ml_artifact_bundle,
    run_incremental_analytics_transform,
    write_ml_artifact_bundle,
    write_transform_state,
)

_FIXTURE_TICKERS: tuple[str, ...] = (
    "FPT",
    "VNM",
    "HPG",
    "GAS",
    "GVR",
    "MSN",
    "MWG",
    "PLX",
    "SAB",
    "VHM",
    "VIC",
    "VJC",
    "VRE",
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
_AS_OF = date(2026, 8, 15)


def _extract_real_leading_disclosures_for_tickers(
    raw_reg_dir: Path, tickers: tuple[str, ...]
) -> pl.DataFrame:
    """Parse real archived Vietcap IQ + CafeF receipts strictly for the fixture tickers."""
    candidates: list[RawHeadlineCandidate] = []
    vci_dir = raw_reg_dir / "vietcap_iq"
    cafef_dir = raw_reg_dir / "cafef_events"
    for tkr in tickers:
        if vci_dir.is_dir():
            for path in sorted(vci_dir.glob(f"{tkr}*.json")):
                if path.stem.split("_")[0].strip().upper() != tkr:
                    continue
                content = path.read_bytes()
                parsed, _ = parse_vietcap_news_candidates(
                    tkr,
                    content,
                    issuer_id=tkr,
                    source_url=f"https://iq.vietcap.com.vn/api/iq-insight-service/v1/news?ticker={tkr}",
                    payload_sha256=compute_payload_sha256(content),
                )
                candidates.extend(parsed)
        if cafef_dir.is_dir():
            for path in sorted(cafef_dir.glob(f"{tkr}*.html")):
                if path.stem.split("_")[0].strip().upper() != tkr:
                    continue
                content = path.read_bytes()
                parsed_cf = parse_cafef_events_candidates(
                    tkr,
                    content,
                    issuer_id=tkr,
                    source_url=f"https://cafef.vn/du-lieu/Ajax/Events_RelatedNews_New.aspx?symbol={tkr}",
                    payload_sha256=compute_payload_sha256(content),
                )
                candidates.extend(parsed_cf)
    if not candidates:
        return pl.DataFrame(schema=LEADING_DISCLOSURE_EVENTS_SCHEMA)
    return validate_leading_disclosure_events(
        extract_leading_disclosure_events(candidates)
    )


@lru_cache(maxsize=1)
def _load_real_multimodal_fixture() -> tuple[
    pl.DataFrame, pl.DataFrame, pl.DataFrame, pl.DataFrame, pl.DataFrame
]:
    """Load real archived financials, issuers, regulatory events, market prices & leading disclosures."""
    from tests.real_financial import SOURCE

    facts = canonicalize_financial_facts(
        pl.scan_parquet(
            SOURCE / "curated/financial_facts/ml03b_full/financial_facts.parquet"
        )
        .filter(
            pl.col("issuer_id").is_in(_FIXTURE_TICKERS)
            & (pl.col("fiscal_year") >= 2014)
            & (pl.col("period_end_date") <= date(2026, 6, 30))
        )
        .collect()
    )
    issuers = pl.read_parquet(SOURCE / "curated/issuers.parquet").filter(
        pl.col("issuer_id").is_in(_FIXTURE_TICKERS)
    )
    regulatory = pl.read_parquet(
        SOURCE / "regulatory_ledger/regulatory_events.parquet"
    ).filter(pl.col("issuer_id").is_in(_FIXTURE_TICKERS))
    market_prices = validate_market_prices(
        pl.scan_parquet(SOURCE / "market_prices/market_prices.parquet")
        .filter(pl.col("issuer_id").is_in(_FIXTURE_TICKERS))
        .collect()
    )
    leading_disclosures = _extract_real_leading_disclosures_for_tickers(
        SOURCE / "raw_regulatory", _FIXTURE_TICKERS
    )
    assert facts.height > 0
    assert issuers.height == len(_FIXTURE_TICKERS)
    assert market_prices.height > 0
    assert leading_disclosures.height > 0
    return facts, issuers, regulatory, market_prices, leading_disclosures


@lru_cache(maxsize=2)
def _load_real_multimodal_splits(test_start: date) -> dict[str, pl.DataFrame]:
    """Build real PIT 2-way multimodal splits cached across Part 2 & Part 3 tests."""
    facts, issuers, regulatory, market_prices, leading_disclosures = (
        _load_real_multimodal_fixture()
    )
    return build_pit_ml_splits(
        facts,
        issuers,
        validation_start=None,
        test_start=test_start,
        as_of=_AS_OF,
        require_exact_filing=True,
        statement_scope="CONSOLIDATED",
        taxonomy_version="VAS_TT200_2014",
        target_mode="REGULATORY_DISTRESS",
        regulatory_events=regulatory,
        market_prices=market_prices,
        leading_disclosure_events=leading_disclosures,
        include_forensic_proxies=True,
    )


# ---------------------------------------------------------------------------
# Part 1: Feature Contract & Calibration Mode
# ---------------------------------------------------------------------------


def test_part1_feature_contract_and_fail_closed_validators() -> None:
    """28-feature V2 contract, backward compatibility of Base/Sector 23, and fail-closed validators."""
    assert len(BASE_FEATURES) == 23
    assert len(SECTOR_ADJUSTED_FEATURES) == 23
    assert MODEL_VERSION == "xgboost-layer4b-v3"

    expected_v2: tuple[str, ...] = (
        *PARSIMONIOUS_VN_CORE_FEATURES,
        "delta_roa_4q",
        "delta_liabilities_to_assets_4q",
        "delta_current_ratio_4q",
        "merton_dtd",
        "equity_volatility_1y",
        "naive_edf",
        *MARKET_SIGNAL_FEATURES,
        *DISCLOSURE_SIGNAL_FEATURES,
        *FORENSIC_PROXY_FEATURES,
    )
    assert len(expected_v2) == 28
    assert len(set(expected_v2)) == 28
    assert V2_PARSIMONIOUS_MULTIMODAL_FEATURES == expected_v2

    # Exported from finintel.ml package root
    assert (
        finintel_ml.V2_PARSIMONIOUS_MULTIMODAL_FEATURES
        == V2_PARSIMONIOUS_MULTIMODAL_FEATURES
    )
    assert finintel_ml.resolve_feature_set is resolve_feature_set
    assert (
        finintel_ml.validate_prior_shift_calibration is validate_prior_shift_calibration
    )

    assert resolve_feature_set("sector_adjusted") == SECTOR_ADJUSTED_FEATURES
    assert resolve_feature_set("base") == BASE_FEATURES
    assert (
        resolve_feature_set("v2_parsimonious_multimodal")
        == V2_PARSIMONIOUS_MULTIMODAL_FEATURES
    )

    for bad_fs in (
        "",
        "unknown",
        "V2_PARSIMONIOUS_MULTIMODAL",
        None,
        123,
        True,
        ["roa"],
    ):
        with pytest.raises(ContractViolationError):
            resolve_feature_set(cast(Any, bad_fs))

    assert validate_prior_shift_calibration("none") == "none"
    assert (
        validate_prior_shift_calibration("prior_adjusted_recent8q")
        == "prior_adjusted_recent8q"
    )
    for bad_mode in ("", "sld_em", "NONE", None, 0, True, False):
        with pytest.raises(ContractViolationError):
            validate_prior_shift_calibration(bad_mode)


# ---------------------------------------------------------------------------
# Part 2: Truthful Vietnamese TreeSHAP Labels & 28-Feature Additivity
# ---------------------------------------------------------------------------


def test_part2_vietnamese_treeshap_labels_and_28feat_additivity() -> None:
    """All 28 features have truthful Vietnamese labels and exact float32 TreeSHAP additivity."""
    expected_batch2_labels = {
        "excess_return_12m": "Tỷ suất sinh lời vượt trội so với thị trường (12T)",
        "idiosyncratic_volatility_1y": "Độ biến động đặc thù cổ phiếu (1Y)",
        "drawdown_from_52w_high": "Mức sụt giảm từ đỉnh 52 tuần",
        "zero_volume_day_ratio_6m": "Tỷ lệ phiên giao dịch trắng thanh khoản (6T)",
        "relative_market_cap_pct": "Phân vị vốn hóa thị trường theo quý",
        "prior_warning_active_at_t": "Trạng thái cảnh báo sàn trước kỳ (PIT)",
        "audit_qualified_or_gc_count_8q": "Số ý kiến kiểm toán ngoại trừ / nghi ngờ hoạt động liên tục (8Q)",
        "filing_extension_notice_count_4q": "Số lần xin gia hạn / bị nhắc nhở chậm nộp BCTC (4Q)",
        "auditor_change_count_8q": "Số lần thay đổi tổ chức kiểm toán (8Q)",
        "key_exec_turnover_count_4q": "Số lần biến động lãnh đạo chủ chốt (4Q)",
        "q4_audit_ni_downward_gap_to_assets": "Chênh lệch giảm LNST sau kiểm toán Q4 trên tổng tài sản",
        "dechow_f_score_proxy": "Chỉ số rủi ro sai phạm BCTC Dechow F-Score (proxy)",
    }

    for peer_mode in ("PIT_REGIME_SYMMETRIC", "PIT_ICB", "PIT_ACCOUNTING_CLUSTER"):
        names = get_feature_display_names(peer_mode)
        assert set(V2_PARSIMONIOUS_MULTIMODAL_FEATURES).issubset(names)
        for feat, expected_vn in expected_batch2_labels.items():
            assert names[feat] == expected_vn
            assert names[feat] != feat

    splits = _load_real_multimodal_splits(date(2024, 1, 1))
    trained = train_distress_model(
        splits["train"],
        None,
        features=V2_PARSIMONIOUS_MULTIMODAL_FEATURES,
        min_unique_positive_issuers=2,
        prior_shift_calibration="prior_adjusted_recent8q",
        calibration_cutoff=date(2024, 1, 1),
    )
    shap_df = explain_distress(
        trained,
        splits["test"],
        peer_standardization_mode="PIT_REGIME_SYMMETRIC",
    )
    assert shap_df.height == splits["test"].height
    assert shap_df.height > 0

    for raw_json in shap_df["shap_top_drivers_json"].to_list():
        payload = json.loads(str(raw_json))
        inc = payload["top_risk_increasing"]
        dec = payload["top_risk_decreasing"]
        reconstructed = (
            float(payload["base_value"])
            + sum(float(d["shap_delta"]) for d in inc)
            + sum(float(d["shap_delta"]) for d in dec)
            + float(payload["other_features_delta"])
        )
        assert abs(reconstructed - float(payload["prediction_score"])) < 1e-5
        for drv in (*inc, *dec):
            assert drv["feature"] in V2_PARSIMONIOUS_MULTIMODAL_FEATURES
            assert drv["display_name_vn"] != drv["feature"]


# ---------------------------------------------------------------------------
# Part 3: Saerens (2002) prior_adjusted_recent8q Calibration
# ---------------------------------------------------------------------------


def test_part3_saerens_prior_shift_ranking_anchoring_and_cutoffs() -> None:
    """Saerens recent-8Q preserves exact ranking, anchors PDs/base-rate/tiers/thresholds, and validates cutoff."""
    test_start = date(2024, 1, 1)
    splits = _load_real_multimodal_splits(test_start)

    m_raw = train_distress_model(
        splits["train"],
        None,
        features=V2_PARSIMONIOUS_MULTIMODAL_FEATURES,
        min_unique_positive_issuers=2,
        prior_shift_calibration="none",
    )
    m_shifted = train_distress_model(
        splits["train"],
        None,
        features=V2_PARSIMONIOUS_MULTIMODAL_FEATURES,
        min_unique_positive_issuers=2,
        prior_shift_calibration="prior_adjusted_recent8q",
        calibration_cutoff=test_start,
    )

    assert m_raw.prior_shift_calibration == "none"
    assert m_raw.prior_shift_applied is False
    assert m_raw.prior_shift_target_prior is None

    assert m_shifted.prior_shift_calibration == "prior_adjusted_recent8q"
    assert m_shifted.prior_shift_applied is True
    assert m_shifted.prior_shift_target_prior is not None
    assert 0.0 < m_shifted.prior_shift_target_prior < 1.0
    assert m_shifted.prior_shift_recent_8q_window["quarters_count"] > 0

    # Fair 3-model comparison: all 3 calibrators receive identical prior shift anchors
    assert m_shifted.calibration_prevalence is not None
    for cal in (
        m_shifted.calibrated,
        m_shifted.calibrated_logit,
        m_shifted.calibrated_altman,
    ):
        assert cal is not None
        assert cal.prior_shift_source_prior == pytest.approx(
            m_shifted.calibration_prevalence, abs=1e-12
        )
        assert cal.prior_shift_target_prior == pytest.approx(
            m_shifted.prior_shift_target_prior, abs=1e-12
        )

    eval_raw = evaluate_distress_models(m_raw, splits["test"], n_bootstrap=0)
    eval_shifted = evaluate_distress_models(m_shifted, splits["test"], n_bootstrap=0)
    assert eval_raw["positive_count"] > 0
    for model_name in ("Baseline_1_AltmanZ", "Baseline_2_Logit", "XGBoost"):
        assert eval_raw["models"][model_name]["pr_auc"] is not None
        assert eval_shifted["models"][model_name]["pr_auc"] is not None
        assert (
            abs(
                float(eval_shifted["models"][model_name]["pr_auc"])
                - float(eval_raw["models"][model_name]["pr_auc"])
            )
            < 1e-12
        )
        assert (
            abs(
                float(eval_shifted["models"][model_name]["roc_auc"])
                - float(eval_raw["models"][model_name]["roc_auc"])
            )
            < 1e-12
        )

    # Scored PDs, market_base_rate, relative_risk_lift, cutoffs & thresholds
    sc_raw = score_distress_model(m_raw, splits["test"])
    sc_shifted = score_distress_model(m_shifted, splits["test"])
    p_raw = sc_raw["calibrated_distress_prob"].to_numpy()
    p_shifted = sc_shifted["calibrated_distress_prob"].to_numpy()
    expected_p_shifted = adjust_prior_shift_probabilities(
        p_raw,
        source_prior=float(m_raw.calibration_prevalence or m_raw.train_prevalence),
        target_prior=float(m_shifted.prior_shift_target_prior),
    )
    assert np.allclose(p_shifted, expected_p_shifted, rtol=1e-12, atol=1e-12)

    base_rates = sc_shifted["market_base_rate"].to_numpy()
    lifts = sc_shifted["relative_risk_lift"].to_numpy()
    assert np.allclose(base_rates, m_shifted.prior_shift_target_prior, atol=1e-12)
    assert np.allclose(
        lifts, p_shifted / m_shifted.prior_shift_target_prior, rtol=1e-12, atol=1e-12
    )
    if (
        abs(
            m_shifted.prior_shift_target_prior
            - float(m_raw.calibration_prevalence or 0.0)
        )
        > 1e-6
    ):
        assert m_shifted.risk_tier_cutoffs != m_raw.risk_tier_cutoffs
        assert m_shifted.f2_thresholds["XGBoost"] != m_raw.f2_thresholds["XGBoost"]

    # Auto-derived cutoff when calibration_cutoff is None also succeeds strictly PIT
    m_auto = train_distress_model(
        splits["train"],
        None,
        features=V2_PARSIMONIOUS_MULTIMODAL_FEATURES,
        min_unique_positive_issuers=2,
        prior_shift_calibration="prior_adjusted_recent8q",
        calibration_cutoff=None,
    )
    assert m_auto.prior_shift_applied is True
    assert m_auto.prior_shift_target_prior is not None

    # Fail-closed validation on invalid calibration_cutoff
    for bad_cutoff in (datetime(2025, 1, 1, 0, 0), "2025-01-01", 20250101):
        with pytest.raises(ContractViolationError):
            train_distress_model(
                splits["train"],
                None,
                features=V2_PARSIMONIOUS_MULTIMODAL_FEATURES,
                min_unique_positive_issuers=2,
                prior_shift_calibration="prior_adjusted_recent8q",
                calibration_cutoff=cast(Any, bad_cutoff),
            )


def test_part3_walk_forward_zero_double_shift_and_degenerate_fallback_and_legacy_pickle() -> (
    None
):
    """Walk-Forward never double-shifts diagnostics; degenerate recent-8Q falls back; legacy pickles work."""
    facts, issuers, regulatory, market_prices, leading_disclosures = (
        _load_real_multimodal_fixture()
    )
    wf_raw = run_expanding_walk_forward_evaluation(
        facts,
        issuers,
        as_of=_AS_OF,
        test_years=(2024, 2025),
        features=V2_PARSIMONIOUS_MULTIMODAL_FEATURES,
        require_exact_filing=True,
        statement_scope="CONSOLIDATED",
        taxonomy_version="VAS_TT200_2014",
        target_mode="REGULATORY_DISTRESS",
        regulatory_events=regulatory,
        min_unique_positive_issuers=2,
        n_bootstrap=20,
        seed=42,
        strict_years=False,
        market_prices=market_prices,
        leading_disclosure_events=leading_disclosures,
        prior_shift_calibration="none",
        return_pooled_scores=True,
    )
    wf_shifted = run_expanding_walk_forward_evaluation(
        facts,
        issuers,
        as_of=_AS_OF,
        test_years=(2024, 2025),
        features=V2_PARSIMONIOUS_MULTIMODAL_FEATURES,
        require_exact_filing=True,
        statement_scope="CONSOLIDATED",
        taxonomy_version="VAS_TT200_2014",
        target_mode="REGULATORY_DISTRESS",
        regulatory_events=regulatory,
        min_unique_positive_issuers=2,
        n_bootstrap=20,
        seed=42,
        strict_years=False,
        market_prices=market_prices,
        leading_disclosure_events=leading_disclosures,
        prior_shift_calibration="prior_adjusted_recent8q",
        return_pooled_scores=True,
    )

    assert wf_raw["prior_shift_calibration"] == "none"
    assert wf_shifted["prior_shift_calibration"] == "prior_adjusted_recent8q"
    assert wf_shifted["evaluated_years"] == wf_raw["evaluated_years"]
    assert len(wf_shifted["evaluated_years"]) >= 1

    # CRITICAL ANTI-DOUBLE-SHIFT PROOF:
    # 1. raw_platt diagnostics under prior_adjusted_recent8q stay bit-for-bit identical to wf_raw!
    raw_diag_from_none = wf_raw["pooled_prior_shift_calibration_diagnostics"]["XGBoost"]
    raw_diag_from_shifted = wf_shifted["pooled_prior_shift_calibration_diagnostics"][
        "XGBoost"
    ]
    assert raw_diag_from_shifted["ece_raw_platt"] == pytest.approx(
        raw_diag_from_none["ece_raw_platt"], abs=1e-12
    )
    assert raw_diag_from_shifted["brier_raw_platt"] == pytest.approx(
        raw_diag_from_none["brier_raw_platt"], abs=1e-12
    )
    # 2. sld_em starts from unshifted raw Platt, so matches wf_raw bit-for-bit!
    assert raw_diag_from_shifted["ece_sld_em"] == pytest.approx(
        raw_diag_from_none["ece_sld_em"], abs=1e-12
    )
    assert raw_diag_from_shifted["brier_sld_em"] == pytest.approx(
        raw_diag_from_none["brier_sld_em"], abs=1e-12
    )
    # 3. prior_adjusted_recent8q diagnostic equals served XGBoost pooled probabilities bit-for-bit (ZERO double shift!)
    served_point = wf_shifted["pooled_oos_cluster_bootstrap"]["XGBoost"]["point"]
    assert raw_diag_from_shifted["brier_prior_adjusted_recent8q"] == pytest.approx(
        served_point["brier_score"], abs=1e-12
    )
    assert raw_diag_from_shifted["bss_prior_adjusted_recent8q"] == pytest.approx(
        served_point["brier_skill_score"], abs=1e-12
    )
    served_y = np.asarray(wf_shifted["pooled_oos_y"], dtype=np.int8)
    served_xgb = np.asarray(
        wf_shifted["pooled_oos_scores"]["XGBoost"], dtype=np.float64
    )
    served_ece = compute_calibration_ece(served_y, served_xgb)
    assert raw_diag_from_shifted["ece_prior_adjusted_recent8q"] == pytest.approx(
        served_ece["ece_uniform"], abs=1e-12
    )

    # Degenerate recent-8Q window (0% positives in the most recent 8 quarters of train)
    splits = _load_real_multimodal_splits(date(2024, 1, 1))
    tr_df = splits["train"]
    distinct_q = sorted(
        tr_df.select(
            (
                pl.col("period_end_date").dt.year().cast(pl.Int32) * 4
                + (pl.col("period_end_date").dt.month().cast(pl.Int32) - 1) // 3
            ).alias("_q")
        )["_q"]
        .unique()
        .to_list()
    )
    last_8q = set(distinct_q[-8:])
    tr_degen = tr_df.with_columns(
        pl.when(
            (
                pl.col("period_end_date").dt.year().cast(pl.Int32) * 4
                + (pl.col("period_end_date").dt.month().cast(pl.Int32) - 1) // 3
            ).is_in(list(last_8q))
        )
        .then(pl.lit(0, dtype=tr_df.schema["distress_target"]))
        .otherwise(pl.col("distress_target"))
        .alias("distress_target")
    )
    m_degen_raw = train_distress_model(
        tr_degen,
        None,
        features=V2_PARSIMONIOUS_MULTIMODAL_FEATURES,
        min_unique_positive_issuers=2,
        prior_shift_calibration="none",
    )
    m_degen_shifted = train_distress_model(
        tr_degen,
        None,
        features=V2_PARSIMONIOUS_MULTIMODAL_FEATURES,
        min_unique_positive_issuers=2,
        prior_shift_calibration="prior_adjusted_recent8q",
        calibration_cutoff=date(2024, 1, 1),
    )
    assert m_degen_shifted.prior_shift_calibration == "prior_adjusted_recent8q"
    assert m_degen_shifted.prior_shift_applied is False
    assert m_degen_shifted.prior_shift_target_prior is None
    assert m_degen_shifted.prior_shift_recent_8q_window["positive_count"] == 0
    assert np.allclose(
        score_distress_model(m_degen_shifted, splits["test"])[
            "calibrated_distress_prob"
        ].to_numpy(),
        score_distress_model(m_degen_raw, splits["test"])[
            "calibrated_distress_prob"
        ].to_numpy(),
        rtol=1e-12,
        atol=1e-12,
    )

    # Legacy pickle compatibility for MarginPlattCalibrator (missing prior_shift_* attrs)
    cal = MarginPlattCalibrator(None).fit_margins(
        np.array([-2.0, -1.0, -0.5, 0.5, 1.0, 2.0], dtype=np.float64),
        np.array([0, 0, 0, 1, 1, 1], dtype=np.int8),
    )
    del cal.prior_shift_source_prior
    del cal.prior_shift_target_prior
    unpickled_cal = pickle.loads(pickle.dumps(cal))
    assert not hasattr(unpickled_cal, "prior_shift_source_prior")
    preds = unpickled_cal.predict_margin_proba(np.array([-1.0, 1.0], dtype=np.float64))
    assert preds.shape == (2, 2)
    assert np.all(np.isfinite(preds))
    assert np.allclose(preds.sum(axis=1), 1.0)


# ---------------------------------------------------------------------------
# Part 4: Multimodal Attachment, Serving, ModelCardResponse & DBSP Parity
# ---------------------------------------------------------------------------


def test_part4_attach_multimodal_fail_closed_guards() -> None:
    """attach_multimodal_features_for_serving fails closed when market_prices or leading_disclosure_events is missing."""
    facts, issuers, _, market_prices, leading_disclosures = (
        _load_real_multimodal_fixture()
    )
    periods = prepare_periods(facts, issuers, as_of=_AS_OF, include_ml_inputs=True)
    classical = add_classical_scores(calculate_ratios(periods))
    eligible = attach_pit_sector_z_features(
        classical.filter(
            (pl.col("statement_scope") == "CONSOLIDATED")
            & (pl.col("period_type") == "QUARTER")
        ),
        mode="PIT_REGIME_SYMMETRIC",
    )

    # Base / sector_adjusted require neither market_prices nor leading_disclosure_events
    unchanged = attach_multimodal_features_for_serving(
        eligible,
        facts=facts,
        as_of=_AS_OF,
        features=SECTOR_ADJUSTED_FEATURES,
        market_prices=None,
        leading_disclosure_events=None,
    )
    assert unchanged.width == eligible.width

    # V2 multimodal fails closed without market_prices
    with pytest.raises(ContractViolationError):
        attach_multimodal_features_for_serving(
            eligible,
            facts=facts,
            as_of=_AS_OF,
            features=V2_PARSIMONIOUS_MULTIMODAL_FEATURES,
            market_prices=None,
            leading_disclosure_events=leading_disclosures,
        )

    # V2 multimodal fails closed without leading_disclosure_events
    with pytest.raises(ContractViolationError):
        attach_multimodal_features_for_serving(
            eligible,
            facts=facts,
            as_of=_AS_OF,
            features=V2_PARSIMONIOUS_MULTIMODAL_FEATURES,
            market_prices=market_prices,
            leading_disclosure_events=None,
        )

    # With both supplied, attaches all 28 features cleanly
    enriched = attach_multimodal_features_for_serving(
        eligible,
        facts=facts,
        as_of=_AS_OF,
        features=V2_PARSIMONIOUS_MULTIMODAL_FEATURES,
        market_prices=market_prices,
        leading_disclosure_events=leading_disclosures,
    )
    assert set(V2_PARSIMONIOUS_MULTIMODAL_FEATURES).issubset(enriched.columns)


def test_part4_build_ml_artifacts_and_incremental_dbsp_parity_28feat(
    tmp_path: Path,
) -> None:
    """End-to-end build_ml_artifacts, ModelCardResponse, and DBSP retrain -> incremental_score parity."""
    facts, issuers, regulatory, market_prices, leading_disclosures = (
        _load_real_multimodal_fixture()
    )

    # 1. Direct build_ml_artifacts with 28 features + Saerens recent-8Q
    artifacts = build_ml_artifacts(
        facts,
        issuers,
        as_of=_AS_OF,
        validation_start=None,
        test_start=date(2025, 1, 1),
        approved_target=True,
        require_exact_filing=True,
        feature_set="v2_parsimonious_multimodal",
        prior_shift_calibration="prior_adjusted_recent8q",
        target_mode="REGULATORY_DISTRESS",
        regulatory_events=regulatory,
        market_prices=market_prices,
        leading_disclosure_events=leading_disclosures,
        min_unique_positive_issuers=2,
        include_model_card=True,
        walk_forward_n_bootstrap=20,
    )
    assert artifacts.model_card is not None
    assert artifacts.model_card["feature_set"] == "v2_parsimonious_multimodal"
    assert artifacts.model_card["feature_count"] == 28
    assert artifacts.model_card["prior_shift_calibration"] == "prior_adjusted_recent8q"
    assert artifacts.model_card["prior_shift_applied"] is True
    assert artifacts.model_card["prior_shift_target_prior"] is not None
    validated_card = ModelCardResponse(snapshot_id="snap_t61", **artifacts.model_card)
    assert validated_card.feature_count == 28
    assert validated_card.prior_shift_calibration == "prior_adjusted_recent8q"
    assert validated_card.prior_shift_applied is True

    # 2. MLTransformConfig validation & hashing include prior_shift_calibration & leading_disclosure_events
    cfg_base = MLTransformConfig(
        enabled=True,
        mode="retrain",
        approved_target=True,
        require_exact_filing=True,
        test_start=date(2025, 1, 1),
        feature_set="v2_parsimonious_multimodal",
        prior_shift_calibration="none",
        target_mode="REGULATORY_DISTRESS",
        regulatory_events=regulatory,
        leading_disclosure_events=leading_disclosures,
        min_unique_positive_issuers=2,
    )
    cfg_shifted = MLTransformConfig(
        enabled=True,
        mode="retrain",
        approved_target=True,
        require_exact_filing=True,
        test_start=date(2025, 1, 1),
        feature_set="v2_parsimonious_multimodal",
        prior_shift_calibration="prior_adjusted_recent8q",
        target_mode="REGULATORY_DISTRESS",
        regulatory_events=regulatory,
        leading_disclosure_events=leading_disclosures,
        min_unique_positive_issuers=2,
    )
    _validate_ml_config(cfg_base)
    _validate_ml_config(cfg_shifted)
    assert _hash_ml_config(cfg_base) != _hash_ml_config(cfg_shifted)

    # 3. DBSP Retrain -> Incremental Score on a single dirty issuer (bit-for-bit parity vs full bundle score!)
    data_root = tmp_path / "data"
    model_dir = data_root / "metadata" / "ml_models"
    state_path = data_root / "metadata" / TRANSFORM_STATE_FILENAME

    retrain_bundle = run_incremental_analytics_transform(
        facts,
        issuers,
        as_of=_AS_OF,
        run_id="t61_retrain_001",
        state_path=state_path,
        ml_config=MLTransformConfig(
            enabled=True,
            mode="retrain",
            model_artifact_dir=model_dir,
            approved_target=True,
            require_exact_filing=True,
            validation_start=None,
            test_start=date(2025, 1, 1),
            feature_set="v2_parsimonious_multimodal",
            prior_shift_calibration="prior_adjusted_recent8q",
            target_mode="REGULATORY_DISTRESS",
            regulatory_events=regulatory,
            leading_disclosure_events=leading_disclosures,
            min_unique_positive_issuers=2,
        ),
        market_prices=market_prices,
        persist_state=True,
    )
    assert retrain_bundle.ml_artifact_payload is not None
    assert (
        retrain_bundle.ml_artifact_payload.feature_set == "v2_parsimonious_multimodal"
    )
    assert (
        retrain_bundle.ml_artifact_payload.prior_shift_calibration
        == "prior_adjusted_recent8q"
    )
    write_ml_artifact_bundle(model_dir, retrain_bundle.ml_artifact_payload)
    write_transform_state(
        state_path, retrain_bundle.next_transform_state, snapshot_id="snap_1"
    )
    reloaded = load_ml_artifact_bundle(model_dir)
    assert reloaded is not None
    assert isinstance(reloaded, PersistedMLArtifactBundle)
    assert reloaded.feature_set == "v2_parsimonious_multimodal"

    # Perturb 1 metric on 1 dirty issuer ("FPT") in a live quarter (>= 2025-01-01)
    dirty_ticker = "FPT"
    modified_facts = facts.with_columns(
        pl.when(
            (pl.col("issuer_id") == dirty_ticker)
            & (pl.col("period_end_date") >= date(2025, 1, 1))
            & (pl.col("metric_id") == "IS_NET_REVENUE")
        )
        .then(pl.col("value") * 0.95)
        .otherwise(pl.col("value"))
        .alias("value")
    )

    inc_bundle = run_incremental_analytics_transform(
        modified_facts,
        issuers,
        as_of=_AS_OF,
        run_id="t61_inc_002",
        previous_ratios=retrain_bundle.financial_ratios,
        previous_benchmarks=retrain_bundle.industry_benchmarks,
        previous_red_flags=retrain_bundle.accounting_red_flags,
        previous_ml_scores=retrain_bundle.ml_scores,
        previous_model_card_meta=retrain_bundle.model_card_meta,
        previous_state=retrain_bundle.next_transform_state,
        previous_snapshot_id=None,
        ml_config=MLTransformConfig(
            enabled=False,
            mode="incremental_score",
            model_artifact_dir=model_dir,
        ),
        market_prices=market_prices,
        leading_disclosure_events=leading_disclosures,
    )
    assert inc_bundle.diff.full_rebuild is False
    assert inc_bundle.diff.dirty_issuers == (dirty_ticker,)

    # Full bundle score (no previous_state -> full rebuild scored with the EXACT same persisted bundle)
    full_bundle = run_incremental_analytics_transform(
        modified_facts,
        issuers,
        as_of=_AS_OF,
        run_id="t61_full_003",
        previous_state=None,
        ml_config=MLTransformConfig(
            enabled=False,
            mode="incremental_score",
            model_artifact_dir=model_dir,
        ),
        market_prices=market_prices,
        leading_disclosure_events=leading_disclosures,
    )
    assert full_bundle.diff.full_rebuild is True

    inc_live = inc_bundle.ml_scores.filter(
        (pl.col("issuer_id") == dirty_ticker)
        & (pl.col("period_type") == "QUARTER")
        & (pl.col("period_end_date") >= date(2025, 1, 1))
        & pl.col("calibrated_distress_prob").is_not_null()
    ).sort(list(ML_SCORES_KEY))
    full_live = full_bundle.ml_scores.filter(
        (pl.col("issuer_id") == dirty_ticker)
        & (pl.col("period_type") == "QUARTER")
        & (pl.col("period_end_date") >= date(2025, 1, 1))
        & pl.col("calibrated_distress_prob").is_not_null()
    ).sort(list(ML_SCORES_KEY))

    assert inc_live.height > 0
    assert inc_live.height == full_live.height
    assert np.allclose(
        inc_live["calibrated_distress_prob"].to_numpy(),
        full_live["calibrated_distress_prob"].to_numpy(),
        rtol=1e-12,
        atol=1e-12,
    )
    assert np.allclose(
        inc_live["market_base_rate"].to_numpy(),
        full_live["market_base_rate"].to_numpy(),
        rtol=1e-12,
        atol=1e-12,
    )
    assert np.allclose(
        inc_live["relative_risk_lift"].to_numpy(),
        full_live["relative_risk_lift"].to_numpy(),
        rtol=1e-12,
        atol=1e-12,
    )
    assert inc_live["risk_tier"].to_list() == full_live["risk_tier"].to_list()
    assert (
        inc_live["shap_top_drivers_json"].to_list()
        == full_live["shap_top_drivers_json"].to_list()
    )


def test_part4_orchestration_and_pipeline_auto_load_leading_disclosures(
    tmp_path: Path,
) -> None:
    """Dagster assets and CLI AnalyticsHandler auto-load leading_disclosure_events_685.parquet."""
    _, _, _, _, leading_disclosures = _load_real_multimodal_fixture()
    data_root = tmp_path / "data"
    reg_dir = data_root / "regulatory_ledger"
    reg_dir.mkdir(parents=True, exist_ok=True)
    lde_path = reg_dir / "leading_disclosure_events_685.parquet"
    leading_disclosures.write_parquet(lde_path)

    loaded = _load_optional_leading_disclosure_events_from_data_root(data_root)
    assert loaded is not None
    assert loaded.height == leading_disclosures.height

    paths = FinIntelPathsResource(
        project_root=str(tmp_path),
        data_root=str(data_root),
        config_dir=str(tmp_path / "config"),
    )
    cfg = _resolve_ml_config(
        PublishMartsConfig(
            ml_enabled=False,
            ml_mode="incremental_score",
            ml_feature_set="v2_parsimonious_multimodal",
            ml_prior_shift_calibration="prior_adjusted_recent8q",
        ),
        paths=paths,
    )
    assert cfg.feature_set == "v2_parsimonious_multimodal"
    assert cfg.prior_shift_calibration == "prior_adjusted_recent8q"
    assert cfg.leading_disclosure_events is not None
    assert cfg.leading_disclosure_events.height == leading_disclosures.height

    state = StateStore(data_root=data_root)
    handler = AnalyticsHandler(
        state=state,
        config_dir=tmp_path / "config",
        settings={
            "ml": {
                "enabled": True,
                "approved_target": True,
                "test_start": "2025-01-01",
                "feature_set": "v2_parsimonious_multimodal",
                "prior_shift_calibration": "prior_adjusted_recent8q",
                "target_mode": "FUNDAMENTAL_DISTRESS",
            }
        },
    )
    ml_cfg = handler._build_ml_config()
    assert ml_cfg.feature_set == "v2_parsimonious_multimodal"
    assert ml_cfg.prior_shift_calibration == "prior_adjusted_recent8q"


# ---------------------------------------------------------------------------
# Part 5: scripts/run_ml_eval_685.py CLI & publish_production_685_snapshot
# ---------------------------------------------------------------------------


def test_part5_eval_script_cli_and_publish_28feat(tmp_path: Path) -> None:
    """CLI parses new flags cleanly and publish_production_685_snapshot promotes 28-feature champion."""
    import scripts.run_ml_eval_685 as eval_mod

    default_args = eval_mod._parse_args([])
    assert default_args.serving_feature_set == "sector_adjusted"
    assert default_args.prior_shift_calibration == "none"
    assert default_args.publish_only is False

    custom_args = eval_mod._parse_args(
        [
            "--serving-feature-set",
            "v2_parsimonious_multimodal",
            "--prior-shift-calibration",
            "prior_adjusted_recent8q",
            "--publish-only",
            "--skip-publish",
        ]
    )
    assert custom_args.serving_feature_set == "v2_parsimonious_multimodal"
    assert custom_args.prior_shift_calibration == "prior_adjusted_recent8q"
    assert custom_args.publish_only is True
    assert custom_args.skip_publish is True

    with pytest.raises(SystemExit):
        eval_mod._parse_args(["--serving-feature-set", "invalid_set"])
    with pytest.raises(SystemExit):
        eval_mod._parse_args(["--prior-shift-calibration", "sld_em"])

    facts, issuers, regulatory, market_prices, leading_disclosures = (
        _load_real_multimodal_fixture()
    )
    px_path = tmp_path / "market_prices.parquet"
    market_prices.write_parquet(px_path)
    publish_root = tmp_path / "published_685"

    pub_info = eval_mod.publish_production_685_snapshot(
        facts=facts,
        issuers=issuers,
        regulatory_events=regulatory,
        market_prices_path=px_path,
        publish_root=publish_root,
        as_of=_AS_OF,
        run_id="t61_pub_28feat_001",
        n_bootstrap=20,
        leading_disclosure_events=leading_disclosures,
        feature_set="v2_parsimonious_multimodal",
        prior_shift_calibration="prior_adjusted_recent8q",
    )
    assert pub_info["served_model_card_features"] == 28
    assert pub_info["serving_feature_set"] == "v2_parsimonious_multimodal"
    assert pub_info["prior_shift_calibration"] == "prior_adjusted_recent8q"
    assert pub_info["prior_shift_applied"] is True
    assert (
        publish_root / "regulatory_ledger" / "leading_disclosure_events_685.parquet"
    ).is_file()

    psi_path = (
        publish_root
        / "metadata"
        / "ml_runs"
        / "t61_pub_28feat_001"
        / "train_vs_test_23feat_psi.json"
    )
    psi_payload = json.loads(psi_path.read_text(encoding="utf-8"))
    assert psi_payload["feature_count"] == 28

    reloaded_bundle = load_ml_artifact_bundle(publish_root / "metadata" / "ml_models")
    assert reloaded_bundle is not None
    assert reloaded_bundle.feature_set == "v2_parsimonious_multimodal"
    assert reloaded_bundle.prior_shift_calibration == "prior_adjusted_recent8q"
    assert (
        publish_root / "metadata" / "ml_runs" / "t61_pub_28feat_001" / "model_card.json"
    ).is_file()
    assert (
        publish_root
        / "metadata"
        / "ml_runs"
        / "t61_pub_28feat_001"
        / "walk_forward_exact.json"
    ).is_file()

    # Fix Round 2: pit_valuation_mart is preserved in DuckLake snapshot & non-empty on read-back
    pub_repo = ParquetRepository(data_root=publish_root, backend="ducklake")
    pit_val_df = pub_repo.read_table(PIT_VALUATION_MART_TABLE)
    assert pit_val_df.height > 0
    assert pub_info["pit_valuation_mart_rows"] == pit_val_df.height


# ---------------------------------------------------------------------------
# Fix Round 1 Regression & Mutation-Killer Tests (F1-F8)
# ---------------------------------------------------------------------------


def test_f1_base23_invariance_with_market_prices_and_upfront_fail_closed_guards() -> (
    None
):
    """F1: Base-23 stays bit-for-bit invariant when market_prices is passed; missing multimodal inputs fail closed upfront."""
    facts, issuers, regulatory, market_prices, leading_disclosures = (
        _load_real_multimodal_fixture()
    )

    # 1. Unified gating helper returns None for unrequested groups and fails closed on missing inputs
    mp_gated, lde_gated, need_for = resolve_multimodal_inputs_for_features(
        SECTOR_ADJUSTED_FEATURES,
        market_prices=market_prices,
        leading_disclosure_events=leading_disclosures,
    )
    assert mp_gated is None
    assert lde_gated is None
    assert need_for is False

    mp_base, lde_base, need_for_base = resolve_multimodal_inputs_for_features(
        BASE_FEATURES,
        market_prices=market_prices,
        leading_disclosure_events=leading_disclosures,
    )
    assert mp_base is None
    assert lde_base is None
    assert need_for_base is False

    mp_v2, lde_v2, need_for_v2 = resolve_multimodal_inputs_for_features(
        V2_PARSIMONIOUS_MULTIMODAL_FEATURES,
        market_prices=market_prices,
        leading_disclosure_events=leading_disclosures,
    )
    assert mp_v2 is market_prices
    assert lde_v2 is leading_disclosures
    assert need_for_v2 is True

    with pytest.raises(ContractViolationError):
        resolve_multimodal_inputs_for_features(
            V2_PARSIMONIOUS_MULTIMODAL_FEATURES,
            market_prices=None,
            leading_disclosure_events=leading_disclosures,
        )
    with pytest.raises(ContractViolationError):
        resolve_multimodal_inputs_for_features(
            V2_PARSIMONIOUS_MULTIMODAL_FEATURES,
            market_prices=market_prices,
            leading_disclosure_events=None,
        )

    # 2. C1: Base-23 build_ml_artifacts with market_prices matches market_prices=None bit-for-bit
    art_no_px = build_ml_artifacts(
        facts,
        issuers,
        as_of=_AS_OF,
        validation_start=None,
        test_start=date(2025, 1, 1),
        approved_target=True,
        require_exact_filing=True,
        feature_set="sector_adjusted",
        prior_shift_calibration="none",
        target_mode="REGULATORY_DISTRESS",
        regulatory_events=regulatory,
        market_prices=None,
        leading_disclosure_events=None,
        min_unique_positive_issuers=2,
        include_model_card=False,
    )
    art_with_px = build_ml_artifacts(
        facts,
        issuers,
        as_of=_AS_OF,
        validation_start=None,
        test_start=date(2025, 1, 1),
        approved_target=True,
        require_exact_filing=True,
        feature_set="sector_adjusted",
        prior_shift_calibration="none",
        target_mode="REGULATORY_DISTRESS",
        regulatory_events=regulatory,
        market_prices=market_prices,
        leading_disclosure_events=leading_disclosures,
        min_unique_positive_issuers=2,
        include_model_card=False,
    )
    assert art_with_px.evaluation_report["platt_slope"] == pytest.approx(
        art_no_px.evaluation_report["platt_slope"], abs=1e-12
    )
    assert art_with_px.evaluation_report["platt_intercept"] == pytest.approx(
        art_no_px.evaluation_report["platt_intercept"], abs=1e-12
    )
    assert (
        art_with_px.evaluation_report["risk_tier_cutoffs"]
        == (art_no_px.evaluation_report["risk_tier_cutoffs"])
    )
    s_no_px = art_no_px.scores_table.filter(
        pl.col("calibrated_distress_prob").is_not_null()
    ).sort(list(ML_SCORES_KEY))
    s_with_px = art_with_px.scores_table.filter(
        pl.col("calibrated_distress_prob").is_not_null()
    ).sort(list(ML_SCORES_KEY))
    assert s_with_px.height == s_no_px.height
    assert np.allclose(
        s_with_px["calibrated_distress_prob"].to_numpy(),
        s_no_px["calibrated_distress_prob"].to_numpy(),
        rtol=1e-12,
        atol=1e-12,
    )

    # 3. I1/I4 (Ruling R14): Upfront fail-closed guards across WF(strict_years=False),
    #    build_ml_artifacts, score_and_explain_with_pit_roles, and build_model_card_payload
    with pytest.raises(ContractViolationError):
        run_expanding_walk_forward_evaluation(
            facts,
            issuers,
            as_of=_AS_OF,
            test_years=(2024, 2025),
            features=V2_PARSIMONIOUS_MULTIMODAL_FEATURES,
            require_exact_filing=True,
            statement_scope="CONSOLIDATED",
            taxonomy_version="VAS_TT200_2014",
            target_mode="REGULATORY_DISTRESS",
            regulatory_events=regulatory,
            min_unique_positive_issuers=2,
            n_bootstrap=10,
            strict_years=False,
            market_prices=None,
            leading_disclosure_events=leading_disclosures,
        )
    with pytest.raises(ContractViolationError):
        run_expanding_walk_forward_evaluation(
            facts,
            issuers,
            as_of=_AS_OF,
            test_years=(2024, 2025),
            features=V2_PARSIMONIOUS_MULTIMODAL_FEATURES,
            require_exact_filing=True,
            statement_scope="CONSOLIDATED",
            taxonomy_version="VAS_TT200_2014",
            target_mode="REGULATORY_DISTRESS",
            regulatory_events=regulatory,
            min_unique_positive_issuers=2,
            n_bootstrap=10,
            strict_years=False,
            market_prices=market_prices,
            leading_disclosure_events=None,
        )
    with pytest.raises(ContractViolationError):
        build_ml_artifacts(
            facts,
            issuers,
            as_of=_AS_OF,
            validation_start=None,
            test_start=date(2025, 1, 1),
            approved_target=True,
            require_exact_filing=True,
            feature_set="v2_parsimonious_multimodal",
            target_mode="REGULATORY_DISTRESS",
            regulatory_events=regulatory,
            market_prices=None,
            leading_disclosure_events=leading_disclosures,
            min_unique_positive_issuers=2,
            include_model_card=False,
        )

    splits_v2 = _load_real_multimodal_splits(date(2024, 1, 1))
    trained_v2 = train_distress_model(
        splits_v2["train"],
        None,
        features=V2_PARSIMONIOUS_MULTIMODAL_FEATURES,
        min_unique_positive_issuers=2,
    )
    periods = prepare_periods(facts, issuers, as_of=_AS_OF, include_ml_inputs=True)
    ratios = calculate_ratios(periods)
    classical = add_classical_scores(ratios)
    eligible = attach_pit_sector_z_features(
        classical.filter(
            (pl.col("statement_scope") == "CONSOLIDATED")
            & (pl.col("period_type") == "QUARTER")
        ),
        mode="PIT_REGIME_SYMMETRIC",
    )
    eligible_v2 = attach_multimodal_features_for_serving(
        eligible,
        facts=facts,
        as_of=_AS_OF,
        features=V2_PARSIMONIOUS_MULTIMODAL_FEATURES,
        market_prices=market_prices,
        leading_disclosure_events=leading_disclosures,
    )
    with pytest.raises(ContractViolationError):
        score_and_explain_with_pit_roles(
            training=trained_v2,
            eligible=eligible_v2,
            facts=facts,
            issuers=issuers,
            classical_as_of=classical,
            peer_medians=pl.DataFrame(),
            as_of=_AS_OF,
            test_start=date(2025, 1, 1),
            selected_features=V2_PARSIMONIOUS_MULTIMODAL_FEATURES,
            statement_scope="CONSOLIDATED",
            taxonomy_version="VAS_TT200_2014",
            target_mode="REGULATORY_DISTRESS",
            peer_standardization_mode="PIT_REGIME_SYMMETRIC",
            require_exact_filing=True,
            regulatory_events=regulatory,
            min_unique_positive_issuers=2,
            market_prices=market_prices,
            leading_disclosure_events=None,
        )
    with pytest.raises(ContractViolationError):
        build_model_card_payload(
            training=trained_v2,
            evaluation_report=art_no_px.evaluation_report,
            facts=facts,
            issuers=issuers,
            eligible_scored_quarters=eligible_v2,
            scores_table=art_no_px.scores_table,
            as_of=_AS_OF,
            run_id="t61_fail_closed_mc",
            feature_set="v2_parsimonious_multimodal",
            selected_features=V2_PARSIMONIOUS_MULTIMODAL_FEATURES,
            statement_scope="CONSOLIDATED",
            taxonomy_version="VAS_TT200_2014",
            target_mode="REGULATORY_DISTRESS",
            peer_standardization_mode="PIT_REGIME_SYMMETRIC",
            require_exact_filing=True,
            reference_frame=splits_v2["test"],
            regulatory_events=regulatory,
            market_prices=None,
            leading_disclosure_events=leading_disclosures,
        )

    # 4. B-M2: Post-merton_dtd AND post-dtd_flag order guard in attach_multimodal_features_for_serving
    for sentinel_col in ("merton_dtd", "equity_volatility_1y", "naive_edf", "dtd_flag"):
        poisoned = eligible.with_columns(
            pl.lit(1.0 if sentinel_col != "dtd_flag" else "OK").alias(sentinel_col)
        )
        with pytest.raises(ContractViolationError, match="canonical order"):
            attach_multimodal_features_for_serving(
                poisoned,
                facts=facts,
                as_of=_AS_OF,
                features=V2_PARSIMONIOUS_MULTIMODAL_FEATURES,
                market_prices=market_prices,
                leading_disclosure_events=leading_disclosures,
            )


def test_f2_dbsp_incremental_score_artifact_swap_disclosure_and_eod_price_parity(
    tmp_path: Path,
) -> None:
    """F2 (C2): incremental_score stays DBSP-identical under artifact promotion, new disclosures, and EOD price edits."""
    facts, issuers, regulatory, market_prices, leading_disclosures = (
        _load_real_multimodal_fixture()
    )
    model_dir = tmp_path / "ml_models"

    # Step A: Retrain Base-23 (sector_adjusted, prior_shift=none)
    base_bundle = run_incremental_analytics_transform(
        facts,
        issuers,
        as_of=_AS_OF,
        run_id="t61_c2_base23",
        ml_config=MLTransformConfig(
            enabled=True,
            mode="retrain",
            model_artifact_dir=model_dir,
            approved_target=True,
            require_exact_filing=True,
            test_start=date(2025, 1, 1),
            feature_set="sector_adjusted",
            prior_shift_calibration="none",
            target_mode="REGULATORY_DISTRESS",
            regulatory_events=regulatory,
            min_unique_positive_issuers=2,
        ),
        market_prices=market_prices,
    )
    assert base_bundle.ml_artifact_payload is not None
    assert base_bundle.next_transform_state.get("ml_artifact_sha256") == (
        base_bundle.ml_artifact_payload.artifact_sha256
    )
    assert base_bundle.next_transform_state.get("ml_trained_run_id") == "t61_c2_base23"

    # Step B: Promote model_artifact_dir to V2-28 (same MODEL_VERSION, different artifact_sha256/run_id)
    v2_bundle = run_incremental_analytics_transform(
        facts,
        issuers,
        as_of=_AS_OF,
        run_id="t61_c2_v2_28",
        ml_config=MLTransformConfig(
            enabled=True,
            mode="retrain",
            model_artifact_dir=model_dir,
            approved_target=True,
            require_exact_filing=True,
            test_start=date(2025, 1, 1),
            feature_set="v2_parsimonious_multimodal",
            prior_shift_calibration="prior_adjusted_recent8q",
            target_mode="REGULATORY_DISTRESS",
            regulatory_events=regulatory,
            leading_disclosure_events=leading_disclosures,
            min_unique_positive_issuers=2,
        ),
        market_prices=market_prices,
    )
    assert v2_bundle.ml_artifact_payload is not None
    write_ml_artifact_bundle(model_dir, v2_bundle.ml_artifact_payload)

    # Full V2-28 bundle reference score (no previous_state)
    full_v2_ref = run_incremental_analytics_transform(
        facts,
        issuers,
        as_of=_AS_OF,
        run_id="t61_c2_full_v2_ref",
        previous_state=None,
        ml_config=MLTransformConfig(
            enabled=False,
            mode="incremental_score",
            model_artifact_dir=model_dir,
        ),
        market_prices=market_prices,
        leading_disclosure_events=leading_disclosures,
    )

    # C2.1: incremental_score starting from Base-23 state with unchanged facts (dirty_issuers == ())
    # MUST NOT rebuild Layer 4A, MUST rescore full ML universe with promoted V2-28 bundle,
    # and MUST NOT retain old Base-23 OUT_OF_SAMPLE_WALK_FORWARD rows!
    promoted_inc = run_incremental_analytics_transform(
        facts,
        issuers,
        as_of=_AS_OF,
        run_id="t61_c2_inc_after_promo",
        previous_ratios=base_bundle.financial_ratios,
        previous_benchmarks=base_bundle.industry_benchmarks,
        previous_red_flags=base_bundle.accounting_red_flags,
        previous_ml_scores=base_bundle.ml_scores,
        previous_model_card_meta=base_bundle.model_card_meta,
        previous_state=base_bundle.next_transform_state,
        ml_config=MLTransformConfig(
            enabled=False,
            mode="incremental_score",
            model_artifact_dir=model_dir,
        ),
        market_prices=market_prices,
        leading_disclosure_events=leading_disclosures,
    )
    assert promoted_inc.diff.full_rebuild is False
    assert promoted_inc.diff.dirty_issuers == ()
    promo_scored = promoted_inc.ml_scores.filter(
        pl.col("calibrated_distress_prob").is_not_null()
    ).sort(list(ML_SCORES_KEY))
    ref_scored = full_v2_ref.ml_scores.filter(
        pl.col("calibrated_distress_prob").is_not_null()
    ).sort(list(ML_SCORES_KEY))
    assert promo_scored.height == ref_scored.height
    assert set(promo_scored["run_id"].unique().to_list()) == {"t61_c2_v2_28"}
    assert np.allclose(
        promo_scored["calibrated_distress_prob"].to_numpy(),
        ref_scored["calibrated_distress_prob"].to_numpy(),
        rtol=1e-12,
        atol=1e-12,
    )
    assert np.allclose(
        promo_scored["market_base_rate"].to_numpy(),
        ref_scored["market_base_rate"].to_numpy(),
        rtol=1e-12,
        atol=1e-12,
    )

    # C2.2: New leading_disclosure_events for 1 issuer ("FPT") with unchanged facts/prices
    new_lde_row = leading_disclosures.head(1).with_columns(
        pl.lit("FPT", dtype=pl.String).alias("issuer_id"),
        pl.lit("FPT", dtype=pl.String).alias("ticker"),
        pl.lit(date(2025, 2, 15), dtype=pl.Date).alias("event_date"),
        pl.lit("https://iq.vietcap.com.vn/news/t61-test-ext", dtype=pl.String).alias(
            "source_url"
        ),
        pl.lit("a" * 64, dtype=pl.String).alias("payload_sha256"),
        pl.lit("Gia han nop BCTC kiem toan", dtype=pl.String).alias("raw_headline"),
    )
    updated_lde = pl.concat([leading_disclosures, new_lde_row], how="vertical")
    inc_lde = run_incremental_analytics_transform(
        facts,
        issuers,
        as_of=_AS_OF,
        run_id="t61_c2_inc_lde",
        previous_ratios=promoted_inc.financial_ratios,
        previous_benchmarks=promoted_inc.industry_benchmarks,
        previous_red_flags=promoted_inc.accounting_red_flags,
        previous_ml_scores=promoted_inc.ml_scores,
        previous_model_card_meta=promoted_inc.model_card_meta,
        previous_state=promoted_inc.next_transform_state,
        ml_config=MLTransformConfig(
            enabled=False,
            mode="incremental_score",
            model_artifact_dir=model_dir,
        ),
        market_prices=market_prices,
        leading_disclosure_events=updated_lde,
    )
    full_lde = run_incremental_analytics_transform(
        facts,
        issuers,
        as_of=_AS_OF,
        run_id="t61_c2_full_lde",
        previous_state=None,
        ml_config=MLTransformConfig(
            enabled=False,
            mode="incremental_score",
            model_artifact_dir=model_dir,
        ),
        market_prices=market_prices,
        leading_disclosure_events=updated_lde,
    )
    assert inc_lde.diff.full_rebuild is False
    assert inc_lde.diff.dirty_issuers == ()
    assert inc_lde.ml_run_manifest is not None
    assert inc_lde.ml_run_manifest["scored_issuers"] == ["FPT"]
    inc_lde_fpt = inc_lde.ml_scores.filter(
        (pl.col("issuer_id") == "FPT")
        & pl.col("calibrated_distress_prob").is_not_null()
    ).sort(list(ML_SCORES_KEY))
    full_lde_fpt = full_lde.ml_scores.filter(
        (pl.col("issuer_id") == "FPT")
        & pl.col("calibrated_distress_prob").is_not_null()
    ).sort(list(ML_SCORES_KEY))
    assert np.allclose(
        inc_lde_fpt["calibrated_distress_prob"].to_numpy(),
        full_lde_fpt["calibrated_distress_prob"].to_numpy(),
        rtol=1e-12,
        atol=1e-12,
    )

    # C2.3: Updated EOD close_adj/volume (shares_outstanding_market & facts UNCHANGED)
    updated_px = market_prices.with_columns(
        pl.when(
            (pl.col("issuer_id") == "FPT") & (pl.col("trade_date") >= date(2025, 1, 1))
        )
        .then(pl.col("close_adj") * 0.70)
        .otherwise(pl.col("close_adj"))
        .alias("close_adj"),
        pl.when(
            (pl.col("issuer_id") == "FPT") & (pl.col("trade_date") >= date(2025, 1, 1))
        )
        .then(pl.col("volume") * 0.50)
        .otherwise(pl.col("volume"))
        .alias("volume"),
    )
    inc_px = run_incremental_analytics_transform(
        facts,
        issuers,
        as_of=_AS_OF,
        run_id="t61_c2_inc_px",
        previous_ratios=inc_lde.financial_ratios,
        previous_benchmarks=inc_lde.industry_benchmarks,
        previous_red_flags=inc_lde.accounting_red_flags,
        previous_ml_scores=inc_lde.ml_scores,
        previous_model_card_meta=inc_lde.model_card_meta,
        previous_state=inc_lde.next_transform_state,
        ml_config=MLTransformConfig(
            enabled=False,
            mode="incremental_score",
            model_artifact_dir=model_dir,
        ),
        market_prices=updated_px,
        leading_disclosure_events=updated_lde,
    )
    full_px = run_incremental_analytics_transform(
        facts,
        issuers,
        as_of=_AS_OF,
        run_id="t61_c2_full_px",
        previous_state=None,
        ml_config=MLTransformConfig(
            enabled=False,
            mode="incremental_score",
            model_artifact_dir=model_dir,
        ),
        market_prices=updated_px,
        leading_disclosure_events=updated_lde,
    )
    assert inc_px.diff.full_rebuild is False
    assert inc_px.diff.dirty_issuers == ()
    inc_px_all = inc_px.ml_scores.filter(
        pl.col("calibrated_distress_prob").is_not_null()
    ).sort(list(ML_SCORES_KEY))
    full_px_all = full_px.ml_scores.filter(
        pl.col("calibrated_distress_prob").is_not_null()
    ).sort(list(ML_SCORES_KEY))
    assert inc_px_all.height == full_px_all.height
    assert np.allclose(
        inc_px_all["calibrated_distress_prob"].to_numpy(),
        full_px_all["calibrated_distress_prob"].to_numpy(),
        rtol=1e-12,
        atol=1e-12,
    )

    # Fix Round 2 (I1): Daily EOD market_prices update starting from V2-28 retrain bundle
    # MUST preserve 100% of OUT_OF_SAMPLE_WALK_FORWARD rows while updating OUT_OF_SAMPLE_LIVE PDs
    v2_wf_before = v2_bundle.ml_scores.filter(
        pl.col("model_role") == "OUT_OF_SAMPLE_WALK_FORWARD"
    ).sort(list(ML_SCORES_KEY))
    assert v2_wf_before.height > 0
    eod_shock_px = market_prices.with_columns(
        pl.when(
            (pl.col("issuer_id") == "FPT") & (pl.col("trade_date") >= date(2025, 1, 1))
        )
        .then(pl.col("close_adj") * 0.25)
        .otherwise(pl.col("close_adj"))
        .alias("close_adj"),
        pl.when(
            (pl.col("issuer_id") == "FPT") & (pl.col("trade_date") >= date(2025, 1, 1))
        )
        .then(pl.col("close_raw") * 0.25)
        .otherwise(pl.col("close_raw"))
        .alias("close_raw"),
        pl.when(
            (pl.col("issuer_id") == "FPT") & (pl.col("trade_date") >= date(2025, 1, 1))
        )
        .then(pl.col("volume") * 0.10)
        .otherwise(pl.col("volume"))
        .alias("volume"),
    )
    inc_eod_wf = run_incremental_analytics_transform(
        facts,
        issuers,
        as_of=_AS_OF,
        run_id="t61_i1_eod_from_v2_retrain",
        previous_ratios=v2_bundle.financial_ratios,
        previous_benchmarks=v2_bundle.industry_benchmarks,
        previous_red_flags=v2_bundle.accounting_red_flags,
        previous_ml_scores=v2_bundle.ml_scores,
        previous_model_card_meta=v2_bundle.model_card_meta,
        previous_state=v2_bundle.next_transform_state,
        ml_config=MLTransformConfig(
            enabled=False,
            mode="incremental_score",
            model_artifact_dir=model_dir,
        ),
        market_prices=eod_shock_px,
        leading_disclosure_events=leading_disclosures,
    )
    full_eod_ref = run_incremental_analytics_transform(
        facts,
        issuers,
        as_of=_AS_OF,
        run_id="t61_i1_full_eod_ref",
        previous_state=None,
        ml_config=MLTransformConfig(
            enabled=False,
            mode="incremental_score",
            model_artifact_dir=model_dir,
        ),
        market_prices=eod_shock_px,
        leading_disclosure_events=leading_disclosures,
    )
    assert inc_eod_wf.diff.full_rebuild is False
    assert inc_eod_wf.diff.dirty_issuers == ()
    v2_wf_after = inc_eod_wf.ml_scores.filter(
        pl.col("model_role") == "OUT_OF_SAMPLE_WALK_FORWARD"
    ).sort(list(ML_SCORES_KEY))
    assert v2_wf_after.height == v2_wf_before.height
    assert np.allclose(
        v2_wf_after["calibrated_distress_prob"].to_numpy(),
        v2_wf_before["calibrated_distress_prob"].to_numpy(),
        rtol=1e-12,
        atol=1e-12,
    )
    assert v2_wf_after["risk_tier"].to_list() == v2_wf_before["risk_tier"].to_list()
    assert (
        v2_wf_after["shap_top_drivers_json"].to_list()
        == v2_wf_before["shap_top_drivers_json"].to_list()
    )
    assert (
        v2_wf_after["active_regulatory_distress"].to_list()
        == v2_wf_before["active_regulatory_distress"].to_list()
    )
    inc_eod_live = inc_eod_wf.ml_scores.filter(
        (pl.col("model_role") == "OUT_OF_SAMPLE_LIVE")
        & pl.col("calibrated_distress_prob").is_not_null()
    ).sort(list(ML_SCORES_KEY))
    full_eod_live = full_eod_ref.ml_scores.filter(
        (pl.col("model_role") == "OUT_OF_SAMPLE_LIVE")
        & pl.col("calibrated_distress_prob").is_not_null()
    ).sort(list(ML_SCORES_KEY))
    assert inc_eod_live.height > 0
    assert inc_eod_live.height == full_eod_live.height
    assert np.allclose(
        inc_eod_live["calibrated_distress_prob"].to_numpy(),
        full_eod_live["calibrated_distress_prob"].to_numpy(),
        rtol=1e-12,
        atol=1e-12,
    )

    # Fix Round 2 (I2): classical_screening_pending_model (run_id=None on all rows)
    # -> deploying first Base-23 artifact MUST trigger scoring with non-null PDs > 0
    base_model_dir = tmp_path / "base23_ml_models"
    classical_only = run_incremental_analytics_transform(
        facts,
        issuers,
        as_of=_AS_OF,
        run_id="t61_i2_classical_pending",
        ml_config=MLTransformConfig(
            enabled=False,
            mode="incremental_score",
            model_artifact_dir=base_model_dir,
        ),
        market_prices=market_prices,
    )
    assert classical_only.ml_run_manifest is not None
    assert (
        classical_only.ml_run_manifest["cadence_mode"]
        == "classical_screening_pending_model"
    )
    assert classical_only.ml_scores.height > 0
    assert classical_only.ml_scores["run_id"].drop_nulls().is_empty()
    assert classical_only.ml_scores["calibrated_distress_prob"].drop_nulls().is_empty()
    assert classical_only.next_transform_state.get("ml_artifact_sha256") is None
    assert classical_only.next_transform_state.get("ml_trained_run_id") is None

    write_ml_artifact_bundle(base_model_dir, base_bundle.ml_artifact_payload)
    first_deploy = run_incremental_analytics_transform(
        facts,
        issuers,
        as_of=_AS_OF,
        run_id="t61_i2_first_base23_deploy",
        previous_ratios=classical_only.financial_ratios,
        previous_benchmarks=classical_only.industry_benchmarks,
        previous_red_flags=classical_only.accounting_red_flags,
        previous_ml_scores=classical_only.ml_scores,
        previous_model_card_meta=classical_only.model_card_meta,
        previous_state=classical_only.next_transform_state,
        ml_config=MLTransformConfig(
            enabled=False,
            mode="incremental_score",
            model_artifact_dir=base_model_dir,
        ),
        market_prices=market_prices,
    )
    assert first_deploy.diff.full_rebuild is False
    assert first_deploy.diff.dirty_issuers == ()
    assert first_deploy.ml_run_manifest is not None
    assert set(first_deploy.ml_run_manifest["scored_issuers"]) == set(
        first_deploy.clean_facts["issuer_id"].unique().to_list()
    )
    assert len(first_deploy.ml_run_manifest["scored_issuers"]) > 0
    deployed_scored = first_deploy.ml_scores.filter(
        pl.col("calibrated_distress_prob").is_not_null()
    )
    assert deployed_scored.height > 0
    assert set(deployed_scored["run_id"].unique().to_list()) == {"t61_c2_base23"}


def test_f3_f7_legacy_pickle_hydration_calibrator_reset_sha_and_3way_cutoff(
    tmp_path: Path,
) -> None:
    """F3/F7: Legacy 16-slot PersistedMLArtifactBundle & TrainingResult pickles hydrate cleanly; atomic set_prior_shift; SHA separation; 3-way & auto-cutoff parity."""
    test_start = date(2024, 1, 1)
    splits = _load_real_multimodal_splits(test_start)
    m_raw = train_distress_model(
        splits["train"],
        None,
        features=V2_PARSIMONIOUS_MULTIMODAL_FEATURES,
        min_unique_positive_issuers=2,
        prior_shift_calibration="none",
    )
    m_shifted = train_distress_model(
        splits["train"],
        None,
        features=V2_PARSIMONIOUS_MULTIMODAL_FEATURES,
        min_unique_positive_issuers=2,
        prior_shift_calibration="prior_adjusted_recent8q",
        calibration_cutoff=test_start,
    )
    m_auto = train_distress_model(
        splits["train"],
        None,
        features=V2_PARSIMONIOUS_MULTIMODAL_FEATURES,
        min_unique_positive_issuers=2,
        prior_shift_calibration="prior_adjusted_recent8q",
        calibration_cutoff=None,
    )

    # Blind spot #5: shifted vs unshifted artifact SHA-256 MUST differ
    assert _compute_training_artifact_sha256(
        m_raw
    ) != _compute_training_artifact_sha256(m_shifted)

    # Blind spot #8: calibration_cutoff=None auto-derives exact same recent-8Q window & prior as test_start
    assert (
        m_auto.prior_shift_recent_8q_window["quarters_count"]
        == (m_shifted.prior_shift_recent_8q_window["quarters_count"])
    )
    assert (
        m_auto.prior_shift_recent_8q_window["positive_count"]
        == (m_shifted.prior_shift_recent_8q_window["positive_count"])
    )
    assert m_auto.prior_shift_target_prior == pytest.approx(
        m_shifted.prior_shift_target_prior, abs=1e-12
    )

    # Blind spot #4 & F7 (A-M1): atomic set_prior_shift + fit_margins reset
    cal = MarginPlattCalibrator(None).fit_margins(
        np.array([-2.0, -1.0, -0.5, 0.5, 1.0, 2.0], dtype=np.float64),
        np.array([0, 0, 0, 1, 1, 1], dtype=np.int8),
    )
    cal.set_prior_shift(0.05, 0.08)
    with pytest.raises(ContractViolationError):
        cal.set_prior_shift(0.06, 1.5)
    assert cal.prior_shift_source_prior == pytest.approx(0.05)
    assert cal.prior_shift_target_prior == pytest.approx(0.08)
    cal.fit_margins(
        np.array([-2.0, -1.0, -0.5, 0.5, 1.0, 2.0], dtype=np.float64),
        np.array([0, 0, 0, 1, 1, 1], dtype=np.int8),
    )
    assert cal.prior_shift_source_prior is None
    assert cal.prior_shift_target_prior is None

    # Blind spot #3 (C3): Legacy 16-slot PersistedMLArtifactBundle unpickling
    from finintel.ml.unsupervised import FinancialArchetypes

    archetypes = FinancialArchetypes().fit(splits["train"])
    full_bundle = PersistedMLArtifactBundle(
        model_version=MODEL_VERSION,
        feature_set="sector_adjusted",
        statement_scope="CONSOLIDATED",
        taxonomy_version="VAS_TT200_2014",
        scored_taxonomies=("VAS_TT200_2014", "VAS_TT99_2025"),
        target_mode="REGULATORY_DISTRESS",
        require_exact_filing=True,
        peer_standardization_mode="PIT_REGIME_SYMMETRIC",
        trained_as_of=_AS_OF.isoformat(),
        trained_run_id="legacy_16slot_run",
        archetypes=archetypes,
        training=m_raw,
        evaluation_report={},
        run_manifest={"test_start": "2024-01-01"},
        model_card=None,
        artifact_sha256=_compute_training_artifact_sha256(m_raw),
    )
    full_state = full_bundle.__getstate__()
    assert isinstance(full_state, tuple)
    assert len(full_state) == 19
    legacy_16_state = full_state[:16]
    legacy_bundle = object.__new__(PersistedMLArtifactBundle)
    legacy_bundle.__setstate__(legacy_16_state)
    assert legacy_bundle.regulatory_events is None
    assert legacy_bundle.prior_shift_calibration == "none"
    assert legacy_bundle.leading_disclosure_events is None
    assert "legacy_16slot_run" in repr(legacy_bundle)
    assert legacy_bundle == legacy_bundle
    replaced = dataclasses.replace(legacy_bundle, trained_run_id="hydrated_run")
    assert replaced.trained_run_id == "hydrated_run"
    written_dir = write_ml_artifact_bundle(tmp_path / "legacy_out", legacy_bundle)
    reloaded_legacy = load_ml_artifact_bundle(written_dir)
    assert reloaded_legacy is not None
    assert reloaded_legacy.prior_shift_calibration == "none"

    # Fix Round 2 (M3d): Python 3.11+ default slot pickle format (None, dict_16)
    legacy_16_dict = {
        f.name: getattr(full_bundle, f.name)
        for f in dataclasses.fields(full_bundle)[:16]
    }
    legacy_dict_bundle = object.__new__(PersistedMLArtifactBundle)
    legacy_dict_bundle.__setstate__((None, legacy_16_dict))
    assert legacy_dict_bundle.regulatory_events is None
    assert legacy_dict_bundle.prior_shift_calibration == "none"
    assert legacy_dict_bundle.leading_disclosure_events is None
    assert "legacy_16slot_run" in repr(legacy_dict_bundle)
    assert legacy_dict_bundle == legacy_bundle
    replaced_dict = dataclasses.replace(
        legacy_dict_bundle, trained_run_id="hydrated_dict_run"
    )
    assert replaced_dict.trained_run_id == "hydrated_dict_run"
    written_dict_dir = write_ml_artifact_bundle(
        tmp_path / "legacy_dict_out", legacy_dict_bundle
    )
    reloaded_dict_legacy = load_ml_artifact_bundle(written_dict_dir)
    assert reloaded_dict_legacy is not None
    assert reloaded_dict_legacy.prior_shift_calibration == "none"

    # Blind spot #3 (C3): Legacy TrainingResult pickle missing prior_shift_* fields
    legacy_tr_state = dict(m_raw.__dict__)
    for dropped_key in (
        "calibration_prevalence",
        "prior_shift_calibration",
        "prior_shift_applied",
        "prior_shift_target_prior",
        "prior_shift_recent_8q_window",
    ):
        legacy_tr_state.pop(dropped_key, None)
    legacy_tr = object.__new__(TrainingResult)
    legacy_tr.__setstate__(legacy_tr_state)
    assert legacy_tr.prior_shift_calibration == "none"
    assert legacy_tr.prior_shift_applied is False
    assert legacy_tr.prior_shift_target_prior is None
    assert legacy_tr.prior_shift_recent_8q_window == {}
    assert "TrainingResult" in repr(legacy_tr)
    assert dataclasses.replace(legacy_tr, best_n_estimators=77).best_n_estimators == 77

    # Blind spot #7: 3-way holdout forwards prior_shift_calibration & calibration_cutoff
    facts, issuers, regulatory, market_prices, leading_disclosures = (
        _load_real_multimodal_fixture()
    )
    splits_3way = build_pit_ml_splits(
        facts,
        issuers,
        validation_start=date(2022, 1, 1),
        test_start=date(2024, 1, 1),
        as_of=_AS_OF,
        require_exact_filing=True,
        statement_scope="CONSOLIDATED",
        taxonomy_version="VAS_TT200_2014",
        target_mode="REGULATORY_DISTRESS",
        regulatory_events=regulatory,
        market_prices=market_prices,
        leading_disclosure_events=leading_disclosures,
        include_forensic_proxies=True,
    )
    assert not splits_3way["validation"].is_empty()
    m_3way = train_distress_model(
        splits_3way["train"],
        splits_3way["validation"],
        features=V2_PARSIMONIOUS_MULTIMODAL_FEATURES,
        min_unique_positive_issuers=2,
        prior_shift_calibration="prior_adjusted_recent8q",
        calibration_cutoff=date(2022, 1, 1),
    )
    assert m_3way.prior_shift_calibration == "prior_adjusted_recent8q"
    assert m_3way.prior_shift_applied is True
    assert m_3way.prior_shift_target_prior is not None


def test_f5_disabled_ml_survives_corrupt_optional_leading_disclosure_parquet(
    tmp_path: Path,
) -> None:
    """F5 (I2): Disabled ML & non-disclosure retrain skip optional leading_disclosure_events_685.parquet."""
    from finintel.pipeline.runner import RunRequest, Stage, StepContext

    facts, issuers, _, _, _ = _load_real_multimodal_fixture()
    data_root = tmp_path / "data"
    curated = data_root / "curated"
    reg_dir = data_root / "regulatory_ledger"
    facts_run_dir = curated / "financial_facts" / "run_001"
    facts_run_dir.mkdir(parents=True, exist_ok=True)
    reg_dir.mkdir(parents=True, exist_ok=True)
    facts.write_parquet(facts_run_dir / "financial_facts.parquet")
    facts.write_parquet(curated / "financial_facts.parquet")
    issuers.write_parquet(curated / "issuers.parquet")

    # Plant a corrupt optional leading_disclosure_events_685.parquet
    (reg_dir / "leading_disclosure_events_685.parquet").write_bytes(
        b"CORRUPT_PARQUET_BYTES"
    )

    paths = FinIntelPathsResource(
        project_root=str(tmp_path),
        data_root=str(data_root),
        config_dir=str(tmp_path / "config"),
    )
    cfg_disabled = _resolve_ml_config(
        PublishMartsConfig(ml_enabled=False, ml_mode="disabled"),
        paths=paths,
    )
    assert cfg_disabled.mode == "disabled"
    assert cfg_disabled.leading_disclosure_events is None

    cfg_base_retrain = _resolve_ml_config(
        PublishMartsConfig(
            ml_enabled=True,
            ml_mode="retrain",
            ml_approved_target=True,
            ml_test_start="2025-01-01",
            ml_feature_set="sector_adjusted",
            target_mode="FUNDAMENTAL_DISTRESS",
        ),
        paths=paths,
    )
    assert cfg_base_retrain.leading_disclosure_events is None

    # CLI AnalyticsHandler with ML disabled completes Layer 4A without crashing
    state = StateStore(data_root=data_root)
    state.initialize()
    handler = AnalyticsHandler(
        state=state,
        config_dir=tmp_path / "config",
        settings={"as_of": _AS_OF.isoformat()},
    )
    ctx = StepContext(
        run_id="run_001",
        stage=Stage.ANALYTICS,
        request=RunRequest(source="file"),
        tickers=(),
        active_snapshot_id=None,
    )
    outcome = handler(ctx)
    assert outcome is not None
    assert (curated / "analytics" / "run_001" / "financial_ratios.parquet").is_file()


def test_f6_eval_script_source_priority_publish_only_schema_and_gate6_strings(
    tmp_path: Path,
) -> None:
    """F6 (I3/A-M3/B-M1): Canonical raw_regulatory priority, --publish-only schema parity, and dynamic feature count strings."""
    import scripts.run_ml_eval_685 as eval_mod
    from tests.real_financial import SOURCE

    facts, issuers, regulatory, market_prices, leading_disclosures = (
        _load_real_multimodal_fixture()
    )

    # 1. Source priority: raw_regulatory beats poisoned regulatory_ledger cache; explicit CLI path beats raw_regulatory
    u_dir = tmp_path / "universe"
    raw_vci = u_dir / "raw_regulatory" / "vietcap_iq"
    raw_vci.mkdir(parents=True, exist_ok=True)
    src_vci = SOURCE / "raw_regulatory" / "vietcap_iq"
    copied = 0
    for tkr in _FIXTURE_TICKERS:
        for fp in sorted(src_vci.glob(f"{tkr}*.json"))[:2]:
            shutil.copy2(fp, raw_vci / fp.name)
            copied += 1
    assert copied > 0

    poisoned_cache = (
        u_dir / "regulatory_ledger" / "leading_disclosure_events_685.parquet"
    )
    poisoned_cache.parent.mkdir(parents=True, exist_ok=True)
    pl.DataFrame(schema=LEADING_DISCLOSURE_EVENTS_SCHEMA).write_parquet(poisoned_cache)

    args_default = eval_mod._parse_args([])
    loaded_from_raw, _ = eval_mod._load_leading_disclosure_events_for_eval(
        args_default, u_dir, issuers, as_of=_AS_OF
    )
    assert loaded_from_raw is not None
    assert loaded_from_raw.height > 0

    explicit_path = tmp_path / "explicit_lde.parquet"
    leading_disclosures.head(5).write_parquet(explicit_path)
    args_explicit = eval_mod._parse_args(
        ["--leading-disclosure-events-path", str(explicit_path)]
    )
    loaded_explicit, _ = eval_mod._load_leading_disclosure_events_for_eval(
        args_explicit, u_dir, issuers, as_of=_AS_OF
    )
    assert loaded_explicit is not None
    assert loaded_explicit.height <= 5

    # Fallback when raw_regulatory does not exist
    u_fallback = tmp_path / "universe_fallback"
    fb_path = u_fallback / "regulatory_ledger" / "leading_disclosure_events_685.parquet"
    fb_path.parent.mkdir(parents=True, exist_ok=True)
    leading_disclosures.head(7).write_parquet(fb_path)
    loaded_fb, _ = eval_mod._load_leading_disclosure_events_for_eval(
        args_default, u_fallback, issuers, as_of=_AS_OF
    )
    assert loaded_fb is not None
    assert loaded_fb.height > 0

    # Fix Round 2 (I3 & M2): Shared source-path resolver used by main() & _run_publish_only_mode(),
    # plus same_lde_path & same_reg_path self-overwrite guards
    assert eval_mod._resolve_leading_disclosure_source_path(args_default, u_dir) is None
    assert (
        eval_mod._resolve_leading_disclosure_source_path(args_explicit, u_dir)
        == explicit_path.resolve()
    )
    assert (
        eval_mod._resolve_leading_disclosure_source_path(args_default, u_fallback)
        == fb_path.resolve()
    )
    assert (
        eval_mod._resolve_leading_disclosure_source_path(
            args_default, tmp_path / "empty_universe"
        )
        is None
    )
    main_src = inspect.getsource(eval_mod.main)
    assert "_resolve_leading_disclosure_source_path(" in main_src
    assert "leading_disclosure_events_source_path=" in main_src
    assert "regulatory_events_source_path=" in main_src

    same_root = tmp_path / "same_path_publish"
    same_reg_dest = same_root / "regulatory_ledger" / "regulatory_events.parquet"
    same_lde_dest = (
        same_root / "regulatory_ledger" / "leading_disclosure_events_685.parquet"
    )
    same_reg_dest.parent.mkdir(parents=True, exist_ok=True)
    regulatory.write_parquet(same_reg_dest)
    leading_disclosures.write_parquet(same_lde_dest)
    reg_bytes_before = same_reg_dest.read_bytes()
    lde_bytes_before = same_lde_dest.read_bytes()
    # Passing truncated subsets with src == dest MUST skip overwriting original files
    eval_mod._materialize_extension_port_parquets(
        publish_root=same_root,
        regulatory_events=regulatory.head(1),
        regulatory_events_source_path=same_reg_dest,
        leading_disclosure_events=leading_disclosures.head(1),
        leading_disclosure_events_source_path=same_lde_dest,
    )
    assert same_reg_dest.read_bytes() == reg_bytes_before
    assert same_lde_dest.read_bytes() == lde_bytes_before
    # Distinct publish_root writes both atomically
    diff_root = tmp_path / "diff_path_publish"
    reg_out, lde_out = eval_mod._materialize_extension_port_parquets(
        publish_root=diff_root,
        regulatory_events=regulatory.head(2),
        regulatory_events_source_path=same_reg_dest,
        leading_disclosure_events=leading_disclosures.head(3),
        leading_disclosure_events_source_path=same_lde_dest,
    )
    assert reg_out.is_file() and pl.read_parquet(reg_out).height == 2
    assert (
        lde_out is not None
        and lde_out.is_file()
        and pl.read_parquet(lde_out).height == 3
    )

    # 2. _run_publish_only_mode (--publish-only --skip-publish) writes full schema + metadata
    px_path = tmp_path / "market_prices.parquet"
    market_prices.write_parquet(px_path)
    lde_path = tmp_path / "lde.parquet"
    leading_disclosures.write_parquet(lde_path)
    ml_runs_dir = tmp_path / "ml_runs_po_skip"
    args_po_skip = eval_mod._parse_args(
        [
            "--serving-feature-set",
            "v2_parsimonious_multimodal",
            "--prior-shift-calibration",
            "prior_adjusted_recent8q",
            "--leading-disclosure-events-path",
            str(lde_path),
            "--n-bootstrap",
            "20",
            "--publish-only",
            "--skip-publish",
        ]
    )
    rc = eval_mod._run_publish_only_mode(
        args=args_po_skip,
        facts=facts,
        issuers=issuers,
        reg_events=regulatory,
        universe_dir=u_dir,
        publish_root=tmp_path / "unused_publish",
        px_path=px_path,
        as_of=_AS_OF,
        run_id="t61_po_skip_001",
        ml_runs_dir=ml_runs_dir,
        serving_feature_set="v2_parsimonious_multimodal",
        selected_serving_features=V2_PARSIMONIOUS_MULTIMODAL_FEATURES,
        prior_shift_calibration="prior_adjusted_recent8q",
    )
    assert rc == 0
    summary_po = json.loads(
        (ml_runs_dir / "eval_summary_685.json").read_text(encoding="utf-8")
    )
    eval_rep_po = json.loads(
        (ml_runs_dir / "evaluation_report.json").read_text(encoding="utf-8")
    )
    assert (ml_runs_dir / "model_card.json").is_file()
    assert (ml_runs_dir / "walk_forward_exact.json").is_file()
    assert eval_rep_po["feature_set"] == "v2_parsimonious_multimodal"
    assert eval_rep_po["feature_count"] == 28
    assert eval_rep_po["prior_shift_calibration"] == "prior_adjusted_recent8q"
    assert "risk_tier_cutoffs" in eval_rep_po
    assert "f2_thresholds" in eval_rep_po
    for req_key in (
        "model_card",
        "walk_forward_exact",
        "model_selection_decision",
        "prior_shift_calibration_diagnostics",
        "prior_shift_applied",
        "prior_shift_target_prior",
    ):
        assert req_key in summary_po

    # 3. GATE-ML-6 detail string & report header reflect dynamic feature count (28, not hardcoded 23)
    synthetic_summary: dict[str, Any] = {
        "generated_at": "2026-08-15T00:00:00Z",
        "as_of": _AS_OF.isoformat(),
        "run_id": "t61_gate_check",
        "model_version": MODEL_VERSION,
        "code_commit_sha": "testsha",
        "serving_feature_set": "v2_parsimonious_multimodal",
        "issuers_count": int(issuers.height),
        "facts_raw_rows": int(facts.height),
        "qg1_clean_facts": int(facts.height),
        "qg1_critical_issuers": 0,
        "qg1_critical_ratio": 0.0,
        "reg_events_count": int(regulatory.height),
        "reg_positive_issuers": int(regulatory["issuer_id"].n_unique()),
        "reg_provenance_complete": True,
        "industry_snapshot_backdated_count": 0,
        "stub_harmonized_rows": 0,
        "exchange_counts": {"HOSE": 20, "HNX": 10},
        "walk_forward_exact": summary_po["walk_forward_exact"],
        "walk_forward_expanded": summary_po["walk_forward_exact"],
        "walk_forward_mode_a": summary_po["walk_forward_exact"],
        "production_oof_reliability": summary_po["walk_forward_exact"].get(
            "pooled_oos_risk_tier_reliability"
        ),
        "reliability_exact_2022_2025": summary_po["walk_forward_exact"].get(
            "pooled_oos_risk_tier_reliability"
        ),
        "psi_exact": {"mean_feature_psi": 0.05, "features_psi_gt_0_25": []},
        "psi_expanded": {"mean_feature_psi": 0.05, "features_psi_gt_0_25": []},
        "train_vs_test_23feat_psi": {
            "feature_count": 28,
            "train_rows": 100,
            "test_rows": 50,
            "mean_psi": 0.05,
            "max_psi": 0.12,
            "features_above_0_10": ["merton_dtd"],
            "features": {},
        },
        "onset_by_year": [],
        "case_studies": [],
        "publish_info": {
            "publish_root": str(tmp_path / "published"),
            "snapshot_id": "snap_t61_test",
            "ducklake_version": 1,
            "run_id": "t61_gate_check",
            "issuers_count": int(issuers.height),
            "ml_scores_rows": 500,
            "ml_scored_issuers": int(issuers.height),
            "shap_max_float32_residual": 1e-6,
            "served_model_card_run_id": "t61_gate_check",
            "served_model_card_features": 28,
            "served_hbc_overlay_price_points": 250,
            "served_hbc_overlay_reg_markers": 3,
            "served_hbc_overlay_model_markers": 4,
            "extension_ports_in_ducklake": {
                "regulatory_events_rows": 10,
                "market_prices_rows": 100,
            },
        },
    }
    gates = eval_mod.compute_gate_ml_checks(synthetic_summary)
    gate6 = next(g for g in gates if g["gate"] == "GATE-ML-6")
    assert gate6["passed"] is True
    assert "`28` features" in gate6["detail"]
    assert "`23` features" not in gate6["detail"]
    md = eval_mod.render_report_markdown(synthetic_summary)
    assert "`V2_PARSIMONIOUS_MULTIMODAL_FEATURES` (`28`" in md
    assert "across `28` ML-05 features" in md
    assert "## 14. 28-Feature Train-vs-Test PSI (`train_vs_test_23feat_psi`)" in md
    assert "## 14. 23-Feature Train-vs-Test PSI" not in md
