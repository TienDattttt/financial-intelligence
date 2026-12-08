"""Live PostgreSQL 16 Go-Live hardening integration tests (C4, C5, C6, C9).

Runs strictly against live PostgreSQL 16 (zero mocks, 0 skips allowed under CI).
"""

from __future__ import annotations

import concurrent.futures
import os
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit
from uuid import UUID, uuid4

import psycopg
import pytest

from finintel.agents._graph_runtime import (
    create_async_checkpoint_pool,
    create_strict_postgres_checkpointer,
    run_with_psycopg_loop,
)
from finintel.agents._pg_store import PostgresForensicAgentStore
from finintel.agents._store_models import RunStepInput
from finintel.agents.budget import AgentBudgetConfig, AgentBudgetManager
from finintel.agents.llm_adapter import ForensicLlmAdapter
from finintel.agents.worker import ForensicAgentWorker
from finintel.auth._pg_store import PostgresAppStore
from finintel.storage.repository import ParquetRepository

REPO_ROOT = Path(__file__).resolve().parents[2]
MIGRATION_V4 = REPO_ROOT / "config" / "migrations" / "app_v4_001_forensic_agent.sql"


def _dsn_with_role(base_dsn: str, role: str, password: str) -> str:
    parsed = urlsplit(base_dsn)
    host_port = parsed.netloc.split("@", 1)[-1]
    return urlunsplit(
        (parsed.scheme, f"{role}:{password}@{host_port}", parsed.path, parsed.query, "")
    )


def test_c4_c6_live_pg_least_privilege_worker_and_ducklake_ro_roles() -> None:
    app_dsn = os.environ["FININTEL_APP_PG_DSN"]
    lake_dsn = os.environ["FININTEL_DUCKLAKE_PG_DSN"]
    worker_pw = "ci_test_agent_worker_pw_2026"
    ro_pw = "ci_test_ducklake_ro_pw_2026"

    # Provision roles + re-apply v4 migration + ducklake_ro grants.
    with psycopg.connect(app_dsn) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                DO $$
                BEGIN
                    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'finintel_agent_worker') THEN
                        CREATE ROLE finintel_agent_worker LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD 'ci_test_agent_worker_pw_2026';
                    ELSE
                        ALTER ROLE finintel_agent_worker WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD 'ci_test_agent_worker_pw_2026';
                    END IF;
                END $$;
                """
            )
            cur.execute(MIGRATION_V4.read_text(encoding="utf-8"))
        conn.commit()

    worker_dsn = _dsn_with_role(app_dsn, "finintel_agent_worker", worker_pw)

    # 1. Worker can run checkpointer.setup() and write/read forensic tables.
    async def _setup_cp() -> None:
        pool = create_async_checkpoint_pool(worker_dsn)
        await pool.open()
        try:
            cp = create_strict_postgres_checkpointer(pool)
            await cp.setup()
        finally:
            await pool.close()

    run_with_psycopg_loop(_setup_cp())

    # Re-apply migration (simulating post-restore migrate-app.sh) and verify worker
    # still holds grants on langgraph_checkpoints tables & sequences.
    with psycopg.connect(app_dsn) as conn:
        with conn.cursor() as cur:
            cur.execute(MIGRATION_V4.read_text(encoding="utf-8"))
        conn.commit()

    with psycopg.connect(worker_dsn) as wconn:
        with wconn.cursor() as cur:
            # Allowed: SELECT/INSERT on runs & steps, EXECUTE check_active_ops_user,
            # SELECT on langgraph_checkpoints.checkpoints
            cur.execute("SELECT COUNT(*) FROM forensic_investigation_runs")
            cur.execute("SELECT COUNT(*) FROM langgraph_checkpoints.checkpoints")
            cur.execute("SELECT public.check_active_ops_user(%s)", (uuid4(),))
            assert cur.fetchone() == (False,)
        wconn.commit()

        # Denied: reading public.users
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            wconn.execute("SELECT * FROM public.users LIMIT 1")
        wconn.rollback()

        # Denied: DELETE on forensic_investigation_runs & forensic_investigation_steps
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            wconn.execute("DELETE FROM forensic_investigation_runs")
        wconn.rollback()

        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            wconn.execute("DELETE FROM forensic_investigation_steps")
        wconn.rollback()

        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            wconn.execute("UPDATE forensic_investigation_steps SET latency_ms = 0")
        wconn.rollback()

        # Denied: SELECT on user_audit_logs
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            wconn.execute("SELECT * FROM public.user_audit_logs LIMIT 1")
        wconn.rollback()

    # 2. DuckLake read-only role grants on ducklake_catalog.
    with psycopg.connect(lake_dsn) as lconn:
        with lconn.cursor() as cur:
            cur.execute(
                """
                DO $$
                BEGIN
                    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'finintel_ducklake_ro') THEN
                        CREATE ROLE finintel_ducklake_ro LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD 'ci_test_ducklake_ro_pw_2026';
                    ELSE
                        ALTER ROLE finintel_ducklake_ro WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD 'ci_test_ducklake_ro_pw_2026';
                    END IF;
                END $$;
                """
            )
            cur.execute(
                "GRANT CONNECT ON DATABASE ducklake_catalog TO finintel_ducklake_ro"
            )
            cur.execute("GRANT USAGE ON SCHEMA public TO finintel_ducklake_ro")
            cur.execute(
                "GRANT SELECT ON ALL TABLES IN SCHEMA public TO finintel_ducklake_ro"
            )
            cur.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
            cur.execute("REVOKE CREATE ON SCHEMA public FROM finintel_ducklake_ro")
        lconn.commit()

    ro_dsn = _dsn_with_role(lake_dsn, "finintel_ducklake_ro", ro_pw)
    with psycopg.connect(ro_dsn) as rconn:
        rconn.execute("SELECT 1")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            rconn.execute("CREATE TABLE public.should_fail_ro (id INT)")
        rconn.rollback()


def _insert_test_user(app_dsn: str, role: str = "RESEARCHER") -> UUID:
    from uuid import UUID

    uid = uuid4()
    email = f"v4_{uid.hex[:10]}@finintel.test"
    import hashlib

    email_sha = hashlib.sha256(email.encode("utf-8")).hexdigest()
    with psycopg.connect(app_dsn) as conn:
        conn.execute(
            """
            INSERT INTO users (
                user_id, email, email_sha256, password_hash, role, is_active, created_at, updated_at
            )
            VALUES (%s, %s, %s, 'x', %s, TRUE, NOW(), NOW())
            """,
            (uid, email, email_sha, role),
        )
        conn.commit()
    return UUID(str(uid))


def test_high03_live_pg_atomic_quota_guard_under_concurrency() -> None:
    app_dsn = os.environ["FININTEL_APP_PG_DSN"]
    store = PostgresForensicAgentStore(app_dsn)
    cfg = AgentBudgetConfig(
        daily_budget_usd=Decimal("50.00"),
        monthly_budget_usd=Decimal("500.00"),
        user_max_active_runs=2,
        user_window_max_runs=10,
        user_daily_max_runs=20,
        user_ticker_cooldown_seconds=600,
    )
    mgr = AgentBudgetManager(store, config=cfg)

    uid = _insert_test_user(app_dsn, "RESEARCHER")

    def _enqueue(idx: int) -> tuple[bool, str | None]:
        run, created, dec = mgr.create_on_demand_run_with_hold(
            ticker=f"TK{idx:02d}",
            snapshot_id="snap_race",
            as_of_date=date(2026, 3, 31),
            dedup_key=f"race_dk_{uid.hex}_{idx}",
            requested_by_user_id=uid,
            trigger_event_id=None,
            include_pdf=False,
            hitl_enabled=True,
            enforce_user_quota=True,
        )
        return (created and run is not None and dec.allowed), dec.error_code

    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as ex:
        results = list(ex.map(_enqueue, range(10)))

    created_count = sum(1 for ok, _ in results if ok)
    rejected_codes = [code for ok, code in results if not ok]
    assert created_count == 2, f"Expected exactly 2 active runs, got {created_count}"
    assert len(rejected_codes) == 8
    assert all(c == "USER_QUOTA_EXCEEDED" for c in rejected_codes)


def test_c9_live_pg_checkpoint_gc_skips_already_deleted_over_50_runs(
    tmp_path: Path,
) -> None:
    app_dsn = os.environ["FININTEL_APP_PG_DSN"]
    store = PostgresForensicAgentStore(app_dsn)

    async def _run() -> tuple[int, int]:
        pool = create_async_checkpoint_pool(app_dsn)
        await pool.open()
        try:
            cp = create_strict_postgres_checkpointer(pool)
            await cp.setup()

            old_ts = datetime.now(UTC) - timedelta(days=14)
            target_threads: list[str] = []
            with psycopg.connect(app_dsn) as conn:
                with conn.cursor() as cur:
                    for idx in range(60):
                        rid = uuid4()
                        tid = f"forensic:{rid}"
                        cur.execute(
                            """
                            INSERT INTO forensic_investigation_runs (
                                run_id, thread_id, dedup_key, ticker, snapshot_id, as_of_date,
                                trigger_type, include_pdf, hitl_enabled, execution_mode,
                                status, max_attempts, prompt_version, created_at, updated_at, completed_at
                            )
                            VALUES (
                                %s, %s, %s, 'FPT', 'snap_gc', '2026-03-31',
                                'ALERT_EVENT', FALSE, FALSE, 'DETERMINISTIC_ONLY',
                                'COMPLETED', 3, 'v4.0', %s, %s, %s
                            )
                            """,
                            (
                                rid,
                                tid,
                                f"gc_dk_{idx}_{rid.hex[:6]}",
                                old_ts + timedelta(seconds=idx),
                                old_ts + timedelta(seconds=idx),
                                old_ts + timedelta(seconds=idx),
                            ),
                        )
                        if idx >= 55:
                            target_threads.append(tid)
                            cur.execute(
                                """
                                INSERT INTO langgraph_checkpoints.checkpoints (
                                    thread_id, checkpoint_ns, checkpoint_id, checkpoint, metadata
                                )
                                VALUES (%s, '', %s, '{}'::jsonb, '{}'::jsonb)
                                """,
                                (tid, f"cp_{idx}"),
                            )
                conn.commit()

            worker = ForensicAgentWorker(
                store=store,
                repository=ParquetRepository(tmp_path),
                llm_adapter=ForensicLlmAdapter(provider="stub"),
                checkpointer=cp,
            )
            first_deleted = await worker.run_checkpoint_gc_cycle(
                retention_days=7, batch_size=50
            )
            second_deleted = await worker.run_checkpoint_gc_cycle(
                retention_days=7, batch_size=50
            )
            return first_deleted, second_deleted
        finally:
            await pool.close()

    first, second = run_with_psycopg_loop(_run())
    assert first == 5
    assert second == 0


def test_c5_live_pg_pdpl_erasure_scrubs_resume_payload_scenario_and_fences_steps() -> (
    None
):
    app_dsn = os.environ["FININTEL_APP_PG_DSN"]
    store = PostgresForensicAgentStore(app_dsn)
    app_store = PostgresAppStore(app_dsn)
    uid = _insert_test_user(app_dsn, "INTERNAL_OPS")

    # 1. Completed ON_DEMAND run with free-text scenario_name in dossier_json
    od_run, _ = store.create_on_demand_run(
        ticker="FPT",
        snapshot_id="snap_pdpl",
        as_of_date=date(2026, 3, 31),
        dedup_key=f"pdpl_od_{uid.hex}",
        requested_by_user_id=uid,
        trigger_event_id=None,
        include_pdf=False,
        hitl_enabled=True,
    )
    with psycopg.connect(app_dsn) as conn:
        conn.execute(
            """
            UPDATE forensic_investigation_runs
            SET status = 'COMPLETED',
                dossier_json = '{"human_stress_result": {"scenario_name": "Kịch bản riêng của Nguyễn Văn A"}}'::jsonb,
                completed_at = NOW()
            WHERE run_id = %s
            """,
            (od_run.run_id,),
        )
        conn.commit()

    # 2. ALERT_EVENT run resumed by uid (user UUID inside resume_payload_json)
    alert_run, _ = store.upsert_alert_run(
        ticker="HPG",
        snapshot_id="snap_pdpl",
        as_of_date=date(2026, 3, 31),
        dedup_key=f"pdpl_alert_{uid.hex}",
        trigger_event_id=None,
    )
    with psycopg.connect(app_dsn) as conn:
        conn.execute(
            """
            UPDATE forensic_investigation_runs
            SET resume_payload_json = %s::jsonb,
                status = 'COMPLETED',
                completed_at = NOW()
            WHERE run_id = %s
            """,
            (
                f'{{"action": "APPROVE", "resumed_by_user_id": "{uid}"}}',
                alert_run.run_id,
            ),
        )
        conn.commit()

    # 3. Active RUNNING ON_DEMAND run owned by worker lease
    running_run, _ = store.create_on_demand_run(
        ticker="VNM",
        snapshot_id="snap_pdpl",
        as_of_date=date(2026, 3, 31),
        dedup_key=f"pdpl_run_{uid.hex}",
        requested_by_user_id=uid,
        trigger_event_id=None,
        include_pdf=False,
        hitl_enabled=False,
    )
    claimed = store.claim_next_run(lease_owner="worker-pdpl")
    assert claimed is not None and claimed.run_id == running_run.run_id

    # Execute PDPL erasure!
    app_store.erase_user_and_anonymize_audit(user_id=uid, erased_at=datetime.now(UTC))

    # Verify ON_DEMAND scenario_name redacted
    od_after = store.get_run(od_run.run_id)
    assert od_after is not None
    assert od_after.requested_by_user_id is None
    assert od_after.dossier_json is not None
    assert od_after.dossier_json["human_stress_result"]["scenario_name"] == "[ERASED]"

    # Verify ALERT_EVENT resume_payload_json scrubbed of user_id
    alert_after = store.get_run(alert_run.run_id)
    assert alert_after is not None
    assert alert_after.resume_payload_json is None or str(uid) not in str(
        alert_after.resume_payload_json
    )

    # Verify stale worker cannot renew lease OR append steps after erasure
    assert (
        store.renew_lease(run_id=running_run.run_id, lease_owner="worker-pdpl") is False
    )
    step_written = store.append_step(
        RunStepInput(
            run_id=running_run.run_id,
            step_index=99,
            node_name="stale_node",
            result_sha256="0" * 64,
        ),
        lease_owner="worker-pdpl",
    )
    assert step_written is None
    assert store.list_steps(running_run.run_id) == []


def test_high04_high05_live_pg_priority_queue_and_released_budget_rereserve() -> None:
    app_dsn = os.environ["FININTEL_APP_PG_DSN"]
    store = PostgresForensicAgentStore(app_dsn)
    t0 = datetime(2026, 4, 1, 10, 0, tzinfo=UTC)
    uid1 = _insert_test_user(app_dsn, "RESEARCHER")
    uid2 = _insert_test_user(app_dsn, "RESEARCHER")

    alert_run, _ = store.upsert_alert_run(
        ticker="FPT",
        snapshot_id="snap_prio",
        as_of_date=date(2026, 3, 31),
        dedup_key="prio_alert_1",
        trigger_event_id=None,
        now=t0,
    )
    od_run, _ = store.create_on_demand_run(
        ticker="HPG",
        snapshot_id="snap_prio",
        as_of_date=date(2026, 3, 31),
        dedup_key="prio_od_1",
        requested_by_user_id=uid1,
        trigger_event_id=None,
        include_pdf=False,
        hitl_enabled=False,
        now=t0 + timedelta(seconds=5),
    )
    res_run, _ = store.create_on_demand_run(
        ticker="VNM",
        snapshot_id="snap_prio",
        as_of_date=date(2026, 3, 31),
        dedup_key="prio_res_1",
        requested_by_user_id=uid2,
        trigger_event_id=None,
        include_pdf=False,
        hitl_enabled=True,
        now=t0 + timedelta(seconds=10),
    )
    with psycopg.connect(app_dsn) as conn:
        conn.execute(
            "UPDATE forensic_investigation_runs SET status = 'RESUME_PENDING' WHERE run_id = %s",
            (res_run.run_id,),
        )
        conn.commit()

    first = store.claim_next_run(lease_owner="w1", now=t0 + timedelta(seconds=20))
    second = store.claim_next_run(lease_owner="w1", now=t0 + timedelta(seconds=21))
    third = store.claim_next_run(lease_owner="w1", now=t0 + timedelta(seconds=22))
    assert first is not None and first.run_id == res_run.run_id
    assert second is not None and second.run_id == od_run.run_id
    assert third is not None and third.run_id == alert_run.run_id

    # Reserve -> Release -> Re-reserve same run_id must NOT raise UniqueViolation
    r1 = store.try_reserve_budget(
        run_id=alert_run.run_id,
        day_bucket_key="day:2026-04-01:ALERT_EVENT",
        day_limit_usd=Decimal("10.00"),
        month_bucket_key="month:2026-04:ALL",
        month_limit_usd=Decimal("100.00"),
        reserve_usd=Decimal("0.025000"),
        now=t0,
    )
    assert r1.reserved is True
    store.release_budget_reservation(
        run_id=alert_run.run_id, now=t0 + timedelta(seconds=1)
    )
    r2 = store.try_reserve_budget(
        run_id=alert_run.run_id,
        day_bucket_key="day:2026-04-01:ALERT_EVENT",
        day_limit_usd=Decimal("10.00"),
        month_bucket_key="month:2026-04:ALL",
        month_limit_usd=Decimal("100.00"),
        reserve_usd=Decimal("0.025000"),
        now=t0 + timedelta(seconds=2),
    )
    assert r2.reserved is True
    assert r2.reservation is not None and r2.reservation.status == "HELD"
