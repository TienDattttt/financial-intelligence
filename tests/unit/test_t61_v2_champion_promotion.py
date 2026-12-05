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

import json
import pickle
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
)
from finintel.ml.supervised.train import (
    BASE_FEATURES,
    MODEL_VERSION,
    PARSIMONIOUS_VN_CORE_FEATURES,
    SECTOR_ADJUSTED_FEATURES,
    V2_PARSIMONIOUS_MULTIMODAL_FEATURES,
    MarginPlattCalibrator,
    adjust_prior_shift_probabilities,
    compute_calibration_ece,
    evaluate_distress_models,
    resolve_feature_set,
    run_expanding_walk_forward_evaluation,
    score_distress_model,
    train_distress_model,
    validate_prior_shift_calibration,
)
from finintel.ml.tables import build_ml_artifacts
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
from finintel.storage.schemas import ML_SCORES_KEY, canonicalize_financial_facts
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
        finintel_ml.validate_prior_shift_calibration
        is validate_prior_shift_calibration
    )

    assert resolve_feature_set("sector_adjusted") == SECTOR_ADJUSTED_FEATURES
    assert resolve_feature_set("base") == BASE_FEATURES
    assert (
        resolve_feature_set("v2_parsimonious_multimodal")
        == V2_PARSIMONIOUS_MULTIMODAL_FEATURES
    )

    for bad_fs in ("", "unknown", "V2_PARSIMONIOUS_MULTIMODAL", None, 123, True, ["roa"]):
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
    if abs(m_shifted.prior_shift_target_prior - float(m_raw.calibration_prevalence or 0.0)) > 1e-6:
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
