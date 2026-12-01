"""Six pipeline stages and real HTTP/cache reads over unchanged archived filings."""

from __future__ import annotations

import hashlib
import json
import os
import socket
import subprocess
import sys
import time
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import duckdb
import httpx
import polars as pl
import redis

from finintel.domain.schemas import (
    FilingMetadata,
    RawFiling,
    RawFilingBundle,
    RawPayload,
)
from finintel.ingestion.archive import RawArchive
from finintel.ingestion.hasher import canonical_content_sha256
from finintel.pipeline.analytics import AnalyticsHandler
from finintel.pipeline.normalize import NormalizeHandler
from finintel.pipeline.publish import PublishHandler
from finintel.pipeline.quality import QualityGate1Handler, QualityGate2Handler
from finintel.pipeline.runner import (
    Runner,
    RunRequest,
    RunResult,
    RunStatus,
    Stage,
    StepContext,
    StepOutcome,
)
from finintel.pipeline.state_store import StateStore
from finintel.serving.queries import ALL_RATIOS, DashboardQueryService
from finintel.storage.repository import ParquetRepository

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "data" / "universe_600_800"
CONFIG = ROOT / "config"


def _archived_bundles(
    ticker: str = "FPT", first_year: int = 2023, last_year: int = 2025
) -> list[RawFilingBundle]:
    """Reconstruct filing metadata from the published archive, verify original hashes."""
    facts = (
        pl.scan_parquet(
            SOURCE / "curated/financial_facts/ml03b_full/financial_facts.parquet"
        )
        .filter(
            (pl.col("issuer_id") == ticker)
            & pl.col("fiscal_year").is_between(first_year, last_year)
            & (pl.col("source_provider") == "fhsc")
        )
        .collect()
        .unique("filing_id")
    )
    manifest_path = max(
        (SOURCE / "lakehouse/data/main/filings_manifest").glob("*.parquet"),
        key=lambda path: path.stat().st_mtime,
    )
    manifest = pl.read_parquet(manifest_path)
    entries = facts.join(
        manifest.select("filing_id", "payload_file_sha256", "canonical_content_sha256"),
        on="filing_id",
        how="inner",
    ).to_dicts()
    assert entries, "Real financial archive is required; no generated-data fallback."
    return _bundles_from_entries(entries)


def _bundles_from_entries(entries: list[dict[str, object]]) -> list[RawFilingBundle]:
    metadata_keys = (
        "issuer_id",
        "ticker_at_filing",
        "statement_type",
        "statement_scope",
        "period_type",
        "fiscal_year",
        "fiscal_quarter",
        "fiscal_year_start_date",
        "period_start_date",
        "period_end_date",
        "published_at",
        "audit_status",
        "audit_opinion",
        "revision_reason",
    )
    bundles = []
    for entry in entries:
        digest = entry["payload_file_sha256"]
        assert isinstance(digest, str) and len(digest) == 64
        source_path = SOURCE / "raw/sha256" / digest[:2] / f"{digest}.json"
        content = source_path.read_bytes()
        assert hashlib.sha256(content).hexdigest() == digest
        rows = json.loads(content)["data"]
        index, raw = next(
            (index, row)
            for index, row in enumerate(rows)
            if row["year"] == entry["fiscal_year"]
            and row.get("quarter") == entry["fiscal_quarter"]
        )
        metrics = {
            key: value for key, value in raw.items() if key not in {"year", "quarter"}
        }
        metadata = FilingMetadata.from_mapping(
            {key: entry[key] for key in metadata_keys}
        )
        assert (
            canonical_content_sha256(
                metrics, metadata.statement_scope, metadata.period_end_date
            )
            == entry["canonical_content_sha256"]
        )
        payload = RawPayload(
            content,
            "json",
            "fhsc",
            "fhsc_archive_replay",
            "PROVIDER_RAW_JSON",
            datetime.now(UTC),
            {"source_archive": str(source_path), "original_payload_sha256": digest},
        )
        bundles.append(
            RawFilingBundle(payload, (RawFiling(metadata, metrics, f"/data/{index}"),))
        )
    return bundles


def _run_real_slice(
    tmp_path: Path, bundles: list[RawFilingBundle], tickers: tuple[str, ...] = ("FPT",)
) -> tuple[StateStore, RunResult]:
    """Use real financial bytes, real PostgreSQL/DuckLake, real TCP HTTP and Valkey."""
    data_root = tmp_path / "data"
    curated = data_root / "curated"
    curated.mkdir(parents=True, exist_ok=True)
    pl.read_parquet(SOURCE / "curated/issuers.parquet").filter(
        pl.col("ticker").is_in(tickers)
    ).write_parquet(curated / "issuers.parquet")
    state = StateStore(data_root=data_root)
    archive = RawArchive(data_root / "raw", state)

    def ingest(context: StepContext) -> StepOutcome:
        # Replay immutable provider bytes through the production CAS/manifest writer.
        # There is no HTTP transport substitute or financial-data generation here.
        for bundle in bundles:
            archive.store(bundle, run_id=context.run_id)
        return StepOutcome()

    normalize_handler = NormalizeHandler(state, CONFIG, {}, {})

    def normalize(context: StepContext) -> StepOutcome:
        # An offline Runner request needs the FHSC mapper for these archived bytes.
        return normalize_handler(
            replace(context, request=replace(context.request, source="fhsc"))
        )

    analytics = {"as_of": "2026-06-01"}
    storage = {"backend": "ducklake", "catalog": {"driver": "postgres"}}
    result = Runner(
        state,
        {
            Stage.INGEST: ingest,
            Stage.NORMALIZE: normalize,
            Stage.QUALITY_GATE_1: QualityGate1Handler(state, CONFIG, analytics, {}),
            Stage.ANALYTICS: AnalyticsHandler(state, CONFIG, analytics),
            Stage.QUALITY_GATE_2: QualityGate2Handler(state, CONFIG, analytics),
            Stage.PUBLISH: PublishHandler(
                state, CONFIG, analytics, storage_settings=storage
            ),
        },
        min_free_bytes=0,
    ).run(RunRequest(source="file"))
    return state, result


def test_full_end_to_end_6_stage_pipeline_and_lineage_traceability(
    tmp_path: Path,
) -> None:
    bundles = _archived_bundles()
    assert len(bundles) >= 30
    state, result = _run_real_slice(tmp_path, bundles)
    data_root = tmp_path / "data"
    assert result.status == RunStatus.SUCCEEDED
    assert result.run_id is not None
    steps = state.list_steps(result.run_id)
    assert len(steps) == 6
    assert {step["status"] for step in steps} == {"SUCCEEDED"}
    repo = ParquetRepository(data_root=data_root)
    assert repo.snapshot_id is not None
    assert repo.read_table("financial_facts").height > 0
    assert repo.read_table("financial_ratios").height > 0
    assert repo.read_table("filings_manifest").height >= 30
    manifest = {
        row["filing_id"]: row for row in repo.read_table("filings_manifest").to_dicts()
    }
    # Trace every published ratio using one pinned real DuckLake connection.
    with (
        duckdb.connect(":memory:") as connection,
        repo.snapshot_session(connection=connection) as pinned,
    ):
        service = DashboardQueryService(pinned)
        ratios = pinned.read_table("financial_ratios", connection=connection)
        for row in ratios.to_dicts():
            for ratio_name in ALL_RATIOS:
                card = service.get_ratio_lineage(
                    str(row["ticker"]),
                    statement_scope=str(row["statement_scope"]),
                    period_type=str(row["period_type"]),
                    period_end_date=row["period_end_date"],
                    ratio_name=ratio_name,
                    connection=connection,
                )
                assert card.orphan_filing_ids == ()
                assert card.anchor_filing_id in card.source_filing_ids
                assert card.formula
                assert set(card.source_filing_ids).issubset(manifest)
                if row[ratio_name] is not None:
                    assert card.numerator_components
                    assert card.denominator_components
                    for component in (
                        *card.numerator_components,
                        *card.denominator_components,
                    ):
                        assert component.filing_id in card.source_filing_ids
                        assert component.source_provider == "fhsc"
                        assert component.connector_name == "fhsc_archive_replay"
                        assert (
                            component.canonical_content_sha256
                            == manifest[component.filing_id]["canonical_content_sha256"]
                        )
                        assert len(component.canonical_content_sha256) == 64

    valkey_url = os.environ["FININTEL_VALKEY_URL"]
    cache = redis.Redis.from_url(valkey_url, decode_responses=True)
    assert cache.ping()
    with socket.socket() as bound:
        bound.bind(("127.0.0.1", 0))
        port = bound.getsockname()[1]
    # Prometheus selects its value implementation at import time. Isolate the
    # real server's environment before import rather than patching client objects.
    server_env = dict(os.environ)
    server_env.update(
        FININTEL_DATA_ROOT=str(data_root),
        FININTEL_STORAGE_BACKEND="ducklake",
        FININTEL_VALKEY_URL=valkey_url,
        FININTEL_METRICS_ENABLED="1",
        FININTEL_OTEL_ENABLED="0",
        PYTHONPATH=os.pathsep.join(
            filter(None, (str(ROOT / "src"), os.environ.get("PYTHONPATH")))
        ),
    )
    server_env.pop("PROMETHEUS_MULTIPROC_DIR", None)
    server_env.pop("prometheus_multiproc_dir", None)
    server_log = tmp_path / "serving.log"
    with server_log.open("w", encoding="utf-8") as output:
        server = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "finintel.serving.api:app",
                "--host",
                "127.0.0.1",
                "--port",
                str(port),
                "--log-level",
                "error",
            ],
            cwd=ROOT,
            env=server_env,
            stdout=output,
            stderr=subprocess.STDOUT,
        )
        try:
            with httpx.Client(
                base_url=f"http://127.0.0.1:{port}", timeout=20
            ) as client:
                deadline = time.monotonic() + 30
                while time.monotonic() < deadline and server.poll() is None:
                    try:
                        ready = client.get("/api/v1/health", timeout=1)
                        if ready.status_code == 200:
                            break
                    except httpx.TransportError:
                        pass
                    time.sleep(0.05)
                else:
                    raise AssertionError(
                        f"Real HTTP server failed to start: {server_log.read_text(encoding='utf-8')}"
                    )
                first = client.get("/api/v1/snapshot/overview")
                assert first.status_code == 200, first.text
                assert first.headers["X-Cache"] == "MISS"
                second = client.get("/api/v1/snapshot/overview")
                assert second.status_code == 200, second.text
                assert first.headers["X-Snapshot-ID"] == repo.snapshot_id
                assert second.headers["X-Cache"] == "HIT"
                assert first.json() == second.json()
                keys = list(cache.scan_iter(match=f"finintel:v1:{repo.snapshot_id}*"))
                assert keys, "The response must be persisted in real Valkey."
                cached_snapshot_ids = set()
                for key in keys:
                    payload = cache.get(key)
                    assert payload is not None, "Real Valkey response disappeared."
                    cached_snapshot_ids.add(json.loads(payload)["snapshot_id"])
                assert repo.snapshot_id in cached_snapshot_ids
                metrics = client.get("/metrics")
                assert metrics.status_code == 200, metrics.text
                metric_body = metrics.text
                assert (
                    'http_requests_total{handler="/api/v1/snapshot/overview",'
                    'method="GET",status="200"} 2.0' in metric_body
                )
                assert "http_request_duration_seconds_bucket" in metric_body
                assert "http_requests_in_progress" in metric_body
                for cache_result in ("hit", "miss"):
                    assert (
                        "finintel_valkey_cache_requests_total{"
                        f'handler="/api/v1/snapshot/overview",result="{cache_result}"}} 1.0'
                        in metric_body
                    )
                paths = client.get("/openapi.json").json()["paths"]
                assert not any(path.startswith("/api/v2/documents/") for path in paths)
                for suffix in ("list", "investigate"):
                    removed = client.get(f"/api/v2/documents/FPT/{suffix}")
                    assert removed.status_code == 404, removed.text
        finally:
            if server.poll() is None:
                server.terminate()
            try:
                server.wait(timeout=10)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait(timeout=10)
            keys = list(cache.scan_iter(match=f"finintel:v1:{repo.snapshot_id}*"))
            if keys:
                cache.delete(*keys)
            cache.close()
    print(
        f"Real FPT: {len(bundles)} filings, 6 stages, snapshot={repo.snapshot_id}, HTTP=200, cache=HIT"
    )


def test_end_to_end_cli_circuit_breaker_preserves_prior_active_snapshot(
    tmp_path: Path,
) -> None:
    """Incomplete real statements must trip the quality gate without changing the public snapshot."""
    state, initial = _run_real_slice(tmp_path, _archived_bundles())
    assert initial.status == RunStatus.SUCCEEDED
    prior = ParquetRepository(data_root=tmp_path / "data").snapshot_id
    incomplete = [
        bundle
        for bundle in _archived_bundles("VNM")
        if bundle.filings[0].metadata.statement_type == "BALANCE_SHEET"
    ]
    assert incomplete
    _, failed = _run_real_slice(tmp_path, incomplete, ("FPT", "VNM"))
    assert failed.exit_code != 0
    assert failed.run_id is not None
    steps = state.list_steps(failed.run_id)
    assert any(
        step["stage_name"] == "QUALITY_GATE_1" and step["status"] == "FAILED"
        for step in steps
    )
    assert not any(step["stage_name"] == "PUBLISH" for step in steps)
    assert ParquetRepository(data_root=tmp_path / "data").snapshot_id == prior
