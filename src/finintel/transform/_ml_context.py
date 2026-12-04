"""Point-in-time peer context shared by incremental ML feature construction.

Verified Sources:
    improve_ML_docs/01_SPEC_ML_IMPROVEMENT_V1.md (PIT cross-sectional features).
    docs/v2_specs/06_STREAM_A4_LAYER4B_ML_REMEDIATION_SECTOR_ADJ_AND_REGULATORY_TARGET.md.
"""

from datetime import date
from typing import Literal

import polars as pl

from finintel.storage.schemas import ML_SCORES_KEY


def _attach_pit_icb(
    ratios_df: pl.DataFrame, issuers: pl.DataFrame, *, as_of: date
) -> pl.DataFrame:
    """Attach PIT-visible ICB codes matching ``prepare_periods`` semantics."""
    classification_visible = (
        pl.col("industry_snapshot_date").cast(pl.Date) <= as_of
        if "industry_snapshot_date" in issuers.columns
        else pl.lit(True)
    )
    icb_lookup = issuers.select(
        pl.col("issuer_id").cast(pl.String),
        *(
            pl.when(classification_visible)
            .then(pl.col(name).cast(pl.String))
            .alias(name)
            if name in issuers.columns
            else pl.lit(None, dtype=pl.String).alias(name)
            for name in ("icb_code_level2", "icb_code_level3")
        ),
    )
    return ratios_df.join(icb_lookup, on="issuer_id", how="left", validate="m:1")


def _attach_cross_sectional_sector_z_for_subset(
    eligible_quarters: pl.DataFrame,
    *,
    financial_ratios: pl.DataFrame,
    issuers: pl.DataFrame,
    as_of: date,
    statement_scope: str,
    scored_taxonomies: tuple[str, ...],
    peer_standardization_mode: Literal["PIT_ICB", "PIT_REGIME_SYMMETRIC"],
) -> pl.DataFrame:
    """Attach cross-sectional ``sector_z_*`` features using full universe slices."""
    from finintel.ml.supervised.temporal_split import (
        SECTOR_RAW_TO_Z,
        attach_pit_sector_z_features,
    )

    z_cols = list(SECTOR_RAW_TO_Z.values())
    if eligible_quarters.is_empty():
        return eligible_quarters.with_columns(
            *(pl.lit(None, dtype=pl.Float64).alias(col) for col in z_cols)
        )

    slice_dates = eligible_quarters.select("period_end_date").unique()
    universe_slice = financial_ratios.filter(
        (pl.col("statement_scope") == statement_scope)
        & (pl.col("period_type") == "QUARTER")
        & pl.col("taxonomy_version").is_in(list(scored_taxonomies))
    ).join(slice_dates, on="period_end_date", how="semi")
    universe_slice = universe_slice.rename({"available_at": "_period_available_at"})
    universe_with_icb = _attach_pit_icb(universe_slice, issuers, as_of=as_of)
    universe_with_z = attach_pit_sector_z_features(
        universe_with_icb, mode=peer_standardization_mode
    )
    join_keys = list(ML_SCORES_KEY)
    z_lookup = universe_with_z.select(*join_keys, *z_cols).unique(subset=join_keys)
    base = eligible_quarters.drop(
        *(c for c in z_cols if c in eligible_quarters.columns)
    )
    return base.join(z_lookup, on=join_keys, how="left", validate="1:1")
