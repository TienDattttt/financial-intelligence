"""W3C Server-Sent Events (SSE) progress stream for Forensic Agent V4 runs (B13).

Import isolation invariant (Blocker B-11):
- Zero imports of ``langgraph*``, ``langchain*``, ``psycopg_pool``, ``pymupdf``, or ``fitz``.
- Uses only Python stdlib, Starlette/FastAPI ``StreamingResponse``, and platform schemas/store contracts.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable
import json
import time
from typing import TYPE_CHECKING
from uuid import UUID

from finintel.agents._store import (
    ForensicAgentStoreProtocol,
    InvestigationRunRecord,
    InvestigationStepRecord,
)
from finintel.agents.schemas import (
    TERMINAL_RUN_STATUSES,
    InvestigationDetailResponse,
)

if TYPE_CHECKING:
    from fastapi import Request
    from starlette.responses import StreamingResponse

_KEEPALIVE_INTERVAL_SECONDS = 15.0


def _format_sse_frame(
    *,
    event: str,
    data: dict[str, object],
    event_id: str | None = None,
) -> str:
    lines: list[str] = []
    if event_id is not None:
        lines.append(f"id: {event_id}")
    lines.append(f"event: {event}")
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    lines.append(f"data: {payload}")
    return "\n".join(lines) + "\n\n"


def _parse_initial_step_cursor(
    *, last_event_id_header: str | None, after_step_query: int | None
) -> int:
    cursor = max(0, int(after_step_query)) if after_step_query is not None else 0
    if last_event_id_header:
        cleaned = last_event_id_header.strip()
        if cleaned.isdigit():
            cursor = max(cursor, int(cleaned))
    return cursor


def _serialize_step_event(step: InvestigationStepRecord) -> dict[str, object]:
    return {
        "step_id": str(step.step_id),
        "run_id": str(step.run_id),
        "step_index": step.step_index,
        "node_name": step.node_name,
        "tool_name": step.tool_name,
        "result_sha256": step.result_sha256,
        "result_summary": dict(step.result_summary_json),
        "latency_ms": step.latency_ms,
        "created_at": step.created_at.isoformat(),
    }


def build_investigation_sse_response(
    *,
    request: Request,
    run_id: UUID,
    store: ForensicAgentStoreProtocol,
    render_detail_fn: Callable[
        [InvestigationRunRecord, list[InvestigationStepRecord]],
        InvestigationDetailResponse,
    ],
    after_step: int | None = None,
    poll_interval_seconds: float = 0.5,
    max_stream_seconds: float = 55.0,
) -> StreamingResponse:
    """Stream W3C SSE events (``status``, ``step``, ``complete``) for an authorized forensic run."""
    from starlette.responses import StreamingResponse

    initial_cursor = _parse_initial_step_cursor(
        last_event_id_header=request.headers.get("last-event-id"),
        after_step_query=after_step,
    )
    poll_sleep = max(0.05, float(poll_interval_seconds))
    max_duration = max(1.0, float(max_stream_seconds))

    async def _event_generator() -> AsyncIterator[str]:
        started = time.monotonic()
        last_keepalive = started
        last_status: str | None = None
        last_step_idx = initial_cursor

        while True:
            if await request.is_disconnected():
                break

            run = await asyncio.to_thread(store.get_run, run_id)
            if run is None:
                yield _format_sse_frame(
                    event="status",
                    data={"run_id": str(run_id), "status": "NOT_FOUND"},
                )
                break

            steps = await asyncio.to_thread(store.list_steps, run_id)
            ordered_steps = sorted(steps, key=lambda s: s.step_index)

            if run.status != last_status:
                last_status = run.status
                yield _format_sse_frame(
                    event="status",
                    data={
                        "run_id": str(run.run_id),
                        "ticker": run.ticker,
                        "snapshot_id": run.snapshot_id,
                        "status": run.status,
                        "updated_at": run.updated_at.isoformat(),
                    },
                )

            for step in ordered_steps:
                if step.step_index > last_step_idx:
                    last_step_idx = step.step_index
                    yield _format_sse_frame(
                        event="step",
                        event_id=str(step.step_index),
                        data=_serialize_step_event(step),
                    )

            if run.status in TERMINAL_RUN_STATUSES or run.status == "AWAITING_HUMAN":
                detail = render_detail_fn(run, ordered_steps)
                yield _format_sse_frame(
                    event="complete",
                    event_id=str(last_step_idx),
                    data=detail.model_dump(mode="json"),
                )
                break

            now_mono = time.monotonic()
            if now_mono - started >= max_duration:
                break
            if now_mono - last_keepalive >= _KEEPALIVE_INTERVAL_SECONDS:
                last_keepalive = now_mono
                yield ": keepalive\n\n"

            await asyncio.sleep(poll_sleep)

    return StreamingResponse(
        _event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-store, must-revalidate",
            "X-Accel-Buffering": "no",
        },
    )


__all__ = ["build_investigation_sse_response"]
