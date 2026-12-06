import fs from "node:fs";
import path from "node:path";
import React from "react";
import { AccessibilityInfo, Dimensions } from "react-native";
import { fireEvent, render, waitFor, within } from "@testing-library/react-native";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

import { resetApiClientForTests } from "@/api/client";
import type {
  CompanyBondSignalsResponse,
  CompanyStatementsResponse,
} from "@/api/queries/company";
import * as SessionModule from "@/auth/session-provider";
import { NetworkProvider } from "@/cache/network-context";
import { ToastProvider } from "@/components";
import { BondWallSvg } from "@/components/charts/bond-wall-svg";
import { SparklineSvg } from "@/components/charts/sparkline-svg";
import { GlobalContextProvider } from "@/context/global-context";
import { CompanyDossierScreen } from "@/screens/company";
import { OverviewTab } from "@/screens/company/tabs/overview-tab";
import { StatementsTab } from "@/screens/company/tabs/statements-tab";
import { OverlayProvider } from "@/screens/overlays/overlay-provider";
import { ThemeProvider } from "@/theme/theme-context";

import {
  SAMPLE_DGC_BOND,
  SAMPLE_DGC_PROFILE,
  SAMPLE_DGC_STATEMENTS,
  createDgcFetchMock,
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

jest.mock("expo-router", () => ({
  useRouter: () => mockRouter,
  usePathname: () => "/companies/DGC",
  useLocalSearchParams: () => ({ ticker: "DGC" }),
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

const BOND_WITH_DEBT: CompanyBondSignalsResponse = {
  ...SAMPLE_DGC_BOND,
  has_bond_data: true,
  has_outstanding_bonds: true,
  outstanding_bond_vnd: 1_200_000_000_000,
  bond_maturity_12m_vnd: 450_000_000_000,
  total_cash_and_st_investments_vnd: 600_000_000_000,
  bond_maturity_to_cash_ratio: 0.75,
  bond_payment_delay_flag: false,
  liquidity_pressure_status: "WATCH",
};

const STATEMENTS_2026_TT200_ONLY: CompanyStatementsResponse = {
  ...SAMPLE_DGC_STATEMENTS,
  periods: [
    {
      period_end_date: "2026-03-31",
      fiscal_year: 2026,
      fiscal_quarter: 1,
      label: "Q1/2026",
      taxonomy_version: "TT200",
      audit_status: "AUDITED",
    },
    {
      period_end_date: "2025-12-31",
      fiscal_year: 2025,
      fiscal_quarter: 4,
      label: "Q4/2025",
      taxonomy_version: "TT200",
      audit_status: "AUDITED",
    },
  ],
  rows: [
    {
      ...SAMPLE_DGC_STATEMENTS.rows[0],
      comparable_across_taxonomy: true,
      values: { "2026-03-31": 2_850_000_000_000, "2025-12-31": 2_600_000_000_000 },
      qoq_values: { "2026-03-31": 0.096, "2025-12-31": 0.042 },
      qoq_flags: { "2026-03-31": "VALID", "2025-12-31": "VALID" },
    },
  ],
};

const STATEMENTS_MIXED_TT99: CompanyStatementsResponse = {
  ...SAMPLE_DGC_STATEMENTS,
  periods: [
    {
      period_end_date: "2026-03-31",
      fiscal_year: 2026,
      fiscal_quarter: 1,
      label: "Q1/2026",
      taxonomy_version: "VAS_TT99_2025",
      audit_status: "REVIEWED",
    },
    {
      period_end_date: "2025-12-31",
      fiscal_year: 2025,
      fiscal_quarter: 4,
      label: "Q4/2025",
      taxonomy_version: "VAS_TT200_2014",
      audit_status: "AUDITED",
    },
  ],
  rows: [
    {
      ...SAMPLE_DGC_STATEMENTS.rows[0],
      comparable_across_taxonomy: false,
      tt99_code: "11",
      values: { "2026-03-31": 2_850_000_000_000, "2025-12-31": 2_600_000_000_000 },
      qoq_values: { "2026-03-31": null, "2025-12-31": 0.042 },
      qoq_flags: { "2026-03-31": "MIXED_TAXONOMY", "2025-12-31": "VALID" },
    },
  ],
};

describe("Chart Primitives: SparklineSvg & BondWallSvg", () => {
  it("guards 0, 1, flat, and null points in SparklineSvg without NaN and provides Vietnamese accessibilityLabel", () => {
    const multiScreen = renderWithProviders(
      <SparklineSvg
        testID="spark-multi"
        points={[0.04, null, 0.025, 0.018]}
        tone="low"
        accessibilityLabel="Xu hướng xác suất kiệt quệ 1 năm"
      />,
    );
    const multiContainer = multiScreen.getByTestId("spark-multi");
    expect(multiContainer.props.accessibilityLabel).toBe(
      "Xu hướng xác suất kiệt quệ 1 năm",
    );
    expect(JSON.stringify(multiScreen.toJSON())).not.toContain("NaN");

    const flatScreen = renderWithProviders(
      <SparklineSvg
        testID="spark-flat"
        points={[0.05, 0.05, 0.05]}
        accessibilityLabel="Chuỗi phẳng xác suất kiệt quệ"
      />,
      "dark",
    );
    expect(flatScreen.getByTestId("spark-flat")).toBeTruthy();
    expect(JSON.stringify(flatScreen.toJSON())).not.toContain("NaN");

    const singleScreen = renderWithProviders(
      <SparklineSvg
        testID="spark-single"
        points={[0.018]}
        accessibilityLabel="Một kỳ dữ liệu xác suất kiệt quệ"
      />,
    );
    expect(singleScreen.getByTestId("spark-single")).toBeTruthy();
    expect(JSON.stringify(singleScreen.toJSON())).not.toContain("NaN");

    const emptyScreen = renderWithProviders(
      <SparklineSvg
        testID="spark-empty"
        points={[null, undefined]}
        accessibilityLabel="Chưa có dữ liệu xu hướng"
      />,
    );
    expect(emptyScreen.getByTestId("spark-empty-empty")).toBeTruthy();
  });

  it("renders BondWallSvg column bars with debt data and graceful empty state when NO_BONDS", () => {
    const withDebt = renderWithProviders(
      <BondWallSvg testID="bond-wall" bondSignals={BOND_WITH_DEBT} />,
    );
    expect(withDebt.getByTestId("bond-wall-svg")).toBeTruthy();
    expect(withDebt.getByText(/450,0 tỷ/)).toBeTruthy();
    expect(withDebt.getByText(/1\.200,0 tỷ/)).toBeTruthy();
    expect(withDebt.getByText(/600,0 tỷ/)).toBeTruthy();
    expect(withDebt.getByTestId("bond-wall-chart").props.accessibilityLabel).toContain(
      "trái phiếu",
    );

    const noDebt = renderWithProviders(
      <BondWallSvg testID="bond-wall-none" bondSignals={SAMPLE_DGC_BOND} />,
      "dark",
    );
    expect(noDebt.getByTestId("bond-wall-none-empty")).toBeTruthy();
    expect(noDebt.queryByTestId("bond-wall-none-svg")).toBeNull();

    const delayedDebt = renderWithProviders(
      <BondWallSvg
        testID="bond-wall-delay"
        bondSignals={{
          ...BOND_WITH_DEBT,
          bond_payment_delay_flag: true,
          liquidity_pressure_status: "PAYMENT_DELAY",
        }}
      />,
    );
    expect(delayedDebt.getByTestId("bond-wall-delay-delay-alert")).toBeTruthy();
    expect(delayedDebt.getByText("Ghi nhận chậm thanh toán")).toBeTruthy();
    expect(delayedDebt.getByTestId("bond-wall-delay").props.accessible).toBeUndefined();

    const missingCashDebt = renderWithProviders(
      <BondWallSvg
        testID="bond-wall-missing-cash"
        bondSignals={{
          ...BOND_WITH_DEBT,
          total_cash_and_st_investments_vnd: null,
          bond_maturity_to_cash_ratio: null,
          liquidity_pressure_status: "MISSING_CASH_DATA",
        }}
      />,
    );
    expect(missingCashDebt.getByText("Thiếu dữ liệu tiền mặt đối chiếu")).toBeTruthy();
    expect(missingCashDebt.getByText("—")).toBeTruthy();
    expect(missingCashDebt.queryByText("0 tỷ")).toBeNull();
    expect(JSON.stringify(missingCashDebt.toJSON())).not.toContain("NaN");

    const nanInfDebt = renderWithProviders(
      <BondWallSvg
        testID="bond-wall-nan"
        bondSignals={{
          ...BOND_WITH_DEBT,
          bond_maturity_12m_vnd: Number.NaN,
          total_cash_and_st_investments_vnd: Number.POSITIVE_INFINITY,
          bond_maturity_to_cash_ratio: Number.POSITIVE_INFINITY,
        }}
      />,
    );
    const nanInfJson = JSON.stringify(nanInfDebt.toJSON());
    expect(nanInfJson).not.toContain("NaN");
    expect(nanInfJson).not.toContain("Infinity");
  });
});

describe("S08 OverviewTab & S09 StatementsTab", () => {
  const originalFetch = global.fetch;

  beforeEach(() => {
    resetApiClientForTests();
    mockRouter.push.mockReset();
    mockRouter.replace.mockReset();
    mockRouter.back.mockReset();
    mockRouter.setParams.mockReset();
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

  it("renders S08 Hero 1Y PD, Sparkline, Altman/Beneish/F-Score, Bond Wall, opens S15 model drawer with 0 /lineage calls, and routes Tear-Sheet CTA", async () => {
    jest.spyOn(SessionModule, "useSession").mockReturnValue(makeSessionMock("guest"));
    const { fetchMock, lineageCalls } = createDgcFetchMock();
    global.fetch = jest.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.includes("/api/v3/companies/DGC/bond-signals")) {
        return makeJsonResponse(200, BOND_WITH_DEBT);
      }
      return fetchMock(input, init);
    }) as typeof fetch;

    const screen = renderWithProviders(<CompanyDossierScreen ticker="DGC" />);

    await waitFor(() => {
      expect(screen.getByTestId("s08-overview-panel")).toBeTruthy();
      expect(screen.getByTestId("s08-bond-wall-svg")).toBeTruthy();
    });

    expect(screen.getByTestId("s08-pd-sparkline")).toBeTruthy();
    expect(screen.getByTestId("s08-kpi-1ypd")).toBeTruthy();
    expect(screen.getByTestId("s08-kpi-altman")).toBeTruthy();
    expect(screen.getByTestId("s08-kpi-beneish")).toBeTruthy();
    expect(screen.getByTestId("s08-kpi-fscore")).toBeTruthy();

    fireEvent.press(screen.getByTestId("s08-kpi-1ypd"));
    await waitFor(() => {
      expect(screen.getByTestId("s15-source-drawer")).toBeTruthy();
      expect(screen.getByText(/xgb_mono_platt_v2\.4/)).toBeTruthy();
    });
    expect(lineageCalls.length).toBe(0);

    fireEvent.press(screen.getByTestId("s15-source-drawer-close-btn"));
    await waitFor(() => {
      expect(screen.queryByTestId("s15-source-drawer")).toBeNull();
    });

    fireEvent.press(screen.getByTestId("s08-kpi-beneish"));
    await waitFor(() => {
      expect(screen.getByTestId("s15-source-drawer")).toBeTruthy();
      expect(
        within(screen.getByTestId("s15-source-drawer")).getByText(/Beneish M-Score/),
      ).toBeTruthy();
    });
    expect(lineageCalls.length).toBe(0);

    fireEvent.press(screen.getByTestId("s08-overview-tear-sheet-btn"));
    expect(mockRouter.push).toHaveBeenCalledWith("/companies/DGC/tear-sheet");
  });

  it("renders NegativeEquityNote on S08 when backend flags NEGATIVE_OR_ZERO_EQUITY", () => {
    const onOpenSource = jest.fn();
    const screen = renderWithProviders(
      <OverviewTab
        ticker="DGC"
        periodLabel="Q1/2026"
        mlScores={SAMPLE_DGC_PROFILE.ml_scores}
        latestMl={SAMPLE_DGC_PROFILE.ml_scores[0]}
        latestRatioRow={{
          period_end_date: "2026-03-31",
          roe_total: null,
          roe_total_flag: "NEGATIVE_OR_ZERO_EQUITY",
        }}
        activeRedFlags={[]}
        bondSignals={SAMPLE_DGC_BOND}
        onSelectQualityTab={jest.fn()}
        onOpenTearSheet={jest.fn()}
        onOpenSource={onOpenSource}
        onOpenModelSource={jest.fn()}
        onOpenRedFlagSource={jest.fn()}
      />,
    );

    expect(screen.getByTestId("negative-equity-note")).toBeTruthy();
    expect(within(screen.getByTestId("s08-kpi-roe-total")).getByText("N/A · VCSH âm")).toBeTruthy();
  });

  it("shows NO TT99 banner for 2026-03-31 period tagged TT200 and renders TT99 bridge banner when comparable_across_taxonomy is false", () => {
    const clean2026Screen = renderWithProviders(
      <StatementsTab
        statementType="INCOME_STATEMENT"
        onChangeStatementType={jest.fn()}
        scopeLabel="Hợp nhất"
        periodLabel="Q1/2026"
        data={STATEMENTS_2026_TT200_ONLY}
        isLoading={false}
        isError={false}
        onRetry={jest.fn()}
        onOpenRowSource={jest.fn()}
      />,
    );
    expect(clean2026Screen.queryByTestId("s09-tt99-warning-banner")).toBeNull();
    expect(clean2026Screen.getByTestId("s09-statements-table")).toBeTruthy();
    expect(
      clean2026Screen.getByTestId("s09-statements-table-col-header-2026-03-31").props.style,
    ).toEqual(expect.arrayContaining([expect.objectContaining({ width: 96 })]));

    const mixedScreen = renderWithProviders(
      <StatementsTab
        statementType="INCOME_STATEMENT"
        onChangeStatementType={jest.fn()}
        scopeLabel="Hợp nhất"
        periodLabel="Q1/2026"
        data={STATEMENTS_MIXED_TT99}
        isLoading={false}
        isError={false}
        onRetry={jest.fn()}
        onOpenRowSource={jest.fn()}
      />,
      "dark",
    );
    expect(mixedScreen.getByTestId("s09-tt99-warning-banner")).toBeTruthy();
  });

  it("supports IS/BS/CF toggle, % vs value mode, Dynamic Type 200% modal, and S15 statement_row provenance", async () => {
    jest.spyOn(SessionModule, "useSession").mockReturnValue(makeSessionMock("guest"));
    const statementUrls: string[] = [];
    const { fetchMock, lineageCalls } = createDgcFetchMock({
      onRequest: (url) => {
        if (url.includes("/api/v2/companies/DGC/statements")) {
          statementUrls.push(url);
        }
      },
    });
    global.fetch = fetchMock;

    const screen = renderWithProviders(
      <CompanyDossierScreen ticker="DGC" initialTab="statements" />,
    );

    await waitFor(() => {
      expect(screen.getByTestId("s09-statements-table-row-IS_NET_REVENUE")).toBeTruthy();
    });

    // Descending columns: 2026-03-31 value and 2024-06-30 value both rendered in pinned table
    expect(
      within(screen.getByTestId("s09-statements-table-row-IS_NET_REVENUE")).getByText("2.850,0 tỷ"),
    ).toBeTruthy();
    expect(
      within(screen.getByTestId("s09-statements-table-row-IS_NET_REVENUE")).getByText("1.100,0 tỷ"),
    ).toBeTruthy();

    // Switch metric display mode to QoQ %
    fireEvent.press(screen.getByTestId("s09-mode-pct"));
    expect(
      within(screen.getByTestId("s09-statements-table-row-IS_NET_REVENUE")).getByText("+8,4%"),
    ).toBeTruthy();

    // Switch back to value mode and open Dynamic Type 200% detail modal -> S15 SourceDrawer
    fireEvent.press(screen.getByTestId("s09-mode-value"));
    fireEvent.press(screen.getByTestId("s09-statements-table-row-pin-IS_NET_REVENUE"));
    expect(screen.getByTestId("s09-statements-table-detail-modal")).toBeTruthy();

    fireEvent.press(screen.getByTestId("s09-statements-table-detail-open-company"));
    await waitFor(() => {
      expect(screen.getByTestId("s15-source-drawer")).toBeTruthy();
      expect(screen.getByText(/Mã TT200: 10/)).toBeTruthy();
    });
    expect(lineageCalls.length).toBe(0);

    fireEvent.press(screen.getByTestId("s15-source-drawer-close-btn"));

    // Toggle to Balance Sheet (BS) and Cash Flow (CF)
    fireEvent.press(screen.getByTestId("s09-stmt-balance"));
    await waitFor(() => {
      expect(statementUrls.some((u) => u.includes("statement_type=BALANCE_SHEET"))).toBe(true);
    });
    fireEvent.press(screen.getByTestId("s09-stmt-cashflow"));
    await waitFor(() => {
      expect(statementUrls.some((u) => u.includes("statement_type=CASH_FLOW"))).toBe(true);
    });

    // Enforce zero hardcoded hex across new files
    const mobileRoot = path.resolve(__dirname, "..");
    const newFiles = [
      path.join(mobileRoot, "src", "components", "charts", "sparkline-svg.tsx"),
      path.join(mobileRoot, "src", "components", "charts", "bond-wall-svg.tsx"),
      path.join(mobileRoot, "src", "screens", "company", "tabs", "overview-tab.tsx"),
      path.join(mobileRoot, "src", "screens", "company", "tabs", "statements-tab.tsx"),
    ];
    for (const filePath of newFiles) {
      const content = fs.readFileSync(filePath, "utf8");
      expect(content).not.toMatch(/#[0-9a-fA-F]{3,8}\b/);
    }
  });

  it("renders Beneish alert flags, 0-point sparkline fallback, ascending period normalization, and 375px 200% Dynamic Type layout", () => {
    jest.spyOn(Dimensions, "get").mockReturnValue({
      width: 375,
      height: 667,
      scale: 2,
      fontScale: 2,
    });

    const highRiskOverview = renderWithProviders(
      <OverviewTab
        ticker="DGC"
        periodLabel="Q1/2026"
        mlScores={[]}
        latestMl={{
          ...SAMPLE_DGC_PROFILE.ml_scores[0],
          beneish_m8_score: -1.42,
          beneish_flag: "HIGH_MANIPULATION_RISK_SCREEN",
        }}
        latestRatioRow={null}
        activeRedFlags={[]}
        bondSignals={SAMPLE_DGC_BOND}
        onSelectQualityTab={jest.fn()}
        onOpenTearSheet={jest.fn()}
        onOpenSource={jest.fn()}
        onOpenModelSource={jest.fn()}
        onOpenRedFlagSource={jest.fn()}
      />,
    );
    expect(
      within(highRiskOverview.getByTestId("s08-kpi-beneish")).getByText(
        "Cảnh báo M-Score (> -1,78)",
      ),
    ).toBeTruthy();
    expect(highRiskOverview.getByText("Chưa đủ dữ liệu kỳ")).toBeTruthy();

    const missingInputOverview = renderWithProviders(
      <OverviewTab
        ticker="DGC"
        periodLabel="Q1/2026"
        mlScores={[]}
        latestMl={{
          ...SAMPLE_DGC_PROFILE.ml_scores[0],
          beneish_m8_score: null,
          beneish_flag: "MISSING_OR_INVALID_INPUT",
        }}
        latestRatioRow={null}
        activeRedFlags={[]}
        bondSignals={SAMPLE_DGC_BOND}
        onSelectQualityTab={jest.fn()}
        onOpenTearSheet={jest.fn()}
        onOpenSource={jest.fn()}
        onOpenModelSource={jest.fn()}
        onOpenRedFlagSource={jest.fn()}
      />,
    );
    expect(
      within(missingInputOverview.getByTestId("s08-kpi-beneish")).getByText(
        "Thiếu dữ liệu đầu vào",
      ),
    ).toBeTruthy();

    const ascendingMixedStatements: CompanyStatementsResponse = {
      ...STATEMENTS_MIXED_TT99,
      periods: [...STATEMENTS_MIXED_TT99.periods].reverse(),
    };
    const compactStatements = renderWithProviders(
      <StatementsTab
        statementType="INCOME_STATEMENT"
        onChangeStatementType={jest.fn()}
        scopeLabel="Hợp nhất"
        periodLabel="Q1/2026"
        data={ascendingMixedStatements}
        isLoading={false}
        isError={false}
        onRetry={jest.fn()}
        onOpenRowSource={jest.fn()}
      />,
    );
    expect(compactStatements.getByText("Lệch TT99")).toBeTruthy();
    const headerRow = compactStatements.getByTestId("s09-statements-table-header");
    const headerTexts = within(headerRow)
      .getAllByText(/Q[14]\/202[56]/)
      .map((node) => node.props.children);
    expect(headerTexts).toEqual(["Q1/2026", "Q4/2025"]);
  });
});
