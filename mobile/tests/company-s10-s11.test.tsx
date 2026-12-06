import fs from "node:fs";
import path from "node:path";
import React from "react";
import { AccessibilityInfo, Dimensions } from "react-native";
import { fireEvent, render, waitFor, within } from "@testing-library/react-native";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

import { resetApiClientForTests } from "@/api/client";
import type {
  CompanyBenchmarksSummaryResponse,
  CompanyProfileResponse,
  RedFlagItem,
} from "@/api/queries/company";
import * as SessionModule from "@/auth/session-provider";
import { NetworkProvider } from "@/cache/network-context";
import { ToastProvider } from "@/components";
import { RedFlagAccordionRow } from "@/components/red-flag-accordion-row";
import {
  PentagonRadarSvg,
  computePentagonPillarScores,
  type RadarSeries,
} from "@/components/charts/pentagon-radar-svg";
import { PeerBandSvg } from "@/components/charts/peer-band-svg";
import { GlobalContextProvider } from "@/context/global-context";
import { CompanyDossierScreen } from "@/screens/company";
import { QualityTab } from "@/screens/company/tabs/quality-tab";
import { RatiosTab } from "@/screens/company/tabs/ratios-tab";
import { OverlayProvider } from "@/screens/overlays/overlay-provider";
import { ThemeProvider } from "@/theme/theme-context";

import {
  SAMPLE_DGC_PROFILE,
  SAMPLE_DGC_SUMMARY,
  createDgcFetchMock,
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

const RICH_SUMMARY: CompanyBenchmarksSummaryResponse = {
  ...SAMPLE_DGC_SUMMARY,
  items: [
    ...SAMPLE_DGC_SUMMARY.items,
    {
      metric_name: "current_ratio",
      display_name_vn: "Hệ số thanh toán hiện hành",
      category: "LIQUIDITY",
      unit: "x",
      format_type: "MULTIPLE",
      direction: "HIGHER_IS_BETTER",
      company_value: 3.15,
      peer_median: 1.65,
      peer_p25: 1.15,
      peer_p75: 2.35,
      percentile_rank: 84,
      peer_count: 18,
    },
    {
      metric_name: "debt_to_equity",
      display_name_vn: "Nợ vay / Vốn chủ sở hữu",
      category: "LEVERAGE",
      unit: "x",
      format_type: "MULTIPLE",
      direction: "LOWER_IS_BETTER",
      company_value: 0.14,
      peer_median: 0.62,
      peer_p25: 0.25,
      peer_p75: 1.05,
      percentile_rank: 15,
      peer_count: 18,
    },
    {
      metric_name: "cash_conversion_cycle",
      display_name_vn: "Chu kỳ chuyển đổi tiền mặt (CCC)",
      category: "EFFICIENCY",
      unit: "ngày",
      format_type: "DAYS",
      direction: "LOWER_IS_BETTER",
      company_value: 41,
      peer_median: 58,
      peer_p25: 36,
      peer_p75: 82,
      percentile_rank: 32,
      peer_count: 18,
    },
    {
      metric_name: "ocf_to_net_income",
      display_name_vn: "Chất lượng lợi nhuận (CFO / LNST)",
      category: "CASH_FLOW",
      unit: "x",
      format_type: "MULTIPLE",
      direction: "HIGHER_IS_BETTER",
      company_value: 1.12,
      peer_median: 0.88,
      peer_p25: 0.45,
      peer_p75: 1.28,
      percentile_rank: 71,
      peer_count: 18,
    },
  ],
};

const RICH_PROFILE: CompanyProfileResponse = {
  ...SAMPLE_DGC_PROFILE,
  dupont_series: [
    {
      period_end_date: "2026-03-31",
      fiscal_year: 2026,
      fiscal_quarter: 1,
      taxonomy_version: "VAS_TT200_2014",
      tax_burden: 0.86,
      interest_burden: 0.98,
      ebit_margin: 0.312,
      asset_turnover: 0.78,
      equity_multiplier_total: 1.34,
      roe_total: 0.246,
      dupont_valid_flag: true,
    },
  ],
  ratios_table: [
    {
      period_end_date: "2026-03-31",
      fiscal_year: 2026,
      fiscal_quarter: 1,
      roe_total: 0.246,
      roe_total_flag: "VALID",
      roa: 0.184,
      net_profit_margin: 0.263,
      gross_margin: 0.362,
      current_ratio: 3.15,
      accruals_to_assets: -0.024,
      ocf_to_net_income: 1.12,
      dso: 46,
      revenue_growth_yoy: 0.084,
      liabilities_to_assets: 0.254,
    },
  ],
};

describe("S10 Ratios & S11 Quality Components", () => {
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

  it("renders PentagonRadarSvg for 1 to 5 compare series with Vietnamese accessibilityLabel and finite guards", () => {
    const scores = computePentagonPillarScores(RICH_SUMMARY.items);
    expect(scores.map((s) => s.score)).toEqual([88, 84, 85, 68, 71]);

    const fiveSeries: RadarSeries[] = [
      { id: "DGC", label: "DGC", values: [88, 84, 85, 68, 71] },
      { id: "HPG", label: "HPG", values: [62, 55, 48, 70, 66] },
      { id: "FPT", label: "FPT", values: [91, 78, 74, 86, 82] },
      { id: "VNM", label: "VNM", values: [79, 68, 88, 74, 77] },
      { id: "MWG", label: "MWG", values: [Number.NaN, 42, Number.POSITIVE_INFINITY, 60, null] },
    ];

    const screen = renderWithProviders(
      <PentagonRadarSvg testID="radar-compare" series={fiveSeries} />,
    );

    const chart = screen.getByTestId("radar-compare-chart");
    expect(chart.props.accessibilityLabel).toContain("Biểu đồ radar 5 trụ cột");
    expect(chart.props.accessibilityLabel).toContain("DGC");
    expect(chart.props.accessibilityLabel).toContain("HPG");
    expect(chart.props.accessibilityLabel).toContain("MWG");
    expect(chart.props.accessibilityLabel).toContain("Sinh lời");
    expect(chart.props.accessibilityLabel).toContain("Dòng tiền");
    expect(screen.getByTestId("radar-compare-median-polygon")).toBeTruthy();
    expect(screen.getByTestId("radar-compare-series-0")).toBeTruthy();
    expect(screen.getByTestId("radar-compare-series-4")).toBeTruthy();

    const serialized = JSON.stringify(screen.toJSON());
    expect(serialized).not.toContain("NaN");
    expect(serialized).not.toContain("Infinity");
  });

  it("guards PeerBandSvg when P25 equals P75 or values are null without divide-by-zero", () => {
    const degenerate = renderWithProviders(
      <PeerBandSvg
        testID="peer-band-equal"
        metricLabel="ROE Tổng"
        companyValue={0.15}
        peerP25={0.15}
        peerMedian={0.15}
        peerP75={0.15}
        formatType="PERCENT"
      />,
    );
    const chart = degenerate.getByTestId("peer-band-equal-chart");
    expect(chart.props.accessibilityLabel).toContain("ROE Tổng");
    const serializedEqual = JSON.stringify(degenerate.toJSON());
    expect(serializedEqual).not.toContain("NaN");
    expect(serializedEqual).not.toContain("Infinity");

    const allNull = renderWithProviders(
      <PeerBandSvg
        testID="peer-band-null"
        metricLabel="ROIC"
        companyValue={null}
        peerP25={null}
        peerMedian={null}
        peerP75={null}
        formatType="PERCENT"
      />,
    );
    expect(allNull.getByText("Chưa đủ phân bố ngành")).toBeTruthy();
  });

  it("renders RedFlagAccordionRow with localized severity badges, zero raw RF_/BS_ codes, and SourceDrawer callback", () => {
    const onInspect = jest.fn();
    const flags: RedFlagItem[] = [
      {
        period_end_date: "2026-03-31",
        flag_code: "RF_07_AUDIT_OR_FILING_WARNING",
        severity: "CRITICAL",
        flag_title_vn: "Cảnh báo kiểm toán ngoại trừ",
        explanation_text_vn: "BCTC năm ghi nhận ý kiến kiểm toán ngoại trừ.",
        evidence_json: JSON.stringify({ is_filed_late: true, BS_TOTAL_ASSETS: 5_000_000_000_000 }),
        filing_id: "FILING-1",
      },
      {
        period_end_date: "2026-03-31",
        flag_code: "RF_01_ACCRUAL_DIVERGENCE",
        severity: "HIGH",
        flag_title_vn: "Lợi nhuận và dòng tiền trái chiều",
        explanation_text_vn: "Dồn tích cao bất thường.",
        evidence_json: null,
        filing_id: "FILING-1",
      },
      {
        period_end_date: "2026-03-31",
        flag_code: "RF_02_AR_VS_REVENUE_DIVERGENCE",
        severity: "MEDIUM",
        flag_title_vn: "Khoản phải thu tăng nhanh",
        explanation_text_vn: "DSO tăng mạnh.",
        evidence_json: JSON.stringify({ dso: 54, dso_prior: 34 }),
        filing_id: "FILING-1",
      },
      {
        period_end_date: "2026-03-31",
        flag_code: "RF_09_FROZEN_CIP_CAPITALIZATION",
        severity: "LOW",
        flag_title_vn: "XDCB dở dang kéo dài",
        explanation_text_vn: "Theo dõi tiến độ giải ngân.",
        evidence_json: null,
        filing_id: "FILING-1",
      },
    ];

    const screen = renderWithProviders(
      <>
        {flags.map((flag, idx) => (
          <RedFlagAccordionRow
            key={flag.flag_code}
            testID={`rf-row-${idx}`}
            flag={flag}
            onInspectSource={onInspect}
          />
        ))}
      </>,
    );

    expect(screen.getByText("Nghiêm trọng")).toBeTruthy();
    expect(screen.getByText("Mức cao")).toBeTruthy();
    expect(screen.getByText("Trung bình")).toBeTruthy();
    expect(screen.getByText("Lưu ý")).toBeTruthy();
    expect(screen.queryByText(/RF_07|RF_01|BS_TOTAL_ASSETS/)).toBeNull();

    fireEvent.press(screen.getByTestId("rf-row-0-toggle"));
    expect(screen.getByText("Tổng cộng tài sản")).toBeTruthy();
    expect(screen.getByText("5.000,0 tỷ")).toBeTruthy();

    fireEvent.press(screen.getByTestId("rf-row-0-source-btn"));
    expect(onInspect).toHaveBeenCalledWith(flags[0]);
  });

  it("S10 RatiosTab renders TT99 disclosure strictly on MIXED_TAXONOMY, negative equity label, DuPont, and opens S15 lineage for roe_total", async () => {
    jest.spyOn(SessionModule, "useSession").mockReturnValue(makeSessionMock("guest"));
    const { fetchMock, lineageCalls } = createDgcFetchMock({
      profileOverride: {
        ...RICH_PROFILE,
        latest_quality_status: "MIXED_TAXONOMY",
        ratios_table: [
          {
            ...RICH_PROFILE.ratios_table[0],
            roe_total: -1.25,
            roe_total_flag: "NEGATIVE_OR_ZERO_EQUITY",
          },
        ],
      },
    });

    global.fetch = jest.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.includes("/api/v2/companies/DGC/benchmarks/summary")) {
        return new Response(JSON.stringify(RICH_SUMMARY), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }
      return fetchMock(input, init);
    }) as typeof fetch;

    const dossier = renderWithProviders(
      <CompanyDossierScreen ticker="DGC" initialTab="ratios" />,
    );

    await waitFor(() => {
      expect(dossier.getByTestId("s10-pentagon-radar-chart")).toBeTruthy();
      expect(dossier.getByTestId("s08-ratio-row-roe_total")).toBeTruthy();
    });

    // Metadata-driven TT99 disclosure (global banner active, no crash)
    expect(dossier.getByTestId("tt99-warning-banner")).toBeTruthy();
    expect(dossier.getAllByText("N/A · VCSH âm").length).toBeGreaterThanOrEqual(1);
    expect(dossier.getByTestId("s10-dupont-card")).toBeTruthy();

    // Tapping non-catalog DuPont node opens direct provenance with 0 /lineage calls
    fireEvent.press(dossier.getByTestId("s10-dupont-tax-burden"));
    await waitFor(() => {
      expect(dossier.getByTestId("s15-source-drawer")).toBeTruthy();
    });
    expect(lineageCalls.length).toBe(0);
    fireEvent.press(dossier.getByTestId("s15-source-drawer-close-btn"));

    // Tapping catalog ratio roe_total calls /lineage?ratio_name=roe_total
    fireEvent.press(dossier.getByTestId("s08-ratio-row-roe_total"));
    await waitFor(() => {
      expect(dossier.getByTestId("s15-source-drawer")).toBeTruthy();
      expect(lineageCalls.length).toBe(1);
    });
    expect(lineageCalls[0]).toContain("/api/v1/companies/DGC/lineage?ratio_name=roe_total");

    // Standalone RatiosTab with statusFlag="MIXED_TAXONOMY" vs clean 2026 VAS_TT200_2014
    const cleanStandalone = renderWithProviders(
      <RatiosTab
        ticker="DGC"
        data={RICH_SUMMARY}
        dupontSeries={RICH_PROFILE.dupont_series}
        latestRatioRow={RICH_PROFILE.ratios_table[0] ?? null}
        periodType="QUARTER"
        periodEndDate="2026-03-31"
        statusFlag="PASS"
        latestTaxonomyVersion="VAS_TT200_2014"
        isLoading={false}
        isError={false}
        onRetry={jest.fn()}
        onOpenSource={jest.fn()}
      />,
    );
    expect(cleanStandalone.queryByTestId("s10-tt99-warning-banner")).toBeNull();

    const mixedStandalone = renderWithProviders(
      <RatiosTab
        ticker="DGC"
        data={RICH_SUMMARY}
        dupontSeries={RICH_PROFILE.dupont_series}
        latestRatioRow={RICH_PROFILE.ratios_table[0] ?? null}
        periodType="QUARTER"
        periodEndDate="2026-03-31"
        statusFlag="MIXED_TAXONOMY"
        latestTaxonomyVersion="VAS_TT99_2025"
        isLoading={false}
        isError={false}
        onRetry={jest.fn()}
        onOpenSource={jest.fn()}
      />,
    );
    expect(mixedStandalone.getByTestId("s10-tt99-warning-banner")).toBeTruthy();

    // Pillar filter narrows ratio rows cleanly and restores on 'Tất cả'
    fireEvent.press(mixedStandalone.getByTestId("s10-filter-LEVERAGE"));
    expect(mixedStandalone.getByTestId("s08-ratio-row-debt_to_equity")).toBeTruthy();
    expect(mixedStandalone.queryByTestId("s08-ratio-row-roe_total")).toBeNull();
    fireEvent.press(mixedStandalone.getByTestId("s10-filter-ALL"));
    expect(mixedStandalone.getByTestId("s08-ratio-row-roe_total")).toBeTruthy();
  });

  it("handles empty PentagonRadarSvg, DuPont, and QualityTab gracefully", () => {
    const emptyRadar = renderWithProviders(
      <PentagonRadarSvg testID="radar-empty" series={[]} />,
    );
    expect(emptyRadar.getByTestId("radar-empty-empty")).toBeTruthy();

    const emptyQuality = renderWithProviders(
      <QualityTab
        ticker="DGC"
        periodType="QUARTER"
        coreEarningsSeries={[]}
        latestRatioRow={null}
        latestMl={null}
        activeRedFlags={[]}
        onOpenSource={jest.fn()}
        onOpenModelSource={jest.fn()}
        onOpenRedFlagSource={jest.fn()}
      />,
    );
    expect(
      emptyQuality.getByText("Không ghi nhận cờ đỏ kế toán nào trong kỳ đã chọn."),
    ).toBeTruthy();
  });

  it("S11 QualityTab renders Core Earnings, Beneish M-8, Piotroski F-9 checklist, RedFlagAccordionRow, and supports 375px 200% Dynamic Type", () => {
    jest.spyOn(Dimensions, "get").mockReturnValue({
      width: 375,
      height: 667,
      scale: 2,
      fontScale: 2,
    });

    const onOpenSource = jest.fn();
    const onOpenModelSource = jest.fn();
    const onOpenRedFlagSource = jest.fn();

    const screen = renderWithProviders(
      <QualityTab
        ticker="DGC"
        periodType="QUARTER"
        periodEndDate="2026-03-31"
        coreEarningsSeries={RICH_PROFILE.core_earnings_series}
        latestRatioRow={RICH_PROFILE.ratios_table[0] ?? null}
        latestMl={{
          ...RICH_PROFILE.ml_scores[0],
          piotroski_f_score: null,
          piotroski_valid_components_count: 7,
          piotroski_missing_criteria: ["F5_DELTA_LEVERAGE", "F7_NO_DILUTION"],
          piotroski_na_reason: "MISSING_DILUTION_DATA",
          beneish_m8_score: -1.42,
          beneish_flag: "HIGH_MANIPULATION_RISK_SCREEN",
        }}
        activeRedFlags={RICH_PROFILE.red_flags}
        onOpenSource={onOpenSource}
        onOpenModelSource={onOpenModelSource}
        onOpenRedFlagSource={onOpenRedFlagSource}
      />,
      "dark",
    );

    expect(screen.getByTestId("s11-core-earnings-card")).toBeTruthy();
    expect(screen.getByTestId("s11-beneish-card")).toBeTruthy();
    expect(screen.getByTestId("s11-piotroski-card")).toBeTruthy();
    expect(screen.getByTestId("s11-red-flags-card")).toBeTruthy();
    expect(screen.getByTestId("s08-quality-flag-0")).toBeTruthy();

    expect(screen.getByText("Nghi vấn điều chỉnh LN")).toBeTruthy();
    expect(screen.getByText(/Thiếu dữ liệu pha loãng cổ phiếu/)).toBeTruthy();
    expect(screen.getByText("Tỷ lệ nợ dài hạn giảm hoặc ổn định")).toBeTruthy();
    expect(screen.getByText("Không phát hành pha loãng cổ phiếu")).toBeTruthy();

    fireEvent.press(screen.getByTestId("s11-core-metric-core_operating_margin"));
    expect(onOpenSource).toHaveBeenCalledWith(
      expect.objectContaining({ kind: "ratio", ratioName: "core_operating_margin" }),
    );

    fireEvent.press(screen.getByTestId("s11-beneish-source-btn"));
    expect(onOpenModelSource).toHaveBeenCalled();

    // Enforce zero hardcoded hex across all new & modified files
    const mobileRoot = path.resolve(__dirname, "..");
    const checkedFiles = [
      path.join(mobileRoot, "src", "components", "charts", "pentagon-radar-svg.tsx"),
      path.join(mobileRoot, "src", "components", "charts", "peer-band-svg.tsx"),
      path.join(mobileRoot, "src", "components", "red-flag-accordion-row.tsx"),
      path.join(mobileRoot, "src", "screens", "company", "tabs", "dupont-card.tsx"),
      path.join(mobileRoot, "src", "screens", "company", "tabs", "ratios-tab.tsx"),
      path.join(mobileRoot, "src", "screens", "company", "tabs", "quality-tab.tsx"),
      path.join(mobileRoot, "src", "screens", "company", "index.tsx"),
    ];
    for (const filePath of checkedFiles) {
      const content = fs.readFileSync(filePath, "utf8");
      expect(content).not.toMatch(/#[0-9a-fA-F]{3,8}\b/);
    }
  });

  it("aligns DuPontCard ROA/NetMargin and null roe_total strictly with selected DuPont period", () => {
    const onOpenSource = jest.fn();
    const multiDupont = [
      ...RICH_PROFILE.dupont_series,
      {
        period_end_date: "2025-12-31",
        fiscal_year: 2025,
        fiscal_quarter: 4,
        taxonomy_version: "VAS_TT200_2014",
        tax_burden: 0.81,
        interest_burden: 0.94,
        ebit_margin: 0.24,
        asset_turnover: 0.65,
        equity_multiplier_total: null,
        roe_total: null,
        dupont_valid_flag: false,
      },
    ];
    const multiRatios = [
      ...RICH_PROFILE.ratios_table,
      {
        period_end_date: "2025-12-31",
        fiscal_year: 2025,
        fiscal_quarter: 4,
        roe_total: 0.199,
        roe_total_flag: "VALID",
        roa: 0.112,
        net_profit_margin: 0.175,
      },
    ];

    const screen = renderWithProviders(
      <RatiosTab
        ticker="DGC"
        data={RICH_SUMMARY}
        dupontSeries={multiDupont}
        ratiosTable={multiRatios}
        latestRatioRow={multiRatios[0] ?? null}
        periodType="QUARTER"
        periodEndDate="2026-03-31"
        isLoading={false}
        isError={false}
        onRetry={jest.fn()}
        onOpenSource={onOpenSource}
      />,
    );

    // Initially viewing Q1/2026
    expect(within(screen.getByTestId("s10-dupont-roa")).getByText("18,4%")).toBeTruthy();

    // Switch DuPont period chip to Q4/2025 (2025-12-31)
    fireEvent.press(screen.getByText("Q4/2025"));

    // ROA and Net Margin update to 2025-12-31 values (not Q1/2026 18,4% / 26,3%)
    expect(within(screen.getByTestId("s10-dupont-roa")).getByText("11,2%")).toBeTruthy();
    expect(within(screen.getByTestId("s10-dupont-net-margin")).getByText("17,5%")).toBeTruthy();
    // roe_total: null on dupont_valid_flag=false stays "—" (does not fall back to 19,9% or 24,6%)
    expect(within(screen.getByTestId("s10-dupont-roe")).getByText("—")).toBeTruthy();

    fireEvent.press(screen.getByTestId("s10-dupont-roa"));
    expect(onOpenSource).toHaveBeenCalledWith(
      expect.objectContaining({
        kind: "ratio",
        ratioName: "roa",
        periodEndDate: "2025-12-31",
      }),
    );
  });

  it("forwards per-metric periodEndDate in QualityTab when activeCore and latestRatioRow dates differ", () => {
    const onOpenSource = jest.fn();
    const screen = renderWithProviders(
      <QualityTab
        ticker="DGC"
        periodType="QUARTER"
        periodEndDate="2026-03-31"
        coreEarningsSeries={[
          {
            ...RICH_PROFILE.core_earnings_series[0],
            period_end_date: "2025-12-31",
          },
        ]}
        latestRatioRow={{
          period_end_date: "2026-03-31",
          accruals_to_assets: -0.024,
          ocf_to_net_income: 1.12,
        }}
        latestMl={RICH_PROFILE.ml_scores[0] ?? null}
        activeRedFlags={[]}
        onOpenSource={onOpenSource}
        onOpenModelSource={jest.fn()}
        onOpenRedFlagSource={jest.fn()}
      />,
    );

    fireEvent.press(screen.getByTestId("s11-core-metric-core_operating_margin"));
    expect(onOpenSource).toHaveBeenLastCalledWith(
      expect.objectContaining({
        kind: "ratio",
        ratioName: "core_operating_margin",
        periodEndDate: "2025-12-31",
      }),
    );

    fireEvent.press(screen.getByTestId("s11-core-metric-accruals_to_assets"));
    expect(onOpenSource).toHaveBeenLastCalledWith(
      expect.objectContaining({
        kind: "ratio",
        ratioName: "accruals_to_assets",
        periodEndDate: "2026-03-31",
      }),
    );
  });
});
