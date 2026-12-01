"""Unit and integration tests for UI-05a: GET /api/v1/screener/export."""

from __future__ import annotations

import csv
import io
from datetime import date
from pathlib import Path

import polars as pl
import pytest

pytest.importorskip("fastapi")

from tests.live_http import live_api  # noqa: E402

from finintel.pipeline.state_store import StateStore  # noqa: E402
from finintel.serving.api import _sanitize_csv_cell  # noqa: E402
from finintel.storage.schemas import (
    ML_SCORES_SCHEMA,
    ML_SCORES_TABLE,
    RATIOS_TABLE,
)


def _build_screener_export_fixture(
    tmp_path: Path, *, issuer_count: int = 240
) -> tuple[Path, str]:
    from uuid import uuid4
    from finintel.analytics.tables import build_analytics_tables
    from finintel.analytics.intermediates import prepare_periods
    from finintel.analytics.ratios import calculate_ratios
    from finintel.ml.classical_scores import add_classical_scores
    from finintel.ml.supervised.train import score_distress_model
    from finintel.storage.ducklake_store import DuckLakeStore
    from finintel.storage.schemas import ML_SCORES_KEY
    from tests.real_financial import AS_OF, SOURCE
    from tests.unit.test_ml_phase3_contracts import _real_training

    issuers = pl.read_parquet(SOURCE / "curated/issuers.parquet").filter(
        pl.col("accounting_regime") == "CORPORATE"
    )
    original = (
        pl.scan_parquet(
            SOURCE / "curated/financial_facts/ml03b_full/financial_facts.parquet"
        )
        .filter(
            pl.col("issuer_id").is_in(issuers["issuer_id"].to_list())
            & pl.col("fiscal_year").is_between(2023, 2025)
        )
        .collect()
    )
    ratios = build_analytics_tables(original, issuers, as_of=AS_OF)[RATIOS_TABLE]
    candidates = ratios.filter(
        (pl.col("period_type") == "QUARTER")
        & (pl.col("statement_scope") == "CONSOLIDATED")
        & pl.col("available_at").is_not_null()
    )
    common = (
        candidates.group_by("period_end_date")
        .agg(pl.col("issuer_id").n_unique().alias("count"))
        .filter(pl.col("count") >= issuer_count)["period_end_date"]
        .max()
    )
    assert isinstance(common, date)
    ids = (
        candidates.filter(pl.col("period_end_date") == common)["issuer_id"]
        .unique()
        .sort()
        .head(issuer_count)
        .to_list()
    )
    assert len(ids) == issuer_count
    facts = original.filter(pl.col("issuer_id").is_in(ids))
    issuers = issuers.filter(pl.col("issuer_id").is_in(ids))
    analytics = build_analytics_tables(facts, issuers, as_of=AS_OF)
    classical = add_classical_scores(
        calculate_ratios(
            prepare_periods(facts, issuers, as_of=AS_OF, include_ml_inputs=True)
        )
    ).filter(
        (pl.col("period_type") == "QUARTER")
        & (pl.col("statement_scope") == "CONSOLIDATED")
        & (pl.col("period_end_date") == common)
    )
    predicted = score_distress_model(_real_training(), classical)
    predicted_names = set(predicted.columns) - set(ML_SCORES_KEY)
    joined = classical.join(
        predicted.rename({name: f"_pred_{name}" for name in predicted_names}),
        on=ML_SCORES_KEY,
        how="left",
    )
    public = joined.select(
        (
            pl.col(f"_pred_{name}")
            if name in predicted_names
            else pl.col(name)
            if name in joined.columns
            else pl.lit("OUT_OF_SAMPLE_LIVE")
            if name == "model_role"
            else pl.lit(None)
        )
        .cast(dtype)
        .alias(name)
        for name, dtype in ML_SCORES_SCHEMA.items()
    )
    root = tmp_path / "data"
    state = StateStore(data_root=root)
    state.initialize()
    snapshot_id = f"snap_export_{uuid4().hex}"
    state.start_run("real-export-publish", "CLI_MANUAL", {}, None)
    DuckLakeStore(
        data_path=root / "lakehouse/data", state_store=state
    ).publish_snapshot(
        snapshot_id,
        {
            "financial_facts.parquet": facts,
            "issuers.parquet": issuers,
            **analytics,
            ML_SCORES_TABLE: public,
        },
        run_id="real-export-publish",
    )
    return root, snapshot_id


def test_csv_serialization_sanitizes_attack_vectors_and_preserves_numbers() -> None:
    from finintel.serving._api_helpers import _dataframe_to_safe_csv_bytes

    vectors = [
        "=CMD|'/C calc'!A0",
        "+SUM(1,1)",
        "-cmd|'/C whoami'!A0",
        "@SUM(1+1)*cmd",
        '\t=HYPERLINK("http://evil")',
        "\r=1+1",
    ]
    # Serialization security vectors are text inputs, not financial DB fixtures.
    payload = _dataframe_to_safe_csv_bytes(
        pl.DataFrame({"name": vectors, "amount": [-15.4] * len(vectors)})
    )
    assert payload.startswith(b"\xef\xbb\xbf")
    serialized = list(csv.DictReader(io.StringIO(payload.decode("utf-8-sig"))))
    assert [row["name"] for row in serialized] == [f"'{value}" for value in vectors]
    assert [row["amount"] for row in serialized] == ["-15.4"] * len(vectors)


def _parse_csv_response(raw: bytes) -> tuple[list[str], list[dict[str, str]]]:
    assert raw.startswith(b"\xef\xbb\xbf")
    text = raw.decode("utf-8-sig")
    reader = csv.DictReader(io.StringIO(text))
    assert reader.fieldnames is not None
    rows = list(reader)
    return list(reader.fieldnames), rows


def test_sanitize_csv_cell_owasp_triggers_and_numeric_preservation() -> None:
    assert _sanitize_csv_cell("=SUM(1,1)") == "'=SUM(1,1)"
    assert _sanitize_csv_cell("+1+1") == "'+1+1"
    assert _sanitize_csv_cell("-cmd") == "'-cmd"
    assert _sanitize_csv_cell("@SUM(A1)") == "'@SUM(A1)"
    assert _sanitize_csv_cell("\t=1+1") == "'\t=1+1"
    assert _sanitize_csv_cell("\r=1+1") == "'\r=1+1"
    # Genuine numeric negative floats/ints MUST stay unprefixed
    assert _sanitize_csv_cell(-15.4) == -15.4
    assert _sanitize_csv_cell(-7) == -7
    assert _sanitize_csv_cell(float("nan")) == ""
    assert _sanitize_csv_cell(None) == ""
    assert _sanitize_csv_cell(date(2026, 9, 30)) == "2026-09-30"


def test_v1_screener_export_full_dataset_bom_headers_and_etag(
    tmp_path: Path,
) -> None:
    data_root, snapshot_id = _build_screener_export_fixture(tmp_path, issuer_count=240)

    with live_api(data_root) as client:
        # Paginated endpoint remains capped at limit=50 / max 200
        r_page = client.get("/api/v1/screener", params={"limit": 50})
        assert r_page.status_code == 200
        assert r_page.json()["total"] == 240
        assert len(r_page.json()["items"]) == 50

        # Export endpoint returns 100% of filtered rows (> 100 and > 200)
        r_exp = client.get("/api/v1/screener/export")
        assert r_exp.status_code == 200
        assert r_exp.headers["content-type"].startswith("text/csv; charset=utf-8")
        assert (
            r_exp.headers["content-disposition"]
            == 'attachment; filename="finintel-screener.csv"'
        )
        assert r_exp.headers.get("X-Snapshot-ID") == snapshot_id
        etag = r_exp.headers.get("ETag")
        assert etag is not None

        fieldnames, rows = _parse_csv_response(r_exp.content)
        assert len(rows) == 240
        assert "ticker" in fieldnames
        assert "risk_tier" in fieldnames
        assert "calibrated_distress_prob" in fieldnames
        assert "roe_total" in fieldnames

        # ETag 304 support
        r_304 = client.get("/api/v1/screener/export", headers={"If-None-Match": etag})
        assert r_304.status_code == 304


def test_v1_screener_export_filter_sort_parity_and_formula_injection(
    tmp_path: Path,
) -> None:
    data_root, _ = _build_screener_export_fixture(tmp_path, issuer_count=160)

    with live_api(data_root) as client:
        # 1. Verify OWASP sanitization & negative numeric preservation on full export
        r_all = client.get(
            "/api/v1/screener/export",
            params={"sort_by": "ticker", "sort_dir": "asc"},
        )
        assert r_all.status_code == 200
        _, rows_all = _parse_csv_response(r_all.content)
        assert len(rows_all) == 160
        by_ticker = {r["ticker"]: r for r in rows_all}

        # Formula attack vectors are exercised by the pure sanitizer test above.
        # Preserve original company names and actual negative financial numbers here.
        numeric_columns = ("roe_total", "altman_z_double_prime", "ebit_margin")
        negatives = [
            (row, name)
            for row in rows_all
            for name in numeric_columns
            if row[name] and float(row[name]) < 0
        ]
        assert negatives
        assert all(not row[name].startswith("'") for row, name in negatives)
        assert len(by_ticker) == 160

        # 2. Verify exact filter & sort parity with /api/v1/screener
        filter_cases: list[dict[str, str | int]] = [
            {"risk_tier": "R4", "sort_by": "roe_total", "sort_dir": "asc"},
            {
                "altman_zone": "DISTRESS_ZONE",
                "beneish_flag": "HIGH_MANIPULATION_RISK_SCREEN",
                "min_f_score": 3,
                "max_red_flags": 2,
                "icb_code_level2": "9500",
                "sort_by": "calibrated_distress_prob",
                "sort_dir": "desc",
            },
            {"q": rows_all[0]["ticker"], "sort_by": "ticker", "sort_dir": "desc"},
        ]
        for params in filter_cases:
            r_json = client.get("/api/v1/screener", params={**params, "limit": 200})
            r_csv = client.get("/api/v1/screener/export", params=params)
            assert r_json.status_code == 200
            assert r_csv.status_code == 200
            json_tickers = [item["ticker"] for item in r_json.json()["items"]]
            _, csv_rows = _parse_csv_response(r_csv.content)
            csv_tickers = [row["ticker"] for row in csv_rows]
            assert csv_tickers == json_tickers
            assert len(csv_tickers) == r_json.json()["total"]
