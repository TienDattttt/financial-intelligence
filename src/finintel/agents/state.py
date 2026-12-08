"""JSON-primitive LangGraph state schema and EvidenceLedger serializers (B-03).

All fields persisted in ``ForensicGraphState`` are strictly JSON primitives
(``str``, ``int``, ``float``, ``bool``, ``None``, ``list``, ``dict``) so
``AsyncPostgresSaver`` with ``JsonPlusSerializer(pickle_fallback=False,
allowed_msgpack_modules=None)`` and ``LANGGRAPH_STRICT_MSGPACK=true`` never
serializes arbitrary Python or Pydantic objects. Pydantic validation occurs
explicitly at node boundaries.

Verified Sources:
- LangGraph StateGraph & TypedDict state patches (``langgraph==1.2.25``):
  https://langchain-ai.github.io/langgraph/concepts/low_level/#state
- Spec v3 §4.1, §6.2, B-03, B-09.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping
from datetime import date
from typing import Any, TypedDict

from finintel.serving.queries._helpers import opt_finite_float

_RATIO_UNITS: dict[str, str] = {
    "cash_ratio": "RATIO",
    "pure_cash_ratio": "RATIO",
    "current_ratio": "RATIO",
    "quick_ratio": "RATIO",
    "interest_coverage": "RATIO",
    "debt_to_equity": "RATIO",
    "net_debt_to_equity": "RATIO",
    "net_debt_to_ebitda": "RATIO",
    "liabilities_to_assets": "PCT",
    "financial_debt_to_assets": "PCT",
    "equity_to_assets": "PCT",
    "gross_margin": "PCT",
    "ebit_margin": "PCT",
    "ebitda_margin": "PCT",
    "operating_margin": "PCT",
    "net_profit_margin": "PCT",
    "core_operating_margin": "PCT",
    "non_core_distortion_to_assets": "PCT",
    "core_to_ebt_ratio": "PCT",
    "roa": "PCT",
    "roe_total": "PCT",
    "roe_parent": "PCT",
    "roic": "PCT",
    "ocf_to_net_income": "RATIO",
    "ocf_to_current_liabilities": "RATIO",
    "ocf_to_total_debt": "RATIO",
    "fcf_to_revenue": "PCT",
    "accruals_to_assets": "PCT",
    "dso": "DAYS",
    "dio": "DAYS",
    "dpo": "DAYS",
    "cash_conversion_cycle": "DAYS",
    "revenue_growth_yoy": "PCT",
    "ebit_growth_yoy": "PCT",
    "net_income_parent_growth_yoy": "PCT",
    "total_debt": "VND",
    "net_debt": "VND",
    "net_debt_pure_cash": "VND",
    "total_cash_and_st_investments": "VND",
    "ebit_ttm": "VND",
    "ebitda_ttm": "VND",
    "cfo_ttm": "VND",
    "net_revenue_ttm": "VND",
    "borrowing_cost_ttm": "VND",
    "floating_debt_ratio": "RATIO",
}


class ForensicGraphState(TypedDict, total=False):
    """JSON-primitive-only LangGraph state for ``ForensicInvestigationGraph``."""

    # Immutable run metadata
    run_id: str
    thread_id: str
    ticker: str
    snapshot_id: str
    as_of_date: str
    trigger_type: str
    include_pdf: bool
    hitl_enabled: bool
    execution_mode: str

    # Step 1 deterministic EvidenceLedger & trace steps
    evidence_ledger: dict[str, Any]
    steps: list[dict[str, Any]]

    # Step 2 optional PDF / fallback text extraction
    pdf_extract: dict[str, Any] | None
    pdf_abstain_reason: str | None

    # Step 3-4 Investigator draft & Pre-interrupt verifier loop
    draft_dossier: dict[str, Any] | None
    verification_errors: list[str]
    repair_count: int
    pre_verify_status: str
    compliance_passed: bool

    # Step 5 HITL interrupt & post-resume human decision
    interrupt_payload: dict[str, Any] | None
    human_decision: dict[str, Any] | None
    human_stress_result: dict[str, Any] | None
    escalation_created: bool
    resumed: bool

    # Step 6-7 Final certified dossier & accounting
    final_dossier: dict[str, Any] | None
    verifier_status: str
    final_status: str
    error_code: str | None
    model_id: str | None
    input_tokens: int
    output_tokens: int
    estimated_cost_usd_str: str


def json_safe(value: object) -> Any:
    """Convert dates and Polars/Python scalars into strict JSON primitives."""
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Mapping):
        return {str(k): json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_safe(v) for v in value]
    return str(value)


def sha256_json(payload: object) -> str:
    """Compute canonical SHA-256 hex digest of a JSON-serializable object."""
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str).encode(
        "utf-8"
    )
    return hashlib.sha256(raw).hexdigest()


def as_str_list(raw: object) -> list[str]:
    """Return a clean list of non-empty strings from an untyped value."""
    if not isinstance(raw, list):
        return []
    return [item for item in raw if isinstance(item, str) and item]


def build_evidence_metric_index(
    t1: Mapping[str, object],
    t2: Mapping[str, object],
    t3: Mapping[str, object],
    t5: Mapping[str, object],
) -> dict[str, dict[str, object]]:
    """Build O(1) ``evidence_ref -> {value, unit, filing_ids, as_of_date}`` lookup map."""
    metrics: dict[str, dict[str, object]] = {}
    t1_date = str(t1.get("latest_period_end_date") or "")
    t1_fids = as_str_list(t1.get("source_filing_ids"))

    def _put(ref: str, val: object, unit: str, fids: list[str], as_of_str: str) -> None:
        num = opt_finite_float(val)
        if num is not None:
            metrics[ref] = {
                "value": num,
                "unit": unit,
                "filing_ids": fids,
                "as_of_date": as_of_str or None,
            }

    ratios_raw = t1.get("ratios")
    if isinstance(ratios_raw, Mapping):
        for rname, rinfo in ratios_raw.items():
            if isinstance(rinfo, Mapping):
                unit = str(rinfo.get("unit") or _RATIO_UNITS.get(str(rname), "RATIO"))
                ref = f"T1.{rname}@{t1_date}" if t1_date else f"T1.{rname}"
                _put(ref, rinfo.get("value"), unit, t1_fids, t1_date)

    inter_raw = t1.get("intermediates")
    if isinstance(inter_raw, Mapping):
        for iname, ival in inter_raw.items():
            ref = f"T1.{iname}@{t1_date}" if t1_date else f"T1.{iname}"
            _put(ref, ival, _RATIO_UNITS.get(str(iname), "VND"), t1_fids, t1_date)

    t2_date = str(t2.get("current_period_end_date") or t1_date)
    t2_fids = as_str_list(t2.get("filing_ids")) or t1_fids
    for sec in ("current", "baseline", "deltas"):
        sec_map = t2.get(sec)
        if isinstance(sec_map, Mapping):
            for k, v in sec_map.items():
                ref = f"T2.{sec}.{k}@{t2_date}" if t2_date else f"T2.{sec}.{k}"
                _put(
                    ref,
                    v,
                    "VND" if str(k).endswith("_vnd") else "RATIO",
                    t2_fids,
                    t2_date,
                )

    t3_date = str(t3.get("period_end_date") or t1_date)
    t3_fid = t3.get("filing_id")
    t3_fids = [t3_fid] if isinstance(t3_fid, str) and t3_fid else t1_fids
    for k, u in (
        ("calibrated_distress_prob", "PCT"),
        ("anomaly_percentile_rank", "PCT_POINT"),
        ("risk_market_percentile", "PCT_POINT"),
        ("relative_risk_lift", "RATIO"),
    ):
        _put(
            f"T3.{k}@{t3_date}" if t3_date else f"T3.{k}",
            t3.get(k),
            u,
            t3_fids,
            t3_date,
        )
    shap_raw = t3.get("shap_top_drivers")
    if isinstance(shap_raw, list):
        for drv in shap_raw:
            if not isinstance(drv, Mapping):
                continue
            feat = str(drv.get("feature") or drv.get("feature_name") or "").strip()
            if not feat:
                continue
            feat_unit = _RATIO_UNITS.get(feat, "RATIO")
            for sub_k, sub_u in (("shap_value", "RATIO"), ("feature_value", feat_unit)):
                ref = (
                    f"T3.shap_top_drivers.{feat}.{sub_k}@{t3_date}"
                    if t3_date
                    else f"T3.shap_top_drivers.{feat}.{sub_k}"
                )
                _put(ref, drv.get(sub_k), sub_u, t3_fids, t3_date)
    anom_raw = t3.get("anomaly_drivers")
    if isinstance(anom_raw, list):
        for drv in anom_raw:
            if not isinstance(drv, Mapping):
                continue
            mname = str(drv.get("metric") or drv.get("metric_name") or "").strip()
            if not mname:
                continue
            m_unit = _RATIO_UNITS.get(mname, "RATIO")
            for sub_k, sub_u in (
                ("company_value", m_unit),
                ("peer_median", m_unit),
                ("sector_z", "RATIO"),
                ("peer_count", "COUNT"),
            ):
                ref = (
                    f"T3.anomaly_drivers.{mname}.{sub_k}@{t3_date}"
                    if t3_date
                    else f"T3.anomaly_drivers.{mname}.{sub_k}"
                )
                _put(ref, drv.get(sub_k), sub_u, t3_fids, t3_date)
    classical = t3.get("classical")
    if isinstance(classical, Mapping):
        for k, u in (
            ("altman_z_double_prime", "RATIO"),
            ("piotroski_f_score", "COUNT"),
            ("beneish_m8_score", "RATIO"),
        ):
            _put(
                f"T3.{k}@{t3_date}" if t3_date else f"T3.{k}",
                classical.get(k),
                u,
                t3_fids,
                t3_date,
            )

    t5_date = str(t5.get("period_end_date") or t1_date)
    _put(
        "T5.floating_debt_ratio_used",
        t5.get("floating_debt_ratio_used"),
        "PCT",
        t1_fids,
        t5_date,
    )
    _put(
        "T5.breakeven_interest_rate_shock_bps",
        t5.get("breakeven_interest_rate_shock_bps"),
        "BPS",
        t1_fids,
        t5_date,
    )
    _put(
        "T5.breakeven_revenue_shock_pct",
        t5.get("breakeven_revenue_shock_pct"),
        "PCT",
        t1_fids,
        t5_date,
    )
    for sub_name in ("baseline", "standard_probe"):
        sub = t5.get(sub_name)
        if isinstance(sub, Mapping):
            _put(
                f"T5.{sub_name}.stressed_interest_coverage",
                sub.get("stressed_interest_coverage"),
                "RATIO",
                t1_fids,
                t5_date,
            )
            _put(
                f"T5.{sub_name}.stressed_ebit_ttm",
                sub.get("stressed_ebit_ttm"),
                "VND",
                t1_fids,
                t5_date,
            )
            _put(
                f"T5.{sub_name}.stressed_borrowing_cost_ttm",
                sub.get("stressed_borrowing_cost_ttm"),
                "VND",
                t1_fids,
                t5_date,
            )
            _put(
                f"T5.{sub_name}.stressed_cfo_ttm",
                sub.get("stressed_cfo_ttm"),
                "VND",
                t1_fids,
                t5_date,
            )
            _put(
                f"T5.{sub_name}.stressed_total_debt",
                sub.get("stressed_total_debt"),
                "VND",
                t1_fids,
                t5_date,
            )
    return metrics


__all__ = [
    "ForensicGraphState",
    "as_str_list",
    "build_evidence_metric_index",
    "json_safe",
    "sha256_json",
]
