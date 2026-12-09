"""Provider-agnostic LLM adapter (Gemini, OpenAI / OpenAI-compatible such as Groq), Valkey circuit breaker, and offline stub.

Supports:
- ``gemini`` (``langchain-google-genai==4.5.4``, default ``gemini-3.1-flash-lite``)
- ``openai`` (``langchain-openai==1.8.8``, official OpenAI ``use_responses_api=True``,
  ``store=False`` OR custom OpenAI-compatible endpoints via ``FININTEL_AGENT_OPENAI_BASE_URL``
  / ``OPENAI_BASE_URL`` such as Groq ``https://api.groq.com/openai/v1``)
- ``stub`` (``DeterministicForensicChatModel`` for offline CI & local E2E)

Security & Reliability Invariants:
- CaMeL Isolation: ZERO tools are ever bound to LLM instances (``tools=[]``).
- Paid-Tier zero-training configuration + ``store=False`` on OpenAI Responses API.
- ``tenacity`` transient retries + Valkey-backed circuit breaker (5 fails -> 120s open)
  + automatic primary -> failover -> Tier-3 ``DETERMINISTIC_ONLY`` degradation.
- OTel ``gen_ai.*`` spans without logging prompts, completions, or user PII.

Verified Sources:
- LangChain Core ``with_structured_output(schema, include_raw=True)`` (1.9.2):
  https://python.langchain.com/docs/how_to/structured_output/
- LangChain Google GenAI (4.5.4) & OpenAI (1.8.8, ``use_responses_api=True``, ``store=False``):
  https://python.langchain.com/docs/integrations/chat/openai/
- Tenacity Retry Library (9.1.4): https://tenacity.readthedocs.io/en/latest/
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Generic, Literal, Protocol, TypeVar, cast

from langchain_core.messages import AIMessage, BaseMessage
from pydantic import BaseModel, SecretStr
from tenacity import (
    AsyncRetrying,
    retry_if_exception,
    stop_after_attempt,
    wait_exponential,
)

from finintel.agents.budget import estimate_llm_cost_usd
from finintel.agents.verifier import humanize_abstention_detail_vi
from finintel.serving.cache import resolve_valkey_url
from finintel.serving.observability import trace_span

logger = logging.getLogger("finintel.agents.llm_adapter")

SchemaT = TypeVar("SchemaT", bound=BaseModel)
ProviderName = Literal["gemini", "openai", "stub"]

DEFAULT_PRIMARY_PROVIDER: ProviderName = "gemini"
DEFAULT_GEMINI_MODEL = "gemini-3.1-flash-lite"
DEFAULT_OPENAI_FAILOVER_MODEL = "gpt-6.1-terra"
DEFAULT_LLM_TIMEOUT_SECONDS = 30.0
DEFAULT_CB_FAILURE_THRESHOLD = 5
DEFAULT_CB_OPEN_SECONDS = 120.0

_TRANSIENT_ERROR_TOKENS = (
    "timeout",
    "timed out",
    "429",
    "rate limit",
    "resource exhausted",
    "500",
    "502",
    "503",
    "504",
    "temporarily unavailable",
    "connection reset",
    "service unavailable",
)


class LlmUnavailableError(RuntimeError):
    """Raised when all LLM providers fail or circuits are open (triggers Tier-3 fallback)."""

    error_code = "LLM_UNAVAILABLE"


class LlmCircuitOpenError(LlmUnavailableError):
    """Raised when a provider's circuit breaker is open."""

    error_code = "LLM_CIRCUIT_OPEN"


@dataclass(frozen=True, slots=True)
class StructuredLlmResult(Generic[SchemaT]):
    """Typed structured output result with token usage and estimated USD cost."""

    parsed: SchemaT
    provider: ProviderName
    model_id: str
    input_tokens: int
    output_tokens: int
    estimated_cost_usd: Decimal
    latency_ms: int


class _StructuredRunnable(Protocol):
    async def ainvoke(self, input: Sequence[BaseMessage]) -> Any: ...
    def invoke(self, input: Sequence[BaseMessage]) -> Any: ...


class _StructuredChatModel(Protocol):
    def with_structured_output(
        self, schema: type[BaseModel], *, include_raw: bool = False, **kwargs: Any
    ) -> _StructuredRunnable: ...


def _is_transient_llm_error(exc: BaseException) -> bool:
    if isinstance(exc, (TimeoutError, ConnectionError, OSError)):
        return True
    name, msg = type(exc).__name__.lower(), str(exc).lower()
    if any(
        t in name
        for t in (
            "timeout",
            "ratelimit",
            "serviceunavailable",
            "internalserver",
            "apiconnection",
        )
    ):
        return True
    return any(t in msg for t in _TRANSIENT_ERROR_TOKENS)


class ProviderCircuitBreaker:
    """Valkey-backed (with in-memory fallback) 5-failure / 120s provider circuit breaker."""

    def __init__(
        self,
        *,
        valkey_url: str | None = None,
        failure_threshold: int = DEFAULT_CB_FAILURE_THRESHOLD,
        open_seconds: float = DEFAULT_CB_OPEN_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._failure_threshold = max(1, int(failure_threshold))
        self._open_seconds = max(1.0, float(open_seconds))
        self._clock = clock
        self._local_failures: dict[str, int] = {}
        self._local_open_until: dict[str, float] = {}
        self._redis: Any | None = None

        resolved_url = resolve_valkey_url(valkey_url)
        if resolved_url is not None:
            try:
                import redis

                self._redis = redis.Redis.from_url(
                    resolved_url,
                    decode_responses=True,
                    socket_connect_timeout=0.25,
                    socket_timeout=0.25,
                    retry_on_timeout=False,
                )
            except Exception:
                self._redis = None

    @staticmethod
    def _fail_key(provider: str) -> str:
        return f"finintel:agent:cb:{provider}:failures"

    @staticmethod
    def _open_key(provider: str) -> str:
        return f"finintel:agent:cb:{provider}:open"

    def is_open(self, provider: str) -> bool:
        if self._local_open_until.get(provider, 0.0) > self._clock():
            return True
        if self._redis is not None:
            try:
                return self._redis.get(self._open_key(provider)) is not None
            except Exception:
                pass
        return False

    def record_success(self, provider: str) -> None:
        self._local_failures[provider] = 0
        self._local_open_until.pop(provider, None)
        if self._redis is not None:
            try:
                self._redis.delete(self._fail_key(provider), self._open_key(provider))
            except Exception:
                pass

    def record_failure(self, provider: str) -> bool:
        count = self._local_failures.get(provider, 0) + 1
        self._local_failures[provider] = count
        opened = count >= self._failure_threshold
        if opened:
            self._local_open_until[provider] = self._clock() + self._open_seconds
        if self._redis is not None:
            try:
                remote_count = int(self._redis.incr(self._fail_key(provider)))
                self._redis.expire(
                    self._fail_key(provider), int(self._open_seconds * 2)
                )
                if remote_count >= self._failure_threshold:
                    self._redis.setex(
                        self._open_key(provider), int(self._open_seconds), "1"
                    )
                    opened = True
            except Exception:
                pass
        return opened


def _extract_embedded_json_block(
    messages: Sequence[BaseMessage], tag: str
) -> dict[str, Any]:
    pattern = re.compile(
        rf"<{re.escape(tag)}>\s*(\{{.*?\}})\s*</{re.escape(tag)}>", re.DOTALL
    )
    for msg in reversed(messages):
        content = msg.content if isinstance(msg.content, str) else ""
        match = pattern.search(content)
        if match:
            try:
                parsed = json.loads(match.group(1))
                if isinstance(parsed, dict):
                    return parsed
            except ValueError:
                continue
    return {}


class _DeterministicStructuredRunnable:
    def __init__(
        self,
        parent: DeterministicForensicChatModel,
        schema: type[BaseModel],
        *,
        include_raw: bool,
    ) -> None:
        self._parent = parent
        self._schema = schema
        self._include_raw = include_raw

    def invoke(self, input: Sequence[BaseMessage]) -> Any:
        parsed, raw_msg = self._parent.generate_for_schema(self._schema, input)
        return (
            {"raw": raw_msg, "parsed": parsed, "parsing_error": None}
            if self._include_raw
            else parsed
        )

    async def ainvoke(self, input: Sequence[BaseMessage]) -> Any:
        await asyncio.sleep(0)
        return self.invoke(input)


class DeterministicForensicChatModel:
    """Offline deterministic chat model supporting ``with_structured_output`` & scenario injection."""

    def __init__(
        self,
        *,
        scenario: str = "default",
        model_id: str = "deterministic-stub",
        injected_breach_text: str | None = None,
        custom_builder: Callable[
            [type[BaseModel], Sequence[BaseMessage], int], BaseModel
        ]
        | None = None,
    ) -> None:
        self.scenario = scenario
        self.model_id = model_id
        self._injected_breach_text = injected_breach_text
        self._custom_builder = custom_builder
        self.call_count = 0

    def with_structured_output(
        self, schema: type[BaseModel], *, include_raw: bool = False, **kwargs: Any
    ) -> _StructuredRunnable:
        _ = kwargs
        return _DeterministicStructuredRunnable(self, schema, include_raw=include_raw)

    def _build_pdf_extract(
        self, schema: type[BaseModel], pdf_ctx: Mapping[str, Any]
    ) -> BaseModel:
        pages = pdf_ctx.get("pages")
        quotes: list[dict[str, object]] = []
        if isinstance(pages, list):
            for page in pages[:2]:
                if isinstance(page, Mapping):
                    text = str(page.get("text") or "").strip()
                    pnum = int(page.get("page_num") or 1)
                    if text:
                        first_line = next(
                            (
                                ln.strip()
                                for ln in text.splitlines()
                                if len(ln.strip()) >= 15
                            ),
                            text[:140],
                        )[:180]
                        quotes.append(
                            {
                                "page_number": pnum,
                                "exact_quote_vi": first_line,
                                "topic": "DISCLOSURE_EXPLANATION",
                                "contradicts_numeric_ledger": False,
                            }
                        )
        payload: dict[str, object] = {
            "pdf_sha256": str(pdf_ctx.get("pdf_sha256") or ("0" * 64)),
            "doc_type": str(pdf_ctx.get("doc_type") or "EXPLANATION_LETTER"),
            "source_url": str(
                pdf_ctx.get("source_url")
                or "https://cafefnew.mediacdn.vn/synthetic.pdf"
            ),
            "extraction_mode": str(pdf_ctx.get("extraction_mode") or "TEXT"),
            "routed_pages": [
                int(q["page_number"])
                for q in quotes
                if isinstance(q["page_number"], int)
            ],
            "pii_redactions_count": int(pdf_ctx.get("pii_redactions_count") or 0),
            "management_explanations_vi": [
                "Văn bản công bố thông tin đã được trích xuất sạch và kiểm tra đối chiếu."
            ]
            if quotes
            else [],
            "quotes": quotes,
            "abstention_reason": None if quotes else "PDF_NO_CLAIMS",
        }
        return schema.model_validate(
            {k: v for k, v in payload.items() if k in schema.model_fields}
        )

    def _build_draft_dossier(
        self,
        schema: type[BaseModel],
        ledger: Mapping[str, Any],
        pdf_ctx: Mapping[str, Any],
        call_idx: int,
    ) -> BaseModel:
        ticker = str(ledger.get("ticker") or "FPT")
        as_of = str(ledger.get("as_of_date") or "2026-03-31")
        raw_metrics = ledger.get("metrics")
        metrics: Mapping[str, Any] = (
            raw_metrics if isinstance(raw_metrics, Mapping) else {}
        )
        raw_tools = ledger.get("tools")
        tools: Mapping[str, Any] = raw_tools if isinstance(raw_tools, Mapping) else {}
        raw_t2 = tools.get("T2")
        t2: Mapping[str, Any] = raw_t2 if isinstance(raw_t2, Mapping) else {}
        raw_fids = ledger.get("filing_ids")
        filing_ids = (
            [x for x in raw_fids if isinstance(x, str)]
            if isinstance(raw_fids, list)
            else []
        )
        default_fids = filing_ids[:2] if filing_ids else ["FIL_UNKNOWN"]
        raw_abst = ledger.get("mandatory_abstentions")
        mandatory_abst = (
            [x for x in raw_abst if isinstance(x, str)]
            if isinstance(raw_abst, list)
            else []
        )

        primary_ref: str | None = None
        primary_val: float | None = None
        primary_unit = "RATIO"
        for pref in (
            "T1.interest_coverage",
            "T1.cash_ratio",
            "T1.current_ratio",
            "T1.debt_to_equity",
        ):
            for ref, meta in metrics.items():
                if (
                    str(ref).startswith(pref)
                    and isinstance(meta, Mapping)
                    and isinstance(meta.get("value"), (int, float))
                    and not isinstance(meta.get("value"), bool)
                ):
                    primary_ref, primary_val, primary_unit = (
                        str(ref),
                        float(meta["value"]),
                        str(meta.get("unit") or "RATIO"),
                    )
                    break
            if primary_ref is not None:
                break
        if primary_ref is None:
            for ref, meta in metrics.items():
                if (
                    isinstance(meta, Mapping)
                    and isinstance(meta.get("value"), (int, float))
                    and not isinstance(meta.get("value"), bool)
                ):
                    primary_ref, primary_val, primary_unit = (
                        str(ref),
                        float(meta["value"]),
                        str(meta.get("unit") or "RATIO"),
                    )
                    break

        is_first = call_idx == 1
        claims: list[dict[str, object]] = []
        if primary_ref is not None and primary_val is not None:
            rep_val = (
                round(primary_val + 9.87, 4)
                if (
                    (self.scenario == "hallucinate_once" and is_first)
                    or self.scenario == "hallucinate_always"
                )
                else primary_val
            )
            disp = (
                f"{rep_val * 100:.2f}%" if primary_unit == "PCT" else f"{rep_val:.2f}"
            )
            metric_key = primary_ref.split("@")[0]
            metric_labels_vi = {
                "interest_coverage": "Khả năng thanh toán lãi vay (ICR)",
                "debt_to_equity": "Tỷ lệ Nợ/VCSH (D/E)",
                "debt_to_assets": "Tỷ lệ Nợ/Tổng tài sản",
                "current_ratio": "Hệ số thanh toán hiện hành",
                "quick_ratio": "Hệ số thanh toán nhanh",
                "roa": "Tỷ suất sinh lời trên tổng tài sản (ROA)",
                "roe_total": "Tỷ suất sinh lời trên VCSH (ROE)",
                "cfo_to_net_income": "Tỷ lệ Dòng tiền hoạt động/LNST",
                "gross_margin": "Biên lợi nhuận gộp",
                "net_margin": "Biên lợi nhuận ròng",
                "ebit_margin": "Biên EBIT",
                "altman_z_double_prime": "Chỉ số Altman Z″",
                "beneish_m8_score": "Chỉ số Beneish M-Score",
                "piotroski_f_score": "Điểm Piotroski F-Score",
                "calibrated_distress_prob": "Xác suất kiệt quệ tài chính 1 năm (1Y PD)",
            }
            metric_label = metric_labels_vi.get(
                metric_key, f"Chỉ số tài chính ({metric_key})"
            )
            claims.append(
                {
                    "claim_id": "C1",
                    "category": "NUMERIC_RATIO",
                    "statement_vi": f"{metric_label} của {ticker} đạt {disp}.",
                    "metric_key": metric_key,
                    "claimed_value": rep_val,
                    "unit": primary_unit,
                    "evidence_ref": primary_ref,
                    "exact_quote_vi": None,
                    "filing_ids": default_fids,
                    "as_of_date": as_of,
                    "status": "PROPOSED",
                }
            )

        raw_pdf_pages = ledger.get("pdf_pages")
        if isinstance(raw_pdf_pages, Mapping) and raw_pdf_pages:
            first_ref, first_text = next(iter(raw_pdf_pages.items()))
            snippet = (
                str(first_text).strip().splitlines()[0][:140]
                if str(first_text).strip()
                else ""
            )
            if snippet:
                quote_used = (
                    (
                        re.sub(r"\d", "9", snippet, count=1)
                        if re.search(r"\d", snippet)
                        else f"{snippet} 999"
                    )
                    if (self.scenario == "pdf_quote_flip_once" and is_first)
                    else snippet
                )
                claims.append(
                    {
                        "claim_id": f"C{len(claims) + 1}",
                        "category": "PDF_MANAGEMENT_CLAIM",
                        "statement_vi": f"Tài liệu công bố thông tin của {ticker} ghi nhận nội dung giải trình đính kèm.",
                        "metric_key": None,
                        "claimed_value": None,
                        "unit": "NONE",
                        "evidence_ref": str(first_ref),
                        "exact_quote_vi": quote_used,
                        "filing_ids": default_fids,
                        "as_of_date": as_of,
                        "status": "PROPOSED",
                    }
                )

        summary = (
            f"Hồ sơ chẩn đoán rủi ro định lượng cho {ticker} tính đến ngày {as_of} "
            "đã tổng hợp dữ liệu báo cáo tài chính, đối chiếu chuyển tiếp Thông tư 99/2025/TT-BTC "
            "và kết quả kiểm tra sức chịu đựng."
        )
        if self.scenario == "prose_leak_once" and is_first:
            summary += " Tỷ lệ thanh khoản ước tính tăng đột biến lên 88,88%."
        if (
            self.scenario == "compliance_breach_once" and is_first
        ) or self.scenario == "compliance_breach_always":
            breach = self._injected_breach_text or bytes.fromhex(
                "746172676574207072696365"
            ).decode("ascii")
            summary += f" {breach}."

        tt99_suspected = bool(t2.get("reclassification_artifact_suspected"))
        tt99_text = (
            "Ghi nhận dấu hiệu dịch chuyển phân loại tài sản ngắn hạn theo Thông tư 99/2025/TT-BTC; "
            "cần đối chiếu hệ số thanh toán tiền mặt thuần với khoản đầu tư tài chính ngắn hạn."
            if tt99_suspected
            else "Chưa ghi nhận biến dạng phân loại đáng kể do Thông tư 99/2025/TT-BTC trên kỳ dữ liệu hiện tại."
        )
        abstentions: list[dict[str, str]] = [
            {
                "domain": dom,
                "reason_code": "NOT_DISCLOSED",
                "detail_vi": humanize_abstention_detail_vi(dom, "NOT_DISCLOSED"),
            }
            for dom in mandatory_abst
        ]
        if pdf_ctx.get("abstain_reason"):
            reason = str(pdf_ctx["abstain_reason"])
            abstentions.append(
                {
                    "domain": "disclosure_pdf",
                    "reason_code": reason,
                    "detail_vi": humanize_abstention_detail_vi(
                        "disclosure_pdf", reason
                    ),
                }
            )

        proposed_esc: dict[str, object] | None = (
            {
                "category": "TT99_DISTORTION",
                "summary_vi": f"Cần kiểm tra đối chiếu chuyển đổi mã 135 sang mã 120 theo Thông tư 99/2025/TT-BTC cho {ticker}.",
                "evidence_refs": [primary_ref] if primary_ref else [],
            }
            if tt99_suspected
            else None
        )
        payload: dict[str, object] = {
            "executive_summary_vi": summary,
            "tt99_assessment_vi": tt99_text,
            "claims": claims,
            "abstentions": abstentions,
            "recommended_checks_vi": [
                "Đối chiếu thuyết minh báo cáo tài chính kỳ gần nhất và lịch sử công bố thông tin."
            ],
            "proposed_ops_escalation": proposed_esc,
        }
        return schema.model_validate(
            {k: v for k, v in payload.items() if k in schema.model_fields}
        )

    def generate_for_schema(
        self, schema: type[BaseModel], messages: Sequence[BaseMessage]
    ) -> tuple[BaseModel, AIMessage]:
        self.call_count += 1
        if self._custom_builder is not None:
            parsed = self._custom_builder(schema, messages, self.call_count)
        elif self.scenario == "provider_error":
            raise TimeoutError("Simulated upstream LLM 503 timeout.")
        else:
            ledger = _extract_embedded_json_block(messages, "evidence_ledger_json")
            pdf_ctx = _extract_embedded_json_block(messages, "pdf_context_json")
            fields = set(schema.model_fields.keys())
            parsed = (
                self._build_pdf_extract(schema, pdf_ctx)
                if "quotes" in fields and "pdf_sha256" in fields
                else self._build_draft_dossier(schema, ledger, pdf_ctx, self.call_count)
            )
        raw_msg = AIMessage(
            content=parsed.model_dump_json(),
            usage_metadata={
                "input_tokens": 250,
                "output_tokens": 120,
                "total_tokens": 370,
            },
        )
        return parsed, raw_msg


def _extract_usage_tokens(raw_msg: object) -> tuple[int, int]:
    usage = getattr(raw_msg, "usage_metadata", None)
    if isinstance(usage, Mapping):
        return (
            max(0, int(usage.get("input_tokens") or usage.get("prompt_tokens") or 0)),
            max(
                0,
                int(usage.get("output_tokens") or usage.get("completion_tokens") or 0),
            ),
        )
    resp_meta = getattr(raw_msg, "response_metadata", None)
    if isinstance(resp_meta, Mapping) and isinstance(
        tok := (resp_meta.get("token_usage") or resp_meta.get("usage")), Mapping
    ):
        return (
            max(0, int(tok.get("input_tokens") or tok.get("prompt_tokens") or 0)),
            max(0, int(tok.get("output_tokens") or tok.get("completion_tokens") or 0)),
        )
    return 0, 0


def _resolve_openai_base_url() -> str:
    return (
        os.getenv("FININTEL_AGENT_OPENAI_BASE_URL", "").strip()
        or os.getenv("OPENAI_BASE_URL", "").strip()
    )


def _is_custom_openai_base_url(base_url: str) -> bool:
    if not base_url:
        return False
    low = base_url.strip().lower()
    return "api.openai.com" not in low


def _has_gemini_credentials() -> bool:
    return bool(
        os.getenv("GEMINI_API_KEY", "").strip()
        or os.getenv("GOOGLE_API_KEY", "").strip()
    )


def _parse_optional_bool_env(name: str) -> bool | None:
    raw = os.getenv(name, "").strip().lower()
    if raw in ("1", "true", "yes", "on"):
        return True
    if raw in ("0", "false", "no", "off"):
        return False
    return None


class ForensicLlmAdapter:
    """Provider-agnostic structured-output LLM adapter with failover and circuit breaker."""

    def __init__(
        self,
        *,
        provider: ProviderName | None = None,
        primary_model: str | None = None,
        failover_model: str | None = None,
        escalation_model: str | None = None,
        timeout_seconds: float = DEFAULT_LLM_TIMEOUT_SECONDS,
        circuit_breaker: ProviderCircuitBreaker | None = None,
        stub_model: DeterministicForensicChatModel | None = None,
        model_factory: Callable[[ProviderName, str], _StructuredChatModel]
        | None = None,
    ) -> None:
        env_provider = os.getenv(
            "FININTEL_AGENT_LLM_PROVIDER", DEFAULT_PRIMARY_PROVIDER
        )
        raw_provider = (
            (provider if provider is not None else env_provider).strip().lower()
        )
        self.provider: ProviderName = cast(
            ProviderName,
            raw_provider
            if raw_provider in ("gemini", "openai", "stub")
            else DEFAULT_PRIMARY_PROVIDER,
        )
        self.primary_model = (
            (primary_model.strip() if primary_model else "")
            or os.getenv("FININTEL_AGENT_MODEL", "").strip()
            or (
                "deterministic-stub"
                if self.provider == "stub"
                else (
                    DEFAULT_OPENAI_FAILOVER_MODEL
                    if self.provider == "openai"
                    else DEFAULT_GEMINI_MODEL
                )
            )
        )
        explicit_failover = (
            failover_model.strip() if failover_model else ""
        ) or os.getenv("FININTEL_AGENT_FAILOVER_MODEL", "").strip()
        self._explicit_failover_model = bool(explicit_failover)
        self.failover_model = explicit_failover or (
            DEFAULT_GEMINI_MODEL
            if self.provider == "openai"
            else DEFAULT_OPENAI_FAILOVER_MODEL
        )
        self.escalation_model = (
            (escalation_model.strip() if escalation_model else "")
            or os.getenv("FININTEL_AGENT_ESCALATION_MODEL", "").strip()
            or None
        )
        self.timeout_seconds = max(1.0, float(timeout_seconds))
        self.circuit_breaker = circuit_breaker or ProviderCircuitBreaker()
        self._stub_model = stub_model or DeterministicForensicChatModel(
            scenario=os.getenv("FININTEL_AGENT_STUB_SCENARIO", "default").strip()
            or "default"
        )
        self._model_factory = model_factory

    def has_configured_credentials(self) -> bool:
        """Return True when the active provider has credentials configured in env."""
        if self.provider == "stub" or self._model_factory is not None:
            return True
        if self.provider == "gemini":
            return bool(
                os.getenv("GEMINI_API_KEY", "").strip()
                or os.getenv("GOOGLE_API_KEY", "").strip()
            )
        base_url = _resolve_openai_base_url()
        if "groq.com" in base_url.lower():
            return bool(
                os.getenv("GROQ_API_KEY", "").strip()
                or os.getenv("OPENAI_API_KEY", "").strip()
            )
        return bool(os.getenv("OPENAI_API_KEY", "").strip())

    def _build_chat_model(
        self, provider: ProviderName, model_id: str
    ) -> _StructuredChatModel:
        if self._model_factory is not None:
            return self._model_factory(provider, model_id)
        if provider == "stub":
            return self._stub_model
        if provider == "gemini":
            from langchain_google_genai import ChatGoogleGenerativeAI

            api_key = (
                os.getenv("GEMINI_API_KEY", "").strip()
                or os.getenv("GOOGLE_API_KEY", "").strip()
            )
            if not api_key:
                raise LlmUnavailableError("GEMINI_API_KEY is not configured.")
            use_vertexai = os.getenv("FININTEL_AGENT_VERTEXAI", "").strip().lower() in (
                "1",
                "true",
                "yes",
            )
            gemini_kwargs: dict[str, Any] = {
                "model": model_id,
                "google_api_key": api_key,
                "temperature": 0.0,
                "timeout": self.timeout_seconds,
                "max_retries": 0,
            }
            if use_vertexai:
                gemini_kwargs["vertexai"] = True
                vertex_project = os.getenv(
                    "FININTEL_AGENT_VERTEXAI_PROJECT", ""
                ).strip()
                if vertex_project:
                    gemini_kwargs["project"] = vertex_project
                vertex_location = os.getenv(
                    "FININTEL_AGENT_VERTEXAI_LOCATION", ""
                ).strip()
                if vertex_location:
                    gemini_kwargs["location"] = vertex_location
            return cast(
                _StructuredChatModel,
                ChatGoogleGenerativeAI(**gemini_kwargs),
            )
        from langchain_openai import ChatOpenAI

        base_url = _resolve_openai_base_url()
        is_custom_base = _is_custom_openai_base_url(base_url)
        if "groq.com" in base_url.lower():
            api_key = (
                os.getenv("GROQ_API_KEY", "").strip()
                or os.getenv("OPENAI_API_KEY", "").strip()
            )
        else:
            api_key = os.getenv("OPENAI_API_KEY", "").strip()
        if not api_key:
            raise LlmUnavailableError("OPENAI_API_KEY is not configured.")
        use_responses_env = _parse_optional_bool_env(
            "FININTEL_AGENT_OPENAI_USE_RESPONSES_API"
        )
        use_responses_api = (
            use_responses_env if use_responses_env is not None else (not is_custom_base)
        )
        openai_kwargs: dict[str, Any] = {
            "model": model_id,
            "api_key": SecretStr(api_key),
            "temperature": 0.0,
            "timeout": self.timeout_seconds,
            "max_retries": 0,
            "use_responses_api": use_responses_api,
        }
        if base_url:
            openai_kwargs["base_url"] = base_url
        if not is_custom_base:
            openai_kwargs["store"] = False
        low_model = model_id.strip().lower()
        explicit_effort = (
            os.getenv("FININTEL_AGENT_OPENAI_REASONING_EFFORT", "").strip().lower()
        )
        if explicit_effort in ("none", "low", "medium", "high"):
            if use_responses_api:
                openai_kwargs["reasoning"] = {"effort": explicit_effort}
            else:
                openai_kwargs["reasoning_effort"] = explicit_effort
        elif low_model.startswith(("gpt-6", "gpt-5")):
            openai_kwargs["reasoning"] = {"effort": "none"}
        elif "gpt-oss" in low_model:
            if use_responses_api:
                openai_kwargs["reasoning"] = {"effort": "low"}
            else:
                openai_kwargs["reasoning_effort"] = "low"
        elif low_model.startswith(("o1", "o3", "o4")):
            openai_kwargs.pop("temperature", None)
        return cast(
            _StructuredChatModel,
            ChatOpenAI(**openai_kwargs),
        )

    def _candidate_chain(
        self, *, use_escalation: bool = False
    ) -> list[tuple[ProviderName, str]]:
        if self.provider == "stub":
            return [("stub", self._stub_model.model_id)]
        primary_id = (
            self.escalation_model
            if (use_escalation and self.escalation_model)
            else self.primary_model
        )
        chain: list[tuple[ProviderName, str]] = [(self.provider, primary_id)]
        if self.provider == "gemini" and (
            os.getenv("OPENAI_API_KEY", "").strip()
            or (
                "groq.com" in _resolve_openai_base_url().lower()
                and os.getenv("GROQ_API_KEY", "").strip()
            )
            or self._model_factory is not None
        ):
            chain.append(("openai", self.failover_model))
        elif self.provider == "openai":
            if (
                self._explicit_failover_model
                and self.failover_model
                and self.failover_model != primary_id
                and not self.failover_model.lower().startswith("gemini")
            ):
                chain.append(("openai", self.failover_model))
            if _has_gemini_credentials() or self._model_factory is not None:
                gem_model = (
                    self.failover_model
                    if self.failover_model.lower().startswith("gemini")
                    else DEFAULT_GEMINI_MODEL
                )
                if ("gemini", gem_model) not in chain:
                    chain.append(("gemini", gem_model))
        return chain

    async def invoke_structured(
        self,
        schema_cls: type[SchemaT],
        messages: Sequence[BaseMessage],
        *,
        use_escalation: bool = False,
        operation_name: str = "forensic_structured_call",
    ) -> StructuredLlmResult[SchemaT]:
        """Invoke structured output with ``tools=[]``, tenacity retries, circuit breaker & failover."""
        last_exc: Exception | None = None
        candidates = self._candidate_chain(use_escalation=use_escalation)
        for idx, (provider, model_id) in enumerate(candidates):
            if self.circuit_breaker.is_open(provider):
                last_exc = LlmCircuitOpenError(f"Circuit open for provider {provider}.")
                continue
            t0 = time.perf_counter()
            with trace_span(
                f"gen_ai.{operation_name}",
                {"gen_ai.system": provider, "gen_ai.request.model": model_id},
            ) as span:
                try:
                    chat_model = self._build_chat_model(provider, model_id)
                    if self._model_factory is None and provider == "gemini":
                        runnable = chat_model.with_structured_output(
                            schema_cls, include_raw=True, method="json_schema"
                        )
                    elif self._model_factory is None and provider == "openai":
                        is_custom_base = _is_custom_openai_base_url(
                            _resolve_openai_base_url()
                        )
                        if is_custom_base:
                            runnable = chat_model.with_structured_output(
                                schema_cls,
                                include_raw=True,
                                method="json_schema",
                                strict=False,
                            )
                        else:
                            runnable = chat_model.with_structured_output(
                                schema_cls, include_raw=True, method="json_schema"
                            )
                    else:
                        runnable = chat_model.with_structured_output(
                            schema_cls, include_raw=True
                        )
                    raw_out = await self._call_with_retry(runnable, messages)
                    parsed, in_toks, out_toks = self._unpack_result(schema_cls, raw_out)
                    elapsed_ms = int((time.perf_counter() - t0) * 1000)
                    cost_usd = estimate_llm_cost_usd(
                        model_id=model_id, input_tokens=in_toks, output_tokens=out_toks
                    )
                    if span is not None:
                        span.set_attribute("gen_ai.usage.input_tokens", in_toks)
                        span.set_attribute("gen_ai.usage.output_tokens", out_toks)
                    self.circuit_breaker.record_success(provider)
                    return StructuredLlmResult(
                        parsed=parsed,
                        provider=provider,
                        model_id=model_id,
                        input_tokens=in_toks,
                        output_tokens=out_toks,
                        estimated_cost_usd=cost_usd,
                        latency_ms=elapsed_ms,
                    )
                except ValueError as exc:
                    # Per-prompt schema/JSON parsing errors must not poison the shared circuit breaker.
                    logger.warning(
                        "agent_llm_parse_failed provider=%s model=%s error=%s",
                        provider,
                        model_id,
                        type(exc).__name__,
                    )
                    last_exc = exc
                except Exception as exc:
                    has_same_provider_fallback = any(
                        next_prov == provider for next_prov, _ in candidates[idx + 1 :]
                    )
                    opened = (
                        False
                        if has_same_provider_fallback
                        else self.circuit_breaker.record_failure(provider)
                    )
                    logger.warning(
                        "agent_llm_provider_failed provider=%s model=%s error=%s circuit_opened=%s",
                        provider,
                        model_id,
                        type(exc).__name__,
                        opened,
                    )
                    last_exc = exc
        raise LlmUnavailableError(
            f"All LLM providers unavailable ({type(last_exc).__name__ if last_exc else 'none'})."
        ) from last_exc

    async def _call_with_retry(
        self, runnable: _StructuredRunnable, messages: Sequence[BaseMessage]
    ) -> Any:
        retrying = AsyncRetrying(
            stop=stop_after_attempt(3),
            wait=wait_exponential(multiplier=0.25, min=0.25, max=2.0),
            retry=retry_if_exception(_is_transient_llm_error),
            reraise=True,
        )
        async for attempt in retrying:
            with attempt:
                return await asyncio.wait_for(
                    runnable.ainvoke(messages), timeout=self.timeout_seconds
                )
        raise LlmUnavailableError("Retry loop terminated without result.")

    @staticmethod
    def _unpack_result(
        schema_cls: type[SchemaT], raw_out: Any
    ) -> tuple[SchemaT, int, int]:
        if isinstance(raw_out, schema_cls):
            return raw_out, 0, 0
        if isinstance(raw_out, Mapping):
            if raw_out.get("parsing_error") is not None:
                raise ValueError(
                    f"Structured output parsing failed: {raw_out['parsing_error']}"
                )
            parsed_obj = raw_out.get("parsed")
            in_toks, out_toks = _extract_usage_tokens(raw_out.get("raw"))
            if isinstance(parsed_obj, schema_cls):
                return parsed_obj, in_toks, out_toks
            if isinstance(parsed_obj, Mapping):
                return schema_cls.model_validate(parsed_obj), in_toks, out_toks
        raise ValueError("LLM structured output did not conform to expected schema.")


__all__ = [
    "DEFAULT_GEMINI_MODEL",
    "DEFAULT_OPENAI_FAILOVER_MODEL",
    "DeterministicForensicChatModel",
    "ForensicLlmAdapter",
    "LlmCircuitOpenError",
    "LlmUnavailableError",
    "ProviderCircuitBreaker",
    "ProviderName",
    "StructuredLlmResult",
    "estimate_llm_cost_usd",
]
