"""Deterministic Step-1 Forensic Investigation Tools (T1..T6) — CaMeL Control Plane.

All 6 structured analytical tools execute 100% deterministically (0 LLM calls) in
Step 1 (`pin_and_gather_node`), freezing an immutable JSON-primitive EvidenceLedger
and the 15 IMF ``REQUIRED_STRESS_COLUMNS`` + ``floating_debt_ratio`` +
``net_fx_debt_vnd`` for $0.00 in-memory 24h HITL ``/resume`` (Spec v3 §6.3, B-09).

Verified Sources:
- DuckDB Python Multithreading (``conn.cursor()`` per worker thread):
  https://duckdb.org/docs/stable/guides/python/multiple_threads
- IMF Working Paper WP/15/216 & Circular 99/2025/TT-BTC:
  ``finintel.agents._tools_stress_tt99``.
"""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Callable, Mapping
from datetime import date
from pathlib import Path
from typing import TypeVar

import duckdb
import polars as pl

from finintel.agents._tools_stress_tt99 import (
    check_tt99_reclassification,
    read_optional_table,
    run_in_memory_stress,
    run_reverse_stress_probe,
)
from finintel.agents.state import (
    _RATIO_UNITS,
    as_str_list,
    build_evidence_metric_index,
    json_safe,
    sha256_json,
)
from finintel.analytics.qoq_and_peers import (
    extract_top_anomaly_drivers,
    suggest_similar_peers,
)
from finintel.analytics.stress_test import REQUIRED_STRESS_COLUMNS
from finintel.ports.bonds import CORPORATE_BOND_SIGNALS_TABLE
from finintel.serving.queries import DashboardQueryService
from finintel.serving.queries._cache import _resolve_issuer_row
from finintel.serving.queries._helpers import (
    build_port_candidate_roots,
    load_port_parquet_for_issuer,
    opt_finite_float,
)
from finintel.storage.repository import ParquetRepository
from finintel.storage.schemas import (
    BENCHMARKS_TABLE,
    FILINGS_MANIFEST_TABLE,
    ML_SCORES_TABLE,
    QUALITY_SUMMARY_TABLE,
    RATIOS_TABLE,
    RED_FLAGS_TABLE,
    REGULATORY_EVENTS_TABLE,
)

_T = TypeVar("_T")

_ML_ROLE_RANK: dict[str, int] = {
    "OUT_OF_SAMPLE_LIVE": 5,
    "public_live": 4,
    "PRIMARY": 3,
    "OUT_OF_SAMPLE_WALK_FORWARD": 2,
    "IN_SAMPLE_TRAIN": 1,
}

_KEY_T1_RATIOS: tuple[str, ...] = (
    "cash_ratio",
    "pure_cash_ratio",
    "current_ratio",
    "quick_ratio",
    "interest_coverage",
    "debt_to_equity",
    "net_debt_to_equity",
    "net_debt_to_ebitda",
    "liabilities_to_assets",
    "financial_debt_to_assets",
    "gross_margin",
    "ebit_margin",
    "ebitda_margin",
    "net_profit_margin",
    "core_operating_margin",
    "non_core_distortion_to_assets",
    "ocf_to_net_income",
    "ocf_to_total_debt",
    "accruals_to_assets",
    "dso",
    "dio",
    "dpo",
    "cash_conversion_cycle",
    "revenue_growth_yoy",
    "net_income_parent_growth_yoy",
)

_KEY_T1_INTERMEDIATES: tuple[str, ...] = (
    "total_debt",
    "net_debt",
    "net_debt_pure_cash",
    "total_cash_and_st_investments",
    "ebit_ttm",
    "ebitda_ttm",
    "cfo_ttm",
    "net_revenue_ttm",
    "borrowing_cost_ttm",
    "floating_debt_ratio",
)


class SnapshotExpiredError(RuntimeError):
    """Raised when an explicit snapshot pin cannot be resolved (fail-closed 410)."""

    error_code = "SNAPSHOT_EXPIRED"


def pin_repository_fail_closed(
    repository: ParquetRepository,
    snapshot_id: str | None,
    *,
    connection: duckdb.DuckDBPyConnection | None = None,
) -> tuple[ParquetRepository, str]:
    """Fail-closed snapshot pin: never falls back to a newer snapshot on explicit pin."""
    if snapshot_id is not None and snapshot_id.strip():
        pinned = repository.pin_snapshot(snapshot_id.strip(), connection=connection)
        if pinned is None:
            raise SnapshotExpiredError(
                f"Snapshot {snapshot_id.strip()!r} is no longer retained."
            )
        return pinned, pinned.snapshot_id or snapshot_id.strip()
    pinned = repository.pin_active_snapshot(connection=connection)
    return pinned, pinned.snapshot_id or "active"


def _resolve_scope_and_ratios(
    pinned: ParquetRepository,
    *,
    issuer_id: str,
    as_of: date,
    connection: duckdb.DuckDBPyConnection | None,
) -> tuple[str, str, pl.DataFrame]:
    desired: list[str] = [
        "issuer_id",
        "ticker",
        "accounting_regime",
        "statement_scope",
        "period_type",
        "fiscal_year",
        "fiscal_quarter",
        "period_end_date",
        "filing_id",
        "taxonomy_version",
        "source_filing_ids",
        "tt99_st_inv_reclass_flag",
        *REQUIRED_STRESS_COLUMNS,
        *_KEY_T1_INTERMEDIATES,
    ]
    for rname in _KEY_T1_RATIOS:
        desired.extend((rname, f"{rname}_flag"))
    unique_cols = list(dict.fromkeys(desired))

    for scope in ("CONSOLIDATED", "SEPARATE"):
        for period_type in ("QUARTER", "ANNUAL"):
            df = read_optional_table(
                pinned,
                RATIOS_TABLE,
                columns=unique_cols,
                filters={
                    "issuer_id": issuer_id,
                    "statement_scope": scope,
                    "period_type": period_type,
                },
                connection=connection,
            )
            if not df.is_empty() and "period_end_date" in df.columns:
                df = df.filter(
                    pl.col("period_end_date").is_not_null()
                    & (pl.col("period_end_date") <= as_of)
                )
            if not df.is_empty():
                sort_cols = [
                    c for c in ("period_end_date", "filing_id") if c in df.columns
                ]
                return scope, period_type, df.sort(sort_cols)
    return "CONSOLIDATED", "QUARTER", pl.DataFrame()


def get_forensic_dossier(
    pinned: ParquetRepository,
    *,
    ticker: str,
    as_of: date,
    connection: duckdb.DuckDBPyConnection | None = None,
) -> dict[str, object]:
    """T1: Deterministic forensic ratios, flags (zero null-fill), and accounting red flags."""
    issuer_row = _resolve_issuer_row(
        pinned,
        ticker,
        columns=(
            "issuer_id",
            "ticker",
            "exchange",
            "company_name_vn",
            "accounting_regime",
            "icb_code_level2",
            "icb_name_level2",
            "icb_code_level3",
            "icb_name_level3",
        ),
        connection=connection,
    )
    issuer_id = str(issuer_row["issuer_id"])
    scope, period_type, ratios = _resolve_scope_and_ratios(
        pinned, issuer_id=issuer_id, as_of=as_of, connection=connection
    )

    latest_period_date: str | None = None
    latest_filing_id: str | None = None
    latest_taxonomy: str | None = None
    ratios_out: dict[str, dict[str, object]] = {}
    intermediates_out: dict[str, float | None] = {}
    source_filing_ids: list[str] = []

    if not ratios.is_empty():
        latest = ratios.row(-1, named=True)
        if isinstance(latest.get("period_end_date"), date):
            latest_period_date = latest["period_end_date"].isoformat()
        raw_fid = latest.get("filing_id")
        if isinstance(raw_fid, str) and raw_fid:
            latest_filing_id = raw_fid
            source_filing_ids.append(raw_fid)
        for fid in as_str_list(latest.get("source_filing_ids")):
            if fid not in source_filing_ids:
                source_filing_ids.append(fid)
        raw_tax = latest.get("taxonomy_version")
        if isinstance(raw_tax, str):
            latest_taxonomy = raw_tax
        for name in _KEY_T1_RATIOS:
            raw_flag = latest.get(f"{name}_flag")
            ratios_out[name] = {
                "value": opt_finite_float(latest.get(name)),
                "flag": str(raw_flag) if raw_flag is not None else None,
                "unit": _RATIO_UNITS.get(name, "RATIO"),
            }
        for name in _KEY_T1_INTERMEDIATES:
            intermediates_out[name] = opt_finite_float(latest.get(name))

    rf_df = read_optional_table(
        pinned,
        RED_FLAGS_TABLE,
        columns=(
            "period_end_date",
            "flag_code",
            "severity",
            "flag_title_vn",
            "explanation_text_vn",
            "evidence_json",
            "filing_id",
        ),
        filters={
            "issuer_id": issuer_id,
            "statement_scope": scope,
            "period_type": period_type,
        },
        connection=connection,
    )
    red_flags: list[dict[str, object]] = []
    if not rf_df.is_empty() and "period_end_date" in rf_df.columns:
        rf_pit = rf_df.filter(
            pl.col("period_end_date").is_not_null()
            & (pl.col("period_end_date") <= as_of)
        ).sort(["period_end_date", "flag_code"], descending=[True, False])
        for row in rf_pit.head(20).to_dicts():
            rf_fid = row.get("filing_id")
            if isinstance(rf_fid, str) and rf_fid and rf_fid not in source_filing_ids:
                source_filing_ids.append(rf_fid)
            red_flags.append(
                {
                    "period_end_date": json_safe(row.get("period_end_date")),
                    "flag_code": str(row.get("flag_code") or ""),
                    "severity": str(row.get("severity") or ""),
                    "flag_title_vn": str(row.get("flag_title_vn") or ""),
                    "explanation_text_vn": str(row.get("explanation_text_vn") or ""),
                    "filing_id": rf_fid if isinstance(rf_fid, str) else None,
                }
            )

    return {
        "issuer": {k: json_safe(v) for k, v in issuer_row.items()},
        "statement_scope": scope,
        "period_type": period_type,
        "latest_period_end_date": latest_period_date,
        "latest_filing_id": latest_filing_id,
        "latest_taxonomy_version": latest_taxonomy,
        "ratios": ratios_out,
        "intermediates": intermediates_out,
        "red_flags": red_flags,
        "source_filing_ids": source_filing_ids,
    }


def _select_ranked_ml_row(
    ml_df: pl.DataFrame, *, as_of: date
) -> dict[str, object] | None:
    if ml_df.is_empty() or "period_end_date" not in ml_df.columns:
        return None
    scoped = ml_df.filter(
        pl.col("period_end_date").is_not_null() & (pl.col("period_end_date") <= as_of)
    )
    if "model_role" in scoped.columns:
        rc = pl.col("model_role").cast(pl.String)
        scoped = scoped.filter(rc.is_null() | (rc != "SCREENING_INDICATOR"))
    if scoped.is_empty():
        return None
    if "risk_tier" in scoped.columns:
        non_empty = scoped.filter(
            pl.col("risk_tier").is_not_null()
            & (pl.col("risk_tier").cast(pl.String).str.strip_chars() != "")
        )
        if not non_empty.is_empty():
            scoped = non_empty
    if "model_role" in scoped.columns:
        sort_cols = [
            "period_end_date",
            "_role_rank",
            *(["filing_id"] if "filing_id" in scoped.columns else []),
        ]
        scoped = (
            scoped.with_columns(
                pl.col("model_role")
                .cast(pl.String)
                .fill_null("")
                .replace_strict(_ML_ROLE_RANK, default=0, return_dtype=pl.Int8)
                .alias("_role_rank")
            )
            .sort(sort_cols)
            .drop("_role_rank")
        )
    else:
        scoped = scoped.sort("period_end_date")
    return scoped.row(-1, named=True)


def _parse_shap_drivers(raw_json: object, *, top_k: int = 5) -> list[dict[str, object]]:
    if not isinstance(raw_json, str) or not raw_json.strip():
        return []
    try:
        parsed = json.loads(raw_json)
    except ValueError:
        return []
    items = (
        parsed.get("top_drivers") or parsed.get("drivers") or []
        if isinstance(parsed, dict)
        else (parsed if isinstance(parsed, list) else [])
    )
    out: list[dict[str, object]] = []
    for item in items[:top_k]:
        if isinstance(item, dict) and (
            feat := str(item.get("feature") or item.get("name") or "")
        ):
            out.append(
                {
                    "feature": feat,
                    "shap_value": opt_finite_float(
                        item.get("shap_value") or item.get("contribution")
                    ),
                    "feature_value": opt_finite_float(
                        item.get("feature_value") or item.get("value")
                    ),
                }
            )
    return out


def get_ml_shap_and_anomaly(
    pinned: ParquetRepository,
    *,
    ticker: str,
    issuer_id: str,
    statement_scope: str,
    period_type: str,
    as_of: date,
    connection: duckdb.DuckDBPyConnection | None = None,
) -> dict[str, object]:
    """T3: Ranked live ML PD/risk_tier, TreeSHAP top-5 drivers, anomaly Z-scores & peers."""
    ml_df = read_optional_table(
        pinned,
        ML_SCORES_TABLE,
        columns=(
            "issuer_id",
            "period_end_date",
            "filing_id",
            "model_role",
            "model_version",
            "pd_display_suppressed",
            "calibrated_distress_prob",
            "risk_tier",
            "risk_market_percentile",
            "relative_risk_lift",
            "altman_z_double_prime",
            "altman_zone",
            "piotroski_f_score",
            "beneish_m8_score",
            "beneish_flag",
            "anomaly_percentile_rank",
            "statistical_outlier_flag",
            "shap_top_drivers_json",
        ),
        filters={
            "issuer_id": issuer_id,
            "statement_scope": statement_scope,
            "period_type": period_type,
        },
        connection=connection,
    )
    ml_row = _select_ranked_ml_row(ml_df, as_of=as_of)
    resolved_date = (
        ml_row["period_end_date"]
        if (ml_row and isinstance(ml_row.get("period_end_date"), date))
        else None
    )
    pd_suppressed = bool(ml_row.get("pd_display_suppressed")) if ml_row else False
    anom_pct = (
        opt_finite_float(ml_row.get("anomaly_percentile_rank")) if ml_row else None
    )
    outlier_flag = bool(ml_row.get("statistical_outlier_flag")) if ml_row else False
    raw_f = ml_row.get("piotroski_f_score") if ml_row else None
    f_score = (
        int(raw_f) if (isinstance(raw_f, int) and not isinstance(raw_f, bool)) else None
    )

    classical: dict[str, object] = {}
    if ml_row is not None:
        classical = {
            "altman_z_double_prime": opt_finite_float(
                ml_row.get("altman_z_double_prime")
            ),
            "altman_zone": (
                str(ml_row["altman_zone"])
                if ml_row.get("altman_zone") is not None
                else None
            ),
            "piotroski_f_score": f_score,
            "beneish_m8_score": opt_finite_float(ml_row.get("beneish_m8_score")),
            "beneish_flag": (
                str(ml_row["beneish_flag"])
                if ml_row.get("beneish_flag") is not None
                else None
            ),
        }

    bench_df = read_optional_table(
        pinned,
        BENCHMARKS_TABLE,
        columns=(
            "issuer_id",
            "period_end_date",
            "metric_or_ratio_name",
            "value",
            "peer_median",
            "robust_z_score",
            "peer_group_level",
            "peer_count",
        ),
        filters={
            "issuer_id": issuer_id,
            "statement_scope": statement_scope,
            "period_type": period_type,
        },
        connection=connection,
    )
    if not bench_df.is_empty() and "period_end_date" in bench_df.columns:
        bench_df = bench_df.filter(
            pl.col("period_end_date").is_not_null()
            & (pl.col("period_end_date") <= as_of)
        )
        if resolved_date is not None:
            exact = bench_df.filter(pl.col("period_end_date") == resolved_date)
            if not exact.is_empty():
                bench_df = exact

    is_outlier, drivers = extract_top_anomaly_drivers(
        bench_df,
        anomaly_percentile_rank=anom_pct,
        statistical_outlier_flag=outlier_flag,
        top_k=5,
    )
    issuers_df = read_optional_table(
        pinned,
        "issuers.parquet",
        columns=(
            "issuer_id",
            "ticker",
            "exchange",
            "company_name_vn",
            "accounting_regime",
            "icb_code_level2",
            "icb_name_level2",
            "icb_code_level3",
            "icb_name_level3",
            "delisted_date",
        ),
        connection=connection,
    )
    peers_out: list[dict[str, object]] = []
    if not issuers_df.is_empty():
        try:
            _, suggested = suggest_similar_peers(ticker, issuers_df, limit=4)
            peers_out = [
                {
                    "ticker": p.ticker,
                    "company_name_vn": p.company_name_vn,
                    "exchange": p.exchange,
                    "peer_basis": p.peer_basis,
                }
                for p in suggested
            ]
        except ValueError:
            peers_out = []

    raw_tier = ml_row.get("risk_tier") if ml_row else None
    raw_fid = ml_row.get("filing_id") if ml_row else None
    return {
        "period_end_date": (
            resolved_date.isoformat() if isinstance(resolved_date, date) else None
        ),
        "filing_id": str(raw_fid) if isinstance(raw_fid, str) and raw_fid else None,
        "model_role": (
            str(ml_row["model_role"]) if ml_row and ml_row.get("model_role") else None
        ),
        "model_version": (
            str(ml_row["model_version"])
            if ml_row and ml_row.get("model_version")
            else None
        ),
        "pd_display_suppressed": pd_suppressed,
        "calibrated_distress_prob": (
            None
            if (pd_suppressed or ml_row is None)
            else opt_finite_float(ml_row.get("calibrated_distress_prob"))
        ),
        "risk_tier": (
            str(raw_tier).strip()
            if isinstance(raw_tier, str) and raw_tier.strip()
            else None
        ),
        "risk_market_percentile": (
            opt_finite_float(ml_row.get("risk_market_percentile")) if ml_row else None
        ),
        "relative_risk_lift": (
            opt_finite_float(ml_row.get("relative_risk_lift")) if ml_row else None
        ),
        "anomaly_percentile_rank": anom_pct,
        "is_multivariate_outlier": is_outlier,
        "classical": classical,
        "shap_top_drivers": (
            _parse_shap_drivers(ml_row.get("shap_top_drivers_json"), top_k=5)
            if ml_row
            else []
        ),
        "anomaly_drivers": [
            {
                "metric_name": d.metric_name,
                "company_value": d.company_value,
                "peer_median": d.peer_median,
                "sector_z": d.sector_z,
                "direction_vs_sector": d.direction_vs_sector,
                "peer_group_level": d.peer_group_level,
                "peer_count": d.peer_count,
            }
            for d in drivers
        ],
        "peers": peers_out,
    }


def get_disclosure_timeline(
    service: DashboardQueryService,
    pinned: ParquetRepository,
    *,
    ticker: str,
    issuer_id: str,
    as_of: date,
    port_data_root: Path | None = None,
    connection: duckdb.DuckDBPyConnection | None = None,
) -> dict[str, object]:
    """T4: Strictly PIT (event_date <= as_of) regulatory + leading disclosure events."""
    leading_df = service.get_leading_disclosure_events(
        ticker,
        as_of=as_of,
        limit=25,
        port_data_root=port_data_root,
        connection=connection,
    )
    leading_events = [
        {
            "event_date": json_safe(r.get("event_date")),
            "signal_type": str(r.get("signal_type") or ""),
            "source_provider": str(r.get("source_provider") or ""),
            "source_url": str(r.get("source_url") or ""),
            "raw_headline": str(r.get("raw_headline") or ""),
        }
        for r in leading_df.to_dicts()
    ]
    roots = build_port_candidate_roots(
        service.repository._source, pinned._source, port_data_root=port_data_root
    )
    reg_df = load_port_parquet_for_issuer(
        rel_parquet_path=Path("regulatory_ledger") / REGULATORY_EVENTS_TABLE,
        issuer_id=issuer_id,
        candidate_roots=roots,
    )
    regulatory_events: list[dict[str, object]] = []
    if reg_df is not None and not reg_df.is_empty() and "event_date" in reg_df.columns:
        reg_pit = reg_df.filter(
            pl.col("event_date").is_not_null() & (pl.col("event_date") <= as_of)
        ).sort("event_date", descending=True)
        regulatory_events = [
            {
                "event_date": json_safe(r.get("event_date")),
                "effective_from": json_safe(r.get("effective_from")),
                "event_type": str(r.get("event_type") or ""),
                "event_stage": str(r.get("event_stage") or ""),
                "source_provider": str(r.get("source_provider") or ""),
                "source_url": str(r.get("source_url") or ""),
                "raw_headline": str(r.get("raw_headline") or ""),
            }
            for r in reg_pit.head(25).to_dicts()
        ]
    bonds_df = load_port_parquet_for_issuer(
        rel_parquet_path=Path("bonds") / CORPORATE_BOND_SIGNALS_TABLE,
        issuer_id=issuer_id,
        candidate_roots=roots,
    )
    prices_df = load_port_parquet_for_issuer(
        rel_parquet_path=Path("market_prices") / "market_prices.parquet",
        issuer_id=issuer_id,
        candidate_roots=roots,
    )
    return {
        "leading_events": leading_events,
        "regulatory_events": regulatory_events,
        "corporate_bond_signals_available": bonds_df is not None
        and not bonds_df.is_empty(),
        "merton_dtd_available": prices_df is not None and not prices_df.is_empty(),
    }


def get_filing_lineage(
    pinned: ParquetRepository,
    *,
    issuer_id: str,
    statement_scope: str,
    as_of: date,
    connection: duckdb.DuckDBPyConnection | None = None,
) -> dict[str, object]:
    """T6: Filing lineage (`filing_id`, `published_at`, `audit_status`, `audit_opinion`)."""
    manifest = read_optional_table(
        pinned,
        FILINGS_MANIFEST_TABLE,
        columns=(
            "filing_id",
            "statement_type",
            "statement_scope",
            "period_type",
            "period_end_date",
            "published_at",
            "published_at_basis",
            "effective_available_at",
            "audit_status",
            "audit_opinion",
            "source_provider",
            "revision_no",
        ),
        filters={"issuer_id": issuer_id, "statement_scope": statement_scope},
        connection=connection,
    )
    filings: list[dict[str, object]] = []
    if not manifest.is_empty() and "period_end_date" in manifest.columns:
        pit = manifest.filter(
            pl.col("period_end_date").is_not_null()
            & (pl.col("period_end_date") <= as_of)
        ).sort(["period_end_date", "revision_no"], descending=[True, True])
        filings = [
            {k: json_safe(v) for k, v in r.items()} for r in pit.head(16).to_dicts()
        ]

    qs = read_optional_table(
        pinned,
        QUALITY_SUMMARY_TABLE,
        columns=(
            "period_end_date",
            "taxonomy_version",
            "quality_status",
            "warning_codes",
            "filing_ids",
        ),
        filters={"issuer_id": issuer_id, "statement_scope": statement_scope},
        connection=connection,
    )
    quality: list[dict[str, object]] = []
    if not qs.is_empty() and "period_end_date" in qs.columns:
        pit_qs = qs.filter(
            pl.col("period_end_date").is_not_null()
            & (pl.col("period_end_date") <= as_of)
        ).sort("period_end_date", descending=True)
        quality = [
            {k: json_safe(v) for k, v in r.items()} for r in pit_qs.head(8).to_dicts()
        ]
    return {"filings": filings, "quality_summary": quality}


async def _timed_cursor_call(
    step_index: int,
    tool_name: str,
    tool_args: dict[str, object],
    duckdb_conn: duckdb.DuckDBPyConnection | None,
    fn: Callable[[duckdb.DuckDBPyConnection | None], _T],
) -> tuple[_T, dict[str, object]]:
    def _runner() -> _T:
        cur = duckdb_conn.cursor() if duckdb_conn is not None else None
        try:
            return fn(cur)
        finally:
            if cur is not None:
                cur.close()

    t0 = time.perf_counter()
    result = await asyncio.to_thread(_runner)
    elapsed_ms = int((time.perf_counter() - t0) * 1000)
    summary_src = result[0] if (isinstance(result, tuple) and result) else result
    summary = (
        {"keys": sorted(str(k) for k in summary_src.keys())[:10]}
        if isinstance(summary_src, Mapping)
        else {}
    )
    return result, {
        "step_index": step_index,
        "node_name": "pin_and_gather_node",
        "tool_name": tool_name,
        "tool_args_json": json_safe(tool_args),
        "result_sha256": sha256_json(result),
        "result_summary_json": summary,
        "latency_ms": elapsed_ms,
    }


async def gather_all_structured_tools(
    repository: ParquetRepository,
    *,
    ticker: str,
    snapshot_id: str | None,
    as_of: date,
    port_data_root: Path | None = None,
    duckdb_conn: duckdb.DuckDBPyConnection | None = None,
) -> tuple[dict[str, object], list[dict[str, object]]]:
    """Execute T1..T6 deterministically over a fail-closed pinned snapshot."""
    clean_ticker = ticker.strip().upper()
    pin_cur = duckdb_conn.cursor() if duckdb_conn is not None else None
    try:
        pinned, resolved_snap_id = pin_repository_fail_closed(
            repository, snapshot_id, connection=pin_cur
        )
    finally:
        if pin_cur is not None:
            pin_cur.close()
    if getattr(pinned, "_session_connection", None) is pin_cur:
        pinned._session_connection = None

    service = DashboardQueryService(pinned)
    t1_res, step1 = await _timed_cursor_call(
        1,
        "get_forensic_dossier",
        {
            "ticker": clean_ticker,
            "as_of": as_of.isoformat(),
            "snapshot_id": resolved_snap_id,
        },
        duckdb_conn,
        lambda cur: get_forensic_dossier(
            pinned, ticker=clean_ticker, as_of=as_of, connection=cur
        ),
    )
    issuer_info = t1_res["issuer"]
    assert isinstance(issuer_info, Mapping)
    issuer_id = str(issuer_info["issuer_id"])
    scope = str(t1_res.get("statement_scope") or "CONSOLIDATED")
    period_type = str(t1_res.get("period_type") or "QUARTER")
    raw_rfs = t1_res.get("red_flags")
    has_rf03 = isinstance(raw_rfs, list) and any(
        isinstance(item, Mapping) and str(item.get("flag_code", "")).startswith("RF_03")
        for item in raw_rfs
    )

    (
        (t2_res, step2),
        (t3_res, step3),
        (t4_res, step4),
        ((t5_res, stress_inputs), step5),
        (t6_res, step6),
    ) = await asyncio.gather(
        _timed_cursor_call(
            2,
            "check_tt99_reclassification",
            {"issuer_id": issuer_id},
            duckdb_conn,
            lambda cur: check_tt99_reclassification(
                pinned,
                issuer_id=issuer_id,
                statement_scope=scope,
                as_of=as_of,
                has_rf03=has_rf03,
                connection=cur,
            ),
        ),
        _timed_cursor_call(
            3,
            "get_ml_shap_and_anomaly",
            {"ticker": clean_ticker},
            duckdb_conn,
            lambda cur: get_ml_shap_and_anomaly(
                pinned,
                ticker=clean_ticker,
                issuer_id=issuer_id,
                statement_scope=scope,
                period_type=period_type,
                as_of=as_of,
                connection=cur,
            ),
        ),
        _timed_cursor_call(
            4,
            "get_disclosure_timeline",
            {"ticker": clean_ticker},
            duckdb_conn,
            lambda cur: get_disclosure_timeline(
                service,
                pinned,
                ticker=clean_ticker,
                issuer_id=issuer_id,
                as_of=as_of,
                port_data_root=port_data_root,
                connection=cur,
            ),
        ),
        _timed_cursor_call(
            5,
            "run_reverse_stress_probe",
            {"ticker": clean_ticker},
            duckdb_conn,
            lambda cur: run_reverse_stress_probe(
                service,
                pinned,
                issuer_id=issuer_id,
                ticker=clean_ticker,
                statement_scope=scope,
                period_type=period_type,
                as_of=as_of,
                port_data_root=port_data_root,
                connection=cur,
            ),
        ),
        _timed_cursor_call(
            6,
            "get_filing_lineage",
            {"issuer_id": issuer_id},
            duckdb_conn,
            lambda cur: get_filing_lineage(
                pinned,
                issuer_id=issuer_id,
                statement_scope=scope,
                as_of=as_of,
                connection=cur,
            ),
        ),
    )

    all_filing_ids: list[str] = []
    for cand in (
        as_str_list(t1_res.get("source_filing_ids")),
        as_str_list(t2_res.get("filing_ids")),
        [t3_res.get("filing_id")],
    ):
        for item in cand:
            if isinstance(item, str) and item and item not in all_filing_ids:
                all_filing_ids.append(item)
    if isinstance(t6_filings := t6_res.get("filings"), list):
        for frow in t6_filings:
            if (
                isinstance(frow, Mapping)
                and isinstance(fid := frow.get("filing_id"), str)
                and fid
                and fid not in all_filing_ids
            ):
                all_filing_ids.append(fid)

    disclosure_dates: list[str] = []
    for key in ("leading_events", "regulatory_events"):
        if isinstance(ev_list := t4_res.get(key), list):
            for ev in ev_list:
                if (
                    isinstance(ev, Mapping)
                    and isinstance(ed := ev.get("event_date"), str)
                    and ed
                    and ed not in disclosure_dates
                ):
                    disclosure_dates.append(ed)

    mandatory_abstentions: list[str] = []
    if t5_res.get("fx_depreciation_pct_status") == "ABSTAIN: NOT_DISCLOSED":
        mandatory_abstentions.append("fx_debt_exposure")
    if not t4_res.get("corporate_bond_signals_available"):
        mandatory_abstentions.append("corporate_bond_signals")
    if not t4_res.get("merton_dtd_available"):
        mandatory_abstentions.append("merton_dtd")

    ledger: dict[str, object] = {
        "ticker": clean_ticker,
        "issuer_id": issuer_id,
        "company_name_vn": issuer_info.get("company_name_vn"),
        "accounting_regime": issuer_info.get("accounting_regime"),
        "snapshot_id": resolved_snap_id,
        "as_of_date": as_of.isoformat(),
        "tools": {
            "T1": t1_res,
            "T2": t2_res,
            "T3": t3_res,
            "T4": t4_res,
            "T5": t5_res,
            "T6": t6_res,
        },
        "stress_inputs": stress_inputs,
        "metrics": build_evidence_metric_index(t1_res, t2_res, t3_res, t5_res),
        "filing_ids": all_filing_ids,
        "disclosure_dates": disclosure_dates,
        "pdf_pages": {},
        "mandatory_abstentions": mandatory_abstentions,
    }
    return ledger, [step1, step2, step3, step4, step5, step6]


__all__ = [
    "SnapshotExpiredError",
    "check_tt99_reclassification",
    "gather_all_structured_tools",
    "get_disclosure_timeline",
    "get_filing_lineage",
    "get_forensic_dossier",
    "get_ml_shap_and_anomaly",
    "pin_repository_fail_closed",
    "run_in_memory_stress",
    "run_reverse_stress_probe",
]
