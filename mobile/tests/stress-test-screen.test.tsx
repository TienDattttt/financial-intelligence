import fs from "node:fs";
import path from "node:path";
import React from "react";
import { Share } from "react-native";
import { act, fireEvent, render, waitFor } from "@testing-library/react-native";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import * as FileSystem from "expo-file-system/legacy";
import * as Sharing from "expo-sharing";

import { resetApiClientForTests } from "@/api/client";
import {
  STRESS_PRESETS,
  buildStressIssuersCsv,
  buildStressScenarioRequest,
  buildStressShareUrl,
  isExtremeStressScenario,
  parseStressRouteParams,
  type StressTestResponse,
} from "@/api/queries/pro-analytics";
import { buildCsvContent } from "@/utils/export-file-io-shared";
import * as SessionModule from "@/auth/session-provider";
import { NetworkProvider } from "@/cache/network-context";
import { ToastProvider } from "@/components";
import { StressImpactSvg } from "@/components/charts/stress-impact-svg";
import { GlobalContextProvider } from "@/context/global-context";
import { OverlayProvider } from "@/screens/overlays/overlay-provider";
import { StressTestScreen } from "@/screens/stress-test";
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
  usePathname: () => "/stress-test",
  useLocalSearchParams: () => ({}),
}));

jest.mock("expo-sharing", () => ({
  isAvailableAsync: jest.fn(async () => true),
  shareAsync: jest.fn(async () => undefined),
}));

jest.mock("expo-file-system/legacy", () => ({
  cacheDirectory: "file:///cache/",
  documentDirectory: "file:///docs/",
  EncodingType: { UTF8: "utf8", Base64: "base64" },
  writeAsStringAsync: jest.fn(async () => undefined),
  readAsStringAsync: jest.fn(async () => "[]"),
}));

jest.mock("expo-document-picker", () => ({
  getDocumentAsync: jest.fn(async () => ({ canceled: true, assets: null })),
}));

jest.mock("expo-haptics", () => ({
  ImpactFeedbackStyle: { Light: "light", Medium: "medium", Heavy: "heavy" },
  NotificationFeedbackType: { Success: "success", Warning: "warning", Error: "error" },
  selectionAsync: jest.fn(async () => undefined),
  impactAsync: jest.fn(async () => undefined),
  notificationAsync: jest.fn(async () => undefined),
}));

jest.mock("@react-native-community/netinfo", () => ({
  __esModule: true,
  NetInfoStateType: {
    unknown: "unknown",
    none: "none",
    cellular: "cellular",
    wifi: "wifi",
    other: "other",
  },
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
      dismiss: () => {
        props.onDismiss?.();
      },
      snapToIndex: jest.fn(),
      close: () => {
        props.onDismiss?.();
      },
    }));
    return ReactActual.createElement(
      RNView,
      { testID: "mock-bottom-sheet-modal" },
      props.children,
    );
  });

  const BottomSheetTextInput = ReactActual.forwardRef<
    React.ElementRef<typeof TextInput>,
    React.ComponentProps<typeof TextInput>
  >((props, ref) => ReactActual.createElement(TextInput, { ...props, ref }));

  return {
    BottomSheetModalProvider: ({ children }: { children?: React.ReactNode }) =>
      ReactActual.createElement(RNView, { testID: "mock-bs-provider" }, children),
    BottomSheetModal,
    BottomSheetBackdrop: () => null,
    BottomSheetScrollView: ScrollView,
    BottomSheetView: RNView,
    BottomSheetTextInput,
    useBottomSheetScrollableCreator: () => ScrollView,
  };
});

jest.mock("react-native-screens", () => {
  const ReactActual = require("react") as typeof import("react");
  const { View: RNView } = require("react-native");
  return {
    FullWindowOverlay: ({ children }: { children?: React.ReactNode }) =>
      ReactActual.createElement(RNView, { testID: "full-window-overlay" }, children),
  };
});

const activeClients: QueryClient[] = [];

function createTestQueryClient(): QueryClient {
  const client = new QueryClient({
    defaultOptions: {
      queries: { retry: false, gcTime: Infinity },
      mutations: { retry: false },
    },
  });
  activeClients.push(client);
  return client;
}

async function renderWithProviders(
  ui: React.ReactElement,
  preference: "light" | "dark" = "light",
) {
  const client = createTestQueryClient();
  return await render(
    <ThemeProvider initialPreference={preference}>
      <GlobalContextProvider
        initialLastTicker="DGC"
        initialScope="CONSOLIDATED"
        initialPeriodType="QUARTER"
      >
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

function makeStressResponse(overrides?: Partial<StressTestResponse>): StressTestResponse {
  return {
    snapshot_id: "snap-stress-1",
    scenario_name: "Custom Stress",
    statement_scope: "CONSOLIDATED",
    period_type: "QUARTER",
    period_end_date: "2025-12-31",
    fx_depreciation_pct: 0,
    fx_disclosed_issuers_count: 145,
    total_issuers_evaluated: 620,
    total_debt_sum: 2_100_000_000_000_000,
    baseline_debt_at_risk_pct: 0.142,
    stressed_debt_at_risk_pct: 0.142,
    newly_distressed_count: 0,
    total_newly_distressed: 0,
    issuer_icrs: {
      DGC: 12.4,
      HPG: 2.3,
    },
    sector_summary: [
      {
        icb_code_level2: "8600",
        icb_name_level2: "Bất động sản",
        issuer_count: 92,
        total_debt_sum: 680_000_000_000_000,
        baseline_debt_at_risk_pct: 0.24,
        stressed_debt_at_risk_pct: 0.31,
        newly_distressed_count: 4,
      },
      {
        icb_code_level2: "1700",
        icb_name_level2: "Tài nguyên Cơ bản",
        issuer_count: 54,
        total_debt_sum: 390_000_000_000_000,
        baseline_debt_at_risk_pct: 0.12,
        stressed_debt_at_risk_pct: 0.19,
        newly_distressed_count: 3,
      },
    ],
    newly_distressed_issuers: [],
    top_stressed_issuers: [
      {
        issuer_id: "HPG_ID",
        ticker: "HPG",
        company_name_vn: "CTCP Tập đoàn Hòa Phát",
        icb_code_level2: "1700",
        icb_name_level2: "Tài nguyên Cơ bản",
        total_debt: 82_000_000_000_000,
        interest_coverage: 2.3,
        stressed_interest_coverage: 1.4,
        scenario_a_icr: null,
        stressed_interest_coverage_flag: "OK",
        baseline_debt_at_risk: false,
        stressed_debt_at_risk: true,
        newly_distressed_under_shock: true,
        fx_coverage_status: "REPORTED",
      },
    ],
    ...overrides,
  };
}

describe("S20 Stress-Test Screen & StressImpactSvg", () => {
  beforeEach(() => {
    resetApiClientForTests();
    jest.clearAllMocks();
    jest.spyOn(SessionModule, "useSession").mockReturnValue(makeSessionMock("authenticated"));
  });

  afterEach(() => {
    jest.useRealTimers();
    for (const client of activeClients.splice(0, activeClients.length)) {
      client.clear();
    }
    jest.restoreAllMocks();
  });

  it("buildStressScenarioRequest converts UI %/pp/days to exact decimal bounds, tickers scope, and clamps limits", () => {
    const req = buildStressScenarioRequest(
      {
        revenuePct: -15,
        grossMarginPp: -5,
        interestRateBps: 200,
        fxDepreciationPct: 10,
        dsoShockDays: 30,
        dioShockDays: 15,
      },
      {
        scope: "CONSOLIDATED",
        periodType: "QUARTER",
        periodEndDate: "2025-12-31",
        tickers: [" hpg ", "VNM", "HPG"],
        topN: 100,
      },
    );

    expect(req.revenue_shock_pct).toBe(-0.15);
    expect(req.gross_margin_shock_pp).toBe(-0.05);
    expect(req.interest_rate_shock_bps).toBe(200);
    expect(req.fx_depreciation_pct).toBe(0.1);
    expect(req.dso_shock_days).toBe(30);
    expect(req.dio_shock_days).toBe(15);
    expect(req.tickers).toEqual(["HPG", "VNM"]);
    expect(req.top_n).toBe(100);

    const clamped = buildStressScenarioRequest(
      {
        revenuePct: -999,
        grossMarginPp: 99,
        interestRateBps: 5000,
        fxDepreciationPct: -99,
        dsoShockDays: 500,
        dioShockDays: -500,
      },
      { scope: "SEPARATE", periodType: "ANNUAL" },
    );

    expect(clamped.revenue_shock_pct).toBe(-0.8);
    expect(clamped.gross_margin_shock_pp).toBe(0.2);
    expect(clamped.interest_rate_shock_bps).toBe(1500);
    expect(clamped.fx_depreciation_pct).toBe(-0.3);
    expect(clamped.dso_shock_days).toBe(180);
    expect(clamped.dio_shock_days).toBe(-90);
    expect(isExtremeStressScenario({ revenuePct: -40, grossMarginPp: 0, interestRateBps: 0, fxDepreciationPct: 0 })).toBe(true);
    expect(isExtremeStressScenario({ revenuePct: 0, grossMarginPp: 0, interestRateBps: 600, fxDepreciationPct: 0 })).toBe(true);
    expect(isExtremeStressScenario({ revenuePct: 0, grossMarginPp: 0, interestRateBps: 0, fxDepreciationPct: 0, dsoShockDays: 90 })).toBe(true);
    expect(isExtremeStressScenario({ revenuePct: -15, grossMarginPp: -3, interestRateBps: 400, fxDepreciationPct: 0, dsoShockDays: 30 })).toBe(false);
  });

  it("S20 debounces 10 rapid shock edits in 150ms into 1 POST /api/v1/stress-test after 280ms and aborts prior in-flight request", async () => {
    jest.useFakeTimers();

    const capturedRequests: { body: Record<string, unknown>; signal?: AbortSignal }[] = [];
    let pendingResolver: ((res: Response) => void) | null = null;
    let pendingRejector: ((err: unknown) => void) | null = null;

    global.fetch = jest.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.includes("/api/v3/workspace/watchlists")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              watchlists: [
                {
                  watchlist_id: "wl-1",
                  name: "Danh mục chính",
                  is_default: true,
                  items: ["HPG", "FPT"],
                  created_at: "2026-01-01T00:00:00Z",
                  updated_at: "2026-01-01T00:00:00Z",
                },
              ],
              limits: { max_watchlists: 5, max_items_per_watchlist: 50 },
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }
      if (url.includes("/api/v1/stress-test")) {
        const parsed = JSON.parse(String(init?.body ?? "{}")) as Record<string, unknown>;
        const signal = init?.signal as AbortSignal | undefined;
        capturedRequests.push({ body: parsed, signal });

        if (capturedRequests.length === 1) {
          return Promise.resolve(
            new Response(JSON.stringify(makeStressResponse()), {
              status: 200,
              headers: { "Content-Type": "application/json" },
            }),
          );
        }

        if (capturedRequests.length === 2) {
          return new Promise<Response>((resolve, reject) => {
            pendingResolver = resolve;
            pendingRejector = reject;
            signal?.addEventListener("abort", () => {
              const abortErr = new Error("Aborted");
              abortErr.name = "AbortError";
              reject(abortErr);
            });
          });
        }

        return Promise.resolve(
          new Response(
            JSON.stringify(
              makeStressResponse({
                stressed_debt_at_risk_pct: 0.285,
                newly_distressed_count: 8,
              }),
            ),
            {
              status: 200,
              headers: { "Content-Type": "application/json" },
            },
          ),
        );
      }

      return Promise.resolve(
        new Response(JSON.stringify({}), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        }),
      );
    }) as unknown as typeof fetch;

    const { getByTestId, queryByTestId, findByTestId } = await renderWithProviders(<StressTestScreen />);

    await findByTestId("s20-stress-summary");
    expect(capturedRequests).toHaveLength(1);

    for (let i = 0; i < 3; i += 1) {
      await fireEvent.press(getByTestId("s20-shock-revenue-dec"));
      await act(async () => {
        jest.advanceTimersByTime(12);
      });
    }
    for (let i = 0; i < 7; i += 1) {
      await fireEvent.press(getByTestId("s20-shock-margin-dec"));
      await act(async () => {
        jest.advanceTimersByTime(12);
      });
    }

    expect(capturedRequests).toHaveLength(1);

    await act(async () => {
      jest.advanceTimersByTime(280);
    });

    await waitFor(() => {
      expect(capturedRequests).toHaveLength(2);
    });

    const secondReq = capturedRequests[1];
    expect(secondReq?.body.revenue_shock_pct).toBe(-0.15);
    expect(secondReq?.body.gross_margin_shock_pp).toBe(-0.07);
    expect(secondReq?.signal?.aborted).toBe(false);

    await fireEvent.press(getByTestId("s20-shock-rate-inc"));
    await act(async () => {
      jest.advanceTimersByTime(280);
    });

    await waitFor(() => {
      expect(capturedRequests).toHaveLength(3);
    });

    expect(secondReq?.signal?.aborted).toBe(true);
    expect(capturedRequests[2]?.body.interest_rate_shock_bps).toBe(25);
    expect(queryByTestId("s20-error-banner")).toBeNull();
    expect(queryByTestId("s20-bulkhead-503-banner")).toBeNull();
    expect(typeof pendingResolver).toBe("function");
    expect(typeof pendingRejector).toBe("function");
  });

  it("S20 pins Scenario A, forwards reference_icrs to Scenario B, renders diff, and handles HTTP 503 bulkhead retry", async () => {
    jest.useFakeTimers();

    const scenarioAResp = makeStressResponse({
      stressed_debt_at_risk_pct: 0.245,
      newly_distressed_count: 12,
      issuer_icrs: { DGC: 4.2, HPG: 1.8 },
    });
    const scenarioBResp = makeStressResponse({
      stressed_debt_at_risk_pct: 0.362,
      newly_distressed_count: 19,
      issuer_icrs: { DGC: 3.1, HPG: 0.9 },
      top_stressed_issuers: [
        {
          issuer_id: "HPG_ID",
          ticker: "HPG",
          company_name_vn: "CTCP Tập đoàn Hòa Phát",
          icb_code_level2: "1700",
          icb_name_level2: "Tài nguyên Cơ bản",
          total_debt: 82_000_000_000_000,
          interest_coverage: 2.3,
          stressed_interest_coverage: 0.9,
          scenario_a_icr: 1.8,
          stressed_interest_coverage_flag: "OK",
          baseline_debt_at_risk: false,
          stressed_debt_at_risk: true,
          newly_distressed_under_shock: true,
          fx_coverage_status: "REPORTED",
        },
      ],
      newly_distressed_issuers: [
        {
          issuer_id: "HPG_ID",
          ticker: "HPG",
          company_name_vn: "CTCP Tập đoàn Hòa Phát",
          icb_code_level2: "1700",
          icb_name_level2: "Tài nguyên Cơ bản",
          total_debt: 82_000_000_000_000,
          interest_coverage: 2.3,
          stressed_interest_coverage: 0.9,
          scenario_a_icr: 1.8,
          stressed_interest_coverage_flag: "OK",
          baseline_debt_at_risk: false,
          stressed_debt_at_risk: true,
          newly_distressed_under_shock: true,
          fx_coverage_status: "REPORTED",
        },
      ],
    });

    const bodies: Record<string, unknown>[] = [];
    let callIdx = 0;

    global.fetch = jest.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.includes("/api/v3/workspace/watchlists")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              watchlists: [
                {
                  watchlist_id: "wl-1",
                  name: "Danh mục chính",
                  is_default: true,
                  items: ["HPG", "FPT"],
                  created_at: "2026-01-01T00:00:00Z",
                  updated_at: "2026-01-01T00:00:00Z",
                },
              ],
              limits: { max_watchlists: 5, max_items_per_watchlist: 50 },
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }
      if (url.includes("/api/v1/stress-test")) {
        callIdx += 1;
        bodies.push(JSON.parse(String(init?.body ?? "{}")) as Record<string, unknown>);
        if (callIdx === 1) {
          return Promise.resolve(
            new Response(JSON.stringify(scenarioAResp), {
              status: 200,
              headers: { "Content-Type": "application/json" },
            }),
          );
        }
        if (callIdx === 2) {
          return Promise.resolve(
            new Response(JSON.stringify(scenarioBResp), {
              status: 200,
              headers: { "Content-Type": "application/json" },
            }),
          );
        }
        if (callIdx === 3) {
          return Promise.resolve(
            new Response(JSON.stringify({ detail: "Stress bulkhead saturated" }), {
              status: 503,
              headers: { "Content-Type": "application/json" },
            }),
          );
        }
        return Promise.resolve(
          new Response(JSON.stringify(scenarioBResp), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          }),
        );
      }
      return Promise.resolve(new Response(JSON.stringify({}), { status: 200 }));
    }) as unknown as typeof fetch;

    const { getByTestId, findByTestId, getAllByText, getByText, queryByTestId, queryByText } = await renderWithProviders(
      <StressTestScreen />,
    );

    await findByTestId("s20-stress-summary");

    await fireEvent.press(getByTestId("s20-pin-scenario-a-btn"));
    await findByTestId("s20-unpin-scenario-a-btn");

    await fireEvent.press(getByTestId("s20-shock-revenue-dec"));
    await act(async () => {
      jest.advanceTimersByTime(280);
    });

    await findByTestId("s20-scenario-diff-card");
    expect(bodies[1]?.reference_icrs).toEqual({ DGC: 4.2, HPG: 1.8 });
    expect(getAllByText(/36,2%/).length).toBeGreaterThanOrEqual(1);
    expect(getAllByText(/\+11,7 điểm %/).length).toBeGreaterThanOrEqual(1);
    expect(getByText(/1,80× \(-0,90×\)|1,80× \(−0,90×\)/)).toBeTruthy();

    // Verify Scenario A vs B diff sub-tabs (Sector Delta & Issuer Diff: Mới ở B)
    await fireEvent.press(getByTestId("s20-diff-tab-issuers"));
    expect(getByTestId("s20-diff-issuer-HPG")).toBeTruthy();
    expect(getByText("Mới ở B")).toBeTruthy();
    await fireEvent.press(getByTestId("s20-diff-tab-sectors"));

    await fireEvent.press(getByTestId("s20-shock-rate-inc"));
    await act(async () => {
      jest.advanceTimersByTime(280);
    });

    await findByTestId("s20-bulkhead-503-banner");
    expect(queryByText(/HTTP 503|4 luồng/)).toBeNull();
    expect(bodies[0]?.scenario_name).toBe("Kịch bản tùy chỉnh");
    await fireEvent.press(getByTestId("s20-bulkhead-503-retry"));
    await waitFor(() => {
      expect(queryByTestId("s20-bulkhead-503-banner")).toBeNull();
    });
  });

  it("StressImpactSvg renders bars with Light/Dark theme tokens and Vietnamese accessibilityLabel", async () => {
    const sectors = makeStressResponse().sector_summary;
    const { getByTestId } = await renderWithProviders(
      <StressImpactSvg testID="stress-svg" sectors={sectors} />,
      "dark",
    );
    const chart = getByTestId("stress-svg-chart");
    expect(chart.props.accessibilityLabel).toContain("Bất động sản");
    expect(getByTestId("stress-svg-svg")).toBeTruthy();
  });

  it("S20 direct TextInput clamps out-of-bounds shocks to backend decimal limits and new files have zero hardcoded hex colors", async () => {
    jest.useFakeTimers();
    const sentBodies: Record<string, unknown>[] = [];

    global.fetch = jest.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.includes("/api/v3/workspace/watchlists")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              watchlists: [
                {
                  watchlist_id: "wl-1",
                  name: "Danh mục chính",
                  is_default: true,
                  items: ["HPG", "FPT"],
                  created_at: "2026-01-01T00:00:00Z",
                  updated_at: "2026-01-01T00:00:00Z",
                },
              ],
              limits: { max_watchlists: 5, max_items_per_watchlist: 50 },
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }
      if (url.includes("/api/v1/stress-test")) {
        sentBodies.push(JSON.parse(String(init?.body ?? "{}")) as Record<string, unknown>);
      }
      return Promise.resolve(
        new Response(JSON.stringify(makeStressResponse()), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        }),
      );
    }) as unknown as typeof fetch;

    const { getByTestId, findByTestId } = await renderWithProviders(<StressTestScreen />);
    await findByTestId("s20-stress-summary");

    const revInput = getByTestId("s20-shock-revenue-input");
    await fireEvent.changeText(revInput, "-999");
    await fireEvent(revInput, "endEditing");

    await act(async () => {
      jest.advanceTimersByTime(280);
    });

    await waitFor(() => {
      expect(sentBodies.length).toBeGreaterThanOrEqual(2);
    });
    expect(sentBodies[sentBodies.length - 1]?.revenue_shock_pct).toBe(-0.8);

    const filesToAudit = [
      "src/api/queries/pro-analytics.ts",
      "src/components/charts/stress-impact-svg.tsx",
      "src/screens/stress-test/index.tsx",
      "src/screens/stress-test/stress-test-parts.tsx",
      "app/stress-test.tsx",
    ];
    for (const rel of filesToAudit) {
      const content = fs.readFileSync(path.join(__dirname, "..", rel), "utf8");
      expect(content).not.toMatch(/#[0-9a-fA-F]{3,8}\b/);
    }
  });

  it("S20 presets include Khủng hoảng kép, renders slider thumb, 6-shock WC/FX toggle, extreme warning & PIT FX undisclosed banner", async () => {
    jest.useFakeTimers();

    expect(STRESS_PRESETS.map((p) => [p.id, p.label, p.shocks.fxDepreciationPct, p.shocks.dsoShockDays])).toEqual([
      ["baseline", "Cơ sở (0)", 0, 0],
      ["mild", "Sốc nhẹ", 0, 0],
      ["rate-fx", "Lãi suất & Cầu", 0, 0],
      ["severe", "Suy giảm sâu", 0, 0],
      ["double-crisis", "Khủng hoảng kép", 0, 30],
    ]);

    const sentBodies: Record<string, unknown>[] = [];
    global.fetch = jest.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.includes("/api/v3/workspace/watchlists")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              watchlists: [
                {
                  watchlist_id: "wl-1",
                  name: "Danh mục chính",
                  is_default: true,
                  items: ["HPG", "FPT"],
                  created_at: "2026-01-01T00:00:00Z",
                  updated_at: "2026-01-01T00:00:00Z",
                },
              ],
              limits: { max_watchlists: 5, max_items_per_watchlist: 50 },
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }
      if (url.includes("/api/v1/stress-test")) {
        sentBodies.push(JSON.parse(String(init?.body ?? "{}")) as Record<string, unknown>);
        return Promise.resolve(
          new Response(
            JSON.stringify(
              makeStressResponse({
                fx_disclosed_issuers_count: 0,
              }),
            ),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }
      return Promise.resolve(
        new Response(JSON.stringify({}), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        }),
      );
    }) as unknown as typeof fetch;

    const { getByTestId, findByTestId, queryByTestId, getByText, queryByText } = await renderWithProviders(
      <StressTestScreen />,
    );
    await findByTestId("s20-stress-summary");
    expect(sentBodies[0]?.top_n).toBe(100);

    expect(getByText("Phạm vi hợp lệ: -80% đến +50%.")).toBeTruthy();
    expect(getByTestId("s20-shock-revenue-thumb").props.pointerEvents).toBe("none");
    expect(getByTestId("s20-shock-revenue-track").props.hitSlop).toEqual({
      top: 10,
      bottom: 10,
    });
    expect(queryByTestId("s20-fx-undisclosed-banner")).toBeNull();

    // Expand working capital (DSO/DIO) & FX section and increment FX & DSO
    await fireEvent.press(getByTestId("s20-toggle-wc-fx-btn"));
    await fireEvent.press(getByTestId("s20-shock-fx-inc"));
    await findByTestId("s20-fx-undisclosed-banner");
    expect(getByText("Chưa có doanh nghiệp công bố dư nợ ngoại tệ (PIT)")).toBeTruthy();
    expect(getByText(/dư nợ ngoại tệ ròng/)).toBeTruthy();
    expect(queryByText(/net_fx_debt_vnd/)).toBeNull();

    await fireEvent.press(getByTestId("s20-shock-dso-inc"));
    await act(async () => {
      jest.advanceTimersByTime(280);
    });
    await waitFor(() => {
      expect(sentBodies.some((b) => b.fx_depreciation_pct === 0.05 && b.dso_shock_days === 15)).toBe(true);
    });

    await fireEvent.press(getByTestId("s20-reset-fx-btn"));
    await waitFor(() => {
      expect(queryByTestId("s20-fx-undisclosed-banner")).toBeNull();
    });
    expect(sentBodies[sentBodies.length - 1]?.fx_depreciation_pct).toBe(0);

    // Apply severe preset (rate = 600 bps) -> extreme warning banner visible
    const countBeforeSevere = sentBodies.length;
    await fireEvent.press(getByTestId("s20-preset-severe"));
    await waitFor(() => {
      expect(sentBodies.length).toBeGreaterThan(countBeforeSevere);
    });
    expect(getByTestId("s20-extreme-warning-banner")).toBeTruthy();
  });

  it("S20 supports 1-DN scope with 4-row before/after card and interactive sector cross-filtering", async () => {
    const sentBodies: Record<string, unknown>[] = [];
    const tenSectors = Array.from({ length: 10 }).map((_, idx) => ({
      icb_code_level2: String(1000 + idx * 100),
      icb_name_level2: `Ngành ${idx + 1}`,
      issuer_count: 12,
      total_debt_sum: 100_000_000_000_000,
      baseline_debt_at_risk_pct: 0.1,
      stressed_debt_at_risk_pct: 0.15 + idx * 0.02,
      newly_distressed_count: 1,
    }));

    global.fetch = jest.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.includes("/api/v3/workspace/watchlists")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              watchlists: [
                {
                  watchlist_id: "wl-1",
                  name: "Danh mục chính",
                  is_default: true,
                  items: ["HPG", "FPT"],
                  created_at: "2026-01-01T00:00:00Z",
                  updated_at: "2026-01-01T00:00:00Z",
                },
              ],
              limits: { max_watchlists: 5, max_items_per_watchlist: 50 },
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }
      if (url.includes("/api/v1/stress-test")) {
        sentBodies.push(JSON.parse(String(init?.body ?? "{}")) as Record<string, unknown>);
        return Promise.resolve(
          new Response(
            JSON.stringify(
              makeStressResponse({
                sector_summary: tenSectors,
                top_stressed_issuers: [
                  {
                    issuer_id: "HPG_ID",
                    ticker: "HPG",
                    company_name_vn: "CTCP Tập đoàn Hòa Phát",
                    icb_code_level2: "1900",
                    icb_name_level2: "Ngành 10",
                    total_debt: 82_000_000_000_000,
                    interest_coverage: 2.3,
                    stressed_interest_coverage: 0.85,
                    ebit_ttm: 15_000_000_000_000,
                    stressed_ebit_ttm: 9_200_000_000_000,
                    cfo_ttm: 12_000_000_000_000,
                    stressed_cfo_ttm: 7_500_000_000_000,
                    fx_revaluation_loss_vnd: 420_000_000_000,
                    newly_distressed_under_shock: true,
                    fx_coverage_status: "REPORTED",
                  },
                ],
              }),
            ),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }
      return Promise.resolve(new Response(JSON.stringify({}), { status: 200 }));
    }) as unknown as typeof fetch;

    const { getByTestId, findByTestId, queryByTestId } = await renderWithProviders(<StressTestScreen />);
    await findByTestId("s20-stress-summary");

    // Top-8 toggle expands all 10 sectors; tapping a sector cross-filters with removable chip
    await findByTestId("s20-stress-impact-toggle-all");
    await fireEvent.press(getByTestId("s20-stress-impact-toggle-all"));
    await fireEvent.press(getByTestId("s20-stress-impact-row-1900"));
    await findByTestId("s20-clear-sector-filter");
    expect(getByTestId("s20-issuer-row-HPG")).toBeTruthy();

    await fireEvent.press(getByTestId("s20-clear-sector-filter"));
    expect(queryByTestId("s20-clear-sector-filter")).toBeNull();

    // Switch to 1 DN scope -> renders single-company 4-row before/after card and sends tickers
    await fireEvent.press(getByTestId("s20-scope-company"));
    await findByTestId("s20-single-company-impact");
    await waitFor(() => {
      expect(sentBodies.some((b) => Array.isArray(b.tickers) && b.tickers.length === 1)).toBe(true);
    });

    // Switch to Danh mục (WATCHLIST) scope -> loads cloud watchlist tickers and runs stress-test for them
    await fireEvent.press(getByTestId("s20-scope-watchlist"));
    await waitFor(() => {
      expect(
        sentBodies.some(
          (b) => Array.isArray(b.tickers) && b.tickers.includes("HPG") && b.tickers.includes("FPT"),
        ),
      ).toBe(true);
    });
  });

  it("hydrates shared Web Stress-Test URL params, neutralizes CSV formula injection, exports finintel-stress-test.csv, and shares Web URL while preserving Ghim A (D12)", async () => {
    const csvSample = buildCsvContent(
      ["Mã", "Doanh nghiệp", "Sốc (%)"],
      [
        ["FPT", "=CMD()|' /C calc'!A0", "-15.4"],
        ["HPG", "+SUM(A1:A2)", -12.5],
        ["VNM", "@ALERT(1)", "CTCP Sữa Việt Nam"],
      ],
    );
    expect(csvSample.startsWith("\uFEFF")).toBe(true);
    expect(csvSample).toContain("'=CMD()|' /C calc'!A0");
    expect(csvSample).toContain("'+SUM(A1:A2)");
    expect(csvSample).toContain("'@ALERT(1)");
    expect(csvSample).toContain(",-15.4");
    expect(csvSample).toContain(",-12.5");

    const parsedInit = parseStressRouteParams({
      scope: "COMPANY",
      tickers: "FPT",
      rev: "-15",
      gm: "-2",
      rate: "200",
      dso: "15",
      dio: "10",
      fx: "5",
      name: "Kịch bản chia sẻ",
    });
    expect(parsedInit.hasRouteParams).toBe(true);
    expect(parsedInit.scope).toBe("COMPANY");
    expect(parsedInit.companyTicker).toBe("FPT");
    expect(parsedInit.shocks).toEqual({
      revenuePct: -15,
      grossMarginPp: -2,
      interestRateBps: 200,
      dsoShockDays: 15,
      dioShockDays: 10,
      fxDepreciationPct: 5,
    });

    const shareUrl = buildStressShareUrl("https://app.finintel.vn", {
      scope: "COMPANY",
      companyTicker: "FPT",
      watchlistTickers: [],
      shocks: parsedInit.shocks,
      scenarioName: "Kịch bản chia sẻ",
    });
    expect(shareUrl).toContain("https://app.finintel.vn/stress-test?");
    expect(shareUrl).toContain("scope=COMPANY");
    expect(shareUrl).toContain("tickers=FPT");
    expect(shareUrl).toContain("rev=-15");
    expect(shareUrl).toContain("gm=-2");
    expect(shareUrl).toContain("rate=200");
    expect(shareUrl).toContain("dso=15");
    expect(shareUrl).toContain("dio=10");
    expect(shareUrl).toContain("fx=5");

    const issuersCsv = buildStressIssuersCsv(makeStressResponse().top_stressed_issuers);
    expect(issuersCsv).toContain("HPG");
    expect(issuersCsv).toContain("CTCP Tập đoàn Hòa Phát");

    const sentBodies: Record<string, unknown>[] = [];
    global.fetch = jest.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.includes("/api/v1/stress-test")) {
        sentBodies.push(JSON.parse(String(init?.body ?? "{}")) as Record<string, unknown>);
        return Promise.resolve(
          new Response(JSON.stringify(makeStressResponse()), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          }),
        );
      }
      return Promise.resolve(new Response(JSON.stringify({}), { status: 200 }));
    }) as unknown as typeof fetch;

    const shareSpy = jest
      .spyOn(Share, "share")
      .mockResolvedValue({ action: Share.sharedAction, activityType: undefined });

    const screen = await renderWithProviders(
      <StressTestScreen
        initialRouteParams={{
          scope: "COMPANY",
          tickers: "FPT",
          rev: "-15",
          gm: "-2",
          rate: "200",
          dso: "15",
          dio: "10",
          fx: "5",
          name: "Kịch bản chia sẻ",
        }}
      />,
    );

    await screen.findByTestId("s20-stress-summary");
    expect(sentBodies[0]).toMatchObject({
      scenario_name: "Kịch bản chia sẻ",
      revenue_shock_pct: -0.15,
      gross_margin_shock_pp: -0.02,
      interest_rate_shock_bps: 200,
      dso_shock_days: 15,
      dio_shock_days: 10,
      fx_depreciation_pct: 0.05,
      tickers: ["FPT"],
    });
    expect(screen.getByTestId("s20-pin-scenario-a-btn")).toBeTruthy();

    await fireEvent.press(screen.getByTestId("s20-share-url-btn"));
    await waitFor(() => {
      expect(shareSpy).toHaveBeenCalledWith(
        expect.objectContaining({
          message: expect.stringContaining("https://app.finintel.vn/stress-test?"),
        }),
      );
    });

    await fireEvent.press(screen.getByTestId("s20-export-csv-btn"));
    await waitFor(() => {
      expect(FileSystem.writeAsStringAsync).toHaveBeenCalledWith(
        expect.stringContaining("finintel-stress-test.csv"),
        expect.stringContaining("HPG"),
        expect.any(Object),
      );
      expect(Sharing.shareAsync).toHaveBeenCalled();
    });
  });
});
