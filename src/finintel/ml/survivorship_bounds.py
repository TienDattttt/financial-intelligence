"""Manski (1990) survivorship bounds, EBA MoC & Fix #5B Model Card helpers.

Verified Sources: Shumway (1997, JF); Manski (1990, AER); EBA/GL/2017/16 MoC.
"""

from __future__ import annotations

import json
import math
import numbers
import os
from collections.abc import Mapping, Sequence
from datetime import date
from pathlib import Path
from typing import Any

import polars as pl

from finintel.exceptions import ContractViolationError

MANSKI_SCENARIOS: tuple[tuple[str, float, float], ...] = (
    ("low", 2.5, 6.0),
    ("mid", 3.5, 8.0),
    ("high", 4.0, 10.0),
)
DEFAULT_NON_CORPORATE_TICKERS: frozenset[str] = frozenset({"ART"})


def _fin(v: object) -> float | None:
    if isinstance(v, numbers.Real) and not isinstance(v, bool):
        return float(v) if math.isfinite(float(v)) else None
    return None


def _oint(v: object) -> int | None:
    if isinstance(v, numbers.Integral) and not isinstance(v, bool):
        return int(v)
    return None


def _sint(v: object, name: str) -> int:
    if isinstance(v, bool) or not isinstance(v, numbers.Integral):
        raise ContractViolationError(f"{name} must be an integer, got {v!r}.")
    return int(v)


def _up(col: str) -> pl.Expr:
    return pl.col(col).cast(pl.String).str.strip_chars().str.to_uppercase()


def _tks(raw: object) -> list[str]:
    if not isinstance(raw, Sequence) or isinstance(raw, (str, bytes)):
        return []
    return [str(t).strip().upper() for t in raw if t is not None and str(t).strip()]


def _yr_lbl(years: Sequence[int]) -> str:
    sy = sorted({int(y) for y in years})
    if len(sy) > 1 and sy[-1] - sy[0] == len(sy) - 1:
        return f"{sy[0]}–{sy[-1]}"
    return ", ".join(map(str, sy)) if sy else "N/A"


def compute_survivorship_sensitivity_bounds(
    audit_report: Mapping[str, Any],
    *,
    evaluated_years: Sequence[int],
    observed_rows: int,
    observed_positives: int,
    regulatory_events: pl.DataFrame | None = None,
    non_corporate_tickers: frozenset[str] = DEFAULT_NON_CORPORATE_TICKERS,
) -> dict[str, Any]:
    """Compute Manski base-rate bounds, EBA MoC multipliers & V3 onset check."""
    obs_r = _sint(observed_rows, "observed_rows")
    obs_p = _sint(observed_positives, "observed_positives")
    if obs_r <= 0 or obs_p < 0 or obs_p > obs_r:
        raise ContractViolationError(f"Invalid counts: {obs_p}/{obs_r}.")
    s = (
        audit_report.get("forced_delisting_summary")
        if isinstance(audit_report, Mapping)
        else None
    )
    if not isinstance(s, Mapping):
        raise ContractViolationError("audit_report missing 'forced_delisting_summary'.")

    s_yrs = sorted({_sint(y, "evaluated_years") for y in evaluated_years})
    wm = audit_report.get("window")
    wmap = wm if isinstance(wm, Mapping) else {}
    fw_t = _oint(s.get("total_forced_delisted_tickers")) or 0
    fw_c = _oint(s.get("covered_in_catalog_count")) or 0
    fw_m = _oint(s.get("missing_from_catalog_count")) or 0
    extra_nc = set(_tks(s.get("non_corporate_missing_forced_tickers")))
    non_corp = {
        t.strip().upper() for t in non_corporate_tickers if t.strip()
    } | extra_nc
    miss_all = _tks(s.get("missing_delisted_tickers"))
    nc_cnt = sum(t in non_corp for t in miss_all) if miss_all else len(extra_nc)
    c_tot = _oint(s.get("corporate_only_forced_total"))
    c_tot = max(0, fw_t - nc_cnt) if c_tot is None else c_tot
    c_miss = _oint(s.get("corporate_only_missing_forced_count"))
    c_miss = max(0, fw_m - nc_cnt) if c_miss is None else c_miss
    fw_r = _fin(s.get("survivorship_omission_rate"))
    if fw_r is None and fw_t > 0:
        fw_r = fw_m / fw_t
    c_r = _fin(s.get("corporate_only_omission_rate"))
    if c_r is None and c_tot > 0:
        c_r = c_miss / c_tot

    raw_by = s.get("by_year")
    ymap = raw_by if isinstance(raw_by, Mapping) else {}
    wtot = wcov = wmiss = wcorp = 0
    for yr in s_yrs:
        yd = ymap[str(yr)] if str(yr) in ymap else ymap.get(yr)
        if not isinstance(yd, Mapping):
            continue
        wtot += _oint(yd.get("total_forced")) or 0
        wcov += _oint(yd.get("covered")) or 0
        ym = _oint(yd.get("missing")) or 0
        wmiss += ym
        mt = yd.get("missing_tickers")
        seq = isinstance(mt, Sequence) and not isinstance(mt, (str, bytes))
        wcorp += sum(t not in non_corp for t in _tks(mt)) if seq else ym

    obs_rate = obs_p / obs_r
    obs_odds = (obs_rate / (1.0 - obs_rate)) if 0.0 < obs_rate < 1.0 else None
    scens: dict[str, dict[str, float | None]] = {}
    for name, pq, tq in MANSKI_SCENARIOS:
        adj = (obs_p + wcorp * pq) / (obs_r + wcorp * tq)
        moc = ((adj / (1.0 - adj)) / obs_odds) if obs_odds and 0.0 < adj < 1.0 else None
        scens[name] = {
            "avg_positive_quarters": pq,
            "avg_total_quarters": tq,
            "adjusted_base_rate": adj,
            "moc_odds_multiplier": moc,
        }

    cc = audit_report.get("v3_ledger_cross_check")
    k_ext = "external_forced_in_catalog_absent_from_v3_tickers"
    ext = sorted(set(_tks(cc.get(k_ext) if isinstance(cc, Mapping) else None)))
    ver, v_cnt = [], None
    if regulatory_events is not None and "issuer_id" in regulatory_events.columns:
        ev = regulatory_events
        if "event_stage" in ev.columns:
            ev = ev.filter(_up("event_stage") == "FIRST_ENTRY")
        onsets = set(
            ev.filter(pl.col("issuer_id").is_not_null())
            .select(_up("issuer_id").alias("i"))
            .get_column("i")
            .unique()
            .to_list()
        )
        ver = sorted(t for t in ext if t in onsets)
        v_cnt = len(ver)
    return {
        "full_window_start_year": _oint(wmap.get("start_year")),
        "full_window_end_year": _oint(wmap.get("end_year")),
        "full_window_total_forced": fw_t,
        "full_window_covered": fw_c,
        "full_window_missing": fw_m,
        "full_window_omission_rate": fw_r,
        "corporate_only_forced_total": c_tot,
        "corporate_only_missing_count": c_miss,
        "corporate_only_omission_rate": c_r,
        "evaluated_years": s_yrs,
        "window_total_forced": wtot,
        "window_covered": wcov,
        "window_missing_total": wmiss,
        "window_missing_corporate_count": wcorp,
        "observed_rows": obs_r,
        "observed_positives": obs_p,
        "observed_base_rate": obs_rate,
        "scenarios": scens,
        "external_forced_in_catalog_absent_from_v3_tickers": ext,
        "v3_onset_verified_tickers": ver,
        "v3_onset_verified_count": v_cnt,
    }


def load_survivorship_sensitivity_for_card(
    audit_path: Path | None,
    *,
    evaluated_years: Sequence[int],
    observed_rows: int,
    observed_positives: int,
    regulatory_events: pl.DataFrame | None = None,
) -> dict[str, Any] | None:
    """Load survivorship audit JSON and compute Manski bounds, or return None."""
    if audit_path is None or not audit_path.is_file():
        return None
    if not isinstance(observed_rows, bool) and observed_rows <= 0:
        return None
    raw = json.loads(audit_path.read_text(encoding="utf-8"))
    return compute_survivorship_sensitivity_bounds(
        raw,
        evaluated_years=evaluated_years,
        observed_rows=observed_rows,
        observed_positives=observed_positives,
        regulatory_events=regulatory_events,
    )


def load_survivorship_sensitivity_from_walk_forward(
    audit_path: Path | None,
    *,
    wf_raw: Mapping[str, Any],
    regulatory_events: pl.DataFrame | None = None,
) -> dict[str, Any] | None:
    """Extract OOS counts from raw walk-forward output and compute Manski bounds."""
    raw_yrs = wf_raw.get("evaluated_years") or wf_raw.get("test_years") or []
    yrs = [int(y) for y in raw_yrs if not isinstance(y, bool)]
    obs_r = obs_p = 0
    pooled = wf_raw.get("pooled_oos_risk_tier_reliability")
    tiers = pooled.get("tiers") if isinstance(pooled, Mapping) else None
    for t in tiers if isinstance(tiers, Sequence) else ():
        if isinstance(t, Mapping):
            obs_r += _oint(t.get("count")) or 0
            obs_p += _oint(t.get("positive_count")) or 0
    if obs_r <= 0 and isinstance(wf_raw.get("per_year"), Mapping):
        py = wf_raw["per_year"]
        for yr in yrs:
            yd = py[str(yr)] if str(yr) in py else py.get(yr)
            tst = yd.get("test") if isinstance(yd, Mapping) else None
            if not isinstance(tst, Mapping):
                continue
            sc = _oint(tst.get("sample_count"))
            if sc is None:
                sc = _oint(tst.get("common_sample_count"))
            if sc is None:
                sc = _oint(tst.get("total_sample_count"))
            obs_r += sc if sc is not None else 0
            obs_p += _oint(tst.get("positive_count")) or 0
    return load_survivorship_sensitivity_for_card(
        audit_path,
        evaluated_years=yrs,
        observed_rows=obs_r,
        observed_positives=obs_p,
        regulatory_events=regulatory_events,
    )


def build_v21_model_card_limitations(
    base_limitations: Sequence[str],
    *,
    survivorship_sensitivity: Mapping[str, Any] | None,
    regulatory_events: pl.DataFrame | None,
    evaluated_years: Sequence[int] = (),
) -> list[str]:
    """Append Fix #4A Manski/EBA MoC and Fix #5B audit-disclaimer bullets."""
    out = list(base_limitations)
    if survivorship_sensitivity is not None:
        s = survivorship_sensitivity
        sy, ey = s.get("full_window_start_year"), s.get("full_window_end_year")
        win = f"{sy}–{ey}" if sy is not None and ey is not None else "2018–2025"
        lo, hi = (
            s.get("scenarios", {}).get("low", {}),
            s.get("scenarios", {}).get("high", {}),
        )
        lm, hm = lo.get("moc_odds_multiplier"), hi.get("moc_odds_multiplier")
        moc = (
            f" (hệ số điều chỉnh odds EBA MoC: {lm:.2f}×–{hm:.2f}×)"
            if lm is not None and hm is not None
            else ""
        )
        ext, vc = (
            s.get("external_forced_in_catalog_absent_from_v3_tickers") or [],
            s.get("v3_onset_verified_count"),
        )
        v3t = (
            f"; kiểm chứng sổ V3 ghi nhận FIRST_ENTRY cho {vc}/{len(ext)} mã đối chiếu"
            if vc is not None and ext
            else ""
        )
        out.append(
            f"Độ nhạy thiên lệch sống sót (Shumway (1997); Manski (1990); EBA/GL/2017/16 MoC): giai đoạn {win} thiếu "
            f"{s.get('full_window_missing', 0)}/{s.get('full_window_total_forced', 0)} ({(s.get('full_window_omission_rate') or 0.0) * 100:.2f}%) "
            f"mã hủy niêm yết bắt buộc (khối doanh nghiệp phi tài chính: {s.get('corporate_only_missing_count', 0)}/{s.get('corporate_only_forced_total', 0)}, "
            f"{(s.get('corporate_only_omission_rate') or 0.0) * 100:.2f}%); cửa sổ {_yr_lbl(s.get('evaluated_years') or evaluated_years)} thiếu "
            f"{s.get('window_missing_corporate_count', 0)} mã doanh nghiệp, biên độ Manski điều chỉnh tỷ lệ nền từ "
            f"{float(s.get('observed_base_rate') or 0.0) * 100:.2f}% ({s.get('observed_positives', 0)}/{s.get('observed_rows', 0)}) lên "
            f"{float(lo.get('adjusted_base_rate') or 0.0) * 100:.2f}%–{float(hi.get('adjusted_base_rate') or 0.0) * 100:.2f}%{moc}{v3t}."
        )
    if regulatory_events is not None:
        se = sorted({_sint(y, "evaluated_years") for y in evaluated_years})
        nt = ne = nwt = nwe = 0
        if "event_type" in regulatory_events.columns:
            aud = regulatory_events.filter(
                _up("event_type") == "ADVERSE_OR_DISCLAIMER_AUDIT"
            )
            nt, st = aud.height, "event_stage" in aud.columns
            ne = aud.filter(_up("event_stage") == "ESCALATION").height if st else 0
            if se and "event_date" in aud.columns:
                wa = aud.filter(
                    pl.col("event_date").cast(pl.Date, strict=False).dt.year().is_in(se)
                )
                nwt, nwe = (
                    wa.height,
                    (wa.filter(_up("event_stage") == "ESCALATION").height if st else 0),
                )
        ws = f"; giai đoạn {_yr_lbl(se)}: {nwe}/{nwt}" if se else ""
        out.append(
            "Nhãn ADVERSE_OR_DISCLAIMER_AUDIT có onset support = 0 trong đánh giá Mode B walk-forward do ý kiến kiểm toán chủ yếu nằm trong nội dung PDF "
            f"và về mặt cấu trúc, {ne}/{nt} trường hợp đã lưu trữ{ws} là sự kiện leo thang (ESCALATION) phát sinh sau CONTROL/TRADING_RESTRICTION trước đó nên bị lọc bởi already_distressed_at_t."
        )
    return out


def extract_v21_psi_card_fields(psi_raw: Mapping[str, Any]) -> dict[str, Any]:
    """Extract V2.1 model-weighted PSI fields for Model Card formatting."""
    return {
        "shap_weighted_psi": _fin(psi_raw.get("shap_weighted_psi")),
        "gain_weighted_psi": _fin(psi_raw.get("gain_weighted_psi")),
        "active_feature_max_psi": _fin(psi_raw.get("active_feature_max_psi")),
        "active_missing_psi_features": list(
            psi_raw.get("active_missing_psi_features") or []
        ),
    }


def resolve_audit_path(ml_config: Any) -> Path | None:
    """Resolve explicit or convention-based survivorship audit path."""
    exp = getattr(ml_config, "survivorship_audit_path", None)
    if exp is not None:
        return Path(exp)
    md = getattr(ml_config, "model_artifact_dir", None)
    if md is None:
        return None
    md_path = Path(md).resolve()
    sibling = md_path.parent / "survivorship_audit_report.json"
    if sibling.is_file():
        return sibling
    parent_meta = md_path.parent.parent / "metadata" / "survivorship_audit_report.json"
    if parent_meta.is_file():
        return parent_meta
    env_data_root = os.getenv("FININTEL_DATA_ROOT", "").strip()
    if env_data_root:
        env_cand = (
            Path(env_data_root) / "metadata" / "survivorship_audit_report.json"
        ).resolve()
        if env_cand.is_file():
            return env_cand
    return parent_meta


def ensure_local_survivorship_audit_report(
    *,
    data_root: Path,
    issuers: pl.DataFrame,
    regulatory_events: pl.DataFrame | None = None,
    start_year: int = 2018,
    end_year: int = 2025,
) -> Path:
    """Ensure ``data_root / metadata / survivorship_audit_report.json`` exists without overwriting."""
    out_path = (data_root / "metadata" / "survivorship_audit_report.json").resolve()
    if out_path.is_file():
        return out_path

    sy = _sint(start_year, "start_year")
    ey = _sint(end_year, "end_year")
    if ey < sy:
        raise ContractViolationError("end_year must be >= start_year.")

    catalog_tickers: set[str] = set()
    non_corp_tickers: set[str] = set(DEFAULT_NON_CORPORATE_TICKERS)
    forced_by_ticker: dict[str, int] = {}

    if not issuers.is_empty() and "ticker" in issuers.columns:
        for row in issuers.to_dicts():
            tk = str(row.get("ticker") or "").strip().upper()
            if not tk:
                continue
            catalog_tickers.add(tk)
            regime = str(row.get("accounting_regime") or "CORPORATE").strip().upper()
            if regime != "CORPORATE":
                non_corp_tickers.add(tk)
            del_dt = row.get("delisted_date")
            exch = str(row.get("exchange") or "").strip().upper()
            if isinstance(del_dt, date) and sy <= del_dt.year <= ey:
                forced_by_ticker.setdefault(tk, del_dt.year)
            elif exch == "DELISTED" and tk not in forced_by_ticker:
                snap_dt = row.get("industry_snapshot_date")
                yr = (
                    snap_dt.year
                    if isinstance(snap_dt, date) and sy <= snap_dt.year <= ey
                    else ey
                )
                forced_by_ticker[tk] = yr

    v3_tickers: set[str] = set()
    if regulatory_events is not None and not regulatory_events.is_empty():
        for row in regulatory_events.to_dicts():
            tk = str(row.get("ticker") or row.get("issuer_id") or "").strip().upper()
            if tk:
                v3_tickers.add(tk)
            ev_type = str(row.get("event_type") or "").strip().upper()
            ev_dt = row.get("event_date")
            if tk and ev_type == "FORCED_DELISTING" and isinstance(ev_dt, date):
                if sy <= ev_dt.year <= ey:
                    forced_by_ticker[tk] = ev_dt.year

    by_year: dict[str, dict[str, Any]] = {}
    all_missing: list[str] = []
    total_forced = len(forced_by_ticker)
    covered_total = 0
    for yr in range(sy, ey + 1):
        yr_tks = sorted(tk for tk, y in forced_by_ticker.items() if y == yr)
        yr_cov = sum(1 for tk in yr_tks if tk in catalog_tickers)
        yr_miss_tks = [tk for tk in yr_tks if tk not in catalog_tickers]
        covered_total += yr_cov
        all_missing.extend(yr_miss_tks)
        by_year[str(yr)] = {
            "total_forced": len(yr_tks),
            "covered": yr_cov,
            "missing": len(yr_miss_tks),
            "missing_tickers": yr_miss_tks,
        }

    missing_total = len(all_missing)
    non_corp_missing = sorted(tk for tk in all_missing if tk in non_corp_tickers)
    corp_forced_total = sum(1 for tk in forced_by_ticker if tk not in non_corp_tickers)
    corp_missing_total = sum(1 for tk in all_missing if tk not in non_corp_tickers)
    absent_from_v3 = sorted(
        tk for tk in forced_by_ticker if tk in catalog_tickers and tk not in v3_tickers
    )

    payload: dict[str, Any] = {
        "generated_by": "ensure_local_survivorship_audit_report",
        "window": {"start_year": sy, "end_year": ey},
        "forced_delisting_summary": {
            "total_forced_delisted_tickers": total_forced,
            "covered_in_catalog_count": covered_total,
            "missing_from_catalog_count": missing_total,
            "non_corporate_missing_forced_tickers": non_corp_missing,
            "missing_delisted_tickers": sorted(all_missing),
            "corporate_only_forced_total": corp_forced_total,
            "corporate_only_missing_forced_count": corp_missing_total,
            "survivorship_omission_rate": (
                missing_total / total_forced if total_forced > 0 else 0.0
            ),
            "corporate_only_omission_rate": (
                corp_missing_total / corp_forced_total if corp_forced_total > 0 else 0.0
            ),
            "by_year": by_year,
        },
        "v3_ledger_cross_check": {
            "external_forced_in_catalog_absent_from_v3_tickers": absent_from_v3,
        },
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = out_path.with_suffix(".json.tmp")
    tmp_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True),
        encoding="utf-8",
    )
    os.replace(tmp_path, out_path)
    return out_path


def build_card_survivorship_and_limitations(
    audit_path: Path | None,
    wf_raw: Mapping[str, Any],
    reg: pl.DataFrame | None,
    peer_mode: str,
) -> tuple[dict[str, Any] | None, list[str]]:
    """Compute survivorship bounds and V2.1 limitations for build_model_card_payload."""
    surv = load_survivorship_sensitivity_from_walk_forward(
        audit_path, wf_raw=wf_raw, regulatory_events=reg
    )
    yrs = [
        int(y)
        for y in (wf_raw.get("evaluated_years") or wf_raw.get("test_years") or [])
        if not isinstance(y, bool)
    ]
    base = [
        "Phạm vi áp dụng: chỉ chấm điểm doanh nghiệp phi tài chính niêm yết/đăng ký giao dịch (CORPORATE); loại trừ Ngân hàng, Chứng khoán và Bảo hiểm.",
        f"Chế độ chuẩn hóa đặc trưng so sánh: {peer_mode}.",
        "Dữ liệu BCTC lịch sử từ FHSC hiện lưu ở revision_no = 1 (chưa có chuỗi tái lập kiểm toán trước năm 2026).",
    ]
    return surv, build_v21_model_card_limitations(
        base, survivorship_sensitivity=surv, regulatory_events=reg, evaluated_years=yrs
    )
