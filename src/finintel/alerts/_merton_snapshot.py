"""Bounded PIT Merton Distance-to-Default derivation when ``merton_dtd.parquet`` is absent."""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path
from typing import Any

import duckdb
import polars as pl

from finintel.analytics.merton_dtd import compute_merton_dtd_series
from finintel.storage.schemas import MARKET_PRICES_SCHEMA

MERTON_SNAPSHOT_SCHEMA = pl.Schema(
    {
        "issuer_id": pl.String,
        "trade_date": pl.Date,
        "merton_dtd": pl.Float64,
        "dtd_flag": pl.String,
    }
)

_BS_METRIC_IDS: tuple[str, ...] = (
    "BS_TOTAL_ASSETS",
    "BS_TOTAL_LIABILITIES",
    "BS_SHORT_TERM_BORROWINGS",
    "BS_LONG_TERM_BORROWINGS",
    "BS_CONVERTIBLE_BONDS",
    "BS_ORDINARY_SHARES_CAPITAL",
    "BS_TREASURY_SHARES",
)

_MARKET_PRICES_CANDIDATES: tuple[tuple[str, ...], ...] = (
    ("market_prices", "market_prices.parquet"),
    ("curated", "market_prices.parquet"),
    ("market_prices.parquet",),
)


def _resolve_market_prices_path(data_root: Path) -> Path | None:
    for parts in _MARKET_PRICES_CANDIDATES:
        candidate = data_root.joinpath(*parts)
        if candidate.is_file():
            return candidate
    return None


def _infer_snapshot_as_of(
    snapshot_dir: Path | None,
    facts_df: pl.DataFrame | None,
    explicit_as_of: date | None,
) -> date | None:
    if explicit_as_of is not None:
        return explicit_as_of
    if snapshot_dir is not None:
        for meta_name in ("_snapshot_meta.json", "snapshot_metadata.json"):
            meta_file = snapshot_dir / meta_name
            if meta_file.is_file():
                try:
                    import json

                    raw = json.loads(meta_file.read_text(encoding="utf-8"))
                    pub = raw.get("published_at") or raw.get("as_of_date")
                    if isinstance(pub, str) and len(pub) >= 10:
                        return date.fromisoformat(pub[:10])
                except (OSError, ValueError):
                    pass
    if facts_df is not None and not facts_df.is_empty():
        for col in ("effective_available_at", "published_at", "available_at"):
            if col in facts_df.columns:
                max_val = facts_df[col].cast(pl.Date).max()
                if isinstance(max_val, date):
                    return max_val
    return None


def _load_bounded_market_prices(
    mp_path: Path,
    *,
    issuer_ids: list[str],
    as_of: date | None,
) -> pl.DataFrame:
    if not issuer_ids:
        return pl.DataFrame(schema=MARKET_PRICES_SCHEMA)
    resolved_mp = str(mp_path.resolve())
    with duckdb.connect(":memory:") as con:
        con.execute("SET memory_limit = '200MB';")
        con.execute("SET threads = 1;")
        upper_d: date | None
        if as_of is not None:
            upper_d = as_of
        else:
            max_row = con.execute(
                "SELECT MAX(CAST(trade_date AS DATE)) FROM read_parquet(?)",
                [resolved_mp],
            ).fetchone()
            upper_d = max_row[0] if max_row and isinstance(max_row[0], date) else None
        if upper_d is None:
            return pl.DataFrame(schema=MARKET_PRICES_SCHEMA)
        lower_d = upper_d - timedelta(days=430)
        desc_rows = con.execute(
            "DESCRIBE SELECT * FROM read_parquet(?)", [resolved_mp]
        ).fetchall()
        avail = {str(r[0]) for r in desc_rows}
        needed = {"issuer_id", "ticker", "trade_date", "close_raw", "volume"}
        if not needed.issubset(avail):
            return pl.DataFrame(schema=MARKET_PRICES_SCHEMA)
        close_adj_expr = (
            'CAST("close_adj" AS DOUBLE) AS close_adj'
            if "close_adj" in avail
            else (
                'CAST("adj_close" AS DOUBLE) AS close_adj'
                if "adj_close" in avail
                else 'CAST("close_raw" AS DOUBLE) AS close_adj'
            )
        )
        shares_expr = (
            'CAST("shares_outstanding_market" AS DOUBLE) AS shares_outstanding_market'
            if "shares_outstanding_market" in avail
            else (
                'CAST("shares_outstanding" AS DOUBLE) AS shares_outstanding_market'
                if "shares_outstanding" in avail
                else "CAST(NULL AS DOUBLE) AS shares_outstanding_market"
            )
        )
        src_expr = (
            "COALESCE(CAST(\"source_provider\" AS VARCHAR), 'snapshot') AS source_provider"
            if "source_provider" in avail
            else "'snapshot' AS source_provider"
        )
        raw_df = con.execute(
            f"""
            SELECT
                CAST("issuer_id" AS VARCHAR) AS issuer_id,
                CAST("ticker" AS VARCHAR) AS ticker,
                CAST("trade_date" AS DATE) AS trade_date,
                CAST("close_raw" AS DOUBLE) AS close_raw,
                {close_adj_expr},
                CAST("volume" AS DOUBLE) AS volume,
                {shares_expr},
                {src_expr}
            FROM read_parquet(?)
            WHERE CAST("trade_date" AS DATE) >= ?
              AND CAST("trade_date" AS DATE) <= ?
            """,
            [resolved_mp, lower_d, upper_d],
        ).pl()
    if raw_df.is_empty():
        return pl.DataFrame(schema=MARKET_PRICES_SCHEMA)
    return raw_df.filter(pl.col("issuer_id").is_in(issuer_ids))


def _load_snapshot_bs_facts(
    *,
    facts_df: pl.DataFrame | None,
    snapshot_dir: Path | None,
    ducklake_con: duckdb.DuckDBPyConnection | None = None,
    catalog_alias: str | None = None,
    ducklake_version: int | None = None,
) -> pl.DataFrame | None:
    if facts_df is not None:
        return facts_df
    if snapshot_dir is not None:
        for fname in ("latest_facts.parquet", "financial_facts.parquet"):
            fpath = snapshot_dir / fname
            if fpath.is_file():
                with duckdb.connect(":memory:") as con:
                    placeholders = ", ".join("?" for _ in _BS_METRIC_IDS)
                    return con.execute(
                        f"""
                        SELECT *
                        FROM read_parquet(?)
                        WHERE statement_scope = 'CONSOLIDATED'
                          AND metric_id IN ({placeholders})
                        """,
                        [str(fpath.resolve()), *_BS_METRIC_IDS],
                    ).pl()
        ratios_path = snapshot_dir / "financial_ratios.parquet"
        if ratios_path.is_file():
            return pl.read_parquet(ratios_path)
    if (
        ducklake_con is not None
        and catalog_alias is not None
        and ducklake_version is not None
    ):
        for tname in ("latest_facts", "financial_facts"):
            try:
                placeholders = ", ".join("?" for _ in _BS_METRIC_IDS)
                return ducklake_con.execute(
                    f"""
                    SELECT *
                    FROM "{catalog_alias}"."{tname}" AT (VERSION => {int(ducklake_version)})
                    WHERE statement_scope = 'CONSOLIDATED'
                      AND metric_id IN ({placeholders})
                    """,
                    list(_BS_METRIC_IDS),
                ).pl()
            except duckdb.Error:
                continue
    return None


def derive_snapshot_merton_dtd_frame(
    *,
    data_root: Path,
    issuers_df: pl.DataFrame | None,
    facts_df: pl.DataFrame | None = None,
    snapshot_dir: Path | None = None,
    as_of: date | None = None,
    ducklake_con: Any | None = None,
    catalog_alias: str | None = None,
    ducklake_version: int | None = None,
) -> pl.DataFrame:
    """Derive ``('issuer_id', 'trade_date', 'merton_dtd', 'dtd_flag')`` via ``compute_merton_dtd_series``."""
    if (
        issuers_df is None
        or issuers_df.is_empty()
        or "issuer_id" not in issuers_df.columns
    ):
        return pl.DataFrame(schema=MERTON_SNAPSHOT_SCHEMA)
    mp_path = _resolve_market_prices_path(data_root)
    if mp_path is None:
        return pl.DataFrame(schema=MERTON_SNAPSHOT_SCHEMA)

    bs_facts = _load_snapshot_bs_facts(
        facts_df=facts_df,
        snapshot_dir=snapshot_dir,
        ducklake_con=ducklake_con,
        catalog_alias=catalog_alias,
        ducklake_version=ducklake_version,
    )
    if bs_facts is None or bs_facts.is_empty():
        return pl.DataFrame(schema=MERTON_SNAPSHOT_SCHEMA)

    eff_as_of = _infer_snapshot_as_of(snapshot_dir, None, as_of)
    issuer_ids = [
        str(x)
        for x in issuers_df["issuer_id"].drop_nulls().unique().to_list()
        if str(x).strip()
    ]
    prices_df = _load_bounded_market_prices(
        mp_path, issuer_ids=issuer_ids, as_of=eff_as_of
    )
    if prices_df.is_empty():
        return pl.DataFrame(schema=MERTON_SNAPSHOT_SCHEMA)

    series = compute_merton_dtd_series(
        prices_df,
        bs_facts,
        statement_scope="CONSOLIDATED",
        as_of=eff_as_of,
    )
    if series.is_empty():
        return pl.DataFrame(schema=MERTON_SNAPSHOT_SCHEMA)

    return (
        series.select(
            pl.col("issuer_id").cast(pl.String),
            pl.col("trade_date").cast(pl.Date),
            pl.col("merton_dtd").cast(pl.Float64),
            pl.col("dtd_flag").cast(pl.String),
        )
        .sort(["issuer_id", "trade_date"])
        .unique(subset=["issuer_id"], keep="last", maintain_order=True)
    )


__all__ = ["MERTON_SNAPSHOT_SCHEMA", "derive_snapshot_merton_dtd_frame"]
