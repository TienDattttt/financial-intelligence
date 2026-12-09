import React from "react";
import { Linking } from "react-native";
import { fireEvent, render, waitFor, within } from "@testing-library/react-native";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

import {
  ApiClientError,
  ApiError,
  getPinnedSnapshotId,
  resetApiClientForTests,
  setPinnedSnapshotId,
} from "@/api/client";
import {
  computeForensicPollIntervalMs,
  fetchForensicInvestigations,
  resumeForensicInvestigation,
  startForensicInvestigation,
  type CertifiedForensicDossier,
  type InterruptPayload,
  type OpsEscalationItem,
} from "@/api/queries/forensic-agent";
import * as SessionModule from "@/auth/session-provider";
import { NetworkProvider } from "@/cache/network-context";
import {
  PRIVATE_QUERY_PREFIXES,
  isPublicPersistableQueryKey,
} from "@/cache/public-cache-policy";
import { ToastProvider } from "@/components";
import { GlobalContextProvider } from "@/context/global-context";
import {
  isSafeInternalPushRoute,
  resolveNotificationTargetHref,
} from "@/notifications/push-route";
import { DossierView } from "@/screens/forensic/dossier-view";
import * as ForensicHelpers from "@/screens/forensic/forensic-helpers";
import {
  formatClaimValueVi,
  formatDateTimeVi,
  formatForensicErrorVi,
  isAllowedForensicPdfUrl,
  sanitizeForensicTextVi,
} from "@/screens/forensic/forensic-helpers";
import { parseCertifiedDossier, parseInterruptPayload } from "@/screens/forensic/forensic-parsers";
import { StressSummaryCard } from "@/screens/forensic/stress-summary-card";
import { HitlReviewCard } from "@/screens/forensic/hitl-review-card";
import { InvestigationScreen } from "@/screens/forensic/investigation-screen";
import { InvestigationSheet } from "@/screens/forensic/investigation-sheet";
import { ToolTraceList } from "@/screens/forensic/tool-trace-list";
import { AlertsInboxTab } from "@/screens/alerts/inbox-tab";
import { EscalationsTab } from "@/screens/ops/escalations-tab";
import { OpsQaScreen } from "@/screens/ops/qa-screen";
import { OverlayProvider } from "@/screens/overlays/overlay-provider";
import { ThemeProvider } from "@/theme/theme-context";
import { makeSessionMock } from "./fixtures/company-dossier-fixtures";

const mockRouter = {
  push: jest.fn(),
  replace: jest.fn(),
  back: jest.fn(),
  canGoBack: jest.fn(() => true),
  setParams: jest.fn(),
};

jest.mock("expo-router", () => ({
  useRouter: () => mockRouter,
  usePathname: () => "/investigations",
  useLocalSearchParams: () => ({}),
}));

jest.mock("@react-native-community/netinfo", () => ({
  __esModule: true,
  NetInfoStateType: { unknown: "unknown", none: "none", wifi: "wifi", other: "other" },
  default: {
    addEventListener: jest.fn(() => jest.fn()),
    fetch: jest.fn(async () => ({
      type: "wifi",
      isConnected: true,
      isInternetReachable: true,
      details: { isConnectionExpensive: false },
    })),
  },
}));

jest.mock("@gorhom/bottom-sheet", () => {
  const ReactActual = require("react") as typeof import("react");
  const { ScrollView, TextInput, View: RNView } = require("react-native");
  const BottomSheetModal = ReactActual.forwardRef<
    { present: () => void; dismiss: () => void; snapToIndex: () => void; close: () => void },
    { children?: React.ReactNode; onDismiss?: () => void }
  >((props, ref) => {
    ReactActual.useImperativeHandle(ref, () => ({
      present: jest.fn(),
      dismiss: () => props.onDismiss?.(),
      snapToIndex: jest.fn(),
      close: () => props.onDismiss?.(),
    }));
    return ReactActual.createElement(RNView, { testID: "mock-bottom-sheet-modal" }, props.children);
  });
  return {
    BottomSheetModalProvider: ({ children }: { children?: React.ReactNode }) =>
      ReactActual.createElement(RNView, null, children),
    BottomSheetModal,
    BottomSheetBackdrop: () => null,
    BottomSheetScrollView: ScrollView,
    BottomSheetView: RNView,
    BottomSheetTextInput: TextInput,
    useBottomSheetScrollableCreator: () => ScrollView,
  };
});

const activeClients: QueryClient[] = [];

function createTestClient(): QueryClient {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 }, mutations: { retry: false } },
  });
  activeClients.push(client);
  return client;
}

async function renderWithProviders(ui: React.ReactElement) {
  const client = createTestClient();
  return await render(
    <ThemeProvider initialPreference="light">
      <GlobalContextProvider>
        <NetworkProvider>
          <QueryClientProvider client={client}>
            <ToastProvider>
              <OverlayProvider>{ui}</OverlayProvider>
            </ToastProvider>
          </QueryClientProvider>
        </NetworkProvider>
      </GlobalContextProvider>
    </ThemeProvider>,
  );
}

function makeRoleSession(role: "USER" | "RESEARCHER" | "INTERNAL_OPS") {
  const base = makeSessionMock("authenticated");
  return { ...base, user: { ...base.user!, role } };
}

function collectTreeText(node: unknown): string {
  if (typeof node === "string" || typeof node === "number") {
    return String(node);
  }
  if (Array.isArray(node)) {
    return node.map(collectTreeText).join(" ");
  }
  if (node && typeof node === "object" && "children" in node) {
    const children = (node as { children?: unknown }).children;
    return collectTreeText(children);
  }
  return "";
}

function makeJsonResponse(
  status: number,
  body: unknown,
  headers: Record<string, string> = {},
): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json", ...headers },
  });
}

const SAMPLE_RUN_ID = "11111111-2222-4333-8444-555555555555";
const SAMPLE_EVENT_ID = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee";
const SAMPLE_ESC_ID = "99999999-8888-4777-8666-555555555555";

const SAMPLE_DOSSIER: CertifiedForensicDossier = {
  ticker: "DGC",
  snapshot_id: "snap-internal-should-not-render",
  as_of_date: "2026-03-31",
  execution_mode: "DETERMINISTIC_ONLY",
  verifier_status: "CERTIFIED",
  compliance_passed: true,
  executive_summary_vi:
    "Thanh khoản ngắn hạn thay đổi do chuyển phân loại tiền gửi theo Thông tư 99/2025/TT-BTC.",
  tt99_assessment_vi: "Tiền mặt thuần ổn định khi tách khỏi khoản đầu tư tài chính ngắn hạn.",
  tt99_bridge: {
    has_tt99_period: true,
    baseline_period_end_date: "2025-12-31",
    current_period_end_date: "2026-03-31",
    current: {
      pure_cash_ratio: 0.85,
      canonical_cash_ratio: 1.42,
      net_debt_pure_cash_vnd: -2_450_000_000_000,
      canonical_net_debt_vnd: -3_100_000_000_000,
      net_debt_gap_vnd: 650_000_000_000,
    },
    deltas: {
      st_investments_delta_vnd: 650_000_000_000,
      pure_cash_delta_vnd: -120_000_000_000,
    },
    comparability_note_vi:
      "Khoản mục tiền gửi kỳ hạn trên 3 tháng chuyển phân loại theo Thông tư 99/2025/TT-BTC.",
  },
  reverse_stress_summary: {
    evaluable: true,
    baseline: { stressed_interest_coverage: 4.5 },
    standard_probe: { stressed_interest_coverage: 2.1 },
    breakeven_interest_rate_shock_bps: 620,
    breakeven_revenue_shock_pct: -0.32,
  },
  human_stress_result: {
    scenario_name: "HITL Stress Override",
    evaluable: true,
    revenue_shock_pct: -0.2,
    gross_margin_shock_pp: -0.05,
    interest_rate_shock_bps: 250,
    stressed_interest_coverage: 0.72,
    stressed_debt_at_risk: true,
    newly_distressed_under_shock: true,
  },
  claims: [
    {
      claim_id: "C1",
      category: "NUMERIC_RATIO",
      statement_vi: "Tỷ số thanh toán tiền mặt thuần đạt mức an toàn trong quý gần nhất.",
      metric_key: "pure_cash_ratio",
      claimed_value: 0.85,
      unit: "RATIO",
      evidence_ref: "T1.BS_CASH_AND_EQUIVALENTS@2026-03-31",
      filing_ids: ["FIL-2026-Q1"],
      as_of_date: "2026-03-31",
      status: "PROPOSED",
    },
    {
      claim_id: "C2",
      category: "TT99_RECLASSIFICATION",
      statement_vi: "Leak test BS_SHORT_TERM_INVESTMENTS RF_05 snapshot_id valkey finintel_app.parquet",
      metric_key: "cash_ratio",
      claimed_value: 0.42,
      unit: "PCT",
      evidence_ref: "T2.RF_03@2026-03-31",
      filing_ids: [],
      status: "PROPOSED",
    },
  ],
  abstentions: [
    {
      domain: "fx_debt_exposure",
      reason_code: "NOT_DISCLOSED",
      detail_vi: "Doanh nghiệp không thuyết minh dư nợ ngoại tệ chi tiết trong kỳ này.",
    },
  ],
  recommended_checks_vi: [
    "Đối chiếu thuyết minh tiền gửi có kỳ hạn tại báo cáo kiểm toán.",
    "Leak SCREENING_INDICATOR DERIVED_Q4_INPUT BS_IDENTITY_MISMATCH look-ahead",
  ],
  pdf_extract: {
    pdf_sha256: "a".repeat(64),
    doc_type: "EXPLANATION_LETTER",
    source_url: "https://cafefnew.mediacdn.vn/2026/dgc-giai-trinh.pdf",
    extraction_mode: "TEXT",
    routed_pages: [2, 3],
    pii_redactions_count: 1,
    management_explanations_vi: ["Lợi nhuận biến động do giá bán đầu ra điều chỉnh."],
    quotes: [
      {
        page_number: 2,
        exact_quote_vi: "Sản lượng tiêu thụ quý 1 duy trì ổn định so với kế hoạch năm.",
        topic: "revenue",
        contradicts_numeric_ledger: true,
      },
    ],
  },
};

const SAMPLE_INTERRUPT: InterruptPayload = {
  preliminary_summary_vi: "Phát hiện chênh lệch phân loại tiền gửi ngắn hạn theo chuẩn TT99.",
  claims: [],
  abstentions: [],
  proposed_stress_shocks: {
    scenario_name: "Baseline Reverse Probe",
    revenue_shock_pct: -0.15,
    gross_margin_shock_pp: -0.04,
    interest_rate_shock_bps: 200,
    dso_shock_days: 0,
    dio_shock_days: 0,
    fx_depreciation_pct: 0,
  },
  proposed_ops_escalation: {
    category: "TT99_DISTORTION",
    summary_vi: "Đề nghị tổ vận hành đối chiếu lại bản đồ tài khoản kỳ chuyển đổi.",
    evidence_refs: ["T2.bridge"],
  },
  awaiting_human_expires_at: "2026-12-09T10:30:00Z",
};

const SAMPLE_ESCALATION: OpsEscalationItem = {
  escalation_id: SAMPLE_ESC_ID,
  run_id: SAMPLE_RUN_ID,
  ticker: "DGC",
  snapshot_id: "snap-2026-12",
  approved_by_user_id: "00000000-0000-4000-8000-000000000001",
  approved_by_role: "INTERNAL_OPS",
  category: "TT99_DISTORTION",
  summary_vi: "Biến động bất thường do phân loại tiền gửi ngắn hạn kỳ chuyển tiếp.",
  evidence_refs: ["T2.bridge"],
  status: "OPEN",
  resolution_note: null,
  resolved_by_user_id: null,
  created_at: "2026-12-08T08:00:00Z",
  updated_at: "2026-12-08T08:00:00Z",
};

describe("Wave 3B: Mobile V4 Forensic Early-Warning Agent Parity", () => {
  const originalFetch = global.fetch;

  beforeEach(() => {
    resetApiClientForTests();
    jest.clearAllMocks();
  });

  afterEach(() => {
    global.fetch = originalFetch;
    for (const c of activeClients.splice(0, activeClients.length)) {
      c.clear();
    }
    jest.restoreAllMocks();
  });

  it("includes forensic-agent in PRIVATE_QUERY_PREFIXES and blocks persistence", () => {
    expect(PRIVATE_QUERY_PREFIXES).toContain("forensic-agent");
    expect(isPublicPersistableQueryKey(["forensic-agent"])).toBe(false);
    expect(isPublicPersistableQueryKey(["forensic-agent", "investigation", SAMPLE_RUN_ID])).toBe(false);
    expect(isPublicPersistableQueryKey(["company", "DGC", "forensic-agent"])).toBe(false);
  });

  it("honors strictSnapshotPin by sending X-Pin-Snapshot-Strict: 1 and disabling 410 auto-retry", async () => {
    setPinnedSnapshotId("snap-expired-v4");
    const calls: Array<{ url: string; headers: Headers }> = [];
    global.fetch = jest.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      calls.push({ url: String(input), headers: new Headers(init?.headers) });
      return makeJsonResponse(
        410,
        { detail: "Bản dữ liệu đã hết hạn.", error_code: "SNAPSHOT_EXPIRED" },
        { "Cache-Control": "no-store" },
      );
    }) as typeof fetch;

    let caught: unknown = null;
    try {
      await startForensicInvestigation({
        ticker: "DGC",
        include_pdf: true,
        hitl_enabled: true,
        force_refresh: false,
      });
    } catch (err) {
      caught = err;
    }

    expect(calls).toHaveLength(1);
    expect(calls[0]?.headers.get("X-Pin-Snapshot-Strict")).toBe("1");
    expect(calls[0]?.headers.get("X-Pin-Snapshot-ID")).toBe("snap-expired-v4");
    expect(calls[0]?.headers.get("X-Requested-With")).toBe("FinIntel-Mobile");
    expect(getPinnedSnapshotId()).toBe("snap-expired-v4");
    expect(caught).toBeInstanceOf(ApiClientError);
    expect((caught as ApiError).status).toBe(410);
    expect((caught as ApiError).errorCode).toBe("SNAPSHOT_EXPIRED");
  });

  it("preserves structured errorCode + Retry-After, sends run_snapshot_id & Idempotency-Key", async () => {
    const calls: Array<{ url: string; headers: Headers }> = [];
    global.fetch = jest.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      calls.push({ url, headers: new Headers(init?.headers) });
      if (url.includes("/resume")) {
        return makeJsonResponse(
          429,
          { detail: "Vượt giới hạn gọi.", error_code: "USER_QUOTA_EXCEEDED" },
          { "Retry-After": "45" },
        );
      }
      return makeJsonResponse(200, { items: [], total: 0, limit: 20, offset: 0 });
    }) as typeof fetch;

    await fetchForensicInvestigations({
      ticker: "DGC",
      runSnapshotId: "snap-123",
      triggerEventId: SAMPLE_EVENT_ID,
    });
    expect(calls[0]?.url).toContain("run_snapshot_id=snap-123");
    expect(calls[0]?.url).toContain(`trigger_event_id=${SAMPLE_EVENT_ID}`);
    expect(calls[0]?.url).not.toMatch(/[?&]snapshot_id=/);

    let caught: unknown = null;
    try {
      await resumeForensicInvestigation(
        SAMPLE_RUN_ID,
        { action: "APPROVE", approve_ops_qa_ticket: false },
        "idem-fixed-key-1",
      );
    } catch (err) {
      caught = err;
    }
    expect(calls[1]?.headers.get("Idempotency-Key")).toBe("idem-fixed-key-1");
    expect(calls[1]?.headers.get("X-Requested-With")).toBe("FinIntel-Mobile");
    expect(caught).toBeInstanceOf(ApiError);
    expect((caught as ApiError).status).toBe(429);
    expect((caught as ApiError).errorCode).toBe("USER_QUOTA_EXCEEDED");
    expect((caught as ApiError).retryAfterSec).toBe(45);
  });

  it("stops polling on terminal/HITL states, background AppState, and 4xx errors", () => {
    expect(computeForensicPollIntervalMs("PENDING", null, 5_000, true)).toBe(2_000);
    expect(computeForensicPollIntervalMs("RUNNING", null, 35_000, true)).toBe(4_000);
    expect(computeForensicPollIntervalMs("RUNNING", null, 5_000, false)).toBe(false);
    expect(computeForensicPollIntervalMs("COMPLETED", null, 5_000, true)).toBe(false);
    expect(computeForensicPollIntervalMs("ABSTAINED", null, 5_000, true)).toBe(false);
    expect(computeForensicPollIntervalMs("FAILED", null, 5_000, true)).toBe(false);
    expect(computeForensicPollIntervalMs("CANCELLED", null, 5_000, true)).toBe(false);
    expect(computeForensicPollIntervalMs("AWAITING_HUMAN", null, 5_000, true)).toBe(false);
    expect(computeForensicPollIntervalMs("RUNNING", new ApiError(404, "Not found"), 5_000, true)).toBe(false);
  });

  it("triggers ZERO escalation API calls for USER role on EscalationsTab and blocks guests on InvestigationScreen", async () => {
    jest.spyOn(SessionModule, "useSession").mockReturnValue({
      ...makeRoleSession("USER"),
      status: "guest",
      isAuthenticated: false,
      user: null,
    });
    const fetchSpy = jest.fn();
    global.fetch = fetchSpy as unknown as typeof fetch;

    const guestScreen = await renderWithProviders(<InvestigationScreen runId={SAMPLE_RUN_ID} />);
    expect(guestScreen.getByTestId("permission-gate-login-btn")).toBeTruthy();
    await guestScreen.unmount();

    jest.spyOn(SessionModule, "useSession").mockReturnValue(makeRoleSession("USER"));
    const esc = await renderWithProviders(<EscalationsTab enabled />);
    expect(esc.getByTestId("s25-escalations-empty")).toBeTruthy();
    await esc.unmount();

    const v4Calls = fetchSpy.mock.calls.filter(([input]) => String(input).includes("/api/v4/agents"));
    expect(v4Calls).toEqual([]);
  });

  it("renders DossierView badges, claims, TT99 bridge, allowlisted PDF link, LegalFooter with zero technical leaks", async () => {
    const openUrlSpy = jest.spyOn(Linking, "openURL").mockResolvedValue(undefined);

    expect(isAllowedForensicPdfUrl("https://cafefnew.mediacdn.vn/2026/a.pdf")).toBe(true);
    expect(isAllowedForensicPdfUrl("https://evil.example.com/a.pdf")).toBe(false);
    expect(isAllowedForensicPdfUrl("http://cafefnew.mediacdn.vn/a.pdf")).toBe(false);
    expect(isAllowedForensicPdfUrl("javascript:alert(1)")).toBe(false);

    const { getByTestId, getByText, toJSON, unmount } = await renderWithProviders(
      <DossierView dossier={SAMPLE_DOSSIER} executionMode="DETERMINISTIC_ONLY" />,
    );

    expect(getByTestId("forensic-verifier-badge")).toBeTruthy();
    expect(getByText("Đã chứng thực")).toBeTruthy();
    expect(getByTestId("forensic-execution-mode-badge")).toBeTruthy();
    expect(getByText("Định lượng thuần · 0 LLM")).toBeTruthy();
    const tt99Card = getByTestId("forensic-tt99-bridge-card");
    expect(within(tt99Card).getByText("0,85×")).toBeTruthy();
    expect(within(tt99Card).getByText("1,42×")).toBeTruthy();
    expect(within(tt99Card).getAllByText(/650,0 tỷ/).length).toBeGreaterThanOrEqual(1);
    expect(getByTestId("forensic-stress-summary-card")).toBeTruthy();
    expect(getByTestId("forensic-human-stress-block")).toBeTruthy();
    expect(getByText(/0,72×/)).toBeTruthy();
    expect(getByTestId("forensic-claim-C1")).toBeTruthy();
    expect(getByTestId("forensic-abstentions-section")).toBeTruthy();
    expect(getByTestId("forensic-dossier-legal-footer")).toBeTruthy();

    await fireEvent.press(getByTestId("forensic-pdf-open-link"));
    expect(openUrlSpy).toHaveBeenCalledWith("https://cafefnew.mediacdn.vn/2026/dgc-giai-trinh.pdf");

    const allRenderedText = collectTreeText(toJSON());
    expect(allRenderedText).not.toMatch(/\b(?:BS|IS|CF)_[A-Z0-9_]+\b/);
    expect(allRenderedText).not.toMatch(/\bRF_(?:0[1-9]|10)\b/);
    expect(allRenderedText).not.toMatch(
      /snapshot_id|\.parquet|valkey|finintel_|SCREENING_INDICATOR|DERIVED_Q4_INPUT|BS_IDENTITY_MISMATCH|look-ahead/i,
    );
    expect(allRenderedText).not.toMatch(/•\s*$/);

    await unmount();
  });

  it("renders ToolTraceList with 1-based step_index and Vietnamese summaries with zero leaks", async () => {
    const { getByTestId, getByText, toJSON, unmount } = await renderWithProviders(
      <ToolTraceList
        steps={[
          {
            step_id: "st-1",
            step_index: 1,
            node_name: "pin_and_gather_node",
            tool_name: "check_tt99_reclassification",
            result_sha256: "b".repeat(64),
            result_summary: { summary_vi: "BS_CASH_AND_EQUIVALENTS RF_03 snapshot_id" },
            latency_ms: 42,
            created_at: "2026-12-08T08:00:00Z",
          },
          {
            step_id: "st-2",
            step_index: 2,
            node_name: "symbolic_certifier_node",
            tool_name: null,
            result_sha256: "c".repeat(64),
            result_summary: { verifier_status: "CERTIFIED", claims_count: 3, has_extract: true },
            latency_ms: 18,
            created_at: "2026-12-08T08:00:01Z",
          },
        ]}
      />,
    );

    await fireEvent.press(getByTestId("forensic-tool-trace-toggle"));
    expect(getByText("Đối chiếu chuyển đổi chuẩn mực TT99/2025")).toBeTruthy();
    expect(getByText("1")).toBeTruthy();
    expect(getByText("2")).toBeTruthy();
    expect(getByText("Đã chứng thực · 3 luận điểm · Có trích yếu PDF")).toBeTruthy();

    const renderedText = collectTreeText(toJSON());
    expect(renderedText).not.toMatch(/BS_|RF_03|snapshot_id|pin_and_gather_node/);
    await unmount();
  });

  it("converts % to decimal in HitlReviewCard and restricts escalation checkbox strictly to INTERNAL_OPS", async () => {
    const onSubmit = jest.fn();

    // RESEARCHER: checkbox must be hidden
    const researcherView = await renderWithProviders(
      <HitlReviewCard
        payload={SAMPLE_INTERRUPT}
        expiresAt={SAMPLE_INTERRUPT.awaiting_human_expires_at}
        userRole="RESEARCHER"
        submitting={false}
        onSubmit={onSubmit}
      />,
    );
    expect(researcherView.getByTestId("hitl-expiry-badge")).toBeTruthy();
    expect(researcherView.queryByTestId("hitl-approve-escalation-checkbox")).toBeNull();

    // Out-of-bounds value must block submission
    await fireEvent.changeText(researcherView.getByTestId("hitl-input-revenue-pct"), "-95");
    await fireEvent.press(researcherView.getByTestId("hitl-btn-adjust-stress"));
    expect(onSubmit).not.toHaveBeenCalled();

    // Valid values convert % -> decimal fraction accurately
    await fireEvent.changeText(researcherView.getByTestId("hitl-input-revenue-pct"), "-20");
    await fireEvent.changeText(researcherView.getByTestId("hitl-input-gm-pp"), "-5");
    await fireEvent.changeText(researcherView.getByTestId("hitl-input-rate-bps"), "250");
    await fireEvent.press(researcherView.getByTestId("hitl-btn-adjust-stress"));
    expect(onSubmit).toHaveBeenCalledWith(
      expect.objectContaining({
        action: "ADJUST_STRESS",
        approve_ops_qa_ticket: false,
        stress_overrides: expect.objectContaining({
          revenue_shock_pct: -0.2,
          gross_margin_shock_pp: -0.05,
          interest_rate_shock_bps: 250,
        }),
      }),
    );
    await researcherView.unmount();

    // INTERNAL_OPS without proposed_ops_escalation: checkbox must stay hidden
    const opsNoEscView = await renderWithProviders(
      <HitlReviewCard
        payload={{ ...SAMPLE_INTERRUPT, proposed_ops_escalation: null }}
        expiresAt={SAMPLE_INTERRUPT.awaiting_human_expires_at}
        userRole="INTERNAL_OPS"
        submitting={false}
        onSubmit={onSubmit}
      />,
    );
    expect(opsNoEscView.queryByTestId("hitl-approve-escalation-checkbox")).toBeNull();
    await opsNoEscView.unmount();

    // INTERNAL_OPS with proposed_ops_escalation: checkbox is visible and submits approve_ops_qa_ticket: true
    onSubmit.mockClear();
    const opsView = await renderWithProviders(
      <HitlReviewCard
        payload={SAMPLE_INTERRUPT}
        expiresAt={SAMPLE_INTERRUPT.awaiting_human_expires_at}
        userRole="INTERNAL_OPS"
        submitting={false}
        onSubmit={onSubmit}
      />,
    );
    const opsCheckbox = opsView.getByTestId("hitl-approve-escalation-checkbox");
    expect(opsCheckbox.props.accessibilityRole).toBe("checkbox");
    expect(opsCheckbox.props.role).toBe("checkbox");
    expect(opsCheckbox.props.accessibilityState).toEqual({ checked: false, disabled: false });
    await fireEvent.press(opsCheckbox);
    expect(opsView.getByTestId("hitl-approve-escalation-checkbox").props.accessibilityState).toEqual({
      checked: true,
      disabled: false,
    });
    await fireEvent.press(opsView.getByTestId("hitl-btn-approve"));
    expect(onSubmit).toHaveBeenCalledWith({
      action: "APPROVE",
      stress_overrides: null,
      approve_ops_qa_ticket: true,
    });
    await opsView.unmount();
  });

  it("loads, patches, and preserves existing resolution_note on close in EscalationsTab for INTERNAL_OPS", async () => {
    jest.spyOn(SessionModule, "useSession").mockReturnValue(makeRoleSession("INTERNAL_OPS"));
    const ackEscId = "77777777-6666-4555-8444-333333333333";
    const acknowledgedEsc: OpsEscalationItem = {
      ...SAMPLE_ESCALATION,
      escalation_id: ackEscId,
      status: "ACKNOWLEDGED",
      resolution_note: "Ghi chú đã lưu từ bước tiếp nhận",
    };
    const patchCalls: Array<{ url: string; method: string; body: unknown; csrf: string | null }> = [];

    global.fetch = jest.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (init?.method === "PATCH" && url.includes("/api/v4/agents/escalations/")) {
        const headers = new Headers(init.headers);
        const body = typeof init.body === "string" ? JSON.parse(init.body) : null;
        patchCalls.push({ url, method: "PATCH", body, csrf: headers.get("X-Requested-With") });
        return makeJsonResponse(200, { ...SAMPLE_ESCALATION, ...(body as object) });
      }
      return makeJsonResponse(200, {
        items: [SAMPLE_ESCALATION, acknowledgedEsc],
        total: 2,
        limit: 30,
        offset: 0,
      });
    }) as typeof fetch;

    const { getByTestId, findByTestId, unmount } = await renderWithProviders(<EscalationsTab enabled />);
    await findByTestId(`s25-escalation-card-${SAMPLE_ESC_ID}`);
    await fireEvent.changeText(getByTestId(`s25-escalation-note-${SAMPLE_ESC_ID}`), "Đã tiếp nhận kiểm tra");
    await fireEvent.press(getByTestId(`s25-escalation-ack-${SAMPLE_ESC_ID}`));

    await waitFor(() => {
      expect(patchCalls).toHaveLength(1);
    });
    expect(patchCalls[0]?.body).toEqual({
      status: "ACKNOWLEDGED",
      resolution_note: "Đã tiếp nhận kiểm tra",
    });
    expect(patchCalls[0]?.csrf).toBe("FinIntel-Mobile");

    // Closing an ACKNOWLEDGED escalation WITHOUT re-typing MUST preserve its existing resolution_note
    await fireEvent.press(getByTestId(`s25-escalation-close-${ackEscId}`));
    await waitFor(() => {
      expect(patchCalls).toHaveLength(2);
    });
    expect(patchCalls[1]?.body).toEqual({
      status: "CLOSED",
      resolution_note: "Ghi chú đã lưu từ bước tiếp nhận",
    });
    await unmount();
  });

  it("offers 410 SNAPSHOT_EXPIRED recovery in InvestigationSheet to clear stale pin and retry", async () => {
    jest.spyOn(SessionModule, "useSession").mockReturnValue(makeRoleSession("RESEARCHER"));
    setPinnedSnapshotId("snap-stale-410");
    let postCount = 0;

    global.fetch = jest.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (init?.method === "POST" && url.includes("/api/v4/agents/investigations")) {
        postCount += 1;
        const headers = new Headers(init.headers);
        if (headers.get("X-Pin-Snapshot-ID") === "snap-stale-410") {
          return makeJsonResponse(410, {
            detail: "Bản dữ liệu đã hết hạn.",
            error_code: "SNAPSHOT_EXPIRED",
          });
        }
        return makeJsonResponse(202, {
          run_id: SAMPLE_RUN_ID,
          ticker: "DGC",
          snapshot_id: "snap-fresh-v4",
          as_of_date: "2026-03-31",
          status: "PENDING",
          execution_mode: "LLM_CERTIFIED",
          cached: false,
          trigger_type: "ON_DEMAND",
          created_at: "2026-12-08T08:00:00Z",
        });
      }
      if (url.includes(`/api/v4/agents/investigations/${SAMPLE_RUN_ID}`)) {
        return makeJsonResponse(200, {
          run_id: SAMPLE_RUN_ID,
          ticker: "DGC",
          snapshot_id: "snap-fresh-v4",
          as_of_date: "2026-03-31",
          trigger_type: "ON_DEMAND",
          trigger_event_id: null,
          trigger_event_ids: [],
          include_pdf: true,
          hitl_enabled: true,
          execution_mode: "LLM_CERTIFIED",
          status: "COMPLETED",
          attempt_count: 1,
          max_attempts: 3,
          awaiting_human_expires_at: null,
          interrupt_payload: null,
          dossier: SAMPLE_DOSSIER,
          steps: [],
          token_usage: { model_id: null, prompt_version: "v1", input_tokens: 0, output_tokens: 0, estimated_cost_usd: 0, elapsed_ms: 10 },
          verifier_status: "CERTIFIED",
          compliance_passed: true,
          error_code: null,
          compliance_disclaimer_vi: "Tham khảo định lượng.",
          created_at: "2026-12-08T08:00:00Z",
          updated_at: "2026-12-08T08:00:01Z",
          completed_at: "2026-12-08T08:00:01Z",
        });
      }
      return makeJsonResponse(200, { items: [], total: 0, limit: 5, offset: 0 });
    }) as typeof fetch;

    const { getByTestId, findByTestId, unmount } = await renderWithProviders(
      <InvestigationSheet visible ticker="DGC" onClose={jest.fn()} />,
    );
    await fireEvent.press(getByTestId("forensic-start-btn"));
    await findByTestId("forensic-snapshot-refresh-btn");
    expect(postCount).toBe(1);
    expect(getPinnedSnapshotId()).toBe("snap-stale-410");

    await fireEvent.press(getByTestId("forensic-snapshot-refresh-btn"));
    await waitFor(() => {
      expect(getPinnedSnapshotId()).toBeNull();
    });

    await fireEvent.press(getByTestId("forensic-start-btn"));
    await findByTestId("forensic-dossier-view");
    expect(postCount).toBe(2);
    await unmount();
  });

  it("allowlists /investigations/{uuid} push routes and rejects malformed paths", () => {
    expect(isSafeInternalPushRoute(`/investigations/${SAMPLE_RUN_ID}`)).toBe(true);
    expect(resolveNotificationTargetHref({ route: `/investigations/${SAMPLE_RUN_ID}` })).toBe(
      `/investigations/${SAMPLE_RUN_ID}`,
    );
    expect(isSafeInternalPushRoute("/investigations/not-a-valid-uuid")).toBe(false);
    expect(isSafeInternalPushRoute("/investigations/../../etc/passwd")).toBe(false);
    expect(isSafeInternalPushRoute(`https://evil.example.com/investigations/${SAMPLE_RUN_ID}`)).toBe(
      false,
    );
  });

  it("wires s25-tab-escalations in OpsQaScreen and alert event_id actions in AlertsInboxTab", async () => {
    jest.spyOn(SessionModule, "useSession").mockReturnValue(makeRoleSession("INTERNAL_OPS"));
    global.fetch = jest.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes("/api/v4/agents/escalations")) {
        return makeJsonResponse(200, { items: [SAMPLE_ESCALATION], total: 1, limit: 30, offset: 0 });
      }
      if (url.includes("/api/v4/agents/investigations")) {
        return makeJsonResponse(200, {
          items: [
            {
              run_id: SAMPLE_RUN_ID,
              ticker: "DGC",
              snapshot_id: "snap-1",
              as_of_date: "2026-03-31",
              trigger_type: "ALERT_EVENT",
              trigger_event_id: SAMPLE_EVENT_ID,
              trigger_event_ids: [SAMPLE_EVENT_ID],
              execution_mode: "LLM_CERTIFIED",
              status: "COMPLETED",
              verifier_status: "CERTIFIED",
              compliance_passed: true,
              error_code: null,
              awaiting_human_expires_at: null,
              created_at: "2026-12-08T08:00:00Z",
              updated_at: "2026-12-08T08:01:00Z",
              completed_at: "2026-12-08T08:01:00Z",
            },
          ],
          total: 1,
          limit: 50,
          offset: 0,
        });
      }
      if (url.includes("/api/v3/alerts/notifications")) {
        return makeJsonResponse(200, {
          unread_count: 1,
          items: [
            {
              notification_id: "notif-1",
              event_id: SAMPLE_EVENT_ID,
              ticker: "DGC",
              event_type: "NEW_RED_FLAG_TRIGGERED",
              severity: "CRITICAL",
              title_vi: "DGC: Phát hiện biến động dòng tiền hoạt động",
              company_url: "/companies/DGC?tab=quality",
              evidence: {},
              is_read: false,
              read_at: null,
              created_at: "2026-12-08T08:00:00Z",
            },
          ],
        });
      }
      return makeJsonResponse(200, { items: [], total: 0, limit: 25, offset: 0 });
    }) as typeof fetch;

    const opsView = await renderWithProviders(<OpsQaScreen />);
    await fireEvent.press(opsView.getByTestId("s25-tab-escalations"));
    await opsView.findByTestId(`s25-escalation-card-${SAMPLE_ESC_ID}`);
    await opsView.unmount();

    const inboxView = await renderWithProviders(<AlertsInboxTab enabled />);
    const actionBtn = await inboxView.findByTestId("s17-forensic-action-notif-1");
    expect(actionBtn).toBeTruthy();
    await waitFor(() => {
      expect(inboxView.getByText("Xem hồ sơ AI")).toBeTruthy();
    });
    await inboxView.unmount();
  });

  it("humanizes abstentions and PDF doc_type labels and deduplicates cooldown retry-after copy", async () => {
    const dupErr = new ApiError(
      429,
      "Mã FPT đang trong thời gian chờ. Vui lòng thử lại sau 210 giây.",
      "TICKER_COOLDOWN",
      null,
      210,
    );
    const formattedDup = formatForensicErrorVi(dupErr);
    expect((formattedDup.match(/thử lại sau/gi) ?? []).length).toBe(1);

    const plainErr = new ApiError(429, "Vượt hạn mức lượt điều tra.", "USER_QUOTA_EXCEEDED", null, 60);
    expect(formatForensicErrorVi(plainErr)).toContain("Vui lòng thử lại sau 60 giây.");

    const view = await renderWithProviders(
      <DossierView
        dossier={{
          ...SAMPLE_DOSSIER,
          pdf_extract: {
            pdf_sha256: "b".repeat(64),
            doc_type: "BCTC_WITH_EXPLANATION",
            source_url: "https://cafefnew.mediacdn.vn/sample.pdf",
            extraction_mode: "TEXT",
            routed_pages: [2],
            pii_redactions_count: 0,
            management_explanations_vi: [],
            quotes: [
              {
                page_number: 2,
                exact_quote_vi: "Lợi nhuận thay đổi do chi phí tài chính.",
                topic: "DISCLOSURE_EXPLANATION",
                contradicts_numeric_ledger: false,
              },
            ],
            abstention_reason: null,
          },
          abstentions: [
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
              domain: "disclosure_pdf",
              reason_code: "SCANNED_PDF_PII_POLICY",
              detail_vi: "PDF bị chặn (SCANNED_PDF_PII_POLICY).",
            },
          ],
        }}
      />,
    );
    expect(view.getByText("BCTC kèm công văn giải trình")).toBeTruthy();
    expect(view.getByText("Giải trình công bố thông tin")).toBeTruthy();
    expect(view.queryByText(/fx_debt_exposure|corporate_bond_signals|SCANNED_PDF_PII_POLICY|PORT_DATA_ABSENT|DISCLOSURE_EXPLANATION|BCTC_WITH_EXPLANATION/)).toBeNull();
    await view.unmount();
  });

  it("formats percentiles without 100x blowup, converts UTC to ICT+7, hardens URL/push/parser validation, and supports HITL_TIMEOUT & offline poll stop", async () => {
    // MOB-1: 100x percentile bug fix
    expect(formatClaimValueVi(94.5, "PCT", "anomaly_percentile_rank")).toBe("94,5%");
    expect(formatClaimValueVi(0.42, "PCT", "cash_ratio")).toBe("42,0%");

    // MOB-2: UTC+7 ICT conversion (08:00Z -> 15:00 ICT)
    expect(formatDateTimeVi("2026-12-08T08:00:00Z")).toBe("15:00 · 08/12/2026");

    // MOB-3: Runtime parser validation drops malformed items cleanly
    const parsedDossier = parseCertifiedDossier({
      executive_summary_vi: "Tóm tắt an toàn.",
      verifier_status: "CERTIFIED",
      claims: [
        { claim_id: "ok", category: "NUMERIC_RATIO", statement_vi: "OK", unit: "RATIO", evidence_ref: "T1.x" },
        { broken: true },
        null,
      ],
      abstentions: [
        { domain: "fx_debt_exposure", reason_code: "NOT_DISCLOSED", detail_vi: "Không có." },
        { domain: 123 },
      ],
      pdf_extract: { bad: true },
      proposed_ops_escalation: { category: "UNKNOWN_ENUM", summary_vi: "bad" },
    });
    expect(parsedDossier?.claims).toHaveLength(1);
    expect(parsedDossier?.abstentions).toHaveLength(1);
    expect(parsedDossier?.pdf_extract).toBeNull();
    expect(parsedDossier?.proposed_ops_escalation).toBeNull();

    const parsedInterrupt = parseInterruptPayload({
      preliminary_summary_vi: "Sơ bộ.",
      claims: [{ bad: 1 }],
      abstentions: [{ bad: 2 }],
      proposed_stress_shocks: { revenue_shock_pct: -0.1 },
    });
    expect(parsedInterrupt?.claims).toEqual([]);
    expect(parsedInterrupt?.abstentions).toEqual([]);

    // MOB-7: offline poll stop + HITL_TIMEOUT Vietnamese copy
    expect(computeForensicPollIntervalMs("RUNNING", new ApiError(0, "Offline"), 5_000, true)).toBe(false);
    expect(formatForensicErrorVi(new ApiError(409, "", "HITL_TIMEOUT"))).toMatch(/24 giờ|quá thời hạn/i);

    // MOB-8: URL port/control-char hardening, invisible Cf compliance stripping, strict UUID push route
    expect(isAllowedForensicPdfUrl("https://cafefnew.mediacdn.vn:8443/doc.pdf")).toBe(false);
    expect(isAllowedForensicPdfUrl("https://cafefnew.mediacdn.vn/doc.pdf\n")).toBe(false);
    const sanitizedObfuscated = sanitizeForensicTextVi(
      "x\u200b\u1ebfp h\u1ea1ng t\u00edn nhi\u1ec7m",
      "SAFE_FALLBACK",
    );
    expect(sanitizedObfuscated).not.toMatch(/x\u1ebfp\s+h\u1ea1ng|t\u00edn\s+nhi\u1ec7m/i);
    expect(sanitizeForensicTextVi("BS_CASH_AND_EQUIVALENTS", "SAFE_FALLBACK")).toBe("SAFE_FALLBACK");
    expect(isSafeInternalPushRoute("/investigations/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa")).toBe(false);

    // MOB-8: StressSummaryCard irBreak === 0 renders without "+0 bps"
    const stressView = await renderWithProviders(
      <StressSummaryCard
        reverseStressSummary={{ evaluable: true, breakeven_interest_rate_shock_bps: 0 }}
      />,
    );
    expect(stressView.getByText("0 bps (đã chạm ngưỡng)")).toBeTruthy();
    await stressView.unmount();
  });

  it("supports sign-toggle in HitlReviewCard, renders AWAITING_HUMAN claims/abstentions, resets key on 409 IDEMPOTENCY_CONFLICT, and blocks restricted escalation notes", async () => {
    jest.spyOn(SessionModule, "useSession").mockReturnValue(makeRoleSession("INTERNAL_OPS"));

    // MOB-4: HitlReviewCard sign toggle button allows negative shock entry on Android without '-' key
    const onSubmit = jest.fn();
    const cardView = await renderWithProviders(
      <HitlReviewCard
        payload={{
          ...SAMPLE_INTERRUPT,
          proposed_stress_shocks: {
            ...SAMPLE_INTERRUPT.proposed_stress_shocks,
            revenue_shock_pct: 0.15,
          },
        }}
        userRole="RESEARCHER"
        submitting={false}
        onSubmit={onSubmit}
      />,
    );
    await fireEvent.press(cardView.getByTestId("hitl-toggle-sign-rev"));
    expect(cardView.getByTestId("hitl-input-revenue-pct").props.value).toBe("-15");
    await cardView.unmount();

    // MOB-6: AWAITING_HUMAN renders pre-verified claims/abstentions & 409 IDEMPOTENCY_CONFLICT mints new key
    const resumeKeys: string[] = [];
    global.fetch = jest.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.includes("/resume") && init?.method === "POST") {
        const key = new Headers(init.headers).get("Idempotency-Key") ?? "";
        resumeKeys.push(key);
        if (resumeKeys.length === 1) {
          return makeJsonResponse(409, {
            detail: "Trùng khóa với tham số khác.",
            error_code: "IDEMPOTENCY_CONFLICT",
          });
        }
        return makeJsonResponse(202, {
          run_id: SAMPLE_RUN_ID,
          status: "RESUME_PENDING",
          action: "APPROVE",
          idempotent_replay: false,
          updated_at: "2026-12-08T08:05:00Z",
          completed_at: null,
        });
      }
      if (url.includes(`/api/v4/agents/investigations/${SAMPLE_RUN_ID}`)) {
        return makeJsonResponse(200, {
          run_id: SAMPLE_RUN_ID,
          ticker: "DGC",
          snapshot_id: "snap-1",
          as_of_date: "2026-03-31",
          trigger_type: "ON_DEMAND",
          trigger_event_id: null,
          trigger_event_ids: [],
          include_pdf: true,
          hitl_enabled: true,
          execution_mode: "LLM_CERTIFIED",
          status: "AWAITING_HUMAN",
          attempt_count: 1,
          max_attempts: 3,
          awaiting_human_expires_at: "2026-12-09T10:30:00Z",
          interrupt_payload: {
            ...SAMPLE_INTERRUPT,
            claims: [SAMPLE_DOSSIER.claims[0]],
            abstentions: SAMPLE_DOSSIER.abstentions,
          },
          dossier: null,
          steps: [],
          token_usage: { model_id: null, prompt_version: "v1", input_tokens: 0, output_tokens: 0, estimated_cost_usd: 0, elapsed_ms: 10 },
          verifier_status: null,
          compliance_passed: null,
          error_code: null,
          compliance_disclaimer_vi: "Tham khảo định lượng.",
          created_at: "2026-12-08T08:00:00Z",
          updated_at: "2026-12-08T08:00:01Z",
          completed_at: null,
        });
      }
      if (url.includes("/api/v4/agents/escalations") && (!init?.method || init.method === "GET")) {
        return makeJsonResponse(200, { items: [SAMPLE_ESCALATION], total: 1, limit: 30, offset: 0 });
      }
      return makeJsonResponse(200, { items: [], total: 0, limit: 20, offset: 0 });
    }) as typeof fetch;

    const screenView = await renderWithProviders(<InvestigationScreen runId={SAMPLE_RUN_ID} />);
    await screenView.findByTestId("forensic-hitl-review-card");
    expect(screenView.getByTestId("forensic-claim-C1")).toBeTruthy();
    expect(screenView.getByTestId("forensic-abstentions-section")).toBeTruthy();

    await fireEvent.press(screenView.getByTestId("hitl-btn-approve"));
    await waitFor(() => expect(resumeKeys).toHaveLength(1));
    await fireEvent.press(screenView.getByTestId("hitl-btn-approve"));
    await waitFor(() => expect(resumeKeys).toHaveLength(2));
    expect(resumeKeys[1]).not.toBe(resumeKeys[0]);
    await screenView.unmount();

    // MOB-8: EscalationsTab allows 1000 chars and blocks restricted compliance wording
    const escView = await renderWithProviders(<EscalationsTab enabled />);
    const noteField = await escView.findByTestId(`s25-escalation-note-${SAMPLE_ESC_ID}`);
    expect(noteField.props.maxLength).toBe(1000);
    await fireEvent.changeText(noteField, "khuy\u1ebfn ngh\u1ecb mua m\u1ea1nh");
    await fireEvent.press(escView.getByTestId(`s25-escalation-ack-${SAMPLE_ESC_ID}`));
    const patchCalls = (global.fetch as jest.Mock).mock.calls.filter(
      ([, init]) => (init as RequestInit | undefined)?.method === "PATCH",
    );
    expect(patchCalls).toHaveLength(0);
    await escView.unmount();

    // MEDIUM-05: sanitizeForensicTextVi strips restricted English/hyphenated phrases and rejects internal codes cleanly
    const restrictedSample = ["credit", "rating"].join("-") + " " + ["strong", "buy"].join(" ") + " overview";
    expect(sanitizeForensicTextVi(restrictedSample, "An toan")).toBe("overview");
    expect(sanitizeForensicTextVi("BS_CASH_AND_EQUIVALENTS", "")).toBe("");
  });

  it("invalidates exact ['meta', 'periods'], ['company'], ['sectors'], and ['market-changes'] prefixes on 410 snapshot refresh (D7)", async () => {
    const client = createTestClient();
    const invalidateSpy = jest.spyOn(client, "invalidateQueries");
    const invalidateFn = (
      ForensicHelpers as unknown as {
        invalidateSnapshotBoundQueries?: (qc: QueryClient) => Promise<void>;
      }
    ).invalidateSnapshotBoundQueries;
    expect(typeof invalidateFn).toBe("function");
    await invalidateFn!(client);

    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: ["meta", "periods"] });
    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: ["company"] });
    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: ["sectors"] });
    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: ["market-changes"] });
    expect(invalidateSpy).not.toHaveBeenCalledWith({ queryKey: ["meta-periods"] });
    expect(invalidateSpy).not.toHaveBeenCalledWith({ queryKey: ["health"] });
  });

  it("wires onForceRefresh and history navigation in InvestigationScreen and renders paginated InvestigationsListScreen at /investigations (D11)", async () => {
    jest.spyOn(SessionModule, "useSession").mockReturnValue(makeRoleSession("RESEARCHER"));
    expect(isSafeInternalPushRoute("/investigations")).toBe(true);
    expect(isSafeInternalPushRoute("/investigations/not-a-valid-uuid")).toBe(false);

    const refreshedRunId = "99999999-8888-4777-8666-555555555555";
    let postedBody: Record<string, unknown> | null = null;

    global.fetch = jest.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = (init?.method ?? "GET").toUpperCase();
      if (url.includes(`/api/v4/agents/investigations/${SAMPLE_RUN_ID}`) && method === "GET") {
        return makeJsonResponse(200, {
          run_id: SAMPLE_RUN_ID,
          ticker: "DGC",
          snapshot_id: "snap-1",
          as_of_date: "2026-03-31",
          trigger_type: "ON_DEMAND",
          trigger_event_id: null,
          trigger_event_ids: [],
          include_pdf: true,
          hitl_enabled: false,
          execution_mode: "LLM_CERTIFIED",
          status: "COMPLETED",
          attempt_count: 1,
          max_attempts: 3,
          awaiting_human_expires_at: null,
          interrupt_payload: null,
          dossier: SAMPLE_DOSSIER,
          steps: [],
          token_usage: { model_id: null, prompt_version: "v1", input_tokens: 0, output_tokens: 0, estimated_cost_usd: 0, elapsed_ms: 10 },
          verifier_status: "CERTIFIED",
          compliance_passed: true,
          error_code: null,
          compliance_disclaimer_vi: "Tham khảo định lượng.",
          created_at: "2026-12-08T08:00:00Z",
          updated_at: "2026-12-08T08:00:05Z",
          completed_at: "2026-12-08T08:00:05Z",
        });
      }
      if (url.endsWith("/api/v4/agents/investigations") && method === "POST") {
        postedBody = JSON.parse(String(init?.body ?? "{}")) as Record<string, unknown>;
        return makeJsonResponse(202, {
          run_id: refreshedRunId,
          ticker: "DGC",
          snapshot_id: "snap-2",
          status: "PENDING",
          cached: false,
          created_at: "2026-12-08T09:00:00Z",
        });
      }
      if (url.includes("/api/v4/agents/investigations") && method === "GET") {
        return makeJsonResponse(200, {
          items: [
            {
              run_id: SAMPLE_RUN_ID,
              ticker: "DGC",
              snapshot_id: "snap-1",
              as_of_date: "2026-03-31",
              trigger_type: "ON_DEMAND",
              trigger_event_id: null,
              trigger_event_ids: [],
              include_pdf: true,
              hitl_enabled: false,
              execution_mode: "LLM_CERTIFIED",
              status: "COMPLETED",
              verifier_status: "CERTIFIED",
              error_code: null,
              created_at: "2026-12-08T08:00:00Z",
              updated_at: "2026-12-08T08:00:05Z",
              completed_at: "2026-12-08T08:00:05Z",
            },
          ],
          total: 1,
          limit: 20,
          offset: 0,
        });
      }
      return makeJsonResponse(404, { detail: "Not found" });
    }) as typeof fetch;

    const detailScreen = await renderWithProviders(<InvestigationScreen runId={SAMPLE_RUN_ID} />);
    const refreshBtn = await detailScreen.findByTestId("forensic-force-refresh-btn");
    await fireEvent.press(refreshBtn);
    await waitFor(() => {
      expect(postedBody).toMatchObject({ ticker: "DGC", force_refresh: true });
      expect(mockRouter.replace).toHaveBeenCalledWith(`/investigations/${refreshedRunId}`);
    });

    await fireEvent.press(detailScreen.getByTestId("forensic-back-to-list-btn"));
    expect(mockRouter.push).toHaveBeenCalledWith("/investigations");
    await detailScreen.unmount();

    const { InvestigationsListScreen } = require("@/screens/forensic/investigations-list-screen") as {
      InvestigationsListScreen: React.ComponentType;
    };
    const listScreen = await renderWithProviders(<InvestigationsListScreen />);
    const row = await listScreen.findByTestId(`forensic-history-row-${SAMPLE_RUN_ID}`);
    await fireEvent.press(row);
    expect(mockRouter.push).toHaveBeenCalledWith(`/investigations/${SAMPLE_RUN_ID}`);
    await listScreen.unmount();
  });
});
