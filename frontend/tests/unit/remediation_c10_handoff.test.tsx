// @vitest-environment jsdom
import * as React from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import CompanyProfilePage from "@/app/companies/[ticker]/page";
import { MobileHandoffBanner } from "@/components/workspace/MobileHandoffBanner";
import {
  HANDOFF_MAX_AGE_MS,
  isHandoffFreshFromMobile,
  parseWebCompanyTab,
  resolveSafeWebHandoffHref,
} from "@/hooks/use-workspace-handoff";
import type { StatementScope, WorkspaceHandoffResponse } from "@/types/api";

const mockPush = vi.fn();
let mockSearchParams = new URLSearchParams("tab=ratios");
let mockTickerParam = "HPG";

vi.mock("next/navigation", () => ({
  useRouter: () => ({
    push: mockPush,
    replace: vi.fn(),
  }),
  useParams: () => ({
    ticker: mockTickerParam,
  }),
  useSearchParams: () => mockSearchParams,
}));

let simulatedScope: StatementScope = "CONSOLIDATED";
let simulatedSelectedPeriod: string | null = "2025-12-31";
const callOrder: string[] = [];

const mockSetStatementScope = vi.fn((next: StatementScope) => {
  callOrder.push(`setStatementScope:${next}`);
  simulatedScope = next;
  // Mirrors AppProviders.setStatementScope (app-providers.tsx:260) resetting period!
  simulatedSelectedPeriod = null;
});

const mockSetPeriodEndDate = vi.fn((next: string | null) => {
  callOrder.push(`setPeriodEndDate:${next ?? "null"}`);
  simulatedSelectedPeriod = next;
});

vi.mock("@/components/providers/app-providers", () => ({
  useAppState: () => ({
    statementScope: simulatedScope,
    setStatementScope: mockSetStatementScope,
    periodType: "QUARTER",
    setPeriodType: vi.fn(),
    periodEndDate: simulatedSelectedPeriod ?? "2025-12-31",
    queryPeriodEndDate: simulatedSelectedPeriod,
    setPeriodEndDate: mockSetPeriodEndDate,
    periodView: "TTM",
    snapshotId: "snap-c10",
    cacheSnapshotKey: "snap-c10",
    openSourceDrawer: vi.fn(),
    closeSourceDrawer: vi.fn(),
    setCommandOpen: vi.fn(),
  }),
}));

vi.mock("@/components/charts/EChartBox", () => ({
  EChartBox: ({ title }: { title: string }) =>
    React.createElement("div", { "data-testid": "echart-stub" }, title),
  buildSafeExportFilename: (t: string) => t,
}));

vi.mock("@/hooks/use-finintel-queries", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/hooks/use-finintel-queries")>();
  return {
    ...actual,
    useCompanyProfile: (ticker: string) => ({
      data: {
        snapshot_id: "snap-c10",
        ticker,
        issuer_id: "iss-hpg",
        company_name_vn: "Công ty Cổ phần Tập đoàn Hòa Phát",
        accounting_regime: "CORPORATE",
        statement_scope: "CONSOLIDATED",
        period_view: "TTM",
        latest_taxonomy_version: "VAS_TT200_2014",
        latest_quality_status: "PASS",
        latest_warning_codes: [],
        growth_series: [],
        capital_structure_series: [],
        dupont_series: [],
        core_earnings_series: [],
        red_flags: [],
        ratios_table: [{ period_end_date: "2025-12-31", roe_total: 0.16 }],
        ml_scores: [],
      },
      isLoading: false,
      isError: false,
      error: null,
      refetch: vi.fn(),
    }),
    useMetaDictionary: () => ({ data: { ratios: [], red_flags: [] }, isLoading: false }),
    useAllIssuers: () => ({
      data: [
        {
          issuer_id: "iss-hpg",
          ticker: "HPG",
          exchange: "HOSE",
          company_name_vn: "Công ty Cổ phần Tập đoàn Hòa Phát",
          accounting_regime: "CORPORATE",
          icb_code_level2: "1700",
          icb_name_level2: "Tài nguyên Cơ bản",
          icb_code_level3: "1750",
          icb_name_level3: "Kim loại",
          industry_snapshot_date: "2026-12-01",
          delisted_date: null,
        },
      ],
      isLoading: false,
    }),
    useCompanyFilings: () => ({ data: { items: [] }, isLoading: false }),
    useCompanyMarketOverlay: () => ({ data: null, isLoading: false, isError: false }),
    useCompanyBondSignals: () => ({ data: null, isLoading: false, isError: false }),
    useCompanyBenchmarksSummary: () => ({ data: { items: [] }, isLoading: false, isError: false }),
    useCompanyBenchmarks: () => ({ data: null, isLoading: false, isError: false }),
    useCompanyStatements: () => ({
      data: { periods: [], rows: [], statement_type: "INCOME_STATEMENT", statement_scope: "CONSOLIDATED" },
      isLoading: false,
      isError: false,
    }),
  };
});

describe("Task 4: Bidirectional Web <-> Mobile Continuity Handoff (C10)", () => {
  beforeEach(() => {
    mockPush.mockReset();
    mockSetStatementScope.mockClear();
    mockSetPeriodEndDate.mockClear();
    callOrder.length = 0;
    simulatedScope = "CONSOLIDATED";
    simulatedSelectedPeriod = "2025-12-31";
    mockSearchParams = new URLSearchParams("tab=ratios");
    mockTickerParam = "HPG";
  });

  afterEach(() => {
    cleanup();
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it("validates freshness, mobile source_device, and rejects dismiss ping-pong records", () => {
    const now = Date.parse("2026-12-09T12:00:00Z");

    const validMobile: WorkspaceHandoffResponse = {
      route: "/companies/HPG",
      ticker: "HPG",
      tab: "filings",
      period: "2025-12-31",
      scope: "SEPARATE",
      source_device: "mobile",
      updated_at: "2026-12-09T10:00:00Z",
    };
    expect(isHandoffFreshFromMobile(validMobile, now)).toBe(true);

    // Reject web source
    expect(
      isHandoffFreshFromMobile({ ...validMobile, source_device: "web" }, now),
    ).toBe(false);

    // Reject stale (> 7 days)
    const staleDate = new Date(now - HANDOFF_MAX_AGE_MS - 60_000).toISOString();
    expect(
      isHandoffFreshFromMobile({ ...validMobile, updated_at: staleDate }, now),
    ).toBe(false);

    // Reject dismiss record ({ route: "/", ticker: null, source_device: "mobile" })
    expect(
      isHandoffFreshFromMobile(
        {
          route: "/",
          ticker: null,
          tab: null,
          period: null,
          scope: null,
          source_device: "mobile",
          updated_at: "2026-12-09T11:59:00Z",
        },
        now,
      ),
    ).toBe(false);
  });

  it("maps Mobile 'filings' tab to Web 'lineage' and blocks open-redirect handoff routes", () => {
    expect(parseWebCompanyTab("filings")).toBe("lineage");
    expect(parseWebCompanyTab("risk")).toBe("model");
    expect(parseWebCompanyTab("ratios")).toBe("ratios");
    expect(parseWebCompanyTab("unknown-tab")).toBe("overview");

    expect(
      resolveSafeWebHandoffHref({
        route: "/companies/HPG",
        ticker: "HPG",
        tab: "filings",
        period: "2025-12-31",
        scope: "SEPARATE",
        source_device: "mobile",
        updated_at: "2026-12-09T10:00:00Z",
      }),
    ).toBe("/companies/HPG?tab=lineage");

    expect(
      resolveSafeWebHandoffHref({
        route: "//evil.example/phish",
        ticker: null,
        tab: null,
        period: null,
        scope: null,
        source_device: "mobile",
        updated_at: "2026-12-09T10:00:00Z",
      }),
    ).toBe("/");

    expect(
      resolveSafeWebHandoffHref({
        route: "https://evil.example/phish",
        ticker: null,
        tab: null,
        period: null,
        scope: null,
        source_device: "mobile",
        updated_at: "2026-12-09T10:00:00Z",
      }),
    ).toBe("/");
  });

  it("renders MobileHandoffBanner, applies scope BEFORE period on resume, and sends web dismiss payload", async () => {
    const putBodies: unknown[] = [];
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input.toString();
      const method = (init?.method ?? "GET").toUpperCase();
      if (url === "/api/v3/workspace/handoff" && method === "GET") {
        return new Response(
          JSON.stringify({
            route: "/companies/HPG",
            ticker: "HPG",
            tab: "filings",
            period: "2025-09-30",
            scope: "SEPARATE",
            source_device: "mobile",
            updated_at: new Date().toISOString(),
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      if (url === "/api/v3/workspace/handoff" && method === "PUT") {
        const parsed = JSON.parse(String(init?.body ?? "{}"));
        putBodies.push(parsed);
        return new Response(
          JSON.stringify({
            ...parsed,
            updated_at: new Date().toISOString(),
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      return new Response("{}", { status: 200 });
    });
    vi.stubGlobal("fetch", fetchMock);

    const client = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });
    render(
      <QueryClientProvider client={client}>
        <MobileHandoffBanner enabled />
      </QueryClientProvider>,
    );

    expect(await screen.findByText(/Tiếp tục từ FinIntel Mobile/i)).toBeTruthy();
    expect(screen.getByText(/HPG/)).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: /Mở tiếp/i }));

    expect(callOrder).toEqual([
      "setStatementScope:SEPARATE",
      "setPeriodEndDate:2025-09-30",
    ]);
    expect(simulatedSelectedPeriod).toBe("2025-09-30");
    expect(mockPush).toHaveBeenCalledWith("/companies/HPG?tab=lineage");

    fireEvent.click(screen.getByRole("button", { name: /Ẩn thông báo/i }));

    await waitFor(() => {
      expect(putBodies).toEqual([
        {
          route: "/",
          ticker: null,
          tab: null,
          period: null,
          scope: null,
          source_device: "web",
        },
      ]);
    });
  });

  it("publishes debounced Web handoff from CompanyProfilePage when authenticated and skips guests", async () => {
    const putBodies: unknown[] = [];
    let isAuthed = false;
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input.toString();
      const method = (init?.method ?? "GET").toUpperCase();
      if (url.startsWith("/api/v3/auth/session")) {
        return new Response(
          JSON.stringify({
            authenticated: isAuthed,
            auth_configured: true,
            user: isAuthed
              ? {
                  user_id: "00000000-0000-0000-0000-000000000042",
                  email: "analyst@finintel.vn",
                  display_name: "Analyst",
                  role: "RESEARCHER",
                  consents: [],
                  active_sessions_count: 1,
                  created_at: "2026-01-01T00:00:00Z",
                }
              : null,
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      if (url.startsWith("/api/v3/workspace/watchlists")) {
        return new Response(
          JSON.stringify({ watchlists: [], limits: { max_watchlists: 5, max_items_per_watchlist: 50 } }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      if (url === "/api/v3/workspace/handoff" && method === "PUT") {
        const parsed = JSON.parse(String(init?.body ?? "{}"));
        putBodies.push(parsed);
        return new Response(
          JSON.stringify({ ...parsed, updated_at: new Date().toISOString() }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      return new Response("{}", { status: 200, headers: { "Content-Type": "application/json" } });
    });
    vi.stubGlobal("fetch", fetchMock);

    // 1. Guest session -> 0 PUT requests
    const guestClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const guestRender = render(
      <QueryClientProvider client={guestClient}>
        <CompanyProfilePage />
      </QueryClientProvider>,
    );
    await act(async () => {
      await new Promise((r) => setTimeout(r, 500));
    });
    expect(putBodies).toHaveLength(0);
    guestRender.unmount();

    // 2. Authenticated session -> 1 deduplicated PUT request with source_device: "web"
    isAuthed = true;
    const authClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={authClient}>
        <CompanyProfilePage />
      </QueryClientProvider>,
    );

    await waitFor(
      () => {
        expect(putBodies).toHaveLength(1);
      },
      { timeout: 2000 },
    );
    expect(putBodies[0]).toEqual({
      route: "/companies/HPG",
      ticker: "HPG",
      tab: "ratios",
      period: "2025-12-31",
      scope: "CONSOLIDATED",
      source_device: "web",
    });
  });
});
