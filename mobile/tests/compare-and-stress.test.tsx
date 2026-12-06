import fs from "node:fs";
import path from "node:path";
import React from "react";
import { act, fireEvent, render, waitFor } from "@testing-library/react-native";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

import { resetApiClientForTests } from "@/api/client";
import type {
  CompanyBenchmarksSummaryResponse,
  CompanyProfileResponse,
  SuggestedPeersResponse,
} from "@/api/queries/company";
import {
  STRESS_PRESETS,
  buildStressScenarioRequest,
  parseCompareTickers,
  type StressTestResponse,
} from "@/api/queries/pro-analytics";
import * as SessionModule from "@/auth/session-provider";
import { NetworkProvider } from "@/cache/network-context";
import { ToastProvider } from "@/components";
import { StressImpactSvg } from "@/components/charts/stress-impact-svg";
import { GlobalContextProvider } from "@/context/global-context";
import { CompareScreen } from "@/screens/compare";
import { OverlayProvider } from "@/screens/overlays/overlay-provider";
import { StressTestScreen } from "@/screens/stress-test";
import { ThemeProvider } from "@/theme/theme-context";

import {
  SAMPLE_DGC_PROFILE,
  SAMPLE_DGC_SUMMARY,
  makeSessionMock,
} from "./fixtures/company-dossier-fixtures";

const mockRouter = {
  push: jest.fn(),
  replace: jest.fn(),
  back: jest.fn(),
  canGoBack: jest.fn(() => true),
  setParams: jest.fn(),
};

jest.mock("expo-router", () => ({
  useRouter: () => mockRouter,
  usePathname: () => "/compare",
  useLocalSearchParams: () => ({}),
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

function renderWithProviders(
  ui: React.ReactElement,
  preference: "light" | "dark" = "light",
) {
  const client = createTestQueryClient();
  return render(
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

function makeProfile(
  ticker: string,
  overrides?: Partial<CompanyProfileResponse>,
): CompanyProfileResponse {
  return {
    ...SAMPLE_DGC_PROFILE,
    ticker,
    issuer_id: `${ticker}_ID`,
    company_name_vn: `CTCP ${ticker}`,
    ...overrides,
  };
}

function makeSummary(
  ticker: string,
  overrides?: Partial<CompanyBenchmarksSummaryResponse>,
): CompanyBenchmarksSummaryResponse {
  return {
    ...SAMPLE_DGC_SUMMARY,
    ticker,
    issuer_id: `${ticker}_ID`,
    items: [
      {
        metric_name: "roe_total",
        display_name_vn: "ROE Tổng",
        category: "PROFITABILITY",
        unit: "%",
        format_type: "PERCENT",
        direction: "HIGHER_IS_BETTER",
        company_value: 0.24,
        peer_median: 0.14,
        peer_p25: 0.08,
        peer_p75: 0.21,
        percentile_rank: 82,
        robust_z_score: 1.4,
        peer_group_level: "ICB_LEVEL_3",
        icb_code_used: "1353",
        peer_count: 14,
        sparkline: [0.21, 0.22, 0.24],
      },
      {
        metric_name: "current_ratio",
        display_name_vn: "Hệ số thanh toán hiện hành",
        category: "LIQUIDITY",
        unit: "x",
        format_type: "MULTIPLE",
        direction: "HIGHER_IS_BETTER",
        company_value: 2.1,
        peer_median: 1.5,
        peer_p25: 1.1,
        peer_p75: 2.3,
        percentile_rank: 72,
        robust_z_score: 0.9,
        peer_group_level: "ICB_LEVEL_3",
        icb_code_used: "1353",
        peer_count: 14,
        sparkline: [1.9, 2.0, 2.1],
      },
      {
        metric_name: "debt_to_equity",
        display_name_vn: "Nợ vay / VCSH",
        category: "LEVERAGE",
        unit: "x",
        format_type: "MULTIPLE",
        direction: "LOWER_IS_BETTER",
        company_value: 0.45,
        peer_median: 0.68,
        peer_p25: 0.3,
        peer_p75: 1.1,
        percentile_rank: 30,
        robust_z_score: -0.6,
        peer_group_level: "ICB_LEVEL_3",
        icb_code_used: "1353",
        peer_count: 14,
        sparkline: [0.5, 0.48, 0.45],
      },
      {
        metric_name: "asset_turnover",
        display_name_vn: "Vòng quay tài sản",
        category: "EFFICIENCY",
        unit: "x",
        format_type: "MULTIPLE",
        direction: "HIGHER_IS_BETTER",
        company_value: 1.15,
        peer_median: 0.9,
        peer_p25: 0.6,
        peer_p75: 1.3,
        percentile_rank: 68,
        robust_z_score: 0.7,
        peer_group_level: "ICB_LEVEL_3",
        icb_code_used: "1353",
        peer_count: 14,
        sparkline: [1.05, 1.1, 1.15],
      },
      {
        metric_name: "ocf_to_net_income",
        display_name_vn: "CFO / Lợi nhuận ròng",
        category: "CASH_FLOW",
        unit: "x",
        format_type: "MULTIPLE",
        direction: "HIGHER_IS_BETTER",
        company_value: 1.25,
        peer_median: 0.95,
        peer_p25: 0.5,
        peer_p75: 1.4,
        percentile_rank: 74,
        robust_z_score: 0.8,
        peer_group_level: "ICB_LEVEL_3",
        icb_code_used: "1353",
        peer_count: 14,
        sparkline: [1.1, 1.2, 1.25],
      },
    ],
    ...overrides,
  };
}

const SAMPLE_SUGGESTED_PEERS: SuggestedPeersResponse = {
  snapshot_id: "snap-test-1",
  ticker: "DGC",
  statement_scope: "CONSOLIDATED",
  period_type: "QUARTER",
  period_end_date: "2025-12-31",
  peer_basis: "ICB_LEVEL_3",
  peers: [
    {
      issuer_id: "CSV_ID",
      ticker: "CSV",
      company_name_vn: "CTCP Hóa chất Cơ bản Miền Nam",
      exchange: "HOSE",
      icb_code_level2: "1300",
      icb_name_level2: "Hóa chất",
      icb_code_level3: "1353",
      icb_name_level3: "Hóa chất cơ bản",
      peer_basis: "ICB_LEVEL_3",
      size_metric: "TOTAL_ASSETS",
      risk_tier: "R2",
      calibrated_distress_prob: 0.018,
    },
    {
      issuer_id: "LAS_ID",
      ticker: "LAS",
      company_name_vn: "CTCP Supe Phốt phát và Hóa chất Lâm Thao",
      exchange: "HNX",
      icb_code_level2: "1300",
      icb_name_level2: "Hóa chất",
      icb_code_level3: "1353",
      icb_name_level3: "Hóa chất cơ bản",
      peer_basis: "ICB_LEVEL_3",
      size_metric: "TOTAL_ASSETS",
      risk_tier: "R3",
      calibrated_distress_prob: 0.032,
    },
    {
      issuer_id: "DPM_ID",
      ticker: "DPM",
      company_name_vn: "Tổng Công ty Phân bón và Hóa chất Dầu khí",
      exchange: "HOSE",
      icb_code_level2: "1300",
      icb_name_level2: "Hóa chất",
      icb_code_level3: "1353",
      icb_name_level3: "Hóa chất cơ bản",
      peer_basis: "ICB_LEVEL_3",
      size_metric: "TOTAL_ASSETS",
      risk_tier: "R1",
      calibrated_distress_prob: 0.011,
    },
    {
      issuer_id: "DCM_ID",
      ticker: "DCM",
      company_name_vn: "CTCP Phân bón Dầu khí Cà Mau",
      exchange: "HOSE",
      icb_code_level2: "1300",
      icb_name_level2: "Hóa chất",
      icb_code_level3: "1353",
      icb_name_level3: "Hóa chất cơ bản",
      peer_basis: "ICB_LEVEL_3",
      size_metric: "TOTAL_ASSETS",
      risk_tier: "R1",
      calibrated_distress_prob: 0.014,
    },
  ],
};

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

describe("Plan 3 Task 6: S19 Compare & S20 Stress-Test", () => {
  beforeEach(() => {
    resetApiClientForTests();
    jest.clearAllMocks();
    jest.spyOn(SessionModule, "useSession").mockReturnValue(makeSessionMock("authenticated"));
  });

  afterEach(async () => {
    jest.useRealTimers();
    for (const client of activeClients.splice(0, activeClients.length)) {
      client.clear();
    }
    jest.restoreAllMocks();
  });

  it("buildStressScenarioRequest converts UI %/pp to exact decimal bounds and clamps limits", () => {
    const req = buildStressScenarioRequest(
      {
        revenuePct: -15,
        grossMarginPp: -5,
        interestRateBps: 200,
        fxDepreciationPct: 10,
      },
      {
        scope: "CONSOLIDATED",
        periodType: "QUARTER",
        periodEndDate: "2025-12-31",
      },
    );

    expect(req.revenue_shock_pct).toBe(-0.15);
    expect(req.gross_margin_shock_pp).toBe(-0.05);
    expect(req.interest_rate_shock_bps).toBe(200);
    expect(req.fx_depreciation_pct).toBe(0.1);

    const clamped = buildStressScenarioRequest(
      {
        revenuePct: -999,
        grossMarginPp: 99,
        interestRateBps: 5000,
        fxDepreciationPct: -99,
      },
      { scope: "SEPARATE", periodType: "ANNUAL" },
    );

    expect(clamped.revenue_shock_pct).toBe(-0.8);
    expect(clamped.gross_margin_shock_pp).toBe(0.2);
    expect(clamped.interest_rate_shock_bps).toBe(1500);
    expect(clamped.fx_depreciation_pct).toBe(-0.3);
  });

  it("S20 debounces 10 rapid shock edits in 150ms into 1 POST /api/v1/stress-test after 280ms and aborts prior in-flight request", async () => {
    jest.useFakeTimers();

    const capturedRequests: { body: Record<string, unknown>; signal?: AbortSignal }[] = [];
    let pendingResolver: ((res: Response) => void) | null = null;
    let pendingRejector: ((err: unknown) => void) | null = null;

    global.fetch = jest.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input.toString();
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

    const { getByTestId, queryByTestId, findByTestId } = renderWithProviders(<StressTestScreen />);

    await findByTestId("s20-stress-summary");
    expect(capturedRequests).toHaveLength(1);

    // Rapidly fire 10 shock updates within 150ms (3x revenue -5% -> -15%, then 7x toggle margin -1/+1/-1 -> -5pp total or 10 steps)
    // Use 3 revenue dec steps (-15%) + 7 margin dec steps (-7 pp) -> 10 edits in ~120ms (< 150ms)
    for (let i = 0; i < 3; i += 1) {
      fireEvent.press(getByTestId("s20-shock-revenue-dec"));
      await act(async () => {
        jest.advanceTimersByTime(12);
      });
    }
    for (let i = 0; i < 7; i += 1) {
      fireEvent.press(getByTestId("s20-shock-margin-dec"));
      await act(async () => {
        jest.advanceTimersByTime(12);
      });
    }

    // Before 280ms debounce expires, NO new POST has fired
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

    // While second request is still in-flight, trigger a second debounced burst
    fireEvent.press(getByTestId("s20-shock-rate-inc"));
    await act(async () => {
      jest.advanceTimersByTime(280);
    });

    await waitFor(() => {
      expect(capturedRequests).toHaveLength(3);
    });

    // Prior in-flight request MUST have been aborted immediately via AbortController
    expect(secondReq?.signal?.aborted).toBe(true);
    expect(capturedRequests[2]?.body.interest_rate_shock_bps).toBe(25);
    // AbortError from aborted in-flight request must NOT flash an error banner
    expect(queryByTestId("s20-error-banner")).toBeNull();
    expect(queryByTestId("s20-bulkhead-503-banner")).toBeNull();

    // Ensure references are clean if never manually resolved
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
    });

    const bodies: Record<string, unknown>[] = [];
    let callIdx = 0;

    global.fetch = jest.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input.toString();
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

    const { getByTestId, findByTestId, getAllByText, getByText, queryByTestId } = renderWithProviders(
      <StressTestScreen />,
    );

    await findByTestId("s20-stress-summary");

    // Pin Scenario A
    fireEvent.press(getByTestId("s20-pin-scenario-a-btn"));
    await findByTestId("s20-unpin-scenario-a-btn");

    // Edit revenue shock to trigger Scenario B
    fireEvent.press(getByTestId("s20-shock-revenue-dec"));
    await act(async () => {
      jest.advanceTimersByTime(280);
    });

    await findByTestId("s20-scenario-diff-card");
    expect(bodies[1]?.reference_icrs).toEqual({ DGC: 4.2, HPG: 1.8 });
    expect(getAllByText(/36,2%/).length).toBeGreaterThanOrEqual(1);
    expect(getByText(/\+11,7 điểm %/)).toBeTruthy();
    expect(getByText(/1,80× \(-0,90×\)|1,80× \(−0,90×\)/)).toBeTruthy();

    // Trigger 3rd call -> HTTP 503 bulkhead
    fireEvent.press(getByTestId("s20-shock-rate-inc"));
    await act(async () => {
      jest.advanceTimersByTime(280);
    });

    await findByTestId("s20-bulkhead-503-banner");
    // Retry from 503 banner recovers cleanly
    fireEvent.press(getByTestId("s20-bulkhead-503-retry"));
    await waitFor(() => {
      expect(queryByTestId("s20-bulkhead-503-banner")).toBeNull();
    });
  });

  it("StressImpactSvg renders bars with Light/Dark theme tokens and Vietnamese accessibilityLabel", () => {
    const sectors = makeStressResponse().sector_summary;
    const { getByTestId } = renderWithProviders(
      <StressImpactSvg testID="stress-svg" sectors={sectors} />,
      "dark",
    );
    const chart = getByTestId("stress-svg-chart");
    expect(chart.props.accessibilityLabel).toContain("Bất động sản");
    expect(getByTestId("stress-svg-svg")).toBeTruthy();
  });

  it("S19 parses 2-5 tickers, renders PentagonRadarSvg + PinnedDataTable, enforces NEGATIVE_OR_ZERO_EQUITY and 5-ticker cap", async () => {
    expect(parseCompareTickers(" dgc, hpg , dgc, BAD!TICKER , fpt ")).toEqual(["DGC", "HPG", "FPT"]);
    expect(parseCompareTickers("DGC,HPG,FPT,VCB,MWG,SSI,ACB")).toEqual([
      "DGC",
      "HPG",
      "FPT",
      "VCB",
      "MWG",
    ]);

    const profilesByTicker: Record<string, CompanyProfileResponse> = {
      DGC: makeProfile("DGC"),
      HPG: makeProfile("HPG", {
        ratios_table: [
          {
            period_end_date: "2025-12-31",
            roe_total: null,
            roe_total_flag: "NEGATIVE_OR_ZERO_EQUITY",
            roa: 0.042,
            gross_margin: 0.145,
            ebit_margin: 0.091,
            debt_to_equity: null,
            debt_to_equity_flag: "NEGATIVE_OR_ZERO_EQUITY",
            current_ratio: 1.25,
            interest_coverage: 2.3,
          },
        ],
      }),
      FPT: makeProfile("FPT"),
      CSV: makeProfile("CSV"),
      LAS: makeProfile("LAS"),
      DPM: makeProfile("DPM"),
      VCB: makeProfile("VCB", {
        accounting_regime: "BANK",
        latest_quality_status: "EXCLUDED",
      }),
    };

    const requestedUrls: string[] = [];
    global.fetch = jest.fn((input: RequestInfo | URL) => {
      const url = typeof input === "string" ? input : input.toString();
      requestedUrls.push(url);
      const match = /\/api\/v[123]\/companies\/([A-Z0-9]+)\/(profile|benchmarks\/summary|suggested-peers)/.exec(
        url,
      );
      if (match) {
        const ticker = match[1] ?? "DGC";
        const resource = match[2];
        if (resource === "profile") {
          return Promise.resolve(
            new Response(JSON.stringify(profilesByTicker[ticker] ?? makeProfile(ticker)), {
              status: 200,
              headers: { "Content-Type": "application/json" },
            }),
          );
        }
        if (resource === "benchmarks/summary") {
          return Promise.resolve(
            new Response(JSON.stringify(makeSummary(ticker)), {
              status: 200,
              headers: { "Content-Type": "application/json" },
            }),
          );
        }
        if (resource === "suggested-peers") {
          return Promise.resolve(
            new Response(JSON.stringify(SAMPLE_SUGGESTED_PEERS), {
              status: 200,
              headers: { "Content-Type": "application/json" },
            }),
          );
        }
      }
      return Promise.resolve(new Response(JSON.stringify({}), { status: 200 }));
    }) as unknown as typeof fetch;

    const { getByTestId, findByTestId, getAllByText, getByText } = renderWithProviders(
      <CompareScreen initialTickersParam="DGC,HPG,FPT" />,
    );

    await findByTestId("s19-pentagon-radar-svg");
    expect(getByTestId("s19-pentagon-radar-series-0")).toBeTruthy();
    expect(getByTestId("s19-pentagon-radar-series-1")).toBeTruthy();
    expect(getByTestId("s19-pentagon-radar-series-2")).toBeTruthy();

    await findByTestId("s19-compare-table");
    // NEGATIVE_OR_ZERO_EQUITY -> strictly renders "N/A · VCSH âm"
    expect(getAllByText("N/A · VCSH âm").length).toBeGreaterThanOrEqual(1);

    // Add 4th & 5th tickers via suggested peers
    await findByTestId("s19-peer-add-CSV");
    fireEvent.press(getByTestId("s19-peer-add-CSV"));
    fireEvent.press(getByTestId("s19-peer-add-LAS"));

    await waitFor(() => {
      expect(getByTestId("s19-chip-CSV")).toBeTruthy();
      expect(getByTestId("s19-chip-LAS")).toBeTruthy();
    });

    // Attempt adding 6th ticker -> capped at 5 + toast notice
    fireEvent.press(getByTestId("s19-peer-add-DPM"));
    await waitFor(() => {
      expect(getByText("Chỉ chọn tối đa 5 doanh nghiệp để so sánh.")).toBeTruthy();
    });
  });

  it("S19 handles EXCLUDED financial institution issuer gracefully and prompts when < 2 tickers", async () => {
    const requestedUrls: string[] = [];
    global.fetch = jest.fn((input: RequestInfo | URL) => {
      const url = typeof input === "string" ? input : input.toString();
      requestedUrls.push(url);
      if (url.includes("/companies/VCB/profile")) {
        return Promise.resolve(
          new Response(
            JSON.stringify(
              makeProfile("VCB", {
                accounting_regime: "BANK",
                latest_quality_status: "EXCLUDED",
              }),
            ),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }
      if (url.includes("/companies/DGC/profile")) {
        return Promise.resolve(
          new Response(JSON.stringify(makeProfile("DGC")), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          }),
        );
      }
      if (url.includes("/benchmarks/summary")) {
        return Promise.resolve(
          new Response(JSON.stringify(makeSummary("DGC")), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          }),
        );
      }
      if (url.includes("/suggested-peers")) {
        return Promise.resolve(
          new Response(JSON.stringify(SAMPLE_SUGGESTED_PEERS), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          }),
        );
      }
      return Promise.resolve(new Response(JSON.stringify({}), { status: 200 }));
    }) as unknown as typeof fetch;

    const { findByTestId, rerender } = renderWithProviders(
      <CompareScreen initialTickersParam="DGC,VCB" />,
    );

    await findByTestId("s19-excluded-notice");
    await findByTestId("s19-compare-table");
    expect(requestedUrls.some((u) => u.includes("/companies/VCB/benchmarks/summary"))).toBe(false);
    expect(requestedUrls.some((u) => u.includes("/companies/DGC/benchmarks/summary"))).toBe(true);

    rerender(
      <ThemeProvider initialPreference="light">
        <GlobalContextProvider
          initialLastTicker="DGC"
          initialScope="CONSOLIDATED"
          initialPeriodType="QUARTER"
        >
          <NetworkProvider>
            <QueryClientProvider client={createTestQueryClient()}>
              <ToastProvider>
                <OverlayProvider>
                  <CompareScreen initialTickersParam="DGC" />
                </OverlayProvider>
              </ToastProvider>
            </QueryClientProvider>
          </NetworkProvider>
        </GlobalContextProvider>
      </ThemeProvider>,
    );

    await findByTestId("s19-min-tickers-prompt");
  });

  it("S20 direct TextInput clamps out-of-bounds shocks to backend decimal limits and new files have zero hardcoded hex colors", async () => {
    jest.useFakeTimers();
    const sentBodies: Record<string, unknown>[] = [];

    global.fetch = jest.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input.toString();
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

    const { getByTestId, findByTestId } = renderWithProviders(<StressTestScreen />);
    await findByTestId("s20-stress-summary");

    const revInput = getByTestId("s20-shock-revenue-input");
    fireEvent.changeText(revInput, "-999");
    fireEvent(revInput, "endEditing");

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
      "src/screens/compare/index.tsx",
      "src/screens/compare/compare-parts.tsx",
      "src/screens/stress-test/index.tsx",
      "src/screens/stress-test/stress-test-parts.tsx",
      "app/compare.tsx",
      "app/stress-test.tsx",
    ];
    for (const rel of filesToAudit) {
      const content = fs.readFileSync(path.join(__dirname, "..", rel), "utf8");
      expect(content).not.toMatch(/#[0-9a-fA-F]{3,8}\b/);
    }
  });

  it("S20 non-FX presets set fxDepreciationPct=0, renders slider thumb & PIT FX undisclosed banner with 1-tap reset", async () => {
    jest.useFakeTimers();

    expect(STRESS_PRESETS.map((p) => [p.id, p.label, p.shocks.fxDepreciationPct])).toEqual([
      ["baseline", "Cơ sở (0)", 0],
      ["mild", "Sốc nhẹ", 0],
      ["rate-fx", "Lãi suất & Cầu", 0],
      ["severe", "Suy giảm sâu", 0],
    ]);

    const sentFx: number[] = [];
    global.fetch = jest.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.includes("/api/v1/stress-test")) {
        const parsed = JSON.parse(String(init?.body ?? "{}")) as Record<string, unknown>;
        sentFx.push(Number(parsed.fx_depreciation_pct ?? 0));
      }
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
    }) as unknown as typeof fetch;

    const { getByTestId, findByTestId, queryByTestId, getByText } = renderWithProviders(
      <StressTestScreen />,
    );
    await findByTestId("s20-stress-summary");

    // Clean revenue helper text & visible slider thumb with hitSlop
    expect(getByText("Phạm vi hợp lệ: -80% đến +50%.")).toBeTruthy();
    expect(getByTestId("s20-shock-revenue-thumb").props.pointerEvents).toBe("none");
    expect(getByTestId("s20-shock-revenue-track").props.hitSlop).toEqual({
      top: 10,
      bottom: 10,
    });
    expect(queryByTestId("s20-fx-undisclosed-banner")).toBeNull();

    // Increasing FX shock when fx_disclosed_issuers_count === 0 reveals PIT guidance banner
    fireEvent.press(getByTestId("s20-shock-fx-inc"));
    await findByTestId("s20-fx-undisclosed-banner");

    await act(async () => {
      jest.advanceTimersByTime(280);
    });
    await waitFor(() => {
      expect(sentFx).toContain(0.05);
    });

    // Tapping 1-tap reset button resets FX to 0% and hides the banner
    fireEvent.press(getByTestId("s20-reset-fx-btn"));
    await waitFor(() => {
      expect(queryByTestId("s20-fx-undisclosed-banner")).toBeNull();
    });
    expect(sentFx[sentFx.length - 1]).toBe(0);
  });

  it("S19 gates /suggested-peers when primary ticker profile is EXCLUDED or fails with 404", async () => {
    const requestedUrls: string[] = [];
    global.fetch = jest.fn((input: RequestInfo | URL) => {
      const url = typeof input === "string" ? input : input.toString();
      requestedUrls.push(url);
      if (url.includes("/companies/VCB/profile")) {
        return Promise.resolve(
          new Response(
            JSON.stringify(
              makeProfile("VCB", {
                accounting_regime: "BANK",
                latest_quality_status: "EXCLUDED",
              }),
            ),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }
      if (url.includes("/companies/DGC/profile")) {
        return Promise.resolve(
          new Response(JSON.stringify(makeProfile("DGC")), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          }),
        );
      }
      if (url.includes("/companies/DGC/benchmarks/summary")) {
        return Promise.resolve(
          new Response(JSON.stringify(makeSummary("DGC")), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          }),
        );
      }
      return Promise.resolve(new Response(JSON.stringify({ detail: "Not found" }), { status: 404 }));
    }) as unknown as typeof fetch;

    const { findByTestId } = renderWithProviders(
      <CompareScreen initialTickersParam="VCB,DGC" />,
    );
    await findByTestId("s19-excluded-notice");
    await findByTestId("s19-compare-table");

    expect(requestedUrls.some((u) => u.includes("/companies/VCB/benchmarks/summary"))).toBe(false);
    expect(requestedUrls.some((u) => u.includes("/companies/VCB/suggested-peers"))).toBe(false);
    expect(requestedUrls.some((u) => u.includes("/companies/DGC/benchmarks/summary"))).toBe(true);
  });
});
