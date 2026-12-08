"""Dedicated Async Leased SKIP LOCKED Forensic Agent Worker (`python -m finintel.agents.worker`).

Implements Spec v3 Go-Live hardening:
- B-01: Enforces ``FININTEL_REPO_L1_TABLE_CACHE=0`` (DuckDB pushdown ~20-40 MB, zero 650 MB L1 cache).
- B-03: Verifies ``LANGGRAPH_STRICT_MSGPACK=true`` at startup; runs ``AsyncPostgresSaver``
  over dedicated ``AsyncConnectionPool(search_path=langgraph_checkpoints,public)``.
- B-05: Reserves the 40% ``ALERT_EVENT`` daily PG budget pool at worker claim, degrading
  cleanly to ``DETERMINISTIC_ONLY`` ($0.00 LLM) when exhausted; reconciles or releases holds.
- B-06: Leased ``SKIP LOCKED`` queue (90s lease, 30s heartbeat, ``lease_owner`` fencing,
  30s lease reaper, 24h ``AWAITING_HUMAN`` expiry, daily 50-batch 7d ``adelete_thread`` GC).
- B-13: ``bind_telemetry_context(entry_point="agent_worker")``, OTel ``gen_ai.*`` spans,
  bounded-label Prometheus HTTP server on ``:9101`` (dedicated ``CollectorRegistry``),
  and liveness heartbeat file.

Verified Sources:
- Prometheus Python Client ``start_http_server`` (``prometheus-client==0.26.0``):
  https://prometheus.github.io/client_python/exporting/http/
- LangGraph ``Command(resume=...)`` & ``AsyncPostgresSaver.adelete_thread``:
  https://langchain-ai.github.io/langgraph/reference/checkpoints/
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import signal
import socket
import time
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal, Protocol, cast
from uuid import UUID, uuid4

import duckdb
import psycopg
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.types import Command
from prometheus_client import CollectorRegistry, Counter, start_http_server

from finintel.agents._graph_runtime import (
    HITL_EXPIRY_HOURS,
    ForensicGraphDeps,
    build_forensic_investigation_graph,
    create_async_checkpoint_pool,
    create_strict_postgres_checkpointer,
    run_with_psycopg_loop,
)
from finintel.agents._store_models import (
    ZERO_USD,
    ForensicAgentStoreProtocol,
    InvestigationRunRecord,
    RunCompletionUpdate,
    RunStepInput,
    utc_now,
)
from finintel.agents.budget import AgentBudgetManager
from finintel.agents.llm_adapter import ForensicLlmAdapter
from finintel.agents.schemas import VerifierStatus
from finintel.agents.state import ForensicGraphState
from finintel.agents.tools import SnapshotExpiredError
from finintel.auth._store import AuditLogRecord
from finintel.auth.passwords import sha256_hex
from finintel.config import resolve_runtime_config
from finintel.serving.observability import (
    bind_telemetry_context,
    configure_otel_tracing,
    configure_structured_logging,
    is_otel_enabled,
    trace_span,
)
from finintel.storage.ducklake_store import ensure_ducklake_attached
from finintel.storage.object_store import ObjectStoreConfig
from finintel.storage.repository import ParquetRepository
from finintel.workspace.audit import sanitize_audit_metadata

logger = logging.getLogger("finintel.agents.worker")

DEFAULT_LEASE_SECONDS = 90
DEFAULT_HEARTBEAT_INTERVAL_SECONDS = 30.0
DEFAULT_REAPER_INTERVAL_SECONDS = 30.0
DEFAULT_GC_INTERVAL_SECONDS = 86_400.0
DEFAULT_POLL_INTERVAL_SECONDS = 1.0
DEFAULT_MAX_CONCURRENCY = 2
DEFAULT_METRICS_PORT = 9101
DEFAULT_HEARTBEAT_FILE = Path("/tmp/finintel_agent_heartbeat")
DEFAULT_GC_RETENTION_DAYS = 7
DEFAULT_GC_BATCH_SIZE = 50


@dataclass(frozen=True, slots=True)
class WorkerMetrics:
    """Dedicated bounded-cardinality Prometheus registry for ``finintel-agent-worker``."""

    registry: CollectorRegistry
    runs_total: Counter
    tokens_total: Counter
    cost_usd_total: Counter
    verifier_repairs_total: Counter
    pdf_pages_routed_total: Counter
    enqueue_errors_total: Counter


def create_worker_metrics() -> WorkerMetrics:
    """Create bounded-label Prometheus counters (never attaching ticker/run_id/user_id)."""
    registry = CollectorRegistry()
    return WorkerMetrics(
        registry=registry,
        runs_total=Counter(
            "finintel_agent_runs_total",
            "Total completed/abstained/failed forensic investigation runs.",
            labelnames=("trigger_type", "execution_mode", "verifier_status"),
            registry=registry,
        ),
        tokens_total=Counter(
            "finintel_agent_tokens_total",
            "Total LLM tokens consumed by the forensic investigation worker.",
            labelnames=("direction",),
            registry=registry,
        ),
        cost_usd_total=Counter(
            "finintel_agent_cost_usd_total",
            "Cumulative estimated USD cost of LLM calls in the forensic worker.",
            registry=registry,
        ),
        verifier_repairs_total=Counter(
            "finintel_agent_verifier_repairs_total",
            "Total Symbolic Certifier repair turns triggered before certification.",
            registry=registry,
        ),
        pdf_pages_routed_total=Counter(
            "finintel_agent_pdf_pages_routed_total",
            "Total disclosure PDF/fallback pages routed by mode.",
            labelnames=("mode",),
            registry=registry,
        ),
        enqueue_errors_total=Counter(
            "finintel_agent_enqueue_errors_total",
            "Total worker claim/execution/reaper error events.",
            registry=registry,
        ),
    )


def verify_strict_msgpack_env() -> None:
    """Fail fast at worker startup unless ``LANGGRAPH_STRICT_MSGPACK=true`` (B-03)."""
    if os.environ.get("LANGGRAPH_STRICT_MSGPACK", "").strip().lower() != "true":
        raise RuntimeError(
            "Worker requires LANGGRAPH_STRICT_MSGPACK=true before starting LangGraph runtime."
        )


_DUCKDB_MEM_LIMIT_RE = re.compile(
    r"^\d+(?:\.\d+)?(?:B|KB|MB|GB|TB|KIB|MIB|GIB|TIB)$", re.IGNORECASE
)


def resolve_worker_pg_dsn() -> str:
    """Resolve least-privilege ``FININTEL_AGENT_APP_PG_DSN`` with connect_timeout=5."""
    from finintel.agents._pg_store import resolve_agent_app_pg_dsn

    dsn = resolve_agent_app_pg_dsn()
    if not dsn:
        raise RuntimeError(
            "FININTEL_AGENT_APP_PG_DSN (or FININTEL_APP_PG_DSN) must be set for agent-worker."
        )
    return dsn


def _touch_heartbeat(path: Path | None) -> None:
    if path is None:
        return
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"{utc_now().isoformat()}\n", encoding="utf-8")
    except OSError:
        pass


def _extract_interrupt_payload(
    graph_result: Mapping[str, Any],
) -> dict[str, Any] | None:
    raw = graph_result.get("__interrupt__")
    if not raw:
        return None
    if isinstance(raw, (list, tuple)) and raw:
        first = raw[0]
        val = getattr(first, "value", first)
        if isinstance(val, Mapping):
            return dict(val)
    if isinstance(raw, Mapping):
        return dict(raw)
    return {}


class AuditLogAppenderProtocol(Protocol):
    """Minimal append-only audit contract satisfied by both full stores and insert-only writers."""

    def append_audit_log(
        self,
        *,
        actor_user_id: UUID | None,
        actor_subject_hash: str,
        actor_role: str,
        action: str,
        resource_type: str,
        resource_id: str,
        outcome: str,
        ip_hash: str,
        metadata_json: dict[str, object],
    ) -> AuditLogRecord: ...


class InsertOnlyPostgresAuditWriter:
    """INSERT-only PostgreSQL audit writer compatible with least-privilege ``finintel_agent_worker``.

    Avoids ``RETURNING`` (which requires ``SELECT`` privilege in PostgreSQL) because
    ``finintel_agent_worker`` intentionally holds ``INSERT`` only on ``user_audit_logs``.
    """

    def __init__(self, dsn: str) -> None:
        self._dsn = dsn

    def append_audit_log(
        self,
        *,
        actor_user_id: UUID | None,
        actor_subject_hash: str,
        actor_role: str,
        action: str,
        resource_type: str,
        resource_id: str,
        outcome: str,
        ip_hash: str,
        metadata_json: dict[str, object],
    ) -> AuditLogRecord:
        payload = json.dumps(metadata_json, ensure_ascii=False)
        with psycopg.connect(self._dsn, connect_timeout=5) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO user_audit_logs (
                        actor_user_id, actor_subject_hash, actor_role, action,
                        resource_type, resource_id, outcome, ip_hash, metadata_json
                    )
                    VALUES (
                        %(actor_user_id)s, %(actor_subject_hash)s, %(actor_role)s, %(action)s,
                        %(resource_type)s, %(resource_id)s, %(outcome)s, %(ip_hash)s, %(metadata_json)s::jsonb
                    )
                    """,
                    {
                        "actor_user_id": actor_user_id,
                        "actor_subject_hash": actor_subject_hash,
                        "actor_role": actor_role,
                        "action": action,
                        "resource_type": resource_type,
                        "resource_id": resource_id,
                        "outcome": outcome,
                        "ip_hash": ip_hash,
                        "metadata_json": payload,
                    },
                )
            conn.commit()
        return AuditLogRecord(
            audit_id=0,
            actor_user_id=actor_user_id,
            actor_subject_hash=actor_subject_hash,
            actor_role=actor_role,
            action=action,
            resource_type=resource_type,
            resource_id=resource_id,
            outcome=outcome,
            ip_hash=ip_hash,
            metadata_json=dict(metadata_json),
            created_at=utc_now(),
        )


def _attach_ducklake_read_only_for_worker(
    conn: duckdb.DuckDBPyConnection,
    repository: ParquetRepository,
) -> None:
    """Attach the configured DuckLake catalog in ``READ_ONLY`` mode when enabled."""
    if repository._backend == "parquet":
        return
    lake_data = repository._find_ducklake_catalog()
    if lake_data is None:
        if repository._backend == "ducklake":
            raise FileNotFoundError(
                "DuckLake catalog was explicitly configured but could not be located."
            )
        return
    object_store = ObjectStoreConfig.from_env()
    if object_store.is_remote:
        object_store.attach_remote_ducklake(
            conn,
            catalog_alias=repository._catalog_alias,
            catalog_driver=repository._catalog_driver,
            postgres_dsn_env=repository._postgres_dsn_env,
            read_only=True,
        )
        return
    ensure_ducklake_attached(
        conn,
        data_path=lake_data,
        catalog_alias=repository._catalog_alias,
        catalog_driver=repository._catalog_driver,
        postgres_dsn_env=repository._postgres_dsn_env,
        read_only=True,
    )


class ForensicAgentWorker:
    """Async leased ``SKIP LOCKED`` worker driving ``ForensicInvestigationGraph``."""

    def __init__(
        self,
        *,
        store: ForensicAgentStoreProtocol,
        repository: ParquetRepository,
        llm_adapter: ForensicLlmAdapter,
        checkpointer: BaseCheckpointSaver[Any],
        budget_manager: AgentBudgetManager | None = None,
        audit_store: AuditLogAppenderProtocol | None = None,
        duckdb_conn: duckdb.DuckDBPyConnection | None = None,
        port_data_root: Path | None = None,
        lease_owner: str | None = None,
        lease_seconds: int = DEFAULT_LEASE_SECONDS,
        heartbeat_interval_seconds: float = DEFAULT_HEARTBEAT_INTERVAL_SECONDS,
        reaper_interval_seconds: float = DEFAULT_REAPER_INTERVAL_SECONDS,
        gc_interval_seconds: float = DEFAULT_GC_INTERVAL_SECONDS,
        poll_interval_seconds: float = DEFAULT_POLL_INTERVAL_SECONDS,
        max_concurrency: int = DEFAULT_MAX_CONCURRENCY,
        heartbeat_path: Path | None = None,
        metrics: WorkerMetrics | None = None,
    ) -> None:
        self.store = store
        self.repository = repository
        self.llm_adapter = llm_adapter
        self.checkpointer = checkpointer
        self.budget_manager = budget_manager or AgentBudgetManager(store)
        self.audit_store = audit_store
        self.duckdb_conn = duckdb_conn
        self.port_data_root = port_data_root
        self.lease_owner = lease_owner or (
            f"{socket.gethostname()}:{os.getpid()}:{uuid4().hex[:8]}"
        )
        self.lease_seconds = max(15, int(lease_seconds))
        self.heartbeat_interval_seconds = max(1.0, float(heartbeat_interval_seconds))
        self.reaper_interval_seconds = max(1.0, float(reaper_interval_seconds))
        self.gc_interval_seconds = max(60.0, float(gc_interval_seconds))
        self.poll_interval_seconds = max(0.05, float(poll_interval_seconds))
        self.heartbeat_path = heartbeat_path
        self.metrics = metrics or create_worker_metrics()
        self._semaphore = asyncio.Semaphore(max(1, int(max_concurrency)))
        self._stop_event = asyncio.Event()

    def request_stop(self) -> None:
        self._stop_event.set()

    async def _lease_heartbeat_loop(
        self, run_id: UUID, graph_task: asyncio.Task[Any] | None = None
    ) -> None:
        while True:
            await asyncio.sleep(self.heartbeat_interval_seconds)
            renewed = await asyncio.to_thread(
                self.store.renew_lease,
                run_id=run_id,
                lease_owner=self.lease_owner,
                lease_seconds=self.lease_seconds,
            )
            if not renewed:
                logger.warning(
                    "agent_lease_lost run_id=%s lease_owner=%s",
                    run_id,
                    self.lease_owner,
                )
                if graph_task is not None and not graph_task.done():
                    graph_task.cancel()
                return

    async def execute_claimed_run(self, run: InvestigationRunRecord) -> str:
        """Execute one already-claimed ``InvestigationRunRecord`` with lease fencing."""
        started = time.perf_counter()
        is_resume = (
            run.resume_payload_json is not None
            and run.interrupt_payload_json is not None
        )
        effective_mode = run.execution_mode

        # B-05: Reserve 40% ALERT_EVENT pool at worker claim; auto-degrade on exhaustion.
        if (
            not is_resume
            and run.trigger_type == "ALERT_EVENT"
            and effective_mode == "LLM_CERTIFIED"
        ):
            decision = await asyncio.to_thread(
                self.budget_manager.reserve_for_run,
                run_id=run.run_id,
                trigger_type="ALERT_EVENT",
            )
            if not decision.allowed:
                effective_mode = "DETERMINISTIC_ONLY"
                await asyncio.to_thread(
                    self.store.set_run_execution_mode,
                    run_id=run.run_id,
                    lease_owner=self.lease_owner,
                    execution_mode="DETERMINISTIC_ONLY",
                )

        existing_step_count = len(
            await asyncio.to_thread(self.store.list_steps, run.run_id)
        )
        step_counter = [existing_step_count]
        incurred_cost = [run.estimated_cost_usd]

        def _track_llm_cost(delta_usd: Decimal) -> None:
            if delta_usd > ZERO_USD:
                incurred_cost[0] += delta_usd

        def _persist_step(step_dict: dict[str, Any]) -> None:
            step_counter[0] += 1
            self.store.append_step(
                RunStepInput(
                    run_id=run.run_id,
                    step_index=step_counter[0],
                    node_name=str(step_dict.get("node_name") or "graph_node"),
                    result_sha256=str(step_dict.get("result_sha256") or ("0" * 64)),
                    tool_name=(
                        str(step_dict["tool_name"])
                        if step_dict.get("tool_name") is not None
                        else None
                    ),
                    tool_args_json=(
                        dict(step_dict["tool_args_json"])
                        if isinstance(step_dict.get("tool_args_json"), Mapping)
                        else {}
                    ),
                    result_summary_json=(
                        dict(step_dict["result_summary_json"])
                        if isinstance(step_dict.get("result_summary_json"), Mapping)
                        else {}
                    ),
                    latency_ms=int(step_dict.get("latency_ms") or 0),
                ),
                lease_owner=self.lease_owner,
            )

        def _audit_escalation(
            actor_uid: UUID | None,
            action_name: str,
            escalation_id: UUID,
            ticker_val: str,
        ) -> None:
            if self.audit_store is None:
                return
            try:
                subject_hash = (
                    sha256_hex(str(actor_uid))
                    if actor_uid is not None
                    else sha256_hex("anonymous")
                )
                self.audit_store.append_audit_log(
                    actor_user_id=actor_uid,
                    actor_subject_hash=subject_hash,
                    actor_role="INTERNAL_OPS",
                    action=action_name.strip().upper(),
                    resource_type="forensic_escalation",
                    resource_id=str(escalation_id),
                    outcome="SUCCESS",
                    ip_hash="",
                    metadata_json=sanitize_audit_metadata(
                        {"run_id": str(run.run_id), "ticker": ticker_val}
                    ),
                )
            except Exception as exc:
                logger.warning(
                    "agent_escalation_audit_failed run_id=%s error=%s",
                    run.run_id,
                    type(exc).__name__,
                )

        deps = ForensicGraphDeps(
            repository=self.repository,
            llm_adapter=self.llm_adapter,
            store=self.store,
            duckdb_conn=self.duckdb_conn,
            port_data_root=self.port_data_root,
            on_step=_persist_step,
            on_escalation_audit=_audit_escalation,
            on_llm_cost=_track_llm_cost,
        )
        graph = build_forensic_investigation_graph(deps, checkpointer=self.checkpointer)
        config = {"configurable": {"thread_id": run.thread_id}}

        async def _invoke_graph() -> Any:
            if is_resume:
                return await graph.ainvoke(
                    Command(resume=dict(run.resume_payload_json or {})),
                    config=config,
                )
            initial_state: ForensicGraphState = {
                "run_id": str(run.run_id),
                "thread_id": run.thread_id,
                "ticker": run.ticker,
                "snapshot_id": run.snapshot_id,
                "as_of_date": run.as_of_date.isoformat(),
                "trigger_type": run.trigger_type,
                "include_pdf": run.include_pdf,
                "hitl_enabled": run.hitl_enabled,
                "execution_mode": effective_mode,
            }
            return await graph.ainvoke(initial_state, config=config)

        async def _cleanup_checkpoint_if_cancelled() -> InvestigationRunRecord | None:
            latest = await asyncio.to_thread(self.store.get_run, run.run_id)
            if latest is None or latest.status == "CANCELLED":
                try:
                    await self.checkpointer.adelete_thread(run.thread_id)
                except Exception:
                    pass
            return latest

        graph_task: asyncio.Task[Any] = asyncio.create_task(_invoke_graph())
        hb_task = asyncio.create_task(
            self._lease_heartbeat_loop(run.run_id, graph_task)
        )
        try:
            with (
                bind_telemetry_context(
                    entry_point="agent_worker",
                    run_id=str(run.run_id),
                    snapshot_id=run.snapshot_id,
                ),
                trace_span(
                    "finintel.agent.run",
                    {
                        "agent.trigger_type": run.trigger_type,
                        "agent.execution_mode": effective_mode,
                        "agent.is_resume": is_resume,
                    },
                ),
            ):
                result = await graph_task

            elapsed_ms = int((time.perf_counter() - started) * 1000)
            result_map: Mapping[str, Any] = (
                result if isinstance(result, Mapping) else {}
            )
            in_tokens = int(result_map.get("input_tokens") or 0)
            out_tokens = int(result_map.get("output_tokens") or 0)
            cost_usd = max(
                Decimal(str(result_map.get("estimated_cost_usd_str") or "0")),
                incurred_cost[0],
            )
            model_id = (
                str(result_map["model_id"])
                if result_map.get("model_id") is not None
                else run.model_id
            )
            ledger = (
                dict(result_map["evidence_ledger"])
                if isinstance(result_map.get("evidence_ledger"), Mapping)
                else (run.evidence_ledger_json or {})
            )

            # Check whether LangGraph paused at human_review_interrupt_node.
            delta_in = max(0, in_tokens - run.input_tokens)
            delta_out = max(0, out_tokens - run.output_tokens)
            delta_cost = max(ZERO_USD, cost_usd - run.estimated_cost_usd)

            interrupt_payload = _extract_interrupt_payload(result_map)
            if interrupt_payload is not None:
                expires_at = utc_now() + timedelta(hours=HITL_EXPIRY_HOURS)
                marked = await asyncio.to_thread(
                    self.store.mark_awaiting_human,
                    run_id=run.run_id,
                    lease_owner=self.lease_owner,
                    interrupt_payload_json=interrupt_payload,
                    evidence_ledger_json=ledger,
                    awaiting_human_expires_at=expires_at,
                    model_id=model_id,
                    input_tokens=in_tokens,
                    output_tokens=out_tokens,
                    estimated_cost_usd=cost_usd,
                )
                if marked:
                    self._record_token_and_pdf_metrics(
                        result_map,
                        delta_in,
                        delta_out,
                        delta_cost,
                        include_pre_interrupt_counters=not is_resume,
                    )
                    return "AWAITING_HUMAN"
                await _cleanup_checkpoint_if_cancelled()
                return "LEASE_LOST"

            final_status = cast(
                Literal["COMPLETED", "ABSTAINED", "FAILED"],
                str(result_map.get("final_status") or "COMPLETED"),
            )
            verifier_status = cast(
                VerifierStatus,
                str(result_map.get("verifier_status") or "CERTIFIED"),
            )
            final_mode = cast(
                Literal["LLM_CERTIFIED", "DETERMINISTIC_ONLY"],
                str(result_map.get("execution_mode") or effective_mode),
            )
            final_dossier = (
                dict(result_map["final_dossier"])
                if isinstance(result_map.get("final_dossier"), Mapping)
                else None
            )
            comp_passed = bool(result_map.get("compliance_passed", True))
            completed = await asyncio.to_thread(
                self.store.complete_run,
                run_id=run.run_id,
                lease_owner=self.lease_owner,
                update=RunCompletionUpdate(
                    status=final_status,
                    dossier_json=final_dossier,
                    evidence_ledger_json=ledger,
                    verifier_status=verifier_status,
                    compliance_passed=comp_passed,
                    model_id=model_id,
                    input_tokens=in_tokens,
                    output_tokens=out_tokens,
                    estimated_cost_usd=cost_usd,
                    elapsed_ms=elapsed_ms,
                    execution_mode=final_mode,
                ),
            )
            if completed:
                if final_mode == "DETERMINISTIC_ONLY" and cost_usd == ZERO_USD:
                    await asyncio.to_thread(
                        self.budget_manager.release_run, run_id=run.run_id
                    )
                else:
                    await asyncio.to_thread(
                        self.budget_manager.reconcile_run,
                        run_id=run.run_id,
                        actual_usd=cost_usd,
                    )
                self._record_token_and_pdf_metrics(
                    result_map,
                    delta_in,
                    delta_out,
                    delta_cost,
                    include_pre_interrupt_counters=not is_resume,
                )
                self.metrics.runs_total.labels(
                    trigger_type=run.trigger_type,
                    execution_mode=final_mode,
                    verifier_status=verifier_status,
                ).inc()
                return final_status
            await _cleanup_checkpoint_if_cancelled()
            return "LEASE_LOST"

        except asyncio.CancelledError:
            latest = await _cleanup_checkpoint_if_cancelled()
            if latest is None or latest.status in (
                "COMPLETED",
                "ABSTAINED",
                "FAILED",
                "CANCELLED",
            ):
                await asyncio.to_thread(
                    self._settle_or_release_budget,
                    run_id=run.run_id,
                    spent_usd=incurred_cost[0],
                )
            return "LEASE_LOST"

        except SnapshotExpiredError:
            elapsed_ms = int((time.perf_counter() - started) * 1000)
            marked_failed = await asyncio.to_thread(
                self.store.complete_run,
                run_id=run.run_id,
                lease_owner=self.lease_owner,
                update=RunCompletionUpdate(
                    status="FAILED",
                    estimated_cost_usd=incurred_cost[0],
                    elapsed_ms=elapsed_ms,
                    error_code="SNAPSHOT_EXPIRED",
                ),
            )
            if marked_failed:
                await asyncio.to_thread(
                    self._settle_or_release_budget,
                    run_id=run.run_id,
                    spent_usd=incurred_cost[0],
                )
            self.metrics.enqueue_errors_total.inc()
            return "FAILED"

        except Exception as exc:
            elapsed_ms = int((time.perf_counter() - started) * 1000)
            logger.exception(
                "agent_worker_run_failed run_id=%s error=%s",
                run.run_id,
                type(exc).__name__,
            )
            self.metrics.enqueue_errors_total.inc()
            if run.attempt_count >= run.max_attempts:
                marked_failed = await asyncio.to_thread(
                    self.store.complete_run,
                    run_id=run.run_id,
                    lease_owner=self.lease_owner,
                    update=RunCompletionUpdate(
                        status="FAILED",
                        estimated_cost_usd=incurred_cost[0],
                        elapsed_ms=elapsed_ms,
                        error_code="SERVICE_UNAVAILABLE",
                    ),
                )
                if marked_failed:
                    await asyncio.to_thread(
                        self._settle_or_release_budget,
                        run_id=run.run_id,
                        spent_usd=incurred_cost[0],
                    )
            else:
                await asyncio.to_thread(
                    self.store.requeue_for_retry,
                    run_id=run.run_id,
                    lease_owner=self.lease_owner,
                    retry_backoff_seconds=15,
                    incurred_cost_usd=incurred_cost[0],
                )
            return "FAILED"

        finally:
            if not graph_task.done():
                graph_task.cancel()
            hb_task.cancel()
            try:
                await hb_task
            except asyncio.CancelledError:
                pass

    def _settle_or_release_budget(self, *, run_id: UUID, spent_usd: Decimal) -> None:
        if spent_usd > ZERO_USD:
            self.budget_manager.reconcile_run(run_id=run_id, actual_usd=spent_usd)
        else:
            self.budget_manager.release_run(run_id=run_id)

    def _record_token_and_pdf_metrics(
        self,
        result_map: Mapping[str, Any],
        in_tokens: int,
        out_tokens: int,
        cost_usd: Decimal,
        *,
        include_pre_interrupt_counters: bool = True,
    ) -> None:
        if in_tokens > 0:
            self.metrics.tokens_total.labels(direction="input").inc(in_tokens)
        if out_tokens > 0:
            self.metrics.tokens_total.labels(direction="output").inc(out_tokens)
        if cost_usd > ZERO_USD:
            self.metrics.cost_usd_total.inc(float(cost_usd))
        if not include_pre_interrupt_counters:
            return
        repairs = int(result_map.get("repair_count") or 0)
        if repairs > 0:
            self.metrics.verifier_repairs_total.inc(repairs)
        pdf_ext = result_map.get("pdf_extract")
        if isinstance(pdf_ext, Mapping):
            mode = str(pdf_ext.get("extraction_mode") or "TEXT")
            routed = pdf_ext.get("routed_pages")
            count = len(routed) if isinstance(routed, list) else 0
            if count > 0:
                self.metrics.pdf_pages_routed_total.labels(mode=mode).inc(count)

    async def process_one_run(self) -> str | None:
        """Claim and execute at most one queued run (deterministic test helper)."""
        run = await asyncio.to_thread(
            self.store.claim_next_run,
            lease_owner=self.lease_owner,
            lease_seconds=self.lease_seconds,
        )
        if run is None:
            return None
        return await self.execute_claimed_run(run)

    async def run_reaper_cycle(self) -> tuple[int, int, int]:
        """Reap expired leases (requeue or fail+release budget) and expire 24h HITL runs."""
        requeued, exhausted = await asyncio.to_thread(
            self.store.reap_expired_leases, retry_backoff_seconds=30
        )
        for rid in exhausted:
            rec = await asyncio.to_thread(self.store.get_run, rid)
            spent = rec.estimated_cost_usd if rec is not None else ZERO_USD
            await asyncio.to_thread(
                self._settle_or_release_budget, run_id=rid, spent_usd=spent
            )
        expired_hitl = await asyncio.to_thread(self.store.expire_awaiting_human_runs)
        for rid in expired_hitl:
            rec = await asyncio.to_thread(self.store.get_run, rid)
            spent = rec.estimated_cost_usd if rec is not None else ZERO_USD
            await asyncio.to_thread(
                self._settle_or_release_budget, run_id=rid, spent_usd=spent
            )
        return len(requeued), len(exhausted), len(expired_hitl)

    async def run_checkpoint_gc_cycle(
        self,
        *,
        retention_days: int = DEFAULT_GC_RETENTION_DAYS,
        batch_size: int = DEFAULT_GC_BATCH_SIZE,
    ) -> int:
        """Delete LangGraph checkpoints for terminal runs older than ``retention_days``."""
        cutoff = utc_now() - timedelta(days=max(1, retention_days))
        thread_ids = await asyncio.to_thread(
            self.store.list_terminal_threads_for_gc,
            older_than=cutoff,
            limit=batch_size,
        )
        deleted = 0
        for tid in thread_ids:
            try:
                await self.checkpointer.adelete_thread(tid)
                deleted += 1
            except Exception as exc:
                logger.warning(
                    "agent_checkpoint_gc_failed thread_id=%s error=%s",
                    tid,
                    type(exc).__name__,
                )
        return deleted

    async def run_forever(self) -> None:
        """Main polling, reaper, GC, and heartbeat loop until stopped."""
        active_tasks: set[asyncio.Task[Any]] = set()
        last_reap = 0.0
        last_gc = 0.0

        while not self._stop_event.is_set():
            now_mono = time.monotonic()
            _touch_heartbeat(self.heartbeat_path)

            if now_mono - last_reap >= self.reaper_interval_seconds:
                try:
                    await self.run_reaper_cycle()
                except Exception as exc:
                    self.metrics.enqueue_errors_total.inc()
                    logger.warning("agent_reaper_error error=%s", type(exc).__name__)
                last_reap = now_mono

            if now_mono - last_gc >= self.gc_interval_seconds:
                try:
                    await self.run_checkpoint_gc_cycle()
                except Exception as exc:
                    self.metrics.enqueue_errors_total.inc()
                    logger.warning("agent_gc_error error=%s", type(exc).__name__)
                last_gc = now_mono

            if self._semaphore.locked():
                await asyncio.sleep(self.poll_interval_seconds)
                continue

            run = await asyncio.to_thread(
                self.store.claim_next_run,
                lease_owner=self.lease_owner,
                lease_seconds=self.lease_seconds,
            )
            if run is None:
                await asyncio.sleep(self.poll_interval_seconds)
                continue

            await self._semaphore.acquire()

            async def _run_guarded(claimed: InvestigationRunRecord) -> None:
                try:
                    await self.execute_claimed_run(claimed)
                finally:
                    self._semaphore.release()

            task = asyncio.create_task(_run_guarded(run))
            active_tasks.add(task)
            task.add_done_callback(active_tasks.discard)

        if active_tasks:
            await asyncio.gather(*active_tasks, return_exceptions=True)


async def _run_worker_main() -> None:
    verify_strict_msgpack_env()
    os.environ.setdefault("FININTEL_REPO_L1_TABLE_CACHE", "0")
    configure_structured_logging()
    if is_otel_enabled():
        configure_otel_tracing(service_name="finintel-agent-worker")

    pg_dsn = resolve_worker_pg_dsn()
    metrics = create_worker_metrics()
    metrics_port = int(
        os.getenv("FININTEL_AGENT_METRICS_PORT", str(DEFAULT_METRICS_PORT))
    )
    if metrics_port > 0:
        start_http_server(metrics_port, addr="0.0.0.0", registry=metrics.registry)

    from finintel.agents._pg_store import PostgresForensicAgentStore

    store = PostgresForensicAgentStore(pg_dsn)
    audit_store = InsertOnlyPostgresAuditWriter(pg_dsn)
    runtime_cfg = resolve_runtime_config()
    repo = ParquetRepository.from_runtime_config(runtime_cfg)
    duck_conn = duckdb.connect(":memory:")
    duck_conn.execute(
        f"SET threads = {max(1, int(os.getenv('FININTEL_DUCKDB_THREADS', '1')))}"
    )
    mem_lim = os.getenv("FININTEL_DUCKDB_MEMORY_LIMIT", "256MB").strip()
    if mem_lim:
        if not _DUCKDB_MEM_LIMIT_RE.fullmatch(mem_lim):
            raise ValueError(f"Invalid FININTEL_DUCKDB_MEMORY_LIMIT value: {mem_lim!r}")
        duck_conn.execute(f"SET memory_limit = '{mem_lim}'")
    _attach_ducklake_read_only_for_worker(duck_conn, repo)

    llm_adapter = ForensicLlmAdapter()
    if llm_adapter.provider == "gemini" and not (
        os.getenv("GEMINI_API_KEY", "").strip()
        or os.getenv("GOOGLE_API_KEY", "").strip()
    ):
        logger.error(
            "agent_worker_missing_api_key provider=gemini; runs will degrade to DETERMINISTIC_ONLY"
        )
    elif (
        llm_adapter.provider == "openai" and not os.getenv("OPENAI_API_KEY", "").strip()
    ):
        logger.error(
            "agent_worker_missing_api_key provider=openai; runs will degrade to DETERMINISTIC_ONLY"
        )

    hb_raw = os.getenv(
        "FININTEL_AGENT_HEARTBEAT_PATH", str(DEFAULT_HEARTBEAT_FILE)
    ).strip()
    hb_path = Path(hb_raw) if hb_raw else None

    pool = create_async_checkpoint_pool(pg_dsn)
    await pool.open()
    try:
        checkpointer = create_strict_postgres_checkpointer(pool)
        await checkpointer.setup()
        worker = ForensicAgentWorker(
            store=store,
            repository=repo,
            llm_adapter=llm_adapter,
            checkpointer=checkpointer,
            audit_store=audit_store,
            duckdb_conn=duck_conn,
            heartbeat_path=hb_path,
            metrics=metrics,
        )
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                loop.add_signal_handler(sig, worker.request_stop)
            except NotImplementedError:
                pass
        _touch_heartbeat(hb_path)
        logger.info(
            "agent_worker_started lease_owner=%s metrics_port=%s",
            worker.lease_owner,
            metrics_port,
        )
        await worker.run_forever()
    finally:
        await pool.close()
        duck_conn.close()


def main() -> int:
    """CLI entrypoint for ``python -m finintel.agents.worker``."""
    run_with_psycopg_loop(_run_worker_main())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
