"""Bayes Likelihood-Ratio Master Scale cutoffs and per-year tier occupancy audit.

Verified Sources:
    Tasche, D. (2013). "The art of probability-of-default curve calibration."
        Journal of Credit Risk / arXiv:1212.3716 (Bayes likelihood-ratio PD scale).
    EBA/GL/2017/16 (Section 99): Guidelines on PD estimation, LGD estimation and
        the treatment of defaulted assets (rating grade occupancy & monotonicity).
    Saerens, M., Latinne, P., & Decaestecker, C. (2002). "Adjusting the Outputs of a
        Classifier to New a Priori Probabilities: A Simple Procedure." Neural Computation,
        Vol. 14, No. 1, pp. 21-41.
"""

from __future__ import annotations

import math
import numbers
from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np

from finintel.exceptions import ContractViolationError

DEFAULT_BAYES_LR_MULTIPLIERS: tuple[float, float, float, float] = (
    0.75,
    1.50,
    3.00,
    5.00,
)
MASTER_SCALE_METHOD: str = "BAYES_LR_MASTER_SCALE"
RISK_TIER_LABELS: tuple[str, ...] = ("R1", "R2", "R3", "R4", "R5")

_DEFAULT_FALLBACK_PRIOR: float = 0.02
_PRIOR_CLAMP_MIN: float = 1e-4
_PRIOR_CLAMP_MAX: float = 0.5


def _is_valid_strict_prior(value: object) -> float | None:
    """Return float prior if ``value`` is a finite non-bool real strictly in ``(0, 1)``."""
    if (
        value is None
        or isinstance(value, (bool, np.bool_))
        or not isinstance(value, numbers.Real)
    ):
        return None
    fval = float(value)
    if math.isfinite(fval) and 0.0 < fval < 1.0:
        return fval
    return None


def _validate_lr_multipliers(
    multipliers: Sequence[float],
) -> tuple[float, float, float, float]:
    """Validate 4 strictly increasing finite positive non-bool likelihood-ratio multipliers."""
    if isinstance(
        multipliers, (str, bytes, bytearray, memoryview, Mapping)
    ) or not isinstance(multipliers, Sequence):
        raise ContractViolationError(
            "multipliers must be a 4-element sequence of positive finite numbers."
        )
    if len(multipliers) != 4:
        raise ContractViolationError(
            f"multipliers must have length 4, got {len(multipliers)}."
        )
    validated: list[float] = []
    for idx, raw in enumerate(multipliers):
        if isinstance(raw, (bool, np.bool_)) or not isinstance(raw, numbers.Real):
            raise ContractViolationError(
                f"multipliers[{idx}] must be a finite non-bool real, got {raw!r}."
            )
        fval = float(raw)
        if not math.isfinite(fval) or fval <= 0.0:
            raise ContractViolationError(
                f"multipliers[{idx}] must be finite and strictly positive, got {fval!r}."
            )
        validated.append(fval)
    if not (validated[0] < validated[1] < validated[2] < validated[3]):
        raise ContractViolationError(
            f"multipliers must be strictly increasing, got {tuple(validated)!r}."
        )
    return (validated[0], validated[1], validated[2], validated[3])


def _resolve_safe_base_rate(base_rate: float) -> float:
    """Clamp valid priors in ``(0, 1)`` to ``[1e-4, 0.5]``, falling back to ``0.02``."""
    valid = _is_valid_strict_prior(base_rate)
    raw = valid if valid is not None else _DEFAULT_FALLBACK_PRIOR
    return float(min(_PRIOR_CLAMP_MAX, max(_PRIOR_CLAMP_MIN, raw)))


def compute_bayes_lr_master_scale_cutoffs(
    base_rate: float,
    *,
    multipliers: tuple[float, float, float, float] = DEFAULT_BAYES_LR_MULTIPLIERS,
) -> tuple[float, float, float, float]:
    """Compute strictly ordered PD cutoffs ``c_k(pi) = (l_k * odds(pi)) / (1 + l_k * odds(pi))``.

    Because Saerens prior-shift preserves the likelihood ratio ``L(x) = odds(p) / odds(pi)``,
    assigning ``R1..R5`` against ``c_k(pi_anchor)`` is invariant under prior-shift re-anchoring.
    """
    mult = _validate_lr_multipliers(multipliers)
    safe_base = _resolve_safe_base_rate(base_rate)
    odds = safe_base / (1.0 - safe_base)
    cutoffs: list[float] = []
    for m in mult:
        scaled_odds = m * odds
        if math.isfinite(scaled_odds):
            cutoff = scaled_odds / (1.0 + scaled_odds)
        else:
            cutoff = 1.0 / (1.0 + (1.0 - safe_base) / (safe_base * m))
        cutoffs.append(float(cutoff))
    if not (0.0 < cutoffs[0] < cutoffs[1] < cutoffs[2] < cutoffs[3] < 1.0):
        raise ContractViolationError(
            "Computed Bayes LR cutoffs collapsed under floating-point precision: "
            f"{tuple(cutoffs)!r}."
        )
    return (cutoffs[0], cutoffs[1], cutoffs[2], cutoffs[3])


def resolve_master_scale_anchor_prior(
    *,
    prior_shift_applied: bool,
    prior_shift_target_prior: float | None,
    calibration_prevalence: float | None,
    train_prevalence: float,
) -> float:
    """Resolve the active posterior prior anchoring TTC cutoffs (Ruling R15 / Saerens).

    Uses ``prior_shift_target_prior`` when prior-shift calibration is active; otherwise uses
    ``calibration_prevalence`` (the MarginPlattCalibrator intercept anchor), falling back to
    ``train_prevalence`` only when ``calibration_prevalence`` is unavailable or invalid.
    """
    if prior_shift_applied:
        target = _is_valid_strict_prior(prior_shift_target_prior)
        if target is not None:
            return target
    cal = _is_valid_strict_prior(calibration_prevalence)
    if cal is not None:
        return cal
    tr = _is_valid_strict_prior(train_prevalence)
    return tr if tr is not None else _DEFAULT_FALLBACK_PRIOR


def _non_bool_int(raw: object) -> int:
    if (
        raw is None
        or isinstance(raw, (bool, np.bool_))
        or not isinstance(raw, numbers.Real)
    ):
        return 0
    fval = float(raw)
    return int(fval) if math.isfinite(fval) else 0


def _finite_float(raw: object) -> float | None:
    """Return finite float for a non-bool real value, or ``None``."""
    if (
        raw is None
        or isinstance(raw, (bool, np.bool_))
        or not isinstance(raw, numbers.Real)
    ):
        return None
    fval = float(raw)
    return fval if math.isfinite(fval) else None


def evaluate_tier_occupancy_and_monotonicity(
    per_year: Mapping[str, Any],
    pooled_reliability: Mapping[str, Any] | None,
) -> dict[str, Any]:
    """Audit per-year tier occupancy (detecting Empty-R1) and pooled monotonicity for GATE-ML-5."""
    pooled_mono = (
        bool(pooled_reliability.get("is_monotone_non_decreasing", False))
        if isinstance(pooled_reliability, Mapping)
        else False
    )
    per_year_r1_counts: dict[str, int] = {}
    per_year_r1_shares: dict[str, float] = {}
    empty_r1_years: list[str] = []
    empty_tier_years: dict[str, list[str]] = {label: [] for label in RISK_TIER_LABELS}
    r1_shares: list[float] = []
    evaluated_year_count = 0

    sorted_keys = sorted(
        per_year.keys(),
        key=lambda y: (0, int(y)) if str(y).isdigit() else (1, str(y)),
    )
    for year_key in sorted_keys:
        year_payload = per_year[year_key]
        if not isinstance(year_payload, Mapping):
            continue
        test_section = year_payload.get("test")
        if not isinstance(test_section, Mapping):
            continue
        reliability = test_section.get("risk_tier_reliability")
        if not isinstance(reliability, Mapping):
            continue
        tiers = reliability.get("tiers")
        if (
            not isinstance(tiers, Sequence)
            or isinstance(tiers, (str, bytes))
            or not tiers
        ):
            continue
        tier_by_name = {
            str(row["risk_tier"]): row
            for row in tiers
            if isinstance(row, Mapping) and isinstance(row.get("risk_tier"), str)
        }
        if not tier_by_name:
            continue

        evaluated_year_count += 1
        year_str = str(year_key)
        total_count = sum(
            _non_bool_int(entry.get("count")) for entry in tier_by_name.values()
        )

        for label in RISK_TIER_LABELS:
            entry = tier_by_name.get(label)
            cnt = _non_bool_int(entry.get("count")) if entry is not None else 0
            if cnt <= 0:
                empty_tier_years[label].append(year_str)
            if label == "R1":
                per_year_r1_counts[year_str] = cnt
                if cnt <= 0:
                    empty_r1_years.append(year_str)
                share_raw = entry.get("share") if entry is not None else None
                if (
                    share_raw is not None
                    and not isinstance(share_raw, (bool, np.bool_))
                    and isinstance(share_raw, numbers.Real)
                    and math.isfinite(float(share_raw))
                ):
                    r1_share = float(share_raw)
                else:
                    r1_share = float(cnt / total_count) if total_count > 0 else 0.0
                per_year_r1_shares[year_str] = r1_share
                r1_shares.append(r1_share)

    all_years_r1_non_empty: bool | None = (
        len(empty_r1_years) == 0 if evaluated_year_count > 0 else None
    )
    min_r1_share: float | None = float(min(r1_shares)) if r1_shares else None
    return {
        "pooled_is_monotone_non_decreasing": pooled_mono,
        "all_years_r1_non_empty": all_years_r1_non_empty,
        "min_r1_share_across_years": min_r1_share,
        "per_year_r1_counts": per_year_r1_counts,
        "per_year_r1_shares": per_year_r1_shares,
        "empty_r1_years": empty_r1_years,
        "empty_tier_years": empty_tier_years,
        "evaluated_year_count": evaluated_year_count,
    }


def evaluate_gate_ml_5(
    wf_ex: Mapping[str, Any] | None,
    wf_exp: Mapping[str, Any] | None,
    prod_oof_rel: Mapping[str, Any] | None,
    psi_ex: Mapping[str, Any] | None,
) -> tuple[bool, dict[str, Any]]:
    """Evaluate V2.1 GATE-ML-5: pooled monotonicity, per-year R1 occupancy, and TT99 PSI stability."""
    wf_ex_map = wf_ex if isinstance(wf_ex, Mapping) else None
    pooled_b1 = (
        wf_ex_map.get("pooled_oos_risk_tier_reliability")
        if wf_ex_map is not None
        else None
    )
    rel_b1_ok = bool(
        pooled_b1.get("is_monotone_non_decreasing")
        if isinstance(pooled_b1, Mapping)
        else False
    )

    if isinstance(wf_exp, Mapping):
        pooled_b2 = wf_exp.get("pooled_oos_risk_tier_reliability")
        rel_b2_ok: bool | None = bool(
            pooled_b2.get("is_monotone_non_decreasing")
            if isinstance(pooled_b2, Mapping)
            else False
        )
    else:
        rel_b2_ok = None

    rel_oof_ok: bool | None = (
        bool(prod_oof_rel.get("is_monotone_non_decreasing"))
        if isinstance(prod_oof_rel, Mapping)
        else None
    )
    pooled_monotone_ok = (
        rel_b1_ok and (rel_b2_ok is not False) and (rel_oof_ok is not False)
    )

    if wf_ex_map is not None:
        raw_audit = wf_ex_map.get("tier_occupancy_audit")
        if (
            isinstance(raw_audit, Mapping)
            and "all_years_r1_non_empty" in raw_audit
            and "evaluated_year_count" in raw_audit
        ):
            tier_occupancy_audit = dict(raw_audit)
        else:
            raw_per_year = wf_ex_map.get("per_year")
            per_year_map = raw_per_year if isinstance(raw_per_year, Mapping) else {}
            tier_occupancy_audit = evaluate_tier_occupancy_and_monotonicity(
                per_year_map,
                pooled_b1 if isinstance(pooled_b1, Mapping) else None,
            )
    else:
        tier_occupancy_audit = evaluate_tier_occupancy_and_monotonicity({}, None)

    raw_r1_ok = tier_occupancy_audit.get("all_years_r1_non_empty")
    all_years_r1_non_empty: bool | None = (
        bool(raw_r1_ok) if isinstance(raw_r1_ok, (bool, np.bool_)) else None
    )
    r1_occupancy_ok = all_years_r1_non_empty is not False

    psi_map: Mapping[str, Any] = psi_ex if isinstance(psi_ex, Mapping) else {}
    mean_psi = _finite_float(psi_map.get("mean_feature_psi"))
    raw_gt_025 = psi_map.get("features_psi_gt_0_25")
    psi_gt_025 = (
        list(raw_gt_025)
        if isinstance(raw_gt_025, Sequence) and not isinstance(raw_gt_025, (str, bytes))
        else []
    )
    raw_drift = psi_map.get("feature_drift")
    feature_count = (
        len(raw_drift)
        if isinstance(raw_drift, (Mapping, Sequence))
        and not isinstance(raw_drift, (str, bytes))
        else 0
    )

    gate = psi_map.get("tt99_mrm_gate")
    raw_verdict = gate.get("verdict") if isinstance(gate, Mapping) else None
    if (
        isinstance(gate, Mapping)
        and isinstance(raw_verdict, str)
        and raw_verdict.strip()
    ):
        tt99_verdict: str | None = raw_verdict
        tt99_psi_ok = (
            tt99_verdict in {"READY_FOR_GA", "SHADOW_MONITORING"}
            and len(gate.get("breached_psi_features") or ()) == 0
            and len(gate.get("breached_missing_features") or ()) == 0
            and len(gate.get("active_missing_psi_features") or ()) == 0
            and len(gate.get("non_finite_features") or ()) == 0
        )
    else:
        tt99_verdict = None
        tt99_psi_ok = mean_psi is not None and mean_psi < 0.25 and len(psi_gt_025) == 0

    passed = bool(pooled_monotone_ok and r1_occupancy_ok and tt99_psi_ok)
    audit: dict[str, Any] = {
        "pass": passed,
        "pooled_monotone_ok": pooled_monotone_ok,
        "rel_b1_ok": rel_b1_ok,
        "rel_b2_ok": rel_b2_ok,
        "rel_oof_ok": rel_oof_ok,
        "all_years_r1_non_empty": all_years_r1_non_empty,
        "tt99_psi_ok": tt99_psi_ok,
        "tt99_verdict": tt99_verdict,
        "mean_feature_psi": mean_psi,
        "features_psi_gt_0_25_count": len(psi_gt_025),
        "feature_count": feature_count,
        "tier_occupancy_audit": dict(tier_occupancy_audit),
    }
    return passed, audit
