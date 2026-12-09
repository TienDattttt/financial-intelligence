"""Isolated ANNUAL-685 scoring & artifact assembly for annual-only corporate issuers (A9)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any

import polars as pl

from finintel.analytics.intermediates import prepare_periods
from finintel.analytics.ratios import calculate_ratios
from finintel.exceptions import ContractViolationError
from finintel.ml.classical_scores import add_classical_scores
from finintel.ml.supervised.annual_model import (
    ANNUAL_SECTOR_ADJUSTED_FEATURES,
    build_annual_pit_splits,
    evaluate_annual_walk_forward,
    identify_annual_only_issuers,
)
from finintel.ml.supervised.explain import explain_distress
from finintel.ml.supervised.target import attach_active_regulatory_distress
from finintel.ml.supervised.temporal_split import (
    attach_pit_sector_z_features,
    resolve_peer_standardization_mode,
)
from finintel.ml.supervised.train import (
    resolve_git_commit_sha,
    score_distress_model,
    train_distress_model,
)
from finintel.ml.unsupervised import FinancialArchetypes
from finintel.storage.schemas import (
    ML_SCORES_KEY,
    ML_SCORES_SCHEMA,
    ML_SCORES_TABLE,
    canonicalize_financial_facts,
    validate_analytics_table,
)


@dataclass(frozen=True)
class AnnualTrackArtifacts:
    """Validated ANNUAL-685 scores for annual-only issuers, walk-forward report & manifest."""

    annual_only_issuer_ids: tuple[str, ...]
    scores_table: pl.DataFrame
    walk_forward_report: dict[str, Any]
    run_manifest: dict[str, Any]


def build_annual_only_ml_artifacts(
    facts: pl.DataFrame,
    issuers: pl.DataFrame,
    regulatory_events: pl.DataFrame,
    *,
    as_of: date,
    test_year: int | None = None,
    test_years: Sequence[int] = (2021, 2022, 2023, 2024, 2025),
    features: Sequence[str] = ANNUAL_SECTOR_ADJUSTED_FEATURES,
    require_exact_filing: bool = True,
    statement_scope: str = "CONSOLIDATED",
    taxonomy_version: str | None = "VAS_TT200_2014",
    scored_taxonomies: Sequence[str] = ("VAS_TT200_2014", "VAS_TT99_2025"),
    min_unique_positive_issuers: int = 3,
    walk_forward_n_bootstrap: int = 200,
    statutory_delay_days: int = 0,
    run_id: str | None = None,
) -> AnnualTrackArtifacts:
    """Train and score the isolated ANNUAL-685 model strictly on annual-only corporate issuers."""
    if type(as_of) is not date:
        raise ContractViolationError(
            "build_annual_only_ml_artifacts requires as_of as datetime.date."
        )

    selected_features = tuple(str(f) for f in features)
    annual_only_ids = tuple(
        sorted(
            identify_annual_only_issuers(
                facts,
                issuers,
                as_of=as_of,
                statement_scope=statement_scope,
                taxonomy_version=None,
                statutory_delay_days=statutory_delay_days,
            )
        )
    )
    effective_test_year = (
        int(test_year) if test_year is not None else max(2020, as_of.year - 1)
    )
    wf_years = sorted(
        {
            *(int(y) for y in test_years if date(int(y), 1, 1) <= as_of),
            effective_test_year,
        }
    )
    wf_report = evaluate_annual_walk_forward(
        facts,
        issuers,
        regulatory_events,
        test_years=wf_years,
        as_of=as_of,
        features=selected_features,
        require_exact_filing=require_exact_filing,
        statement_scope=statement_scope,
        taxonomy_version=taxonomy_version,
        min_unique_positive_issuers=min_unique_positive_issuers,
        n_bootstrap=walk_forward_n_bootstrap,
        strict_years=False,
        statutory_delay_days=statutory_delay_days,
    )

    splits = build_annual_pit_splits(
        facts,
        issuers,
        regulatory_events,
        test_years=(effective_test_year,),
        as_of=as_of,
        require_exact_filing=require_exact_filing,
        statement_scope=statement_scope,
        taxonomy_version=taxonomy_version,
        statutory_delay_days=statutory_delay_days,
    )[effective_test_year]
    train_fold = splits["train"]
    peer_mode = resolve_peer_standardization_mode(train_fold, None)
    training = train_distress_model(
        train_fold,
        validation=None,
        features=selected_features,
        min_unique_positive_issuers=min_unique_positive_issuers,
    )
    archetypes = FinancialArchetypes().fit(train_fold)

    resolved_run_id = (
        run_id.strip()
        if isinstance(run_id, str) and run_id.strip()
        else f"annual685_{as_of.strftime('%Y%m%d')}"
    )

    if not annual_only_ids:
        empty_scores = pl.DataFrame(schema=ML_SCORES_SCHEMA)
    else:
        canonical_facts = canonicalize_financial_facts(facts).filter(
            pl.col("period_type") == "ANNUAL"
        )
        periods_as_of = prepare_periods(
            canonical_facts,
            issuers,
            as_of=as_of,
            include_ml_inputs=True,
            statutory_delay_days=statutory_delay_days,
            _precanonicalized=True,
        )
        classical_annual = add_classical_scores(calculate_ratios(periods_as_of)).filter(
            (pl.col("accounting_regime") == "CORPORATE")
            & (pl.col("period_type") == "ANNUAL")
            & (pl.col("statement_scope") == statement_scope)
            & pl.col("taxonomy_version").is_in(list(scored_taxonomies))
        )
        with_z = attach_pit_sector_z_features(classical_annual, mode=peer_mode)
        ao_base = with_z.filter(pl.col("issuer_id").is_in(list(annual_only_ids)))
        if require_exact_filing and "_exact_filing_basis" in ao_base.columns:
            ao_eligible = ao_base.filter(
                pl.col("_exact_filing_basis").is_not_null()
                & pl.col("_exact_filing_basis")
            )
        else:
            ao_eligible = ao_base

        if ao_eligible.is_empty():
            empty_scores = pl.DataFrame(schema=ML_SCORES_SCHEMA)
        else:
            test_cutoff = date(effective_test_year, 1, 1)
            roles = [
                "OUT_OF_SAMPLE_SCREENING"
                if (avail is not None and avail >= test_cutoff)
                else "IN_SAMPLE_REFERENCE"
                for avail in ao_eligible["_period_available_at"].to_list()
            ]
            unsupervised_out = archetypes.transform(ao_eligible)
            supervised_out = score_distress_model(
                training, ao_eligible, model_role=roles
            ).rename({"model_role": "_supervised_model_role"})
            shap_out = explain_distress(
                training, ao_eligible, peer_standardization_mode=peer_mode
            )
            ao_flagged = attach_active_regulatory_distress(
                ao_eligible, regulatory_events, as_of=as_of
            )
            join_keys = list(ML_SCORES_KEY)
            empty_scores = (
                ao_flagged.join(
                    unsupervised_out, on=join_keys, how="left", validate="1:1"
                )
                .join(supervised_out, on=join_keys, how="left", validate="1:1")
                .join(shap_out, on=join_keys, how="left", validate="1:1")
                .with_columns(
                    pl.coalesce("_supervised_model_role", "model_role").alias(
                        "model_role"
                    ),
                    pl.lit(resolved_run_id, dtype=pl.String).alias("run_id"),
                )
                .select(
                    *(
                        pl.col(name).cast(dtype, strict=True).alias(name)
                        for name, dtype in ML_SCORES_SCHEMA.items()
                    )
                )
                .sort(join_keys)
            )
            validate_analytics_table(ML_SCORES_TABLE, empty_scores)

    manifest: dict[str, Any] = {
        "generated_at": datetime.now(UTC).isoformat(),
        "code_commit_sha": resolve_git_commit_sha(),
        "model_track": "ANNUAL-685",
        "as_of": as_of.isoformat(),
        "test_year": effective_test_year,
        "scored_period_types": ["ANNUAL"],
        "annual_only_issuer_count": len(annual_only_ids),
        "scored_rows": empty_scores.height,
        "selected_features": list(selected_features),
        "peer_standardization_mode": peer_mode,
        "run_id": resolved_run_id,
    }
    return AnnualTrackArtifacts(
        annual_only_issuer_ids=annual_only_ids,
        scores_table=empty_scores,
        walk_forward_report=wf_report,
        run_manifest=manifest,
    )


__all__ = [
    "AnnualTrackArtifacts",
    "build_annual_only_ml_artifacts",
]
