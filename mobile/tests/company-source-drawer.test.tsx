import fs from "node:fs";
import path from "node:path";
import React from "react";
import { AccessibilityInfo, Dimensions, Text } from "react-native";
import { act, fireEvent, render, waitFor, within } from "@testing-library/react-native";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

import { PIN_SNAPSHOT_HEADER_NAME } from "@/api/config";
import { resetApiClientForTests, setPinnedSnapshotId } from "@/api/client";
import * as SessionModule from "@/auth/session-provider";
import { NetworkProvider } from "@/cache/network-context";
import { isPublicPersistableQueryKey } from "@/cache/public-cache-policy";
import { COMPLIANCE_DISCLAIMER_VI } from "@/compliance/legal";
import {
  RATIO_LINEAGE_CATALOG,
  formatAuditOpinionLabelVi,
  isCatalogRatioName,
} from "@/compliance/ratio-lineage-catalog";
import { ToastProvider } from "@/components";
import { GlobalContextProvider, useGlobalContext } from "@/context/global-context";
import { OverlayProvider } from "@/screens/overlays/overlay-provider";
import { ThemeProvider } from "@/theme/theme-context";
import type { components } from "@/types/api.generated";

import {
  buildCompanyAnomalyDriversPath,
  buildCompanyAnomalyDriversQueryKey,
  buildCompanyBenchmarksPath,
  buildCompanyBenchmarksQueryKey,
  buildCompanyBenchmarksSummaryPath,
  buildCompanyBenchmarksSummaryQueryKey,
  buildCompanyBondSignalsPath,
  buildCompanyBondSignalsQueryKey,
  buildCompanyFilingsPath,
  buildCompanyFilingsQueryKey,
  buildCompanyMarketOverlayPath,
  buildCompanyMarketOverlayQueryKey,
  buildCompanyProfilePath,
  buildCompanyProfileQueryKey,
  buildCompanyStatementsPath,
  buildCompanyStatementsQueryKey,
  buildCompanySuggestedPeersPath,
  buildCompanySuggestedPeersQueryKey,
  buildRatioLineagePath,
  buildRatioLineageQueryKey,
  fetchRatioLineage,
  selectActiveStatementPeriod,
} from "@/api/queries/company";
import { WORKSPACE_HANDOFF_QUERY_KEY } from "@/api/queries/overview";
import { CompanyDossierScreen } from "@/screens/company";
import { SourceDrawer } from "@/screens/company/source-drawer";
import CompanyDossierRoute from "../app/companies/[ticker]/index";

import {
  SAMPLE_DGC_BOND,
  SAMPLE_DGC_FILINGS,
  SAMPLE_DGC_LINEAGE_ROE,
  SAMPLE_DGC_PROFILE,
  SAMPLE_DGC_STATEMENTS,
  SAMPLE_DGC_SUMMARY,
  SAMPLE_USER,
  SAMPLE_VCB_PROFILE,
  createDgcFetchMock,
  createPendingExcludedFetchMock,
  makeJsonResponse,
  makeSessionMock,
} from "./fixtures/company-dossier-fixtures";

const mockRouter = {
  push: jest.fn(),
  replace: jest.fn(),
  back: jest.fn(),
  canGoBack: jest.fn(() => true),
  setParams: jest.fn(),
};

let mockSearchParams: Record<string, string | string[] | undefined> = {
  ticker: "DGC",
};

jest.mock("expo-router", () => ({
  useRouter: () => mockRouter,
  usePathname: () => "/companies/DGC",
  useLocalSearchParams: () => mockSearchParams,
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

function GlobalTickerObserver() {
  const { lastTicker } = useGlobalContext();
  return <Text testID="observed-last-ticker">{lastTicker}</Text>;
}

async function renderWithProviders(
  ui: React.ReactElement,
  options?: {
    initialLastTicker?: string;
    initialScope?: "CONSOLIDATED" | "SEPARATE";
    initialPeriodType?: "QUARTER" | "ANNUAL";
    initialPreference?: "light" | "dark" | "system";
  },
) {
  const client = createTestQueryClient();
  return await render(
    <ThemeProvider initialPreference={options?.initialPreference ?? "light"}>
      <GlobalContextProvider
        initialLastTicker={options?.initialLastTicker ?? "HPG"}
        initialScope={options?.initialScope ?? "CONSOLIDATED"}
        initialPeriodType={options?.initialPeriodType ?? "QUARTER"}
      >
        <NetworkProvider>
          <QueryClientProvider client={client}>
            <ToastProvider>
              <OverlayProvider>
                <GlobalTickerObserver />
                {ui}
              </OverlayProvider>
            </ToastProvider>
          </QueryClientProvider>
        </NetworkProvider>
      </GlobalContextProvider>
    </ThemeProvider>,
  );
}

describe("Ratio Lineage Catalog & Company Queries Contract", () => {
  const originalFetch = global.fetch;

  afterEach(() => {
    global.fetch = originalFetch;
  });

  it("contains all 40 exact live RATIO_LINEAGE_CATALOG keys and audit opinion aliases", () => {
    const keys = Object.keys(RATIO_LINEAGE_CATALOG);
    expect(keys.length).toBe(40);
    expect(isCatalogRatioName("roe_total")).toBe(true);
    expect(isCatalogRatioName("gross_margin")).toBe(true);
    expect(isCatalogRatioName("ocf_to_total_debt")).toBe(true);
    expect(isCatalogRatioName("core_to_ebt_ratio")).toBe(true);
    expect(isCatalogRatioName("non_core_distortion_to_assets")).toBe(true);

    expect(isCatalogRatioName("1Y PD")).toBe(false);
    expect(isCatalogRatioName("calibrated_distress_prob")).toBe(false);
    expect(isCatalogRatioName("altman_z_double_prime")).toBe(false);
    expect(isCatalogRatioName("BS_TOTAL_ASSETS")).toBe(false);
    expect(isCatalogRatioName("")).toBe(false);
    expect(isCatalogRatioName(null)).toBe(false);

    expect(formatAuditOpinionLabelVi("UNMODIFIED")).toBe("Chấp nhận toàn phần");
    expect(formatAuditOpinionLabelVi("EXCEPT_FOR")).toBe("Ý kiến ngoại trừ");
    expect(formatAuditOpinionLabelVi("NOT_APPLICABLE")).toBe("Không áp dụng kiểm toán");

    const desc = SAMPLE_DGC_STATEMENTS.periods;
    const asc = [...desc].reverse();
    expect(selectActiveStatementPeriod(desc, null)?.period_end_date).toBe("2026-03-31");
    expect(selectActiveStatementPeriod(asc, null)?.period_end_date).toBe("2026-03-31");
    expect(selectActiveStatementPeriod(desc, "2024-06-30")?.period_end_date).toBe("2024-06-30");
  });

  it("uses public 'company' query key prefix and exact live OpenAPI paths", async () => {
    const allKeys = [
      buildCompanyProfileQueryKey("DGC", "CONSOLIDATED", "TTM"),
      buildCompanyStatementsQueryKey("DGC", "INCOME_STATEMENT", "CONSOLIDATED", "QUARTER", 8),
      buildCompanyBenchmarksQueryKey("DGC", "roe_total", "CONSOLIDATED", "QUARTER", null, true, 200),
      buildCompanyBenchmarksSummaryQueryKey("DGC", "CONSOLIDATED", "QUARTER", null, null),
      buildCompanyFilingsQueryKey("DGC", "CONSOLIDATED", 50),
      buildRatioLineageQueryKey("DGC", "roe_total", "CONSOLIDATED", "QUARTER", null),
      buildCompanyBondSignalsQueryKey("DGC", "CONSOLIDATED", null),
      buildCompanyMarketOverlayQueryKey("DGC", "CONSOLIDATED", null),
      buildCompanySuggestedPeersQueryKey("DGC", "CONSOLIDATED", "QUARTER", null, 10),
      buildCompanyAnomalyDriversQueryKey("DGC", "CONSOLIDATED", "QUARTER", null, 5),
    ];

    for (const key of allKeys) {
      expect(key[0]).toBe("company");
      expect(isPublicPersistableQueryKey(key)).toBe(true);
    }
    expect(isPublicPersistableQueryKey(WORKSPACE_HANDOFF_QUERY_KEY)).toBe(false);

    expect(buildCompanyProfilePath("dgc", "CONSOLIDATED", "TTM")).toBe(
      "/api/v1/companies/DGC/profile?statement_scope=CONSOLIDATED&period_view=TTM",
    );
    expect(
      buildCompanyStatementsPath("dgc", "BALANCE_SHEET", "SEPARATE", "ANNUAL", 12),
    ).toBe(
      "/api/v2/companies/DGC/statements?statement_type=BALANCE_SHEET&statement_scope=SEPARATE&period_type=ANNUAL&periods_limit=8",
    );
    expect(
      buildCompanyStatementsPath("dgc", "BALANCE_SHEET", "SEPARATE", "ANNUAL", 4),
    ).toBe(
      "/api/v2/companies/DGC/statements?statement_type=BALANCE_SHEET&statement_scope=SEPARATE&period_type=ANNUAL&periods_limit=4",
    );
    expect(
      buildCompanyBenchmarksPath("dgc", "roe_total", "CONSOLIDATED", "QUARTER", null, true, 50),
    ).toBe(
      "/api/v1/companies/DGC/benchmarks?metric_name=roe_total&statement_scope=CONSOLIDATED&period_type=QUARTER&include_history=true&peer_limit=50",
    );
    expect(
      buildCompanyBenchmarksSummaryPath("dgc", "CONSOLIDATED", "QUARTER", null, ["roe_total", "roa"]),
    ).toBe(
      "/api/v2/companies/DGC/benchmarks/summary?statement_scope=CONSOLIDATED&period_type=QUARTER&metrics=roe_total&metrics=roa",
    );
    expect(buildCompanyFilingsPath("dgc", "CONSOLIDATED", 20)).toBe(
      "/api/v2/companies/DGC/filings?statement_scope=CONSOLIDATED&limit=20",
    );
    expect(buildRatioLineagePath("dgc", "roe_total", "CONSOLIDATED", "QUARTER", "2026-03-31")).toBe(
      "/api/v1/companies/DGC/lineage?ratio_name=roe_total&statement_scope=CONSOLIDATED&period_type=QUARTER&period_end_date=2026-03-31",
    );
    expect(buildCompanyBondSignalsPath("dgc", "CONSOLIDATED", null)).toBe(
      "/api/v3/companies/DGC/bond-signals?statement_scope=CONSOLIDATED",
    );
    expect(buildCompanyMarketOverlayPath("dgc", "CONSOLIDATED", null)).toBe(
      "/api/v2/companies/DGC/market-overlay?statement_scope=CONSOLIDATED",
    );
    expect(buildCompanySuggestedPeersPath("dgc", "CONSOLIDATED", "QUARTER", null, 8)).toBe(
      "/api/v3/companies/DGC/suggested-peers?statement_scope=CONSOLIDATED&period_type=QUARTER&limit=8",
    );
    expect(buildCompanyAnomalyDriversPath("dgc", "CONSOLIDATED", "QUARTER", null, 5)).toBe(
      "/api/v3/companies/DGC/anomaly-drivers?statement_scope=CONSOLIDATED&period_type=QUARTER&top_k=5",
    );

    const fetchSpy = jest.fn();
    global.fetch = fetchSpy as unknown as typeof fetch;
    await expect(
      fetchRatioLineage("DGC", {
        ratioName: "non_catalog_metric" as components["schemas"]["RatioLineageResponse"]["ratio_name"],
        statementScope: "CONSOLIDATED",
        periodType: "QUARTER",
      }),
    ).rejects.toThrow();
    expect(fetchSpy).not.toHaveBeenCalled();
  });
});

describe("CompanyDossierScreen & Dual-Source S15 SourceDrawer", () => {
  const originalFetch = global.fetch;

  beforeEach(() => {
    resetApiClientForTests();
    mockRouter.push.mockReset();
    mockRouter.replace.mockReset();
    mockRouter.back.mockReset();
    mockRouter.setParams.mockReset();
    mockSearchParams = { ticker: "DGC" };
    jest.spyOn(AccessibilityInfo, "isReduceMotionEnabled").mockResolvedValue(true);
    jest.spyOn(Dimensions, "get").mockReturnValue({
      width: 390,
      height: 844,
      scale: 2,
      fontScale: 1,
    });
  });

  afterEach(() => {
    for (const client of activeClients.splice(0)) {
      client.clear();
    }
    resetApiClientForTests();
    global.fetch = originalFetch;
    jest.restoreAllMocks();
  });

  it("renders DGC shell in Guest mode with 0 handoff calls, forwards periodEndDate to /lineage for roe_total, and uses 0 /lineage calls for 1Y PD, Red Flag, and EPS BCTC row", async () => {
    jest.spyOn(SessionModule, "useSession").mockReturnValue(makeSessionMock("guest"));
    const { fetchMock, lineageCalls, handoffCalls } = createDgcFetchMock();
    global.fetch = fetchMock;

    const screen = await renderWithProviders(<CompanyDossierRoute />);

    await waitFor(() => {
      expect(screen.getByTestId("s08-company-header")).toBeTruthy();
    });

    expect(screen.getByTestId("observed-last-ticker").props.children).toBe("DGC");
    expect(
      within(screen.getByTestId("s08-company-header")).getByText(
        "CTCP Tập đoàn Hóa chất Đức Giang",
      ),
    ).toBeTruthy();
    expect(screen.getByTestId("s08-risk-tier-badge")).toBeTruthy();
    expect(screen.getByText(COMPLIANCE_DISCLAIMER_VI)).toBeTruthy();
    expect(handoffCalls.length).toBe(0);
    expect(lineageCalls.length).toBe(0);

    await fireEvent.press(screen.getByTestId("s08-tear-sheet-btn"));
    expect(mockRouter.push).toHaveBeenCalledWith("/companies/DGC/tear-sheet");

    // 1. Ratio source: tapping "roe_total" KPI forwards periodEndDate=2026-03-31 & renders SHA-256
    await fireEvent.press(screen.getByTestId("s08-kpi-roe-total"));
    await waitFor(() => {
      expect(screen.getByTestId("s15-source-drawer")).toBeTruthy();
      expect(screen.getByText(/a1b2c3d4/)).toBeTruthy();
    });
    expect(lineageCalls.length).toBe(1);
    expect(lineageCalls[0]).toContain("/api/v1/companies/DGC/lineage?ratio_name=roe_total");
    expect(lineageCalls[0]).toContain("period_end_date=2026-03-31");
    const drawer = within(screen.getByTestId("s15-source-drawer"));
    expect(drawer.getAllByText(/FILING-DGC-2026Q1/).length).toBeGreaterThanOrEqual(1);
    expect(drawer.getByText(/Đã kiểm toán \(Chấp nhận toàn phần\)/)).toBeTruthy();
    expect(screen.queryByText(/IS_NET_INCOME|BS_TOTAL_EQUITY/)).toBeNull();

    await fireEvent.press(screen.getByTestId("s15-source-drawer-close-btn"));
    await waitFor(() => {
      expect(screen.queryByTestId("s15-source-drawer")).toBeNull();
    });

    // 2. Model source: tapping "1Y PD" renders direct provenance with 0 new /lineage calls
    await fireEvent.press(screen.getByTestId("s08-kpi-1ypd"));
    await waitFor(() => {
      expect(screen.getByTestId("s15-source-drawer")).toBeTruthy();
      expect(screen.getByText(/xgb_mono_platt_v2\.4/)).toBeTruthy();
    });
    expect(lineageCalls.length).toBe(1);

    await fireEvent.press(screen.getByTestId("s15-source-drawer-close-btn"));
    await waitFor(() => {
      expect(screen.queryByTestId("s15-source-drawer")).toBeNull();
    });

    // 3. Red Flag source: 0 new /lineage calls, sanitized code & localized severity label
    await fireEvent.press(screen.getByTestId("s08-red-flag-item-0"));
    await waitFor(() => {
      expect(screen.getByTestId("s15-source-drawer")).toBeTruthy();
      expect(
        within(screen.getByTestId("s15-source-drawer")).getByText(
          /Khoản phải thu tăng nhanh hơn doanh thu/,
        ),
      ).toBeTruthy();
    });
    const rfDrawer = within(screen.getByTestId("s15-source-drawer"));
    expect(rfDrawer.queryByText("MEDIUM")).toBeNull();
    expect(rfDrawer.getAllByText("Trung bình").length).toBeGreaterThanOrEqual(1);
    expect(screen.queryByText(/RF_02_AR_VS_REVENUE_DIVERGENCE/)).toBeNull();
    expect(lineageCalls.length).toBe(1);

    await fireEvent.press(screen.getByTestId("s15-source-drawer-close-btn"));
    await waitFor(() => {
      expect(screen.queryByTestId("s15-source-drawer")).toBeNull();
    });

    // 4. Statement Row source picks newest (2026-03-31) from descending periods & EPS formatting -> 0 new /lineage calls
    await fireEvent.press(screen.getByTestId("s08-tab-statements"));
    await waitFor(() => {
      expect(screen.getByTestId("s09-statements-table-row-IS_NET_REVENUE")).toBeTruthy();
    });
    expect(
      within(screen.getByTestId("s09-statements-table-row-IS_NET_REVENUE")).getByText(
        "2.850,0 tỷ",
      ),
    ).toBeTruthy();
    expect(
      within(screen.getByTestId("s09-statements-table-row-IS_EPS_BASIC_REPORTED")).getByText(
        "4.250 đ/cp",
      ),
    ).toBeTruthy();
    await fireEvent.press(screen.getByTestId("s09-statements-table-row-pin-IS_NET_REVENUE"));
    expect(screen.getByTestId("s09-statements-table-detail-modal")).toBeTruthy();
    await fireEvent.press(screen.getByTestId("s09-statements-table-detail-open-company"));
    await waitFor(() => {
      expect(screen.getByTestId("s15-source-drawer")).toBeTruthy();
      expect(screen.getByText(/Mã TT200: 10/)).toBeTruthy();
    });
    const stmtDrawer = within(screen.getByTestId("s15-source-drawer"));
    expect(stmtDrawer.getAllByText(/Q1\/2026/).length).toBeGreaterThanOrEqual(1);
    expect(stmtDrawer.getByText("2.850,0 tỷ")).toBeTruthy();
    expect(stmtDrawer.queryByText("1.100,0 tỷ")).toBeNull();
    expect(lineageCalls.length).toBe(1);
  });

  it("updates lastTicker and sends PUT /api/v3/workspace/handoff with skipSnapshotPin=true when authenticated, and fails silently on HTTP 500 or network error", async () => {
    jest
      .spyOn(SessionModule, "useSession")
      .mockReturnValue(makeSessionMock("authenticated", SAMPLE_USER));
    setPinnedSnapshotId("snap-pin-999");

    let profileSnapshotHeader: string | null = null;
    const { fetchMock, handoffCalls } = createDgcFetchMock({
      handoffMode: (attempt) => (attempt === 1 ? 500 : "reject"),
      onRequest: (url, init) => {
        if (url.includes("/api/v1/companies/DGC/profile")) {
          profileSnapshotHeader = new Headers(init?.headers).get(PIN_SNAPSHOT_HEADER_NAME);
        }
      },
    });
    global.fetch = fetchMock;

    const screen = await renderWithProviders(<CompanyDossierRoute />);

    await waitFor(() => {
      expect(screen.getByTestId("s08-company-header")).toBeTruthy();
      expect(handoffCalls.length).toBe(1);
    });

    expect(screen.getByTestId("observed-last-ticker").props.children).toBe("DGC");
    expect(profileSnapshotHeader).toBe("snap-pin-999");
    expect(handoffCalls[0]?.headers.get(PIN_SNAPSHOT_HEADER_NAME)).toBeNull();
    expect(handoffCalls[0]?.body).toEqual({
      route: "/companies/DGC",
      ticker: "DGC",
      tab: "overview",
      period: null,
      scope: "CONSOLIDATED",
      source_device: "mobile",
    });
    expect(screen.queryByTestId("s08-error-retry")).toBeNull();
    expect(screen.queryByText(/Handoff temporarily failed/)).toBeNull();

    await fireEvent.press(screen.getByTestId("s08-tab-quality"));
    await waitFor(() => {
      expect(handoffCalls.length).toBe(2);
    });
    expect(screen.getByTestId("s08-quality-panel")).toBeTruthy();
    expect(screen.queryByTestId("s08-error-retry")).toBeNull();
  });

  it("lands directly on 'Mô hình' tab when ?tab=model is supplied", async () => {
    jest.spyOn(SessionModule, "useSession").mockReturnValue(makeSessionMock("guest"));
    mockSearchParams = { ticker: "dgc", tab: "model" };
    const { fetchMock } = createDgcFetchMock();
    global.fetch = fetchMock;

    const screen = await renderWithProviders(<CompanyDossierRoute />);

    await waitFor(() => {
      expect(screen.getByTestId("s08-tab-model")).toBeTruthy();
    });

    expect(screen.getByTestId("s08-tab-model").props.accessibilityState).toEqual({
      selected: true,
    });
    expect(screen.getByTestId("s08-model-summary-panel")).toBeTruthy();
  });

  it("gates corporate queries and suppresses corporate tab panels on EXCLUDED / BANK entities", async () => {
    jest.spyOn(SessionModule, "useSession").mockReturnValue(makeSessionMock("guest"));
    const requestedUrls: string[] = [];
    global.fetch = jest.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      requestedUrls.push(url);
      if (url.includes("/api/v1/companies/VCB/profile")) {
        return makeJsonResponse(200, SAMPLE_VCB_PROFILE);
      }
      if (url.includes("/api/v2/companies/VCB/filings")) {
        return makeJsonResponse(200, {
          snapshot_id: "snap-2026-q1",
          ticker: "VCB",
          issuer_id: "issuer-vcb",
          items: [],
        });
      }
      return makeJsonResponse(404, { detail: "Should not fetch corporate endpoints for BANK" });
    }) as typeof fetch;

    const screen = await renderWithProviders(<CompanyDossierScreen ticker="VCB" />);

    await waitFor(() => {
      expect(screen.getByTestId("s08-financial-institution-notice")).toBeTruthy();
    });
    expect(screen.getByTestId("tt99-warning-banner")).toBeTruthy();
    expect(screen.queryByTestId("s08-overview-panel")).toBeNull();

    // Switch through corporate tabs and ensure gated queries stay silent
    await fireEvent.press(screen.getByTestId("s08-tab-statements"));
    await fireEvent.press(screen.getByTestId("s08-tab-ratios"));
    await fireEvent.press(screen.getByTestId("s08-tab-model"));
    await act(async () => {
      await Promise.resolve();
    });

    const forbiddenSegments = [
      "/filings",
      "/bond-signals",
      "/statements",
      "/benchmarks/summary",
      "/market-overlay",
      "/anomaly-drivers",
    ];
    for (const seg of forbiddenSegments) {
      expect(requestedUrls.some((u) => u.includes(seg))).toBe(false);
    }
    expect(screen.queryByTestId("s08-statements-panel")).toBeNull();
    expect(screen.queryByTestId("s08-ratios-panel")).toBeNull();
    expect(screen.queryByTestId("s08-model-summary-panel")).toBeNull();
  });

  it("defers corporate queries until /profile loads and gates non-hardcoded excluded tickers (e.g. KLB)", async () => {
    jest.spyOn(SessionModule, "useSession").mockReturnValue(makeSessionMock("guest"));
    const { fetchMock, requestedUrls, resolveProfile } = createPendingExcludedFetchMock("KLB");
    global.fetch = fetchMock;

    const screen = await renderWithProviders(<CompanyDossierScreen ticker="KLB" />);
    await act(async () => {
      await Promise.resolve();
    });

    const corporateSegments = [
      "/filings",
      "/bond-signals",
      "/statements",
      "/benchmarks",
      "/market-overlay",
      "/anomaly-drivers",
    ];
    for (const seg of corporateSegments) {
      expect(requestedUrls.some((u) => u.includes(seg))).toBe(false);
    }

    await act(async () => {
      resolveProfile()(
        makeJsonResponse(200, {
          ...SAMPLE_VCB_PROFILE,
          ticker: "KLB",
          issuer_id: "issuer-klb",
          company_name_vn: "Ngân hàng TMCP Kiên Long",
          accounting_regime: "BANK",
          latest_quality_status: "EXCLUDED",
        }),
      );
      await Promise.resolve();
    });

    await waitFor(() => {
      expect(screen.getByTestId("s08-financial-institution-notice")).toBeTruthy();
    });
    await fireEvent.press(screen.getByTestId("s08-tab-statements"));
    await fireEvent.press(screen.getByTestId("s08-tab-ratios"));
    await fireEvent.press(screen.getByTestId("s08-tab-model"));
    await act(async () => {
      await Promise.resolve();
    });

    for (const seg of corporateSegments) {
      expect(requestedUrls.some((u) => u.includes(seg))).toBe(false);
    }
  });

  it("handles invalid ticker params gracefully without issuing network requests", async () => {
    jest.spyOn(SessionModule, "useSession").mockReturnValue(makeSessionMock("authenticated", SAMPLE_USER));
    const fetchSpy = jest.fn();
    global.fetch = fetchSpy as unknown as typeof fetch;

    const screen = await renderWithProviders(<CompanyDossierScreen ticker="bad-ticker!" />);

    await waitFor(() => {
      expect(screen.getByTestId("s08-invalid-ticker-state")).toBeTruthy();
    });
    const requestedUrls = fetchSpy.mock.calls.map((call) => String(call[0]));
    expect(
      requestedUrls.filter((u) => !u.includes("/api/v3/alerts/notifications")),
    ).toEqual([]);
  });

  it("prioritizes live /lineage negative-equity formatting even when displayValue is omitted & sanitizes unknown enums", async () => {
    jest.spyOn(SessionModule, "useSession").mockReturnValue(makeSessionMock("guest"));
    const { fetchMock } = createDgcFetchMock({
      lineageOverride: {
        ratio_value: -1.42,
        status_flag: "NEGATIVE_OR_ZERO_EQUITY",
      },
    });
    global.fetch = fetchMock;

    const screen = await renderWithProviders(
      <SourceDrawer
        ticker="DGC"
        request={{ kind: "ratio", ratioName: "roe_total" }}
        onClose={jest.fn()}
      />,
    );

    await waitFor(() => {
      expect(screen.getByTestId("s15-source-drawer")).toBeTruthy();
      expect(screen.getByText("N/A · VCSH âm")).toBeTruthy();
    });
    expect(screen.queryByText(/142,0%/)).toBeNull();

    const directScreen = await renderWithProviders(
      <SourceDrawer
        ticker="DGC"
        request={{
          kind: "model",
          title: "Kiểm thử nhãn",
          provenance: {
            modelRole: "EXPERIMENTAL_ALLCAPS_MODEL",
            derivationMethod: "SOME_RAW_ENUM",
          },
        }}
        onClose={jest.fn()}
      />,
    );
    await waitFor(() => {
      expect(directScreen.getByText("Mô hình dự báo định lượng")).toBeTruthy();
      expect(directScreen.getByText("Chuẩn hóa theo kỳ công bố")).toBeTruthy();
    });
    expect(directScreen.queryByText("EXPERIMENTAL_ALLCAPS_MODEL")).toBeNull();
    expect(directScreen.queryByText("SOME_RAW_ENUM")).toBeNull();

    // UNAUDITED + NOT_APPLICABLE avoids double-parenthetical "Tự lập (chưa kiểm toán) (Không áp dụng kiểm toán)"
    const unauditedScreen = await renderWithProviders(
      <SourceDrawer
        ticker="DGC"
        request={{
          kind: "statement_row",
          title: "Doanh thu thuần",
          provenance: {
            auditStatus: "UNAUDITED",
            auditOpinion: "NOT_APPLICABLE",
          },
        }}
        onClose={jest.fn()}
      />,
    );
    await waitFor(() => {
      expect(unauditedScreen.getByText("Tự lập (chưa kiểm toán)")).toBeTruthy();
    });
    expect(unauditedScreen.queryByText(/Không áp dụng kiểm toán/)).toBeNull();
  });

  it("guards s08-kpi-roe-total when empty, switches tabs, forwards periodEndDate in RatiosTabPreview, and enforces zero hardcoded hex", async () => {
    jest.spyOn(SessionModule, "useSession").mockReturnValue(makeSessionMock("guest"));

    let profileShouldFail = true;
    const lineageUrls: string[] = [];
    global.fetch = jest.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes("/api/v1/companies/DGC/profile")) {
        if (profileShouldFail) {
          return makeJsonResponse(503, { detail: "Service temporarily unavailable" });
        }
        return makeJsonResponse(200, {
          ...SAMPLE_DGC_PROFILE,
          ratios_table: [
            {
              period_end_date: "2026-03-31",
              roe_total: null,
              roe_total_flag: "MISSING_DATA",
            },
          ],
        });
      }
      if (url.includes("/api/v2/companies/DGC/filings")) {
        return makeJsonResponse(200, SAMPLE_DGC_FILINGS);
      }
      if (url.includes("/api/v2/companies/DGC/benchmarks/summary")) {
        return makeJsonResponse(200, SAMPLE_DGC_SUMMARY);
      }
      if (url.includes("/api/v1/companies/DGC/lineage")) {
        lineageUrls.push(url);
        return makeJsonResponse(200, SAMPLE_DGC_LINEAGE_ROE);
      }
      if (url.includes("/api/v3/companies/DGC/bond-signals")) {
        return makeJsonResponse(200, SAMPLE_DGC_BOND);
      }
      return makeJsonResponse(200, {});
    }) as typeof fetch;

    const screen = await renderWithProviders(<CompanyDossierRoute />, {
      initialPreference: "dark",
    });

    await waitFor(() => {
      expect(screen.getByTestId("s08-error-retry")).toBeTruthy();
    });

    profileShouldFail = false;
    await fireEvent.press(screen.getByTestId("s08-error-retry-retry"));

    await waitFor(() => {
      expect(screen.getByTestId("s08-company-header")).toBeTruthy();
    });

    // Empty ROE tile is non-interactive & shows empty subtitle
    expect(within(screen.getByTestId("s08-kpi-roe-total")).getByText("Chưa có dữ liệu")).toBeTruthy();
    await fireEvent.press(screen.getByTestId("s08-kpi-roe-total"));
    expect(screen.queryByTestId("s15-source-drawer")).toBeNull();
    expect(lineageUrls.length).toBe(0);

    // Ratios tab forwards summary period_end_date to /lineage
    await fireEvent.press(screen.getByTestId("s08-tab-ratios"));
    expect(mockRouter.setParams).toHaveBeenCalledWith({ tab: "ratios" });
    await waitFor(() => {
      expect(screen.getByTestId("s08-ratio-row-roe_total")).toBeTruthy();
    });
    await fireEvent.press(screen.getByTestId("s08-ratio-row-roe_total"));
    await waitFor(() => {
      expect(lineageUrls.length).toBe(1);
    });
    expect(lineageUrls[0]).toContain("period_end_date=2026-03-31");
    await fireEvent.press(screen.getByTestId("s15-source-drawer-close-btn"));

    await fireEvent.press(screen.getByTestId("s08-tab-quality"));
    expect(mockRouter.setParams).toHaveBeenCalledWith({ tab: "quality" });
    await waitFor(() => {
      expect(screen.getByTestId("s08-quality-flag-0")).toBeTruthy();
    });

    await fireEvent.press(screen.getByTestId("s08-tab-filings"));
    expect(mockRouter.setParams).toHaveBeenCalledWith({ tab: "filings" });
    await waitFor(() => {
      expect(screen.getByTestId("s08-filing-row-0")).toBeTruthy();
    });

    // Enforce zero hardcoded hex colors across company screen & route files
    const mobileRoot = path.resolve(__dirname, "..");
    const checkedFiles = [
      path.join(mobileRoot, "app", "companies", "[ticker]", "index.tsx"),
      path.join(mobileRoot, "src", "screens", "company", "index.tsx"),
      path.join(mobileRoot, "src", "screens", "company", "dossier-header.tsx"),
      path.join(mobileRoot, "src", "screens", "company", "source-drawer.tsx"),
      path.join(mobileRoot, "src", "screens", "company", "source-drawer-parts.tsx"),
      path.join(mobileRoot, "src", "screens", "company", "company-dossier-utils.ts"),
      path.join(mobileRoot, "src", "screens", "company", "tabs", "model-tab.tsx"),
      path.join(mobileRoot, "src", "screens", "company", "tabs", "filings-tab.tsx"),
    ];
    for (const filePath of checkedFiles) {
      const content = fs.readFileSync(filePath, "utf8");
      expect(content).not.toMatch(/#[0-9a-fA-F]{3,8}\b/);
    }
  });

  it("deduplicates identical red flags in Overview/Quality, uses concise ROE subtitle, and gates /filings until profile resolves", async () => {
    jest.spyOn(SessionModule, "useSession").mockReturnValue(makeSessionMock("guest"));
    const dupFlagsProfile = {
      ...SAMPLE_DGC_PROFILE,
      red_flags: [
        SAMPLE_DGC_PROFILE.red_flags[0],
        { ...SAMPLE_DGC_PROFILE.red_flags[0] },
      ],
    };
    const requestedUrls: string[] = [];
    global.fetch = jest.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      requestedUrls.push(url);
      if (url.includes("/api/v1/companies/DGC/profile")) {
        return makeJsonResponse(200, dupFlagsProfile);
      }
      if (url.includes("/api/v2/companies/DGC/filings")) {
        return makeJsonResponse(200, SAMPLE_DGC_FILINGS);
      }
      if (url.includes("/api/v3/companies/DGC/bond-signals")) {
        return makeJsonResponse(200, SAMPLE_DGC_BOND);
      }
      return makeJsonResponse(200, {});
    }) as typeof fetch;

    const dedupCheck = await renderWithProviders(<CompanyDossierScreen ticker="DGC" />);
    await waitFor(() => {
      expect(dedupCheck.getByText("Chạm xem công thức")).toBeTruthy();
    });
    expect(dedupCheck.queryByText(/Chạm xem công thức & SHA/)).toBeNull();
    expect(dedupCheck.getAllByTestId(/^s08-red-flag-item-\d+$/)).toHaveLength(1);

    await fireEvent.press(dedupCheck.getByTestId("s08-tab-quality"));
    await waitFor(() => {
      expect(dedupCheck.getByTestId("s08-quality-panel")).toBeTruthy();
    });
    expect(dedupCheck.getAllByTestId(/^s08-quality-flag-\d+$/)).toHaveLength(1);
    expect(dedupCheck.getByText("1/10 cờ đỏ")).toBeTruthy();
    expect(requestedUrls[0]).toContain("/api/v1/companies/DGC/profile");
  });
});
