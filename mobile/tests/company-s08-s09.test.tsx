import fs from "node:fs";
import path from "node:path";
import React from "react";
import { AccessibilityInfo, Dimensions, Linking } from "react-native";
import { fireEvent, render, waitFor, within } from "@testing-library/react-native";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

import { resetApiClientForTests } from "@/api/client";
import {
  buildCompanyStatementsPath,
  type CompanyBondSignalsResponse,
  type CompanyMarketOverlayResponse,
  type CompanyStatementsResponse,
} from "@/api/queries/company";
import * as SessionModule from "@/auth/session-provider";
import { NetworkProvider } from "@/cache/network-context";
import { ToastProvider } from "@/components";
import { BondWallSvg } from "@/components/charts/bond-wall-svg";
import { CapitalStructureSvg } from "@/components/charts/capital-structure-svg";
import { GrowthComboSvg } from "@/components/charts/growth-combo-svg";
import { PriceRiskOverlaySvg } from "@/components/charts/price-risk-overlay-svg";
import { SparklineSvg } from "@/components/charts/sparkline-svg";
import { StatementTrendBarSvg } from "@/components/charts/statement-trend-bar-svg";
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
  it("guards 0, 1, flat, and null points in SparklineSvg without NaN and provides Vietnamese accessibilityLabel", async () => {
    const multiScreen = await renderWithProviders(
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

    const flatScreen = await renderWithProviders(
      <SparklineSvg
        testID="spark-flat"
        points={[0.05, 0.05, 0.05]}
        accessibilityLabel="Chuỗi phẳng xác suất kiệt quệ"
      />,
      "dark",
    );
    expect(flatScreen.getByTestId("spark-flat")).toBeTruthy();
    expect(JSON.stringify(flatScreen.toJSON())).not.toContain("NaN");

    const singleScreen = await renderWithProviders(
      <SparklineSvg
        testID="spark-single"
        points={[0.018]}
        accessibilityLabel="Một kỳ dữ liệu xác suất kiệt quệ"
      />,
    );
    expect(singleScreen.getByTestId("spark-single")).toBeTruthy();
    expect(JSON.stringify(singleScreen.toJSON())).not.toContain("NaN");

    const emptyScreen = await renderWithProviders(
      <SparklineSvg
        testID="spark-empty"
        points={[null, undefined]}
        accessibilityLabel="Chưa có dữ liệu xu hướng"
      />,
    );
    expect(emptyScreen.getByTestId("spark-empty-empty")).toBeTruthy();
  });

  it("renders BondWallSvg column bars with debt data and graceful empty state when NO_BONDS", async () => {
    const withDebt = await renderWithProviders(
      <BondWallSvg testID="bond-wall" bondSignals={BOND_WITH_DEBT} />,
    );
    expect(withDebt.getByTestId("bond-wall-svg")).toBeTruthy();
    expect(withDebt.getByText(/450,0 tỷ/)).toBeTruthy();
    expect(withDebt.getByText(/1\.200,0 tỷ/)).toBeTruthy();
    expect(withDebt.getByText(/600,0 tỷ/)).toBeTruthy();
    expect(withDebt.getByTestId("bond-wall-chart").props.accessibilityLabel).toContain(
      "trái phiếu",
    );

    const noDebt = await renderWithProviders(
      <BondWallSvg testID="bond-wall-none" bondSignals={SAMPLE_DGC_BOND} />,
      "dark",
    );
    expect(noDebt.getByTestId("bond-wall-none-empty")).toBeTruthy();
    expect(noDebt.queryByTestId("bond-wall-none-svg")).toBeNull();

    const delayedDebt = await renderWithProviders(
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

    const missingCashDebt = await renderWithProviders(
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

    const nanInfDebt = await renderWithProviders(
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

    const screen = await renderWithProviders(<CompanyDossierScreen ticker="DGC" />);

    await waitFor(() => {
      expect(screen.getByTestId("s08-overview-panel")).toBeTruthy();
      expect(screen.getByTestId("s08-bond-wall-svg")).toBeTruthy();
    });

    expect(screen.getByTestId("s08-pd-sparkline")).toBeTruthy();
    expect(screen.getByTestId("s08-kpi-1ypd")).toBeTruthy();
    expect(screen.getByTestId("s08-kpi-altman")).toBeTruthy();
    expect(screen.getByTestId("s08-kpi-beneish")).toBeTruthy();
    expect(screen.getByTestId("s08-kpi-fscore")).toBeTruthy();

    await fireEvent.press(screen.getByTestId("s08-kpi-1ypd"));
    await waitFor(() => {
      expect(screen.getByTestId("s15-source-drawer")).toBeTruthy();
      expect(screen.getByText(/xgb_mono_platt_v2\.4/)).toBeTruthy();
    });
    expect(lineageCalls.length).toBe(0);

    await fireEvent.press(screen.getByTestId("s15-source-drawer-close-btn"));
    await waitFor(() => {
      expect(screen.queryByTestId("s15-source-drawer")).toBeNull();
    });

    await fireEvent.press(screen.getByTestId("s08-kpi-beneish"));
    await waitFor(() => {
      expect(screen.getByTestId("s15-source-drawer")).toBeTruthy();
      expect(
        within(screen.getByTestId("s15-source-drawer")).getByText(/Beneish M-Score/),
      ).toBeTruthy();
    });
    expect(lineageCalls.length).toBe(0);

    await fireEvent.press(screen.getByTestId("s08-overview-tear-sheet-btn"));
    expect(mockRouter.push).toHaveBeenCalledWith("/companies/DGC/tear-sheet");
  });

  it("renders NegativeEquityNote on S08 when backend flags NEGATIVE_OR_ZERO_EQUITY", async () => {
    const onOpenSource = jest.fn();
    const screen = await renderWithProviders(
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

  it("shows NO TT99 banner for 2026-03-31 period tagged TT200 and renders TT99 bridge banner when comparable_across_taxonomy is false", async () => {
    const clean2026Screen = await renderWithProviders(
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

    const mixedScreen = await renderWithProviders(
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

    const screen = await renderWithProviders(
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
    await fireEvent.press(screen.getByTestId("s09-mode-pct"));
    expect(
      within(screen.getByTestId("s09-statements-table-row-IS_NET_REVENUE")).getByText("+8,4%"),
    ).toBeTruthy();

    // Switch back to value mode and open Dynamic Type 200% detail modal -> S15 SourceDrawer
    await fireEvent.press(screen.getByTestId("s09-mode-value"));
    await fireEvent.press(screen.getByTestId("s09-statements-table-row-pin-IS_NET_REVENUE"));
    expect(screen.getByTestId("s09-statements-table-detail-modal")).toBeTruthy();

    await fireEvent.press(screen.getByTestId("s09-statements-table-detail-open-company"));
    await waitFor(() => {
      expect(screen.getByTestId("s15-source-drawer")).toBeTruthy();
      expect(screen.getByText(/Mã TT200: 10/)).toBeTruthy();
    });
    expect(lineageCalls.length).toBe(0);

    await fireEvent.press(screen.getByTestId("s15-source-drawer-close-btn"));

    // Toggle to Balance Sheet (BS) and Cash Flow (CF)
    await fireEvent.press(screen.getByTestId("s09-stmt-balance"));
    await waitFor(() => {
      expect(statementUrls.some((u) => u.includes("statement_type=BALANCE_SHEET"))).toBe(true);
    });
    await fireEvent.press(screen.getByTestId("s09-stmt-cashflow"));
    await waitFor(() => {
      expect(statementUrls.some((u) => u.includes("statement_type=CASH_FLOW"))).toBe(true);
    });

    // Enforce zero hardcoded hex across all Stream 2 source files
    const mobileRoot = path.resolve(__dirname, "..");
    const newFiles = [
      path.join(mobileRoot, "src", "components", "charts", "sparkline-svg.tsx"),
      path.join(mobileRoot, "src", "components", "charts", "bond-wall-svg.tsx"),
      path.join(mobileRoot, "src", "components", "charts", "price-risk-overlay-svg.tsx"),
      path.join(mobileRoot, "src", "components", "charts", "growth-combo-svg.tsx"),
      path.join(mobileRoot, "src", "components", "charts", "capital-structure-svg.tsx"),
      path.join(mobileRoot, "src", "components", "charts", "statement-trend-bar-svg.tsx"),
      path.join(mobileRoot, "src", "components", "pinned-data-table.tsx"),
      path.join(mobileRoot, "src", "screens", "company", "dossier-header.tsx"),
      path.join(mobileRoot, "src", "screens", "company", "index.tsx"),
      path.join(mobileRoot, "src", "screens", "company", "tabs", "overview-tab.tsx"),
      path.join(mobileRoot, "src", "screens", "company", "tabs", "statements-tab.tsx"),
    ];
    for (const filePath of newFiles) {
      const content = fs.readFileSync(filePath, "utf8");
      expect(content).not.toMatch(/#[0-9a-fA-F]{3,8}\b/);
    }
  });

  it("renders Beneish alert flags, 0-point sparkline fallback, ascending period normalization, and 375px 200% Dynamic Type layout", async () => {
    jest.spyOn(Dimensions, "get").mockReturnValue({
      width: 375,
      height: 667,
      scale: 2,
      fontScale: 2,
    });

    const highRiskOverview = await renderWithProviders(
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

    const missingInputOverview = await renderWithProviders(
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
    const compactStatements = await renderWithProviders(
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
    // Concise % QoQ / % YoY labels prevent truncation at 375px/390px
    expect(within(compactStatements.getByTestId("s09-mode-pct")).getByText("% QoQ")).toBeTruthy();

    const annualStatements = await renderWithProviders(
      <StatementsTab
        statementType="INCOME_STATEMENT"
        onChangeStatementType={jest.fn()}
        scopeLabel="Hợp nhất"
        periodLabel="Năm 2025"
        data={{ ...STATEMENTS_2026_TT200_ONLY, period_type: "ANNUAL" }}
        isLoading={false}
        isError={false}
        onRetry={jest.fn()}
        onOpenRowSource={jest.fn()}
      />,
    );
    expect(within(annualStatements.getByTestId("s09-mode-pct")).getByText("% YoY")).toBeTruthy();
  });

  it("toggles quick Watchlist button in Guest Dossier header and omits raw (CORPORATE) enum in excluded notice", async () => {
    const guestStore = require("@/cache/guest-watchlist-store") as typeof import("@/cache/guest-watchlist-store");
    let storedTickers: string[] = [];
    jest.spyOn(guestStore, "getGuestWatchlistTickers").mockImplementation(async () => [...storedTickers]);
    jest.spyOn(guestStore, "addGuestWatchlistTicker").mockImplementation(async (t) => {
      storedTickers = [...storedTickers, t.trim().toUpperCase()];
      return [...storedTickers];
    });
    jest.spyOn(guestStore, "removeGuestWatchlistTicker").mockImplementation(async (t) => {
      storedTickers = storedTickers.filter((item) => item !== t.trim().toUpperCase());
      return [...storedTickers];
    });
    jest.spyOn(SessionModule, "useSession").mockReturnValue(makeSessionMock("guest"));
    const { fetchMock } = createDgcFetchMock();
    global.fetch = fetchMock;

    const screen = await renderWithProviders(<CompanyDossierScreen ticker="DGC" />);
    await waitFor(() => {
      expect(screen.getByTestId("s08-watchlist-toggle-btn")).toBeTruthy();
    });

    const toggleBtn = screen.getByTestId("s08-watchlist-toggle-btn");
    expect(toggleBtn.props.accessibilityState).toMatchObject({ selected: false });

    await fireEvent.press(toggleBtn);
    await waitFor(() => {
      expect(screen.getByTestId("s08-watchlist-toggle-btn").props.accessibilityState).toMatchObject({
        selected: true,
      });
    });

    await fireEvent.press(screen.getByTestId("s08-watchlist-toggle-btn"));
    await waitFor(() => {
      expect(screen.getByTestId("s08-watchlist-toggle-btn").props.accessibilityState).toMatchObject({
        selected: false,
      });
    });

    const { FinancialInstitutionNotice } = require("@/screens/company/dossier-header") as typeof import("@/screens/company/dossier-header");
    const excludedNotice = await renderWithProviders(
      <FinancialInstitutionNotice
        ticker="VCB"
        onGoScreener={jest.fn()}
        onGoOverview={jest.fn()}
      />,
    );
    expect(excludedNotice.queryByText(/CORPORATE/)).toBeNull();
  });

  it("renders interactive PriceRiskOverlaySvg, GrowthComboSvg, CapitalStructureSvg, StatementTrendBarSvg, and BondWallSvg source link", async () => {
    const openUrlSpy = jest.spyOn(Linking, "openURL").mockResolvedValue(undefined);
    const makeWindow = (endDate: string, endClose: number, returnPct: number) => ({
      start_trade_date: "2025-03-15",
      end_trade_date: endDate,
      target_end_date: endDate,
      session_count: 60,
      base_close_adj: 92_000,
      peak_close_adj: Math.max(92_000, endClose),
      peak_date: endDate,
      trough_close_adj: Math.min(92_000, endClose),
      trough_date: endDate,
      end_close_adj: endClose,
      return_pct: returnPct,
      drawdown_from_marker_pct: Math.min(0, returnPct),
      max_peak_to_trough_drawdown_pct: Math.min(0, returnPct),
    });
    const richOverlay: CompanyMarketOverlayResponse = {
      snapshot_id: "snap-2026-q1",
      issuer_id: "issuer-dgc",
      ticker: "DGC",
      as_of: "2026-04-20",
      price_series: [
        { trade_date: "2024-03-15", close_adj: 100_000, close_raw: 100_000, volume: 1_200_000, running_drawdown_pct: -2.0 },
        { trade_date: "2024-09-15", close_adj: 118_000, close_raw: 118_000, volume: 1_800_000, running_drawdown_pct: 0.0 },
        { trade_date: "2025-03-15", close_adj: 92_000, close_raw: 92_000, volume: 2_100_000, running_drawdown_pct: -22.0 },
        { trade_date: "2025-10-15", close_adj: 105_000, close_raw: 105_000, volume: 1_500_000, running_drawdown_pct: -11.0 },
        { trade_date: "2026-04-20", close_adj: 112_500, close_raw: 112_500, volume: 1_850_000, running_drawdown_pct: -4.7 },
      ],
      model_markers: [
        {
          marker_type: "MODEL_RISK_TIER",
          marker_kind: "FIRST_R4_UPGRADE",
          risk_tier: "R4",
          is_first_r4_or_r5: true,
          disclosure_date: "2025-03-15",
          date_basis: "PIT_DISCLOSURE",
          aligned_trade_date: "2025-03-15",
          period_end_date: "2024-12-31",
          close_adj_at_marker: 92_000,
          calibrated_distress_prob: 0.24,
        },
      ],
      regulatory_markers: [
        {
          marker_type: "REGULATORY_EVENT",
          event_type: "EXCHANGE_WARNING",
          event_stage: "ACTIVE",
          event_date: "2025-10-15",
          effective_from: "2025-10-15",
          aligned_trade_date: "2025-10-15",
          close_adj_at_marker: 105_000,
          raw_headline: "Thông báo diện cảnh báo HOSE",
          source_provider: "HOSE",
          source_url: "https://hose.vn/dgc-warning",
        },
      ],
      earliest_warning_summary: {
        warning_source: "MODEL_RISK_TIER",
        warning_label: "R4 · Cảnh báo mô hình",
        warning_date: "2025-03-15",
        aligned_trade_date: "2025-03-15",
        base_close_adj: 92_000,
        horizons: {
          "T+90d": makeWindow("2025-06-13", 84_180, -8.5),
          "T+365d": makeWindow("2026-03-16", 78_936, -14.2),
        },
        to_first_regulatory_event: makeWindow("2025-10-15", 86_388, -6.1),
        to_current: makeWindow("2026-04-20", 112_500, 22.3),
      },
      latest_valuation: {
        trade_date: "2026-04-20",
        close_adj: 112_500,
        close_raw: 112_500,
        volume: 1_850_000,
        running_drawdown_pct: -4.7,
        market_cap_vnd: 42_725_000_000_000,
        pe_ttm: 13.4,
        pb_ratio: 3.1,
        pe_flag: "VALID",
        pb_flag: "VALID",
        merton_dtd: 2.84,
        naive_edf: 0.0023,
        dtd_flag: "VALID",
      },
    };

    const priceChart = await renderWithProviders(
      <PriceRiskOverlaySvg testID="price-overlay" ticker="DGC" overlay={richOverlay} />,
    );
    expect(priceChart.getByTestId("price-overlay-svg")).toBeTruthy();
    expect(priceChart.getByTestId("price-overlay-warning-strip")).toBeTruthy();
    expect(priceChart.getByText("T+90 ngày")).toBeTruthy();
    expect(priceChart.getByText("→ Hiện tại")).toBeTruthy();
    expect(JSON.stringify(priceChart.toJSON())).not.toContain("NaN");

    // Timeframe switch & tap bucket inspection (aligned to 2025-03-15 R4 marker)
    await fireEvent.press(priceChart.getByTestId("price-overlay-tf-ALL"));
    await fireEvent.press(priceChart.getByTestId("price-overlay-bucket-2"));
    expect(priceChart.getByTestId("price-overlay-marker-banner")).toBeTruthy();
    expect(priceChart.getByTestId("price-overlay-reset-btn")).toBeTruthy();
    await fireEvent.press(priceChart.getByTestId("price-overlay-reset-btn"));

    const emptyOverlay = await renderWithProviders(
      <PriceRiskOverlaySvg testID="price-overlay-none" ticker="DGC" overlay={{ ...richOverlay, price_series: [] }} />,
    );
    expect(emptyOverlay.getByTestId("price-overlay-none-empty")).toBeTruthy();

    // GrowthComboSvg with TTM/Quarterly toggle + tap HUD
    const onChangeView = jest.fn();
    const growthScreen = await renderWithProviders(
      <GrowthComboSvg
        testID="growth-combo"
        ticker="DGC"
        periodType="QUARTER"
        localPeriodView="TTM"
        onChangeLocalPeriodView={onChangeView}
        points={[
          { period_end_date: "2025-09-30", IS_NET_REVENUE: 9_800_000_000_000, IS_NET_INCOME: 3_100_000_000_000, CF_OPERATING_CASH_FLOW: 3_400_000_000_000 },
          { period_end_date: "2025-12-31", IS_NET_REVENUE: 10_200_000_000_000, IS_NET_INCOME: 3_250_000_000_000, CF_OPERATING_CASH_FLOW: 3_600_000_000_000 },
          { period_end_date: "2026-03-31", IS_NET_REVENUE: 10_900_000_000_000, IS_NET_INCOME: 3_500_000_000_000, CF_OPERATING_CASH_FLOW: 3_900_000_000_000 },
        ]}
      />,
    );
    expect(growthScreen.getByTestId("growth-combo-svg")).toBeTruthy();
    expect(JSON.stringify(growthScreen.toJSON())).not.toContain("NaN");
    await fireEvent.press(growthScreen.getByTestId("growth-combo-view-quarterly"));
    expect(onChangeView).toHaveBeenCalledWith("Quarterly");
    await fireEvent.press(growthScreen.getByTestId("growth-combo-col-0"));

    // CapitalStructureSvg stacked bars + ratio + tap HUD
    const capScreen = await renderWithProviders(
      <CapitalStructureSvg
        testID="cap-struct"
        ticker="DGC"
        periodType="QUARTER"
        points={[
          { period_end_date: "2025-12-31", BS_TOTAL_ASSETS: 15_500_000_000_000, BS_TOTAL_LIABILITIES: 3_100_000_000_000, BS_TOTAL_EQUITY: 12_400_000_000_000, total_debt: 1_200_000_000_000 },
          { period_end_date: "2026-03-31", BS_TOTAL_ASSETS: 16_200_000_000_000, BS_TOTAL_LIABILITIES: 3_240_000_000_000, BS_TOTAL_EQUITY: 12_960_000_000_000, total_debt: 1_100_000_000_000 },
        ]}
      />,
    );
    expect(capScreen.getByTestId("cap-struct-svg")).toBeTruthy();
    expect(capScreen.getByText(/Nợ \/ Tổng TS/)).toBeTruthy();
    await fireEvent.press(capScreen.getByTestId("cap-struct-col-0"));
    expect(JSON.stringify(capScreen.toJSON())).not.toContain("NaN");

    // StatementTrendBarSvg positive/negative + TT99 boundary
    const trendScreen = await renderWithProviders(
      <StatementTrendBarSvg
        testID="stmt-trend"
        unitLabel="Tỷ đồng"
        points={[
          { key: "2025-09-30", label: "Q3/25", value: -120_000_000_000, formattedValue: "-120,0 tỷ" },
          { key: "2025-12-31", label: "Q4/25", value: 450_000_000_000, formattedValue: "450,0 tỷ" },
          { key: "2026-03-31", label: "Q1/26", value: 610_000_000_000, formattedValue: "610,0 tỷ", isTaxonomyBoundary: true },
        ]}
      />,
    );
    expect(trendScreen.getByTestId("stmt-trend-svg")).toBeTruthy();
    await fireEvent.press(trendScreen.getByTestId("stmt-trend-col-0"));
    expect(trendScreen.getByText("-120,0 tỷ")).toBeTruthy();
    expect(JSON.stringify(trendScreen.toJSON())).not.toContain("NaN");

    // BondWallSvg external https:// source link opens Linking.openURL
    const bondWithLink = await renderWithProviders(
      <BondWallSvg
        testID="bond-link"
        bondSignals={{ ...BOND_WITH_DEBT, source_url: "https://cbonds.hnx.vn/dgc-2026" }}
      />,
    );
    await fireEvent.press(bondWithLink.getByTestId("bond-link-source-link"));
    expect(openUrlSpy).toHaveBeenCalledWith("https://cbonds.hnx.vn/dgc-2026");

    const bondBadLink = await renderWithProviders(
      <BondWallSvg
        testID="bond-bad-link"
        bondSignals={{ ...BOND_WITH_DEBT, source_url: "javascript:alert(1)" }}
      />,
    );
    expect(bondBadLink.queryByTestId("bond-bad-link-source-link")).toBeNull();
  });

  it("supports Exchange/ICB header + Compare CTA, Overview storytelling + SHAP narrative, Statements 4 modes + 8/12 kỳ + row trend modal", async () => {
    jest.spyOn(SessionModule, "useSession").mockReturnValue(makeSessionMock("guest"));
    const statementUrls: string[] = [];
    const { fetchMock } = createDgcFetchMock({
      onRequest: (url) => {
        if (url.includes("/api/v2/companies/DGC/statements")) statementUrls.push(url);
      },
    });
    global.fetch = jest.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.includes("/api/v1/issuers")) {
        return makeJsonResponse(200, {
          items: [
            {
              ticker: "DGC",
              company_name_vn: "CTCP Tập đoàn Hóa chất Đức Giang",
              exchange: "HOSE",
              icb_name_level2: "Hóa chất",
              icb_name_level3: "Hóa chất cơ bản",
            },
          ],
          total: 1,
        });
      }
      return fetchMock(input, init);
    }) as typeof fetch;

    const screen = await renderWithProviders(<CompanyDossierScreen ticker="DGC" />);
    await waitFor(() => {
      expect(screen.getByTestId("s08-exchange-badge")).toBeTruthy();
      expect(screen.getByTestId("s08-pit-valuation-grid")).toBeTruthy();
      expect(screen.getByTestId("s08-fscore-dots")).toBeTruthy();
    });

    expect(within(screen.getByTestId("s08-exchange-badge")).getByText("HOSE")).toBeTruthy();
    expect(screen.getByTestId("s08-icb-sector")).toBeTruthy();
    expect(screen.getByTestId("s08-shap-narrative-card")).toBeTruthy();

    // Compare quick action routes to /compare?tickers=DGC
    await fireEvent.press(screen.getByTestId("s08-compare-btn"));
    expect(mockRouter.push).toHaveBeenCalledWith("/compare?tickers=DGC");

    // Storytelling switch: Growth -> Capital Structure
    await fireEvent.press(screen.getByTestId("s08-story-capital"));
    expect(
      screen.queryByTestId("s08-capital-structure") ?? screen.getByTestId("s08-capital-structure-empty"),
    ).toBeTruthy();

    // Statements tab: 4 modes + 8/12 kỳ toggle + row-detail StatementTrendBarSvg
    await fireEvent.press(screen.getByTestId("s08-tab-statements"));
    await waitFor(() => {
      expect(screen.getByTestId("s09-statements-table-row-IS_NET_REVENUE")).toBeTruthy();
    });
    expect(screen.getByTestId("s09-mode-common-size")).toBeTruthy();
    expect(screen.getByTestId("s09-mode-yoy")).toBeTruthy();
    await fireEvent.press(screen.getByTestId("s09-mode-common-size"));
    await fireEvent.press(screen.getByTestId("s09-mode-yoy"));
    await fireEvent.press(screen.getByTestId("s09-mode-value"));

    expect(screen.queryByTestId("s09-periods-12")).toBeNull();
    expect(
      buildCompanyStatementsPath("DGC", "INCOME_STATEMENT", "CONSOLIDATED", "QUARTER", 12),
    ).toContain("periods_limit=8");
    await fireEvent.press(screen.getByTestId("s09-periods-4"));
    await waitFor(() => {
      expect(statementUrls.some((u) => u.includes("periods_limit=4"))).toBe(true);
      expect(screen.getByTestId("s09-statements-table-row-pin-IS_NET_REVENUE")).toBeTruthy();
    });

    await fireEvent.press(screen.getByTestId("s09-statements-table-row-pin-IS_NET_REVENUE"));
    expect(screen.getByTestId("s09-statements-table-detail-modal")).toBeTruthy();
    expect(screen.getByTestId("s09-statements-table-detail-trend")).toBeTruthy();
  });
});
