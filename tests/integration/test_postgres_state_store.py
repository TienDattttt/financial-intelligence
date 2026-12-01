"""Live Docker PostgreSQL integration tests for PostgresStateStore (T2.1)."""

from __future__ import annotations

import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import psycopg
import pytest

from finintel.pipeline.runner import (
    Runner,
    RunRequest,
    RunStatus,
    Stage,
    StepContext,
    StepOutcome,
)
from finintel.pipeline.state_store import (
    PostgresStateStore,
    StateStore,
    acquire_host_pacing_slot,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_pipeline_state_001_sql_applies_idempotently_and_creates_all_tables() -> None:
    """Apply config/migrations/pipeline_state_001.sql directly and verify schema objects."""
    dsn = os.environ["FININTEL_APP_PG_DSN"]
    ddl_path = REPO_ROOT / "config" / "migrations" / "pipeline_state_001.sql"
    sql_text = ddl_path.read_text(encoding="utf-8")

    with psycopg.connect(dsn, connect_timeout=5) as conn:
        with conn.cursor() as cur:
            cur.execute(sql_text)
        conn.commit()
        rows = conn.execute(
            """
            SELECT table_name
            FROM information_schema.tables
            WHERE table_schema = 'pipeline_state'
            ORDER BY table_name
            """
        ).fetchall()

    table_names = {str(r[0]) for r in rows}
    expected = {
        "active_snapshot",
        "api_key_registry",
        "disclosure_cooldowns",
        "fhsc_pagination_watermarks",
        "filing_manifest_watermark",
        "filings_manifest",
        "pipeline_runs",
        "pipeline_steps",
        "provider_rate_limits",
        "ticker_watermarks",
    }
    assert expected.issubset(table_names)


def test_postgres_state_store_run_step_snapshot_and_watermarks(tmp_path: Path) -> None:
    """Verify full run/step/snapshot/key/cooldown/watermark lifecycle on live PostgreSQL."""
    store = StateStore(data_root=tmp_path)
    store.initialize()

    store.start_run("run_1", "CLI_MANUAL", {"source": "file"}, "abc123")
    step_id = store.start_step("run_1", "NORMALIZE")
    store.record_attempt(step_id, 2)
    store.finish_step(step_id, "SUCCEEDED", issuer_id="FPT")
    store.publish_snapshot("run_1", "snap_001")

    active = store.active_snapshot()
    assert active is not None
    assert active["snapshot_id"] == "snap_001"
    assert store.published_snapshot_ids() == ["snap_001"]
    assert store.completed_normalizations("file") == [("run_1", True)]

    now = datetime.now(UTC)
    store.register_fhsc_key("secret-fhsc-key", now)
    key_row = store.get_key("fhsc")
    assert key_row is not None
    assert key_row["package_version"] == "vnstock-oapi==0.1.2"

    cd = store.record_disclosure_failure(
        "vietcap",
        failure_threshold=2,
        cooldown_seconds=120.0,
        now=now,
    )
    assert cd["consecutive_failures"] == 1
    assert store.active_disclosure_cooldown_until("vietcap", now=now) is None
    cd2 = store.record_disclosure_failure(
        "vietcap",
        failure_threshold=2,
        cooldown_seconds=120.0,
        now=now,
    )
    assert cd2["consecutive_failures"] == 2
    until = store.active_disclosure_cooldown_until(
        "vietcap", now=now + timedelta(seconds=10)
    )
    assert until is not None
    store.reset_disclosure_cooldown("vietcap")
    assert store.active_disclosure_cooldown_until("vietcap", now=now) is None

    store.record_ticker_sweep_batch(
        ("FPT", "VNM"), swept_at="2026-11-30T10:00:00+00:00"
    )
    assert store.select_tickers_by_watermark(("FPT", "VNM", "HPG"), limit=1) == ("HPG",)


def test_postgres_advisory_lock_contention_across_two_processes(tmp_path: Path) -> None:
    """Verify pg_advisory_lock blocks a second OS process and supports same-thread nesting."""
    store = PostgresStateStore(data_root=tmp_path)
    store.initialize()

    child_code = """
import os, sys
from finintel.pipeline.state_store import PipelineLockTimeoutError, PostgresStateStore

store = PostgresStateStore(dsn=os.environ["FININTEL_APP_PG_DSN"])
try:
    with store.advisory_lock("pipeline_write", timeout=0.15):
        print("ACQUIRED")
        sys.exit(0)
except PipelineLockTimeoutError:
    print("CONTENDED")
    sys.exit(42)
"""
    with store.advisory_lock("pipeline_write", timeout=5.0):
        # Same-thread nested acquisition must succeed without self-deadlock.
        with store.advisory_lock("pipeline_write", timeout=0.1):
            pass

        proc = subprocess.run(
            [sys.executable, "-c", child_code],
            cwd=REPO_ROOT,
            env={**os.environ, "PYTHONPATH": str(REPO_ROOT / "src")},
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        assert proc.returncode == 42, (
            f"Expected lock contention, got: {proc.stdout} {proc.stderr}"
        )
        assert "CONTENDED" in proc.stdout

    # After parent exits the advisory lock, child process acquires immediately.
    proc_after = subprocess.run(
        [sys.executable, "-c", child_code],
        cwd=REPO_ROOT,
        env={**os.environ, "PYTHONPATH": str(REPO_ROOT / "src")},
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    assert proc_after.returncode == 0, proc_after.stderr
    assert "ACQUIRED" in proc_after.stdout


def test_postgres_host_pacing_slot_atomic_across_two_processes(tmp_path: Path) -> None:
    """Verify SELECT ... FOR UPDATE pacing reserves non-overlapping slots across 2 processes."""
    store = PostgresStateStore(data_root=tmp_path)
    store.initialize()

    slept: list[float] = []
    w0 = acquire_host_pacing_slot(
        store,
        "open-api.fhsc.com.vn",
        min_interval_seconds=1.0,
        now_fn=lambda: 2000.0,
        sleeper=slept.append,
    )
    assert w0 == pytest.approx(0.0)

    # Clear host row and run 2 real OS processes concurrently against live Postgres.
    with store.connection(dict_rows=False) as conn:
        conn.execute("DELETE FROM provider_rate_limits WHERE host = 'pacing-test.vn'")

    worker_code = """
import os, time
from finintel.pipeline.state_store import PostgresStateStore, acquire_host_pacing_slot

store = PostgresStateStore(dsn=os.environ["FININTEL_APP_PG_DSN"])
t_before = time.time()
wait = acquire_host_pacing_slot(store, "pacing-test.vn", min_interval_seconds=0.8)
t_done = time.time()
print(f"{t_before:.4f},{wait:.4f},{t_done:.4f}")
"""
    p1 = subprocess.Popen(
        [sys.executable, "-c", worker_code],
        cwd=REPO_ROOT,
        env={**os.environ, "PYTHONPATH": str(REPO_ROOT / "src")},
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    p2 = subprocess.Popen(
        [sys.executable, "-c", worker_code],
        cwd=REPO_ROOT,
        env={**os.environ, "PYTHONPATH": str(REPO_ROOT / "src")},
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    out1, err1 = p1.communicate(timeout=15)
    out2, err2 = p2.communicate(timeout=15)
    assert p1.returncode == 0, err1
    assert p2.returncode == 0, err2

    _, w1_str, d1_str = out1.strip().split(",")
    _, w2_str, d2_str = out2.strip().split(",")
    d1, d2 = float(d1_str), float(d2_str)
    w1, w2 = float(w1_str), float(w2_str)
    assert abs(d1 - d2) >= 0.70, f"Two OS processes completed too closely: {d1} vs {d2}"
    assert max(w1, w2) >= 0.65, (
        f"Neither process waited for the other's slot: {w1}, {w2}"
    )


def test_runner_advisory_lock_prevents_concurrent_process_run(tmp_path: Path) -> None:
    """Verify Runner.run() skips cleanly when another process holds pipeline_write lock."""
    store = PostgresStateStore(data_root=tmp_path)
    store.initialize()

    holder_code = """
import os, sys, time
from finintel.pipeline.state_store import PostgresStateStore

store = PostgresStateStore(dsn=os.environ["FININTEL_APP_PG_DSN"])
with store.advisory_lock("pipeline_write", timeout=5.0):
    print("LOCKED", flush=True)
    time.sleep(2.5)
"""
    proc = subprocess.Popen(
        [sys.executable, "-c", holder_code],
        cwd=REPO_ROOT,
        env={**os.environ, "PYTHONPATH": str(REPO_ROOT / "src")},
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        assert proc.stdout is not None
        ready = proc.stdout.readline().strip()
        assert ready == "LOCKED"

        import finintel.pipeline.runner as runner_mod

        orig_timeout = runner_mod.LOCK_TIMEOUT
        runner_mod.LOCK_TIMEOUT = 0.2
        try:

            def unexpected(_ctx: StepContext) -> StepOutcome:
                raise AssertionError("Runner should not execute handler while locked")

            result = Runner(store, {Stage.INGEST: unexpected}).run(
                RunRequest(source="file", stage=Stage.INGEST)
            )
            assert result.run_id is None
            assert result.status is None
            assert result.exit_code == 0
        finally:
            runner_mod.LOCK_TIMEOUT = orig_timeout
    finally:
        proc.wait(timeout=10)
        assert proc.returncode == 0

    def succeed(_ctx: StepContext) -> StepOutcome:
        return StepOutcome()

    ok = Runner(store, {Stage.INGEST: succeed}).run(
        RunRequest(source="file", stage=Stage.INGEST)
    )
    assert ok.status == RunStatus.SUCCEEDED
    assert ok.exit_code == 0
