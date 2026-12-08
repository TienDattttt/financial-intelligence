"""Live PostgreSQL 16 + AsyncPostgresSaver E2E integration tests for FinIntel V4 Agent.

Exercises:
1. Real ``AsyncConnectionPool(search_path=langgraph_checkpoints,public)`` +
   ``AsyncPostgresSaver(pool, serde=JsonPlusSerializer(pickle_fallback=False,
   allowed_msgpack_modules=None))`` with ``LANGGRAPH_STRICT_MSGPACK=true``.
2. Full HITL lifecycle: ``PENDING -> AWAITING_HUMAN`` (checkpointed in PG) ->
   snapshot GC (deleted from disk) -> ``Command(resume=ADJUST_STRESS +
   approve_ops_qa_ticket=True)`` -> ``COMPLETED`` ($0 LLM in-memory stress +
   ``check_active_ops_user`` + ``forensic_ops_escalations`` + ``user_audit_logs``).
3. Lease expiry reaper + ``lease_owner`` fencing on live PostgreSQL.
4. Daily checkpoint GC (``adelete_thread``) removing expired terminal checkpoints.
5. Pre-delete atomic PDPL erasure scrubbing ``ON_DEMAND`` runs AND deleting
   ``langgraph_checkpoints.*`` rows BEFORE ``DELETE FROM users`` (B-04).
"""

from __future__ import annotations

import os
import shutil
from datetime import date, timedelta
from pathlib import Path
from uuid import UUID, uuid4

import psycopg
import pytest

from finintel.agents._graph_runtime import (
    create_async_checkpoint_pool,
    create_strict_postgres_checkpointer,
    run_with_psycopg_loop,
)
from finintel.agents._pg_store import PostgresForensicAgentStore
from finintel.agents._store_models import utc_now
from finintel.agents.llm_adapter import ForensicLlmAdapter
from finintel.agents.worker import (
    ForensicAgentWorker,
    InsertOnlyPostgresAuditWriter,
)
from finintel.auth._pg_store import PostgresAppStore
from finintel.auth.dependencies import UserRole
from finintel.auth.service import AuthService
from finintel.domain.compliance import CURRENT_CONSENT_POLICY_VERSION
from finintel.storage.repository import ParquetRepository
from tests.evals.agent_eval_suite import build_synthetic_eval_snapshot


def _create_pg_user(pg_dsn: str, *, role: UserRole) -> UUID:
    app_store = PostgresAppStore(pg_dsn)
    auth_svc = AuthService(app_store)
    prof = auth_svc.register(
        email=f"agent_{role.value.lower()}_{uuid4().hex[:8]}@finintel.vn",
        password="StrongPassword!2026",
        display_name=role.value,
        accepted_consent_version=CURRENT_CONSENT_POLICY_VERSION.version,
        accept_account_core=True,
    )
    with psycopg.connect(pg_dsn) as conn:
        conn.execute(
            "UPDATE users SET role = %s WHERE user_id = %s",
            (role.value, prof.user_id),
        )
        conn.commit()
    return prof.user_id


def _count_checkpoints_for_thread(pg_dsn: str, thread_id: str) -> int:
    with psycopg.connect(pg_dsn) as conn:
        row = conn.execute(
            "SELECT COUNT(*) FROM langgraph_checkpoints.checkpoints WHERE thread_id = %s",
            (thread_id,),
        ).fetchone()
    return int(row[0]) if row is not None else 0


def test_postgres_async_checkpointer_hitl_resume_escalation_and_gc(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """E2E live PG: interrupt -> snapshot deleted -> resume in memory -> escalation + audit + GC."""
    monkeypatch.setenv("LANGGRAPH_STRICT_MSGPACK", "true")
    pg_dsn = os.environ["FININTEL_APP_PG_DSN"]
    ops_uid = _create_pg_user(pg_dsn, role=UserRole.INTERNAL_OPS)

    snap_dir = build_synthetic_eval_snapshot(
        tmp_path, snapshot_id="snap_pg_e2e_001", tt99_artifact_mode=True
    )
    repo = ParquetRepository(tmp_path, enable_table_data_cache=False)
    pg_store = PostgresForensicAgentStore(pg_dsn)
    app_store = PostgresAppStore(pg_dsn)

    async def _run() -> None:
        pool = create_async_checkpoint_pool(pg_dsn)
        await pool.open()
        try:
            checkpointer = create_strict_postgres_checkpointer(pool)
            await checkpointer.setup()
            worker = ForensicAgentWorker(
                store=pg_store,
                repository=repo,
                llm_adapter=ForensicLlmAdapter(provider="stub"),
                checkpointer=checkpointer,
                audit_store=InsertOnlyPostgresAuditWriter(pg_dsn),
                lease_owner="pg-e2e-worker-1",
            )

            run, created = pg_store.create_on_demand_run(
                ticker="EVL",
                snapshot_id="snap_pg_e2e_001",
                as_of_date=date(2026, 5, 1),
                dedup_key=f"pg-e2e-{uuid4().hex}",
                requested_by_user_id=ops_uid,
                trigger_event_id=None,
                include_pdf=False,
                hitl_enabled=True,
            )
            assert created is True

            # 1. Execute until HITL interrupt -> AWAITING_HUMAN + checkpoint in langgraph_checkpoints
            status_1 = await worker.process_one_run()
            assert status_1 == "AWAITING_HUMAN"
            assert _count_checkpoints_for_thread(pg_dsn, run.thread_id) > 0

            # 2. Simulate DuckLake 1h GC removing snapshot directory on disk
            shutil.rmtree(snap_dir)

            # 3. Submit HITL ADJUST_STRESS + INTERNAL_OPS escalation approval
            submit = pg_store.submit_human_resume(
                run_id=run.run_id,
                action="ADJUST_STRESS",
                idempotency_key=f"idem-{uuid4().hex[:8]}",
                resume_payload={
                    "action": "ADJUST_STRESS",
                    "stress_overrides": {
                        "scenario_name": "PG E2E Stress",
                        "revenue_shock_pct": -0.20,
                        "gross_margin_shock_pp": 0.0,
                        "interest_rate_shock_bps": 250.0,
                        "dso_shock_days": 0.0,
                        "dio_shock_days": 0.0,
                        "fx_depreciation_pct": 0.0,
                    },
                    "approve_ops_qa_ticket": True,
                    "resumed_by_user_id": str(ops_uid),
                    "resumed_by_role": "INTERNAL_OPS",
                },
            )
            assert submit.outcome == "ACCEPTED"

            # 4. Resume via AsyncPostgresSaver + Command(resume=...)
            status_2 = await worker.process_one_run()
            assert status_2 == "COMPLETED"
            done = pg_store.get_run(run.run_id)
            assert done is not None
            assert done.status == "COMPLETED"
            assert done.dossier_json is not None
            assert done.dossier_json["human_stress_result"]["evaluable"] is True

            escs, esc_total = pg_store.list_escalations(ticker="EVL")
            assert esc_total == 1
            assert escs[0].approved_by_user_id == ops_uid
            acked_esc = pg_store.patch_escalation(
                escalation_id=escs[0].escalation_id,
                status="ACKNOWLEDGED",
                resolution_note="Đã đối chiếu số liệu TT99.",
                resolved_by_user_id=ops_uid,
            )
            assert (
                acked_esc is not None
                and acked_esc.resolution_note == "Đã đối chiếu số liệu TT99."
            )
            closed_esc = pg_store.patch_escalation(
                escalation_id=escs[0].escalation_id,
                status="CLOSED",
                resolution_note=None,
                resolved_by_user_id=ops_uid,
            )
            assert closed_esc is not None and closed_esc.status == "CLOSED"
            assert closed_esc.resolution_note == "Đã đối chiếu số liệu TT99."
            audit_rows, audit_total = app_store.list_audit_logs_ops(
                limit=20,
                offset=0,
                action="FORENSIC_OPS_ESCALATION_APPROVED",
                actor_user_id=ops_uid,
            )
            assert audit_total == 1
            assert audit_rows[0].resource_type == "forensic_escalation"

            # 5. Age completed_at > 7d and verify checkpoint GC deletes thread
            with psycopg.connect(pg_dsn) as conn:
                conn.execute(
                    "UPDATE forensic_investigation_runs SET completed_at = %s WHERE run_id = %s",
                    (utc_now() - timedelta(days=9), run.run_id),
                )
                conn.commit()
            deleted_threads = await worker.run_checkpoint_gc_cycle(retention_days=7)
            assert deleted_threads >= 1
            assert _count_checkpoints_for_thread(pg_dsn, run.thread_id) == 0
        finally:
            await pool.close()

    run_with_psycopg_loop(_run())


def test_postgres_lease_fencing_reaper_and_pre_delete_pdpl_erasure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """E2E live PG: lease fencing/reaper + pre-delete PDPL erasure removing checkpoints."""
    monkeypatch.setenv("LANGGRAPH_STRICT_MSGPACK", "true")
    pg_dsn = os.environ["FININTEL_APP_PG_DSN"]
    researcher_uid = _create_pg_user(pg_dsn, role=UserRole.RESEARCHER)

    build_synthetic_eval_snapshot(tmp_path, snapshot_id="snap_pg_pdpl_001")
    repo = ParquetRepository(tmp_path, enable_table_data_cache=False)
    pg_store = PostgresForensicAgentStore(pg_dsn)
    app_store = PostgresAppStore(pg_dsn)

    async def _run() -> None:
        pool = create_async_checkpoint_pool(pg_dsn)
        await pool.open()
        try:
            checkpointer = create_strict_postgres_checkpointer(pool)
            await checkpointer.setup()
            worker = ForensicAgentWorker(
                store=pg_store,
                repository=repo,
                llm_adapter=ForensicLlmAdapter(provider="stub"),
                checkpointer=checkpointer,
                lease_owner="worker-a",
            )

            # Create HITL run that pauses and writes checkpoints
            run, _ = pg_store.create_on_demand_run(
                ticker="EVL",
                snapshot_id="snap_pg_pdpl_001",
                as_of_date=date(2026, 5, 1),
                dedup_key=f"pdpl-{uuid4().hex}",
                requested_by_user_id=researcher_uid,
                trigger_event_id=None,
                include_pdf=False,
                hitl_enabled=True,
            )
            assert await worker.process_one_run() == "AWAITING_HUMAN"
            assert _count_checkpoints_for_thread(pg_dsn, run.thread_id) > 0

            # Pre-delete PDPL erasure must scrub run AND delete checkpoints BEFORE deleting user
            app_store.erase_user_and_anonymize_audit(
                user_id=researcher_uid,
                erased_at=utc_now(),
            )
            assert app_store.get_user_by_id(researcher_uid) is None
            assert _count_checkpoints_for_thread(pg_dsn, run.thread_id) == 0
            scrubbed = pg_store.get_run(run.run_id)
            assert scrubbed is not None
            assert scrubbed.requested_by_user_id is None
            assert scrubbed.status == "CANCELLED"
            assert scrubbed.interrupt_payload_json is None
            assert scrubbed.dedup_key.startswith("erased:")

            # Lease fencing & reaper drill
            reap_run, _ = pg_store.upsert_alert_run(
                ticker="EVL",
                snapshot_id="snap_pg_pdpl_001",
                as_of_date=date(2026, 5, 1),
                dedup_key=f"reap-{uuid4().hex}",
                trigger_event_id=None,
                include_pdf=False,
            )
            claimed = pg_store.claim_next_run(
                lease_owner="dead-worker", lease_seconds=60
            )
            assert claimed is not None and claimed.run_id == reap_run.run_id
            # Stale lease owner cannot renew with wrong owner name
            assert (
                pg_store.renew_lease(run_id=reap_run.run_id, lease_owner="impostor")
                is False
            )
            # Backdate lease_expires_at -> reaper requeues to PENDING
            with psycopg.connect(pg_dsn) as conn:
                conn.execute(
                    "UPDATE forensic_investigation_runs SET lease_expires_at = %s WHERE run_id = %s",
                    (utc_now() - timedelta(minutes=5), reap_run.run_id),
                )
                conn.commit()
            requeued, exhausted, _ = await worker.run_reaper_cycle()
            assert requeued == 1
            assert exhausted == 0
        finally:
            await pool.close()

    run_with_psycopg_loop(_run())
