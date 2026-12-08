"""TDD Go-Live hardening tests for V4 Forensic Agent (C4-C9 & HIGH-01..07)."""

from __future__ import annotations

import asyncio
import re
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
import yaml

from finintel.agents._pdf_subprocess import _is_hidden_or_micro_span
from finintel.agents._store import InMemoryForensicAgentStore
from finintel.agents.budget import AgentBudgetConfig, estimate_llm_cost_usd
from finintel.agents.llm_adapter import (
    ForensicLlmAdapter,
    LlmUnavailableError,
    ProviderCircuitBreaker,
)
from finintel.agents.pdf_router import (
    _fetch_host_branched_fallback_text,
    _filter_exact_verified_quotes,
    run_isolated_pdf_subprocess,
    sanitize_pdf_extract_for_compliance,
)
from finintel.agents.pii_scrubber import scrub_structured_payload, scrub_vn_pii
from finintel.agents.schemas import (
    AbstentionItem,
    AtomicClaim,
    DraftForensicDossier,
    PdfForensicExtract,
    PdfForensicQuote,
)
from finintel.agents.state import build_evidence_metric_index
from finintel.agents.verifier import (
    verify_atomic_claim,
    verify_draft_dossier,
    verify_prose_numbers,
)
from finintel.domain.compliance_guard import (
    find_internal_tokens,
    scan_compliance_text,
)
from finintel.exceptions import ContractViolationError
from finintel.ingestion.ssrf_guard import validate_global_ip

REPO_ROOT = Path(__file__).resolve().parents[2]


# ---------------------------------------------------------------------------
# C7: Official LLM pricing, OpenAI gpt-6.1-terra reasoning fix, Vertex toggle,
#     whitespace key strip, and circuit breaker isolation of ValueError
# ---------------------------------------------------------------------------


def test_c7_official_llm_pricing_and_conservative_fallback() -> None:
    assert estimate_llm_cost_usd(
        model_id="gemini-3.1-flash-lite",
        input_tokens=1_000_000,
        output_tokens=1_000_000,
    ) == Decimal("1.750000")
    assert estimate_llm_cost_usd(
        model_id="gpt-6.1-terra",
        input_tokens=1_000_000,
        output_tokens=1_000_000,
    ) == Decimal("6.000000")
    assert estimate_llm_cost_usd(
        model_id="unknown-future-model",
        input_tokens=1_000_000,
        output_tokens=1_000_000,
    ) == Decimal("6.000000")


def test_c7_adapter_strips_keys_wires_vertex_and_openai_reasoning(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "  test-gemini-key \n ")
    monkeypatch.setenv("FININTEL_AGENT_VERTEXAI", "true")
    monkeypatch.setenv("OPENAI_API_KEY", "  sk-test-openai-key\r\n")

    adapter = ForensicLlmAdapter(provider="gemini")
    gemini_model: Any = adapter._build_chat_model("gemini", "gemini-3.1-flash-lite")
    assert getattr(gemini_model, "vertexai", False) is True
    assert gemini_model.google_api_key.get_secret_value() == "test-gemini-key"

    openai_model: Any = adapter._build_chat_model("openai", "gpt-6.1-terra")
    assert openai_model.openai_api_key.get_secret_value() == "sk-test-openai-key"
    assert getattr(openai_model, "reasoning", None) == {"effort": "none"}
    assert getattr(openai_model, "use_responses_api", False) is True
    assert getattr(openai_model, "store", True) is False


def test_c7_circuit_breaker_ignores_pydantic_parse_value_errors() -> None:
    class _BadParseRunnable:
        async def ainvoke(self, input: Any) -> Any:
            _ = input
            return {
                "raw": None,
                "parsed": None,
                "parsing_error": ValueError("malformed json"),
            }

        def invoke(self, input: Any) -> Any:
            return {
                "raw": None,
                "parsed": None,
                "parsing_error": ValueError("malformed json"),
            }

    class _BadParseModel:
        def with_structured_output(
            self, schema: Any, *, include_raw: bool = False, **kwargs: Any
        ) -> Any:
            _ = (schema, include_raw, kwargs)
            return _BadParseRunnable()

    cb = ProviderCircuitBreaker(valkey_url=None, failure_threshold=2)
    adapter = ForensicLlmAdapter(
        provider="openai",
        circuit_breaker=cb,
        model_factory=lambda _p, _m: _BadParseModel(),
    )
    from langchain_core.messages import HumanMessage

    for _ in range(4):
        with pytest.raises(LlmUnavailableError):
            asyncio.run(
                adapter.invoke_structured(
                    DraftForensicDossier, [HumanMessage(content="x")]
                )
            )
    assert cb.is_open("openai") is False


# ---------------------------------------------------------------------------
# C8: Evidence index, PDF_MANAGEMENT_CLAIM, year mask, 100x % disambiguation,
#     abstentions scan, empty valid_fids, exact page quote & compliance guard
# ---------------------------------------------------------------------------


def test_c8_evidence_metric_index_includes_t3_shap_anomaly_and_t5_stress_fields() -> (
    None
):
    t1 = {
        "latest_period_end_date": "2026-03-31",
        "source_filing_ids": ["FIL_FPT_2026Q1"],
        "ratios": {"cash_ratio": {"value": 0.45, "unit": "RATIO"}},
        "intermediates": {},
    }
    t2: dict[str, object] = {}
    t3 = {
        "period_end_date": "2026-03-31",
        "filing_id": "FIL_FPT_2026Q1",
        "calibrated_distress_prob": 0.12,
        "anomaly_percentile_rank": 94.5,
        "risk_market_percentile": 88.2,
        "relative_risk_lift": 2.4,
        "shap_top_drivers": [
            {
                "feature": "debt_to_equity",
                "shap_value": 0.31,
                "feature_value": 2.15,
            }
        ],
        "anomaly_drivers": [
            {
                "metric": "dso",
                "company_value": 112.0,
                "peer_median": 55.0,
                "sector_z": 2.75,
                "peer_count": 18,
            }
        ],
    }
    t5 = {
        "period_end_date": "2026-03-31",
        "floating_debt_ratio_used": 0.60,
        "breakeven_interest_rate_shock_bps": 250.0,
        "breakeven_revenue_shock_pct": -0.18,
        "baseline": {
            "stressed_interest_coverage": 3.2,
            "stressed_ebit_ttm": 1200e9,
            "stressed_borrowing_cost_ttm": 375e9,
            "stressed_cfo_ttm": 950e9,
            "stressed_total_debt": 4500e9,
        },
        "standard_probe": {
            "stressed_interest_coverage": 1.8,
            "stressed_ebit_ttm": 900e9,
            "stressed_borrowing_cost_ttm": 500e9,
            "stressed_cfo_ttm": 700e9,
            "stressed_total_debt": 4500e9,
        },
    }
    idx = build_evidence_metric_index(t1, t2, t3, t5)
    assert "T3.risk_market_percentile@2026-03-31" in idx
    assert idx["T3.anomaly_percentile_rank@2026-03-31"]["unit"] == "PCT_POINT"
    assert idx["T3.risk_market_percentile@2026-03-31"]["unit"] == "PCT_POINT"
    assert "T3.shap_top_drivers.debt_to_equity.shap_value@2026-03-31" in idx
    assert "T3.shap_top_drivers.debt_to_equity.feature_value@2026-03-31" in idx
    assert "T3.anomaly_drivers.dso.company_value@2026-03-31" in idx
    assert "T3.anomaly_drivers.dso.sector_z@2026-03-31" in idx
    assert "T5.floating_debt_ratio_used" in idx
    assert "T5.baseline.stressed_borrowing_cost_ttm" in idx
    assert "T5.standard_probe.stressed_total_debt" in idx


def test_c8_verifier_pdf_claim_value_year_mask_pct_scale_and_abstentions() -> None:
    ledger = {
        "ticker": "HPG",
        "as_of_date": "2026-03-31",
        "filing_ids": [],
        "metrics": {
            "T1.gross_margin@2026-03-31": {
                "value": 0.25,
                "unit": "PCT",
                "filing_ids": [],
                "as_of_date": "2026-03-31",
            },
            "T3.anomaly_percentile_rank@2026-03-31": {
                "value": 94.5,
                "unit": "PCT_POINT",
                "filing_ids": [],
                "as_of_date": "2026-03-31",
            },
        },
        "pdf_pages": {
            "T7.abcdef123456:p1": "Công ty giải trình doanh thu tăng 420 tỷ đồng trong kỳ."
        },
        "mandatory_abstentions": [],
    }
    # 1. PDF_MANAGEMENT_CLAIM with claimed_value matching quote must PASS!
    good_pdf_claim = AtomicClaim(
        claim_id="C1",
        category="PDF_MANAGEMENT_CLAIM",
        statement_vi="Công ty giải trình doanh thu tăng 420 tỷ đồng.",
        claimed_value=420_000_000_000.0,
        unit="VND",
        evidence_ref="T7.abcdef123456:p1",
        exact_quote_vi="doanh thu tăng 420 tỷ đồng",
        filing_ids=[],
        as_of_date=date(2026, 3, 31),
    )
    assert (
        verify_atomic_claim(
            good_pdf_claim, evidence_ledger=ledger, run_as_of=date(2026, 3, 31)
        )
        == []
    )

    # 2. PDF_MANAGEMENT_CLAIM with contradictory claimed_value must FAIL!
    bad_pdf_claim = good_pdf_claim.model_copy(
        update={"claimed_value": 999_000_000_000.0}
    )
    assert verify_atomic_claim(
        bad_pdf_claim, evidence_ledger=ledger, run_as_of=date(2026, 3, 31)
    )

    # 3. Unknown filing_id MUST be rejected even when valid_fids is empty!
    bad_fid_claim = good_pdf_claim.model_copy(update={"filing_ids": ["FIL_FAKE_999"]})
    fid_errs = verify_atomic_claim(
        bad_fid_claim, evidence_ledger=ledger, run_as_of=date(2026, 3, 31)
    )
    assert any("FIL_FAKE_999" in e for e in fid_errs)

    # 4. Prose referencing verified PDF number 420 tỷ đồng must PASS!
    assert (
        verify_prose_numbers(
            "Văn bản giải trình nêu doanh thu tăng 420 tỷ đồng.",
            evidence_ledger=ledger,
            field_name="executive_summary_vi",
        )
        == []
    )

    # 5. "lỗ 2000 tỷ đồng" MUST NOT be masked as a standalone year 2000!
    year_trap_errs = verify_prose_numbers(
        "Doanh nghiệp báo lỗ 2000 tỷ đồng trong quý.",
        evidence_ledger=ledger,
        field_name="executive_summary_vi",
    )
    assert year_trap_errs, "Expected ungrounded 2000 tỷ đồng to be rejected"

    # 6. 100x % scale disambiguation: 0.25 (PCT = 25%) MUST NOT match "0.25%"!
    assert (
        verify_prose_numbers(
            "Biên lợi nhuận gộp đạt 25% và phân vị bất thường đạt 94,5%.",
            evidence_ledger=ledger,
            field_name="executive_summary_vi",
        )
        == []
    )
    scale_errs = verify_prose_numbers(
        "Biên lợi nhuận gộp đạt 0,25%.",
        evidence_ledger=ledger,
        field_name="executive_summary_vi",
    )
    assert scale_errs, "0.25 (PCT=25%) must NOT certify 0,25%"

    # 7. Abstentions detail_vi MUST be scanned for ungrounded numbers!
    draft = DraftForensicDossier(
        executive_summary_vi="Biên lợi nhuận gộp đạt 25%.",
        claims=[],
        abstentions=[
            AbstentionItem(
                domain="fx_debt_exposure",
                reason_code="NOT_DISCLOSED",
                detail_vi="Ước tính nợ ngoại tệ khoảng 777 tỷ đồng chưa được thuyết minh.",
            )
        ],
    )
    report = verify_draft_dossier(
        draft, evidence_ledger=ledger, run_as_of=date(2026, 3, 31)
    )
    assert not report.passed
    assert any("abstentions[0].detail_vi" in e for e in report.errors)


def test_c8_pdf_quote_requires_exact_page_number_and_sanitizes_explanations() -> None:
    ext = PdfForensicExtract(
        pdf_sha256="a" * 64,
        doc_type="EXPLANATION_LETTER",
        source_url="https://cafefnew.mediacdn.vn/doc.pdf",
        extraction_mode="TEXT",
        routed_pages=[1],
        pii_redactions_count=0,
        management_explanations_vi=[
            "Giải trình doanh thu đạt 420 tỷ đồng.",
            "Ước tính tăng đột biến 999 tỷ đồng không có căn cứ.",
        ],
        quotes=[
            PdfForensicQuote(
                page_number=2,
                exact_quote_vi="doanh thu tăng 420 tỷ đồng",
                topic="REVENUE",
            )
        ],
    )
    scrubbed = {
        "T7.aaaaaaaaaaaa:p1": "Công ty giải trình doanh thu tăng 420 tỷ đồng.",
        "T7.aaaaaaaaaaaa:p2": "Trang 2 chỉ có phần ký tên.",
    }
    filtered = _filter_exact_verified_quotes(ext, scrubbed)
    assert filtered.quotes == [], (
        "Quote from page 1 attributed to page 2 must be dropped"
    )

    sanitized = sanitize_pdf_extract_for_compliance(ext, scrubbed_pages=scrubbed)
    assert len(sanitized.management_explanations_vi) == 1
    assert "420" in sanitized.management_explanations_vi[0]


def test_c8_pii_scrubber_and_compliance_guard_bypass_resistance() -> None:
    # Unicode dashes, slash, TK:, mid-line contact footer
    pii_sample = (
        "CCCD: 079–092–001–234 | Điện thoại: 090/123/4567 | TK: 190345678901\n"
        "Nội dung giải trình doanh thu.   Người liên hệ: Nguyễn Văn A - email a@b.vn"
    )
    res = scrub_vn_pii(pii_sample)
    assert "079" not in res.scrubbed_text
    assert "090" not in res.scrubbed_text
    assert "190345678901" not in res.scrubbed_text
    assert "a@b.vn" not in res.scrubbed_text
    assert "[REDACTED_CONTACT_FOOTER]" in res.scrubbed_text

    # Structured T4/T6 recursive scrubbing
    t4_clean = scrub_structured_payload(
        {"events": [{"raw_headline": "Liên hệ 0901234567 hoặc ir@test.vn"}]}
    )
    assert "0901234567" not in str(t4_clean)
    assert "ir@test.vn" not in str(t4_clean)

    # Compliance guard bypass variants
    bypass_samples = [
        "xếp-hạng-tín-nhiệm doanh nghiệp",
        "g.i.á m.ụ.c t.i.ê.u cổ phiếu",
        "khu\u0443ến nghị mua cổ phiếu",  # Cyrillic U+0443 'у'
        "Khuyến nghị nhà đầu tư mua cổ phiếu này",
        "Nhà đầu tư mua ngay ở vùng giá hiện tại",
        "Đánh giá bán mạnh trong ngắn hạn",
        "Định giá mục tiêu của mã cổ phiếu",
        "Buy recommendation for this issuer",
        "Investors should sell this equity",
        "Overweight stance on this stock",
    ]
    for sample in bypass_samples:
        assert scan_compliance_text(sample), (
            f"Expected compliance block for: {sample!r}"
        )

    # Internal token leaks including Cf obfuscation & new banned tokens
    assert find_internal_tokens("Chỉ tiêu BS_\u200bTOTAL_ASSETS tăng")
    for tok in (
        "DERIVED_Q4_INPUT",
        "SCREENING_INDICATOR",
        "BS_IDENTITY_MISMATCH",
        "Valkey",
        "look-ahead",
    ):
        assert find_internal_tokens(f"Hệ thống dùng {tok} nội bộ"), (
            f"Expected internal token leak detection for {tok}"
        )


def test_c8_schemas_hitl_timeout_and_list_bounds() -> None:
    from finintel.agents.schemas import AgentErrorResponse

    err = AgentErrorResponse(detail="Hết hạn HITL", error_code="HITL_TIMEOUT")
    assert err.error_code == "HITL_TIMEOUT"

    with pytest.raises(Exception):
        DraftForensicDossier(
            executive_summary_vi="Tóm tắt hợp lệ.",
            recommended_checks_vi=["Check"] * 50,
        )


# ---------------------------------------------------------------------------
# C4 / C9: PDF subprocess env allowlist, hidden spans, fallback cap, NAT64 SSRF,
#          priority queue, cooldown excluding FAILED/CANCELLED, infra hardening
# ---------------------------------------------------------------------------


def test_c4_pdf_subprocess_env_allowlist_strips_secrets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FININTEL_PG_PASSWORD", "super_secret_pg_pass")
    monkeypatch.setenv("GEMINI_API_KEY", "super_secret_gemini_key")
    monkeypatch.setenv("OPENAI_API_KEY", "super_secret_openai_key")

    captured_env: dict[str, str] = {}

    class _FakeProc:
        returncode = 0

        async def communicate(self) -> tuple[bytes, bytes]:
            return (b'{"ok": true, "pages": []}', b"")

    async def _fake_exec(*cmd: str, **kwargs: Any) -> _FakeProc:
        _ = cmd
        captured_env.update(kwargs.get("env") or {})
        return _FakeProc()

    monkeypatch.setattr(asyncio, "create_subprocess_exec", _fake_exec)
    dummy_pdf = tmp_path / "dummy.pdf"
    dummy_pdf.write_bytes(b"%PDF-1.4\n")
    asyncio.run(run_isolated_pdf_subprocess(dummy_pdf))

    assert "FININTEL_PG_PASSWORD" not in captured_env
    assert "GEMINI_API_KEY" not in captured_env
    assert "OPENAI_API_KEY" not in captured_env
    assert captured_env.get("MALLOC_ARENA_MAX") == "2"


def test_c4_hidden_span_rejects_offpage_low_alpha_and_render_mode_3() -> None:
    assert _is_hidden_or_micro_span(
        {"size": 10.0, "alpha": 20, "color": 0, "bbox": [10, 10, 100, 30]},
        page_rect=(0.0, 0.0, 600.0, 800.0),
    )
    assert _is_hidden_or_micro_span(
        {"size": 10.0, "alpha": 255, "color": 0, "bbox": [700, 10, 800, 30]},
        page_rect=(0.0, 0.0, 600.0, 800.0),
    )
    assert _is_hidden_or_micro_span(
        {
            "size": 10.0,
            "alpha": 255,
            "color": 0,
            "render_mode": 3,
            "bbox": [10, 10, 100, 30],
        },
        page_rect=(0.0, 0.0, 600.0, 800.0),
    )


def test_c4_ssrf_rejects_nat64_discard_6to4_and_teredo() -> None:
    for blocked in (
        "64:ff9b::a9fe:a9fe",
        "64:ff9b:1::10.0.0.1",
        "100::1",
        "2002:0a00:0001::1",
        "2002:a9fe:a9fe::1",
        "2001:0000:4136:e378:8000:63bf:f5ff:fffe",  # Teredo -> 10.0.0.1
    ):
        with pytest.raises(ContractViolationError):
            validate_global_ip(blocked)


def test_c9_html_fallback_caps_attempts_to_3(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = 0

    def _boom(*args: Any, **kwargs: Any) -> bytes:
        nonlocal calls
        calls += 1
        raise TimeoutError("simulated timeout")

    monkeypatch.setattr("finintel.agents.pdf_router.fetch_guarded_https_bytes", _boom)
    events = [
        {"source_url": f"https://cafef.vn/news-{i}.chn", "raw_headline": f"News {i}"}
        for i in range(10)
    ]
    res = _fetch_host_branched_fallback_text(events, as_of=date(2026, 3, 31))
    assert res is None
    assert calls == 3


def test_c9_in_memory_priority_queue_and_cooldown_excludes_failed_cancelled() -> None:
    store = InMemoryForensicAgentStore()
    uid = uuid4()
    t0 = datetime(2026, 4, 1, 10, 0, tzinfo=UTC)

    # Enqueue ALERT_EVENT earliest, then ON_DEMAND, then a RESUME_PENDING run.
    alert_run, _ = store.upsert_alert_run(
        ticker="FPT",
        snapshot_id="snap_1",
        as_of_date=date(2026, 3, 31),
        dedup_key="alert_1",
        trigger_event_id=None,
        now=t0,
    )
    od_run, _ = store.create_on_demand_run(
        ticker="HPG",
        snapshot_id="snap_1",
        as_of_date=date(2026, 3, 31),
        dedup_key="od_1",
        requested_by_user_id=uid,
        trigger_event_id=None,
        include_pdf=False,
        hitl_enabled=True,
        now=t0 + timedelta(seconds=5),
    )
    res_run, _ = store.create_on_demand_run(
        ticker="VNM",
        snapshot_id="snap_1",
        as_of_date=date(2026, 3, 31),
        dedup_key="od_resume",
        requested_by_user_id=uid,
        trigger_event_id=None,
        include_pdf=False,
        hitl_enabled=True,
        now=t0 + timedelta(seconds=10),
    )
    # Move res_run -> RUNNING -> AWAITING_HUMAN -> RESUME_PENDING
    store._runs[res_run.run_id] = store._runs[res_run.run_id].__class__(
        **{**store._runs[res_run.run_id].__dict__, "status": "RESUME_PENDING"}
    )

    first = store.claim_next_run(lease_owner="w1", now=t0 + timedelta(seconds=20))
    second = store.claim_next_run(lease_owner="w1", now=t0 + timedelta(seconds=21))
    third = store.claim_next_run(lease_owner="w1", now=t0 + timedelta(seconds=22))
    assert first is not None and first.run_id == res_run.run_id
    assert second is not None and second.run_id == od_run.run_id
    assert third is not None and third.run_id == alert_run.run_id

    # Cooldown must ignore FAILED / CANCELLED runs.
    store._runs[od_run.run_id] = store._runs[od_run.run_id].__class__(
        **{**store._runs[od_run.run_id].__dict__, "status": "FAILED"}
    )
    assert store.get_latest_user_ticker_run_time(user_id=uid, ticker="HPG") is None


def test_c4_c6_c9_infra_hardening_static_contracts() -> None:
    compose = yaml.safe_load(
        (REPO_ROOT / "docker-compose.vps-api.yml").read_text(encoding="utf-8")
    )
    worker = compose["services"]["agent-worker"]
    api = compose["services"]["api"]
    dispatcher = compose["services"]["alert-dispatcher"]

    # Read-only rootfs, tmpfs, pids_limit, least-privilege DuckLake RO role
    assert worker.get("read_only") is True
    assert worker.get("pids_limit") == 128
    assert any(str(t).startswith("/tmp:") for t in (worker.get("tmpfs") or []))
    worker_env = worker["environment"]
    assert "finintel_ducklake_ro" in str(worker_env["FININTEL_DUCKLAKE_PG_DSN"])
    assert "FININTEL_PG_PASSWORD" not in str(worker_env["FININTEL_DUCKLAKE_PG_DSN"])
    for key in (
        "FININTEL_OBJECT_STORE_BACKEND",
        "FININTEL_OBJECT_STORE_BUCKET",
        "FININTEL_R2_ENDPOINT_URL",
        "FININTEL_AGENT_HOLD_USD",
        "FININTEL_AGENT_VERTEXAI",
    ):
        assert key in worker_env, f"Missing {key} on agent-worker"

    for key in (
        "FININTEL_AGENT_DAILY_BUDGET_USD",
        "FININTEL_AGENT_MONTHLY_BUDGET_USD",
        "FININTEL_AGENT_HOLD_USD",
    ):
        assert key in api["environment"], f"Missing {key} on api"

    assert "FININTEL_AGENT_ALERT_ENQUEUE_ENABLED" in dispatcher["environment"]
    assert "FININTEL_AGENT_ALERT_CYCLE_CAP" in dispatcher["environment"]

    # SQL migration least-privilege & DR restore grants
    sql_text = (
        REPO_ROOT / "config" / "migrations" / "app_v4_001_forensic_agent.sql"
    ).read_text(encoding="utf-8")
    assert (
        "GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA langgraph_checkpoints"
        in sql_text
    )
    assert not re.search(
        r"GRANT\s+SELECT,\s*INSERT,\s*UPDATE,\s*DELETE\s+ON\s+TABLE\s+public\.forensic_investigation_runs",
        sql_text,
        re.IGNORECASE,
    )

    # Backup / restore verification covers all 6 forensic_* tables
    verify_text = (REPO_ROOT / "scripts" / "verify_backup_restore.py").read_text(
        encoding="utf-8"
    )
    backup_text = (REPO_ROOT / "scripts" / "backup_to_r2.py").read_text(
        encoding="utf-8"
    )
    for tbl in (
        "forensic_investigation_runs",
        "forensic_investigation_steps",
        "forensic_pdf_extracts",
        "forensic_ops_escalations",
        "forensic_budget_ledger",
        "forensic_budget_reservations",
    ):
        assert tbl in verify_text, f"verify_backup_restore.py missing {tbl}"
        assert tbl in backup_text, f"backup_to_r2.py missing {tbl}"

    # Deploy script validates agent passwords and verifies agent-worker health
    deploy_text = (REPO_ROOT / "scripts" / "deploy_vps.sh").read_text(encoding="utf-8")
    assert "FININTEL_AGENT_PG_PASSWORD" in deploy_text
    assert "FININTEL_DUCKLAKE_RO_PASSWORD" in deploy_text
    assert "agent-worker" in deploy_text

    # Dockerfile.agent does not leave /app/src writable by finintel
    dockerfile_text = (REPO_ROOT / "Dockerfile.agent").read_text(encoding="utf-8")
    assert "--chown=finintel:finintel src" not in dockerfile_text
    assert "--chown=finintel:finintel config" not in dockerfile_text


def test_c5_c9_worker_omits_user_id_cancels_on_lease_loss_and_requeues_with_cost(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from finintel.agents._graph_runtime import create_strict_memory_checkpointer
    from finintel.agents.budget import AgentBudgetManager
    from finintel.agents.worker import ForensicAgentWorker
    from finintel.storage.repository import ParquetRepository

    store = InMemoryForensicAgentStore()
    uid = uuid4()
    mgr = AgentBudgetManager(store, config=AgentBudgetConfig())
    run, created, dec = mgr.create_on_demand_run_with_hold(
        ticker="FPT",
        snapshot_id="snap_w",
        as_of_date=date(2026, 3, 31),
        dedup_key="wk_dk_1",
        requested_by_user_id=uid,
        trigger_event_id=None,
        include_pdf=False,
        hitl_enabled=False,
    )
    assert created and run is not None and dec.allowed
    claimed = store.claim_next_run(lease_owner="w-test")
    assert claimed is not None

    seen_initial_state: dict[str, Any] = {}

    class _FakeGraph:
        def __init__(self, deps: Any) -> None:
            self._deps = deps

        async def ainvoke(self, inp: Any, config: Any = None) -> Any:
            _ = config
            if isinstance(inp, dict):
                seen_initial_state.update(inp)
            if self._deps.on_llm_cost is not None:
                self._deps.on_llm_cost(Decimal("0.012300"))
            raise RuntimeError("transient_boom_after_llm")

    monkeypatch.setattr(
        "finintel.agents.worker.build_forensic_investigation_graph",
        lambda deps, checkpointer=None: _FakeGraph(deps),
    )

    worker = ForensicAgentWorker(
        store=store,
        repository=ParquetRepository(tmp_path),
        llm_adapter=ForensicLlmAdapter(provider="stub"),
        checkpointer=create_strict_memory_checkpointer(),
        budget_manager=mgr,
        lease_owner="w-test",
    )
    # Attempt 1 (< max_attempts=3) -> immediately requeued with next_retry_at and cost saved!
    status1 = asyncio.run(worker.execute_claimed_run(claimed))
    assert status1 == "FAILED"
    assert "requested_by_user_id" not in seen_initial_state
    after1 = store.get_run(claimed.run_id)
    assert after1 is not None
    assert after1.status == "PENDING"
    assert after1.lease_owner is None
    assert after1.next_retry_at is not None
    assert after1.estimated_cost_usd == Decimal("0.012300")

    # Exhaust final attempt (attempt_count == max_attempts) -> settles incurred cost, no leak!
    claimed_final = store.claim_next_run(
        lease_owner="w-test", now=after1.next_retry_at + timedelta(seconds=1)
    )
    assert claimed_final is not None
    final_attempt_run = claimed_final.__class__(
        **{**claimed_final.__dict__, "attempt_count": claimed_final.max_attempts}
    )
    store._runs[claimed.run_id] = final_attempt_run
    status_final = asyncio.run(worker.execute_claimed_run(final_attempt_run))
    assert status_final == "FAILED"
    res = store.get_budget_reservation(claimed.run_id)
    assert res is not None and res.status == "SETTLED"
    assert res.actual_usd == Decimal("0.024600")


def test_c8_c9_router_scenario_compliance_and_force_refresh_active_guard() -> None:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from finintel.agents.router import ResolvedSnapshotTicker, mount_agent_router
    from finintel.auth._store import ConsentDbRecord, InMemoryAppStore, SessionRecord
    from finintel.auth.dependencies import UserRole
    from finintel.auth.passwords import sha256_hex
    from finintel.auth.service import AuthService
    from finintel.domain.compliance import ConsentPurpose

    app = FastAPI()
    app_store = InMemoryAppStore()
    auth_service = AuthService(app_store)
    agent_store = InMemoryForensicAgentStore(app_store=app_store)
    app.state._app_store = app_store
    app.state._auth_service = auth_service
    uid = uuid4()
    now = datetime.now(UTC)
    email = "ops@finintel.test"
    app_store.create_user(
        user_id=uid,
        email=email,
        email_sha256=sha256_hex(email),
        display_name="ops",
        password_hash="not-used",
        role=UserRole.INTERNAL_OPS,
        consents=[
            ConsentDbRecord(
                consent_id=uuid4(),
                user_id=uid,
                purpose=ConsentPurpose.ACCOUNT_CORE,
                policy_version="2026.01",
                granted=True,
                source_channel="web",
                recorded_at=now,
                withdrawn_at=None,
            )
        ],
    )
    raw_token = f"tok_ops_{uuid4().hex}"
    app_store.create_session(
        SessionRecord(
            session_id=uuid4(),
            user_id=uid,
            token_sha256=sha256_hex(raw_token),
            user_agent_hash=None,
            ip_hash=None,
            created_at=now,
            last_seen_at=now,
            expires_at=now + timedelta(hours=2),
            revoked_at=None,
            max_expires_at=now + timedelta(days=7),
        )
    )
    mount_agent_router(
        app,
        agent_store=agent_store,
        budget_config=AgentBudgetConfig(
            daily_budget_usd=Decimal("50.00"),
            monthly_budget_usd=Decimal("500.00"),
            user_max_active_runs=5,
            user_ticker_cooldown_seconds=1,
            user_window_max_runs=10,
            user_daily_max_runs=20,
        ),
        snapshot_ticker_resolver=lambda _req, _t, _s: ResolvedSnapshotTicker(
            snapshot_id="snap_r1", as_of_date=date(2026, 3, 31)
        ),
    )
    headers = {
        "Authorization": f"Bearer {raw_token}",
        "X-Requested-With": "FinIntel-Mobile",
    }
    client = TestClient(app)

    # 1. Create initial run & complete it.
    r1 = client.post(
        "/api/v4/agents/investigations",
        headers=headers,
        json={"ticker": "FPT", "include_pdf": False, "hitl_enabled": True},
    )
    assert r1.status_code == 202
    rid1 = r1.json()["run_id"]
    from uuid import UUID as _UUID

    rec1 = agent_store._runs[_UUID(rid1)]
    agent_store._runs[_UUID(rid1)] = rec1.__class__(
        **{
            **rec1.__dict__,
            "status": "COMPLETED",
            "created_at": rec1.created_at - timedelta(seconds=10),
        }
    )

    # 2. First force_refresh=True creates a new active run under a random nonce.
    r2 = client.post(
        "/api/v4/agents/investigations",
        headers=headers,
        json={
            "ticker": "FPT",
            "include_pdf": False,
            "hitl_enabled": True,
            "force_refresh": True,
        },
    )
    assert r2.status_code == 202
    rid2 = r2.json()["run_id"]

    # 3. Second force_refresh=True while run 2 is still PENDING MUST return 409!
    r3 = client.post(
        "/api/v4/agents/investigations",
        headers=headers,
        json={
            "ticker": "FPT",
            "include_pdf": False,
            "hitl_enabled": True,
            "force_refresh": True,
        },
    )
    assert r3.status_code == 409
    assert r3.json()["error_code"] == "FORCE_REFRESH_ACTIVE_RUN"

    # 4. Resume with forbidden compliance wording in scenario_name -> 422 COMPLIANCE_VIOLATION!
    rec2 = agent_store._runs[_UUID(rid2)]
    agent_store._runs[_UUID(rid2)] = rec2.__class__(
        **{**rec2.__dict__, "status": "AWAITING_HUMAN"}
    )
    r_bad = client.post(
        f"/api/v4/agents/investigations/{rid2}/resume",
        headers={**headers, "Idempotency-Key": "idem-bad-scenario"},
        json={
            "action": "ADJUST_STRESS",
            "stress_overrides": {
                "scenario_name": "Khuyến nghị mua mạnh cổ phiếu",
                "interest_rate_shock_bps": 200,
            },
        },
    )
    assert r_bad.status_code == 422
    assert r_bad.json()["error_code"] == "COMPLIANCE_VIOLATION"


def test_t1_t4_verifier_compact_circulars_leading_zero_decimal_and_dr_public_role() -> (
    None
):
    from finintel.agents.verifier import _parse_vn_or_iso_number

    # 1. Leading-zero 3dp decimal must NEVER parse as thousands integer 345
    assert _parse_vn_or_iso_number("0,345") == [(0.345, 3)]
    assert _parse_vn_or_iso_number("0.345") == [(0.345, 3)]
    # Non-zero 3dp remains disambiguated for both VN/ISO thousands and 3dp decimals
    parsed_1250 = [val for val, _ in _parse_vn_or_iso_number("1,250")]
    assert 1.25 in parsed_1250 and 1250.0 in parsed_1250

    # 2. Compact TT99/TT200/TT99/2025/NĐ88 shorthands without spaces must mask cleanly
    ledger: dict[str, Any] = {
        "ticker": "FPT",
        "as_of_date": "2026-03-31",
        "filing_ids": [],
        "metrics": {
            "T2.current.pure_cash_ratio@2026-03-31": {
                "value": 0.345,
                "unit": "PCT",
                "filing_ids": [],
                "as_of_date": "2026-03-31",
            }
        },
        "pdf_pages": {},
        "mandatory_abstentions": [],
    }
    ok_errs = verify_prose_numbers(
        (
            "Theo TT99 và TT200 (chuyển đổi TT99/2025, tuân thủ NĐ88), "
            "tỷ lệ tiền thuần đạt 0,345 (tương đương 34,5%)."
        ),
        evidence_ledger=ledger,
        field_name="executive_summary_vi",
    )
    assert ok_errs == []

    # 3. False claim of 0,345 when ledger only has 345.0 must NOT ground via thousands trick
    ledger_345: dict[str, Any] = {
        "ticker": "FPT",
        "as_of_date": "2026-03-31",
        "filing_ids": [],
        "metrics": {
            "T1.revenue_bn_vnd@2026-03-31": {
                "value": 345.0,
                "unit": "VND_BN",
                "filing_ids": [],
                "as_of_date": "2026-03-31",
            }
        },
        "pdf_pages": {},
        "mandatory_abstentions": [],
    }
    bad_errs = verify_prose_numbers(
        "Chỉ số đối chiếu báo cáo mức 0,345 so với kỳ trước.",
        evidence_ledger=ledger_345,
        field_name="executive_summary_vi",
    )
    assert bad_errs, "0,345 must NOT ground against 345.0 via thousands ambiguity"

    # 4. verify_backup_restore.py uses lowercase 'public' and reapplies v4 migration ACLs
    verify_text = (REPO_ROOT / "scripts" / "verify_backup_restore.py").read_text(
        encoding="utf-8"
    )
    assert "has_function_privilege('public'" in verify_text
    assert "has_function_privilege('PUBLIC'" not in verify_text
    assert "app_v4_001_forensic_agent.sql" in verify_text
