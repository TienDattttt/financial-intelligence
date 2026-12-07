"""Stratified within-year paired cluster bootstrap and pure-NumPy PRG-AUC.

Verified Sources:
    Flach, P., & Kull, M. (2015). "Precision-Recall-Gain Curves: PR Analysis Done
        Right." Advances in Neural Information Processing Systems 28 (NeurIPS 2015).
    Forman, G., & Scholz, M. (2010). "Apples-to-Apples in Cross-Validation Studies:
        Pitfalls in Classifier Performance Measurement." ACM SIGKDD Explorations 12(1).
"""

from __future__ import annotations

import importlib
import math
import numbers
from collections.abc import Callable
from typing import Any, cast

import numpy as np
from numpy.typing import NDArray

from finintel.exceptions import ContractViolationError

METRIC_KEYS: tuple[str, ...] = ("pr_auc", "prg_auc", "roc_auc", "brier_score")
_MIN_VALID_DRAWS: int = 10
_F64 = NDArray[np.float64]
_I8 = NDArray[np.int8]
_MetricFn = Callable[[_I8, _F64], float]
_MetricFns = tuple[_MetricFn, _MetricFn, _MetricFn]
_Slice = tuple[_I8, _F64, _F64]
_Data = tuple[_I8, _F64, _F64, NDArray[Any], NDArray[np.int64]]


def _load_sklearn_metrics() -> _MetricFns:
    mod: Any = importlib.import_module("sklearn.metrics")
    return (
        cast(_MetricFn, mod.average_precision_score),
        cast(_MetricFn, mod.roc_auc_score),
        cast(_MetricFn, mod.brier_score_loss),
    )


def _validate_labels(y_raw: NDArray[Any]) -> _I8:
    k = y_raw.dtype.kind
    ok = k in ("i", "u") and bool(np.all((y_raw == 0) | (y_raw == 1)))
    if not ok and k == "f":
        ok = bool(np.all(np.isfinite(y_raw) & ((y_raw == 0.0) | (y_raw == 1.0))))
    if not ok:
        raise ContractViolationError("y_true must contain binary {0, 1} labels.")
    return y_raw.astype(np.int8, copy=False)


def _to_f64_1d(raw: Any, name: str) -> _F64:
    arr = np.asarray(raw)
    if arr.ndim != 1 or arr.dtype.kind not in ("i", "u", "f"):
        raise ContractViolationError(f"{name} must be a 1-D numeric array.")
    return np.asarray(arr, dtype=np.float64)


def _prg_auc_clean(y: _I8, s: _F64) -> float | None:
    p_cnt, n_cnt = int(np.count_nonzero(y == 1)), int(np.count_nonzero(y == 0))
    if p_cnt == 0 or n_cnt == 0:
        return None
    tp_zero = (p_cnt * p_cnt) / (p_cnt + n_cnt)
    order = np.argsort(-s, kind="mergesort")
    s_s, y_s = s[order], y[order]
    # Group tied scores so linear (TP, FP) steps match linear (recG, precG) Theorem 1.
    ends = np.flatnonzero(np.r_[s_s[1:] != s_s[:-1], True])
    zero = np.array([0.0], dtype=np.float64)
    tp_pts = np.concatenate((zero, np.cumsum(y_s, dtype=np.float64)[ends]))
    fp_pts = np.concatenate((zero, np.cumsum(1 - y_s, dtype=np.float64)[ends]))
    k = max(1, min(int(np.searchsorted(tp_pts, tp_zero, side="left")), tp_pts.size - 1))
    if tp_pts[k] > tp_zero:
        t = (tp_zero - tp_pts[k - 1]) / (tp_pts[k] - tp_pts[k - 1])
        fp_cross = fp_pts[k - 1] + t * (fp_pts[k] - fp_pts[k - 1])
        tp, fp = np.r_[tp_zero, tp_pts[k:]], np.r_[fp_cross, fp_pts[k:]]
    else:
        tp, fp = tp_pts[k:], fp_pts[k:]
    ratio = p_cnt / n_cnt
    rec_g = np.clip(1.0 - ratio * ((p_cnt - tp) / tp), 0.0, 1.0)
    rec_g[0], rec_g[-1] = 0.0, 1.0
    prec_g = 1.0 - ratio * (fp / tp)
    return float(np.sum(0.5 * (prec_g[:-1] + prec_g[1:]) * np.diff(rec_g)))


def compute_prg_auc(y_true: _I8, scores: NDArray[np.floating[Any]]) -> float | None:
    """Compute exact Flach & Kull (2015) Precision-Recall-Gain AUC in pure NumPy."""
    y_raw, s_arr = np.asarray(y_true), _to_f64_1d(scores, "scores")
    if y_raw.ndim != 1 or y_raw.shape != s_arr.shape:
        raise ContractViolationError(
            f"y_true shape {y_raw.shape} and scores shape {s_arr.shape} must match."
        )
    y_bin, fin = _validate_labels(y_raw), np.isfinite(s_arr)
    return _prg_auc_clean(y_bin[fin], s_arr[fin])


def _pair_deltas(y: _I8, a: _F64, b: _F64, fns: _MetricFns) -> dict[str, float | None]:
    ap, roc, brier = fns
    va = (float(ap(y, a)), _prg_auc_clean(y, a), float(roc(y, a)), float(brier(y, a)))
    vb = (float(ap(y, b)), _prg_auc_clean(y, b), float(roc(y, b)), float(brier(y, b)))
    out: dict[str, float | None] = {}
    for k, x, z in zip(METRIC_KEYS, va, vb, strict=True):
        ok = x is not None and z is not None and math.isfinite(x) and math.isfinite(z)
        out[k] = float(x - z) if ok and x is not None and z is not None else None
    return out


def _agg_pairs(pairs: list[tuple[float, int]]) -> tuple[float, float]:
    w_sum = sum(w for _, w in pairs)
    return float(np.mean([d for d, _ in pairs])), float(
        sum(w * d for d, w in pairs) / w_sum
    )


def _summarize(
    samples: dict[str, list[float]], point: dict[str, float | None]
) -> dict[str, Any]:
    ci95: dict[str, list[float] | None] = {}
    p_vals: dict[str, float | None] = {}
    for k in METRIC_KEYS:
        vals = samples[k]
        if len(vals) < _MIN_VALID_DRAWS:
            ci95[k], p_vals[k] = None, None
            continue
        lo, hi = np.percentile(vals, [2.5, 97.5])
        arr = np.asarray(vals, dtype=np.float64)
        ci95[k] = [float(lo), float(hi)]
        p_vals[k] = float(min(1.0, 2.0 * min(np.mean(arr <= 0.0), np.mean(arr >= 0.0))))
    return {"delta_point": point, "delta_ci95": ci95, "p_value_two_sided": p_vals}


def _bootstrap_draws(
    years_list: list[int], data: _Data, n_boot: int, seed: int, fns: _MetricFns
) -> tuple[dict[str, list[float]], dict[str, list[float]], int, int]:
    y_e, a_e, b_e, c_e, yr_e = data
    macro_s: dict[str, list[float]] = {k: [] for k in METRIC_KEYS}
    posw_s: dict[str, list[float]] = {k: [] for k in METRIC_KEYS}
    unique_c, c_inv = np.unique(c_e, return_inverse=True)
    n_clusters = int(unique_c.size)
    if n_boot <= 0 or n_clusters == 0:
        return macro_s, posw_s, 0, n_clusters
    year_slices: list[dict[int, _Slice]] = []
    for yr in years_list:
        idx = np.flatnonzero(yr_e == yr)
        oi = idx[np.argsort(c_inv[idx], kind="mergesort")]
        cs, ys, as_, bs = c_inv[oi], y_e[oi], a_e[oi], b_e[oi]
        bnds = np.flatnonzero(np.r_[True, cs[1:] != cs[:-1], True]).tolist()
        sl = {
            int(cs[s]): (ys[s:e], as_[s:e], bs[s:e])
            for s, e in zip(bnds[:-1], bnds[1:], strict=True)
        }
        year_slices.append(sl)
    rng, valid_draws = np.random.default_rng(seed), 0
    for _ in range(n_boot):
        drawn = [int(c) for c in rng.integers(0, n_clusters, size=n_clusters)]
        yr_pairs: dict[str, list[tuple[float, int]]] = {k: [] for k in METRIC_KEYS}
        for slices in year_slices:
            parts = [slices[cid] for cid in drawn if cid in slices]
            if not parts:
                continue
            y_b = np.concatenate([p[0] for p in parts])
            n_pos_b = int(np.count_nonzero(y_b == 1))
            if not (1 <= n_pos_b < y_b.size):
                continue
            a_b = np.concatenate([p[1] for p in parts])
            b_b = np.concatenate([p[2] for p in parts])
            deltas = _pair_deltas(y_b, a_b, b_b, fns)
            for k in METRIC_KEYS:
                if (d := deltas[k]) is not None:
                    yr_pairs[k].append((d, n_pos_b))
        if any(yr_pairs[k] for k in METRIC_KEYS):
            valid_draws += 1
            for k in METRIC_KEYS:
                if yr_pairs[k]:
                    m_val, pw_val = _agg_pairs(yr_pairs[k])
                    macro_s[k].append(m_val)
                    posw_s[k].append(pw_val)
    return macro_s, posw_s, valid_draws, n_clusters


def stratified_paired_cluster_bootstrap_delta(
    y_true: _I8,
    score_a: NDArray[np.floating[Any]],
    score_b: NDArray[np.floating[Any]],
    clusters: NDArray[Any],
    years: NDArray[np.int32],
    *,
    n_bootstrap: int = 1000,
    seed: int = 42,
) -> dict[str, Any]:
    """Stratified within-year paired issuer-cluster bootstrap delta ``metric(A) - metric(B)``."""
    for name, val in (("n_bootstrap", n_bootstrap), ("seed", seed)):
        if isinstance(val, (bool, np.bool_)) or not isinstance(val, numbers.Integral):
            raise ContractViolationError(f"{name} must be an integer, got {val!r}.")
    y_raw, c_arr, yr_raw = np.asarray(y_true), np.asarray(clusters), np.asarray(years)
    a_arr, b_arr = _to_f64_1d(score_a, "score_a"), _to_f64_1d(score_b, "score_b")
    if any(
        x.ndim != 1 or x.shape != a_arr.shape for x in (y_raw, c_arr, yr_raw, b_arr)
    ):
        raise ContractViolationError("Inputs must be 1-D arrays of equal length.")
    if yr_raw.dtype.kind not in ("i", "u"):
        raise ContractViolationError("years must be a 1-D integer array.")

    y_bin, yr_int = _validate_labels(y_raw), yr_raw.astype(np.int64, copy=False)
    fin = np.isfinite(a_arr) & np.isfinite(b_arr)
    y_f, a_f, b_f = y_bin[fin], a_arr[fin], b_arr[fin]
    c_f, yr_f, fns = c_arr[fin], yr_int[fin], _load_sklearn_metrics()

    eval_years: list[int] = []
    per_year: dict[str, dict[str, float | None]] = {}
    pt_pairs: dict[str, list[tuple[float, int]]] = {k: [] for k in METRIC_KEYS}
    for yr in sorted(int(v) for v in np.unique(yr_f)):
        m = yr_f == yr
        n_pos_y = int(np.count_nonzero(y_f[m] == 1))
        if 1 <= n_pos_y < int(np.count_nonzero(m)):
            eval_years.append(yr)
            deltas = _pair_deltas(y_f[m], a_f[m], b_f[m], fns)
            per_year[str(yr)] = deltas
            for k in METRIC_KEYS:
                if (d := deltas[k]) is not None:
                    pt_pairs[k].append((d, n_pos_y))

    win_count: dict[str, list[int]] = {}
    macro_pt: dict[str, float | None] = {}
    posw_pt: dict[str, float | None] = {}
    for k in METRIC_KEYS:
        ps, sign = pt_pairs[k], -1.0 if k == "brier_score" else 1.0
        win_count[k] = [sum(1 for d, _ in ps if d * sign > 0.0), len(ps)]
        macro_pt[k], posw_pt[k] = _agg_pairs(ps) if ps else (None, None)

    ev = np.isin(yr_f, eval_years) if eval_years else np.zeros(y_f.size, dtype=bool)
    ev_data: _Data = (y_f[ev], a_f[ev], b_f[ev], c_f[ev], yr_f[ev])
    macro_s, posw_s, valid_draws, n_clusters = _bootstrap_draws(
        eval_years, ev_data, int(n_bootstrap), int(seed), fns
    )
    return {
        "equal_year_macro": _summarize(macro_s, macro_pt),
        "positive_weighted": _summarize(posw_s, posw_pt),
        "per_year_deltas": per_year,
        "per_year_win_count": win_count,
        "evaluated_years": eval_years,
        "n_bootstrap_valid": valid_draws,
        "n_clusters": n_clusters,
    }
