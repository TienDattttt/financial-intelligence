// @vitest-environment jsdom
import * as React from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import ComparePage from "@/app/compare/page";
import InvestigationDetailPage from "@/app/investigations/[runId]/page";
import StressTestPage from "@/app/stress-test/page";
import { HitlReviewCard } from "@/components/forensic/HitlReviewCard";
import { InvestigationDrawer } from "@/components/forensic/InvestigationDrawer";
import { MethodologyQualityTab } from "@/components/methodology/MethodologyQualityTab";
import {
  OverlayStateProvider,
  useForensicDrawerActions,
} from "@/components/providers/overlay-context";
import { apiClient } from "@/lib/api-client";
import type { InterruptPayload } from "@/lib/agents-api";

const mockPush = vi.fn();
const mockReplace = vi.fn();
let mockRunIdParam = "11111111-1111-1111-1111-111111111111";
let mockSearchParams = new URLSearchParams("");

vi.mock("next/navigation", () => ({
  useRouter: () => ({
    push: mockPush,
    replace: mockReplace,
  }),
  useParams: () => ({
    runId: mockRunIdParam,
  }),
  usePathname: () => `/investigations/${mockRunIdParam}`,
  useSearchParams: () => mockSearchParams,
}));

vi.mock("@/components/providers/app-providers", () => ({
  useAppState: () => ({
    statementScope: "CONSOLIDATED",
    setStatementScope: vi.fn(),
    periodType: "QUARTER",
    setPeriodType: vi.fn(),
    periodEndDate: "2026-03-31",
    queryPeriodEndDate: "2026-03-31",
    setPeriodEndDate: vi.fn(),
    periodView: "TTM",
    snapshotId: "snap-c9",
    cacheSnapshotKey: "snap-c9",
    availableDates: ["2026-03-31"],
    sectorsLevel2: [],
    openSourceDrawer: vi.fn(),
    closeSourceDrawer: vi.fn(),
    setCommandOpen: vi.fn(),
  }),
}));

vi.mock("@/components/charts/EChartBox", () => ({
  EChartBox: ({ title }: { title: string }) => <div data-testid="echart-stub">{title}</div>,
  buildSafeExportFilename: (t: string) => t,
}));

const mockProfileRefetch = vi.fn();
const mockSummaryRefetch = vi.fn();
let mockCompareAllFailed = false;

vi.mock("@/hooks/use-finintel-queries", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/hooks/use-finintel-queries")>();
  return {
    ...actual,
    useAllIssuers: () => ({
      data: [
        {
          issuer_id: "iss-hpg",
          ticker: "HPG",
          exchange: "HOSE",
          company_name_vn: "Tập đoàn Hòa Phát",
          accounting_regime: "CORPORATE",
          icb_code_level2: "1700",
          icb_name_level2: "Tài nguyên Cơ bản",
          icb_code_level3: "1750",
          icb_name_level3: "Kim loại",
          industry_snapshot_date: "2026-12-01",
          delisted_date: null,
        },
        {
          issuer_id: "iss-fpt",
          ticker: "FPT",
          exchange: "HOSE",
          company_name_vn: "Công ty Cổ phần FPT",
          accounting_regime: "CORPORATE",
          icb_code_level2: "9500",
          icb_name_level2: "Công nghệ",
          icb_code_level3: "9530",
          icb_name_level3: "Phần mềm",
          industry_snapshot_date: "2026-12-01",
          delisted_date: null,
        },
      ],
      isLoading: false,
    }),
    useMetaDictionary: () => ({ data: { ratios: [], red_flags: [] }, isLoading: false }),
    useCompareCompanies: (tickers: string[]) => ({
      profiles: tickers.map(() =>
        mockCompareAllFailed
          ? {
              data: undefined,
              isLoading: false,
              isError: true,
              error: new Error("Mất kết nối máy chủ so sánh."),
              refetch: mockProfileRefetch,
            }
          : {
              data: undefined,
              isLoading: true,
              isError: false,
              error: null,
              refetch: mockProfileRefetch,
            },
      ),
      summaries: tickers.map(() => ({
        data: undefined,
        isLoading: false,
        isError: mockCompareAllFailed,
        error: mockCompareAllFailed ? new Error("Mất kết nối ngành.") : null,
        refetch: mockSummaryRefetch,
      })),
    }),
  };
});

const RUN_1 = "11111111-1111-1111-1111-111111111111";
const RUN_2 = "22222222-2222-2222-2222-222222222222";
const RUN_NEW = "33333333-3333-3333-3333-333333333333";

function makeCompletedRun(runId: string, summaryVi: string) {
  return {
    run_id: runId,
    ticker: "FPT",
    snapshot_id: "snap_2026_q1",
    as_of_date: "2026-03-31",
    trigger_type: "ON_DEMAND",
    trigger_event_id: null,
    trigger_event_ids: [],
    include_pdf: true,
    hitl_enabled: true,
    execution_mode: "DETERMINISTIC_ONLY",
    verifier_status: "CERTIFIED",
    compliance_passed: true,
    error_code: null,
    status: "COMPLETED",
    attempt_count: 1,
    max_attempts: 3,
    awaiting_human_expires_at: null,
    interrupt_payload: null,
    compliance_disclaimer_vi:
      "Thông tin chỉ mang tính tham khảo phân tích định lượng từ dữ liệu lịch sử.",
    dossier: {
      ticker: "FPT",
      snapshot_id: "snap_2026_q1",
      as_of_date: "2026-03-31",
      execution_mode: "DETERMINISTIC_ONLY",
      verifier_status: "CERTIFIED",
      compliance_passed: true,
      executive_summary_vi: summaryVi,
      tt99_assessment_vi: "Không phát hiện sai lệch phân loại tiền mặt TT99.",
      claims: [],
      abstentions: [],
      recommended_checks_vi: [],
      tt99_bridge: null,
      reverse_stress_summary: null,
      human_stress_result: null,
      pdf_extract: null,
      proposed_ops_escalation: null,
      compliance_disclaimer_vi:
        "Thông tin chỉ mang tính tham khảo phân tích định lượng từ dữ liệu lịch sử.",
    },
    steps: [],
    token_usage: {
      model_id: null,
      prompt_version: "v4.1",
      input_tokens: 0,
      output_tokens: 0,
      estimated_cost_usd: 0,
      elapsed_ms: 45,
    },
    created_at: "2026-12-09T10:00:00Z",
    updated_at: "2026-12-09T10:01:00Z",
    completed_at: "2026-12-09T10:01:00Z",
  };
}

function renderWithQuery(ui: React.ReactElement) {
  const client = new QueryClient({
    defaultOptions: {
      queries: { retry: false },
      mutations: { retry: false },
    },
  });
  return render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
}

describe("Task 9: /investigations/[runId] Web Route, 6-Shock HITL & Run History, and Error Recovery (C9, C19, C21)", () => {
  beforeEach(() => {
    mockPush.mockReset();
    mockReplace.mockReset();
    mockProfileRefetch.mockReset();
    mockSummaryRefetch.mockReset();
    mockCompareAllFailed = false;
    mockRunIdParam = RUN_1;
    mockSearchParams = new URLSearchParams("");
  });

  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("renders /investigations/[runId] with UUID guard, auth/RBAC gate, dossier view, force-refresh, HITL resume, 410 recovery, and zero forbidden leaks (C9)", async () => {
    const fetchCalls: string[] = [];
    let authState: "guest" | "user" | "researcher" = "researcher";
    let runMode: "completed" | "awaiting_human" | "expired_410" = "completed";
    let resumeCalled = false;

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input.toString();
      const method = (init?.method ?? "GET").toUpperCase();
      fetchCalls.push(`${method} ${url}`);

      if (url.startsWith("/api/v3/auth/session")) {
        return new Response(
          JSON.stringify({
            authenticated: authState !== "guest",
            auth_configured: true,
            user:
              authState === "guest"
                ? null
                : {
                    user_id: "00000000-0000-0000-0000-000000000042",
                    email: "analyst@finintel.vn",
                    display_name: "Analyst",
                    role: authState === "user" ? "USER" : "RESEARCHER",
                    consents: [],
                    active_sessions_count: 1,
                    created_at: "2026-01-01T00:00:00Z",
                  },
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }

      if (url === `/api/v4/agents/investigations/${RUN_1}` && method === "GET") {
        if (runMode === "expired_410") {
          return new Response(
            JSON.stringify({
              error_code: "SNAPSHOT_EXPIRED",
              detail: "Snapshot đã hết hạn.",
            }),
            { status: 410, headers: { "Content-Type": "application/json" } },
          );
        }
        if (runMode === "awaiting_human") {
          return new Response(
            JSON.stringify({
              ...makeCompletedRun(RUN_1, "Bản tóm tắt chờ phê duyệt."),
              status: "AWAITING_HUMAN",
              dossier: null,
              awaiting_human_expires_at: "2026-12-10T10:00:00Z",
              interrupt_payload: {
                preliminary_summary_vi: "Hồ sơ FPT đang chờ chuyên viên phê duyệt HITL.",
                proposed_stress_shocks: {
                  scenario_name: "HITL Default",
                  revenue_shock_pct: -0.1,
                  gross_margin_shock_pp: -0.02,
                  interest_rate_shock_bps: 200,
                  dso_shock_days: 0,
                  dio_shock_days: 0,
                  fx_depreciation_pct: 0,
                },
                claims: [],
                abstentions: [],
                proposed_ops_escalation: null,
                awaiting_human_expires_at: "2026-12-10T10:00:00Z",
              },
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          );
        }
        return new Response(
          JSON.stringify(
            makeCompletedRun(
              RUN_1,
              "Tổng hợp định lượng FPT kỳ Q1/2026 đã vượt qua kiểm chứng toán học.",
            ),
          ),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }

      if (url === `/api/v4/agents/investigations/${RUN_1}/resume` && method === "POST") {
        resumeCalled = true;
        return new Response(
          JSON.stringify({
            run_id: RUN_1,
            status: "RESUME_PENDING",
            action: "APPROVE",
            idempotent_replay: false,
            updated_at: "2026-12-09T10:06:00Z",
            completed_at: null,
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }

      if (url === "/api/v4/agents/investigations" && method === "POST") {
        return new Response(
          JSON.stringify({
            run_id: RUN_NEW,
            ticker: "FPT",
            snapshot_id: "snap_2026_q1",
            as_of_date: "2026-03-31",
            status: "PENDING",
            execution_mode: "DETERMINISTIC_ONLY",
            cached: false,
            created_at: "2026-12-09T10:05:00Z",
          }),
          { status: 202, headers: { "Content-Type": "application/json" } },
        );
      }

      return new Response("{}", { status: 200, headers: { "Content-Type": "application/json" } });
    });
    vi.stubGlobal("fetch", fetchMock);

    // 1. Invalid UUID -> guard error without calling /api/v3/agents/investigations
    mockRunIdParam = "not-a-uuid";
    renderWithQuery(<InvestigationDetailPage />);
    expect(screen.getByText(/Mã phiên điều tra không hợp lệ/i)).toBeTruthy();
    expect(fetchCalls.some((c) => c.includes("/api/v4/agents/investigations"))).toBe(false);
    cleanup();

    // 2. Guest -> login prompt with ?next=/investigations/<runId>
    mockRunIdParam = RUN_1;
    authState = "guest";
    const guestView = renderWithQuery(<InvestigationDetailPage />);
    expect(await screen.findByText(/Đăng nhập để xem hồ sơ điều tra/i)).toBeTruthy();
    expect(
      guestView.container.querySelector(`a[href*="/auth/login?next=%2Finvestigations%2F${RUN_1}"]`) ??
        guestView.container.querySelector(`a[href*="/auth/login?next=/investigations/${RUN_1}"]`),
    ).not.toBeNull();
    cleanup();

    // 3. USER role -> also enjoys RESEARCHER forensic dossier access
    authState = "user";
    renderWithQuery(<InvestigationDetailPage />);
    expect(
      await screen.findByText(/Tổng hợp định lượng FPT kỳ Q1\/2026 đã vượt qua kiểm chứng toán học/i),
    ).toBeTruthy();
    cleanup();

    // 4. RESEARCHER -> full certified dossier + link to /companies/FPT + force-refresh -> /investigations/<RUN_NEW>
    authState = "researcher";
    const { container } = renderWithQuery(<InvestigationDetailPage />);
    expect(
      await screen.findByText(/Tổng hợp định lượng FPT kỳ Q1\/2026 đã vượt qua kiểm chứng toán học/i),
    ).toBeTruthy();
    expect(container.querySelector('a[href="/companies/FPT"]')).not.toBeNull();
    expect(container.textContent).not.toMatch(/tín\s+nhiệm|khuyến\s+nghị\s+(?:mua|bán)/i);
    expect(container.textContent).not.toMatch(/\b(?:snapshot_id|BS_TOTAL_ASSETS|RF_05)\b/);

    fireEvent.click(screen.getByRole("button", { name: /Làm mới phiên điều tra/i }));
    await waitFor(() => {
      expect(mockPush).toHaveBeenCalledWith(`/investigations/${RUN_NEW}`);
    });
    cleanup();

    // 5. AWAITING_HUMAN HITL approval on /investigations/[runId]
    runMode = "awaiting_human";
    renderWithQuery(<InvestigationDetailPage />);
    expect(
      await screen.findByText(/Hồ sơ FPT đang chờ chuyên viên phê duyệt HITL/i),
    ).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: /Phê duyệt & Chứng thực/i }));
    await waitFor(() => {
      expect(resumeCalled).toBe(true);
    });
    cleanup();

    // 6. 410 SNAPSHOT_EXPIRED banner recovery on /investigations/[runId]
    runMode = "expired_410";
    renderWithQuery(<InvestigationDetailPage />);
    expect(
      await screen.findByText(/Snapshot đã hết hạn|không còn khả dụng/i),
    ).toBeTruthy();
    runMode = "completed";
    fireEvent.click(screen.getByRole("button", { name: /Tải lại dữ liệu mới nhất/i }));
    expect(
      await screen.findByText(/Tổng hợp định lượng FPT kỳ Q1\/2026/i),
    ).toBeTruthy();
  });

  it("supports switching historical runs & full-page link in InvestigationDrawer and all 6 shock parameters in HitlReviewCard (C21)", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.startsWith("/api/v3/auth/session")) {
        return new Response(
          JSON.stringify({
            authenticated: true,
            auth_configured: true,
            user: {
              user_id: "00000000-0000-0000-0000-000000000042",
              email: "analyst@finintel.vn",
              display_name: "Analyst",
              role: "RESEARCHER",
              consents: [],
              active_sessions_count: 1,
              created_at: "2026-01-01T00:00:00Z",
            },
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      if (url.startsWith("/api/v4/agents/investigations?")) {
        return new Response(
          JSON.stringify({
            total: 2,
            limit: 5,
            offset: 0,
            items: [
              {
                run_id: RUN_1,
                ticker: "FPT",
                snapshot_id: "snap_2026_q1",
                as_of_date: "2026-03-31",
                trigger_type: "ON_DEMAND",
                execution_mode: "DETERMINISTIC_ONLY",
                status: "COMPLETED",
                verifier_status: "CERTIFIED",
                created_at: "2026-12-09T10:00:00Z",
                updated_at: "2026-12-09T10:01:00Z",
              },
              {
                run_id: RUN_2,
                ticker: "FPT",
                snapshot_id: "snap_2025_q4",
                as_of_date: "2025-12-31",
                trigger_type: "ALERT_EVENT",
                execution_mode: "DETERMINISTIC_ONLY",
                status: "COMPLETED",
                verifier_status: "CERTIFIED",
                created_at: "2026-12-01T10:00:00Z",
                updated_at: "2026-12-01T10:01:00Z",
              },
            ],
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      if (url.endsWith(`/investigations/${RUN_1}`)) {
        return new Response(
          JSON.stringify(makeCompletedRun(RUN_1, "Kết quả phiên mới nhất Q1/2026.")),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      if (url.endsWith(`/investigations/${RUN_2}`)) {
        return new Response(
          JSON.stringify(makeCompletedRun(RUN_2, "Kết quả phiên lịch sử Q4/2025.")),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      return new Response("{}", { status: 200 });
    });
    vi.stubGlobal("fetch", fetchMock);

    function DrawerHarness() {
      const { openForensicDrawer } = useForensicDrawerActions();
      React.useEffect(() => {
        openForensicDrawer({ ticker: "FPT" });
      }, [openForensicDrawer]);
      return <InvestigationDrawer />;
    }

    renderWithQuery(
      <OverlayStateProvider sourceTarget={null} commandOpen={false}>
        <DrawerHarness />
      </OverlayStateProvider>,
    );

    expect(await screen.findByText(/Kết quả phiên mới nhất Q1\/2026/i)).toBeTruthy();
    const fullPageLink = screen.getByRole("link", { name: /Mở toàn trang/i });
    expect(fullPageLink.getAttribute("href")).toBe(`/investigations/${RUN_1}`);

    const historySelect = screen.getByLabelText(/Chọn phiên điều tra trong lịch sử/i);
    fireEvent.change(historySelect, { target: { value: RUN_2 } });
    expect(await screen.findByText(/Kết quả phiên lịch sử Q4\/2025/i)).toBeTruthy();

    cleanup();

    // 6-shock HitlReviewCard submission test
    const onSubmit = vi.fn();
    const interruptPayload: InterruptPayload = {
      preliminary_summary_vi: "Tóm tắt sơ bộ trước phê duyệt.",
      proposed_stress_shocks: {
        scenario_name: "HITL Custom",
        revenue_shock_pct: -0.1,
        gross_margin_shock_pp: -0.02,
        interest_rate_shock_bps: 200,
        dso_shock_days: 15,
        dio_shock_days: 10,
        fx_depreciation_pct: 0.05,
      },
      claims: [],
      abstentions: [],
      proposed_ops_escalation: null,
      awaiting_human_expires_at: "2026-12-10T10:00:00Z",
      compliance_disclaimer_vi:
        "Thông tin chỉ mang tính tham khảo phân tích định lượng từ dữ liệu lịch sử.",
    };

    render(
      <HitlReviewCard
        runId={RUN_1}
        ticker="FPT"
        interruptPayload={interruptPayload}
        userRole="RESEARCHER"
        isSubmitting={false}
        onSubmit={onSubmit}
      />,
    );

    fireEvent.change(screen.getByLabelText(/Sốc kỳ thu tiền DSO \(ngày\)/i), {
      target: { value: "30" },
    });
    fireEvent.change(screen.getByLabelText(/Sốc kỳ tồn kho DIO \(ngày\)/i), {
      target: { value: "25" },
    });
    fireEvent.change(screen.getByLabelText(/Sốc tỷ giá VND \(%\)/i), {
      target: { value: "10" },
    });

    fireEvent.click(screen.getByRole("button", { name: /Áp dụng cú sốc/i }));

    expect(onSubmit).toHaveBeenCalledTimes(1);
    expect(onSubmit.mock.calls[0]?.[0]).toMatchObject({
      action: "ADJUST_STRESS",
      stress_overrides: {
        dso_shock_days: 30,
        dio_shock_days: 25,
        fx_depreciation_pct: 0.1,
      },
    });
  });

  it("retries failed queries on ComparePage & StressTestPage without wiping state and shows ErrorState on MethodologyQualityTab errors (C19)", async () => {
    // 1. ComparePage allFailed retry refetches queries instead of clearing tickers
    mockSearchParams = new URLSearchParams("tickers=HPG,FPT");
    mockCompareAllFailed = true;
    renderWithQuery(<ComparePage />);

    fireEvent.click(await screen.findByRole("button", { name: /Thử lại/i }));
    expect(mockProfileRefetch).toHaveBeenCalled();
    expect(mockReplace).not.toHaveBeenCalledWith("/compare", expect.anything());
    expect(mockReplace).not.toHaveBeenCalledWith("/compare");
    cleanup();

    // 2. StressTestPage ErrorState retry triggers a fresh apiClient.postStressTest call
    let stressCalls = 0;
    vi.spyOn(apiClient, "postStressTest").mockImplementation(async () => {
      stressCalls += 1;
      throw new Error("Máy chủ Stress Test quá tải tạm thời.");
    });
    mockSearchParams = new URLSearchParams("");
    renderWithQuery(<StressTestPage />);

    expect(await screen.findByText(/Máy chủ Stress Test quá tải tạm thời/i)).toBeTruthy();
    const callsBeforeRetry = stressCalls;
    fireEvent.click(screen.getByRole("button", { name: /Thử lại/i }));
    await waitFor(() => {
      expect(stressCalls).toBeGreaterThan(callsBeforeRetry);
    });
    cleanup();

    // 3. MethodologyQualityTab renders ErrorState (not false-green EmptyState) when summaryQuery/quarantineQuery fail
    const refetchSummary = vi.fn();
    const refetchQuarantine = vi.fn();
    render(
      <MethodologyQualityTab
        overviewQuery={
          {
            isLoading: false,
            isError: false,
            data: {
              snapshot_id: "snap-1",
              total_issuers: 100,
              total_ratio_periods: 400,
              pass_periods: 390,
              warning_periods: 10,
              quarantined_rows: 2,
            },
          } as never
        }
        summaryQuery={
          {
            isLoading: false,
            isError: true,
            error: new Error("Lỗi tải bảng tổng hợp chất lượng."),
            data: undefined,
            refetch: refetchSummary,
          } as never
        }
        quarantineQuery={
          {
            isLoading: false,
            isError: true,
            error: new Error("Lỗi tải danh sách ngoại lệ kế toán."),
            data: undefined,
            refetch: refetchQuarantine,
          } as never
        }
        issuerTickerMap={new Map()}
        qOffset={0}
        setQOffset={vi.fn()}
        quarOffset={0}
        setQuarOffset={vi.fn()}
        scrollRegionClassName=""
      />,
    );

    expect(screen.getByText(/Lỗi tải bảng tổng hợp chất lượng/i)).toBeTruthy();
    expect(screen.getByText(/Lỗi tải danh sách ngoại lệ kế toán/i)).toBeTruthy();
    expect(screen.queryByText(/Không có hồ sơ ngoại lệ cần kiểm định/i)).toBeNull();
    expect(screen.queryByText(/Không có bản ghi chi tiết chất lượng theo kỳ/i)).toBeNull();
  });
});
