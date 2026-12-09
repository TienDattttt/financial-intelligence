// @vitest-environment jsdom
import * as React from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { CertifiedDossierView } from "@/components/forensic/DossierSections";
import { EscalationsTab } from "@/components/forensic/EscalationsTab";
import { HitlReviewCard } from "@/components/forensic/HitlReviewCard";
import { InvestigationDrawer } from "@/components/forensic/InvestigationDrawer";
import {
  OverlayStateProvider,
  useForensicDrawerActions,
} from "@/components/providers/overlay-context";
import {
  AbstentionsSection,
  PdfExtractPanel,
} from "@/components/forensic/DisclosureAbstentionPanels";
import { AgentErrorBanner } from "@/components/forensic/ForensicBadges";
import {
  AUTH_SESSION_QUERY_KEY,
  useClearAuthSessionAndWorkspace,
  useInvalidateAuthAndWorkspace,
} from "@/hooks/use-auth-workspace";
import {
  canUseForensicAgent,
  computeForensicPollInterval,
  FORENSIC_AGENT_QUERY_KEY,
  isInternalOps,
  useForensicEscalations,
  useForensicInvestigation,
  useForensicInvestigations,
} from "@/hooks/use-forensic-agent";
import {
  AgentApiError,
  agentsApi,
  getAgentErrorDetailVi,
  isSafeDisclosureUrl,
  parseCertifiedDossier,
  type InterruptPayload,
} from "@/lib/agents-api";
import { sanitizeForensicText } from "@/lib/forensic-labels";
import {
  resetObservedSnapshotRegistryForTests,
  setPinnedSnapshotId,
} from "@/lib/api-client";

const FORBIDDEN_TECHNICAL_LEAKS: readonly RegExp[] = [
  /\bREGIME_FALLBACK\b/,
  /\bsnapshot_id\b/,
  /\baudit_quarantine\b/,
  /\bquality_summary\b/,
  /\bBS_TOTAL_EQUITY\b/,
  /\bBS_TOTAL_ASSETS\b/,
  /\bSCREENING_INDICATOR\b/,
  /\bDERIVED_Q4_INPUT\b/,
  /\bBS_IDENTITY_MISMATCH\b/,
  /\bValkey\b/i,
  /look-ahead/i,
  /\bRF_(?:0[1-9]|10)\b/,
  /\.parquet\b/i,
  /\.sqlite\b/i,
  /\bTraceback\b/,
  /[A-Za-z]:\\/,
];

const FORBIDDEN_LEGAL_RE =
  /xếp\s+hạng\s+tín\s+nhiệm|(?:xếp\s+)?bậc\s+tín\s+nhiệm|phân\s+tầng\s+tín\s+nhiệm|\btín\s+nhiệm\b|khuyến\s+nghị\s+(?:mua|bán)/i;

const RUN_ID = "11111111-1111-1111-1111-111111111111";
const STEP_ID = "22222222-2222-2222-2222-222222222222";
const EVENT_ID = "33333333-3333-3333-3333-333333333333";
const ESCALATION_ID = "44444444-4444-4444-4444-444444444444";

const SAMPLE_DETAIL = {
  run_id: RUN_ID,
  ticker: "FPT",
  snapshot_id: "snap_2026_q1",
  as_of_date: "2026-03-31",
  trigger_type: "ON_DEMAND",
  trigger_event_id: EVENT_ID,
  trigger_event_ids: [EVENT_ID],
  include_pdf: true,
  hitl_enabled: true,
  execution_mode: "DETERMINISTIC_ONLY",
  status: "COMPLETED",
  attempt_count: 1,
  max_attempts: 3,
  awaiting_human_expires_at: null,
  interrupt_payload: null,
  dossier: {
    ticker: "FPT",
    snapshot_id: "snap_2026_q1",
    as_of_date: "2026-03-31",
    execution_mode: "DETERMINISTIC_ONLY",
    verifier_status: "CERTIFIED",
    compliance_passed: true,
    executive_summary_vi:
      "Hồ sơ định lượng cho FPT đã được xác minh (BS_TOTAL_ASSETS / RF_05 / snapshot_id).",
    tt99_assessment_vi: "Không phát hiện sai lệch phân loại tiền mặt TT99.",
    claims: [
      {
        claim_id: "C1",
        category: "NUMERIC_RATIO",
        statement_vi: "Tỷ lệ tiền mặt thuần đạt 0,45 lần.",
        metric_key: "pure_cash_ratio",
        claimed_value: 0.45,
        unit: "RATIO",
        evidence_ref: "T1.BS_TOTAL_ASSETS@2026-03-31",
        exact_quote_vi: null,
        filing_ids: ["FIL_FPT_2026Q1"],
        as_of_date: "2026-03-31",
        status: "PROPOSED",
      },
    ],
    abstentions: [
      {
        domain: "fx_debt_exposure",
        reason_code: "NOT_DISCLOSED",
        detail_vi: "Doanh nghiệp không thuyết minh chi tiết dư nợ ngoại tệ.",
      },
    ],
    recommended_checks_vi: [],
    tt99_bridge: {
      has_tt99_period: true,
      reclassification_artifact_suspected: true,
      current: {
        pure_cash_ratio: 0.45,
        canonical_cash_ratio: 0.85,
        cash_ratio_gap: 0.4,
        net_debt_pure_cash_vnd: 2_500_000_000_000,
        canonical_net_debt_vnd: 500_000_000_000,
      },
      baseline: { pure_cash_ratio: 0.42 },
      deltas: {
        st_investments_delta_vnd: 2_000_000_000_000,
        st_receivables_delta_vnd: -1_800_000_000_000,
      },
    },
    reverse_stress_summary: {
      breakeven_interest_rate_shock_bps: 420,
      breakeven_revenue_shock_pct: -0.25,
    },
    human_stress_result: null,
    pdf_extract: {
      pdf_sha256: "abcdef0123456789abcdef0123456789",
      doc_type: "EXPLANATION_LETTER",
      source_url: "https://cafefnew.mediacdn.vn/2026/fpt-giaitrinh.pdf",
      extraction_mode: "TEXT",
      routed_pages: [2, 3],
      pii_redactions_count: 1,
      management_explanations_vi: [],
      quotes: [
        {
          page_number: 2,
          exact_quote_vi: "Khoản tiền gửi có kỳ hạn được trình bày theo TT99.",
          topic: "Phân loại lại TT99",
          contradicts_numeric_ledger: false,
        },
      ],
      abstention_reason: null,
    },
    proposed_ops_escalation: null,
    compliance_disclaimer_vi:
      "Thông tin chỉ mang tính tham khảo phân tích định lượng từ dữ liệu lịch sử.",
  },
  steps: [
    {
      step_id: STEP_ID,
      step_index: 1,
      node_name: "pin_and_gather_node",
      tool_name: "get_forensic_dossier",
      result_sha256: "abcdef0123456789abcdef0123456789",
      result_summary: { keys: ["BS_TOTAL_ASSETS", "quality_summary"] },
      latency_ms: 42,
      created_at: "2026-04-22T08:00:00Z",
    },
  ],
  token_usage: {
    model_id: null,
    prompt_version: "v4.1",
    input_tokens: 0,
    output_tokens: 0,
    estimated_cost_usd: 0,
    elapsed_ms: 90,
  },
  verifier_status: "CERTIFIED",
  compliance_passed: true,
  error_code: null,
  compliance_disclaimer_vi:
    "Thông tin chỉ mang tính tham khảo phân tích định lượng từ dữ liệu lịch sử.",
  created_at: "2026-04-22T08:00:00Z",
  updated_at: "2026-04-22T08:00:10Z",
  completed_at: "2026-04-22T08:00:10Z",
};

const SAMPLE_INTERRUPT: InterruptPayload = {
  preliminary_summary_vi: "Phát hiện áp lực lãi vay khi doanh thu suy giảm.",
  claims: [],
  abstentions: [],
  proposed_stress_shocks: {
    scenario_name: "HITL Stress FPT",
    revenue_shock_pct: -0.15,
    gross_margin_shock_pp: -0.02,
    interest_rate_shock_bps: 200,
    dso_shock_days: 5,
    dio_shock_days: 0,
    fx_depreciation_pct: 0,
  },
  proposed_ops_escalation: {
    category: "TT99_DISTORTION",
    summary_vi: "Đề xuất đối chiếu phân loại tiền gửi ngắn hạn kỳ Q1/2026.",
    evidence_refs: ["T2.current.cash_ratio_gap@2026-03-31"],
  },
  awaiting_human_expires_at: "2026-04-23T08:00:00Z",
  compliance_disclaimer_vi:
    "Thông tin chỉ mang tính tham khảo phân tích định lượng từ dữ liệu lịch sử.",
};

function makeSessionResponse(role: "USER" | "RESEARCHER" | "INTERNAL_OPS") {
  return new Response(
    JSON.stringify({
      authenticated: true,
      auth_configured: true,
      user: {
        user_id: "99999999-9999-9999-9999-999999999999",
        email: `${role.toLowerCase()}@finintel.local`,
        display_name: role,
        role,
        consents: [],
        active_sessions_count: 1,
        created_at: "2026-04-01T00:00:00Z",
      },
    }),
    { status: 200 },
  );
}

function renderWithProviders(ui: React.ReactElement, existingClient?: QueryClient) {
  const client =
    existingClient ??
    new QueryClient({
      defaultOptions: {
        queries: { retry: false },
        mutations: { retry: false },
      },
    });
  return {
    client,
    ...render(
      <QueryClientProvider client={client}>
        <OverlayStateProvider sourceTarget={null} commandOpen={false}>
          {ui}
        </OverlayStateProvider>
      </QueryClientProvider>,
    ),
  };
}

describe("V4 Forensic Agent Web Client, Hooks & UI", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    resetObservedSnapshotRegistryForTests();
  });

  afterEach(() => {
    cleanup();
  });

  it("sends credentials, CSRF, pinned snapshot & strict pin header on POST /investigations", async () => {
    setPinnedSnapshotId("snap_pinned_v9");
    const fetchMock = vi.fn(
      async (_input: RequestInfo | URL, _init?: RequestInit) => {
        void _input;
        void _init;
        return new Response(
          JSON.stringify({
            run_id: RUN_ID,
            ticker: "FPT",
            snapshot_id: "snap_pinned_v9",
            as_of_date: "2026-03-31",
            status: "PENDING",
            execution_mode: "LLM_CERTIFIED",
            cached: false,
            trigger_type: "ON_DEMAND",
            created_at: "2026-04-22T08:00:00Z",
          }),
          { status: 202 },
        );
      },
    );
    vi.stubGlobal("fetch", fetchMock);

    const res = await agentsApi.createInvestigation({
      ticker: "fpt",
      trigger_event_id: EVENT_ID,
      include_pdf: true,
      hitl_enabled: true,
    });

    expect(res.run_id).toBe(RUN_ID);
    const [rawUrl, init] = fetchMock.mock.calls[0];
    expect(String(rawUrl)).toBe("/api/v4/agents/investigations");
    expect(init?.credentials).toBe("include");
    const headers = (init?.headers ?? {}) as Record<string, string>;
    expect(headers["X-Requested-With"]).toBe("FinIntel-Web");
    expect(headers["X-Pin-Snapshot-ID"]).toBe("snap_pinned_v9");
    expect(headers["X-Pin-Snapshot-Strict"]).toBe("1");
  });

  it("uses run_snapshot_id (never snapshot_id) and trigger_event_id on GET /investigations", async () => {
    const fetchMock = vi.fn(
      async (_input: RequestInfo | URL, _init?: RequestInit) => {
        void _input;
        void _init;
        return new Response(
          JSON.stringify({ items: [], total: 0, limit: 20, offset: 0 }),
          { status: 200 },
        );
      },
    );
    vi.stubGlobal("fetch", fetchMock);

    await agentsApi.listInvestigations({
      ticker: "HPG",
      run_snapshot_id: "snap_v9",
      trigger_event_id: EVENT_ID,
    });

    const [rawUrl, init] = fetchMock.mock.calls[0];
    const url = String(rawUrl);
    expect(url).toContain("run_snapshot_id=snap_v9");
    expect(url).not.toContain("?snapshot_id=");
    expect(url).not.toContain("&snapshot_id=");
    expect(url).toContain(`trigger_event_id=${EVENT_ID}`);
    expect(init?.credentials).toBe("include");
  });

  it("sends Idempotency-Key and CSRF header on POST /resume and preserves structured 429 AgentApiError", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            run_id: RUN_ID,
            status: "RESUME_PENDING",
            action: "APPROVE",
            idempotent_replay: false,
            updated_at: "2026-04-22T08:05:00Z",
            completed_at: null,
          }),
          { status: 202 },
        ),
      )
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            detail: "BS_TOTAL_ASSETS leak in finintel_app for snapshot_id",
            error_code: "TICKER_COOLDOWN",
            retry_after_seconds: 120,
          }),
          { status: 429, headers: { "Retry-After": "180" } },
        ),
      );
    vi.stubGlobal("fetch", fetchMock);

    await agentsApi.resumeInvestigation(
      RUN_ID,
      { action: "APPROVE", approve_ops_qa_ticket: false },
      "idem-uuid-1",
    );
    const [, resumeInit] = fetchMock.mock.calls[0] as [string, RequestInit];
    const resumeHeaders = resumeInit.headers as Record<string, string>;
    expect(resumeHeaders["X-Requested-With"]).toBe("FinIntel-Web");
    expect(resumeHeaders["Idempotency-Key"]).toBe("idem-uuid-1");

    await expect(
      agentsApi.createInvestigation({ ticker: "HPG" }),
    ).rejects.toSatisfy((err: unknown) => {
      expect(err).toBeInstanceOf(AgentApiError);
      const e = err as AgentApiError;
      expect(e.status).toBe(429);
      expect(e.errorCode).toBe("TICKER_COOLDOWN");
      expect(e.retryAfterSec).toBe(180);
      expect(e.detail).not.toMatch(/BS_TOTAL_ASSETS|finintel_app|snapshot_id/i);
      return true;
    });
  });

  it("validates disclosure URLs strictly against HTTPS allowlisted hosts", () => {
    expect(isSafeDisclosureUrl("https://cafefnew.mediacdn.vn/2026/bctc.pdf")).toBe(true);
    expect(isSafeDisclosureUrl("https://congbothongtin.ssc.gov.vn/files/doc.pdf")).toBe(true);
    expect(isSafeDisclosureUrl("https://iq.vietcap.com.vn/news/1")).toBe(true);
    expect(isSafeDisclosureUrl("http://cafefnew.mediacdn.vn/doc.pdf")).toBe(false);
    expect(isSafeDisclosureUrl("javascript:alert(1)")).toBe(false);
    expect(isSafeDisclosureUrl("https://evil.example.com/phish.pdf")).toBe(false);
    expect(isSafeDisclosureUrl("https://user:pass@cafefnew.mediacdn.vn/doc.pdf")).toBe(false);
    expect(isSafeDisclosureUrl("https://cafefnew.mediacdn.vn:8443/doc.pdf")).toBe(false);
  });

  it("allows USER, RESEARCHER, and INTERNAL_OPS on V4 investigations, blocks non-ops escalations, and wipes cache on useInvalidateAuthAndWorkspace", async () => {
    expect(canUseForensicAgent("RESEARCHER")).toBe(true);
    expect(canUseForensicAgent("INTERNAL_OPS")).toBe(true);
    expect(canUseForensicAgent("USER")).toBe(true);
    expect(canUseForensicAgent(null)).toBe(false);
    expect(isInternalOps("INTERNAL_OPS")).toBe(true);
    expect(isInternalOps("RESEARCHER")).toBe(false);
    expect(isInternalOps("USER")).toBe(false);

    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      if (String(input) === "/api/v3/auth/session") {
        return new Response(
          JSON.stringify({ authenticated: false, auth_configured: true, user: null }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      return new Response(JSON.stringify({ detail: "forbidden" }), { status: 403 });
    });
    vi.stubGlobal("fetch", fetchMock);

    let triggerInvalidate: (() => Promise<void>) | null = null;
    function Probe() {
      useForensicInvestigations({ ticker: "FPT" });
      useForensicInvestigation(RUN_ID);
      useForensicEscalations({});
      const inv = useInvalidateAuthAndWorkspace();
      triggerInvalidate = inv;
      return <span>probe</span>;
    }

    const { client } = renderWithProviders(<Probe />);
    client.setQueryData([...FORENSIC_AGENT_QUERY_KEY, "investigation", RUN_ID], SAMPLE_DETAIL);
    expect(client.getQueryData([...FORENSIC_AGENT_QUERY_KEY, "investigation", RUN_ID])).toBeDefined();

    await waitFor(() => {
      expect(fetchMock.mock.calls.some(([u]) => String(u) === "/api/v3/auth/session")).toBe(true);
    });
    await new Promise((r) => setTimeout(r, 40));
    expect(fetchMock.mock.calls.filter(([u]) => String(u).includes("/api/v4/agents"))).toHaveLength(0);

    await triggerInvalidate!();
    expect(client.getQueryData([...FORENSIC_AGENT_QUERY_KEY, "investigation", RUN_ID])).toBeUndefined();
  });

  it("computes 2s->4s polling schedule and stops on terminal, AWAITING_HUMAN, or 4xx errors", () => {
    const t0 = 1_000_000;
    expect(computeForensicPollInterval("PENDING", null, t0, t0 + 1_000)).toBe(2000);
    expect(computeForensicPollInterval("RUNNING", null, t0, t0 + 30_000)).toBe(4000);
    expect(computeForensicPollInterval("RESUME_PENDING", null, t0, t0 + 5_000)).toBe(2000);
    for (const st of ["COMPLETED", "ABSTAINED", "FAILED", "CANCELLED", "AWAITING_HUMAN"] as const) {
      expect(computeForensicPollInterval(st, null, t0, t0 + 1000)).toBe(false);
    }
    const err410 = new AgentApiError({ status: 410, errorCode: "SNAPSHOT_EXPIRED", detail: "Expired" });
    expect(computeForensicPollInterval("RUNNING", err410, t0, t0 + 1000)).toBe(false);
  });

  it("converts HitlReviewCard %/pp inputs to decimal fractions and hides ops checkbox for RESEARCHER", () => {
    const onSubmit = vi.fn();
    const { rerender } = render(
      <HitlReviewCard
        runId={RUN_ID}
        ticker="FPT"
        interruptPayload={SAMPLE_INTERRUPT}
        expiresAt={SAMPLE_INTERRUPT.awaiting_human_expires_at}
        userRole="RESEARCHER"
        isSubmitting={false}
        onSubmit={onSubmit}
      />,
    );

    expect(
      screen.queryByRole("checkbox", { name: /Phê duyệt tạo mục giám sát/i }),
    ).toBeNull();
    expect(screen.getByText(/Hạn 24 giờ:/i)).toBeTruthy();

    // Out-of-range input triggers Zod error without submitting
    fireEvent.change(screen.getByLabelText(/Sốc doanh thu/i), {
      target: { value: "-95" },
    });
    fireEvent.click(screen.getByRole("button", { name: /Áp dụng cú sốc/i }));
    expect(screen.getByRole("alert").textContent).toContain("−80%");
    expect(onSubmit).not.toHaveBeenCalled();

    // Valid inputs convert to decimal fractions
    fireEvent.change(screen.getByLabelText(/Sốc doanh thu/i), {
      target: { value: "-20" },
    });
    fireEvent.change(screen.getByLabelText(/Sốc biên gộp/i), {
      target: { value: "-3.5" },
    });
    fireEvent.change(screen.getByLabelText(/Sốc lãi suất/i), {
      target: { value: "350" },
    });
    fireEvent.click(screen.getByRole("button", { name: /Áp dụng cú sốc/i }));

    expect(onSubmit).toHaveBeenCalledTimes(1);
    const [payload, idemKey] = onSubmit.mock.calls[0];
    expect(idemKey).toBeTruthy();
    expect(payload).toEqual({
      action: "ADJUST_STRESS",
      approve_ops_qa_ticket: false,
      stress_overrides: {
        scenario_name: "HITL Stress FPT",
        revenue_shock_pct: -0.2,
        gross_margin_shock_pp: -0.035,
        interest_rate_shock_bps: 350,
        dso_shock_days: 5,
        dio_shock_days: 0,
        fx_depreciation_pct: 0,
      },
    });

    // INTERNAL_OPS sees and can toggle approve_ops_qa_ticket
    rerender(
      <HitlReviewCard
        runId={RUN_ID}
        ticker="FPT"
        interruptPayload={SAMPLE_INTERRUPT}
        expiresAt={SAMPLE_INTERRUPT.awaiting_human_expires_at}
        userRole="INTERNAL_OPS"
        isSubmitting={false}
        onSubmit={onSubmit}
      />,
    );
    const opsCheckbox = screen.getByRole("checkbox", {
      name: /Phê duyệt tạo mục giám sát/i,
    });
    fireEvent.click(opsCheckbox);
    fireEvent.click(screen.getByRole("button", { name: /Phê duyệt & Chứng thực/i }));
    expect(onSubmit).toHaveBeenCalledTimes(2);
    expect(onSubmit.mock.calls[1][0]).toEqual({
      action: "APPROVE",
      stress_overrides: null,
      approve_ops_qa_ticket: true,
    });
  });

  it("renders InvestigationDrawer certified & deterministic badges, allowlisted PDF link, and zero leaks", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url === "/api/v3/auth/session") return makeSessionResponse("RESEARCHER");
      if (url === `/api/v4/agents/investigations/${RUN_ID}`) {
        return new Response(JSON.stringify(SAMPLE_DETAIL), { status: 200 });
      }
      return new Response(JSON.stringify({ items: [], total: 0, limit: 5, offset: 0 }), {
        status: 200,
      });
    });
    vi.stubGlobal("fetch", fetchMock);

    function Launcher() {
      const { openForensicDrawer } = useForensicDrawerActions();
      return (
        <>
          <button
            type="button"
            onClick={() => openForensicDrawer({ ticker: "FPT", runId: RUN_ID })}
          >
            Mở điều tra FPT
          </button>
          <InvestigationDrawer />
        </>
      );
    }

    renderWithProviders(<Launcher />);
    fireEvent.click(screen.getByRole("button", { name: "Mở điều tra FPT" }));

    const dialog = await screen.findByRole("dialog");
    await waitFor(() => {
      expect(screen.getByText("Đã chứng thực số liệu")).toBeTruthy();
      expect(screen.getByText("Định lượng thuần · 0 LLM")).toBeTruthy();
      expect(screen.getByText("Cầu đối chiếu Tiền mặt thuần TT99/2025")).toBeTruthy();
    });

    const pdfLink = screen.getByRole("link", { name: /Mở tài liệu công bố gốc/i });
    expect(pdfLink.getAttribute("href")).toBe(
      "https://cafefnew.mediacdn.vn/2026/fpt-giaitrinh.pdf",
    );
    expect(pdfLink.getAttribute("target")).toBe("_blank");
    expect(pdfLink.getAttribute("rel")).toBe("noopener noreferrer");
    expect(dialog.querySelector("iframe")).toBeNull();
    expect(dialog.querySelector("object")).toBeNull();

    const visibleText = dialog.textContent ?? "";
    for (const pat of FORBIDDEN_TECHNICAL_LEAKS) {
      expect(pat.test(visibleText), `Leaked technical token ${pat}`).toBe(false);
    }
    expect(FORBIDDEN_LEGAL_RE.test(visibleText)).toBe(false);
  });

  it("lists and patches forensic escalations in EscalationsTab with bounded 200-char note", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url === "/api/v3/auth/session") return makeSessionResponse("INTERNAL_OPS");
      if (url.startsWith("/api/v4/agents/escalations") && (!init?.method || init.method === "GET")) {
        return new Response(
          JSON.stringify({
            items: [
              {
                escalation_id: ESCALATION_ID,
                run_id: RUN_ID,
                ticker: "FPT",
                snapshot_id: "snap_2026_q1",
                approved_by_user_id: null,
                approved_by_role: "INTERNAL_OPS",
                category: "TT99_DISTORTION",
                summary_vi: "Phát hiện chênh lệch phân loại tiền gửi TT99 (BS_TOTAL_ASSETS).",
                evidence_refs: ["T2.current.cash_ratio_gap@2026-03-31"],
                status: "OPEN",
                resolution_note: null,
                resolved_by_user_id: null,
                created_at: "2026-04-22T08:10:00Z",
                updated_at: "2026-04-22T08:10:00Z",
              },
            ],
            total: 1,
            limit: 50,
            offset: 0,
          }),
          { status: 200 },
        );
      }
      if (url === `/api/v4/agents/escalations/${ESCALATION_ID}` && init?.method === "PATCH") {
        return new Response(
          JSON.stringify({
            escalation_id: ESCALATION_ID,
            run_id: RUN_ID,
            ticker: "FPT",
            snapshot_id: "snap_2026_q1",
            approved_by_user_id: null,
            approved_by_role: "INTERNAL_OPS",
            category: "TT99_DISTORTION",
            summary_vi: "Phát hiện chênh lệch phân loại tiền gửi TT99.",
            evidence_refs: ["T2.current.cash_ratio_gap@2026-03-31"],
            status: "CLOSED",
            resolution_note: "Đã đối chiếu BCTC gốc hợp nhất.",
            resolved_by_user_id: "99999999-9999-9999-9999-999999999999",
            created_at: "2026-04-22T08:10:00Z",
            updated_at: "2026-04-22T09:00:00Z",
          }),
          { status: 200 },
        );
      }
      return new Response(JSON.stringify({}), { status: 404 });
    });
    vi.stubGlobal("fetch", fetchMock);

    const { container } = renderWithProviders(<EscalationsTab />);
    await screen.findByRole("heading", {
      name: /Chi tiết giám sát: FPT · Sai lệch chuyển đổi TT99/i,
    });

    expect(container.textContent).not.toMatch(/BS_TOTAL_ASSETS|snapshot_id/i);

    const noteInput = screen.getByLabelText(/Ghi chú xử lý vận hành/i);
    fireEvent.change(noteInput, {
      target: { value: "Đã đối chiếu BCTC gốc hợp nhất." },
    });
    fireEvent.click(screen.getByRole("button", { name: /Đóng mục giám sát/i }));

    await screen.findByText(/Đã đóng mục giám sát AI cho FPT\./i);
    const patchCall = fetchMock.mock.calls.find(
      ([u, i]) =>
        String(u) === `/api/v4/agents/escalations/${ESCALATION_ID}` &&
        (i as RequestInit | undefined)?.method === "PATCH",
    );
    expect(patchCall).toBeDefined();
    const patchHeaders = (patchCall?.[1]?.headers ?? {}) as Record<string, string>;
    expect(patchHeaders["X-Requested-With"]).toBe("FinIntel-Web");
  });

  it("handles 410 SNAPSHOT_EXPIRED recovery and suppresses non-allowlisted PDF source URLs", async () => {
    setPinnedSnapshotId("snap_stale");
    const unsafePdfDetail = {
      ...SAMPLE_DETAIL,
      dossier: {
        ...SAMPLE_DETAIL.dossier,
        pdf_extract: {
          ...SAMPLE_DETAIL.dossier.pdf_extract,
          source_url: "https://evil.example.com/phishing.pdf",
        },
      },
    };
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url === "/api/v3/auth/session") return makeSessionResponse("RESEARCHER");
      if (url === `/api/v4/agents/investigations/${RUN_ID}`) {
        return new Response(JSON.stringify(unsafePdfDetail), { status: 200 });
      }
      if (url.startsWith("/api/v4/agents/investigations") && (!init?.method || init.method === "GET")) {
        return new Response(JSON.stringify({ items: [], total: 0, limit: 5, offset: 0 }), {
          status: 200,
        });
      }
      if (url === "/api/v4/agents/investigations" && init?.method === "POST") {
        const hdrs = (init.headers ?? {}) as Record<string, string>;
        if (hdrs["X-Pin-Snapshot-ID"] === "snap_stale") {
          return new Response(
            JSON.stringify({
              detail: "Bản dữ liệu đã hết hạn.",
              error_code: "SNAPSHOT_EXPIRED",
            }),
            { status: 410 },
          );
        }
        return new Response(
          JSON.stringify({
            run_id: RUN_ID,
            ticker: "FPT",
            snapshot_id: "snap_fresh",
            as_of_date: "2026-03-31",
            status: "COMPLETED",
            execution_mode: "DETERMINISTIC_ONLY",
            cached: false,
            trigger_type: "ON_DEMAND",
            created_at: "2026-04-22T08:00:00Z",
          }),
          { status: 202 },
        );
      }
      return new Response(JSON.stringify({}), { status: 404 });
    });
    vi.stubGlobal("fetch", fetchMock);

    function RecoveryLauncher() {
      const { openForensicDrawer } = useForensicDrawerActions();
      return (
        <>
          <button type="button" onClick={() => openForensicDrawer({ ticker: "FPT" })}>
            Mở khôi phục
          </button>
          <InvestigationDrawer />
        </>
      );
    }

    renderWithProviders(<RecoveryLauncher />);
    fireEvent.click(screen.getByRole("button", { name: "Mở khôi phục" }));
    fireEvent.click(await screen.findByRole("button", { name: /Bắt đầu điều tra AI/i }));

    const refreshBtn = await screen.findByRole("button", {
      name: /Tải lại dữ liệu mới nhất/i,
    });
    fireEvent.click(refreshBtn);

    await screen.findByText("Đã chứng thực số liệu");
    expect(screen.queryByRole("link", { name: /Mở tài liệu công bố gốc/i })).toBeNull();
  });

  it("blocks blank HitlReviewCard inputs and normalizes VN comma decimals and Unicode minus", () => {
    const onSubmit = vi.fn();
    render(
      <HitlReviewCard
        runId={RUN_ID}
        ticker="FPT"
        interruptPayload={SAMPLE_INTERRUPT}
        expiresAt={SAMPLE_INTERRUPT.awaiting_human_expires_at}
        userRole="RESEARCHER"
        isSubmitting={false}
        onSubmit={onSubmit}
      />,
    );

    fireEvent.change(screen.getByLabelText(/Sốc doanh thu/i), { target: { value: "   " } });
    fireEvent.click(screen.getByRole("button", { name: /Áp dụng cú sốc/i }));
    expect(screen.getByRole("alert").textContent).toMatch(/Vui lòng nhập/i);
    expect(onSubmit).not.toHaveBeenCalled();

    fireEvent.change(screen.getByLabelText(/Sốc doanh thu/i), { target: { value: "−20,5" } });
    fireEvent.change(screen.getByLabelText(/Sốc biên gộp/i), { target: { value: "−3,5" } });
    fireEvent.change(screen.getByLabelText(/Sốc lãi suất/i), { target: { value: "250" } });
    fireEvent.click(screen.getByRole("button", { name: /Áp dụng cú sốc/i }));

    expect(onSubmit).toHaveBeenCalledTimes(1);
    expect(onSubmit.mock.calls[0][0]).toEqual({
      action: "ADJUST_STRESS",
      approve_ops_qa_ticket: false,
      stress_overrides: expect.objectContaining({
        revenue_shock_pct: -0.205,
        gross_margin_shock_pp: -0.035,
        interest_rate_shock_bps: 250,
      }),
    });
  });

  it("preserves existing resolution_note when closing an auto-selected ACKNOWLEDGED escalation", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url === "/api/v3/auth/session") return makeSessionResponse("INTERNAL_OPS");
      if (url.startsWith("/api/v4/agents/escalations") && (!init?.method || init.method === "GET")) {
        return new Response(
          JSON.stringify({
            items: [
              {
                escalation_id: ESCALATION_ID,
                run_id: RUN_ID,
                ticker: "HPG",
                snapshot_id: "snap_2026_q1",
                approved_by_user_id: null,
                approved_by_role: "INTERNAL_OPS",
                category: "FILING_ANOMALY",
                summary_vi: "Cần rà soát thuyết minh BCTC Q1/2026.",
                evidence_refs: [],
                status: "ACKNOWLEDGED",
                resolution_note: "Đã tiếp nhận và phân công kiểm tra.",
                resolved_by_user_id: null,
                created_at: "2026-04-22T08:10:00Z",
                updated_at: "2026-04-22T08:20:00Z",
              },
            ],
            total: 1,
            limit: 50,
            offset: 0,
          }),
          { status: 200 },
        );
      }
      if (url === `/api/v4/agents/escalations/${ESCALATION_ID}` && init?.method === "PATCH") {
        const sent = JSON.parse(String(init.body ?? "{}")) as {
          status: string;
          resolution_note: string | null;
        };
        return new Response(
          JSON.stringify({
            escalation_id: ESCALATION_ID,
            run_id: RUN_ID,
            ticker: "HPG",
            snapshot_id: "snap_2026_q1",
            approved_by_user_id: null,
            approved_by_role: "INTERNAL_OPS",
            category: "FILING_ANOMALY",
            summary_vi: "Cần rà soát thuyết minh BCTC Q1/2026.",
            evidence_refs: [],
            status: sent.status,
            resolution_note: sent.resolution_note,
            resolved_by_user_id: null,
            created_at: "2026-04-22T08:10:00Z",
            updated_at: "2026-04-22T09:00:00Z",
          }),
          { status: 200 },
        );
      }
      return new Response(JSON.stringify({}), { status: 404 });
    });
    vi.stubGlobal("fetch", fetchMock);

    renderWithProviders(<EscalationsTab />);
    await screen.findByRole("heading", { name: /Chi tiết giám sát: HPG/i });

    const noteInput = screen.getByLabelText(/Ghi chú xử lý vận hành/i) as HTMLInputElement;
    expect(noteInput.value).toBe("Đã tiếp nhận và phân công kiểm tra.");

    fireEvent.click(screen.getByRole("button", { name: /Đóng mục giám sát/i }));
    await screen.findByText(/Đã đóng mục giám sát AI cho HPG\./i);

    const patchCall = fetchMock.mock.calls.find(
      ([u, i]) =>
        String(u) === `/api/v4/agents/escalations/${ESCALATION_ID}` &&
        (i as RequestInit | undefined)?.method === "PATCH",
    );
    const body = JSON.parse(String(patchCall?.[1]?.body ?? "{}")) as {
      status: string;
      resolution_note: string | null;
    };
    expect(body).toEqual({
      status: "CLOSED",
      resolution_note: "Đã tiếp nhận và phân công kiểm tra.",
    });
  });

  it("renders non-blank Vietnamese terminal panels for FAILED (LEASE_EXHAUSTED) and CANCELLED runs", async () => {
    let mode: "FAILED" | "CANCELLED" = "FAILED";
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url === "/api/v3/auth/session") return makeSessionResponse("RESEARCHER");
      if (url === `/api/v4/agents/investigations/${RUN_ID}`) {
        return new Response(
          JSON.stringify({
            ...SAMPLE_DETAIL,
            status: mode,
            verifier_status: null,
            dossier: null,
            steps: [],
            error_code: mode === "FAILED" ? "LEASE_EXHAUSTED" : null,
          }),
          { status: 200 },
        );
      }
      return new Response(JSON.stringify({ items: [], total: 0, limit: 5, offset: 0 }), {
        status: 200,
      });
    });
    vi.stubGlobal("fetch", fetchMock);

    function TermLauncher() {
      const { openForensicDrawer } = useForensicDrawerActions();
      return (
        <>
          <button
            type="button"
            onClick={() => openForensicDrawer({ ticker: "FPT", runId: RUN_ID })}
          >
            Mở kết thúc
          </button>
          <InvestigationDrawer />
        </>
      );
    }

    const { unmount } = renderWithProviders(<TermLauncher />);
    fireEvent.click(screen.getByRole("button", { name: "Mở kết thúc" }));
    await screen.findByText(/vượt quá số lần thử lại cho phép/i);
    expect(screen.getByRole("button", { name: /Tạo phiên điều tra mới/i })).toBeTruthy();
    unmount();

    mode = "CANCELLED";
    renderWithProviders(<TermLauncher />);
    fireEvent.click(screen.getByRole("button", { name: "Mở kết thúc" }));
    await screen.findByRole("heading", { name: /Phiên điều tra đã được hủy/i });
    expect(screen.getByRole("button", { name: /Tạo phiên điều tra mới/i })).toBeTruthy();
  });

  it("sanitizes standalone Valkey and look-ahead in AgentApiError and avoids '- tỷ' for null/zero VND", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url === "/api/v3/auth/session") return makeSessionResponse("RESEARCHER");
      if (url === `/api/v4/agents/investigations/${RUN_ID}`) {
        return new Response(
          JSON.stringify({
            ...SAMPLE_DETAIL,
            dossier: {
              ...SAMPLE_DETAIL.dossier,
              tt99_bridge: {
                has_tt99_period: true,
                reclassification_artifact_suspected: false,
                current: {
                  pure_cash_ratio: 0.4,
                  canonical_cash_ratio: 0.4,
                  cash_ratio_gap: 0,
                  net_debt_pure_cash_vnd: null,
                  canonical_net_debt_vnd: 0,
                },
                baseline: { pure_cash_ratio: 0.4 },
                deltas: {
                  st_investments_delta_vnd: null,
                  st_receivables_delta_vnd: 0,
                },
              },
            },
          }),
          { status: 200 },
        );
      }
      return new Response(
        JSON.stringify({
          detail: "Valkey timeout detected during look-ahead guard",
          error_code: "SERVICE_UNAVAILABLE",
        }),
        { status: 503 },
      );
    });
    vi.stubGlobal("fetch", fetchMock);

    await expect(
      agentsApi.createInvestigation({ ticker: "FPT" }),
    ).rejects.toSatisfy((err: unknown) => {
      expect(err).toBeInstanceOf(AgentApiError);
      expect((err as AgentApiError).detail).not.toMatch(/\bValkey\b|look-ahead/i);
      return true;
    });

    function BridgeLauncher() {
      const { openForensicDrawer } = useForensicDrawerActions();
      return (
        <>
          <button
            type="button"
            onClick={() => openForensicDrawer({ ticker: "FPT", runId: RUN_ID })}
          >
            Mở cầu TT99
          </button>
          <InvestigationDrawer />
        </>
      );
    }

    renderWithProviders(<BridgeLauncher />);
    fireEvent.click(screen.getByRole("button", { name: "Mở cầu TT99" }));
    const dialog = await screen.findByRole("dialog");
    await screen.findByText("Cầu đối chiếu Tiền mặt thuần TT99/2025");
    expect(dialog.textContent).not.toMatch(/[-–]\s*tỷ/);
    expect(dialog.textContent).toContain("0 tỷ");
  });

  it("humanizes abstention details and PDF doc_type/topic labels without raw snake_case or ALL_CAPS enums", () => {
    render(
      <div>
        <PdfExtractPanel
          extract={{
            pdf_sha256: "a".repeat(64),
            doc_type: "BCTC_WITH_EXPLANATION",
            source_url: "https://cafefnew.mediacdn.vn/doc.pdf",
            extraction_mode: "TEXT",
            routed_pages: [1, 2],
            pii_redactions_count: 0,
            management_explanations_vi: [],
            quotes: [
              {
                page_number: 1,
                exact_quote_vi: "Chi phí lãi vay tăng trong kỳ.",
                topic: "DISCLOSURE_EXPLANATION",
                contradicts_numeric_ledger: false,
              },
            ],
            abstention_reason: null,
          }}
        />
        <AbstentionsSection
          abstentions={[
            {
              domain: "fx_debt_exposure",
              reason_code: "PORT_DATA_ABSENT",
              detail_vi: "Miền dữ liệu fx_debt_exposure chưa có (PORT_DATA_ABSENT).",
            },
            {
              domain: "corporate_bond_signals",
              reason_code: "NOT_DISCLOSED",
              detail_vi: "Miền dữ liệu corporate_bond_signals chưa công bố.",
            },
            {
              domain: "merton_dtd",
              reason_code: "NOT_DISCLOSED",
              detail_vi: "Miền dữ liệu merton_dtd chưa công bố.",
            },
            {
              domain: "disclosure_pdf",
              reason_code: "SCANNED_PDF_PII_POLICY",
              detail_vi: "PDF bị chặn (SCANNED_PDF_PII_POLICY).",
            },
          ]}
        />
      </div>,
    );

    const txt = document.body.textContent ?? "";
    expect(txt).toContain("BCTC kèm công văn giải trình");
    expect(txt).toContain("Giải trình công bố thông tin");
    expect(txt).toContain("Dư nợ ngoại tệ");
    expect(txt).toContain("Tín hiệu trái phiếu doanh nghiệp");
    expect(txt).toContain("Chỉ số xác suất vỡ nợ cấu trúc Merton");
    expect(txt).not.toMatch(
      /\b(?:fx_debt_exposure|corporate_bond_signals|merton_dtd|SCANNED_PDF_PII_POLICY|PORT_DATA_ABSENT|DISCLOSURE_EXPLANATION|BCTC_WITH_EXPLANATION)\b/,
    );
  });

  it("deduplicates cooldown retry-after copy in AgentErrorBanner and clears private queries on logout without 401 refetches", async () => {
    const dupErr = new AgentApiError({
      status: 429,
      errorCode: "TICKER_COOLDOWN",
      detail: "Mã FPT đang trong thời gian chờ. Vui lòng thử lại sau 240 giây.",
      retryAfterSec: 240,
    });
    const { rerender } = render(<AgentErrorBanner error={dupErr} />);
    const dupMatches = (screen.getByRole("alert").textContent ?? "").match(/thử lại sau/gi) ?? [];
    expect(dupMatches).toHaveLength(1);

    const plainErr = new AgentApiError({
      status: 429,
      errorCode: "USER_QUOTA_EXCEEDED",
      detail: "Tài khoản đã đạt giới hạn lượt điều tra.",
      retryAfterSec: 90,
    });
    rerender(<AgentErrorBanner error={plainErr} />);
    expect(screen.getByRole("alert").textContent).toContain("Vui lòng thử lại sau 90 giây.");

    const fetchMock = vi.fn(async () => new Response(JSON.stringify({}), { status: 401 }));
    vi.stubGlobal("fetch", fetchMock);
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    client.setQueryData(AUTH_SESSION_QUERY_KEY, {
      authenticated: true,
      auth_configured: true,
      user: { user_id: "u1", email: "ops@finintel.local", role: "INTERNAL_OPS" },
    });
    client.setQueryData(["auth", "sessions"], { sessions: [{ session_id: "s1" }] });
    client.setQueryData(["audit", "my-activity"], { items: [] });
    client.setQueryData(["workspace", "watchlists"], { watchlists: [] });

    let triggerClear: (() => Promise<void>) | null = null;
    function LogoutHarness() {
      const clearAuth = useClearAuthSessionAndWorkspace();
      triggerClear = clearAuth;
      return null;
    }
    render(
      <QueryClientProvider client={client}>
        <LogoutHarness />
      </QueryClientProvider>,
    );
    await triggerClear!();
    expect(client.getQueryData(AUTH_SESSION_QUERY_KEY)).toEqual({
      authenticated: false,
      auth_configured: true,
      user: null,
    });
    expect(client.getQueryData(["auth", "sessions"])).toBeUndefined();
    expect(client.getQueryData(["audit", "my-activity"])).toBeUndefined();
    expect(client.getQueryData(["workspace", "watchlists"])).toBeUndefined();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("supports HITL_TIMEOUT error code, www.hsx.vn/www.hnx.vn hosts, and defensive compliance stripping in sanitizeForensicText", () => {
    expect(getAgentErrorDetailVi("HITL_TIMEOUT")).toMatch(/24 giờ|hết hạn|quá thời hạn/i);
    expect(isSafeDisclosureUrl("https://www.hsx.vn/Modules/Listed/Web/News/doc.pdf")).toBe(true);
    expect(isSafeDisclosureUrl("https://www.hnx.vn/vi-vn/doc.pdf")).toBe(true);

    const dirty = "Cảnh báo x\u200bếp hạng tín nhiệm nội bộ và khuyến nghị mua cổ phiếu.";
    const clean = sanitizeForensicText(dirty);
    expect(clean).not.toMatch(FORBIDDEN_LEGAL_RE);
  });

  it("renders recommended_checks_vi and formats irBreak === 0 without +0 bps in CertifiedDossierView", () => {
    const parsedDossier = parseCertifiedDossier({
      ...SAMPLE_DETAIL.dossier,
      recommended_checks_vi: [
        "Đối chiếu thuyết minh số 5 về tiền gửi có kỳ hạn.",
        "snapshot_id",
      ],
      reverse_stress_summary: {
        breakeven_interest_rate_shock_bps: 0,
        breakeven_revenue_shock_pct: -0.1,
      },
    });
    expect(parsedDossier).not.toBeNull();
    render(<CertifiedDossierView dossier={parsedDossier!} />);
    expect(screen.getByText(/Hạng mục cần đối chiếu tiếp theo/i)).toBeTruthy();
    expect(screen.getByText(/Đối chiếu thuyết minh số 5 về tiền gửi có kỳ hạn/i)).toBeTruthy();
    expect(screen.getByText(/0 bps \(đã chạm ngưỡng\)/i)).toBeTruthy();
    expect(document.body.textContent ?? "").not.toContain("+0 bps");
  });

  it("resets HitlReviewCard idempotency key after 409 IDEMPOTENCY_CONFLICT and restarts AgentErrorBanner countdown on consecutive 429s", () => {
    const onSubmit = vi.fn();
    const { rerender } = render(
      <HitlReviewCard
        runId={RUN_ID}
        ticker="FPT"
        interruptPayload={SAMPLE_INTERRUPT}
        userRole="RESEARCHER"
        isSubmitting={false}
        submitError={null}
        onSubmit={onSubmit}
      />,
    );
    fireEvent.click(screen.getByRole("button", { name: /Phê duyệt & Chứng thực/i }));
    const firstKey = onSubmit.mock.calls[0][1] as string;

    // Same intent without conflict reuses the same key
    fireEvent.click(screen.getByRole("button", { name: /Phê duyệt & Chứng thực/i }));
    expect(onSubmit.mock.calls[1][1]).toBe(firstKey);

    // After 409 IDEMPOTENCY_CONFLICT, retrying MUST mint a fresh Idempotency-Key
    rerender(
      <HitlReviewCard
        runId={RUN_ID}
        ticker="FPT"
        interruptPayload={SAMPLE_INTERRUPT}
        userRole="RESEARCHER"
        isSubmitting={false}
        submitError={
          new AgentApiError({
            status: 409,
            errorCode: "IDEMPOTENCY_CONFLICT",
            detail: "Trùng khóa với tham số khác.",
          })
        }
        onSubmit={onSubmit}
      />,
    );
    fireEvent.click(screen.getByRole("button", { name: /Phê duyệt & Chứng thực/i }));
    const thirdKey = onSubmit.mock.calls[2][1] as string;
    expect(thirdKey).not.toBe(firstKey);

    vi.useFakeTimers();
    try {
      const errA = new AgentApiError({
        status: 429,
        errorCode: "USER_QUOTA_EXCEEDED",
        detail: "Giới hạn lượt điều tra.",
        retryAfterSec: 30,
      });
      const { rerender: rerenderBanner } = render(<AgentErrorBanner error={errA} />);
      act(() => {
        vi.advanceTimersByTime(5_000);
      });
      expect(screen.getByText(/25 giây/)).toBeTruthy();

      const errB = new AgentApiError({
        status: 429,
        errorCode: "USER_QUOTA_EXCEEDED",
        detail: "Giới hạn lượt điều tra.",
        retryAfterSec: 30,
      });
      rerenderBanner(<AgentErrorBanner error={errB} />);
      expect(screen.getByText(/30 giây/)).toBeTruthy();

      const err401 = new AgentApiError({
        status: 401,
        detail: "Vui lòng đăng nhập.",
      });
      rerenderBanner(<AgentErrorBanner error={err401} />);
      expect(
        screen.getByRole("link", { name: /Đăng nhập lại/i }).getAttribute("href"),
      ).toBe("/auth/login");
    } finally {
      vi.useRealTimers();
    }
  });

  it("guards InvestigationDrawer against cross-ticker stale start resolution, allows 1000-char notes, and hides Ack button on CLOSED escalations", async () => {
    let resolveFptStart!: (res: Response) => void;
    const fptStartPromise = new Promise<Response>((resolve) => {
      resolveFptStart = resolve;
    });
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url === "/api/v3/auth/session") return makeSessionResponse("INTERNAL_OPS");
      if (url === "/api/v4/agents/investigations" && init?.method === "POST") {
        return fptStartPromise;
      }
      if (url.startsWith("/api/v4/agents/investigations")) {
        return new Response(JSON.stringify({ items: [], total: 0, limit: 5, offset: 0 }), { status: 200 });
      }
      if (url.startsWith("/api/v4/agents/escalations")) {
        return new Response(
          JSON.stringify({
            items: [
              {
                escalation_id: ESCALATION_ID,
                run_id: RUN_ID,
                ticker: "HPG",
                snapshot_id: "snap_2026_q1",
                approved_by_user_id: null,
                approved_by_role: "INTERNAL_OPS",
                category: "FILING_ANOMALY",
                summary_vi: "Đã xử lý xong.",
                evidence_refs: [],
                status: "CLOSED",
                resolution_note: "X".repeat(350),
                resolved_by_user_id: null,
                created_at: "2026-04-22T08:10:00Z",
                updated_at: "2026-04-22T08:20:00Z",
              },
            ],
            total: 1,
            limit: 50,
            offset: 0,
          }),
          { status: 200 },
        );
      }
      return new Response(JSON.stringify({}), { status: 404 });
    });
    vi.stubGlobal("fetch", fetchMock);

    function SwitchHarness() {
      const { openForensicDrawer } = useForensicDrawerActions();
      return (
        <>
          <button type="button" onClick={() => openForensicDrawer({ ticker: "FPT" })}>
            Mở FPT
          </button>
          <button type="button" onClick={() => openForensicDrawer({ ticker: "HPG" })}>
            Mở HPG
          </button>
          <InvestigationDrawer />
        </>
      );
    }

    const { unmount } = renderWithProviders(<SwitchHarness />);
    fireEvent.click(screen.getByRole("button", { name: "Mở FPT" }));
    const startBtn = await screen.findByRole("button", { name: /Bắt đầu điều tra AI/i });
    fireEvent.click(startBtn);

    // Switch drawer to HPG BEFORE FPT's POST resolves (button is aria-hidden behind modal)
    fireEvent.click(screen.getByRole("button", { name: "Mở HPG", hidden: true }));
    await screen.findByText(/Hồ sơ phân tích điều tra HPG/i);

    // Now FPT's stale POST resolves — must NOT switch HPG drawer to FPT's run_id!
    resolveFptStart(
      new Response(
        JSON.stringify({
          run_id: RUN_ID,
          ticker: "FPT",
          snapshot_id: "snap_2026_q1",
          as_of_date: "2026-03-31",
          status: "PENDING",
          execution_mode: "LLM_CERTIFIED",
          cached: false,
          trigger_type: "ON_DEMAND",
          created_at: "2026-04-22T08:00:00Z",
        }),
        { status: 202 },
      ),
    );
    await new Promise((r) => setTimeout(r, 40));
    expect(
      fetchMock.mock.calls.some(([u]) => String(u) === `/api/v4/agents/investigations/${RUN_ID}`),
    ).toBe(false);
    unmount();

    // EscalationsTab: 1000-char limit & Ack button hidden when CLOSED
    renderWithProviders(<EscalationsTab />);
    await screen.findByRole("heading", { name: /Chi tiết giám sát: HPG/i });
    const noteInput = screen.getByLabelText(/Ghi chú xử lý vận hành/i) as HTMLInputElement;
    expect(noteInput.maxLength).toBe(1000);
    expect(noteInput.value.length).toBe(350);
    expect(screen.queryByRole("button", { name: /Xác nhận tiếp nhận/i })).toBeNull();
  });
});
