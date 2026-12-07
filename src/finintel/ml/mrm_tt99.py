"""TT200/2014 -> TT99/2025 Model Risk Management (MRM SR 11-7) drift gate.

Verified Sources:
    - Federal Reserve SR 11-7: Supervisory Guidance on Model Risk Management.
    - Circular 99/2025/TT-BTC (effective 2026-01-01) replacing Circular 200/2014/TT-BTC.
    - Population Stability Index (PSI) threshold 0.25 and missingness jump threshold 0.15.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

import polars as pl

from finintel.exceptions import ContractViolationError
from finintel.ml.mrm_drift_monitor import (
    MRMFeatureDomain,
    classify_mrm_feature_domain,
    finite_float_or_none as _finite_float,
)

DEFAULT_MIN_SHADOW_SAMPLES = 30
DEFAULT_MIN_GA_SAMPLES = 150
DEFAULT_PSI_BREACH_THRESHOLD = 0.25
DEFAULT_MISSING_JUMP_THRESHOLD = 0.15


def refresh_tt99_mrm_gate(
    training: Any, eligible: pl.DataFrame, *, features: tuple[str, ...]
) -> dict[str, Any]:
    """Compute one current report for publication, persistence and Model Card evidence."""
    from finintel.ml.supervised.train import compute_taxonomy_drift_psi

    reference = eligible.filter(pl.col("taxonomy_version") == "VAS_TT200_2014")
    recent = reference.filter(pl.col("fiscal_year") >= 2024)
    if recent.height >= 10:
        reference = recent
    report = compute_taxonomy_drift_psi(
        reference,
        eligible.filter(pl.col("taxonomy_version") == "VAS_TT99_2025"),
        result=training,
        features=features,
    )
    gate = getattr(training, "tt99_mrm_gate", None)
    if isinstance(gate, dict):
        gate.clear()
        gate.update(report["tt99_mrm_gate"])
    else:
        object.__setattr__(training, "tt99_mrm_gate", dict(report["tt99_mrm_gate"]))
    return report


def enforce_tt99_public_gate(
    scores: pl.DataFrame, taxonomies: pl.Series, gate: Mapping[str, Any] | None
) -> pl.DataFrame:
    """Suppress public PD/tier/lift for TT99 unless its current MRM evidence permits GA."""
    if scores.height != len(taxonomies):
        raise ContractViolationError("MRM taxonomies must align with scored rows.")
    allowed = (
        gate is not None
        and gate.get("verdict") == "READY_FOR_GA"
        and gate.get("shadow_mode_active") is False
    )
    suppressed = (taxonomies == "VAS_TT99_2025").fill_null(True) & (not allowed)
    staged = scores.with_columns(suppressed.alias("pd_display_suppressed"))
    return staged.with_columns(
        pl.when(~pl.col("pd_display_suppressed"))
        .then(pl.col(name))
        .otherwise(None)
        .alias(name)
        for name in (
            "distress_risk_score",
            "calibrated_distress_prob",
            "risk_tier",
            "risk_market_percentile",
            "relative_risk_lift",
        )
        if name in staged.columns
    )


class TT99GateVerdict(StrEnum):
    """Promotion & shadow-scoring verdict for VAS_TT99_2025 transition."""

    INSUFFICIENT_TT99_SAMPLES = "INSUFFICIENT_TT99_SAMPLES"
    SHADOW_MONITORING = "SHADOW_MONITORING"
    READY_FOR_GA = "READY_FOR_GA"
    DRIFT_BREACH = "DRIFT_BREACH"


@dataclass(frozen=True)
class TT99MrmGateReport:
    """Auditable MRM gate output exposed on Model Card & /methodology?tab=models."""

    verdict: TT99GateVerdict
    shadow_mode_active: bool
    auto_promote_allowed: bool
    tt99_sample_count: int
    min_shadow_samples: int
    min_ga_samples: int
    psi_breach_threshold: float
    missing_jump_threshold: float
    max_feature_psi: float | None
    max_missing_jump: float | None
    breached_psi_features: tuple[str, ...]
    breached_missing_features: tuple[str, ...]
    non_finite_features: tuple[str, ...]
    summary_vi: str
    gate_scope: str = "ACCOUNTING_AND_MODEL_OUTPUT"
    accounting_max_psi: float | None = None
    accounting_max_missing_jump: float | None = None
    score_psi: float | None = None
    shap_weighted_psi: float | None = None
    gain_weighted_psi: float | None = None
    market_regime_advisory: bool = False
    market_advisory_features: tuple[str, ...] = ()
    active_missing_psi_features: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "verdict": self.verdict.value,
            "shadow_mode_active": self.shadow_mode_active,
            "auto_promote_allowed": self.auto_promote_allowed,
            "tt99_sample_count": self.tt99_sample_count,
            "min_shadow_samples": self.min_shadow_samples,
            "min_ga_samples": self.min_ga_samples,
            "psi_breach_threshold": self.psi_breach_threshold,
            "missing_jump_threshold": self.missing_jump_threshold,
            "max_feature_psi": _finite_float(self.max_feature_psi),
            "max_missing_jump": _finite_float(self.max_missing_jump),
            "breached_psi_features": list(self.breached_psi_features),
            "breached_missing_features": list(self.breached_missing_features),
            "non_finite_features": list(self.non_finite_features),
            "summary_vi": self.summary_vi,
            "gate_scope": self.gate_scope,
            "accounting_max_psi": _finite_float(self.accounting_max_psi),
            "accounting_max_missing_jump": _finite_float(
                self.accounting_max_missing_jump
            ),
            "score_psi": _finite_float(self.score_psi),
            "shap_weighted_psi": _finite_float(self.shap_weighted_psi),
            "gain_weighted_psi": _finite_float(self.gain_weighted_psi),
            "market_regime_advisory": self.market_regime_advisory,
            "market_advisory_features": list(self.market_advisory_features),
            "active_missing_psi_features": list(self.active_missing_psi_features),
        }


def _resolve_feature_domain(
    feature: str, feature_domains: Mapping[str, str] | None
) -> MRMFeatureDomain:
    if feature_domains is not None and feature in feature_domains:
        raw_domain = feature_domains[feature]
        if raw_domain == "MARKET":
            return "MARKET"
        if raw_domain == "DISCLOSURE":
            return "DISCLOSURE"
        return "VAS_ACCOUNTING"
    return classify_mrm_feature_domain(feature)


def _parse_optional_finite_metric(raw: object) -> tuple[float | None, bool]:
    if raw is None:
        return None, False
    val = _finite_float(raw)
    if val is None:
        return None, True
    return val, False


def evaluate_tt99_mrm_gate(
    *,
    tt99_sample_count: int,
    feature_psi: Mapping[str, float | None],
    missing_rate_delta: Mapping[str, float | None],
    min_ga_samples: int = DEFAULT_MIN_GA_SAMPLES,
    psi_breach_threshold: float = DEFAULT_PSI_BREACH_THRESHOLD,
    missing_jump_threshold: float = DEFAULT_MISSING_JUMP_THRESHOLD,
    min_shadow_samples: int = DEFAULT_MIN_SHADOW_SAMPLES,
    score_psi: float | None = None,
    shap_weighted_psi: float | None = None,
    gain_weighted_psi: float | None = None,
    active_missing_psi_features: Sequence[str] = (),
    feature_domains: Mapping[str, str] | None = None,
) -> TT99MrmGateReport:
    """Evaluate two-tier domain-scoped TT200 -> TT99 MRM drift gate fail-closed."""
    if isinstance(tt99_sample_count, bool) or tt99_sample_count < 0:
        raise ContractViolationError(
            "tt99_sample_count must be a non-negative integer."
        )
    if min_shadow_samples < 1 or min_ga_samples < min_shadow_samples:
        raise ContractViolationError(
            "min_ga_samples must be >= min_shadow_samples >= 1."
        )
    if not math.isfinite(psi_breach_threshold) or psi_breach_threshold <= 0.0:
        raise ContractViolationError(
            "psi_breach_threshold must be a finite positive float."
        )
    if not math.isfinite(missing_jump_threshold) or missing_jump_threshold <= 0.0:
        raise ContractViolationError(
            "missing_jump_threshold must be a finite positive float."
        )

    psi_by_feat = {str(k): v for k, v in feature_psi.items()}
    delta_by_feat = {str(k): v for k, v in missing_rate_delta.items()}
    domain_by_feat = {
        fname: _resolve_feature_domain(fname, feature_domains)
        for fname in (set(psi_by_feat) | set(delta_by_feat))
    }
    accounting_features = [
        fname for fname in psi_by_feat if domain_by_feat[fname] == "VAS_ACCOUNTING"
    ]

    finite_psis: dict[str, float] = {}
    finite_deltas: dict[str, float] = {}
    non_finite: set[str] = set()

    for feat, raw_psi in psi_by_feat.items():
        if raw_psi is None:
            continue
        val = _finite_float(raw_psi)
        if val is None:
            non_finite.add(feat)
        else:
            finite_psis[feat] = val

    for feat, raw_delta in delta_by_feat.items():
        if raw_delta is None:
            continue
        val = _finite_float(raw_delta)
        if val is None:
            non_finite.add(feat)
        else:
            finite_deltas[feat] = val

    max_psi = max(finite_psis.values()) if finite_psis else None
    max_missing_jump = max(finite_deltas.values()) if finite_deltas else None
    accounting_psis = [
        v for k, v in finite_psis.items() if domain_by_feat[k] == "VAS_ACCOUNTING"
    ]
    accounting_max_psi = max(accounting_psis) if accounting_psis else None
    accounting_deltas = [
        v for k, v in finite_deltas.items() if domain_by_feat[k] == "VAS_ACCOUNTING"
    ]
    accounting_max_missing_jump = max(accounting_deltas) if accounting_deltas else None

    breached_psi = tuple(
        sorted(
            k
            for k, v in finite_psis.items()
            if domain_by_feat[k] == "VAS_ACCOUNTING" and v >= psi_breach_threshold
        )
    )
    market_advisory_features = tuple(
        sorted(
            k
            for k, v in finite_psis.items()
            if domain_by_feat[k] != "VAS_ACCOUNTING" and v >= psi_breach_threshold
        )
    )
    breached_missing = tuple(
        sorted(k for k, v in finite_deltas.items() if v >= missing_jump_threshold)
    )
    active_missing_psi_tuple = tuple(
        sorted(
            {
                entry.strip()
                for entry in active_missing_psi_features
                if isinstance(entry, str) and entry.strip()
            }
        )
    )

    score_psi_fin, score_non_finite = _parse_optional_finite_metric(score_psi)
    shap_psi_fin, shap_non_finite = _parse_optional_finite_metric(shap_weighted_psi)
    gain_psi_fin, gain_non_finite = _parse_optional_finite_metric(gain_weighted_psi)
    non_finite_output_metric = score_non_finite or shap_non_finite or gain_non_finite

    if tt99_sample_count < min_shadow_samples:
        verdict = TT99GateVerdict.INSUFFICIENT_TT99_SAMPLES
        summary_vi = (
            f"Chưa đủ mẫu BCTC TT99/2025 ({tt99_sample_count}/{min_shadow_samples} tối thiểu): "
            "giữ chế độ giám sát song song (Shadow), không tự động nâng cấp lên GA."
        )
    elif (
        not psi_by_feat
        or set(psi_by_feat) != set(delta_by_feat)
        or (
            not accounting_features
            and score_psi_fin is None
            and shap_psi_fin is None
            and gain_psi_fin is None
        )
        or non_finite
        or non_finite_output_metric
        or breached_missing
        or any(value is None for value in delta_by_feat.values())
        or breached_psi
        or any(psi_by_feat[f] is None for f in accounting_features)
        or bool(active_missing_psi_tuple)
        or (score_psi_fin is not None and score_psi_fin >= psi_breach_threshold)
        or (shap_psi_fin is not None and shap_psi_fin >= psi_breach_threshold)
        or (
            shap_psi_fin is None
            and gain_psi_fin is not None
            and gain_psi_fin >= psi_breach_threshold
        )
    ):
        verdict = TT99GateVerdict.DRIFT_BREACH
        summary_vi = (
            f"Phát hiện dịch chuyển phân bố TT200→TT99 vượt ngưỡng MRM "
            f"(PSI kế toán max={accounting_max_psi if accounting_max_psi is not None else 'N/A'}, "
            f"PSI điểm số={score_psi_fin if score_psi_fin is not None else 'N/A'}, "
            f"max thiếu hụt={max_missing_jump if max_missing_jump is not None else 'N/A'}): "
            "chặn tự động nâng cấp GA."
        )
    elif tt99_sample_count < min_ga_samples:
        verdict = TT99GateVerdict.SHADOW_MONITORING
        summary_vi = (
            f"Đang theo dõi Shadow TT99/2025 ({tt99_sample_count}/{min_ga_samples} mẫu đạt chuẩn GA): "
            "biến động PSI kế toán và phân bố điểm số hiện trong ngưỡng kiểm soát."
        )
    else:
        verdict = TT99GateVerdict.READY_FOR_GA
        if market_advisory_features:
            advisory_list = ", ".join(market_advisory_features)
            summary_vi = (
                f"Đạt chuẩn kiểm định MRM TT99/2025 ({tt99_sample_count} mẫu): "
                f"chỉ tiêu kế toán TT99 và đầu ra mô hình ổn định dưới ngưỡng "
                f"PSI < {psi_breach_threshold}, đủ điều kiện vận hành chính thức; "
                f"ghi nhận cảnh báo MARKET_REGIME_ADVISORY (không chặn GA) trên biến thị trường/công bố: "
                f"{advisory_list}."
            )
        else:
            summary_vi = (
                f"Đạt chuẩn kiểm định MRM TT99/2025 ({tt99_sample_count} mẫu, "
                f"max PSI < {psi_breach_threshold}, mức tăng thiếu hụt < {missing_jump_threshold}): "
                "đủ điều kiện vận hành chính thức."
            )

    market_regime_advisory = bool(market_advisory_features) and (
        verdict == TT99GateVerdict.READY_FOR_GA
    )

    return TT99MrmGateReport(
        verdict=verdict,
        shadow_mode_active=(verdict != TT99GateVerdict.READY_FOR_GA),
        auto_promote_allowed=(verdict == TT99GateVerdict.READY_FOR_GA),
        tt99_sample_count=int(tt99_sample_count),
        min_shadow_samples=int(min_shadow_samples),
        min_ga_samples=int(min_ga_samples),
        psi_breach_threshold=float(psi_breach_threshold),
        missing_jump_threshold=float(missing_jump_threshold),
        max_feature_psi=max_psi,
        max_missing_jump=max_missing_jump,
        breached_psi_features=breached_psi,
        breached_missing_features=breached_missing,
        non_finite_features=tuple(sorted(non_finite)),
        summary_vi=summary_vi,
        gate_scope="ACCOUNTING_AND_MODEL_OUTPUT",
        accounting_max_psi=accounting_max_psi,
        accounting_max_missing_jump=accounting_max_missing_jump,
        score_psi=score_psi_fin,
        shap_weighted_psi=shap_psi_fin,
        gain_weighted_psi=gain_psi_fin,
        market_regime_advisory=market_regime_advisory,
        market_advisory_features=market_advisory_features,
        active_missing_psi_features=active_missing_psi_tuple,
    )


def evaluate_tt99_gate_from_psi_report(psi_report: Mapping[str, Any]) -> dict[str, Any]:
    """Build serialized TT99MrmGateReport from raw or formatted ``taxonomy_drift_psi``."""
    raw_target = psi_report.get("target_rows")
    tt99_count = (
        int(raw_target)
        if isinstance(raw_target, (int, float))
        and not isinstance(raw_target, bool)
        and math.isfinite(float(raw_target))
        and raw_target >= 0
        else 0
    )
    feature_psi: dict[str, float | None] = {}
    missing_delta: dict[str, float | None] = {}
    feature_domains: dict[str, str] = {}

    raw_drift = psi_report.get("feature_drift")
    if isinstance(raw_drift, Mapping):
        for fname, fdata in raw_drift.items():
            if isinstance(fdata, Mapping):
                key = str(fname)
                feature_psi[key] = fdata.get("psi")
                missing_delta[key] = fdata.get("missing_rate_delta")
                if "domain" in fdata and fdata.get("domain") is not None:
                    feature_domains[key] = str(fdata["domain"])
    elif isinstance(raw_drift, list):
        for entry in raw_drift:
            if isinstance(entry, Mapping) and entry.get("feature"):
                key = str(entry["feature"])
                feature_psi[key] = entry.get("psi")
                missing_delta[key] = entry.get("missing_rate_delta")
                if "domain" in entry and entry.get("domain") is not None:
                    feature_domains[key] = str(entry["domain"])

    if not feature_psi and psi_report.get("max_feature_psi") is not None:
        feature_psi["__summary__"] = _finite_float(psi_report.get("max_feature_psi"))

    raw_score_drift = psi_report.get("score_drift")
    score_psi = (
        raw_score_drift.get("score_psi")
        if isinstance(raw_score_drift, Mapping)
        else None
    )
    raw_active_missing = psi_report.get("active_missing_psi_features")
    active_missing: Sequence[str] = (
        [str(item) for item in raw_active_missing]
        if isinstance(raw_active_missing, (list, tuple, set, frozenset))
        else ()
    )

    return evaluate_tt99_mrm_gate(
        tt99_sample_count=tt99_count,
        feature_psi=feature_psi,
        missing_rate_delta=missing_delta,
        score_psi=score_psi,
        shap_weighted_psi=psi_report.get("shap_weighted_psi"),
        gain_weighted_psi=psi_report.get("gain_weighted_psi"),
        active_missing_psi_features=active_missing,
        feature_domains=feature_domains or None,
    ).to_dict()
