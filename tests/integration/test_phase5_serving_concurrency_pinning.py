"""Live DuckLake + PostgreSQL + Valkey multi-worker HTTP integration tests for Phase 5 Task T5.1."""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

import duckdb
import httpx
import polars as pl
import redis

from finintel.analytics.tables import build_analytics_tables
from finintel.pipeline.state_store import StateStore
from finintel.storage.ducklake_store import DuckLakeStore, ensure_ducklake_attached
from finintel.storage.repository import clear_repository_caches
from finintel.storage.schemas import (
    ANALYTICS_SCHEMAS,
    AUDIT_QUARANTINE_TABLE,
    QUALITY_SUMMARY_TABLE,
)
from finintel.storage.snapshot_publisher import SnapshotPublisher
from tests.real_financial import AS_OF, archived_financials

REPO_ROOT = Path(__file__).resolve().parents[2]


def _real_tables_for_tickers(tickers: tuple[str, ...]) -> dict[str, pl.DataFrame]:
    """Build real analytical snapshot tables directly from archived VN30 filings."""
    facts, issuers = archived_financials(tickers)
    analytics = build_analytics_tables(facts, issuers, as_of=AS_OF)
    return {
        **analytics,
        "issuers.parquet": issuers,
        "financial_facts.parquet": facts,
        QUALITY_SUMMARY_TABLE: pl.DataFrame(
            schema=ANALYTICS_SCHEMAS[QUALITY_SUMMARY_TABLE]
        ),
        AUDIT_QUARANTINE_TABLE: pl.DataFrame(
            schema=ANALYTICS_SCHEMAS[AUDIT_QUARANTINE_TABLE]
        ),
    }


def _cleanup_snapshot_cache(valkey_url: str, *snapshot_ids: str) -> None:
    client = redis.Redis.from_url(valkey_url, decode_responses=True)
    try:
        for sid in snapshot_ids:
            keys = list(client.scan_iter(match=f"finintel:*:{sid}*"))
            if keys:
                client.delete(*keys)
    finally:
        client.close()


@contextmanager
def _uvicorn_worker(
    data_root: Path,
    *,
    backend: str,
    valkey_url: str,
    sync_interval_seconds: float = 0.2,
) -> Iterator[str]:
    """Launch an independent OS Uvicorn worker process over TCP against real Postgres/Valkey."""
    with socket.socket() as reservation:
        reservation.bind(("127.0.0.1", 0))
        port = int(reservation.getsockname()[1])

    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join((str(REPO_ROOT / "src"), str(REPO_ROOT)))
    env["FININTEL_OTEL_ENABLED"] = "0"
    env["FININTEL_SNAPSHOT_SYNC_INTERVAL_SECONDS"] = str(sync_interval_seconds)
    env["FININTEL_STORAGE_BACKEND"] = backend
    env.pop("PROMETHEUS_MULTIPROC_DIR", None)
    env.pop("prometheus_multiproc_dir", None)

    code = """
import sys
from pathlib import Path
import uvicorn
from finintel.serving.api import create_app
from finintel.storage.repository import ParquetRepository

root = Path(sys.argv[1])
repo = ParquetRepository(data_root=root, backend=sys.argv[2])
app = create_app(data_root=root, repository=repo, duckdb_threads=1, valkey_url=sys.argv[3])
uvicorn.run(app, host='127.0.0.1', port=int(sys.argv[4]), log_level='warning')
"""
    with tempfile.TemporaryFile(mode="w+t", encoding="utf-8") as log:
        proc = subprocess.Popen(
            [
                sys.executable,
                "-c",
                code,
                str(data_root),
                backend,
                valkey_url,
                str(port),
            ],
            cwd=REPO_ROOT,
            env=env,
            stdout=log,
            stderr=log,
        )
        base_url = f"http://127.0.0.1:{port}"
        try:
            deadline = time.monotonic() + 30.0
            while time.monotonic() < deadline:
                if proc.poll() is not None:
                    raise RuntimeError(
                        f"Uvicorn worker exited prematurely ({proc.returncode})"
                    )
                try:
                    if (
                        httpx.get(f"{base_url}/health/live", timeout=1.0).status_code
                        == 200
                    ):
                        break
                except httpx.TransportError:
                    pass
                time.sleep(0.05)
            else:
                raise TimeoutError("Uvicorn worker failed to pass /health/live.")
            yield base_url
        except BaseException as exc:
            log.seek(0)
            exc.add_note(f"Uvicorn worker log:\n{log.read()[-6000:]}")
            raise
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=5)


def test_phase5_ducklake_background_poller_concurrency_and_snapshot_pinning(
    tmp_path: Path,
) -> None:
    """T5.1: Multi-worker live HTTP reads pin retained snapshots via X-Pin-Snapshot-ID & roll over via background poller."""
    clear_repository_caches()
    valkey_url = os.environ["FININTEL_VALKEY_URL"]
    assert redis.Redis.from_url(valkey_url, decode_responses=True).ping()

    suffix = uuid4().hex[:8]
    snap1 = f"snap_pin_{suffix}_1"
    snap2 = f"snap_pin_{suffix}_2"
    snap3 = f"snap_pin_{suffix}_3"

    writer_root = tmp_path / "writer"
    writer_state = StateStore(data_root=writer_root)
    writer_state.initialize()
    store = DuckLakeStore(
        data_path=writer_root / "lakehouse" / "data",
        state_store=writer_state,
    )

    writer_state.start_run(
        f"run-pin-1-{suffix}", "CLI_MANUAL", {"source": "fhsc"}, None
    )
    ver1 = store.publish_snapshot(
        snap1,
        _real_tables_for_tickers(("FPT",)),
        run_id=f"run-pin-1-{suffix}",
    )
    writer_state.finish_run(f"run-pin-1-{suffix}", "SUCCEEDED", snap1)

    writer_state.start_run(
        f"run-pin-2-{suffix}", "CLI_MANUAL", {"source": "fhsc"}, None
    )
    store.publish_snapshot(
        snap2,
        _real_tables_for_tickers(("FPT", "VNM")),
        run_id=f"run-pin-2-{suffix}",
    )
    writer_state.finish_run(f"run-pin-2-{suffix}", "SUCCEEDED", snap2)

    try:
        with (
            _uvicorn_worker(
                writer_root,
                backend="ducklake",
                valkey_url=valkey_url,
                sync_interval_seconds=0.2,
            ) as worker_a,
            _uvicorn_worker(
                writer_root,
                backend="ducklake",
                valkey_url=valkey_url,
                sync_interval_seconds=0.2,
            ) as worker_b,
        ):
            workers = (worker_a, worker_b)

            def _fetch(idx: int) -> tuple[bool, int, str | None, int]:
                base_url = workers[idx % 2]
                pin_old = idx % 2 == 0
                headers = {"X-Pin-Snapshot-ID": snap1} if pin_old else {}
                res = httpx.get(
                    f"{base_url}/api/v1/snapshot/overview",
                    headers=headers,
                    timeout=15.0,
                )
                return (
                    pin_old,
                    res.status_code,
                    res.headers.get("X-Snapshot-ID"),
                    int(res.json()["total_issuers"]),
                )

            with ThreadPoolExecutor(max_workers=8) as pool:
                results = list(pool.map(_fetch, range(24)))

            for pin_old, status, snap_header, total_issuers in results:
                assert status == 200
                if pin_old:
                    assert snap_header == snap1
                    assert total_issuers == 1
                else:
                    assert snap_header == snap2
                    assert total_issuers == 2

            # Invalid/traversal/missing X-Pin-Snapshot-ID fall back gracefully to active snapshot.
            for bad_pin in ("../etc/passwd", "not_a_snap", "snap_missing_999", ""):
                res = httpx.get(
                    f"{worker_a}/api/v1/snapshot/overview",
                    headers={"X-Pin-Snapshot-ID": bad_pin},
                    timeout=10.0,
                )
                assert res.status_code == 200
                assert res.headers.get("X-Snapshot-ID") == snap2
                assert res.json()["total_issuers"] == 2

            # Health probe ignores X-Pin-Snapshot-ID and always reflects active snapshot.
            health_res = httpx.get(
                f"{worker_b}/api/v1/health",
                headers={"X-Pin-Snapshot-ID": snap1},
                timeout=10.0,
            )
            assert health_res.status_code == 200
            assert health_res.json()["active_snapshot_id"] == snap2

            # Publish snap3 (3 real issuers) and verify BOTH independent OS workers roll forward automatically.
            writer_state.start_run(
                f"run-pin-3-{suffix}", "CLI_MANUAL", {"source": "fhsc"}, None
            )
            store.publish_snapshot(
                snap3,
                _real_tables_for_tickers(("FPT", "VNM", "HPG")),
                run_id=f"run-pin-3-{suffix}",
            )
            writer_state.finish_run(f"run-pin-3-{suffix}", "SUCCEEDED", snap3)

            for base_url in workers:
                deadline = time.monotonic() + 8.0
                rolled_over = False
                while time.monotonic() < deadline:
                    poll_res = httpx.get(
                        f"{base_url}/api/v1/snapshot/overview", timeout=10.0
                    )
                    if poll_res.headers.get("X-Snapshot-ID") == snap3:
                        assert poll_res.json()["total_issuers"] == 3
                        rolled_over = True
                        break
                    time.sleep(0.1)
                assert rolled_over is True, (
                    f"Worker {base_url} did not roll over to {snap3}"
                )

            # Expire ver1 (snap1) in DuckLake catalog and verify graceful fallback to snap3 on both workers.
            expire_con = duckdb.connect(":memory:")
            try:
                ensure_ducklake_attached(
                    expire_con,
                    data_path=store.data_path,
                    catalog_alias=store.catalog_alias,
                    catalog_driver="postgres",
                    postgres_dsn_env=store.postgres_dsn_env,
                    read_only=False,
                )
                expire_con.execute(
                    f"CALL ducklake_expire_snapshots('{store.catalog_alias}', versions => [{int(ver1)}]);"
                )
            finally:
                expire_con.close()

            for base_url in workers:
                expired_res = httpx.get(
                    f"{base_url}/api/v1/snapshot/overview",
                    headers={"X-Pin-Snapshot-ID": snap1},
                    timeout=10.0,
                )
                assert expired_res.status_code == 200
                assert expired_res.headers.get("X-Snapshot-ID") == snap3
                assert expired_res.json()["total_issuers"] == 3
    finally:
        _cleanup_snapshot_cache(valkey_url, snap1, snap2, snap3)


def test_phase5_parquet_snapshot_pinning_and_fallback(tmp_path: Path) -> None:
    """T5.1: Parquet directory repository also pins retained snapshots over real TCP HTTP & rejects traversal."""
    clear_repository_caches()
    valkey_url = os.environ["FININTEL_VALKEY_URL"]
    suffix = uuid4().hex[:8]
    snap1 = f"snap_pq_{suffix}_1"
    snap2 = f"snap_pq_{suffix}_2"

    state = StateStore(data_root=tmp_path)
    state.initialize()
    snap_root = tmp_path / "published" / "snapshots"
    publisher = SnapshotPublisher(snap_root, state_store=state)
    run1 = f"run-pq-1-{suffix}"
    state.start_run(run1, "CLI_MANUAL", {"source": "fhsc"}, None)
    publisher.publish(
        snap1,
        _real_tables_for_tickers(("FPT",)),
        run_id=run1,
    )
    state.finish_run(run1, "SUCCEEDED", snap1)
    time.sleep(0.02)
    run2 = f"run-pq-2-{suffix}"
    state.start_run(run2, "CLI_MANUAL", {"source": "fhsc"}, None)
    publisher.publish(
        snap2,
        _real_tables_for_tickers(("FPT", "VNM")),
        run_id=run2,
    )
    state.finish_run(run2, "SUCCEEDED", snap2)

    try:
        with _uvicorn_worker(
            tmp_path, backend="parquet", valkey_url=valkey_url
        ) as base_url:
            r_active = httpx.get(f"{base_url}/api/v1/snapshot/overview", timeout=10.0)
            assert r_active.status_code == 200
            assert r_active.headers.get("X-Snapshot-ID") == snap2
            assert r_active.json()["total_issuers"] == 2

            r_pinned = httpx.get(
                f"{base_url}/api/v1/snapshot/overview",
                headers={"X-Pin-Snapshot-ID": snap1},
                timeout=10.0,
            )
            assert r_pinned.status_code == 200
            assert r_pinned.headers.get("X-Snapshot-ID") == snap1
            assert r_pinned.json()["total_issuers"] == 1

            r_bad = httpx.get(
                f"{base_url}/api/v1/snapshot/overview",
                headers={"X-Pin-Snapshot-ID": f"../{snap1}"},
                timeout=10.0,
            )
            assert r_bad.status_code == 200
            assert r_bad.headers.get("X-Snapshot-ID") == snap2
            assert r_bad.json()["total_issuers"] == 2
    finally:
        _cleanup_snapshot_cache(valkey_url, snap1, snap2)
