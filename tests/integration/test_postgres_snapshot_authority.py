"""PostgreSQL snapshot authority, using archived issuer and financial fact rows."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import polars as pl
import psycopg
import pytest

from finintel.exceptions import ContractViolationError
from finintel.pipeline.state_store import StateStore
from finintel.storage.ducklake_store import (
    DuckLakeStore,
    read_postgres_active_snapshot,
    reconcile_postgres_active_snapshot_on_startup,
    upsert_postgres_active_snapshot,
)
from finintel.storage.repository import ParquetRepository

ROOT = Path(__file__).resolve().parents[2]
ARCHIVE = ROOT / "data" / "universe_600_800" / "curated"


def test_valid_public_pointer_survives_drifted_pipeline_journal(tmp_path: Path) -> None:
    """Startup and maintenance must preserve a retained public snapshot selection."""
    issuers = pl.read_parquet(ARCHIVE / "issuers.parquet").filter(
        pl.col("ticker") == "FPT"
    )
    facts = (
        pl.scan_parquet(ARCHIVE / "financial_facts/ml03b_full/financial_facts.parquet")
        .filter(pl.col("issuer_id").is_in(issuers["issuer_id"].to_list()))
        .collect()
    )
    assert issuers.height == 1
    assert facts.height > 0
    state = StateStore(data_root=tmp_path)
    state.initialize()
    store = DuckLakeStore(data_path=tmp_path / "lakehouse/data", state_store=state)
    versions = []
    for index in (1, 2):
        state.start_run(f"authority-{index}", "CLI_MANUAL", {}, None)
        versions.append(
            store.publish_snapshot(
                f"snap_authority_{index}",
                {"issuers.parquet": issuers, "financial_facts.parquet": facts},
                run_id=f"authority-{index}",
            )
        )

    # The durable public pointer selects a retained version, while a stale
    # compatibility journal still refers to the newer publish.
    upsert_postgres_active_snapshot(
        postgres_dsn_env=store.postgres_dsn_env,
        catalog_alias=store.catalog_alias,
        snapshot_id="snap_authority_1",
        ducklake_version=versions[0],
        run_id="authority-1",
        published_at="2026-11-30T00:00:00+00:00",
    )
    reconcile_postgres_active_snapshot_on_startup(
        data_path=store.data_path,
        catalog_alias=store.catalog_alias,
        postgres_dsn_env=store.postgres_dsn_env,
        state_store=state,
        read_only_catalog=True,
    )
    pointer = read_postgres_active_snapshot(
        postgres_dsn_env=store.postgres_dsn_env, catalog_alias=store.catalog_alias
    )
    assert pointer is not None
    assert pointer.snapshot_id == "snap_authority_1"
    assert pointer.ducklake_version == versions[0]
    active = state.active_snapshot()
    assert active is not None
    assert active["snapshot_id"] == pointer.snapshot_id

    # Drift the journal again so maintenance is tested independently of startup.
    state.rollback_active_snapshot("snap_authority_2", "authority-2")
    store.maintain(keep_snapshots=2, min_snapshot_age_seconds=0)
    after = read_postgres_active_snapshot(
        postgres_dsn_env=store.postgres_dsn_env, catalog_alias=store.catalog_alias
    )
    assert after is not None
    assert after.snapshot_id == pointer.snapshot_id
    journal = state.active_snapshot()
    assert journal is not None and journal["snapshot_id"] == pointer.snapshot_id


def test_process_death_after_ducklake_commit_preserves_readers(tmp_path: Path) -> None:
    """Kill a publisher blocked by a real PG trigger after the DuckLake commit."""
    issuers = pl.read_parquet(ARCHIVE / "issuers.parquet").filter(
        pl.col("ticker") == "FPT"
    )
    facts = (
        pl.scan_parquet(ARCHIVE / "financial_facts/ml03b_full/financial_facts.parquet")
        .filter(pl.col("issuer_id") == "FPT")
        .collect()
    )
    state = StateStore(data_root=tmp_path)
    state.initialize()
    store = DuckLakeStore(data_path=tmp_path / "lakehouse/data", state_store=state)
    state.start_run("before-crash", "CLI_MANUAL", {}, None)
    before_facts = facts.filter(pl.col("fiscal_year") <= 2024)
    assert 0 < before_facts.height < facts.height
    store.publish_snapshot(
        "snap_before_crash",
        {"issuers.parquet": issuers, "financial_facts.parquet": before_facts},
        run_id="before-crash",
    )
    repo = ParquetRepository(data_root=tmp_path)
    expected_rows = repo.read_table("financial_facts").height
    crash_gate = 727031224
    with psycopg.connect(state.dsn, autocommit=True) as blocker:
        blocker.execute("SELECT pg_advisory_lock(%s)", (crash_gate,))
        with state.connection() as conn:
            conn.execute(f"""
                CREATE FUNCTION pipeline_state.test_block_promotion() RETURNS trigger
                LANGUAGE plpgsql AS $$ BEGIN
                    IF NEW.run_id = 'crash-publisher' AND NEW.status = 'SUCCEEDED' THEN
                        PERFORM pg_advisory_xact_lock({crash_gate}::bigint);
                    END IF;
                    RETURN NEW;
                END $$;
                CREATE TRIGGER test_block_promotion BEFORE UPDATE ON pipeline_state.pipeline_runs
                FOR EACH ROW EXECUTE FUNCTION pipeline_state.test_block_promotion();
            """)
        code = """
import sys
from pathlib import Path
import polars as pl
from finintel.pipeline.state_store import StateStore
from finintel.storage.ducklake_store import DuckLakeStore
root, archive = map(Path, sys.argv[1:])
state = StateStore(data_root=root)
state.start_run('crash-publisher', 'CLI_MANUAL', {}, None)
store = DuckLakeStore(data_path=root/'lakehouse/data', state_store=state)
issuers = pl.read_parquet(archive/'issuers.parquet').filter(pl.col('ticker') == 'FPT')
facts = pl.scan_parquet(archive/'financial_facts/ml03b_full/financial_facts.parquet').filter(pl.col('issuer_id') == 'FPT').collect()
store.publish_snapshot('snap_interrupted_publish', {'issuers.parquet': issuers, 'financial_facts.parquet': facts}, run_id='crash-publisher')
"""
        child = subprocess.Popen(
            [sys.executable, "-c", code, str(tmp_path), str(ARCHIVE)],
            env={**os.environ, "PYTHONPATH": str(ROOT / "src")},
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        try:
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                waiting = blocker.execute(
                    "SELECT 1 FROM pg_stat_activity WHERE datname = current_database() "
                    "AND wait_event = 'advisory' AND query LIKE 'UPDATE pipeline_runs SET status%%'"
                ).fetchone()
                if waiting is not None:
                    break
                assert child.poll() is None, child.communicate(timeout=5)
                time.sleep(0.05)
            else:
                raise AssertionError(
                    "Publisher never reached the post-DuckLake promotion gate"
                )
            with ThreadPoolExecutor(max_workers=8) as pool:
                during = list(
                    pool.map(
                        lambda _: repo.read_table("financial_facts").height, range(8)
                    )
                )
            assert during == [expected_rows] * 8
            child.kill()
            child.communicate(timeout=10)
        finally:
            if child.poll() is None:
                child.kill()
                child.communicate(timeout=10)
            blocker.execute("SELECT pg_advisory_unlock(%s)", (crash_gate,))
            with state.connection() as conn:
                conn.execute(
                    "DROP TRIGGER test_block_promotion ON pipeline_state.pipeline_runs"
                )
                conn.execute("DROP FUNCTION pipeline_state.test_block_promotion()")

    orphans = store.reconcile_unpromoted_snapshots()
    assert [row["snapshot_id"] for row in orphans] == ["snap_interrupted_publish"]
    assert repo.snapshot_id == "snap_before_crash"
    with ThreadPoolExecutor(max_workers=8) as pool:
        reads = list(
            pool.map(lambda _: repo.read_table("financial_facts").height, range(8))
        )
    assert reads == [expected_rows] * 8
    state.recover_interrupted_runs()
    interrupted = state.get_run("crash-publisher")
    assert interrupted is not None
    assert interrupted["status"] == "FAILED"


def test_missing_run_history_rejects_promotion_without_changing_public_pointer(
    tmp_path: Path,
) -> None:
    """A mismatched cross-database restore must not fabricate pipeline history."""
    issuers = pl.read_parquet(ARCHIVE / "issuers.parquet").filter(
        pl.col("ticker") == "FPT"
    )
    state = StateStore(data_root=tmp_path)
    state.initialize()
    store = DuckLakeStore(data_path=tmp_path / "lakehouse/data", state_store=state)
    state.start_run("restore-journal", "CLI_MANUAL", {}, None)
    store.publish_snapshot(
        "snap_restore_journal", {"issuers.parquet": issuers}, run_id="restore-journal"
    )
    state.truncate_all()
    with pytest.raises(ContractViolationError, match="missing from pipeline_runs"):
        store.reconcile_unpromoted_snapshots()
    pointer = read_postgres_active_snapshot(
        postgres_dsn_env=store.postgres_dsn_env, catalog_alias=store.catalog_alias
    )
    assert pointer is not None and pointer.snapshot_id == "snap_restore_journal"
    assert ParquetRepository(data_root=tmp_path).snapshot_id == pointer.snapshot_id
    assert state.get_run("restore-journal") is None


@pytest.mark.parametrize(
    "snapshot_id",
    ["../outside", "snap_../outside", "C:\\outside", "ordinary_name", "/outside"],
)
def test_parquet_reader_rejects_unsafe_postgres_journal_id(
    tmp_path: Path, snapshot_id: str
) -> None:
    state = StateStore(data_root=tmp_path)
    state.initialize()
    state.start_run("unsafe-journal", "CLI_MANUAL", {}, None)
    state.publish_snapshot("unsafe-journal", snapshot_id)
    (tmp_path / "published/snapshots").mkdir(parents=True)
    with pytest.raises(ContractViolationError, match="Invalid active snapshot ID"):
        ParquetRepository(data_root=tmp_path, backend="parquet").get_snapshot_metadata()
