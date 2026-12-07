"""Supervised training, unpenalized Platt OOF calibration, 2-way walk-forward & PSI audit.

Verified Sources:
    https://xgboost.readthedocs.io/en/stable/tutorials/monotonic.html
    https://scikit-learn.org/stable/modules/calibration.html
    https://scikit-learn.org/stable/modules/generated/sklearn.model_selection.TimeSeriesSplit.html
    https://scikit-learn.org/stable/modules/generated/sklearn.linear_model.LogisticRegression.html
    Platt, J. C. (1999). "Probabilistic Outputs for Support Vector Machines and Comparisons
        to Regularized Likelihood Methods." Advances in Large Margin Classifiers, MIT Press, pp. 61-74.
    Niculescu-Mizil, A., & Caruana, R. (2005). "Predicting Good Probabilities With Supervised
        Learning." Proceedings of the 22nd International Conference on Machine Learning (ICML 2005), pp. 625-632.
    Shumway, T. (2001). "Forecasting Bankruptcy More Accurately: A Simple Hazard Model."
        The Journal of Business, Vol. 74, No. 1, pp. 101-124.
    Falkenstein, E., Boral, A., & Carty, L. V. (2000). "RiskCalc For Private Companies:
        Moody's Default Model." Moody's Investors Service Global Credit Research.
    Saerens, M., Latinne, P., & Decaestecker, C. (2002). "Adjusting the Outputs of a
        Classifier to New a Priori Probabilities: A Simple Procedure." Neural Computation,
        Vol. 14, No. 1, pp. 21-41.
    improve_ML_docs/01_SPEC_ML_IMPROVEMENT_V1.md (ML-06, GATE-ML-3..5, B-02, H-07, M-05).
"""

from __future__ import annotations

import logging
import math
import numbers
import subprocess
from collections.abc import Mapping, Sequence
from dataclasses import MISSING, dataclass, field, fields, replace
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Literal, cast

import numpy as np
import polars as pl
from numpy.typing import NDArray
from scipy.optimize import minimize_scalar  # type: ignore[import-untyped]
from sklearn.linear_model import LogisticRegression  # type: ignore[import-untyped]
from sklearn.metrics import (  # type: ignore[import-untyped]
    average_precision_score,
    brier_score_loss,
    fbeta_score,
    precision_recall_curve,
    roc_auc_score,
)
from finintel.analytics.disclosure_signals import DISCLOSURE_SIGNAL_FEATURES
from finintel.analytics.forensic_proxies import FORENSIC_PROXY_FEATURES
from finintel.analytics.market_signals import MARKET_SIGNAL_FEATURES
from finintel.exceptions import ContractViolationError
from finintel.ml import mrm_drift_monitor as _mrm
from finintel.ml.mrm_tt99 import (
    evaluate_tt99_gate_from_psi_report,
    enforce_tt99_public_gate,
)
from finintel.ml.supervised import rating_scale as _rating_scale
from finintel.ml.supervised import stratified_eval as _stratified_eval
from finintel.ml.supervised.rating_scale import RISK_TIER_LABELS as RISK_TIER_LABELS
from finintel.ml.supervised.target import effective_feature_available_at_expr
from finintel.ml.supervised.temporal_split import (
    PIT_PEER_CLUSTER_COL,
    SECTOR_RAW_TO_Z,
    PeerStandardizationMode,
    build_expanding_walk_forward_splits,
    resolve_multimodal_inputs_for_features,
    validate_min_cluster_peers,
    validate_peer_standardization_mode,
)
from finintel.ml.unsupervised import (
    INDUSTRY,
    CrossSectionalPreprocessor,
    InsufficientModelData,
)
from finintel.storage.schemas import ML_SCORES_KEY

logger = logging.getLogger(__name__)

NEGATIVE = frozenset(
    "roa roe_parent roic ebit_margin current_ratio quick_ratio cash_ratio interest_coverage "
    "ocf_to_current_liabilities fcf_to_revenue altman_z_double_prime piotroski_f_score "
    "sector_z_asset_turnover sector_z_ebit_margin".split()
)
POSITIVE = frozenset(
    "liabilities_to_assets financial_debt_to_assets debt_to_equity net_debt_to_ebitda "
    "sector_z_cash_conversion_cycle sector_z_debt_to_equity "
    "overdue_or_late_count_4q consecutive_loss_quarters".split()
)
UNCONSTRAINED = frozenset(
    "asset_turnover cash_conversion_cycle revenue_growth_yoy "
    # T2.3: accruals_to_assets moved here from POSITIVE — its empirical
    # correlation with distress is negative on train (-0.091) and test
    # (-0.050), so the +1 monotone constraint was inverted.
    "accruals_to_assets cross_sectional_asset_size_pct".split()
)
# Ablation-only candidate monotonicity definitions (evaluated in ML-05 and dropped from active
# feature sets after failing OOS ablation criteria, retained here for reproducible ablations).
ABLATION_CANDIDATE_MONOTONE_CONSTRAINTS: dict[str, int] = {
    "delta_roa_4q": -1,
    "delta_liabilities_to_assets_4q": 1,
    "delta_current_ratio_4q": 0,
    "merton_dtd": -1,
    "equity_volatility_1y": 1,
    "naive_edf": 1,
    # T2.2: insolvency flags, monotone +1 (flagged = more distressed).
    # Ablation candidates only — NOT added to BASE_FEATURES /
    # SECTOR_ADJUSTED_FEATURES (23-feature contract stands until T2.5–T2.6).
    "is_negative_equity": 1,
    "is_non_positive_ebitda": 1,
    # T2.5: Beaver (1966) #1 ratio — higher cash-flow-to-debt = less
    # distressed. Ablation candidate only, NOT a base feature.
    "ocf_to_total_debt": -1,
    # T2.5: CONTROL re-check candidate (Ledger T1.5) — late filing is a
    # distress signal. Ablation candidate only; its value as a distress
    # feature is what the ablation must measure, not assume.
    "is_filed_late": 1,
    # T5.1: Shumway (2001) / Campbell et al. (2008) PIT market & VN liquidity
    # signals (ablation candidates only — NOT added to BASE_FEATURES /
    # SECTOR_ADJUSTED_FEATURES until paired cluster bootstrap gate passes).
    "excess_return_12m": -1,
    "idiosyncratic_volatility_1y": 1,
    "drawdown_from_52w_high": 1,
    "zero_volume_day_ratio_6m": 1,
    "relative_market_cap_pct": 0,
    # T5.2: PIT leading governance, audit opinion (EXCEPT_FOR/GOING_CONCERN only)
    # & exchange warning signals (ablation candidates only; zero Mode B overlap).
    "prior_warning_active_at_t": 1,
    "audit_qualified_or_gc_count_8q": 1,
    "filing_extension_notice_count_4q": 1,
    "auditor_change_count_8q": 1,
    "key_exec_turnover_count_4q": 1,
    # T5.3: PIT Q4 audit-adjustment downward gap & Dechow et al. (2011) Model 1
    # F-Score forensic proxies (ablation candidates only; monotone +1).
    "q4_audit_ni_downward_gap_to_assets": 1,
    "dechow_f_score_proxy": 1,
}
BASE_FEATURES: tuple[str, ...] = tuple(
    sorted((NEGATIVE | POSITIVE | UNCONSTRAINED) - set(SECTOR_RAW_TO_Z.values()))
)
SECTOR_ADJUSTED_FEATURES: tuple[str, ...] = tuple(
    sorted(
        (set(BASE_FEATURES) - set(SECTOR_RAW_TO_Z.keys()))
        | set(SECTOR_RAW_TO_Z.values())
    )
)
MERTON_ABLATION_FEATURES: tuple[str, ...] = (
    *SECTOR_ADJUSTED_FEATURES,
    "merton_dtd",
    "equity_volatility_1y",
    "naive_edf",
)
# T2.5: pre-registered ablation feature sets (PLAN_03). Each set is a FULL
# feature list for run_expanding_walk_forward_evaluation, following the
# MERTON_ABLATION_FEATURES convention (base 23 + candidate additions) —
# except the parsimonious core, which is a REDUCED subset of the base.
# The plan names the four sets but does not spell out their membership, so
# every member's rationale is documented here; only features that exist as
# columns in the repo now are included.
BEAVER_INSOLVENCY_ABLATION_FEATURES: tuple[str, ...] = (
    # Beaver (1966) hypothesis: the single strongest univariate failure
    # predictor — cash flow / total debt — adds signal on top of the 23
    # accounting features. (Three of the other five Beaver ratios are
    # already in the base: roa ~ net income / assets,
    # liabilities_to_assets ~ total debt / assets, and current_ratio.
    # Working capital / total assets and the no-credit interval are NOT
    # base features. ocf_to_current_liabilities is in the base but is a
    # cash-flow coverage ratio, not one of Beaver's six.)
    *SECTOR_ADJUSTED_FEATURES,
    "ocf_to_total_debt",
)
DELTA_4Q_ABLATION_FEATURES: tuple[str, ...] = (
    # 4-quarter momentum hypothesis: year-on-year changes in
    # profitability, leverage and liquidity lead the levels. The three
    # delta columns are computed by prepare_periods (intermediates.py).
    *SECTOR_ADJUSTED_FEATURES,
    "delta_roa_4q",
    "delta_liabilities_to_assets_4q",
    "delta_current_ratio_4q",
)
# Shumway (2001) / Campbell et al. (2008) hypothesis (T5.1): market & VN
# liquidity variables — Merton hybrid (3) + 5 PIT market/liquidity signals —
# augment the 23 accounting ratios (31 features total; ablation candidate only).
SHUMWAY_MARKET_ABLATION_FEATURES: tuple[str, ...] = (
    *MERTON_ABLATION_FEATURES,
    *MARKET_SIGNAL_FEATURES,
)
# Leading disclosure hypothesis (T5.2): 5 strictly PIT-causal governance,
# audit-opinion (EXCEPT_FOR / GOING_CONCERN only) & exchange-warning signals
# augment the 23 accounting ratios (28 features total; ablation candidate only).
DISCLOSURE_LEADING_ABLATION_FEATURES: tuple[str, ...] = (
    *SECTOR_ADJUSTED_FEATURES,
    *DISCLOSURE_SIGNAL_FEATURES,
)
# Forensic accounting proxy hypothesis (T5.3): PIT Q4 post-audit net-income
# downward adjustment gap + Dechow et al. (2011) Model 1 F-Score augment the
# 23 accounting ratios (25 features total; ablation candidate only).
FORENSIC_PROXY_ABLATION_FEATURES: tuple[str, ...] = (
    *SECTOR_ADJUSTED_FEATURES,
    *FORENSIC_PROXY_FEATURES,
)
PARSIMONIOUS_VN_CORE_FEATURES: tuple[str, ...] = (
    # Parsimonious VN-core hypothesis: a 10-feature core carries the base
    # model's signal without the sector-z duplicates and the more exotic
    # features — profitability (roa), debt-service capacity
    # (interest_coverage), leverage (liabilities_to_assets), liquidity
    # (current_ratio), cash-flow coverage (ocf_to_current_liabilities),
    # the two composite scores (altman_z_double_prime, piotroski_f_score),
    # sector-relative profitability (sector_z_ebit_margin), and the two
    # persistence signals (consecutive_loss_quarters,
    # overdue_or_late_count_4q).
    "roa",
    "interest_coverage",
    "liabilities_to_assets",
    "current_ratio",
    "ocf_to_current_liabilities",
    "altman_z_double_prime",
    "piotroski_f_score",
    "sector_z_ebit_margin",
    "consecutive_loss_quarters",
    "overdue_or_late_count_4q",
)
# CONTROL re-check candidate (Ledger T1.5): late filing as a distress
# signal. NOT one of the 4 pre-registered sets — a separate branch in the
# eval script, evaluated on its own so its (non-)value is measured, not
# assumed (the re-check found it flags 4/14 non-financial CONTROL rows
# vs 0/16 distressed rows at a_t).
IS_FILED_LATE_ABLATION_FEATURES: tuple[str, ...] = (
    *SECTOR_ADJUSTED_FEATURES,
    "is_filed_late",
)
# Task T6.1 (Gate 8B Champion): 28-feature parsimonious multimodal feature set combining
# the 10-feature VN core, 3 4Q momentum deltas, 3 Merton DTD signals, 5 PIT market/liquidity
# signals, 5 PIT leading disclosure signals, and 2 PIT forensic accounting proxies.
V2_PARSIMONIOUS_MULTIMODAL_FEATURES: tuple[str, ...] = (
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
MLFeatureSet = Literal["sector_adjusted", "base", "v2_parsimonious_multimodal"]
_FEATURE_SET_MAP: dict[str, tuple[str, ...]] = {
    "sector_adjusted": SECTOR_ADJUSTED_FEATURES,
    "base": BASE_FEATURES,
    "v2_parsimonious_multimodal": V2_PARSIMONIOUS_MULTIMODAL_FEATURES,
}
PriorShiftCalibrationMode = Literal["none", "prior_adjusted_recent8q"]
_VALID_PRIOR_SHIFT_CALIBRATION_MODES: frozenset[str] = frozenset(
    {"none", "prior_adjusted_recent8q"}
)
MODEL_VERSION = "xgboost-layer4b-v3"


def validate_feature_set(feature_set: object) -> MLFeatureSet:
    """Validate a configured ML feature_set name fail-closed."""
    if not isinstance(feature_set, str) or feature_set not in _FEATURE_SET_MAP:
        raise ContractViolationError(
            f"Unsupported feature_set {feature_set!r}; expected one of "
            f"{sorted(_FEATURE_SET_MAP)}."
        )
    return cast(MLFeatureSet, feature_set)


def resolve_feature_set(feature_set: str) -> tuple[str, ...]:
    """Resolve an ML feature_set name to its canonical feature tuple fail-closed."""
    return _FEATURE_SET_MAP[validate_feature_set(feature_set)]


def validate_prior_shift_calibration(mode: object) -> PriorShiftCalibrationMode:
    """Validate a prior_shift_calibration mode fail-closed."""
    if not isinstance(mode, str) or mode not in _VALID_PRIOR_SHIFT_CALIBRATION_MODES:
        raise ContractViolationError(
            f"Unsupported prior_shift_calibration {mode!r}; expected one of "
            f"{sorted(_VALID_PRIOR_SHIFT_CALIBRATION_MODES)}."
        )
    return cast(PriorShiftCalibrationMode, mode)


def resolve_git_commit_sha(start: Path | None = None) -> str:
    """Return the short (12-char) HEAD commit SHA, or ``"unknown"`` if unavailable.

    Never raises: any failure (no ``.git`` above ``start``, git missing, timeout)
    falls back to ``"unknown"`` so manifest writing works in containers without
    a repo checkout — catching every exception here is by design, not a swallow.
    Git is never spawned when no ``.git`` exists above ``start``.
    """
    anchor = (start or Path(__file__).resolve()).resolve()
    directory = anchor if anchor.is_dir() else anchor.parent
    repo_root: Path | None = None
    for candidate in (directory, *directory.parents):
        if (candidate / ".git").exists():
            repo_root = candidate
            break
    if repo_root is None:
        return "unknown"
    try:
        completed = subprocess.run(
            ["git", "rev-parse", "--short=12", "HEAD"],
            cwd=repo_root,
            capture_output=True,
            text=True,
            timeout=2,
            check=False,
        )
    except Exception:
        return "unknown"
    sha = completed.stdout.strip()
    return sha if completed.returncode == 0 and sha else "unknown"


ALTMAN_DISTRESS_CUTOFF = 1.10
PLATT_MIN_SLOPE = 0.15
PLATT_MAX_SLOPE = 5.0
LOGIT_CLIP_RANGE: tuple[float, float] = (-5.0, 5.0)
XGB_MAX_ESTIMATORS = 400
XGB_EARLY_STOPPING_ROUNDS = 25
XGB_MIN_ESTIMATORS = 15
XGB_MAX_REFIT_ESTIMATORS = 300
XGB_DEFAULT_N_ESTIMATORS: int = 60
STOPPING_TIMELY_MIN_RETENTION: float = 0.70
# Constant target weighted odds ratio r = (pos * spw) / neg across inner OOF folds & full train.
# Anchoring base_score = r / (1 + r) keeps the initial log-odds origin invariant across expanding
# folds (preventing XGBoost 2.x base_score=y_tr.mean() drift from distorting Platt calibration)
# while starting at weighted equilibrium from Tree #1 (avoiding max_delta_step floor clipping).
XGB_TARGET_EFFECTIVE_ODDS = 0.15
XGB_EQUILIBRIUM_BASE_SCORE: float = XGB_TARGET_EFFECTIVE_ODDS / (
    1.0 + XGB_TARGET_EFFECTIVE_ODDS
)
XGB_MAX_SCALE_POS_WEIGHT = 20.0
RISK_TIER_QUANTILES: tuple[float, float, float, float] = (0.50, 0.75, 0.90, 0.95)
DEFAULT_RISK_TIER_CUTOFFS: tuple[float, float, float, float] = (
    0.010,
    0.025,
    0.060,
    0.150,
)


def _sigmoid(z: NDArray[np.floating[Any]]) -> NDArray[np.float64]:
    """Numerically stable logistic function on log-odds margins."""
    clipped = np.clip(np.asarray(z, dtype=np.float64), -60.0, 60.0)
    return 1.0 / (1.0 + np.exp(-clipped))


SLD_EM_PRIOR_EPS: float = 1e-6
SLD_EM_DIAGNOSTIC_MAX_ITER: int = 500
RECENT_PREVALENCE_QUARTERS: int = 8
_FLOAT64_TINY: float = float(np.finfo(np.float64).tiny)


def _stable_expit(z: NDArray[np.float64]) -> NDArray[np.float64]:
    """Overflow-free logistic sigmoid matching scipy.special.expit in pure NumPy."""
    out = np.empty_like(z, dtype=np.float64)
    pos = z >= 0.0
    neg = ~pos
    out[pos] = 1.0 / (1.0 + np.exp(-z[pos]))
    exp_neg = np.exp(z[neg])
    out[neg] = exp_neg / (1.0 + exp_neg)
    return out


def _adjust_log_odds(
    p: NDArray[np.float64],
    source_prior: float,
    target_prior: float,
) -> NDArray[np.float64]:
    """Overflow- and underflow-free Bayes-odds shift on interior probabilities in (0, 1)."""
    log_shift = (math.log(target_prior) - math.log1p(-target_prior)) - (
        math.log(source_prior) - math.log1p(-source_prior)
    )
    return _stable_expit(np.log(p) - np.log1p(-p) + log_shift)


def _adjust_interior_probs(
    p_int: NDArray[np.float64],
    one_minus_p_int: NDArray[np.float64],
    *,
    pi_source: float,
    pi_target: float,
) -> NDArray[np.float64]:
    """Apply numerically exact Bayes-odds shift on pre-validated interior probs in (0, 1)."""
    if pi_source == pi_target:
        return p_int
    a = pi_target * (1.0 - pi_source)
    b = pi_source * (1.0 - pi_target)
    if a >= _FLOAT64_TINY and b >= _FLOAT64_TINY:
        num = a * p_int
        term_b = b * one_minus_p_int
        safe = (num >= _FLOAT64_TINY) & (term_b >= _FLOAT64_TINY)
        if bool(np.all(safe)):
            return num / (num + term_b)
        adj_int = np.empty_like(p_int, dtype=np.float64)
        if bool(np.any(safe)):
            adj_int[safe] = num[safe] / (num[safe] + term_b[safe])
        adj_int[~safe] = _adjust_log_odds(p_int[~safe], pi_source, pi_target)
        return adj_int
    return _adjust_log_odds(p_int, pi_source, pi_target)


def _validate_strict_prior(value: object, name: str) -> float:
    """Validate that a prior probability is a finite non-bool real strictly in (0.0, 1.0)."""
    if (
        isinstance(value, (bool, np.bool_))
        or not isinstance(value, numbers.Real)
        or not math.isfinite(float(value))
    ):
        raise ContractViolationError(
            f"{name} must be a finite non-bool real strictly in (0.0, 1.0), got {value!r}."
        )
    fval = float(value)
    if not (0.0 < fval < 1.0):
        raise ContractViolationError(
            f"{name} must lie strictly in (0.0, 1.0), got {fval}."
        )
    return fval


def _validate_probability_vector(
    prob: NDArray[np.floating[Any]] | Sequence[float],
    *,
    allow_empty: bool = True,
) -> NDArray[np.float64]:
    """Validate a 1-D non-bool probability vector with finite values in [0.0, 1.0]."""
    if isinstance(prob, (str, bytes, bytearray, memoryview)):
        raise ContractViolationError(
            "prob must be a 1-D numeric sequence or array of probabilities, not str/buffer."
        )
    if not isinstance(prob, np.ndarray) and isinstance(prob, Sequence):
        for item in prob:
            if isinstance(item, (bool, np.bool_)):
                raise ContractViolationError(
                    "prob must contain numeric probabilities, not booleans."
                )
    try:
        raw: NDArray[Any] = np.asarray(prob)
    except ValueError as exc:
        raise ContractViolationError(
            f"prob must be convertible to a regular 1-D numeric array: {exc}"
        ) from exc
    if raw.ndim != 1:
        raise ContractViolationError(
            f"prob must be 1-D, got {raw.ndim}-D array with shape {raw.shape}."
        )
    if raw.dtype == np.bool_ or raw.dtype.kind not in ("i", "u", "f"):
        raise ContractViolationError(
            f"prob must have real numeric dtype, got {raw.dtype}."
        )
    if raw.size == 0:
        if not allow_empty:
            raise ContractViolationError(
                "prob must contain at least one finite probability."
            )
        return np.empty(0, dtype=np.float64)
    arr = np.array(raw, dtype=np.float64, copy=True)
    if np.any(np.isinf(arr)):
        raise ContractViolationError("prob must not contain +/-inf values.")
    finite = np.isfinite(arr)
    if np.any((arr[finite] < 0.0) | (arr[finite] > 1.0)):
        raise ContractViolationError(
            "All finite entries in prob must lie in [0.0, 1.0]."
        )
    return arr


def adjust_prior_shift_probabilities(
    prob: NDArray[np.floating[Any]] | Sequence[float],
    *,
    source_prior: float,
    target_prior: float,
) -> NDArray[np.float64]:
    """Re-anchor posterior probabilities under prior shift (Saerens et al. 2002, Eq. 2.4).

    Applies the exact Bayes-odds transformation:
    ``logit(p_adj) = logit(p) + ln(pi_target * (1 - pi_source) / (pi_source * (1 - pi_target)))``
    without coarse interior clamping, preserving exact ranking on ``(0, 1)``, exact identity
    when ``source_prior == target_prior``, exact boundary outputs at ``0.0`` and ``1.0``, and
    ``NaN`` positions in-place without mutating caller input.
    """
    pi_source = _validate_strict_prior(source_prior, "source_prior")
    pi_target = _validate_strict_prior(target_prior, "target_prior")
    out = _validate_probability_vector(prob, allow_empty=True)
    if out.size == 0:
        return out
    out[out == 0.0] = 0.0
    if pi_source == pi_target:
        return out

    interior = np.isfinite(out) & (out > 0.0) & (out < 1.0)
    if not np.any(interior):
        return out

    p_int = out[interior]
    out[interior] = _adjust_interior_probs(
        p_int, 1.0 - p_int, pi_source=pi_source, pi_target=pi_target
    )
    return out


def estimate_sld_em_prior(
    prob: NDArray[np.floating[Any]] | Sequence[float],
    *,
    source_prior: float,
    max_iter: int = 100,
    tol: float = 1e-6,
) -> tuple[float, NDArray[np.float64]]:
    """Estimate target prevalence and adjusted probabilities via unlabeled SLD EM.

    Implements Saerens, Latinne & Decaestecker (2002, Section 2.2, Eqs. 2.4-2.5) strictly
    from predicted probabilities ``prob`` and ``source_prior`` (never target labels ``y``).
    Preserves ``NaN`` positions in the returned adjusted probability vector.
    """
    pi_source = _validate_strict_prior(source_prior, "source_prior")
    if (
        isinstance(max_iter, (bool, np.bool_))
        or not isinstance(max_iter, numbers.Integral)
        or int(max_iter) < 1
    ):
        raise ContractViolationError(
            f"max_iter must be a non-bool integer >= 1, got {max_iter!r}."
        )
    if (
        isinstance(tol, (bool, np.bool_))
        or not isinstance(tol, numbers.Real)
        or not math.isfinite(float(tol))
        or float(tol) < 0.0
    ):
        raise ContractViolationError(
            f"tol must be a finite non-bool real >= 0.0, got {tol!r}."
        )
    max_iter_int = int(max_iter)
    tol_float = float(tol)

    prob_arr = _validate_probability_vector(prob, allow_empty=False)
    finite_mask = np.isfinite(prob_arr)
    if not np.any(finite_mask):
        raise ContractViolationError(
            "prob must contain at least one finite probability."
        )
    p_fin = prob_arr[finite_mask]
    n_fin = float(p_fin.size)
    n_ones = float(np.count_nonzero(p_fin == 1.0))
    interior_fin = (p_fin > 0.0) & (p_fin < 1.0)
    p_int = p_fin[interior_fin]
    one_minus_p_int = 1.0 - p_int

    pi_cur = pi_source
    for _ in range(max_iter_int):
        if p_int.size > 0:
            p_int_post = _adjust_interior_probs(
                p_int, one_minus_p_int, pi_source=pi_source, pi_target=pi_cur
            )
            mean_post = (float(np.sum(p_int_post)) + n_ones) / n_fin
        else:
            mean_post = n_ones / n_fin
        pi_next = float(np.clip(mean_post, SLD_EM_PRIOR_EPS, 1.0 - SLD_EM_PRIOR_EPS))
        if abs(pi_next - pi_cur) <= tol_float:
            pi_cur = pi_next
            break
        pi_cur = pi_next

    prob_arr[prob_arr == 0.0] = 0.0
    if pi_cur != pi_source:
        interior_all = finite_mask & (prob_arr > 0.0) & (prob_arr < 1.0)
        if np.any(interior_all):
            p_all_int = prob_arr[interior_all]
            prob_arr[interior_all] = _adjust_interior_probs(
                p_all_int, 1.0 - p_all_int, pi_source=pi_source, pi_target=pi_cur
            )
    return float(pi_cur), prob_arr


def _solve_monotone_mle_intercept(
    raw_margin: NDArray[np.float64],
    y: NDArray[np.int8],
    *,
    slope: float = 1.0,
) -> float:
    """Find the exact 1D MLE intercept minimizing binary cross-entropy of sigmoid(slope * margin + b)."""
    if raw_margin.size == 0 or y.size == 0:
        return 0.0
    scaled_margin = slope * np.asarray(raw_margin, dtype=np.float64)
    finite_mask = np.isfinite(scaled_margin)
    if not np.any(finite_mask):
        return 0.0
    s_fin = scaled_margin[finite_mask]
    y_fin = np.asarray(y, dtype=np.float64)[finite_mask]
    base_rate = float(np.clip(np.mean(y_fin), 1e-6, 1.0 - 1e-6))
    logit_base = float(np.log(base_rate / (1.0 - base_rate)))
    center = -float(np.median(s_fin))
    lower = min(center - 30.0, logit_base - float(np.max(s_fin)) - 1.0)
    upper = max(center + 30.0, logit_base - float(np.min(s_fin)) + 1.0)

    def _bce_loss(intercept: float) -> float:
        z = s_fin + intercept
        return float(np.sum(np.logaddexp(0.0, z) - y_fin * z))

    result = minimize_scalar(
        _bce_loss,
        bounds=(lower, upper),
        method="bounded",
        options={"xatol": 1e-10},
    )
    return float(result.x) if np.isfinite(result.x) else center


def _fit_platt_params(
    raw_margin: NDArray[np.float64],
    y: NDArray[np.int8],
) -> tuple[float, float]:
    """Fit unpenalized 1D Platt scaling on raw_margin with positive slope clamped to [0.15, 5.0] (H-07)."""
    if raw_margin.size == 0 or np.unique(y).size < 2:
        base_rate = float(np.clip(np.mean(y) if y.size > 0 else 0.5, 1e-6, 1.0 - 1e-6))
        return 1.0, float(np.log(base_rate / (1.0 - base_rate)))
    if float(np.std(raw_margin)) < 1e-12:
        return 1.0, _solve_monotone_mle_intercept(raw_margin, y, slope=1.0)
    lr = LogisticRegression(
        penalty=None,
        solver="lbfgs",
        max_iter=1000,
        random_state=42,
    )
    lr.fit(raw_margin[:, None], y)
    raw_slope = float(lr.coef_[0, 0])
    raw_intercept = float(lr.intercept_[0])
    if not np.isfinite(raw_slope) or not np.isfinite(raw_intercept) or raw_slope <= 0.0:
        return 1.0, _solve_monotone_mle_intercept(raw_margin, y, slope=1.0)
    if raw_slope < PLATT_MIN_SLOPE:
        return PLATT_MIN_SLOPE, _solve_monotone_mle_intercept(
            raw_margin, y, slope=PLATT_MIN_SLOPE
        )
    if raw_slope > PLATT_MAX_SLOPE:
        return PLATT_MAX_SLOPE, _solve_monotone_mle_intercept(
            raw_margin, y, slope=PLATT_MAX_SLOPE
        )
    return raw_slope, raw_intercept


class MarginPlattCalibrator:
    """Unpenalized Platt scaling calibrator fitted on 1D log-odds raw_margin with OOF CV."""

    def __init__(self, classifier: Any) -> None:
        self.classifier = classifier
        self.slope: float = 1.0
        self.intercept: float = 0.0
        self.oof_probabilities: NDArray[np.float64] = np.empty(0, dtype=np.float64)
        self.oof_mode: str = "NONE"
        self._is_fitted: bool = False
        self.prior_shift_source_prior: float | None = None
        self.prior_shift_target_prior: float | None = None

    def fit(
        self,
        x_valid: NDArray[np.floating[Any]],
        y_valid: NDArray[np.int8],
        *,
        groups: NDArray[Any] | list[Any] | None = None,
        temporal_frame: pl.DataFrame | None = None,
    ) -> "MarginPlattCalibrator":
        """Compute OOF calibrated probabilities on validation and fit final Platt parameters."""
        raw_margin = np.asarray(
            self.classifier.predict(x_valid, output_margin=True), dtype=np.float64
        )
        return self.fit_margins(
            raw_margin, y_valid, groups=groups, temporal_frame=temporal_frame
        )

    def fit_margins(
        self,
        raw_margin: NDArray[np.floating[Any]],
        y_valid: NDArray[np.int8],
        *,
        groups: NDArray[Any] | list[Any] | None = None,
        temporal_frame: pl.DataFrame | None = None,
        already_purged_oof: bool = False,
    ) -> "MarginPlattCalibrator":
        """Fit OOF and full-fold unpenalized Platt scaling directly on a 1D raw_margin vector."""
        margins = np.asarray(raw_margin, dtype=np.float64).reshape(-1)
        targets = np.asarray(y_valid, dtype=np.int8).reshape(-1)
        if margins.size != targets.size or margins.size == 0:
            raise ContractViolationError(
                "MarginPlattCalibrator requires equal-length nonempty margins and targets."
            )
        min_valid_class = int(min((targets == 0).sum(), (targets == 1).sum()))
        if min_valid_class < 2:
            raise InsufficientModelData(
                "Probability calibration requires at least two observations per class in validation."
            )
        if temporal_frame is not None and temporal_frame.height != len(targets):
            raise ContractViolationError(
                "Calibration temporal frame must align with margins."
            )

        slope, intercept = _fit_platt_params(margins, targets)
        oof_prob: NDArray[np.float64] = np.full(len(targets), np.nan, dtype=np.float64)
        oof_mode = "NONE"
        if temporal_frame is not None:
            try:
                _, split_indices = _build_inner_oof_folds(
                    temporal_frame, targets, calibration=True
                )
            except InsufficientModelData:
                if not already_purged_oof:
                    raise
                oof_prob = _sigmoid(slope * margins + intercept)
                oof_mode = "DIRECT_ON_PURGED_OOF"
            else:
                for tr_idx, te_idx in split_indices:
                    fold_a, fold_b = _fit_platt_params(margins[tr_idx], targets[tr_idx])
                    oof_prob[te_idx] = _sigmoid(fold_a * margins[te_idx] + fold_b)
                oof_mode = "NESTED_TEMPORAL_OOF"

        self.slope, self.intercept = slope, intercept
        self.oof_probabilities = oof_prob
        self.oof_mode = oof_mode
        self._is_fitted = True
        self.prior_shift_source_prior = None
        self.prior_shift_target_prior = None
        return self

    def set_prior_shift(
        self, source_prior: float, target_prior: float
    ) -> "MarginPlattCalibrator":
        """Attach Saerens (2002) prior-shift anchors strictly in (0.0, 1.0) atomically."""
        validated_source = _validate_strict_prior(source_prior, "source_prior")
        validated_target = _validate_strict_prior(target_prior, "target_prior")
        self.prior_shift_source_prior = validated_source
        self.prior_shift_target_prior = validated_target
        return self

    def predict_margin_proba(
        self,
        raw_margin: NDArray[np.floating[Any]],
        *,
        apply_prior_shift: bool = True,
    ) -> NDArray[np.float64]:
        """Map raw_margin (log-odds) to calibrated [P(y=0), P(y=1)] probabilities."""
        if not self._is_fitted:
            raise ContractViolationError(
                "Fit MarginPlattCalibrator before predicting probabilities."
            )
        margins = np.asarray(raw_margin, dtype=np.float64).reshape(-1)
        p1 = _sigmoid(self.slope * margins + self.intercept)
        if apply_prior_shift:
            source_prior = getattr(self, "prior_shift_source_prior", None)
            target_prior = getattr(self, "prior_shift_target_prior", None)
            if source_prior is not None and target_prior is not None:
                p1 = adjust_prior_shift_probabilities(
                    p1,
                    source_prior=source_prior,
                    target_prior=target_prior,
                )
        return np.column_stack([1.0 - p1, p1])

    def predict_proba(
        self,
        matrix: NDArray[np.floating[Any]],
        *,
        apply_prior_shift: bool = True,
    ) -> NDArray[np.float64]:
        """Predict raw_margin from classifier and map to calibrated [P(y=0), P(y=1)]."""
        if not self._is_fitted:
            raise ContractViolationError(
                "Fit MarginPlattCalibrator before predicting probabilities."
            )
        raw_margin = np.asarray(
            self.classifier.predict(matrix, output_margin=True), dtype=np.float64
        )
        return self.predict_margin_proba(
            raw_margin, apply_prior_shift=apply_prior_shift
        )


@dataclass(frozen=True)
class TrainingResult:
    """Fitted models, fair 3-model Platt calibrators, feature contract and OOF metrics."""

    features: tuple[str, ...]
    preprocessor: CrossSectionalPreprocessor
    classifier: Any
    calibrated: Any
    baseline_logit: Any
    validation_metrics: dict[str, dict[str, float | None]]
    f2_thresholds: dict[str, float] = field(default_factory=dict)
    platt_slope: float = 1.0
    platt_intercept: float = 0.0
    oof_validation_metrics: dict[str, float | None] = field(default_factory=dict)
    logit_preprocessor: CrossSectionalPreprocessor | None = None
    calibrated_altman: MarginPlattCalibrator | None = None
    calibrated_logit: MarginPlattCalibrator | None = None
    train_prevalence: float = 0.0
    best_n_estimators: int = 100
    scale_pos_weight: float = 1.0
    min_child_weight: float = 10.0
    oof_strategy: str = "VALIDATION_HOLD_OUT"
    oof_sample_count: int = 0
    oof_positive_count: int = 0
    oof_calibrated_probs: NDArray[np.float64] = field(
        default_factory=lambda: np.empty(0, dtype=np.float64)
    )
    oof_targets: NDArray[np.int8] = field(
        default_factory=lambda: np.empty(0, dtype=np.int8)
    )
    altman_platt_slope: float = 1.0
    altman_platt_intercept: float = 0.0
    logit_platt_slope: float = 1.0
    logit_platt_intercept: float = 0.0
    risk_tier_cutoffs: tuple[float, float, float, float] = DEFAULT_RISK_TIER_CUTOFFS
    temporal_validation_windows: dict[str, list[str] | int | str] = field(
        default_factory=dict
    )
    tt99_mrm_gate: dict[str, Any] = field(default_factory=dict)
    calibration_prevalence: float | None = None
    prior_shift_calibration: PriorShiftCalibrationMode = "none"
    prior_shift_applied: bool = False
    prior_shift_target_prior: float | None = None
    prior_shift_recent_8q_window: dict[str, Any] = field(default_factory=dict)

    def __setstate__(self, state: dict[str, Any]) -> None:
        """Hydrate missing defaulted fields when unpickling legacy TrainingResult artifacts."""
        if not isinstance(state, Mapping):
            raise TypeError(
                f"Unsupported TrainingResult pickle state type: {type(state).__name__}"
            )
        for f in fields(self):
            if f.name in state:
                val: Any = state[f.name]
            elif f.default is not MISSING:
                val = f.default
            elif f.default_factory is not MISSING:
                val = f.default_factory()
            else:
                raise ValueError(
                    f"Legacy TrainingResult pickle missing required field {f.name!r}."
                )
            object.__setattr__(self, f.name, val)


def compute_ttc_risk_tier_cutoffs(
    oof_probs: NDArray[np.floating[Any]],
    *,
    base_rate: float,
) -> tuple[float, float, float, float]:
    """Freeze 4 strictly increasing Through-the-Cycle PD cutoffs (R1..R5) via Bayes LR Master Scale."""
    del oof_probs
    return _rating_scale.compute_bayes_lr_master_scale_cutoffs(base_rate=base_rate)


def assign_risk_tiers(
    probs: NDArray[np.floating[Any]],
    cutoffs: tuple[float, float, float, float],
) -> list[str | None]:
    """Assign Through-the-Cycle absolute credit tiers R1..R5 using frozen PD cutoffs (H-07)."""
    c1, c2, c3, c4 = cutoffs
    values = np.asarray(probs, dtype=np.float64).reshape(-1)
    tiers: list[str | None] = []
    for raw in values:
        val = float(raw)
        if not np.isfinite(val):
            tiers.append(None)
        elif val < c1:
            tiers.append("R1")
        elif val < c2:
            tiers.append("R2")
        elif val < c3:
            tiers.append("R3")
        elif val < c4:
            tiers.append("R4")
        else:
            tiers.append("R5")
    return tiers


def compute_cross_sectional_risk_percentile(frame: pl.DataFrame) -> pl.DataFrame:
    """Compute PIT cross-sectional risk_market_percentile (0..100) within each reporting period."""
    if frame.is_empty() or "calibrated_distress_prob" not in frame.columns:
        return frame
    group_cols = [
        col
        for col in ("statement_scope", "period_type", "period_end_date")
        if col in frame.columns
    ]
    finite_prob = (
        pl.when(pl.col("calibrated_distress_prob").is_finite())
        .then(pl.col("calibrated_distress_prob").cast(pl.Float64))
        .otherwise(pl.lit(None, dtype=pl.Float64))
    )
    if group_cols:
        rank_expr = finite_prob.rank(method="average").over(group_cols)
        count_expr = finite_prob.count().over(group_cols)
    else:
        rank_expr = finite_prob.rank(method="average")
        count_expr = finite_prob.count()
    pct_expr = (
        pl.when(finite_prob.is_not_null() & (count_expr > 0))
        .then((100.0 * rank_expr / count_expr.cast(pl.Float64)).clip(0.0, 100.0))
        .otherwise(pl.lit(None, dtype=pl.Float64))
        .alias("risk_market_percentile")
    )
    return frame.with_columns(pct_expr)


def evaluate_risk_tier_reliability(
    y: NDArray[np.int8],
    probs: NDArray[np.floating[Any]],
    cutoffs: tuple[float, float, float, float],
    *,
    assigned_tiers: Sequence[str | None] | None = None,
) -> dict[str, Any]:
    """Summarize empirical event rate and mean predicted PD across R1..R5 tiers."""
    y_arr = np.asarray(y, dtype=np.int8).reshape(-1)
    p_arr = np.asarray(probs, dtype=np.float64).reshape(-1)
    if assigned_tiers is not None and len(assigned_tiers) != len(y_arr):
        raise ContractViolationError(
            "assigned_tiers length must match y and probs in evaluate_risk_tier_reliability."
        )
    finite = np.isfinite(p_arr)
    y_fin = y_arr[finite]
    p_fin = p_arr[finite]
    tiers: list[str | None] = (
        [t for t, keep in zip(assigned_tiers, finite, strict=True) if keep]
        if assigned_tiers is not None
        else assign_risk_tiers(p_fin, cutoffs)
    )
    n_total = max(1, len(y_fin))
    rows: list[dict[str, Any]] = []
    observed_rates: list[float] = []
    for label in RISK_TIER_LABELS:
        mask = np.array([t == label for t in tiers], dtype=bool)
        cnt = int(mask.sum())
        pos = int((y_fin[mask] == 1).sum()) if cnt > 0 else 0
        emp_rate = float(pos / cnt) if cnt > 0 else None
        mean_pd = float(np.mean(p_fin[mask])) if cnt > 0 else None
        if emp_rate is not None:
            observed_rates.append(emp_rate)
        rows.append(
            {
                "risk_tier": label,
                "count": cnt,
                "share": float(cnt / n_total) if len(y_fin) > 0 else 0.0,
                "positive_count": pos,
                "empirical_event_rate": emp_rate,
                "mean_predicted_pd": mean_pd,
            }
        )
    monotone_non_decreasing = all(
        observed_rates[i] <= observed_rates[i + 1] + 1e-12
        for i in range(len(observed_rates) - 1)
    )
    return {
        "cutoffs": {
            "R2_min_pd": cutoffs[0],
            "R3_min_pd": cutoffs[1],
            "R4_min_pd": cutoffs[2],
            "R5_min_pd": cutoffs[3],
        },
        "tiers": rows,
        "is_monotone_non_decreasing": monotone_non_decreasing,
    }


def _model_features(
    features: tuple[str, ...], prep: CrossSectionalPreprocessor
) -> tuple[str, ...]:
    return (*features, *prep.indicators)


def _constraints(features: tuple[str, ...]) -> tuple[int, ...]:
    indicators = {name for name in features if name.endswith("_missing")}
    unknown = (
        set(features)
        - NEGATIVE
        - POSITIVE
        - UNCONSTRAINED
        - set(ABLATION_CANDIDATE_MONOTONE_CONSTRAINTS)
        - indicators
    )
    if unknown:
        raise ContractViolationError(
            f"No monotonicity rule defined for features: {sorted(unknown)}"
        )
    return tuple(
        -1
        if name in NEGATIVE
        else 1
        if name in POSITIVE
        else 0
        if name in UNCONSTRAINED or name in indicators
        else ABLATION_CANDIDATE_MONOTONE_CONSTRAINTS[name]
        for name in features
    )


def _compute_xgb_regularization(pos_count: int, neg_count: int) -> tuple[float, float]:
    """Compute fold-invariant equilibrium scale_pos_weight and leaf-floor min_child_weight.

    Sets ``scale_pos_weight = clamp(r * neg / pos, 1.0, XGB_MAX_SCALE_POS_WEIGHT)`` with
    constant target weighted odds ``r = XGB_TARGET_EFFECTIVE_ODDS`` so every expanding inner OOF
    fold and full-train refit share the same weighted prior ``XGB_EQUILIBRIUM_BASE_SCORE``.
    Scales ``min_child_weight`` proportionally to ``0.25 * scale_pos_weight`` so single-positive
    leaves remain mathematically forbidden.
    """
    total = max(1, pos_count + neg_count)
    raw_imbalance = (
        float(neg_count / max(1, pos_count)) if neg_count > pos_count else 1.0
    )
    scale_pos_weight = float(
        min(
            XGB_MAX_SCALE_POS_WEIGHT,
            max(1.0, XGB_TARGET_EFFECTIVE_ODDS * raw_imbalance),
        )
    )
    # Single positive max Hessian is 0.25 * scale_pos_weight. Require >= k_pos_per_leaf
    # positive-equivalent samples per leaf (>= 2.0 on tiny fixtures, up to 5.0 on real data).
    k_pos_per_leaf = min(5.0, max(2.0, 0.20 * float(pos_count)))
    min_base_weight = min(10.0, max(2.0, 0.05 * float(total)))
    min_child_weight = float(
        max(min_base_weight, k_pos_per_leaf * 0.25 * scale_pos_weight)
    )
    return scale_pos_weight, min_child_weight


def _compute_xgb_base_score(
    pos_count: int, neg_count: int, scale_pos_weight: float
) -> float:
    """Return the exact weighted-class equilibrium prior for XGBoost's initial margin.

    For imbalanced distress folds (``neg / pos`` in ``[1/r, 20/r]``), this equals the
    constant ``XGB_EQUILIBRIUM_BASE_SCORE = r / (1 + r)`` across every expanding inner OOF
    fold and full-train refit. For balanced datasets (``scale_pos_weight == 1.0``), it equals
    the true class proportion so Tree #1 always starts at weighted equilibrium.
    """
    weighted_pos = float(max(1, pos_count)) * float(scale_pos_weight)
    denom = weighted_pos + float(max(1, neg_count))
    return float(np.clip(weighted_pos / denom, 0.05, 0.95))


def _make_xgb_classifier(
    *,
    model_features: tuple[str, ...],
    scale_pos_weight: float,
    min_child_weight: float,
    n_estimators: int,
    base_score: float = XGB_EQUILIBRIUM_BASE_SCORE,
    early_stopping_rounds: int | None = None,
) -> Any:
    from xgboost import XGBClassifier

    kwargs: dict[str, Any] = {
        "objective": "binary:logistic",
        # Anchor initial margin at exact weighted equilibrium across all expanding inner OOF
        # folds and full-train refit (zero fold-prevalence origin shift into Platt calibration,
        # zero Hessian starvation at low prevalence, and zero max_delta_step floor clipping).
        "base_score": float(base_score),
        "max_depth": 3,
        "min_child_weight": min_child_weight,
        "subsample": 0.75,
        "colsample_bytree": 0.7,
        "learning_rate": 0.03,
        "n_estimators": n_estimators,
        "max_delta_step": 1.0,
        "reg_lambda": 10.0,
        "reg_alpha": 1.5,
        "scale_pos_weight": scale_pos_weight,
        "eval_metric": "aucpr",
        "monotone_constraints": _constraints(model_features),
        "random_state": 42,
        "n_jobs": 1,
    }
    if early_stopping_rounds is not None:
        kwargs["early_stopping_rounds"] = early_stopping_rounds
    return XGBClassifier(**kwargs)


def _make_logit_classifier() -> Any:
    """Shumway (2001) discrete-time hazard L2 logistic regression baseline."""
    return LogisticRegression(
        penalty="l2",
        C=0.1,
        class_weight="balanced",
        max_iter=1000,
        random_state=42,
    )


def _build_inner_oof_folds(
    train: pl.DataFrame,
    y_train: NDArray[np.int8],
    *,
    calibration: bool = False,
) -> tuple[str, list[tuple[NDArray[np.intp], NDArray[np.intp]]]]:
    """Build inner Purged Temporal OOF folds inside train, without any shuffled/grouped fallback."""
    n_rows = len(y_train)
    all_idx = np.arange(n_rows, dtype=np.intp)

    # Priority 1: Purged Expanding Temporal OOF when temporal columns span enough history
    if {"period_end_date", "_period_available_at", "label_available_at"} <= set(
        train.columns
    ):
        obs = train.get_column("period_end_date").cast(pl.Date).to_numpy()
        avail = train.get_column("_period_available_at").cast(pl.Date).to_numpy()
        label_avail = train.get_column("label_available_at").cast(pl.Date).to_numpy()
        unique_dates = np.unique(obs)
        if unique_dates.size >= 4:
            issuers_arr = (
                train.get_column("issuer_id").to_numpy()
                if "issuer_id" in train.columns
                else None
            )
            n_blocks = min(40, unique_dates.size)
            blocks = [b for b in np.array_split(unique_dates, n_blocks) if b.size > 0]
            temporal_folds: list[tuple[NDArray[np.intp], NDArray[np.intp]]] = []
            for block in blocks[1:]:
                val_start = block[0]
                val_end = block[-1]
                va_mask = (obs >= val_start) & (obs <= val_end)
                tr_mask = (
                    (obs < val_start)
                    & (avail <= val_start)
                    & (label_avail <= val_start)
                )
                tr_idx = all_idx[tr_mask]
                va_idx = all_idx[va_mask]
                if tr_idx.size < 4 or va_idx.size < 2:
                    continue
                y_tr = y_train[tr_idx]
                if int((y_tr == 1).sum()) < 2 or int((y_tr == 0).sum()) < 2:
                    continue
                if issuers_arr is not None:
                    tr_pos_iss = len(set(issuers_arr[tr_idx][y_tr == 1].tolist()))
                    if tr_pos_iss < 2:
                        continue
                temporal_folds.append((tr_idx, va_idx))

            if temporal_folds:
                return "PURGED_TEMPORAL_OOF", temporal_folds

    raise InsufficientModelData(
        "Insufficient purged temporal history; shuffled/grouped CV is forbidden."
    )


def _has_observed_feature_medians(
    frame: pl.DataFrame, features: tuple[str, ...]
) -> bool:
    """Return True only when every feature has at least one finite observed value.

    Mirrors ``CrossSectionalPreprocessor.fit`` / ``_clean`` (which casts numeric
    and ``pl.Boolean`` features to ``pl.Float64`` before checking ``is_finite``,
    raising ``InsufficientModelData`` when any median is ``None``) and fails
    closed on non-numeric, non-boolean dtypes (matching ``_extract_feature_float64``).
    A frame whose training rows lack finite observed values for even one feature
    can never be fitted, so it is not a valid stopping fold.
    """
    if frame.is_empty():
        return False
    for name in features:
        if name not in frame.columns:
            return False
        dtype = frame.schema[name]
        if dtype == pl.Null:
            return False
        if not (dtype.is_numeric() or dtype == pl.Boolean):
            raise ContractViolationError(
                f"Feature column {name!r} must be numeric or boolean, got {dtype}."
            )
        if frame.filter(pl.col(name).cast(pl.Float64).is_finite()).height == 0:
            return False
    return True


def _select_valid_stopping_folds(
    train: pl.DataFrame,
    y_train: NDArray[np.int8],
    inner_folds: list[tuple[NDArray[np.intp], NDArray[np.intp]]],
    *,
    features: tuple[str, ...],
    max_stopping_folds: int = 1,
) -> list[tuple[NDArray[np.intp], NDArray[np.intp]]]:
    """Select the earliest preprocessor-valid purged temporal stopping folds.

    Walks ``inner_folds`` in chronological order and keeps at most
    ``max_stopping_folds`` folds satisfying all three conditions: (1) the
    validation block holds both classes, (2) the training block has at least
    one finite observed value per feature (so ``CrossSectionalPreprocessor.fit``
    can learn medians), and (3) aggregate surviving calibration folds
    (``min(period_end_date) >= cutoff``) hold at least 2 observations per class.

    Ruling R16 Amendment (unified timely-filer PIT retention): evaluates both the
    full stopping fold and the earliest timely-filer subset retaining at least
    ``STOPPING_TIMELY_MIN_RETENTION`` (70%) of ``va_idx`` (with ``min_class >= 2``
    and aggregate surviving calibration ``min_class >= 2``). Selects the timely
    subset whenever ``full_cutoff`` is invalid OR the timely subset unlocks
    strictly more post-maturity calibration folds than ``full_cutoff`` (eliminating
    1-outlier pre-emption while guaranteeing zero lookahead:
    ``max(early_stopping.label_available_at) <= min(calibration.period_end_date)``).
    Never falls back to random, shuffled, or grouped CV.
    """
    selected: list[tuple[NDArray[np.intp], NDArray[np.intp]]] = []
    period_end_dates: list[date | None] = (
        train.get_column("period_end_date").to_list()
        if "period_end_date" in train.columns
        else [None] * train.height
    )
    label_avail_dates: list[date | None] = (
        train.get_column("label_available_at").to_list()
        if "label_available_at" in train.columns
        else [None] * train.height
    )

    fold_min_period_end: list[date | None] = []
    fold_class_counts: list[tuple[int, int]] = []
    for _, va_idx in inner_folds:
        va_pends = [
            d
            for idx in va_idx.tolist()
            if isinstance((d := period_end_dates[idx]), date)
        ]
        fold_min_period_end.append(min(va_pends) if va_pends else None)
        y_va = y_train[va_idx]
        fold_class_counts.append((int((y_va == 0).sum()), int((y_va == 1).sum())))

    def _surviving_cal_stats(later_start_pos: int, cutoff: date) -> tuple[int, int]:
        cal_folds = 0
        neg_total = 0
        pos_total = 0
        for j in range(later_start_pos, len(inner_folds)):
            later_min = fold_min_period_end[j]
            if later_min is not None and later_min >= cutoff:
                cal_folds += 1
                n0, n1 = fold_class_counts[j]
                neg_total += n0
                pos_total += n1
        return cal_folds, min(neg_total, pos_total)

    for fold_idx, (tr_idx, va_idx) in enumerate(inner_folds):
        if len(selected) >= max_stopping_folds:
            break
        if np.unique(y_train[va_idx]).size != 2:
            continue
        if not _has_observed_feature_medians(train[tr_idx.tolist()], features):
            continue
        later_start = fold_idx + 1
        if later_start >= len(inner_folds):
            continue

        va_list = va_idx.tolist()
        va_avails = [
            d for idx in va_list if isinstance((d := label_avail_dates[idx]), date)
        ]
        full_cal_folds = 0
        full_valid = False
        if len(va_avails) == len(va_list) and va_avails:
            full_cutoff = max(va_avails)
            full_cal_folds, full_cal_min_class = _surviving_cal_stats(
                later_start, full_cutoff
            )
            full_valid = full_cal_folds >= 1 and full_cal_min_class >= 2

        # Timely-filer PIT path (Ruling R16 Amendment): require >= 70% fold
        # retention, >= 2 observations per class in the stopping subset, and
        # >= 2 observations per class across surviving calibration folds.
        min_timely_rows = math.ceil(STOPPING_TIMELY_MIN_RETENTION * len(va_list))
        best_timely_va_idx: NDArray[np.intp] | None = None
        best_timely_cal_folds = 0
        for j in range(later_start, len(inner_folds)):
            cal_start = fold_min_period_end[j]
            if cal_start is None:
                continue
            timely_list = [
                idx
                for idx in va_list
                if isinstance((d := label_avail_dates[idx]), date) and d <= cal_start
            ]
            if len(timely_list) < min_timely_rows:
                continue
            timely_va_idx = np.asarray(timely_list, dtype=np.intp)
            y_timely = y_train[timely_va_idx]
            if (
                np.unique(y_timely).size != 2
                or min(int((y_timely == 0).sum()), int((y_timely == 1).sum())) < 2
            ):
                continue
            timely_avails = [
                d
                for idx in timely_list
                if isinstance((d := label_avail_dates[idx]), date)
            ]
            if not timely_avails:
                continue
            timely_cutoff = max(timely_avails)
            timely_cal_folds, timely_cal_min_class = _surviving_cal_stats(
                later_start, timely_cutoff
            )
            if timely_cal_folds >= 1 and timely_cal_min_class >= 2:
                best_timely_va_idx = timely_va_idx
                best_timely_cal_folds = timely_cal_folds
                break

        if best_timely_va_idx is not None and (
            not full_valid or best_timely_cal_folds > full_cal_folds
        ):
            selected.append((tr_idx, best_timely_va_idx))
        elif full_valid:
            selected.append((tr_idx, va_idx))
    return selected


def _optimal_f2_threshold(y: NDArray[np.int8], score: NDArray[np.float64]) -> float:
    """Select the F2-maximizing operating threshold strictly on validation/OOF in O(N log N).

    Uses Lipton, Elkan & Naryanaswamy (ECML-PKDD 2014) exact sort-and-scan via
    ``precision_recall_curve`` (evaluates ``score >= threshold`` for every unique score).
    """
    finite = np.isfinite(score)
    y_fin = y[finite]
    s_fin = score[finite]
    if y_fin.size == 0 or np.unique(y_fin).size < 2:
        return 0.5
    precisions, recalls, thresholds = precision_recall_curve(y_fin, s_fin)
    if thresholds.size == 0:
        return 0.5
    p_thr = precisions[:-1]
    r_thr = recalls[:-1]
    denom = 4.0 * p_thr + r_thr
    f2 = np.where(
        denom > 0.0, (5.0 * p_thr * r_thr) / np.where(denom > 0.0, denom, 1.0), 0.0
    )
    best_idx = int(np.argmax(f2))
    return float(thresholds[best_idx])


def _resolve_per_row_array(
    value: float | NDArray[np.floating[Any]],
    finite: NDArray[np.bool_],
    name: str,
) -> float | NDArray[np.float64]:
    """Resolve a scalar or per-observation array against the finite-score mask.

    Scalars pass through unchanged. Arrays must match either the pre-mask
    length (``finite.size``) — in which case only the finite rows are kept —
    or the post-mask length (``finite.sum()``), in which case they are used
    as-is. Any other length is a contract violation (fail-closed), never
    silently broadcast.
    """
    if isinstance(value, np.ndarray):
        arr = np.asarray(value, dtype=np.float64).reshape(-1)
        if arr.size == finite.size:
            return arr[finite]
        if arr.size == int(finite.sum()):
            return arr
        raise ContractViolationError(f"Per-observation {name} length must match y.")
    return float(value)


def _metrics(
    y: NDArray[np.int8],
    score: NDArray[np.float64],
    *,
    f2_threshold: float | NDArray[np.floating[Any]] = 0.5,
    reference_prevalence: float | NDArray[np.floating[Any]] | None = None,
) -> dict[str, float | None]:
    finite = np.isfinite(score)
    thr = _resolve_per_row_array(f2_threshold, finite, "f2_threshold")
    y = y[finite]
    score = score[finite]
    if y.size == 0 or np.unique(y).size < 2:
        return {
            "pr_auc": None,
            "roc_auc": None,
            "brier_score": None,
            "brier_skill_score": None,
            "f2_score": None,
            "recall_at_top_5_percent": None,
            "recall_at_top_10_percent": None,
        }
    order = np.argsort(-score, kind="mergesort")
    cutoff_5 = max(1, int(np.ceil(len(score) * 0.05)))
    cutoff_10 = max(1, int(np.ceil(len(score) * 0.10)))
    total_pos = max(1, int(y.sum()))
    brier = float(brier_score_loss(y, score))
    # GATE-ML-3 / H-07: BSS climatology uses strictly historical train_prevalence
    # (scalar for a single fold, or per-row PIT train_prevalence_Y for pooled walk-forward),
    # NEVER y_test.mean() or future folds' prevalences.
    bss: float | None = None
    if reference_prevalence is not None:
        ref_resolved = _resolve_per_row_array(
            reference_prevalence, finite, "reference_prevalence"
        )
        if isinstance(ref_resolved, np.ndarray):
            if np.all(np.isfinite(ref_resolved)):
                clim_brier = float(brier_score_loss(y, np.clip(ref_resolved, 0.0, 1.0)))
                if clim_brier > 1e-12:
                    bss = float(1.0 - brier / clim_brier)
        elif np.isfinite(ref_resolved):
            p0 = float(np.clip(ref_resolved, 0.0, 1.0))
            clim_brier = float(
                brier_score_loss(y, np.full(len(y), p0, dtype=np.float64))
            )
            if clim_brier > 1e-12:
                bss = float(1.0 - brier / clim_brier)
    return {
        "pr_auc": float(average_precision_score(y, score)),
        "roc_auc": float(roc_auc_score(y, score)),
        "brier_score": brier,
        "brier_skill_score": bss,
        "f2_score": float(fbeta_score(y, score >= thr, beta=2, zero_division=0)),
        "recall_at_top_5_percent": float(y[order[:cutoff_5]].sum() / total_pos),
        "recall_at_top_10_percent": float(y[order[:cutoff_10]].sum() / total_pos),
    }


def _altman_margin(score: NDArray[np.floating[Any]]) -> NDArray[np.float64]:
    """Negated Altman Z'' margin centered at 1.10 so larger values indicate higher risk."""
    values = np.asarray(score, dtype=np.float64)
    return -(values - ALTMAN_DISTRESS_CUTOFF)


def _altman_probability(score: NDArray[np.floating[Any]]) -> NDArray[np.float64]:
    """Map Altman Z'' monotonically to [0, 1] centered at the 1.10 distress zone cutoff."""
    return _sigmoid(_altman_margin(score))


def _prepare_eval_fold(fold: pl.DataFrame, *, target: str) -> pl.DataFrame:
    if fold.filter(pl.col("accounting_regime").ne("CORPORATE").fill_null(True)).height:
        raise ContractViolationError("Supervised models accept corporate records only.")
    filtered = fold
    if "already_distressed_at_t" in filtered.columns:
        filtered = filtered.filter(~pl.col("already_distressed_at_t").fill_null(True))
    return filtered.filter(pl.col(target).is_not_null())


def _score_three_models(
    result: TrainingResult,
    fold: pl.DataFrame,
    *,
    target: str,
    apply_prior_shift: bool = True,
) -> tuple[
    NDArray[np.int8],
    NDArray[np.float64],
    NDArray[np.float64],
    NDArray[np.float64],
    NDArray[np.bool_],
]:
    y = fold[target].to_numpy().astype(np.int8)
    matrix_xgb = result.preprocessor.transform(fold).select(result.features).to_numpy()
    logit_prep = (
        result.logit_preprocessor
        if result.logit_preprocessor is not None
        else result.preprocessor
    )
    matrix_logit = logit_prep.transform(fold).select(result.features).to_numpy()

    if result.calibrated_logit is not None:
        logit_margin = np.asarray(
            result.baseline_logit.decision_function(matrix_logit), dtype=np.float64
        )
        if isinstance(result.calibrated_logit, MarginPlattCalibrator):
            logit_prob = np.asarray(
                result.calibrated_logit.predict_margin_proba(
                    logit_margin, apply_prior_shift=apply_prior_shift
                )[:, 1],
                dtype=np.float64,
            )
        else:
            logit_prob = np.asarray(
                result.calibrated_logit.predict_margin_proba(logit_margin)[:, 1],
                dtype=np.float64,
            )
    else:
        logit_prob = np.asarray(
            result.baseline_logit.predict_proba(matrix_logit)[:, 1], dtype=np.float64
        )

    if isinstance(result.calibrated, MarginPlattCalibrator):
        xgb_prob = np.asarray(
            result.calibrated.predict_proba(
                matrix_xgb, apply_prior_shift=apply_prior_shift
            )[:, 1],
            dtype=np.float64,
        )
    else:
        xgb_prob = np.asarray(
            result.calibrated.predict_proba(matrix_xgb)[:, 1], dtype=np.float64
        )
    raw_altman = np.asarray(
        fold.get_column("altman_z_double_prime").to_numpy(), dtype=np.float64
    )
    altman_finite = np.isfinite(raw_altman)
    altman_prob = np.full(len(raw_altman), np.nan, dtype=np.float64)
    if np.any(altman_finite):
        if isinstance(result.calibrated_altman, MarginPlattCalibrator):
            altman_prob[altman_finite] = result.calibrated_altman.predict_margin_proba(
                _altman_margin(raw_altman[altman_finite]),
                apply_prior_shift=apply_prior_shift,
            )[:, 1]
        elif result.calibrated_altman is not None:
            altman_prob[altman_finite] = result.calibrated_altman.predict_margin_proba(
                _altman_margin(raw_altman[altman_finite])
            )[:, 1]
        else:
            altman_prob[altman_finite] = _altman_probability(raw_altman[altman_finite])

    common_mask = altman_finite & np.isfinite(logit_prob) & np.isfinite(xgb_prob)
    return y, altman_prob, logit_prob, xgb_prob, common_mask


def train_distress_model(
    train: pl.DataFrame,
    validation: pl.DataFrame | None = None,
    *,
    features: tuple[str, ...] = BASE_FEATURES,
    target: str = "distress_target",
    min_unique_positive_issuers: int = 3,
    peer_group_col: str = INDUSTRY,
    prior_shift_calibration: PriorShiftCalibrationMode = "none",
    calibration_cutoff: date | None = None,
) -> TrainingResult:
    """Fit anti-overfit Monotone XGBoost, clipped Logit, and fair 3-model Platt calibration.

    Primary 2-Way mode (``validation is None``, B-02):
      - Runs inner Purged Temporal OOF CV inside ``train`` (fail closed on insufficient history).
      - Pass 1 activates real ``early_stopping_rounds`` (``eval_metric="aucpr"``) to select
        ``best_n_estimators``.
      - Pass 2 computes clean inner OOF margins for all 3 models (Altman Z'', Shumway Logit
        with ``clip_range=(-5.0, 5.0)``, and Monotone XGBoost with ``min_child_weight`` scaled
        to ``scale_pos_weight``) and fits unpenalized ``MarginPlattCalibrator(penalty=None)``
        identically for all 3 models on the same common sample.

    Legacy 3-Way mode (``validation is not None``):
      - Selects ``best_n_estimators`` via inner OOF inside ``train``, fits final models on
        ``train``; the explicit validation holdout is evaluated without fitting on it.
    """
    resolved_prior_shift = validate_prior_shift_calibration(prior_shift_calibration)
    if calibration_cutoff is not None and type(calibration_cutoff) is not date:
        raise ContractViolationError(
            "calibration_cutoff must be a datetime.date instance or None."
        )
    if train.is_empty():
        raise ContractViolationError(
            "Supervised training requires a nonempty train set."
        )
    if validation is not None and validation.is_empty():
        raise ContractViolationError(
            "Supervised training requires nonempty train and validation sets."
        )
    if set(features) - set(train.columns) or (
        validation is not None and set(features) - set(validation.columns)
    ):
        raise ContractViolationError(
            "Supervised input is missing one or more configured features."
        )
    if not features or len(set(features)) != len(features):
        raise ContractViolationError("Supervised features must be nonempty and unique.")
    if target not in train.columns or (
        validation is not None and target not in validation.columns
    ):
        raise ContractViolationError(
            f"Supervised input is missing target column {target!r}."
        )
    required = {
        "accounting_regime",
        "altman_z_double_prime",
        "_period_available_at",
        "statement_scope",
        "taxonomy_version",
        "label_available_at",
        "period_end_date",
        target,
    }
    if required - set(train.columns) or (
        validation is not None and required - set(validation.columns)
    ):
        raise ContractViolationError(
            "Supervised inputs require corporate regime and the Altman baseline feature."
        )
    for fold in (train, validation):
        if fold is not None and any(
            fold[name].null_count() or fold.schema[name] != pl.Date
            for name in (
                "period_end_date",
                "_period_available_at",
                "label_available_at",
            )
        ):
            raise ContractViolationError(
                "Feature and label maturity dates must be known for all labeled training rows."
            )
    train = _prepare_eval_fold(train, target=target)
    if validation is not None:
        validation = _prepare_eval_fold(validation, target=target)
    if train.is_empty() or (validation is not None and validation.is_empty()):
        raise ContractViolationError(
            "Onset filtering left an empty train or validation fold."
        )
    y_train = train[target].to_numpy().astype(np.int8)
    if np.unique(y_train).size != 2:
        raise ContractViolationError(
            "Train fold requires both distress target classes."
        )
    if "issuer_id" in train.columns:
        unique_pos_issuers = (
            train.filter(pl.col(target) == 1)
            .get_column("issuer_id")
            .drop_nulls()
            .n_unique()
        )
        if unique_pos_issuers < min_unique_positive_issuers:
            raise InsufficientModelData(
                f"Supervised training requires at least {min_unique_positive_issuers} "
                f"unique positive issuers in train, got {unique_pos_issuers}."
            )
    scopes = set(train.get_column("statement_scope").drop_nulls().to_list())
    if len(scopes) != 1 or train.get_column("statement_scope").null_count():
        raise ContractViolationError(
            "Train fold requires one non-null statement_scope."
        )
    taxonomies = set(train.get_column("taxonomy_version").drop_nulls().to_list())
    if len(taxonomies) != 1 or train.get_column("taxonomy_version").null_count():
        raise ContractViolationError(
            "Train fold requires one non-null taxonomy_version."
        )
    if validation is not None:
        valid_scopes = set(
            validation.get_column("statement_scope").drop_nulls().to_list()
        )
        if (
            scopes != valid_scopes
            or validation.get_column("statement_scope").null_count()
        ):
            raise ContractViolationError(
                "Train and validation require one identical statement_scope."
            )
        valid_taxonomies = set(
            validation.get_column("taxonomy_version").drop_nulls().to_list()
        )
        if (
            len(valid_taxonomies) != 1
            or taxonomies != valid_taxonomies
            or validation.get_column("taxonomy_version").null_count()
        ):
            raise ContractViolationError(
                "Train and validation require compatible taxonomy versions."
            )

    if validation is not None:
        # An explicit holdout is evaluation-only. All hyperparameter selection
        # and calibration remain on purged temporal windows inside train.
        valid_start = validation["period_end_date"].min()
        if (
            not isinstance(valid_start, date)
            or "label_available_at" not in train.columns
            or train.filter(pl.col("label_available_at") > valid_start).height
        ):
            raise ContractViolationError(
                "Training labels must mature before holdout observation time."
            )
        trained = train_distress_model(
            train,
            None,
            features=features,
            target=target,
            min_unique_positive_issuers=min_unique_positive_issuers,
            peer_group_col=peer_group_col,
            prior_shift_calibration=resolved_prior_shift,
            calibration_cutoff=calibration_cutoff,
        )
        evaluated = evaluate_distress_models(trained, validation, target=target)
        return replace(trained, validation_metrics=evaluated["models"])

    pos_count = int((y_train == 1).sum())
    neg_count = int((y_train == 0).sum())
    train_prevalence = float(y_train.mean())
    scale_pos_weight, min_child_weight = _compute_xgb_regularization(
        pos_count, neg_count
    )

    prep = CrossSectionalPreprocessor(features, peer_group_col=peer_group_col).fit(
        train
    )
    logit_prep = CrossSectionalPreprocessor(
        features, clip_range=LOGIT_CLIP_RANGE, peer_group_col=peer_group_col
    ).fit(train)
    model_features = _model_features(features, prep)

    # Inner OOF Pass 1: real early_stopping_rounds on inner purged eval_set (eval_metric="aucpr")
    def _run_pass1(
        candidate_folds: list[tuple[NDArray[np.intp], NDArray[np.intp]]],
    ) -> tuple[list[int], list[tuple[NDArray[np.intp], NDArray[np.intp]]]]:
        iters: list[int] = []
        valid_folds: list[tuple[NDArray[np.intp], NDArray[np.intp]]] = []
        for tr_idx, va_idx in candidate_folds:
            tr_df = train[tr_idx.tolist()]
            va_df = train[va_idx.tolist()]
            y_tr = y_train[tr_idx]
            y_va = y_train[va_idx]
            try:
                inner_prep = CrossSectionalPreprocessor(
                    features, peer_group_col=peer_group_col
                ).fit(tr_df)
            except InsufficientModelData:
                continue
            inner_feats = _model_features(features, inner_prep)
            x_tr_in = inner_prep.transform(tr_df).select(inner_feats).to_numpy()
            x_va_in = inner_prep.transform(va_df).select(inner_feats).to_numpy()
            spw_in, mcw_in = _compute_xgb_regularization(
                int((y_tr == 1).sum()), int((y_tr == 0).sum())
            )
            base_in = _compute_xgb_base_score(
                int((y_tr == 1).sum()), int((y_tr == 0).sum()), spw_in
            )
            inner_clf = _make_xgb_classifier(
                model_features=inner_feats,
                scale_pos_weight=spw_in,
                min_child_weight=mcw_in,
                n_estimators=XGB_MAX_ESTIMATORS,
                base_score=base_in,
                early_stopping_rounds=XGB_EARLY_STOPPING_ROUNDS,
            )
            inner_clf.fit(x_tr_in, y_tr, eval_set=[(x_va_in, y_va)], verbose=False)
            best_iter = int(getattr(inner_clf, "best_iteration", 59)) + 1
            iters.append(best_iter)
            valid_folds.append((tr_idx, va_idx))
        return iters, valid_folds

    oof_strategy, inner_folds = _build_inner_oof_folds(train, y_train)
    if validation is None and len(inner_folds) < 2:
        raise InsufficientModelData(
            "Separate temporal early-stopping and calibration windows are required."
        )
    stopping_folds = _select_valid_stopping_folds(
        train, y_train, inner_folds, features=features
    )
    stop_label_cutoff: date | None = None
    if not stopping_folds:
        valid_oof_folds = [
            (tr, va)
            for tr, va in inner_folds
            if _has_observed_feature_medians(train[tr.tolist()], features)
        ]
        if not valid_oof_folds:
            raise InsufficientModelData(
                "No temporal early-stopping window with both classes."
            )
        oof_va_indices = sorted(
            {int(idx) for _, va in valid_oof_folds for idx in va.tolist()}
        )
        y_oof_cand = y_train[oof_va_indices]
        if int(min((y_oof_cand == 0).sum(), (y_oof_cand == 1).sum())) < 2:
            raise InsufficientModelData(
                "Inner OOF probability calibration requires at least two observations per class."
            )
        # Ruling R16 Part 3: short history has >= 1 valid 365d-purged inner OOF fold
        # with observed feature medians, but cannot fit two sequential 365d windows.
        # Skip Pass 1 tuning (0 tuned degrees of freedom -> zero leakage) and reserve
        # all valid purged OOF folds purely for Pass 2 Platt calibration & F2 threshold.
        best_iterations: list[int] = []
        stopping_valid_folds: list[tuple[NDArray[np.intp], NDArray[np.intp]]] = []
        valid_inner_folds = valid_oof_folds
        early_stopping_mode = "FIXED_BASELINE_NO_TUNING"
    else:
        best_iterations, stopping_valid_folds = _run_pass1(stopping_folds)
        if not best_iterations:
            raise InsufficientModelData(
                "No valid purged temporal early-stopping window."
            )
        raw_cutoff = train[stopping_valid_folds[0][1].tolist()][
            "label_available_at"
        ].max()
        if not isinstance(raw_cutoff, date):
            raise InsufficientModelData(
                "Early-stopping labels require known maturity dates."
            )
        stop_label_cutoff = raw_cutoff
        valid_inner_folds = (
            [
                (tr, va)
                for tr, va in inner_folds
                if train[va.tolist()]
                .filter(pl.col("period_end_date") < stop_label_cutoff)
                .height
                == 0
            ]
            if validation is None
            else stopping_valid_folds
        )
        if not valid_inner_folds:
            raise InsufficientModelData(
                "Calibration must follow maturity of early-stopping labels."
            )
        early_stopping_mode = "PURGED_TEMPORAL_EARLY_STOPPING"

    early_stopping_dates: list[str] = sorted(
        {
            str(day)
            for _, va in stopping_valid_folds
            for day in train[va.tolist()]["period_end_date"].to_list()
        }
    )
    calibration_dates: list[str] = (
        sorted(
            {
                str(day)
                for _, va in valid_inner_folds
                for day in train[va.tolist()]["period_end_date"].to_list()
            }
        )
        if validation is None
        else sorted({str(day) for day in validation["period_end_date"].to_list()})
    )
    temporal_windows: dict[str, list[str] | int | str] = {
        "early_stop_fold_count": len(stopping_valid_folds),
        "calibration_fold_count": len(valid_inner_folds),
        "early_stopping_labels_available_at": (
            [str(stop_label_cutoff)] if stop_label_cutoff is not None else []
        ),
        "early_stopping": early_stopping_dates,
        "calibration": calibration_dates,
        "early_stopping_mode": early_stopping_mode,
    }
    if early_stopping_dates and max(early_stopping_dates) >= min(calibration_dates):
        raise ContractViolationError(
            "Early-stopping and calibration windows must be disjoint and chronological."
        )

    best_n_estimators = (
        int(
            np.clip(
                np.rint(np.median(best_iterations)),
                XGB_MIN_ESTIMATORS,
                XGB_MAX_REFIT_ESTIMATORS,
            )
        )
        if best_iterations
        else XGB_DEFAULT_N_ESTIMATORS
    )

    x_train = prep.transform(train).select(model_features).to_numpy()
    x_train_logit = logit_prep.transform(train).select(model_features).to_numpy()
    base_score_full = _compute_xgb_base_score(pos_count, neg_count, scale_pos_weight)
    classifier = _make_xgb_classifier(
        model_features=model_features,
        scale_pos_weight=scale_pos_weight,
        min_child_weight=min_child_weight,
        n_estimators=best_n_estimators,
        base_score=base_score_full,
    )
    classifier.fit(x_train, y_train)
    baseline = _make_logit_classifier()
    baseline.fit(x_train_logit, y_train)

    if validation is None:
        # 2-Way B-02 path: Pass 2 computes clean inner OOF margins at fixed best_n_estimators
        oof_xgb_margin = np.full(len(y_train), np.nan, dtype=np.float64)
        oof_logit_margin = np.full(len(y_train), np.nan, dtype=np.float64)
        raw_altman_train = np.asarray(
            train.get_column("altman_z_double_prime").to_numpy(), dtype=np.float64
        )
        oof_altman_margin = np.where(
            np.isfinite(raw_altman_train), _altman_margin(raw_altman_train), np.nan
        )

        for tr_idx, va_idx in valid_inner_folds:
            tr_df = train[tr_idx.tolist()]
            va_df = train[va_idx.tolist()]
            y_tr = y_train[tr_idx]
            inner_prep = CrossSectionalPreprocessor(
                features, peer_group_col=peer_group_col
            ).fit(tr_df)
            inner_logit_prep = CrossSectionalPreprocessor(
                features, clip_range=LOGIT_CLIP_RANGE, peer_group_col=peer_group_col
            ).fit(tr_df)
            inner_feats = _model_features(features, inner_prep)
            x_tr_in = inner_prep.transform(tr_df).select(inner_feats).to_numpy()
            x_va_in = inner_prep.transform(va_df).select(inner_feats).to_numpy()
            x_tr_log = inner_logit_prep.transform(tr_df).select(inner_feats).to_numpy()
            x_va_log = inner_logit_prep.transform(va_df).select(inner_feats).to_numpy()
            spw_in, mcw_in = _compute_xgb_regularization(
                int((y_tr == 1).sum()), int((y_tr == 0).sum())
            )
            base_in = _compute_xgb_base_score(
                int((y_tr == 1).sum()), int((y_tr == 0).sum()), spw_in
            )
            oof_clf = _make_xgb_classifier(
                model_features=inner_feats,
                scale_pos_weight=spw_in,
                min_child_weight=mcw_in,
                n_estimators=best_n_estimators,
                base_score=base_in,
            )
            oof_clf.fit(x_tr_in, y_tr)
            oof_xgb_margin[va_idx] = np.asarray(
                oof_clf.predict(x_va_in, output_margin=True), dtype=np.float64
            )
            oof_log = _make_logit_classifier()
            oof_log.fit(x_tr_log, y_tr)
            oof_logit_margin[va_idx] = np.asarray(
                oof_log.decision_function(x_va_log), dtype=np.float64
            )

        oof_covered = np.isfinite(oof_xgb_margin) & np.isfinite(oof_logit_margin)
        oof_common = oof_covered & np.isfinite(oof_altman_margin)
        cal_mask = oof_common
        y_cal = y_train[cal_mask]
        min_cal_class = int(min((y_cal == 0).sum(), (y_cal == 1).sum()))
        if min_cal_class < 2:
            raise InsufficientModelData(
                "Inner OOF probability calibration requires at least two observations per class."
            )
        cal_groups = (
            train.get_column("issuer_id").to_numpy()[cal_mask]
            if "issuer_id" in train.columns
            else None
        )

        all_cal_indices = np.flatnonzero(cal_mask).tolist()
        calibrated = MarginPlattCalibrator(classifier).fit_margins(
            oof_xgb_margin[cal_mask],
            y_cal,
            groups=cal_groups,
            temporal_frame=train[all_cal_indices],
            already_purged_oof=True,
        )
        temporal_windows["calibration_platt_mode"] = calibrated.oof_mode
        calibrated_logit = MarginPlattCalibrator(None).fit_margins(
            oof_logit_margin[cal_mask],
            y_cal,
            groups=cal_groups,
            temporal_frame=train[all_cal_indices],
            already_purged_oof=True,
        )
        alt_cal_mask = cal_mask & np.isfinite(oof_altman_margin)
        y_alt_cal = y_train[alt_cal_mask]
        alt_groups = (
            train.get_column("issuer_id").to_numpy()[alt_cal_mask]
            if "issuer_id" in train.columns
            else None
        )
        calibrated_altman = (
            MarginPlattCalibrator(None).fit_margins(
                oof_altman_margin[alt_cal_mask],
                y_alt_cal,
                groups=alt_groups,
                temporal_frame=train[np.flatnonzero(alt_cal_mask).tolist()],
                already_purged_oof=True,
            )
            if int(min((y_alt_cal == 0).sum(), (y_alt_cal == 1).sum())) >= 2
            else None
        )

        oof_alt_prob = (
            calibrated_altman.oof_probabilities
            if calibrated_altman is not None and alt_cal_mask.sum() == cal_mask.sum()
            else _altman_probability(raw_altman_train[cal_mask])
        )
        oof_log_prob = calibrated_logit.oof_probabilities
        oof_xgb_prob = calibrated.oof_probabilities

        cal_prevalence = float(y_cal.mean())
        prior_shift_applied = False
        prior_shift_target_prior: float | None = None
        prior_shift_recent_8q_window: dict[str, Any] = {}
        if resolved_prior_shift == "prior_adjusted_recent8q":
            if calibration_cutoff is not None:
                effective_cutoff = calibration_cutoff
            else:
                max_obs = train.get_column("period_end_date").max()
                max_avail = train.get_column("_period_available_at").max()
                max_label_avail = train.get_column("label_available_at").max()
                if not (
                    isinstance(max_obs, date)
                    and isinstance(max_avail, date)
                    and isinstance(max_label_avail, date)
                ):
                    raise ContractViolationError(
                        "Training rows require valid date columns to derive PIT calibration cutoff."
                    )
                effective_cutoff = max(
                    max(max_obs, max_avail) + timedelta(days=1),
                    max_label_avail,
                )
            recent_prev, recent_meta = _compute_recent_train_prevalence(
                train, test_start=effective_cutoff, target=target
            )
            prior_shift_recent_8q_window = dict(recent_meta)
            source_prior = cal_prevalence
            if (
                math.isfinite(source_prior)
                and 0.0 < source_prior < 1.0
                and recent_prev is not None
                and math.isfinite(recent_prev)
                and 0.0 < recent_prev < 1.0
            ):
                calibrated.set_prior_shift(source_prior, recent_prev)
                calibrated_logit.set_prior_shift(source_prior, recent_prev)
                if calibrated_altman is not None:
                    calibrated_altman.set_prior_shift(source_prior, recent_prev)
                oof_xgb_prob = adjust_prior_shift_probabilities(
                    oof_xgb_prob,
                    source_prior=source_prior,
                    target_prior=recent_prev,
                )
                oof_log_prob = adjust_prior_shift_probabilities(
                    oof_log_prob,
                    source_prior=source_prior,
                    target_prior=recent_prev,
                )
                if (
                    calibrated_altman is not None
                    and alt_cal_mask.sum() == cal_mask.sum()
                ):
                    oof_alt_prob = adjust_prior_shift_probabilities(
                        oof_alt_prob,
                        source_prior=source_prior,
                        target_prior=recent_prev,
                    )
                prior_shift_applied = True
                prior_shift_target_prior = recent_prev

        common_eval = (
            np.isfinite(oof_alt_prob)
            & np.isfinite(oof_log_prob)
            & np.isfinite(oof_xgb_prob)
        )
        thresholds = {
            "Baseline_1_AltmanZ": _optimal_f2_threshold(
                y_cal[common_eval], oof_alt_prob[common_eval]
            ),
            "Baseline_2_Logit": _optimal_f2_threshold(
                y_cal[common_eval], oof_log_prob[common_eval]
            ),
            "XGBoost": _optimal_f2_threshold(
                y_cal[common_eval], oof_xgb_prob[common_eval]
            ),
        }
        oof_metrics = _metrics(
            y_cal[common_eval],
            oof_xgb_prob[common_eval],
            f2_threshold=thresholds["XGBoost"],
            reference_prevalence=train_prevalence,
        )
        scores = {
            "Baseline_1_AltmanZ": _metrics(
                y_cal[common_eval],
                oof_alt_prob[common_eval],
                f2_threshold=thresholds["Baseline_1_AltmanZ"],
                reference_prevalence=train_prevalence,
            ),
            "Baseline_2_Logit": _metrics(
                y_cal[common_eval],
                oof_log_prob[common_eval],
                f2_threshold=thresholds["Baseline_2_Logit"],
                reference_prevalence=train_prevalence,
            ),
            "XGBoost": _metrics(
                y_cal[common_eval],
                oof_xgb_prob[common_eval],
                f2_threshold=thresholds["XGBoost"],
                reference_prevalence=train_prevalence,
            ),
        }
        tier_base_rate = _rating_scale.resolve_master_scale_anchor_prior(
            prior_shift_applied=prior_shift_applied,
            prior_shift_target_prior=prior_shift_target_prior,
            calibration_prevalence=cal_prevalence,
            train_prevalence=train_prevalence,
        )
        tier_cutoffs = compute_ttc_risk_tier_cutoffs(
            oof_xgb_prob, base_rate=tier_base_rate
        )
        return TrainingResult(
            model_features,
            prep,
            classifier,
            calibrated,
            baseline,
            scores,
            thresholds,
            platt_slope=calibrated.slope,
            platt_intercept=calibrated.intercept,
            oof_validation_metrics=oof_metrics,
            logit_preprocessor=logit_prep,
            calibrated_altman=calibrated_altman,
            calibrated_logit=calibrated_logit,
            train_prevalence=train_prevalence,
            best_n_estimators=best_n_estimators,
            scale_pos_weight=scale_pos_weight,
            min_child_weight=min_child_weight,
            oof_strategy=oof_strategy,
            temporal_validation_windows=temporal_windows,
            oof_sample_count=int(common_eval.sum()),
            oof_positive_count=int((y_cal[common_eval] == 1).sum()),
            oof_calibrated_probs=oof_xgb_prob[common_eval].copy(),
            oof_targets=y_cal[common_eval].copy(),
            altman_platt_slope=calibrated_altman.slope
            if calibrated_altman is not None
            else 1.0,
            altman_platt_intercept=calibrated_altman.intercept
            if calibrated_altman is not None
            else 0.0,
            logit_platt_slope=calibrated_logit.slope,
            logit_platt_intercept=calibrated_logit.intercept,
            risk_tier_cutoffs=tier_cutoffs,
            calibration_prevalence=cal_prevalence,
            prior_shift_calibration=resolved_prior_shift,
            prior_shift_applied=prior_shift_applied,
            prior_shift_target_prior=prior_shift_target_prior,
            prior_shift_recent_8q_window=prior_shift_recent_8q_window,
        )


def _validate_n_bootstrap(n_bootstrap: int, *, caller: str) -> int:
    """Validate non-negative non-bool integer n_bootstrap fail-closed."""
    if (
        isinstance(n_bootstrap, (bool, np.bool_))
        or not isinstance(n_bootstrap, numbers.Integral)
        or int(n_bootstrap) < 0
    ):
        raise ContractViolationError(
            f"{caller} requires non-negative integer n_bootstrap, got {n_bootstrap!r}."
        )
    return int(n_bootstrap)


def evaluate_distress_models(
    result: TrainingResult,
    fold: pl.DataFrame,
    *,
    target: str = "distress_target",
    evaluation_role: str = "OUT_OF_SAMPLE_TEST",
    n_bootstrap: int = 1000,
    seed: int = 42,
) -> dict[str, Any]:
    """Evaluate calibrated Altman Z'', Shumway Logit and Monotone XGBoost on a common sample."""
    n_bootstrap_int = _validate_n_bootstrap(
        n_bootstrap, caller="evaluate_distress_models"
    )
    prepared = _prepare_eval_fold(fold, target=target)
    ref_prev = result.train_prevalence if result.train_prevalence > 0.0 else None
    if prepared.is_empty():
        empty_m = _metrics(
            np.empty(0, dtype=np.int8),
            np.empty(0, dtype=np.float64),
            reference_prevalence=ref_prev,
        )
        empty_y = np.empty(0, dtype=np.int8)
        empty_p = np.empty(0, dtype=np.float64)
        empty_iss: NDArray[Any] = np.empty(0, dtype=object)
        return {
            "evaluation_role": evaluation_role,
            "total_sample_count": 0,
            "common_sample_count": 0,
            "positive_count": 0,
            "unique_positive_issuers": 0,
            # T3.2 (B-10): test-fold issuer count, per-model calibration ECE
            # and per-model issuer-clustered bootstrap CI — fail-closed on
            # an empty fold (no fake calibration or CI from zero rows).
            "unique_issuers": 0,
            "calibration_ece": {
                m: compute_calibration_ece(empty_y, empty_p)
                for m in (
                    "Baseline_1_AltmanZ",
                    "Baseline_2_Logit",
                    "XGBoost",
                )
            },
            "cluster_bootstrap_ci95": (
                {
                    m: cluster_bootstrap_metrics(
                        empty_y,
                        empty_p,
                        empty_iss,
                        f2_threshold=0.5,
                        reference_prevalence=ref_prev,
                        n_bootstrap=n_bootstrap_int,
                        seed=seed,
                    )
                    for m in (
                        "Baseline_1_AltmanZ",
                        "Baseline_2_Logit",
                        "XGBoost",
                    )
                }
                if n_bootstrap_int > 0
                else {
                    m: None
                    for m in (
                        "Baseline_1_AltmanZ",
                        "Baseline_2_Logit",
                        "XGBoost",
                    )
                }
            ),
            "prevalence": None,
            "reference_train_prevalence": ref_prev,
            "models": {
                "Baseline_1_AltmanZ": dict(empty_m),
                "Baseline_2_Logit": dict(empty_m),
                "XGBoost": dict(empty_m),
            },
            "full_fold_models": {},
            "by_fiscal_year": {},
        }
    y, alt_prob, log_prob, xgb_prob, common = _score_three_models(
        result, prepared, target=target
    )
    alt_thr = result.f2_thresholds.get("Baseline_1_AltmanZ", 0.5)
    log_thr = result.f2_thresholds.get("Baseline_2_Logit", 0.5)
    xgb_thr = result.f2_thresholds.get("XGBoost", 0.5)
    y_common = y[common]
    issuers_arr = (
        prepared.get_column("issuer_id").to_numpy()
        if "issuer_id" in prepared.columns
        else None
    )
    unique_pos_issuers = (
        int(len(set(issuers_arr[common][y_common == 1].tolist())))
        if issuers_arr is not None
        else None
    )
    by_year: dict[str, Any] = {}
    if "fiscal_year" in prepared.columns:
        years = prepared.get_column("fiscal_year").to_numpy()
        unique_years = sorted(
            int(v)
            for v in prepared.get_column("fiscal_year").drop_nulls().unique().to_list()
        )
        for year in unique_years:
            year_mask = (years == year) & common
            y_year = y[year_mask]
            yr_pos_iss = (
                int(len(set(issuers_arr[year_mask][y_year == 1].tolist())))
                if issuers_arr is not None
                else None
            )
            by_year[str(year)] = {
                "sample_count": int(year_mask.sum()),
                "positive_count": int((y_year == 1).sum()),
                "unique_positive_issuers": yr_pos_iss,
                "Baseline_1_AltmanZ": _metrics(
                    y_year,
                    alt_prob[year_mask],
                    f2_threshold=alt_thr,
                    reference_prevalence=ref_prev,
                ),
                "Baseline_2_Logit": _metrics(
                    y_year,
                    log_prob[year_mask],
                    f2_threshold=log_thr,
                    reference_prevalence=ref_prev,
                ),
                "XGBoost": _metrics(
                    y_year,
                    xgb_prob[year_mask],
                    f2_threshold=xgb_thr,
                    reference_prevalence=ref_prev,
                ),
            }
    # T3.2 (B-10): test-fold issuer count, per-model calibration ECE and
    # per-model issuer-clustered bootstrap CI, all on the common sample
    # (rows where all three models produced finite scores) so the three
    # models are compared on identical rows. The bootstrap reuses
    # cluster_bootstrap_metrics (T0.3) verbatim — no third bootstrap —
    # with the same seed for every model, so all three models share the
    # same drawn_clusters sequence per draw (T3.1 pairing philosophy).
    # unique_issuers counts the whole prepared fold, not the common
    # sample: B-10 asks for the total issuers in the test fold.
    unique_issuers = (
        int(prepared["issuer_id"].drop_nulls().n_unique())
        if "issuer_id" in prepared.columns
        else None
    )
    model_probs = {
        "Baseline_1_AltmanZ": alt_prob[common],
        "Baseline_2_Logit": log_prob[common],
        "XGBoost": xgb_prob[common],
    }
    model_thresholds = {
        "Baseline_1_AltmanZ": alt_thr,
        "Baseline_2_Logit": log_thr,
        "XGBoost": xgb_thr,
    }
    calibration_ece = {
        m: compute_calibration_ece(y_common, probs) for m, probs in model_probs.items()
    }
    cluster_bootstrap_ci95: dict[str, dict[str, Any] | None] = (
        {
            m: cluster_bootstrap_metrics(
                y_common,
                probs,
                issuers_arr[common],
                f2_threshold=model_thresholds[m],
                reference_prevalence=ref_prev,
                n_bootstrap=n_bootstrap_int,
                seed=seed,
            )
            for m, probs in model_probs.items()
        }
        if issuers_arr is not None and n_bootstrap_int > 0
        else {m: None for m in model_probs}
    )
    return {
        "evaluation_role": evaluation_role,
        "total_sample_count": int(len(y)),
        "common_sample_count": int(common.sum()),
        "dropped_missing_altman_count": int((~common).sum()),
        "positive_count": int((y_common == 1).sum()),
        "unique_positive_issuers": unique_pos_issuers,
        "unique_issuers": unique_issuers,
        "calibration_ece": calibration_ece,
        "cluster_bootstrap_ci95": cluster_bootstrap_ci95,
        "prevalence": float(y_common.mean()) if y_common.size > 0 else None,
        "reference_train_prevalence": ref_prev,
        "frozen_validation_f2_thresholds": {
            "Baseline_1_AltmanZ": alt_thr,
            "Baseline_2_Logit": log_thr,
            "XGBoost": xgb_thr,
        },
        "models": {
            "Baseline_1_AltmanZ": _metrics(
                y_common,
                alt_prob[common],
                f2_threshold=alt_thr,
                reference_prevalence=ref_prev,
            ),
            "Baseline_2_Logit": _metrics(
                y_common,
                log_prob[common],
                f2_threshold=log_thr,
                reference_prevalence=ref_prev,
            ),
            "XGBoost": _metrics(
                y_common,
                xgb_prob[common],
                f2_threshold=xgb_thr,
                reference_prevalence=ref_prev,
            ),
        },
        "full_fold_models": {
            "Baseline_2_Logit": _metrics(
                y,
                log_prob,
                f2_threshold=log_thr,
                reference_prevalence=ref_prev,
            ),
            "XGBoost": _metrics(
                y,
                xgb_prob,
                f2_threshold=xgb_thr,
                reference_prevalence=ref_prev,
            ),
        },
        "risk_tier_reliability": evaluate_risk_tier_reliability(
            y, xgb_prob, result.risk_tier_cutoffs
        ),
        "by_fiscal_year": by_year,
    }


_EVAL_MODEL_NAMES: tuple[str, ...] = (
    "Baseline_1_AltmanZ",
    "Baseline_2_Logit",
    "XGBoost",
)
_EVENT_TYPE_RECALL_TYPES: tuple[str, ...] = (
    "CONTROL",
    "TRADING_RESTRICTION",
    "SUSPENSION",
    "FORCED_DELISTING",
    "ADVERSE_OR_DISCLAIMER_AUDIT",
)


def evaluate_per_event_type_recall(
    trained: TrainingResult,
    test_df: pl.DataFrame,
    regulatory_events: pl.DataFrame | None,
) -> dict[str, Any]:
    """Break down out-of-sample recall of positive onsets by causing event type.

    T1.5 (M2): for every positive row in ``test_df`` (a Mode B onset, i.e. a
    FIRST_ENTRY regulatory event in the 365-day forward horizon), attribute
    the onset to the earliest FIRST_ENTRY event for that issuer inside
    ``(a_t, a_t + 365d]`` — the exact rule ``build_distress_targets`` uses
    to label the row — then report, per event type and per model, how many
    of those positives the model caught at its OOF-frozen F2 threshold (the
    same operating point ``evaluate_distress_models`` uses).

    Tie-break: on a same-date tie between two FIRST_ENTRY events for the
    same issuer, the alphabetically-first ``event_type`` wins (the sort key
    is ``_t15_row_idx``, ``event_date``, ``event_type``).

    Recall is computed on the common sample only (rows where all three
    models produced finite scores), matching ``evaluate_distress_models``.
    Positives with no FIRST_ENTRY event inside the window (e.g. a fold
    labelled under a different ledger, or Mode A labels) are counted in
    ``unattributed_positive_count`` and excluded from every type's support
    — never silently assigned. A type with zero support reports recall None.
    """
    if regulatory_events is None:
        raise ContractViolationError(
            "evaluate_per_event_type_recall requires regulatory_events "
            "(Mode B attribution has no event to attribute to)."
        )
    missing_test = {
        "issuer_id",
        "distress_target",
        "_period_available_at",
        "altman_z_double_prime",
        "accounting_regime",
    } - set(test_df.columns)
    if missing_test:
        raise ContractViolationError(
            "evaluate_per_event_type_recall is missing test_df columns: "
            f"{sorted(missing_test)}."
        )
    if test_df.schema.get("_period_available_at") != pl.Date:
        raise ContractViolationError(
            "evaluate_per_event_type_recall requires _period_available_at "
            "as a Date column."
        )
    missing_reg = {
        "issuer_id",
        "event_date",
        "event_type",
    } - set(regulatory_events.columns)
    if missing_reg:
        raise ContractViolationError(
            "evaluate_per_event_type_recall is missing regulatory_events "
            f"columns: {sorted(missing_reg)}."
        )
    if regulatory_events.schema.get("event_date") != pl.Date:
        raise ContractViolationError(
            "evaluate_per_event_type_recall requires event_date as a Date column."
        )
    per_type: dict[str, dict[str, Any]] = {
        event_type: {
            "support": 0,
            "hits": {model: 0 for model in _EVAL_MODEL_NAMES},
            "recall": {model: None for model in _EVAL_MODEL_NAMES},
        }
        for event_type in _EVENT_TYPE_RECALL_TYPES
    }
    empty_result: dict[str, Any] = {
        "total_positive_count": 0,
        "common_positive_count": 0,
        "attributed_positive_count": 0,
        "unattributed_positive_count": 0,
        "per_event_type": per_type,
    }
    prepared = _prepare_eval_fold(test_df, target="distress_target")
    if prepared.is_empty():
        return empty_result
    indexed = prepared.with_row_index("_t15_row_idx")
    y, alt_prob, log_prob, xgb_prob, common = _score_three_models(
        trained, indexed, target="distress_target"
    )
    probs = {
        "Baseline_1_AltmanZ": alt_prob,
        "Baseline_2_Logit": log_prob,
        "XGBoost": xgb_prob,
    }
    thresholds = {
        model: trained.f2_thresholds.get(model, 0.5) for model in _EVAL_MODEL_NAMES
    }
    total_positive = int((y == 1).sum())
    common_idx = {i for i, ok in enumerate(common) if ok}
    common_positive = int(
        sum(1 for i, label in enumerate(y) if label == 1 and i in common_idx)
    )
    if common_positive == 0:
        return {
            **empty_result,
            "total_positive_count": total_positive,
        }
    first_entries = (
        regulatory_events.filter(pl.col("event_stage") == "FIRST_ENTRY")
        if "event_stage" in regulatory_events.columns
        else regulatory_events
    ).select("issuer_id", "event_date", "event_type")
    effective_origin = effective_feature_available_at_expr(indexed.columns)
    attributed = (
        indexed.filter(pl.col("distress_target") == 1)
        .with_columns(effective_origin.alias("_t15_effective_origin"))
        .join(first_entries, on="issuer_id", how="left")
        .filter(
            (pl.col("event_date") > pl.col("_t15_effective_origin"))
            & (
                pl.col("event_date")
                <= pl.col("_t15_effective_origin") + pl.duration(days=365)
            )
        )
        .sort(["_t15_row_idx", "event_date", "event_type"])
        .unique(subset=["_t15_row_idx"], keep="first", maintain_order=True)
        .filter(pl.col("_t15_row_idx").is_in(sorted(common_idx)))
    )
    attributed_positive = int(attributed.height)
    for row in attributed.iter_rows(named=True):
        event_type = str(row["event_type"])
        if event_type not in per_type:
            # A FIRST_ENTRY type outside the five Port 1 types cannot happen
            # under the validated ledger contract; fail closed, never silently
            # fold it into another type's support.
            raise ContractViolationError(
                "evaluate_per_event_type_recall found an unsupported "
                f"event_type in regulatory_events: {event_type!r}."
            )
        entry = per_type[event_type]
        entry["support"] += 1
        position = int(row["_t15_row_idx"])
        for model in _EVAL_MODEL_NAMES:
            if probs[model][position] >= thresholds[model]:
                entry["hits"][model] += 1
    for event_type, entry in per_type.items():
        support = int(entry["support"])
        if support:
            entry["recall"] = {
                model: float(entry["hits"][model]) / support
                for model in _EVAL_MODEL_NAMES
            }
    return {
        "total_positive_count": total_positive,
        "common_positive_count": common_positive,
        "attributed_positive_count": attributed_positive,
        "unattributed_positive_count": common_positive - attributed_positive,
        "per_event_type": per_type,
    }


def build_evaluation_report(
    result: TrainingResult,
    *,
    train: pl.DataFrame,
    validation: pl.DataFrame | None = None,
    test: pl.DataFrame,
    target: str = "distress_target",
) -> dict[str, Any]:
    """Build the Spec 5.3.4 / GATE-ML-3..5 evaluation report separating OOF calibration and OOS test."""
    prepared_train = _prepare_eval_fold(train, target=target)
    y_train = prepared_train[target].to_numpy().astype(np.int8)
    train_eval = evaluate_distress_models(
        result,
        prepared_train,
        target=target,
        evaluation_role="IN_SAMPLE_TRAIN_OVERFITTING_DIAGNOSTIC",
        n_bootstrap=0,
    )
    if validation is not None:
        validation_eval = evaluate_distress_models(
            result,
            validation,
            target=target,
            evaluation_role="IN_SAMPLE_CALIBRATION_FOLD_DO_NOT_USE_AS_OOS_CLAIM",
        )
        validation_eval["oof_summary"] = dict(result.oof_validation_metrics)
    else:
        validation_eval = {
            "evaluation_role": "INNER_PURGED_OOF_CALIBRATION",
            "oof_strategy": result.oof_strategy,
            "sample_count": result.oof_sample_count,
            "positive_count": result.oof_positive_count,
            "models": dict(result.validation_metrics),
            "oof_summary": dict(result.oof_validation_metrics),
        }
    return {
        "model_version": MODEL_VERSION,
        "model_role": "SCREENING_INDICATOR",
        "target_name": target,
        "oof_strategy": result.oof_strategy,
        "best_n_estimators": result.best_n_estimators,
        "scale_pos_weight": result.scale_pos_weight,
        "min_child_weight": result.min_child_weight,
        "platt_slope": result.platt_slope,
        "platt_intercept": result.platt_intercept,
        "prior_shift_calibration": getattr(result, "prior_shift_calibration", "none"),
        "prior_shift_applied": bool(getattr(result, "prior_shift_applied", False)),
        "prior_shift_target_prior": getattr(result, "prior_shift_target_prior", None),
        "altman_platt_slope": result.altman_platt_slope,
        "altman_platt_intercept": result.altman_platt_intercept,
        "logit_platt_slope": result.logit_platt_slope,
        "logit_platt_intercept": result.logit_platt_intercept,
        "risk_tier_cutoffs": {
            "R2_min_pd": result.risk_tier_cutoffs[0],
            "R3_min_pd": result.risk_tier_cutoffs[1],
            "R4_min_pd": result.risk_tier_cutoffs[2],
            "R5_min_pd": result.risk_tier_cutoffs[3],
        },
        "f2_thresholds": dict(result.f2_thresholds),
        "train_summary": {
            "sample_count": int(len(y_train)),
            "positive_count": int((y_train == 1).sum()),
            "unique_positive_issuers": int(
                prepared_train.filter(pl.col(target) == 1)["issuer_id"].n_unique()
            )
            if "issuer_id" in prepared_train.columns
            else None,
            "prevalence": float(y_train.mean()) if y_train.size > 0 else None,
            "unique_issuers": int(prepared_train["issuer_id"].n_unique())
            if "issuer_id" in prepared_train.columns
            else None,
            "in_sample_models": train_eval["models"],
        },
        "validation": validation_eval,
        "test": evaluate_distress_models(
            result,
            test,
            target=target,
            evaluation_role="OUT_OF_SAMPLE_TEST",
        ),
    }


def filter_true_unseen_issuers(
    test_fold: pl.DataFrame,
    *,
    test_start: date,
    regulatory_events: pl.DataFrame | None = None,
    train_fold: pl.DataFrame | None = None,
    target: str = "distress_target",
) -> pl.DataFrame:
    """Return True Unseen Issuers slice excluding ALL (y=0 & y=1) rows of prior-event issuers (GATE-ML-4)."""
    if test_fold.is_empty() or "issuer_id" not in test_fold.columns:
        return test_fold
    prior_issuers: set[str] = set()
    if regulatory_events is not None and not regulatory_events.is_empty():
        prior_issuers.update(
            regulatory_events.filter(pl.col("event_date").cast(pl.Date) < test_start)
            .get_column("issuer_id")
            .drop_nulls()
            .unique()
            .to_list()
        )
    if (
        train_fold is not None
        and not train_fold.is_empty()
        and "issuer_id" in train_fold.columns
        and target in train_fold.columns
    ):
        prior_issuers.update(
            train_fold.filter(pl.col(target) == 1)
            .get_column("issuer_id")
            .drop_nulls()
            .unique()
            .to_list()
        )
    if not prior_issuers:
        return test_fold
    return test_fold.filter(~pl.col("issuer_id").is_in(sorted(prior_issuers)))


def compute_calibration_ece(
    y: NDArray[np.int8],
    prob: NDArray[np.float64],
    *,
    n_bins: int = 10,
) -> dict[str, Any]:
    """Binned Expected Calibration Error (ECE) + reliability bins (PLAN_03 T3.2, B-10).

    Reporting only — no calibration fitting (PLAN_03 Global Constraints:
    no isotonic/Platt fitting on small OOF).

    ``ece_uniform`` uses ``n_bins`` equal-width bins over [0, 1];
    ``ece_quantile`` uses quantile bins: the bin edges are the
    ``n_bins``-quantiles of the predicted probs (duplicate edges collapsed,
    so tied probs always stay in one bin and a constant predictor yields a
    single bin). Each ECE is ``sum((count_i / n) * |mean_pred_i -
    empirical_rate_i|)`` over its bins. ``bins_quantile`` lists the
    non-empty quantile bins as ``{"bin", "lower_edge", "upper_edge",
    "count", "mean_predicted_prob", "empirical_rate"}``.

    ``pred_to_emp_ratio = mean_predicted_prob / empirical_rate``; it is
    None (never inf/nan) when ``empirical_rate == 0``. NaN probs
    are dropped before binning (labels stay positionally aligned);
    +/-inf and out-of-[0, 1] probs fail closed.

    Fail-closed: empty input or a single-class ``y`` returns ECEs None,
    ratio None and no bins — a calibration claim needs both classes.
    """
    if (
        isinstance(n_bins, (bool, np.bool_))
        or not isinstance(n_bins, numbers.Integral)
        or int(n_bins) < 1
    ):
        raise ContractViolationError(
            f"compute_calibration_ece requires integer n_bins >= 1, got {n_bins!r}."
        )
    n_bins_int = int(n_bins)
    if isinstance(y, (str, bytes, bytearray, memoryview)) or isinstance(
        prob, (str, bytes, bytearray, memoryview)
    ):
        raise ContractViolationError(
            "compute_calibration_ece requires numeric sequences for y and prob."
        )
    if not isinstance(y, np.ndarray) and isinstance(y, Sequence):
        for item in y:
            if isinstance(item, (bool, np.bool_)):
                raise ContractViolationError(
                    "compute_calibration_ece requires numeric binary y in {0, 1}, not booleans."
                )
    if not isinstance(prob, np.ndarray) and isinstance(prob, Sequence):
        for item in prob:
            if isinstance(item, (bool, np.bool_)):
                raise ContractViolationError(
                    "compute_calibration_ece requires numeric prob in [0.0, 1.0], not booleans."
                )
    try:
        raw_y: NDArray[Any] = np.asarray(y)
        raw_p: NDArray[Any] = np.asarray(prob)
    except ValueError as exc:
        raise ContractViolationError(
            f"compute_calibration_ece requires regular numeric arrays for y and prob: {exc}"
        ) from exc
    if raw_y.ndim != 1:
        raise ContractViolationError(
            f"compute_calibration_ece requires 1-D y, got {raw_y.ndim}-D array with shape {raw_y.shape}."
        )
    if raw_p.ndim != 1:
        raise ContractViolationError(
            f"compute_calibration_ece requires 1-D prob, got {raw_p.ndim}-D array with shape {raw_p.shape}."
        )
    if raw_y.dtype == np.bool_ or raw_y.dtype.kind not in ("i", "u", "f"):
        raise ContractViolationError(
            f"compute_calibration_ece requires real numeric y, got dtype {raw_y.dtype}."
        )
    if raw_p.dtype == np.bool_ or raw_p.dtype.kind not in ("i", "u", "f"):
        raise ContractViolationError(
            f"compute_calibration_ece requires real numeric prob, got dtype {raw_p.dtype}."
        )
    y_raw_1d = np.asarray(raw_y, dtype=np.float64)
    p_arr = np.asarray(raw_p, dtype=np.float64)
    if y_raw_1d.shape != p_arr.shape:
        raise ContractViolationError(
            "compute_calibration_ece requires y and prob to have the same length."
        )
    if np.any(np.isinf(p_arr)):
        raise ContractViolationError(
            "compute_calibration_ece prob must not contain +/-inf values."
        )
    if np.any(~np.isfinite(y_raw_1d)) or np.any((y_raw_1d != 0.0) & (y_raw_1d != 1.0)):
        raise ContractViolationError(
            "compute_calibration_ece requires binary y values in {0, 1}."
        )
    valid_p = ~np.isnan(p_arr)
    p_fin = p_arr[valid_p]
    if np.any((p_fin < 0.0) | (p_fin > 1.0)):
        raise ContractViolationError(
            "compute_calibration_ece requires all finite prob entries in [0.0, 1.0]."
        )
    y_fin = y_raw_1d[valid_p].astype(np.int8)
    n = int(y_fin.size)
    mean_pred = float(np.mean(p_fin)) if n > 0 else None
    emp_rate = float(np.mean(y_fin)) if n > 0 else None
    if n == 0 or np.unique(y_fin).size < 2:
        return {
            "ece_uniform": None,
            "ece_quantile": None,
            "mean_predicted_prob": mean_pred,
            "empirical_rate": emp_rate,
            "pred_to_emp_ratio": None,
            "bins_quantile": [],
        }
    ratio = (
        float(mean_pred / emp_rate)
        if emp_rate is not None and emp_rate != 0.0
        else None
    )

    def _bin_ece(bin_idx: NDArray[np.int64]) -> float:
        total = 0.0
        for idx in np.unique(bin_idx):
            mask = bin_idx == idx
            cnt = int(mask.sum())
            if cnt == 0:
                continue
            total += (cnt / n) * abs(
                float(np.mean(p_fin[mask])) - float(np.mean(y_fin[mask]))
            )
        return float(total)

    edges_uniform = np.linspace(0.0, 1.0, n_bins_int + 1)
    # Last bin is closed on the right so a prob of exactly 1.0 lands in it.
    uniform_idx = np.clip(
        np.searchsorted(edges_uniform, p_fin, side="right") - 1, 0, n_bins_int - 1
    )
    ece_uniform = _bin_ece(uniform_idx)

    edges_quantile = np.unique(
        np.quantile(p_fin, np.linspace(0.0, 1.0, n_bins_int + 1))
    )
    if edges_quantile.size < 2:
        quantile_idx = np.zeros(n, dtype=np.int64)
        n_q_bins = 1
    else:
        quantile_idx = np.clip(
            np.searchsorted(edges_quantile, p_fin, side="right") - 1,
            0,
            edges_quantile.size - 2,
        )
        n_q_bins = int(edges_quantile.size - 1)
    ece_quantile = _bin_ece(quantile_idx)
    bins_quantile: list[dict[str, float | int]] = []
    for i in range(n_q_bins):
        mask = quantile_idx == i
        cnt = int(mask.sum())
        if cnt == 0:
            continue
        if edges_quantile.size < 2:
            lower = float(edges_quantile[0])
            upper = float(edges_quantile[0])
        else:
            lower = float(edges_quantile[i])
            upper = float(edges_quantile[i + 1])
        bins_quantile.append(
            {
                "bin": i,
                "lower_edge": lower,
                "upper_edge": upper,
                "count": cnt,
                "mean_predicted_prob": float(np.mean(p_fin[mask])),
                "empirical_rate": float(np.mean(y_fin[mask])),
            }
        )
    return {
        "ece_uniform": ece_uniform,
        "ece_quantile": ece_quantile,
        "mean_predicted_prob": mean_pred,
        "empirical_rate": emp_rate,
        "pred_to_emp_ratio": ratio,
        "bins_quantile": bins_quantile,
    }


def cluster_bootstrap_metrics(
    y: NDArray[np.int8],
    score: NDArray[np.float64],
    issuer_ids: NDArray[Any],
    *,
    reference_prevalence: float | NDArray[np.floating[Any]] | None = None,
    f2_threshold: float | NDArray[np.floating[Any]] = 0.5,
    n_bootstrap: int = 1000,
    seed: int = 42,
) -> dict[str, Any]:
    """Compute issuer-clustered bootstrap 95% confidence intervals for OOS metrics (GATE-ML-4)."""
    n_bootstrap_int = _validate_n_bootstrap(
        n_bootstrap, caller="cluster_bootstrap_metrics"
    )
    finite = np.isfinite(score)
    y_fin = np.asarray(y, dtype=np.int8)[finite]
    s_fin = np.asarray(score, dtype=np.float64)[finite]
    iss_fin = np.asarray(issuer_ids)[finite]
    ref_fin: float | NDArray[np.float64] | None = (
        _resolve_per_row_array(reference_prevalence, finite, "reference_prevalence")
        if reference_prevalence is not None
        else None
    )
    thr_fin = _resolve_per_row_array(f2_threshold, finite, "f2_threshold")
    point = _metrics(
        y_fin,
        s_fin,
        f2_threshold=thr_fin,
        reference_prevalence=ref_fin,
    )
    metric_keys = (
        "roc_auc",
        "pr_auc",
        "brier_score",
        "brier_skill_score",
        "f2_score",
        "recall_at_top_5_percent",
        "recall_at_top_10_percent",
    )
    if y_fin.size == 0 or np.unique(y_fin).size < 2:
        return {
            "point": point,
            "ci95": {k: None for k in metric_keys},
            "n_bootstrap_valid": 0,
            "n_clusters": 0,
        }
    if n_bootstrap_int == 0:
        return {
            "point": point,
            "ci95": {k: None for k in metric_keys},
            "n_bootstrap_valid": 0,
            "n_clusters": int(np.unique(iss_fin).size),
        }

    unique_issuers = np.unique(iss_fin)
    cluster_indices = [np.flatnonzero(iss_fin == iss) for iss in unique_issuers]
    n_clusters = len(cluster_indices)
    rng = np.random.default_rng(seed)
    samples: dict[str, list[float]] = {k: [] for k in metric_keys}
    valid_draws = 0
    for _ in range(n_bootstrap_int):
        drawn_clusters = rng.integers(0, n_clusters, size=n_clusters)
        idx = np.concatenate([cluster_indices[int(c)] for c in drawn_clusters])
        y_b = y_fin[idx]
        if np.unique(y_b).size < 2:
            continue
        ref_b = ref_fin[idx] if isinstance(ref_fin, np.ndarray) else ref_fin
        thr_b = thr_fin[idx] if isinstance(thr_fin, np.ndarray) else thr_fin
        m_b = _metrics(
            y_b,
            s_fin[idx],
            f2_threshold=thr_b,
            reference_prevalence=ref_b,
        )
        valid_draws += 1
        for k in metric_keys:
            val = m_b.get(k)
            if val is not None and np.isfinite(val):
                samples[k].append(float(val))

    ci95: dict[str, list[float] | None] = {}
    for k in metric_keys:
        vals = samples[k]
        if len(vals) >= 10:
            lo, hi = np.percentile(vals, [2.5, 97.5])
            ci95[k] = [float(lo), float(hi)]
        else:
            ci95[k] = None
    return {
        "point": point,
        "ci95": ci95,
        "n_bootstrap_valid": valid_draws,
        "n_clusters": n_clusters,
    }


_PAIRED_DELTA_METRIC_KEYS: tuple[str, ...] = ("pr_auc", "roc_auc", "brier_score")
PAIRED_DELTA_PRACTICAL_MIN: float = 0.01
_EXPLAINABILITY_ADVANTAGE_LABEL: str = "XGBoost_exact_TreeSHAP_vs_Logit_linear"


def _finite_float_or_none(value: object) -> float | None:
    if value is None or isinstance(value, (bool, np.bool_)):
        return None
    if isinstance(value, numbers.Real):
        fval = float(value)
        return fval if math.isfinite(fval) else None
    return None


def _extract_ci95_pair(raw: object) -> tuple[float, float] | None:
    if isinstance(raw, np.ndarray):
        if raw.ndim != 1 or raw.shape[0] != 2:
            return None
        lo_raw: object = raw[0]
        hi_raw: object = raw[1]
    elif (
        isinstance(raw, (str, bytes)) or not isinstance(raw, Sequence) or len(raw) != 2
    ):
        return None
    else:
        lo_raw = raw[0]
        hi_raw = raw[1]
    lo = _finite_float_or_none(lo_raw)
    hi = _finite_float_or_none(hi_raw)
    if lo is None or hi is None:
        return None
    if lo > hi:
        raise ContractViolationError(
            f"Paired delta 95% CI bounds are inverted: lo={lo} > hi={hi}."
        )
    return (lo, hi)


def _extract_pooled_f2(
    pooled: Mapping[str, Any],
    model_name: str,
) -> float | None:
    entry = pooled.get(model_name)
    if not isinstance(entry, Mapping):
        return None
    point = entry.get("point")
    if not isinstance(point, Mapping):
        return None
    return _finite_float_or_none(point.get("f2_score"))


def _build_selection_decision(
    *,
    status: str,
    selected_model: str,
    baseline_challenger: str,
    min_practical_delta: float,
    delta_pr_auc_point: float | None,
    delta_pr_auc_ci95: list[float] | None,
    p_value_two_sided: float | None,
    tie_break_metrics: dict[str, Any],
    rationale: str,
) -> dict[str, Any]:
    return {
        "status": status,
        "selected_model": selected_model,
        "baseline_challenger": baseline_challenger,
        "min_practical_delta": min_practical_delta,
        "delta_pr_auc_point": delta_pr_auc_point,
        "delta_pr_auc_ci95": delta_pr_auc_ci95,
        "p_value_two_sided": p_value_two_sided,
        "tie_break_metrics": tie_break_metrics,
        "rationale": rationale,
    }


def _resolve_statistical_tie(
    *,
    delta_pr: float,
    lo: float,
    hi: float,
    practical_min: float,
    challenger: str,
    delta_point_map: Mapping[str, Any],
    pooled: Mapping[str, Any],
) -> tuple[str, dict[str, Any], str]:
    ci_includes_zero = lo <= 0.0 <= hi
    below_practical = abs(delta_pr) < practical_min
    tie_reasons: list[str] = []
    if ci_includes_zero:
        tie_reasons.append(f"95% CI [{lo:+.4f}, {hi:+.4f}] includes 0.0")
    if below_practical:
        tie_reasons.append(
            f"|delta_pr_auc|={abs(delta_pr):.4f} is below practical threshold {practical_min:.4f}"
        )
    if not tie_reasons:
        tie_reasons.append(
            f"delta={delta_pr:+.4f} and 95% CI [{lo:+.4f}, {hi:+.4f}] do not satisfy "
            f"a directional win beyond practical threshold {practical_min:.4f}"
        )
    tie_reason_text = "; ".join(tie_reasons)

    delta_roc = _finite_float_or_none(delta_point_map.get("roc_auc"))
    xgb_f2 = _extract_pooled_f2(pooled, "XGBoost")
    logit_f2 = _extract_pooled_f2(pooled, challenger)
    delta_f2 = (
        float(xgb_f2 - logit_f2)
        if xgb_f2 is not None and logit_f2 is not None
        else None
    )
    tie_break_metrics: dict[str, Any] = {
        "delta_roc_auc_point": delta_roc,
        "xgb_f2": xgb_f2,
        "logit_f2": logit_f2,
        "delta_f2": delta_f2,
        "explainability_advantage": _EXPLAINABILITY_ADVANTAGE_LABEL,
    }

    if (
        delta_roc is not None
        and delta_roc > 0.0
        and (delta_f2 is None or delta_f2 >= 0.0)
    ):
        selected_model = "XGBoost"
        tie_detail = (
            f"Secondary tie-break selects XGBoost (delta_roc_auc={delta_roc:+.4f} > 0"
            + (
                f", delta_f2={delta_f2:+.4f} >= 0"
                if delta_f2 is not None
                else ", F2 unavailable"
            )
            + ", exact TreeSHAP explainability advantage)."
        )
    elif (
        delta_roc is not None
        and delta_roc < 0.0
        and delta_f2 is not None
        and delta_f2 < 0.0
    ):
        selected_model = challenger
        tie_detail = (
            f"Secondary tie-break selects {challenger} "
            f"(delta_roc_auc={delta_roc:+.4f} < 0 and delta_f2={delta_f2:+.4f} < 0); "
            "requires Human Partner Ask-First approval per Spec V1 §7 before switching production."
        )
    else:
        selected_model = "XGBoost"
        tie_detail = (
            "Secondary tie-break metrics are mixed or unavailable; retaining incumbent "
            "XGBoost pending Human Partner Ask-First approval per Spec V1 §7, citing "
            f"exact TreeSHAP explainability ({_EXPLAINABILITY_ADVANTAGE_LABEL})."
        )

    rationale = (
        f"Statistical tie on pooled OOS PR-AUC ({tie_reason_text}). {tie_detail}"
    )
    return selected_model, tie_break_metrics, rationale


def select_champion_model(
    walk_forward_report: Mapping[str, Any],
    *,
    min_practical_delta: float = PAIRED_DELTA_PRACTICAL_MIN,
) -> dict[str, Any]:
    """Select champion model via formal paired-bootstrap PR-AUC decision rule (T3.4 / B-09).

    Compares ``XGBoost`` against ``Baseline_2_Logit`` using
    ``walk_forward_report["paired_oos_comparisons"]["XGBoost_vs_Logit"]``:
    1. ``XGB_WINS``: ``lo > 0.0``, ``delta > 0.0``, and ``delta >= min_practical_delta``.
    2. ``LOGIT_WINS``: ``hi < 0.0``, ``delta < 0.0``, and ``delta <= -min_practical_delta``.
    3. ``STATISTICAL_TIE``: CI includes ``0.0`` or ``|delta| < min_practical_delta``;
       breaks ties deterministically via secondary ROC-AUC, pooled F2, and exact
       TreeSHAP explainability (retaining incumbent ``XGBoost`` pending Human Partner
       Ask-First approval per Spec V1 §7 when secondary signals are mixed).
    4. ``INSUFFICIENT_EVIDENCE``: fail-closed incumbent fallback when paired bootstrap
       PR-AUC evidence is missing or non-finite.
    """
    if not isinstance(walk_forward_report, Mapping):
        raise ContractViolationError(
            "select_champion_model requires walk_forward_report to be a mapping."
        )
    if (
        isinstance(min_practical_delta, (bool, np.bool_))
        or not isinstance(min_practical_delta, numbers.Real)
        or not math.isfinite(float(min_practical_delta))
        or float(min_practical_delta) < 0.0
    ):
        raise ContractViolationError(
            "min_practical_delta must be a finite non-negative float."
        )
    practical_min = float(min_practical_delta)
    challenger = "Baseline_2_Logit"

    raw_paired = walk_forward_report.get("paired_oos_comparisons")
    paired = raw_paired if isinstance(raw_paired, Mapping) else {}
    xgb_vs_logit = paired.get("XGBoost_vs_Logit")
    raw_pooled = walk_forward_report.get("pooled_oos_cluster_bootstrap")
    pooled = raw_pooled if isinstance(raw_pooled, Mapping) else {}

    raw_delta_point = (
        xgb_vs_logit.get("delta_point") if isinstance(xgb_vs_logit, Mapping) else None
    )
    delta_point_map: Mapping[str, Any] = (
        raw_delta_point if isinstance(raw_delta_point, Mapping) else {}
    )
    raw_delta_ci95 = (
        xgb_vs_logit.get("delta_ci95") if isinstance(xgb_vs_logit, Mapping) else None
    )
    delta_ci95_map: Mapping[str, Any] = (
        raw_delta_ci95 if isinstance(raw_delta_ci95, Mapping) else {}
    )
    raw_p_value = (
        xgb_vs_logit.get("p_value_two_sided")
        if isinstance(xgb_vs_logit, Mapping)
        else None
    )
    p_value_map: Mapping[str, Any] = (
        raw_p_value if isinstance(raw_p_value, Mapping) else {}
    )

    delta_pr = _finite_float_or_none(delta_point_map.get("pr_auc"))
    ci_pr = _extract_ci95_pair(delta_ci95_map.get("pr_auc"))

    if not isinstance(xgb_vs_logit, Mapping) or delta_pr is None or ci_pr is None:
        missing_parts: list[str] = []
        if not isinstance(xgb_vs_logit, Mapping):
            missing_parts.append("paired_oos_comparisons['XGBoost_vs_Logit']")
        else:
            if delta_pr is None:
                missing_parts.append("finite delta_point['pr_auc']")
            if ci_pr is None:
                missing_parts.append("finite delta_ci95['pr_auc']")
        return _build_selection_decision(
            status="INSUFFICIENT_EVIDENCE",
            selected_model="XGBoost",
            baseline_challenger=challenger,
            min_practical_delta=practical_min,
            delta_pr_auc_point=None,
            delta_pr_auc_ci95=None,
            p_value_two_sided=None,
            tie_break_metrics={},
            rationale=(
                "Paired issuer-clustered bootstrap comparison unavailable "
                f"(missing {', '.join(missing_parts)}); retaining incumbent "
                "'XGBoost' as fail-closed fallback pending sufficient OOS evidence."
            ),
        )

    lo, hi = ci_pr
    p_val = _finite_float_or_none(p_value_map.get("pr_auc"))
    if p_val is not None and not (0.0 <= p_val <= 1.0):
        raise ContractViolationError(
            f"Paired delta p_value_two_sided must lie in [0.0, 1.0], got {p_val}."
        )

    if lo > 0.0 and delta_pr > 0.0 and delta_pr >= practical_min:
        return _build_selection_decision(
            status="XGB_WINS",
            selected_model="XGBoost",
            baseline_challenger=challenger,
            min_practical_delta=practical_min,
            delta_pr_auc_point=delta_pr,
            delta_pr_auc_ci95=[lo, hi],
            p_value_two_sided=p_val,
            tie_break_metrics={},
            rationale=(
                f"XGBoost outperforms {challenger} on pooled OOS PR-AUC "
                f"(delta={delta_pr:+.4f}, 95% CI=[{lo:+.4f}, {hi:+.4f}] strictly > 0.0 "
                f"and >= practical threshold {practical_min:.4f})."
            ),
        )

    if hi < 0.0 and delta_pr < 0.0 and delta_pr <= -practical_min:
        return _build_selection_decision(
            status="LOGIT_WINS",
            selected_model=challenger,
            baseline_challenger=challenger,
            min_practical_delta=practical_min,
            delta_pr_auc_point=delta_pr,
            delta_pr_auc_ci95=[lo, hi],
            p_value_two_sided=p_val,
            tie_break_metrics={},
            rationale=(
                f"{challenger} outperforms XGBoost on pooled OOS PR-AUC "
                f"(delta={delta_pr:+.4f}, 95% CI=[{lo:+.4f}, {hi:+.4f}] strictly < 0.0 "
                f"and <= -{practical_min:.4f}); requires Human Partner Ask-First approval "
                "per Spec V1 §7 before switching production serving model."
            ),
        )

    selected_model, tie_break_metrics, rationale = _resolve_statistical_tie(
        delta_pr=delta_pr,
        lo=lo,
        hi=hi,
        practical_min=practical_min,
        challenger=challenger,
        delta_point_map=delta_point_map,
        pooled=pooled,
    )
    return _build_selection_decision(
        status="STATISTICAL_TIE",
        selected_model=selected_model,
        baseline_challenger=challenger,
        min_practical_delta=practical_min,
        delta_pr_auc_point=delta_pr,
        delta_pr_auc_ci95=[lo, hi],
        p_value_two_sided=p_val,
        tie_break_metrics=tie_break_metrics,
        rationale=rationale,
    )


def paired_cluster_bootstrap_delta(
    y: NDArray[np.int8],
    score_a: NDArray[np.float64],
    score_b: NDArray[np.float64],
    issuer_ids: NDArray[Any],
    *,
    n_bootstrap: int = 1000,
    seed: int = 42,
) -> dict[str, Any]:
    """Paired issuer-clustered bootstrap 95% CI for Δ = metric(A) − metric(B).

    Same resampling scheme as cluster_bootstrap_metrics (GATE-ML-4): the
    same issuer-cluster draws are scored by BOTH models, so each CI is on
    the paired per-draw difference — not a difference of two independent
    CIs. A feature change is gated by these CIs excluding 0 (PLAN_03
    Global Constraints).

    Sign convention (PLAN_03 T3.1): Δ = metric(A) − metric(B), so a
    positive delta means A is better for pr_auc/roc_auc (higher is
    better) and a NEGATIVE delta means A is better for brier_score
    (lower is better). Rows are aligned by position: ``y``, ``score_a``,
    ``score_b`` and ``issuer_ids`` must describe the same pooled OOS rows
    in the same order.

    ``p_value_two_sided[k]`` is the standard bootstrap two-sided
    p-value for metric ``k``: ``min(1.0, 2 * min(P(delta <= 0),
    P(delta >= 0)))`` over the valid bootstrap deltas (capped at 1.0 so
    an all-zero delta gives p = 1.0, not 2.0).

    Validity rule (same as cluster_bootstrap_metrics): a draw counts
    toward ``n_bootstrap_valid`` only when both classes are present AND
    all six metric values (3 metrics x 2 models) are finite. A metric's
    CI and p-value are ``None`` when fewer than 10 valid draws exist.
    """
    a = np.asarray(score_a, dtype=np.float64)
    b = np.asarray(score_b, dtype=np.float64)
    y_arr = np.asarray(y, dtype=np.int8)
    iss = np.asarray(issuer_ids)
    finite = np.isfinite(a) & np.isfinite(b)
    y_fin = y_arr[finite]
    a_fin = a[finite]
    b_fin = b[finite]
    iss_fin = iss[finite]
    point_a = _metrics(y_fin, a_fin)
    point_b = _metrics(y_fin, b_fin)
    delta_point: dict[str, float | None] = {}
    for k in _PAIRED_DELTA_METRIC_KEYS:
        pa = point_a[k]
        pb = point_b[k]
        delta_point[k] = float(pa - pb) if pa is not None and pb is not None else None
    if (
        y_fin.size == 0
        or np.unique(y_fin).size < 2
        or any(v is None for v in delta_point.values())
    ):
        return {
            "delta_point": delta_point,
            "delta_ci95": {k: None for k in _PAIRED_DELTA_METRIC_KEYS},
            "p_value_two_sided": {k: None for k in _PAIRED_DELTA_METRIC_KEYS},
            "n_bootstrap_valid": 0,
            "n_clusters": 0,
        }

    unique_issuers = np.unique(iss_fin)
    cluster_indices = [np.flatnonzero(iss_fin == iss) for iss in unique_issuers]
    n_clusters = len(cluster_indices)
    rng = np.random.default_rng(seed)
    samples: dict[str, list[float]] = {k: [] for k in _PAIRED_DELTA_METRIC_KEYS}
    valid_draws = 0
    for _ in range(n_bootstrap):
        drawn_clusters = rng.integers(0, n_clusters, size=n_clusters)
        idx = np.concatenate([cluster_indices[int(c)] for c in drawn_clusters])
        y_b = y_fin[idx]
        if np.unique(y_b).size < 2:
            continue
        m_a = _metrics(y_b, a_fin[idx])
        m_b = _metrics(y_b, b_fin[idx])
        pairs: list[tuple[str, float, float]] = []
        all_finite = True
        for k in _PAIRED_DELTA_METRIC_KEYS:
            va = m_a[k]
            vb = m_b[k]
            if va is None or vb is None or not (np.isfinite(va) and np.isfinite(vb)):
                all_finite = False
                break
            pairs.append((k, float(va), float(vb)))
        if not all_finite:
            continue
        valid_draws += 1
        for k, fa, fb in pairs:
            samples[k].append(fa - fb)

    delta_ci95: dict[str, list[float] | None] = {}
    p_value_two_sided: dict[str, float | None] = {}
    for k in _PAIRED_DELTA_METRIC_KEYS:
        vals = samples[k]
        if len(vals) >= 10:
            lo, hi = np.percentile(vals, [2.5, 97.5])
            delta_ci95[k] = [float(lo), float(hi)]
            arr = np.asarray(vals, dtype=np.float64)
            p_value_two_sided[k] = float(
                min(1.0, 2.0 * min(np.mean(arr <= 0.0), np.mean(arr >= 0.0)))
            )
        else:
            delta_ci95[k] = None
            p_value_two_sided[k] = None
    return {
        "delta_point": delta_point,
        "delta_ci95": delta_ci95,
        "p_value_two_sided": p_value_two_sided,
        "n_bootstrap_valid": valid_draws,
        "n_clusters": n_clusters,
    }


def paired_cluster_bootstrap_delta_pr_auc(
    y: NDArray[np.int8],
    score_a: NDArray[np.float64],
    score_b: NDArray[np.float64],
    issuer_ids: NDArray[Any],
    *,
    n_bootstrap: int = 1000,
    seed: int = 42,
) -> dict[str, Any]:
    """Paired issuer-clustered bootstrap 95% CI for ΔPR-AUC (score_b − score_a).

    Same resampling scheme as cluster_bootstrap_metrics (GATE-ML-4): the
    same issuer-cluster draws are scored by BOTH models, so the CI is on
    the paired per-draw difference — not a difference of two independent
    CIs. A feature change is gated by this CI excluding 0 (PLAN_03 Global
    Constraints). Rows are aligned by position: ``y``, ``score_a``,
    ``score_b`` and ``issuer_ids`` must describe the same pooled OOS rows
    in the same order (the eval script aligns runs by (issuer_id,
    period_end_date) before calling this).

    T3.1: delegates to :func:`paired_cluster_bootstrap_delta` with A/B
    swapped, so the B − A sign convention of this helper is preserved
    exactly (the new function defines Δ = A − B). Return shape and
    behavior are unchanged.
    """
    result = paired_cluster_bootstrap_delta(
        y, score_b, score_a, issuer_ids, n_bootstrap=n_bootstrap, seed=seed
    )
    return {
        "point": result["delta_point"]["pr_auc"],
        "ci95": result["delta_ci95"]["pr_auc"],
        "n_bootstrap_valid": result["n_bootstrap_valid"],
        "n_clusters": result["n_clusters"],
    }


def _format_exc_reason(exc: Exception) -> str:
    """Format an exception without leaving a dangling colon when its message is empty."""
    msg = str(exc).strip()
    return f"{type(exc).__name__}: {msg}" if msg else type(exc).__name__


def _as_date_expr(col_name: str, dtype: pl.DataType) -> pl.Expr:
    """Safely coerce a Date, Datetime, or ISO date/datetime String column to pl.Date."""
    if dtype == pl.Date:
        return pl.col(col_name)
    if isinstance(dtype, pl.Datetime):
        return pl.col(col_name).dt.date()
    if dtype in (pl.String, pl.Utf8):
        return (
            pl.col(col_name)
            .str.strip_chars()
            .str.slice(0, 10)
            .str.to_date("%Y-%m-%d", strict=False)
        )
    return pl.col(col_name).cast(pl.Date)


def _compute_recent_train_prevalence(
    train_fold: pl.DataFrame,
    *,
    test_start: date,
    target: str = "distress_target",
    n_quarters: int = RECENT_PREVALENCE_QUARTERS,
) -> tuple[float | None, dict[str, Any]]:
    """Compute strictly PIT-historical empirical prevalence over the most recent calendar quarters."""
    if (
        isinstance(n_quarters, (bool, np.bool_))
        or not isinstance(n_quarters, numbers.Integral)
        or int(n_quarters) < 1
    ):
        raise ContractViolationError(
            f"n_quarters must be a non-bool integer >= 1, got {n_quarters!r}."
        )
    n_quarters_int = int(n_quarters)
    empty_meta: dict[str, Any] = {
        "quarters_count": 0,
        "sample_count": 0,
        "positive_count": 0,
        "window_start": None,
        "window_end": None,
    }
    if (
        train_fold.is_empty()
        or "period_end_date" not in train_fold.columns
        or target not in train_fold.columns
    ):
        return None, empty_meta

    obs_expr = _as_date_expr("period_end_date", train_fold.schema["period_end_date"])
    target_dtype = train_fold.schema[target]
    target_valid = (
        pl.col(target).is_not_null() & pl.col(target).is_finite()
        if target_dtype.is_float()
        else pl.col(target).is_not_null()
    )
    hist = train_fold.with_columns(obs_expr.alias("_recent_obs_date")).filter(
        (pl.col("_recent_obs_date") < test_start) & target_valid
    )
    if "_period_available_at" in hist.columns:
        avail_expr = _as_date_expr(
            "_period_available_at", hist.schema["_period_available_at"]
        )
        hist = hist.filter(avail_expr < test_start)
    if "label_available_at" in hist.columns:
        label_expr = _as_date_expr(
            "label_available_at", hist.schema["label_available_at"]
        )
        hist = hist.filter(label_expr <= test_start)
    if hist.is_empty():
        return None, empty_meta

    hist = hist.with_columns(
        (
            pl.col("_recent_obs_date").dt.year().cast(pl.Int32) * 4
            + (pl.col("_recent_obs_date").dt.month().cast(pl.Int32) - 1) // 3
        ).alias("_recent_cal_quarter")
    )
    distinct_quarters = sorted(
        int(q)
        for q in hist.get_column("_recent_cal_quarter").drop_nulls().unique().to_list()
    )
    if not distinct_quarters:
        return None, empty_meta
    recent_quarters = distinct_quarters[-n_quarters_int:]
    recent = hist.filter(pl.col("_recent_cal_quarter").is_in(recent_quarters))
    y_recent = recent.get_column(target).to_numpy().astype(np.int8)
    sample_count = int(y_recent.size)
    if sample_count == 0:
        return None, empty_meta
    pos_count = int((y_recent == 1).sum())
    prevalence = float(y_recent.mean())
    min_date = recent.get_column("_recent_obs_date").min()
    max_date = recent.get_column("_recent_obs_date").max()
    meta: dict[str, Any] = {
        "quarters_count": len(recent_quarters),
        "sample_count": sample_count,
        "positive_count": pos_count,
        "window_start": min_date.isoformat() if isinstance(min_date, date) else None,
        "window_end": max_date.isoformat() if isinstance(max_date, date) else None,
    }
    return prevalence, meta


def _evaluate_calibration_variant(
    y: NDArray[np.int8],
    prob: NDArray[np.float64] | None,
    *,
    reference_prevalence: float | NDArray[np.float64] | None,
    extra: Mapping[str, Any] | None = None,
    none_when_empty: bool = False,
) -> dict[str, Any] | None:
    """Evaluate ECE (uniform/quantile), Brier score, and BSS on finite rows of a variant."""
    if prob is None:
        return None
    finite = np.isfinite(prob)
    n_valid = int(finite.sum())
    if none_when_empty and n_valid < 1:
        return None
    y_fin = y[finite]
    p_fin = prob[finite]
    ref_fin: float | NDArray[np.float64] | None = (
        _resolve_per_row_array(reference_prevalence, finite, "reference_prevalence")
        if reference_prevalence is not None
        else None
    )
    ece = compute_calibration_ece(y_fin, p_fin)
    m_vals = _metrics(y_fin, p_fin, reference_prevalence=ref_fin)
    payload: dict[str, Any] = {
        **ece,
        "brier_score": m_vals["brier_score"],
        "brier_skill_score": m_vals["brier_skill_score"],
        "n_valid_rows": n_valid,
    }
    if extra:
        payload.update(extra)
    return payload


def _pack_calibration_comparison(
    raw_variant: dict[str, Any] | None,
    recent8q_variant: dict[str, Any] | None,
    sld_variant: dict[str, Any] | None,
) -> dict[str, Any]:
    """Pack parallel ECE, Brier, and BSS comparisons across raw Platt, recent-8Q, and SLD EM."""
    return {
        "ece_raw_platt": raw_variant["ece_uniform"]
        if raw_variant is not None
        else None,
        "ece_prior_adjusted_recent8q": (
            recent8q_variant["ece_uniform"] if recent8q_variant is not None else None
        ),
        "ece_sld_em": sld_variant["ece_uniform"] if sld_variant is not None else None,
        "ece_quantile_raw_platt": (
            raw_variant["ece_quantile"] if raw_variant is not None else None
        ),
        "ece_quantile_prior_adjusted_recent8q": (
            recent8q_variant["ece_quantile"] if recent8q_variant is not None else None
        ),
        "ece_quantile_sld_em": (
            sld_variant["ece_quantile"] if sld_variant is not None else None
        ),
        "brier_raw_platt": (
            raw_variant["brier_score"] if raw_variant is not None else None
        ),
        "brier_prior_adjusted_recent8q": (
            recent8q_variant["brier_score"] if recent8q_variant is not None else None
        ),
        "brier_sld_em": sld_variant["brier_score"] if sld_variant is not None else None,
        "bss_raw_platt": (
            raw_variant["brier_skill_score"] if raw_variant is not None else None
        ),
        "bss_prior_adjusted_recent8q": (
            recent8q_variant["brier_skill_score"]
            if recent8q_variant is not None
            else None
        ),
        "bss_sld_em": (
            sld_variant["brier_skill_score"] if sld_variant is not None else None
        ),
        "raw_platt": raw_variant,
        "prior_adjusted_recent8q": recent8q_variant,
        "sld_em": sld_variant,
    }


def _build_per_year_prior_shift_diagnostics(
    y_common: NDArray[np.int8],
    raw_probs_by_model: Mapping[str, NDArray[np.float64]],
    *,
    source_prior: float,
    train_prevalence: float | None = None,
    recent_train_prevalence: float | None,
    recent_8q_window: Mapping[str, Any],
    model_names: tuple[str, ...],
) -> tuple[
    dict[str, Any],
    dict[str, NDArray[np.float64] | None],
    dict[str, NDArray[np.float64] | None],
]:
    """Compute parallel per-year prior-shift calibration diagnostics without mutating raw scores."""
    source_prior_val = _finite_float_or_none(source_prior)
    train_prev_val = (
        _finite_float_or_none(train_prevalence)
        if train_prevalence is not None
        else source_prior_val
    )
    valid_source_prior = source_prior_val is not None and 0.0 < source_prior_val < 1.0
    ref_prev = (
        train_prev_val
        if (train_prev_val is not None and train_prev_val > 0.0)
        else None
    )
    recent_prior_val = _finite_float_or_none(recent_train_prevalence)
    valid_recent_prior = recent_prior_val is not None and 0.0 < recent_prior_val < 1.0

    models_diag: dict[str, Any] = {}
    adj_recent8q_by_model: dict[str, NDArray[np.float64] | None] = {}
    adj_sld_by_model: dict[str, NDArray[np.float64] | None] = {}

    for m in model_names:
        p_raw = raw_probs_by_model[m]
        raw_var = _evaluate_calibration_variant(
            y_common, p_raw, reference_prevalence=ref_prev
        )
        has_finite_raw = p_raw.size > 0 and bool(np.any(np.isfinite(p_raw)))

        p_recent8q: NDArray[np.float64] | None = None
        if (
            has_finite_raw
            and valid_source_prior
            and valid_recent_prior
            and source_prior_val is not None
            and recent_prior_val is not None
        ):
            p_recent8q = adjust_prior_shift_probabilities(
                p_raw,
                source_prior=source_prior_val,
                target_prior=recent_prior_val,
            )
        recent8q_var = _evaluate_calibration_variant(
            y_common,
            p_recent8q,
            reference_prevalence=ref_prev,
            extra={"target_prior": recent_prior_val}
            if p_recent8q is not None
            else None,
        )

        sld_prior: float | None = None
        p_sld: NDArray[np.float64] | None = None
        if has_finite_raw and valid_source_prior and source_prior_val is not None:
            sld_prior, p_sld = estimate_sld_em_prior(
                p_raw,
                source_prior=source_prior_val,
                max_iter=SLD_EM_DIAGNOSTIC_MAX_ITER,
            )
        sld_var = _evaluate_calibration_variant(
            y_common,
            p_sld,
            reference_prevalence=ref_prev,
            extra={"estimated_prior": sld_prior} if p_sld is not None else None,
        )

        adj_recent8q_by_model[m] = p_recent8q
        adj_sld_by_model[m] = p_sld
        models_diag[m] = {
            "source_prior": source_prior_val,
            "train_prevalence": train_prev_val,
            "recent_train_prevalence": recent_prior_val,
            "sld_em_estimated_prior": sld_prior,
            **_pack_calibration_comparison(raw_var, recent8q_var, sld_var),
        }

    return (
        {
            "recent_8q_window": dict(recent_8q_window),
            "models": models_diag,
        },
        adj_recent8q_by_model,
        adj_sld_by_model,
    )


def _build_pooled_prior_shift_diagnostics(
    all_y: NDArray[np.int8],
    pooled_ref_vec: NDArray[np.float64] | None,
    raw_probs: Mapping[str, NDArray[np.float64]],
    recent8q_probs: Mapping[str, NDArray[np.float64]],
    sld_probs: Mapping[str, NDArray[np.float64]],
    *,
    model_names: tuple[str, ...],
) -> dict[str, Any]:
    """Compute pooled parallel prior-shift calibration diagnostics with identical row masking."""
    pooled_diag: dict[str, Any] = {}
    n_total = int(all_y.size)
    for m in model_names:
        p_raw = raw_probs[m]
        p_recent8q = recent8q_probs[m]
        p_sld = sld_probs[m]
        raw_var = _evaluate_calibration_variant(
            all_y, p_raw, reference_prevalence=pooled_ref_vec, none_when_empty=True
        )
        recent8q_var = _evaluate_calibration_variant(
            all_y,
            p_recent8q,
            reference_prevalence=pooled_ref_vec,
            none_when_empty=True,
        )
        sld_var = _evaluate_calibration_variant(
            all_y, p_sld, reference_prevalence=pooled_ref_vec, none_when_empty=True
        )
        pooled_diag[m] = {
            "n_total_rows": n_total,
            "n_valid_rows": {
                "raw_platt": int(np.isfinite(p_raw).sum()),
                "prior_adjusted_recent8q": int(np.isfinite(p_recent8q).sum()),
                "sld_em": int(np.isfinite(p_sld).sum()),
            },
            **_pack_calibration_comparison(raw_var, recent8q_var, sld_var),
        }
    return pooled_diag


def run_expanding_walk_forward_evaluation(
    facts: pl.DataFrame,
    issuers: pl.DataFrame,
    *,
    as_of: date,
    test_years: Sequence[int] = (2021, 2022, 2023, 2024, 2025),
    features: tuple[str, ...] = SECTOR_ADJUSTED_FEATURES,
    require_exact_filing: bool = True,
    statement_scope: str = "CONSOLIDATED",
    taxonomy_version: str | None = "VAS_TT200_2014",
    target_mode: str | None = None,
    regulatory_events: pl.DataFrame | None = None,
    min_unique_positive_issuers: int = 3,
    n_bootstrap: int = 1000,
    seed: int = 42,
    precomputed_as_of_scored: pl.DataFrame | None = None,
    strict_years: bool = True,
    tier_cutoffs: tuple[float, float, float, float] | None = None,
    statutory_delay_days: int = 0,
    market_prices: pl.DataFrame | None = None,
    leading_disclosure_events: pl.DataFrame | None = None,
    include_forensic_proxies: bool | None = None,
    peer_standardization_mode: PeerStandardizationMode | None = None,
    min_cluster_peers: int = 10,
    prior_shift_calibration: PriorShiftCalibrationMode = "none",
    # T2.5: when True, also return the pooled OOS row keys, labels and
    # per-model scores (JSON-safe plain lists) so the eval script can align
    # two runs and pair their ΔPR-AUC. Default False: existing callers see
    # no behavior or payload change.
    return_pooled_scores: bool = False,
) -> dict[str, Any]:
    """Execute 2-Way Purged Expanding Walk-Forward (2021..2025) with Cluster Bootstrap CI & Unseen Issuers."""
    resolved_prior_shift = validate_prior_shift_calibration(prior_shift_calibration)
    validated_peer_mode = (
        validate_peer_standardization_mode(peer_standardization_mode)
        if peer_standardization_mode is not None
        else None
    )
    validated_min_cluster_peers = validate_min_cluster_peers(min_cluster_peers)
    effective_peer_group_col = (
        PIT_PEER_CLUSTER_COL
        if validated_peer_mode == "PIT_ACCOUNTING_CLUSTER"
        else INDUSTRY
    )
    requested_years = list(dict.fromkeys(int(y) for y in test_years))
    skipped_years: list[int] = []
    skipped_year_reasons: dict[str, str] = {}

    def _record_skip(year: int, reason: str) -> None:
        clean_reason = reason.strip() or "unspecified reason"
        key = str(year)
        if key in skipped_year_reasons:
            return
        skipped_years.append(year)
        skipped_year_reasons[key] = clean_reason
        logger.warning(
            "Skipping walk-forward year %d (strict_years=False): %s",
            year,
            clean_reason,
        )

    if strict_years:
        candidate_years = requested_years
    else:
        candidate_years = []
        for y in requested_years:
            if date(y, 1, 1) <= as_of:
                candidate_years.append(y)
            else:
                _record_skip(
                    y,
                    f"test year start {date(y, 1, 1).isoformat()} exceeds PIT as_of {as_of.isoformat()}",
                )

    # Split construction stays strictly fail-closed on ContractViolationError
    # regardless of strict_years (Ruling R14): global schema, parameter, and PIT
    # contract errors must never be swallowed. Gate multimodal inputs upfront so
    # missing required inputs fail closed before the per-year loop and 23-feature
    # pipelines never invoke Merton DTD or discard unused multimodal columns.
    ml_market_prices, ml_leading_events, needs_forensic = (
        resolve_multimodal_inputs_for_features(
            features,
            market_prices=market_prices,
            leading_disclosure_events=leading_disclosure_events,
        )
    )
    effective_include_forensic = (
        needs_forensic
        if include_forensic_proxies is None
        else bool(include_forensic_proxies)
    )
    if strict_years:
        splits_by_year = (
            build_expanding_walk_forward_splits(
                facts,
                issuers,
                test_years=candidate_years,
                as_of=as_of,
                require_exact_filing=require_exact_filing,
                statement_scope=statement_scope,
                taxonomy_version=taxonomy_version,
                target_mode=target_mode,
                regulatory_events=regulatory_events,
                precomputed_as_of_scored=precomputed_as_of_scored,
                statutory_delay_days=statutory_delay_days,
                market_prices=ml_market_prices,
                leading_disclosure_events=ml_leading_events,
                include_forensic_proxies=effective_include_forensic,
                peer_standardization_mode=validated_peer_mode,
                min_cluster_peers=validated_min_cluster_peers,
            )
            if candidate_years
            else {}
        )
    else:
        splits_by_year = {}
        for year in candidate_years:
            try:
                year_splits = build_expanding_walk_forward_splits(
                    facts,
                    issuers,
                    test_years=(year,),
                    as_of=as_of,
                    require_exact_filing=require_exact_filing,
                    statement_scope=statement_scope,
                    taxonomy_version=taxonomy_version,
                    target_mode=target_mode,
                    regulatory_events=regulatory_events,
                    precomputed_as_of_scored=precomputed_as_of_scored,
                    statutory_delay_days=statutory_delay_days,
                    market_prices=ml_market_prices,
                    leading_disclosure_events=ml_leading_events,
                    include_forensic_proxies=effective_include_forensic,
                    peer_standardization_mode=validated_peer_mode,
                    min_cluster_peers=validated_min_cluster_peers,
                )
            except InsufficientModelData as exc:
                _record_skip(year, _format_exc_reason(exc))
                continue
            splits_by_year[year] = year_splits[year]
    model_names = ("Baseline_1_AltmanZ", "Baseline_2_Logit", "XGBoost")
    metric_keys = tuple(
        "roc_auc pr_auc brier_score brier_skill_score "
        "recall_at_top_5_percent recall_at_top_10_percent".split()
    )

    per_year: dict[str, Any] = {}
    evaluated_years: list[int] = []
    last_cutoffs: tuple[float, float, float, float] = (
        tier_cutoffs if tier_cutoffs is not None else DEFAULT_RISK_TIER_CUTOFFS
    )
    pooled_y: list[NDArray[np.int8]] = []
    pooled_iss: list[NDArray[Any]] = []
    pooled_years: list[NDArray[np.int32]] = []
    pooled_ref_prevs: list[NDArray[np.float64]] = []
    pooled_tiers: list[str | None] = []
    pooled_scores: dict[str, list[NDArray[np.float64]]] = {m: [] for m in model_names}
    pooled_raw_platt_scores: dict[str, list[NDArray[np.float64]]] = {
        m: [] for m in model_names
    }
    pooled_recent8q_scores: dict[str, list[NDArray[np.float64]]] = {
        m: [] for m in model_names
    }
    pooled_sld_scores: dict[str, list[NDArray[np.float64]]] = {
        m: [] for m in model_names
    }
    # T2.5: row keys for the pooled OOS rows, parallel to pooled_y — only
    # populated when return_pooled_scores=True.
    pooled_keys: list[list[str]] = []
    pooled_f2_thresholds: dict[str, list[NDArray[np.float64]]] = {
        m: [] for m in model_names
    }
    unseen_y: list[NDArray[np.int8]] = []
    unseen_iss: list[NDArray[Any]] = []
    unseen_ref_prevs: list[NDArray[np.float64]] = []
    unseen_scores: dict[str, list[NDArray[np.float64]]] = {m: [] for m in model_names}
    unseen_f2_thresholds: dict[str, list[NDArray[np.float64]]] = {
        m: [] for m in model_names
    }

    for year in candidate_years:
        if year not in splits_by_year:
            continue
        fold_pair = splits_by_year[year]
        tr_df = fold_pair["train"]
        te_df = fold_pair["test"]
        empty_reason: str | None = None
        if tr_df.is_empty() and te_df.is_empty():
            empty_reason = "empty train and test folds"
        elif tr_df.is_empty():
            empty_reason = "empty train fold"
        elif te_df.is_empty():
            empty_reason = "empty test fold"

        test_start = date(int(year), 1, 1)
        if not strict_years:
            if empty_reason is not None:
                _record_skip(year, empty_reason)
                continue
            try:
                trained = train_distress_model(
                    tr_df,
                    validation=None,
                    features=features,
                    min_unique_positive_issuers=min_unique_positive_issuers,
                    peer_group_col=effective_peer_group_col,
                    prior_shift_calibration=resolved_prior_shift,
                    calibration_cutoff=test_start,
                )
            except (InsufficientModelData, ContractViolationError) as exc:
                _record_skip(year, _format_exc_reason(exc))
                continue
        else:
            if tr_df.is_empty():
                raise ContractViolationError(
                    f"Walk-forward train fold for year {year} is empty."
                )
            if te_df.is_empty():
                raise InsufficientModelData(
                    f"Walk-forward test fold for year {year} is empty."
                )
            trained = train_distress_model(
                tr_df,
                validation=None,
                features=features,
                min_unique_positive_issuers=min_unique_positive_issuers,
                peer_group_col=effective_peer_group_col,
                prior_shift_calibration=resolved_prior_shift,
                calibration_cutoff=test_start,
            )

        # Post-training evaluation remains strictly fail-closed so non-corporate
        # leakage or corrupt evaluation folds are never silently skipped.
        tr_prepared = _prepare_eval_fold(tr_df, target="distress_target")
        te_prepared = _prepare_eval_fold(te_df, target="distress_target")
        train_eval = evaluate_distress_models(
            trained,
            tr_prepared,
            evaluation_role="IN_SAMPLE_TRAIN_OVERFITTING_DIAGNOSTIC",
            n_bootstrap=0,
            seed=seed,
        )
        test_eval = evaluate_distress_models(
            trained,
            te_prepared,
            evaluation_role="OUT_OF_SAMPLE_TEST",
            n_bootstrap=n_bootstrap,
            seed=seed,
        )
        unseen_df = filter_true_unseen_issuers(
            te_prepared,
            test_start=date(int(year), 1, 1),
            regulatory_events=regulatory_events,
            train_fold=tr_prepared,
        )
        unseen_eval = evaluate_distress_models(
            trained,
            unseen_df,
            evaluation_role="OUT_OF_SAMPLE_TRUE_UNSEEN_ISSUERS",
            n_bootstrap=n_bootstrap,
            seed=seed,
        )
        fold_cutoffs = (
            tier_cutoffs if tier_cutoffs is not None else trained.risk_tier_cutoffs
        )
        if tier_cutoffs is None:
            last_cutoffs = trained.risk_tier_cutoffs
        evaluated_years.append(year)

        # Accumulate pooled common-sample OOS predictions for Cluster Bootstrap 95% CI.
        # Each observation keeps its own strictly historical train_prevalence_Y (zero future-fold peek).
        recent_train_prevalence, recent_8q_window = _compute_recent_train_prevalence(
            tr_prepared, test_start=test_start
        )
        y_common_fold: NDArray[np.int8] = np.empty(0, dtype=np.int8)
        raw_probs_fold: dict[str, NDArray[np.float64]] = {
            m: np.empty(0, dtype=np.float64) for m in model_names
        }
        has_common_rows = False
        if not te_prepared.is_empty():
            y_t, alt_p, log_p, xgb_p, common = _score_three_models(
                trained, te_prepared, target="distress_target"
            )
            if np.any(common):
                has_common_rows = True
                n_common = int(common.sum())
                y_common_fold = y_t[common]
                if getattr(trained, "prior_shift_applied", False):
                    _, raw_alt_p, raw_log_p, raw_xgb_p, _ = _score_three_models(
                        trained,
                        te_prepared,
                        target="distress_target",
                        apply_prior_shift=False,
                    )
                    raw_probs_fold = {
                        "Baseline_1_AltmanZ": raw_alt_p[common],
                        "Baseline_2_Logit": raw_log_p[common],
                        "XGBoost": raw_xgb_p[common],
                    }
                else:
                    raw_probs_fold = {
                        "Baseline_1_AltmanZ": alt_p[common],
                        "Baseline_2_Logit": log_p[common],
                        "XGBoost": xgb_p[common],
                    }
                pooled_y.append(y_common_fold)
                pooled_iss.append(
                    te_prepared.get_column("issuer_id").to_numpy()[common]
                )
                pooled_years.append(np.full(n_common, int(year), dtype=np.int32))
                pooled_ref_prevs.append(
                    np.full(n_common, trained.train_prevalence, dtype=np.float64)
                )
                pooled_scores["Baseline_1_AltmanZ"].append(alt_p[common])
                pooled_scores["Baseline_2_Logit"].append(log_p[common])
                pooled_scores["XGBoost"].append(xgb_p[common])
                for m in model_names:
                    pooled_raw_platt_scores[m].append(raw_probs_fold[m])
                # Each pooled row keeps its own year's OOF-frozen F2 threshold
                # (trained.f2_thresholds[m]) — 0% lookahead, never the 2025
                # threshold or any other year's threshold.
                for m in model_names:
                    pooled_f2_thresholds[m].append(
                        np.full(n_common, trained.f2_thresholds[m], dtype=np.float64)
                    )
                pooled_tiers.extend(assign_risk_tiers(xgb_p[common], fold_cutoffs))
                if return_pooled_scores:
                    # T2.5: row keys parallel to the pooled rows, so two runs
                    # can be aligned by (issuer_id, period_end_date) for a
                    # paired ΔPR-AUC. Same [common] mask as pooled_y.
                    common_idx = np.flatnonzero(common)
                    key_iss = te_prepared.get_column("issuer_id").to_numpy()[common_idx]
                    key_date = (
                        te_prepared.get_column("period_end_date")
                        .cast(pl.String)
                        .to_numpy()[common_idx]
                    )
                    pooled_keys.extend(
                        [
                            [str(iss), str(d)]
                            for iss, d in zip(key_iss, key_date, strict=True)
                        ]
                    )

        # Ruling R15: MarginPlattCalibrator fits unpenalized logistic regression on y_cal,
        # so p_raw is anchored to calibration_prevalence (falling back to train_prevalence only
        # when unavailable), while BSS climatology continues using trained.train_prevalence.
        cal_prev_val = _finite_float_or_none(
            getattr(trained, "calibration_prevalence", None)
        )
        saerens_source_prior = (
            cal_prev_val if cal_prev_val is not None else trained.train_prevalence
        )
        (
            per_year_prior_shift_diag,
            adj_recent8q_fold,
            adj_sld_fold,
        ) = _build_per_year_prior_shift_diagnostics(
            y_common_fold,
            raw_probs_fold,
            source_prior=saerens_source_prior,
            train_prevalence=trained.train_prevalence,
            recent_train_prevalence=recent_train_prevalence,
            recent_8q_window=recent_8q_window,
            model_names=model_names,
        )
        if has_common_rows:
            n_common_diag = int(y_common_fold.size)
            for m in model_names:
                p_r8 = adj_recent8q_fold[m]
                p_em = adj_sld_fold[m]
                pooled_recent8q_scores[m].append(
                    p_r8
                    if p_r8 is not None
                    else np.full(n_common_diag, np.nan, dtype=np.float64)
                )
                pooled_sld_scores[m].append(
                    p_em
                    if p_em is not None
                    else np.full(n_common_diag, np.nan, dtype=np.float64)
                )

        if not unseen_df.is_empty():
            y_u, alt_u, log_u, xgb_u, common_u = _score_three_models(
                trained, unseen_df, target="distress_target"
            )
            if np.any(common_u):
                n_common_u = int(common_u.sum())
                unseen_y.append(y_u[common_u])
                unseen_iss.append(
                    unseen_df.get_column("issuer_id").to_numpy()[common_u]
                )
                unseen_ref_prevs.append(
                    np.full(n_common_u, trained.train_prevalence, dtype=np.float64)
                )
                unseen_scores["Baseline_1_AltmanZ"].append(alt_u[common_u])
                unseen_scores["Baseline_2_Logit"].append(log_u[common_u])
                unseen_scores["XGBoost"].append(xgb_u[common_u])
                for m in model_names:
                    unseen_f2_thresholds[m].append(
                        np.full(n_common_u, trained.f2_thresholds[m], dtype=np.float64)
                    )

        per_year[str(year)] = {
            "train_rows": int(tr_prepared.height),
            "train_positive_rows": int((tr_prepared["distress_target"] == 1).sum()),
            "train_unique_positive_issuers": int(
                tr_prepared.filter(pl.col("distress_target") == 1)[
                    "issuer_id"
                ].n_unique()
            ),
            "train_prevalence": trained.train_prevalence,
            "calibration_prevalence": cal_prev_val,
            "recent_train_prevalence": recent_train_prevalence,
            "oof_strategy": trained.oof_strategy,
            "temporal_validation_windows": getattr(
                trained, "temporal_validation_windows", {}
            ),
            "best_n_estimators": trained.best_n_estimators,
            "scale_pos_weight": trained.scale_pos_weight,
            "min_child_weight": trained.min_child_weight,
            "platt_slope": trained.platt_slope,
            "platt_intercept": trained.platt_intercept,
            "prior_shift_calibration": getattr(
                trained, "prior_shift_calibration", resolved_prior_shift
            ),
            "prior_shift_applied": bool(getattr(trained, "prior_shift_applied", False)),
            "prior_shift_target_prior": getattr(
                trained, "prior_shift_target_prior", None
            ),
            "train_models": train_eval["models"],
            "test": test_eval,
            "true_unseen_issuers": unseen_eval,
            "prior_shift_calibration_diagnostics": per_year_prior_shift_diag,
            # T1.5: per-event-type recall of the test-fold onsets, wired into
            # the real WF function (run_expanding_walk_forward_evaluation).
            # None when no regulatory ledger was supplied (Mode A runs have
            # no event to attribute to).
            "per_event_type_recall": (
                evaluate_per_event_type_recall(trained, te_prepared, regulatory_events)
                if regulatory_events is not None
                else None
            ),
        }

    def _summarize_yearly(
        section_key: str,
    ) -> dict[str, dict[str, dict[str, float | None]]]:
        summary: dict[str, dict[str, dict[str, float | None]]] = {}
        for m in model_names:
            summary[m] = {}
            for k in metric_keys:
                vals = [
                    float(per_year[str(yr)][section_key]["models"][m][k])
                    for yr in evaluated_years
                    if per_year[str(yr)][section_key]["models"][m].get(k) is not None
                ]
                if vals:
                    summary[m][k] = {
                        "mean": float(np.mean(vals)),
                        "std": float(np.std(vals, ddof=1)) if len(vals) > 1 else 0.0,
                        "n_years": len(vals),
                    }
                else:
                    summary[m][k] = {"mean": None, "std": None, "n_years": 0}
        return summary

    pooled_ref_vec = np.concatenate(pooled_ref_prevs) if pooled_ref_prevs else None
    pooled_ref_prev = (
        float(np.mean(pooled_ref_vec)) if pooled_ref_vec is not None else None
    )
    pooled_bootstrap: dict[str, Any] = {}
    pooled_reliability: dict[str, Any] | None = None
    # T3.1: paired OOS model comparisons on the pooled rows (same
    # issuer-clustered bootstrap scheme as pooled_bootstrap). Empty when
    # there are no pooled OOS rows, like pooled_bootstrap.
    paired_oos_comparisons: dict[str, Any] = {}
    stratified_oos_comparisons: dict[str, Any] = {}
    pooled_prior_shift_diagnostics: dict[str, Any] = {}
    if pooled_y:
        all_y = np.concatenate(pooled_y)
        all_iss = np.concatenate(pooled_iss)
        all_years = np.concatenate(pooled_years)
        pooled_xgb = np.concatenate(pooled_scores["XGBoost"])
        pooled_reliability = evaluate_risk_tier_reliability(
            all_y,
            pooled_xgb,
            last_cutoffs,
            assigned_tiers=pooled_tiers,
        )
        for m in model_names:
            pooled_bootstrap[m] = cluster_bootstrap_metrics(
                all_y,
                np.concatenate(pooled_scores[m]),
                all_iss,
                reference_prevalence=pooled_ref_vec,
                f2_threshold=np.concatenate(pooled_f2_thresholds[m]),
                n_bootstrap=n_bootstrap,
                seed=seed,
            )
        # T3.1: Δ = metric(A) − metric(B) on the same drawn_clusters per
        # draw, so a positive pr_auc/roc_auc delta (or negative brier
        # delta) means the first-named model is better.
        pooled_scores_concat = {
            m: np.concatenate(pooled_scores[m]) for m in model_names
        }
        pooled_raw_platt_concat = {
            m: np.concatenate(pooled_raw_platt_scores[m]) for m in model_names
        }
        pooled_prior_shift_diagnostics = _build_pooled_prior_shift_diagnostics(
            all_y,
            pooled_ref_vec,
            pooled_raw_platt_concat,
            {m: np.concatenate(pooled_recent8q_scores[m]) for m in model_names},
            {m: np.concatenate(pooled_sld_scores[m]) for m in model_names},
            model_names=model_names,
        )
        stratified_fn = _stratified_eval.stratified_paired_cluster_bootstrap_delta
        for label, model_a, model_b in (
            ("XGBoost_vs_Logit", "XGBoost", "Baseline_2_Logit"),
            ("XGBoost_vs_AltmanZ", "XGBoost", "Baseline_1_AltmanZ"),
            ("Logit_vs_AltmanZ", "Baseline_2_Logit", "Baseline_1_AltmanZ"),
        ):
            sa, sb = pooled_scores_concat[model_a], pooled_scores_concat[model_b]
            paired_oos_comparisons[label] = paired_cluster_bootstrap_delta(
                all_y, sa, sb, all_iss, n_bootstrap=n_bootstrap, seed=seed
            )
            stratified_oos_comparisons[label] = stratified_fn(
                all_y, sa, sb, all_iss, all_years, n_bootstrap=n_bootstrap, seed=seed
            )

    unseen_ref_vec = np.concatenate(unseen_ref_prevs) if unseen_ref_prevs else None
    unseen_bootstrap: dict[str, Any] = {}
    if unseen_y:
        all_uy = np.concatenate(unseen_y)
        all_uiss = np.concatenate(unseen_iss)
        for m in model_names:
            unseen_bootstrap[m] = cluster_bootstrap_metrics(
                all_uy,
                np.concatenate(unseen_scores[m]),
                all_uiss,
                reference_prevalence=unseen_ref_vec,
                f2_threshold=np.concatenate(unseen_f2_thresholds[m]),
                n_bootstrap=n_bootstrap,
                seed=seed,
            )

    # T2.5: JSON-safe pooled OOS payload for paired ablation comparisons.
    # Only populated when return_pooled_scores=True; otherwise None, so
    # existing callers and stored summaries are unaffected.
    pooled_keys_out: list[list[str]] | None = None
    pooled_y_out: list[int] | None = None
    pooled_scores_out: dict[str, list[float]] | None = None
    if return_pooled_scores and pooled_y:
        pooled_keys_out = pooled_keys
        pooled_y_out = [int(v) for v in np.concatenate(pooled_y)]
        pooled_scores_out = {
            m: [float(v) for v in np.concatenate(pooled_scores[m])] for m in model_names
        }

    ordered_skipped_years = sorted(set(skipped_years))
    ordered_skipped_year_reasons = {
        str(y): skipped_year_reasons[str(y)] for y in ordered_skipped_years
    }

    return {
        "test_years": requested_years,
        "evaluated_years": evaluated_years,
        "skipped_years": ordered_skipped_years,
        "skipped_year_reasons": ordered_skipped_year_reasons,
        "require_exact_filing": require_exact_filing,
        "prior_shift_calibration": resolved_prior_shift,
        "per_year": per_year,
        "yearly_summary_all_oos": _summarize_yearly("test"),
        "yearly_summary_true_unseen": _summarize_yearly("true_unseen_issuers"),
        "pooled_oos_cluster_bootstrap": pooled_bootstrap,
        "paired_oos_comparisons": paired_oos_comparisons,
        "stratified_oos_comparisons": stratified_oos_comparisons,
        "pooled_prior_shift_calibration_diagnostics": pooled_prior_shift_diagnostics,
        "pooled_true_unseen_cluster_bootstrap": unseen_bootstrap,
        "pooled_oos_risk_tier_reliability": pooled_reliability,
        "tier_occupancy_audit": _rating_scale.evaluate_tier_occupancy_and_monotonicity(
            per_year, pooled_reliability
        ),
        "pooled_reference_train_prevalence": pooled_ref_prev,
        "pooled_oos_row_keys": pooled_keys_out,
        "pooled_oos_y": pooled_y_out,
        "pooled_oos_scores": pooled_scores_out,
    }


def export_calibrator_spec(result: TrainingResult) -> dict[str, Any]:
    """Export JSON-serializable Platt calibration & operating threshold parameters."""
    spec: dict[str, Any] = {
        "platt_slope": float(result.platt_slope),
        "platt_intercept": float(result.platt_intercept),
        "altman_platt_slope": float(result.altman_platt_slope),
        "altman_platt_intercept": float(result.altman_platt_intercept),
        "logit_platt_slope": float(result.logit_platt_slope),
        "logit_platt_intercept": float(result.logit_platt_intercept),
        "oof_strategy": result.oof_strategy,
        "oof_sample_count": int(result.oof_sample_count),
        "oof_positive_count": int(result.oof_positive_count),
        "train_prevalence": float(result.train_prevalence),
        "f2_thresholds": {k: float(v) for k, v in result.f2_thresholds.items()},
    }
    prior_mode = getattr(result, "prior_shift_calibration", "none")
    prior_applied = bool(getattr(result, "prior_shift_applied", False))
    prior_target = getattr(result, "prior_shift_target_prior", None)
    prior_source = getattr(result.calibrated, "prior_shift_source_prior", None)
    if prior_mode != "none" or prior_applied:
        spec["prior_shift_calibration"] = str(prior_mode)
        spec["prior_shift_applied"] = prior_applied
        spec["prior_shift_source_prior"] = (
            float(prior_source) if prior_source is not None else None
        )
        spec["prior_shift_target_prior"] = (
            float(prior_target) if prior_target is not None else None
        )
    return spec


def export_risk_tier_cutoffs_spec(result: TrainingResult) -> dict[str, Any]:
    """Export JSON-serializable Through-the-Cycle R1..R5 PD cutoffs."""
    c1, c2, c3, c4 = result.risk_tier_cutoffs
    raw_train_prev = getattr(result, "train_prevalence", None)
    anchor_prior = _rating_scale.resolve_master_scale_anchor_prior(
        prior_shift_applied=bool(getattr(result, "prior_shift_applied", False)),
        prior_shift_target_prior=getattr(result, "prior_shift_target_prior", None),
        calibration_prevalence=getattr(result, "calibration_prevalence", None),
        train_prevalence=float(raw_train_prev) if raw_train_prev is not None else 0.02,
    )
    return {
        "method": _rating_scale.MASTER_SCALE_METHOD,
        "lr_multipliers": list(_rating_scale.DEFAULT_BAYES_LR_MULTIPLIERS),
        "anchor_prior": float(anchor_prior),
        "tier_labels": list(RISK_TIER_LABELS),
        "R2_min_pd": float(c1),
        "R3_min_pd": float(c2),
        "R4_min_pd": float(c3),
        "R5_min_pd": float(c4),
    }


PSI_MODERATE_DRIFT_THRESHOLD: float = 0.10
_DECILE_SPEC: tuple[tuple[str, float], ...] = tuple(
    (f"p{pct:02d}", pct / 100.0) for pct in range(0, 101, 10)
)


def _validate_drift_features(features: Sequence[str]) -> tuple[str, ...]:
    """Validate a nonempty, unique sequence of feature column names."""
    if not isinstance(features, Sequence) or isinstance(features, (str, bytes)):
        raise ContractViolationError(
            "features must be a sequence of column names, not a string or non-sequence."
        )
    feature_tuple = tuple(features)
    if not feature_tuple:
        raise ContractViolationError("features must be nonempty.")
    if any(not isinstance(name, str) or not name for name in feature_tuple):
        raise ContractViolationError(
            "features must contain only nonempty string column names."
        )
    if len(set(feature_tuple)) != len(feature_tuple):
        raise ContractViolationError("features must not contain duplicate names.")
    return feature_tuple


def _extract_feature_float64(frame: pl.DataFrame, feature: str) -> NDArray[np.float64]:
    """Extract a numeric or boolean feature column as a 1D Float64 numpy array."""
    series = frame.get_column(feature)
    dtype = series.dtype
    if not (dtype.is_numeric() or dtype in (pl.Boolean, pl.Null)):
        raise ContractViolationError(
            f"Feature column {feature!r} must be numeric or boolean, got {dtype}."
        )
    return np.asarray(series.cast(pl.Float64).to_numpy(), dtype=np.float64)


def _safe_linear_quantiles(
    sorted_vals: NDArray[np.float64],
    probs: Sequence[float],
) -> NDArray[np.float64]:
    """Compute overflow-safe linear-interpolated quantiles on a sorted finite 1D array.

    Evaluates ``lo_v * (1 - frac) + hi_v * frac`` clamped to ``[lo_v, hi_v]`` so extreme finite
    values (e.g., ``[-1e308, 1e308]``) never overflow ``float64`` into ``inf``/``nan``, and
    normalizes signed zero ``-0.0`` to ``+0.0``.
    """
    n = int(sorted_vals.size)
    out = np.empty(len(probs), dtype=np.float64)
    last_idx = n - 1
    for i, prob in enumerate(probs):
        pos = float(prob) * last_idx
        lo = int(math.floor(pos))
        hi = min(last_idx, lo + 1)
        frac = pos - lo
        lo_v = float(sorted_vals[lo])
        hi_v = float(sorted_vals[hi])
        if lo == hi or frac == 0.0 or lo_v == hi_v:
            val = lo_v
        else:
            val = lo_v * (1.0 - frac) + hi_v * frac
            if val < lo_v:
                val = lo_v
            elif val > hi_v:
                val = hi_v
        out[i] = 0.0 if val == 0.0 else val
    return out


def _psi_from_bin_counts(
    ref_counts: NDArray[np.intp],
    tgt_counts: NDArray[np.intp],
    ref_total: int,
    tgt_total: int,
) -> float:
    """Compute clipped/renormalized Population Stability Index from aligned bin counts."""
    eps = 1e-4
    ref_pct = np.clip(ref_counts / max(1, ref_total), eps, None)
    tgt_pct = np.clip(tgt_counts / max(1, tgt_total), eps, None)
    ref_pct = ref_pct / ref_pct.sum()
    tgt_pct = tgt_pct / tgt_pct.sum()
    psi = float(np.sum((tgt_pct - ref_pct) * np.log(tgt_pct / ref_pct)))
    return 0.0 if psi == 0.0 else psi


def _population_stability_index(
    ref_vals: NDArray[np.float64],
    tgt_vals: NDArray[np.float64],
    *,
    n_bins: int = 10,
) -> float | None:
    """Compute Population Stability Index (PSI) with bins learned strictly on reference.

    Handles continuous, discrete/boolean (``2 <= unique_ref <= n_bins``), heavy point-mass
    (``edges.size == 2``), and constant-reference distributions without silent ``0.0`` collapse.
    """
    ref_fin = ref_vals[np.isfinite(ref_vals)]
    tgt_fin = tgt_vals[np.isfinite(tgt_vals)]
    if ref_fin.size < 10 or tgt_fin.size < 10:
        return None

    ref_sorted = np.sort(ref_fin)
    unique_ref = np.unique(ref_sorted)
    ref_total = int(ref_fin.size)
    tgt_total = int(tgt_fin.size)

    # Case 1: constant reference — 0.0 only if target stays identical; else 2-bin support shift.
    if unique_ref.size == 1:
        const_val = float(unique_ref[0])
        tgt_in = int(np.count_nonzero(tgt_fin == const_val))
        tgt_out = tgt_total - tgt_in
        if tgt_out == 0:
            return 0.0
        ref_counts = np.array([ref_total, 0], dtype=np.intp)
        tgt_counts = np.array([tgt_in, tgt_out], dtype=np.intp)
        return _psi_from_bin_counts(ref_counts, tgt_counts, ref_total, tgt_total)

    # Case 2: discrete / boolean support (2 <= unique values <= n_bins) — overflow-safe midpoints.
    if unique_ref.size <= n_bins:
        mid = 0.5 * unique_ref[:-1] + 0.5 * unique_ref[1:]
        mid = np.where(mid <= unique_ref[:-1], unique_ref[1:], mid)
        inner_edges = np.unique(mid)
    else:
        # Case 3: continuous / high-cardinality reference — overflow-safe quantile edges.
        quantiles = np.linspace(0.0, 1.0, n_bins + 1)
        edges = np.unique(_safe_linear_quantiles(ref_sorted, quantiles.tolist()))
        if edges.size >= 3:
            inner_edges = edges[1:-1]
        else:
            # Heavy point mass (e.g., >90% zeros) collapsed interior quantiles onto endpoints:
            # split cleanly between point mass and tail.
            lo_mass = int(np.count_nonzero(ref_fin == edges[0]))
            hi_mass = int(np.count_nonzero(ref_fin == edges[1]))
            split_edge = (
                float(np.nextafter(edges[0], np.inf))
                if lo_mass >= hi_mass
                else float(edges[1])
            )
            inner_edges = np.array([split_edge], dtype=np.float64)

    bins = np.concatenate([[-np.inf], inner_edges, [np.inf]])
    ref_counts, _ = np.histogram(ref_fin, bins=bins)
    tgt_counts, _ = np.histogram(tgt_fin, bins=bins)
    return _psi_from_bin_counts(ref_counts, tgt_counts, ref_total, tgt_total)


def compute_feature_deciles(
    frame: pl.DataFrame,
    *,
    features: Sequence[str] = SECTOR_ADJUSTED_FEATURES,
) -> dict[str, Any]:
    """Compute finite counts, missingness rates, and p00..p100 deciles for each feature."""
    feature_list = _validate_drift_features(features)
    missing = [name for name in feature_list if name not in frame.columns]
    if missing:
        raise ContractViolationError(
            f"Frame is missing requested feature column(s): {missing}"
        )

    total_rows = int(frame.height)
    quantile_points = [q for _, q in _DECILE_SPEC]
    per_feature: dict[str, dict[str, Any]] = {}
    for feat in feature_list:
        raw = _extract_feature_float64(frame, feat)
        fin = raw[np.isfinite(raw)]
        finite_count = int(fin.size)
        missing_rate = (
            float((total_rows - finite_count) / total_rows) if total_rows > 0 else None
        )
        if finite_count > 0:
            q_vals = _safe_linear_quantiles(np.sort(fin), quantile_points)
            deciles: dict[str, float | None] = {
                label: float(val)
                for (label, _), val in zip(_DECILE_SPEC, q_vals, strict=True)
            }
        else:
            deciles = {label: None for label, _ in _DECILE_SPEC}
        per_feature[feat] = {
            "count_total": total_rows,
            "count_finite": finite_count,
            "missing_rate": missing_rate,
            "deciles": deciles,
        }

    return {
        "rows": total_rows,
        "feature_count": len(feature_list),
        "features": per_feature,
    }


def compute_train_test_feature_drift_summary(
    train_df: pl.DataFrame,
    test_df: pl.DataFrame,
    *,
    features: Sequence[str] = SECTOR_ADJUSTED_FEATURES,
    n_bins: int = 10,
    alert_threshold: float = PSI_MODERATE_DRIFT_THRESHOLD,
) -> dict[str, Any]:
    """Measure per-feature train-vs-test PSI and missingness drift across all configured features."""
    feature_list = _validate_drift_features(features)
    if (
        isinstance(n_bins, (bool, np.bool_))
        or not isinstance(n_bins, numbers.Integral)
        or int(n_bins) < 2
    ):
        raise ContractViolationError("n_bins must be an integer >= 2.")
    if (
        isinstance(alert_threshold, (bool, np.bool_))
        or not isinstance(alert_threshold, numbers.Real)
        or not math.isfinite(float(alert_threshold))
        or float(alert_threshold) < 0.0
    ):
        raise ContractViolationError(
            "alert_threshold must be a finite non-negative float."
        )

    missing_train = [name for name in feature_list if name not in train_df.columns]
    if missing_train:
        raise ContractViolationError(
            f"train_df is missing requested feature column(s): {missing_train}"
        )
    missing_test = [name for name in feature_list if name not in test_df.columns]
    if missing_test:
        raise ContractViolationError(
            f"test_df is missing requested feature column(s): {missing_test}"
        )

    bins_int = int(n_bins)
    threshold_raw = float(alert_threshold)
    threshold = 0.0 if threshold_raw == 0.0 else threshold_raw
    train_rows = int(train_df.height)
    test_rows = int(test_df.height)

    per_feature: dict[str, dict[str, float | int | None]] = {}
    finite_psis: list[float] = []
    above_0_10: list[str] = []
    above_threshold: list[str] = []

    for feat in feature_list:
        tr_raw = _extract_feature_float64(train_df, feat)
        te_raw = _extract_feature_float64(test_df, feat)
        psi_raw = _population_stability_index(tr_raw, te_raw, n_bins=bins_int)
        psi_val: float | None = (
            float(psi_raw) if psi_raw is not None and math.isfinite(psi_raw) else None
        )
        if psi_val is not None:
            finite_psis.append(psi_val)
            if psi_val > PSI_MODERATE_DRIFT_THRESHOLD:
                above_0_10.append(feat)
            if psi_val > threshold:
                above_threshold.append(feat)

        tr_finite_count = int(np.count_nonzero(np.isfinite(tr_raw)))
        te_finite_count = int(np.count_nonzero(np.isfinite(te_raw)))
        tr_missing_rate = (
            float((train_rows - tr_finite_count) / train_rows)
            if train_rows > 0
            else None
        )
        te_missing_rate = (
            float((test_rows - te_finite_count) / test_rows) if test_rows > 0 else None
        )
        missing_rate_delta = (
            float(te_missing_rate - tr_missing_rate)
            if tr_missing_rate is not None and te_missing_rate is not None
            else None
        )
        per_feature[feat] = {
            "psi": psi_val,
            "train_missing_rate": tr_missing_rate,
            "test_missing_rate": te_missing_rate,
            "missing_rate_delta": missing_rate_delta,
            "train_finite_count": tr_finite_count,
            "test_finite_count": te_finite_count,
        }

    return {
        "feature_count": len(feature_list),
        "train_rows": train_rows,
        "test_rows": test_rows,
        "n_bins": bins_int,
        "alert_threshold": threshold,
        "features": per_feature,
        "mean_psi": float(np.mean(finite_psis)) if finite_psis else None,
        "max_psi": float(np.max(finite_psis)) if finite_psis else None,
        "features_above_0_10": sorted(above_0_10),
        "features_above_threshold": sorted(above_threshold),
    }


def compute_taxonomy_drift_psi(
    reference_frame: pl.DataFrame,
    target_frame: pl.DataFrame,
    *,
    features: Sequence[str] = SECTOR_ADJUSTED_FEATURES,
    result: TrainingResult | None = None,
) -> dict[str, Any]:
    """Measure feature PSI, average *_missing rate, and score drift across TT200 -> TT99 (M-05)."""
    feature_drift: dict[str, dict[str, Any]] = {}
    ref_missing_rates: list[float] = []
    tgt_missing_rates: list[float] = []
    psi_values: list[float] = []

    ref_imp = (
        result.preprocessor.impute(reference_frame)
        if result is not None and not reference_frame.is_empty()
        else None
    )
    tgt_imp = (
        result.preprocessor.impute(target_frame)
        if result is not None and not target_frame.is_empty()
        else None
    )

    for feat in features:
        if feat not in reference_frame.columns or feat not in target_frame.columns:
            continue
        r_raw = np.asarray(
            reference_frame.get_column(feat).cast(pl.Float64).to_numpy(),
            dtype=np.float64,
        )
        t_raw = np.asarray(
            target_frame.get_column(feat).cast(pl.Float64).to_numpy(),
            dtype=np.float64,
        )
        psi = _population_stability_index(r_raw, t_raw)
        if psi is not None:
            psi_values.append(psi)
        ind_col = f"{feat}_missing"
        if ref_imp is not None and tgt_imp is not None and ind_col in ref_imp.columns:
            r_miss = float(ref_imp.get_column(ind_col).mean() or 0.0)  # type: ignore[arg-type]
            t_miss = float(tgt_imp.get_column(ind_col).mean() or 0.0)  # type: ignore[arg-type]
        else:
            r_miss = float(np.mean(~np.isfinite(r_raw))) if r_raw.size > 0 else 0.0
            t_miss = float(np.mean(~np.isfinite(t_raw))) if t_raw.size > 0 else 0.0
        ref_missing_rates.append(r_miss)
        tgt_missing_rates.append(t_miss)
        feature_drift[feat] = {
            "psi": psi,
            "ref_missing_rate": r_miss,
            "tgt_missing_rate": t_miss,
            "missing_rate_delta": t_miss - r_miss,
            "domain": _mrm.classify_mrm_feature_domain(feat),
        }

    score_drift: dict[str, Any] = {}
    if (
        result is not None
        and not reference_frame.is_empty()
        and not target_frame.is_empty()
    ):
        ref_scored = _score_distress_model_raw(result, reference_frame)
        tgt_scored = _score_distress_model_raw(result, target_frame)
        ref_p = ref_scored.get_column("calibrated_distress_prob").to_numpy()
        tgt_p = tgt_scored.get_column("calibrated_distress_prob").to_numpy()
        if np.isfinite(ref_p).any() and np.isfinite(tgt_p).any():
            ref_r4_r5 = float(
                ref_scored.select(
                    pl.col("risk_tier").is_in(["R4", "R5"]).fill_null(False).mean()
                ).item()
                or 0.0
            )
            tgt_r4_r5 = float(
                tgt_scored.select(
                    pl.col("risk_tier").is_in(["R4", "R5"]).fill_null(False).mean()
                ).item()
                or 0.0
            )
            p90_cut = float(np.nanquantile(ref_p, 0.90))
            p95_cut = float(np.nanquantile(ref_p, 0.95))
            score_drift = {
                "score_psi": _population_stability_index(ref_p, tgt_p),
                "ref_mean_pd": float(np.nanmean(ref_p)),
                "tgt_mean_pd": float(np.nanmean(tgt_p)),
                "ref_r4_r5_share": ref_r4_r5,
                "tgt_r4_r5_share": tgt_r4_r5,
                "r4_r5_share_delta": tgt_r4_r5 - ref_r4_r5,
                "ref_p90_cutoff": p90_cut,
                "ref_share_above_p90": float(np.mean(ref_p >= p90_cut)),
                "tgt_share_above_p90": float(np.mean(tgt_p >= p90_cut)),
                "ref_p95_cutoff": p95_cut,
                "ref_share_above_p95": float(np.mean(ref_p >= p95_cut)),
                "tgt_share_above_p95": float(np.mean(tgt_p >= p95_cut)),
            }

    report: dict[str, Any] = {
        "reference_rows": int(reference_frame.height),
        "target_rows": int(target_frame.height),
        "mean_feature_psi": float(np.mean(psi_values)) if psi_values else None,
        "max_feature_psi": float(np.max(psi_values)) if psi_values else None,
        "features_psi_gt_0_25": sorted(
            f for f, v in feature_drift.items() if (v["psi"] or 0.0) > 0.25
        ),
        "mean_ref_missing_rate": float(np.mean(ref_missing_rates))
        if ref_missing_rates
        else None,
        "mean_tgt_missing_rate": float(np.mean(tgt_missing_rates))
        if tgt_missing_rates
        else None,
        "feature_drift": feature_drift,
        "score_drift": score_drift,
        **_mrm.compute_model_weighted_psi(
            feature_drift, result=result, reference_frame=reference_frame
        ),
    }
    report["tt99_mrm_gate"] = evaluate_tt99_gate_from_psi_report(report)
    return report


def _score_distress_model_raw(
    result: TrainingResult,
    frame: pl.DataFrame,
    *,
    model_role: str | Sequence[str] = "SCREENING_INDICATOR",
) -> pl.DataFrame:
    """Return calibrated PD, TTC R1..R5 tier, PIT market percentile, base rate & lift."""
    present_keys = [name for name in ML_SCORES_KEY if name in frame.columns]
    if frame.is_empty():
        empty_scores = pl.DataFrame(
            schema={
                "distress_risk_score": pl.Float64,
                "calibrated_distress_prob": pl.Float64,
                "risk_tier": pl.String,
                "risk_market_percentile": pl.Float64,
                "market_base_rate": pl.Float64,
                "relative_risk_lift": pl.Float64,
                "model_version": pl.String,
                "model_role": pl.String,
                "pd_display_suppressed": pl.Boolean,
            }
        )
        return (
            frame.select(present_keys).hstack(empty_scores)
            if present_keys
            else empty_scores
        )
    if isinstance(model_role, str):
        role_values = [model_role] * frame.height
    else:
        role_values = [str(r) for r in model_role]
        if len(role_values) != frame.height:
            raise ContractViolationError(
                "model_role sequence length must match frame height."
            )
    matrix = result.preprocessor.transform(frame).select(result.features).to_numpy()
    raw_margin = np.asarray(
        result.classifier.predict(matrix, output_margin=True), dtype=np.float64
    )
    if isinstance(result.calibrated, MarginPlattCalibrator):
        probability = np.asarray(
            result.calibrated.predict_margin_proba(raw_margin)[:, 1], dtype=np.float64
        )
    else:
        probability = np.asarray(
            result.calibrated.predict_proba(matrix)[:, 1], dtype=np.float64
        )
    cutoffs = getattr(result, "risk_tier_cutoffs", DEFAULT_RISK_TIER_CUTOFFS)
    tiers = assign_risk_tiers(probability, cutoffs)
    prior_target_val = (
        _finite_float_or_none(getattr(result, "prior_shift_target_prior", None))
        if bool(getattr(result, "prior_shift_applied", False))
        else None
    )
    if prior_target_val is not None and 0.0 < prior_target_val < 1.0:
        base_rate_val: float | None = prior_target_val
    else:
        raw_prev = float(getattr(result, "train_prevalence", 0.0))
        base_rate_val = raw_prev if np.isfinite(raw_prev) and raw_prev > 0.0 else None
    if base_rate_val is not None:
        base_rate_col = np.full(frame.height, base_rate_val, dtype=np.float64)
        lift_col = np.where(
            np.isfinite(probability), probability / base_rate_val, np.nan
        )
    else:
        base_rate_col = np.full(frame.height, np.nan, dtype=np.float64)
        lift_col = np.full(frame.height, np.nan, dtype=np.float64)

    output = pl.DataFrame(
        {
            "distress_risk_score": raw_margin,
            "calibrated_distress_prob": probability,
            "risk_tier": pl.Series("risk_tier", tiers, dtype=pl.String),
            "risk_market_percentile": pl.Series(
                "risk_market_percentile", [None] * frame.height, dtype=pl.Float64
            ),
            "market_base_rate": pl.Series(
                "market_base_rate",
                [float(v) if np.isfinite(v) else None for v in base_rate_col],
                dtype=pl.Float64,
            ),
            "relative_risk_lift": pl.Series(
                "relative_risk_lift",
                [float(v) if np.isfinite(v) else None for v in lift_col],
                dtype=pl.Float64,
            ),
            "model_version": [MODEL_VERSION] * frame.height,
            "model_role": pl.Series("model_role", role_values, dtype=pl.String),
        }
    )
    combined = frame.select(present_keys).hstack(output) if present_keys else output
    return compute_cross_sectional_risk_percentile(combined)


def score_distress_model(
    result: TrainingResult,
    frame: pl.DataFrame,
    *,
    model_role: str | Sequence[str] = "SCREENING_INDICATOR",
) -> pl.DataFrame:
    """Public inference always enforces TT99 MRM; raw probabilities are monitoring-only."""
    scored = _score_distress_model_raw(result, frame, model_role=model_role)
    taxonomies = (
        frame["taxonomy_version"]
        if "taxonomy_version" in frame.columns
        else pl.Series([None] * frame.height, dtype=pl.String)
    )
    return enforce_tt99_public_gate(
        scored, taxonomies, getattr(result, "tt99_mrm_gate", None)
    )


def format_walk_forward_summary_table(
    wf_report: Mapping[str, Any],
) -> list[dict[str, Any]]:
    """Return flat model-comparison rows for reporting and Model Card exports."""
    rows: list[dict[str, Any]] = []
    for scope_name, summary_key, boot_key in (
        ("ALL_OOS", "yearly_summary_all_oos", "pooled_oos_cluster_bootstrap"),
        (
            "TRUE_UNSEEN_ISSUERS",
            "yearly_summary_true_unseen",
            "pooled_true_unseen_cluster_bootstrap",
        ),
    ):
        yearly = wf_report.get(summary_key) or {}
        boot = wf_report.get(boot_key) or {}
        for model_name in ("Baseline_1_AltmanZ", "Baseline_2_Logit", "XGBoost"):
            m_yr = yearly.get(model_name) or {}
            m_bt = boot.get(model_name) or {}
            yr_roc = m_yr.get("roc_auc") or {}
            yr_pr = m_yr.get("pr_auc") or {}
            m_pt = m_bt.get("point") or {}
            m_ci = m_bt.get("ci95") or {}
            rows.append(
                {
                    "scope": scope_name,
                    "model": model_name,
                    "yearly_roc_auc_mean": yr_roc.get("mean"),
                    "yearly_roc_auc_std": yr_roc.get("std"),
                    "yearly_pr_auc_mean": yr_pr.get("mean"),
                    "yearly_pr_auc_std": yr_pr.get("std"),
                    "pooled_roc_auc": m_pt.get("roc_auc"),
                    "pooled_roc_auc_ci95": m_ci.get("roc_auc"),
                    "pooled_pr_auc": m_pt.get("pr_auc"),
                    "pooled_pr_auc_ci95": m_ci.get("pr_auc"),
                    "pooled_brier": m_pt.get("brier_score"),
                    "pooled_bss": m_pt.get("brier_skill_score"),
                    "pooled_f2_score": m_pt.get("f2_score"),
                    "pooled_f2_score_ci95": m_ci.get("f2_score"),
                    "pooled_recall_top5": m_pt.get("recall_at_top_5_percent"),
                    "pooled_recall_top10": m_pt.get("recall_at_top_10_percent"),
                }
            )
    return rows
