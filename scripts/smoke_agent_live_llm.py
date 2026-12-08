"""Manual smoke verification script for the FinIntel V4 Forensic LLM Adapter.

Runs a single structured-output check against the configured provider
(``FININTEL_AGENT_LLM_PROVIDER=stub|gemini|openai``) with ``tools=[]`` and
reports model ID, latency, token counts, and estimated USD cost without
printing secrets, prompts, or personal data.

Usage:
    uv run --no-sync python scripts/smoke_agent_live_llm.py --provider stub
    GEMINI_API_KEY=... uv run --no-sync python scripts/smoke_agent_live_llm.py --provider gemini
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Literal, cast

from langchain_core.messages import HumanMessage, SystemMessage


def _ensure_src_on_path() -> None:
    src_dir = str(Path(__file__).resolve().parents[1] / "src")
    if src_dir not in sys.path:
        sys.path.insert(0, src_dir)


async def _run_smoke(
    *, provider: Literal["gemini", "openai", "stub"], model: str | None, ticker: str
) -> dict[str, object]:
    _ensure_src_on_path()
    from finintel.agents.llm_adapter import ForensicLlmAdapter
    from finintel.agents.schemas import DraftForensicDossier

    adapter = ForensicLlmAdapter(provider=provider, primary_model=model)
    sample_ledger = {
        "ticker": ticker,
        "as_of_date": "2026-03-31",
        "metrics": {
            "T1.cash_ratio@2026-03-31": {
                "value": 0.42,
                "unit": "RATIO",
                "filing_ids": ["FIL_SMOKE_2026Q1"],
                "as_of_date": "2026-03-31",
            }
        },
        "filing_ids": ["FIL_SMOKE_2026Q1"],
        "mandatory_abstentions": ["fx_debt_exposure"],
        "tools": {"T2": {"reclassification_artifact_suspected": False}},
    }
    messages = [
        SystemMessage(
            content=(
                "Bạn là công cụ chẩn đoán rủi ro tài chính định lượng phục vụ nghiên cứu. "
                "Trả về đúng cấu trúc JSON tiếng Việt, chỉ dựa trên dữ liệu đã cung cấp."
            )
        ),
        HumanMessage(
            content=(
                "Tóm tắt ngắn gọn tình trạng thanh khoản từ dữ liệu sau:\n"
                f"<evidence_ledger_json>{json.dumps(sample_ledger, ensure_ascii=False)}</evidence_ledger_json>"
            )
        ),
    ]
    res = await adapter.invoke_structured(
        DraftForensicDossier,
        messages,
        operation_name="smoke_live_llm",
    )
    return {
        "ok": True,
        "provider": res.provider,
        "model_id": res.model_id,
        "input_tokens": res.input_tokens,
        "output_tokens": res.output_tokens,
        "estimated_cost_usd": float(res.estimated_cost_usd),
        "latency_ms": res.latency_ms,
        "summary_chars": len(res.parsed.executive_summary_vi),
        "claims_count": len(res.parsed.claims),
        "abstentions_count": len(res.parsed.abstentions),
    }


def main(argv: list[str] | None = None) -> int:
    _ensure_src_on_path()
    from finintel.agents.llm_adapter import LlmUnavailableError

    parser = argparse.ArgumentParser(
        description="Smoke-test FinIntel V4 Forensic LLM structured output adapter."
    )
    parser.add_argument(
        "--provider",
        choices=("stub", "gemini", "openai"),
        default=os.getenv("FININTEL_AGENT_LLM_PROVIDER", "stub"),
        help="Target provider (defaults to FININTEL_AGENT_LLM_PROVIDER or stub).",
    )
    parser.add_argument(
        "--model",
        type=str,
        default=None,
        help="Optional explicit model override.",
    )
    parser.add_argument(
        "--ticker",
        type=str,
        default="FPT",
        help="Ticker label for synthetic smoke payload.",
    )
    args = parser.parse_args(argv)
    provider = cast(Literal["gemini", "openai", "stub"], args.provider)
    try:
        report = asyncio.run(
            _run_smoke(
                provider=provider,
                model=args.model,
                ticker=str(args.ticker).strip().upper() or "FPT",
            )
        )
    except LlmUnavailableError as exc:
        sys.stderr.write(
            json.dumps(
                {"ok": False, "error_code": exc.error_code, "detail": str(exc)},
                ensure_ascii=False,
            )
            + "\n"
        )
        return 1

    sys.stdout.write(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
