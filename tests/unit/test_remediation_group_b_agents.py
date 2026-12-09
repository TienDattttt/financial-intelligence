"""Unit tests for Group B Forensic Agent V4 PDF policy honesty (B8), bidirectional LLM failover, and SSE stream (B13)."""

from __future__ import annotations

import asyncio
from datetime import date
from decimal import Decimal
import json
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock
from uuid import uuid4

from fastapi.testclient import TestClient
from langchain_core.messages import HumanMessage
from pydantic import BaseModel
import pytest

from finintel.agents._store import (
    InMemoryForensicAgentStore,
    RunCompletionUpdate,
    RunStepInput,
)
from finintel.agents.llm_adapter import DEFAULT_GEMINI_MODEL, ForensicLlmAdapter
from finintel.agents.pdf_router import (
    is_vision_fallback_enabled,
    read_routed_disclosure_pdf,
)
from finintel.auth._store import InMemoryAppStore
from finintel.auth.dependencies import UserRole
from finintel.auth.passwords import hash_password, sha256_hex
from finintel.serving.api import create_app


def test_b8_scanned_pdf_always_reports_scanned_pdf_pii_policy_even_if_env_flag_set(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """B8: Setting FININTEL_AGENT_VISION_FALLBACK_ENABLED=true fails closed and still reports SCANNED_PDF_PII_POLICY."""
    from finintel.agents import pdf_router as pdf_mod

    monkeypatch.setenv("FININTEL_AGENT_VISION_FALLBACK_ENABLED", "true")
    assert is_vision_fallback_enabled() is False

    dummy_pdf = tmp_path / "scanned_filing.pdf"
    dummy_pdf.write_bytes(b"%PDF-1.4\n%scanned\n")

    async def _fake_subprocess(_path: Path, **_kw: Any) -> dict[str, Any]:
        return {
            "ok": True,
            "is_scanned": True,
            "pages": [],
        }

    monkeypatch.setattr(pdf_mod, "run_isolated_pdf_subprocess", _fake_subprocess)

    outcome = asyncio.run(
        read_routed_disclosure_pdf(
            MagicMock(),
            ticker="HPG",
            as_of=date(2026, 2, 10),
            llm_adapter=MagicMock(),
            local_pdf_path=dummy_pdf,
        )
    )
    assert outcome.extract is None
    assert outcome.scrubbed_pages == {}
    assert outcome.abstain_reason == "SCANNED_PDF_PII_POLICY"


def test_b13_openai_or_groq_primary_fails_over_bidirectionally_to_gemini(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """B13: When primary provider is openai/Groq and fails transiently, ForensicLlmAdapter fails over to gemini."""
    monkeypatch.setenv("OPENAI_API_KEY", "gsk_test_groq_key")
    monkeypatch.setenv("GEMINI_API_KEY", "AIza_test_gemini_key")
    monkeypatch.delenv("FININTEL_AGENT_FAILOVER_MODEL", raising=False)

    attempted_providers: list[tuple[str, str]] = []

    class _OutSchema(BaseModel):
        summary_vi: str

    class _FakeRawMsg:
        usage_metadata = {"input_tokens": 120, "output_tokens": 45}

    class _FakeRunnable:
        def __init__(self, prov: str, mod: str) -> None:
            self._prov = prov
            self._mod = mod

        async def ainvoke(self, _messages: Any) -> Any:
            attempted_providers.append((self._prov, self._mod))
            if self._prov == "openai":
                raise ValueError("Groq upstream malformed JSON response")
            return {
                "parsed": _OutSchema(
                    summary_vi="Đã chuyển dự phòng sang Gemini thành công."
                ),
                "raw": _FakeRawMsg(),
                "parsing_error": None,
            }

    class _FakeChatModel:
        def __init__(self, prov: str, mod: str) -> None:
            self._prov = prov
            self._mod = mod

        def with_structured_output(self, *_a: Any, **_kw: Any) -> _FakeRunnable:
            return _FakeRunnable(self._prov, self._mod)

    adapter = ForensicLlmAdapter(
        provider="openai",
        primary_model="openai/gpt-oss-120b",
        model_factory=lambda prov, mod: _FakeChatModel(prov, mod),
    )
    chain = adapter._candidate_chain(use_escalation=False)
    assert chain[0] == ("openai", "openai/gpt-oss-120b")
    assert ("gemini", DEFAULT_GEMINI_MODEL) in chain

    res = asyncio.run(
        adapter.invoke_structured(
            _OutSchema,
            [HumanMessage(content="Kiểm tra failover.")],
            operation_name="synthesizer",
        )
    )
    assert res.parsed.summary_vi.startswith("Đã chuyển dự phòng")
    assert attempted_providers[0][0] == "openai"
    assert attempted_providers[-1] == ("gemini", DEFAULT_GEMINI_MODEL)
    assert res.provider == "gemini"


def test_b13_forensic_investigation_sse_stream_emits_status_steps_and_complete_with_idor_guard(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """B13: GET /api/v4/agents/investigations/{run_id}/stream enforces IDOR 404 and streams status -> step -> complete SSE."""
    monkeypatch.setenv("FININTEL_COOKIE_SECURE", "0")
    app_store = InMemoryAppStore()
    agent_store = InMemoryForensicAgentStore(app_store=app_store)

    owner_id = uuid4()
    other_id = uuid4()
    for uid, email in (
        (owner_id, "owner_sse@finintel.vn"),
        (other_id, "other_sse@finintel.vn"),
    ):
        app_store.create_user(
            user_id=uid,
            email=email,
            email_sha256=sha256_hex(email),
            display_name="Researcher SSE",
            password_hash=hash_password("ResearcherPass!2026"),
            role=UserRole.RESEARCHER,
            consents=[],
        )

    run, created = agent_store.create_on_demand_run(
        ticker="HPG",
        snapshot_id="snap_sse_001",
        as_of_date=date(2026, 2, 10),
        dedup_key="idem_sse_001",
        requested_by_user_id=owner_id,
        trigger_event_id=None,
        include_pdf=False,
        hitl_enabled=False,
    )
    assert created is True
    claimed = agent_store.claim_next_run(lease_owner="worker-1")
    assert claimed is not None and claimed.run_id == run.run_id

    for idx, node in (
        (1, "deterministic_profiler"),
        (2, "deterministic_verifier"),
    ):
        agent_store.append_step(
            RunStepInput(
                run_id=run.run_id,
                step_index=idx,
                node_name=node,
                result_sha256=str(idx) * 64,
                tool_name="load_company_snapshot",
                result_summary_json={"ticker": "HPG", "step": idx},
                latency_ms=18,
            ),
            lease_owner="worker-1",
        )
    agent_store.complete_run(
        run_id=run.run_id,
        lease_owner="worker-1",
        update=RunCompletionUpdate(
            status="COMPLETED",
            dossier_json={"headline_vi": "Báo cáo đối chiếu dòng tiền HPG"},
            estimated_cost_usd=Decimal("0.004"),
        ),
    )

    app = create_app(data_root=tmp_path, valkey_url="")
    app.state._app_store = app_store
    app.state._forensic_agent_store = agent_store

    with TestClient(app) as client:
        # Other researcher cannot stream owner's run (IDOR 404):
        client.post(
            "/api/v3/auth/login",
            json={"email": "other_sse@finintel.vn", "password": "ResearcherPass!2026"},
        )
        idor_res = client.get(f"/api/v4/agents/investigations/{run.run_id}/stream")
        assert idor_res.status_code == 404

        # Owner receives W3C text/event-stream with status, step, and complete events:
        client.post(
            "/api/v3/auth/login",
            json={"email": "owner_sse@finintel.vn", "password": "ResearcherPass!2026"},
        )
        ok_res = client.get(f"/api/v4/agents/investigations/{run.run_id}/stream")
        assert ok_res.status_code == 200
        assert ok_res.headers["content-type"].startswith("text/event-stream")
        body = ok_res.text
        assert "event: status" in body
        assert "event: step" in body
        assert "event: complete" in body
        step_blocks = [b for b in body.split("\n\n") if "event: step" in b]
        assert len(step_blocks) == 2

        complete_lines = [
            line.removeprefix("data: ")
            for block in body.split("\n\n")
            if "event: complete" in block
            for line in block.splitlines()
            if line.startswith("data: ")
        ]
        assert len(complete_lines) == 1
        final_payload = json.loads(complete_lines[0])
        assert final_payload["status"] == "COMPLETED"
        assert len(final_payload["steps"]) == 2

        # Reconnect with Last-Event-ID: 1 skips already-received step 1:
        resumed_res = client.get(
            f"/api/v4/agents/investigations/{run.run_id}/stream",
            headers={"Last-Event-ID": "1"},
        )
        assert resumed_res.status_code == 200
        resumed_step_blocks = [
            b for b in resumed_res.text.split("\n\n") if "event: step" in b
        ]
        assert len(resumed_step_blocks) == 1
        assert '"step_index":2' in resumed_step_blocks[0].replace(" ", "")
