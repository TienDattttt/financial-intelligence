"""Two-tier domain-scoped SR 11-7 MRM drift monitor (V2.1 Fix #3).

Verified Sources:
    - Federal Reserve SR 11-7: Supervisory Guidance on Model Risk Management.
    - Circular 99/2025/TT-BTC (effective 2026-01-01) replacing Circular 200/2014/TT-BTC.
    - Rabanser, S., Gunemann, S., & Lipton, Z. (2019). "Failing Loudly: An Empirical
      Study of Methods for Detecting Dataset Shift." NeurIPS 2019 (BBSD score PSI).
    - Lundberg, S. M. et al. (2020). TreeSHAP feature sensitivity attributions.
"""

from __future__ import annotations

import math
import numbers
from collections.abc import Mapping
from typing import Any, Literal

import polars as pl

MARKET_FEATURES: frozenset[str] = frozenset(
    {
        "merton_dtd",
        "equity_volatility_1y",
        "naive_edf",
        "excess_return_12m",
        "idiosyncratic_volatility_1y",
        "drawdown_from_52w_high",
        "zero_volume_day_ratio_6m",
        "relative_market_cap_pct",
    }
)

DISCLOSURE_TIMING_FEATURES: frozenset[str] = frozenset(
    {
        "overdue_or_late_count_4q",
        "is_filed_late",
        "prior_warning_active_at_t",
        "audit_qualified_or_gc_count_8q",
        "filing_extension_notice_count_4q",
        "auditor_change_count_8q",
        "key_exec_turnover_count_4q",
    }
)

NON_TT99_ADVISORY_FEATURES: frozenset[str] = (
    MARKET_FEATURES | DISCLOSURE_TIMING_FEATURES
)

MRMFeatureDomain = Literal["VAS_ACCOUNTING", "MARKET", "DISCLOSURE"]


def finite_float_or_none(raw: object) -> float | None:
    """Return a finite Python float, or None for None/bool/non-numeric/NaN/inf."""
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, numbers.Real):
        val = float(raw)
        return val if math.isfinite(val) else None
    return None


def classify_mrm_feature_domain(feature: str) -> MRMFeatureDomain:
    """Classify a feature into its SR 11-7 drift domain, failing closed to VAS_ACCOUNTING."""
    if feature in MARKET_FEATURES:
        return "MARKET"
    if feature in DISCLOSURE_TIMING_FEATURES:
        return "DISCLOSURE"
    return "VAS_ACCOUNTING"


def compute_model_weighted_psi(
    feature_drift: Mapping[str, Mapping[str, Any]],
    *,
    result: Any | None,
    reference_frame: pl.DataFrame | None,
) -> dict[str, Any]:
    """Compute gain/SHAP-weighted PSI and flag active model features lacking finite PSI."""
    empty: dict[str, Any] = {
        "shap_weighted_psi": None,
        "gain_weighted_psi": None,
        "active_feature_max_psi": None,
        "active_missing_psi_features": [],
    }
    if (
        result is None
        or reference_frame is None
        or reference_frame.is_empty()
        or not feature_drift
    ):
        return empty
    classifier = getattr(result, "classifier", None)
    if not callable(getattr(classifier, "get_booster", None)):
        return empty

    # Lazy import preserves Ruling P1 (platform-only Dagster startup & zero circular imports).
    from finintel.ml.supervised.explain import export_global_feature_importance

    imp = export_global_feature_importance(result, reference_frame)
    raw_entries = imp.get("features")
    if not isinstance(raw_entries, list) or not raw_entries:
        return empty

    active_psis: list[float] = []
    active_missing: set[str] = set()
    gain_num = 0.0
    gain_den = 0.0
    gain_missing = False
    shap_num = 0.0
    shap_den = 0.0
    shap_missing = False

    for entry in raw_entries:
        if not isinstance(entry, Mapping):
            continue
        feat = entry.get("feature")
        if not isinstance(feat, str) or feat not in feature_drift:
            continue
        drift_row = feature_drift[feat]
        psi = (
            finite_float_or_none(drift_row.get("psi"))
            if isinstance(drift_row, Mapping)
            else None
        )
        gain_share = finite_float_or_none(entry.get("gain_share")) or 0.0
        tree_coverage = finite_float_or_none(entry.get("tree_coverage")) or 0.0
        mean_abs_shap = finite_float_or_none(entry.get("mean_abs_shap")) or 0.0

        if tree_coverage > 0.0 or gain_share > 0.0:
            if psi is None:
                active_missing.add(feat)
            else:
                active_psis.append(psi)

        if gain_share > 0.0:
            if psi is None:
                gain_missing = True
            else:
                gain_num += gain_share * psi
                gain_den += gain_share

        if mean_abs_shap > 0.0:
            if psi is None:
                shap_missing = True
                active_missing.add(feat)
            else:
                shap_num += mean_abs_shap * psi
                shap_den += mean_abs_shap

    gain_weighted_psi = (
        None
        if gain_missing or gain_den <= 0.0
        else finite_float_or_none(gain_num / gain_den)
    )
    shap_weighted_psi = (
        None
        if shap_missing or shap_den <= 0.0
        else finite_float_or_none(shap_num / shap_den)
    )
    active_feature_max_psi = max(active_psis) if active_psis else None
    return {
        "shap_weighted_psi": shap_weighted_psi,
        "gain_weighted_psi": gain_weighted_psi,
        "active_feature_max_psi": active_feature_max_psi,
        "active_missing_psi_features": sorted(active_missing),
    }


__all__ = [
    "DISCLOSURE_TIMING_FEATURES",
    "MARKET_FEATURES",
    "MRMFeatureDomain",
    "NON_TT99_ADVISORY_FEATURES",
    "classify_mrm_feature_domain",
    "compute_model_weighted_psi",
    "finite_float_or_none",
]
