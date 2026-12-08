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
import { parseCompareTickers } from "@/api/queries/pro-analytics";
import * as SessionModule from "@/auth/session-provider";
import { NetworkProvider } from "@/cache/network-context";
import { ToastProvider } from "@/components";
import { GlobalContextProvider } from "@/context/global-context";
import { CompareScreen } from "@/screens/compare";
import { OverlayProvider } from "@/screens/overlays/overlay-provider";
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

describe("Plan 3 Task 6: S19 Compare Issuers", () => {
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

    const { getByTestId, findByTestId, getAllByText, getByText } = await renderWithProviders(
      <CompareScreen initialTickersParam="DGC,HPG,FPT" />,
    );

    // Default chart tab: 12-period trend chart with 8 selectable metric pills & tap-period HUD
    await findByTestId("s19-trend-chart-svg");
    expect(getByTestId("s19-trend-chart-hud")).toBeTruthy();
    await fireEvent.press(getByTestId("s19-trend-chart-metric-roe_total"));
    await fireEvent.press(getByTestId("s19-trend-chart-period-0"));

    // Switch to 5-Pillar horizontal grouped bar chart
    await fireEvent.press(getByTestId("s19-chart-tab-pillars"));
    await findByTestId("s19-pillars-chart-svg");
    expect(getByTestId("s19-pillars-chart-median-line")).toBeTruthy();

    // Switch to Radar tab and verify PentagonRadarSvg series
    await fireEvent.press(getByTestId("s19-chart-tab-radar"));
    await findByTestId("s19-pentagon-radar-svg");
    expect(getByTestId("s19-pentagon-radar-series-0")).toBeTruthy();
    expect(getByTestId("s19-pentagon-radar-series-1")).toBeTruthy();
    expect(getByTestId("s19-pentagon-radar-series-2")).toBeTruthy();

    await findByTestId("s19-compare-table");
    // NEGATIVE_OR_ZERO_EQUITY -> strictly renders "N/A · VCSH âm"
    expect(getAllByText("N/A · VCSH âm").length).toBeGreaterThanOrEqual(1);

    // Toggle [Giá trị | Phân vị %] mode & tap row to open Sparkline + Peer context ContinuitySheet
    await fireEvent.press(getByTestId("s19-matrix-mode-percentile"));
    expect(getAllByText("82%").length).toBeGreaterThanOrEqual(1);
    await fireEvent.press(getByTestId("s19-matrix-mode-value"));
    await fireEvent.press(getByTestId("s19-cat-quant"));
    expect(getByTestId("s19-row-altman_em_score")).toBeTruthy();
    await fireEvent.press(getByTestId("s19-cat-all"));
    await fireEvent.press(getByTestId("s19-row-roe_total"));
    await findByTestId("s19-detail-card-DGC");
    expect(getByTestId("s19-detail-spark-DGC")).toBeTruthy();

    // Add 4th & 5th tickers via suggested peers
    await findByTestId("s19-peer-add-CSV");
    await fireEvent.press(getByTestId("s19-peer-add-CSV"));
    await fireEvent.press(getByTestId("s19-peer-add-LAS"));

    await waitFor(() => {
      expect(getByTestId("s19-chip-CSV")).toBeTruthy();
      expect(getByTestId("s19-chip-LAS")).toBeTruthy();
    });

    // Attempt adding 6th ticker -> capped at 5 + toast notice
    await fireEvent.press(getByTestId("s19-peer-add-DPM"));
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

    const { findByTestId, rerender } = await renderWithProviders(
      <CompareScreen initialTickersParam="DGC,VCB" />,
    );

    await findByTestId("s19-excluded-notice");
    await findByTestId("s19-compare-table");
    expect(requestedUrls.some((u) => u.includes("/companies/VCB/benchmarks/summary"))).toBe(false);
    expect(requestedUrls.some((u) => u.includes("/companies/DGC/benchmarks/summary"))).toBe(true);

    await rerender(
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

    const { findByTestId } = await renderWithProviders(
      <CompareScreen initialTickersParam="VCB,DGC" />,
    );
    await findByTestId("s19-excluded-notice");
    await findByTestId("s19-compare-table");

    expect(requestedUrls.some((u) => u.includes("/companies/VCB/benchmarks/summary"))).toBe(false);
    expect(requestedUrls.some((u) => u.includes("/companies/VCB/suggested-peers"))).toBe(false);
    expect(requestedUrls.some((u) => u.includes("/companies/DGC/benchmarks/summary"))).toBe(true);
  });

  it("S19 debounces tickerInput by 200ms before issuing /api/v1/issuers?q=", async () => {
    jest.useFakeTimers();
    const searchUrls: string[] = [];
    global.fetch = jest.fn((input: RequestInfo | URL) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.includes("/api/v1/issuers")) {
        searchUrls.push(url);
        return Promise.resolve(
          new Response(JSON.stringify({ items: [] }), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          }),
        );
      }
      return Promise.resolve(
        new Response(JSON.stringify({}), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        }),
      );
    }) as unknown as typeof fetch;

    const { getByTestId } = await renderWithProviders(<CompareScreen initialTickersParam="" />);
    const input = getByTestId("s19-add-ticker-input");
    await fireEvent.changeText(input, "F");
    await fireEvent.changeText(input, "FP");
    await fireEvent.changeText(input, "FPT");

    await act(async () => {
      jest.advanceTimersByTime(150);
    });
    expect(searchUrls).toHaveLength(0);

    await act(async () => {
      jest.advanceTimersByTime(60);
    });

    await waitFor(() => {
      expect(searchUrls).toHaveLength(1);
    });
    expect(searchUrls[0]).toContain("q=FPT");
  });

  it("S19 supports 1-tap quick compare starter and 1-tap 4-peer autofill", async () => {
    global.fetch = jest.fn((input: RequestInfo | URL) => {
      const url = typeof input === "string" ? input : input.toString();
      const match = /\/api\/v[123]\/companies\/([A-Z0-9]+)\/(profile|benchmarks\/summary|suggested-peers)/.exec(url);
      if (match) {
        const ticker = match[1] ?? "DGC";
        const resource = match[2];
        if (resource === "profile") {
          return Promise.resolve(
            new Response(JSON.stringify(makeProfile(ticker)), { status: 200, headers: { "Content-Type": "application/json" } }),
          );
        }
        if (resource === "benchmarks/summary") {
          return Promise.resolve(
            new Response(JSON.stringify(makeSummary(ticker)), { status: 200, headers: { "Content-Type": "application/json" } }),
          );
        }
        if (resource === "suggested-peers") {
          return Promise.resolve(
            new Response(JSON.stringify(SAMPLE_SUGGESTED_PEERS), { status: 200, headers: { "Content-Type": "application/json" } }),
          );
        }
      }
      return Promise.resolve(new Response(JSON.stringify({}), { status: 200 }));
    }) as unknown as typeof fetch;

    const { getByTestId, findByTestId } = await renderWithProviders(<CompareScreen initialTickersParam="" />);
    await findByTestId("s19-min-tickers-prompt");
    await fireEvent.press(getByTestId("s19-quick-compare-btn"));

    await waitFor(() => {
      expect(getByTestId("s19-chip-HPG")).toBeTruthy();
      expect(getByTestId("s19-chip-FPT")).toBeTruthy();
      expect(getByTestId("s19-chip-VNM")).toBeTruthy();
    });

    await findByTestId("s19-autofill-peers-btn");
    await fireEvent.press(getByTestId("s19-autofill-peers-btn"));
    await waitFor(() => {
      expect(getByTestId("s19-chip-CSV")).toBeTruthy();
      expect(getByTestId("s19-chip-DCM")).toBeTruthy();
    });
  });

  it("S19 compare modules and new SVG charts contain zero hardcoded hex colors", () => {
    const filesToAudit = [
      "src/screens/compare/index.tsx",
      "src/screens/compare/compare-parts.tsx",
      "app/compare.tsx",
      "src/components/charts/pentagon-radar-svg.tsx",
      "src/components/charts/compare-trend-svg.tsx",
      "src/components/charts/compare-pillars-bar-svg.tsx",
    ];
    for (const rel of filesToAudit) {
      const content = fs.readFileSync(path.join(__dirname, "..", rel), "utf8");
      expect(content).not.toMatch(/#[0-9a-fA-F]{3,8}\b/);
    }
  });
});
