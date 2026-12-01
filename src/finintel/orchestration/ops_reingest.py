"""Turn approved, immutable Ops corrections into idempotent provider refetch runs."""

from __future__ import annotations

import dagster as dg

from finintel.auth._pg_store import resolve_app_pg_dsn
from finintel.ops._pg_store import PostgresOpsQaStore
from finintel.orchestration.assets import (
    FhscIngestConfig,
    fhsc_ingestion_job,
    raw_fhsc_filings,
)
from finintel.orchestration.orphan_pipelines import (
    issuer_lifecycle_sync_sensor as issuer_lifecycle_sync_sensor,
)
from finintel.orchestration.partitions import CORPORATE_TICKERS_PARTITION_NAME
from finintel.orchestration.resources import StateStoreResource

SUBMISSION_TAG = "finintel/ops_revision_submission"


@dg.sensor(
    job=fhsc_ingestion_job,
    minimum_interval_seconds=60,
    default_status=dg.DefaultSensorStatus.RUNNING,
)
def ops_approved_reingest_sensor(
    context: dg.SensorEvaluationContext,
    state: StateStoreResource,
) -> dg.SkipReason | list[dg.RunRequest]:
    """Refetch the approved filing's registered ticker and provider fiscal period."""
    dsn = resolve_app_pg_dsn()
    if dsn is None:
        return dg.SkipReason("Ops reingest needs FININTEL_APP_PG_DSN.")
    store = PostgresOpsQaStore(dsn)
    ledger = state.get_store()
    partitions = set(
        context.instance.get_dynamic_partitions(CORPORATE_TICKERS_PARTITION_NAME)
    )
    requests: list[dg.RunRequest] = []
    for ticket in store.pending_approved_reingests():
        revision = ticket.revisions[-1]
        submission = str(revision.submission_id)
        runs = context.instance.get_runs(
            filters=dg.RunsFilter(
                job_name=fhsc_ingestion_job.name, tags={SUBMISSION_TAG: submission}
            ),
            limit=1,
        )
        if runs:
            run = runs[0]
            if run.status == dg.DagsterRunStatus.SUCCESS:
                events = context.instance.get_records_for_run(
                    run.run_id, of_type=dg.DagsterEventType.ASSET_MATERIALIZATION
                ).records
                raw = next(
                    (
                        e.asset_materialization
                        for e in events
                        if e.asset_key == raw_fhsc_filings.key
                        and e.partition_key == ticket.ticker
                        and e.asset_materialization is not None
                        and "status" in e.asset_materialization.metadata
                    ),
                    None,
                )
                status = raw.metadata.get("status") if raw is not None else None
                if (
                    not isinstance(status, dg.TextMetadataValue)
                    or status.value == "INCOMPLETE"
                ):
                    job_status = "REINGEST_FAILED"
                elif ledger.has_fhsc_successor_after(
                    ticket.filing_id, revision.submitted_at
                ):
                    job_status = "REFETCHED_SOURCE_CHANGED"
                else:
                    job_status = "REFETCHED_NO_CHANGE"
            elif run.status in {
                dg.DagsterRunStatus.FAILURE,
                dg.DagsterRunStatus.CANCELED,
            }:
                job_status = "REINGEST_FAILED"
            else:
                job_status = "TRIGGERED_DAGSTER"
            store.track_reingest_run(
                revision.submission_id, status=job_status, dagster_run_id=run.run_id
            )
            continue

        period = ledger.get_fhsc_filing_period(ticket.filing_id, ticket.ticker)
        if period is None or ticket.ticker not in partitions:
            store.track_reingest_run(
                revision.submission_id, status="NEEDS_MANUAL_SOURCE_REVIEW"
            )
            continue
        requests.append(
            dg.RunRequest(
                run_key=f"ops-revision:{submission}",
                partition_key=ticket.ticker,
                run_config=dg.RunConfig(
                    ops={
                        "raw_fhsc_filings": FhscIngestConfig(mode="sync", period=period)
                    }
                ),
                tags={
                    "finintel/trigger": "ops_approved_reingest_sensor",
                    SUBMISSION_TAG: submission,
                },
            )
        )
    return requests or dg.SkipReason(
        "No approved Ops revision currently needs a provider refetch."
    )
