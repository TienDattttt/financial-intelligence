import fs from "node:fs";
import path from "node:path";
import React from "react";
import { AccessibilityInfo, Dimensions, Text } from "react-native";
import { act, fireEvent, render, waitFor, within } from "@testing-library/react-native";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

import { PIN_SNAPSHOT_HEADER_NAME } from "@/api/config";
import { resetApiClientForTests, setPinnedSnapshotId } from "@/api/client";
import * as SessionModule from "@/auth/session-provider";
import type { UserProfileResponse } from "@/auth/session-provider";
import { NetworkProvider } from "@/cache/network-context";
import { isPublicPersistableQueryKey } from "@/cache/public-cache-policy";
import { COMPLIANCE_DISCLAIMER_VI } from "@/compliance/legal";
import {
  RATIO_LINEAGE_CATALOG,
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
} from "@/api/queries/company";
import { WORKSPACE_HANDOFF_QUERY_KEY } from "@/api/queries/overview";
import { CompanyDossierScreen } from "@/screens/company";
import CompanyDossierRoute from "../app/companies/[ticker]/index";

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
    {
      children?: React.ReactNode;
      onDismiss?: () => void;
    }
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

type CompanyProfileResponse = components["schemas"]["CompanyProfileResponse"];
type CompanyStatementsResponse = components["schemas"]["CompanyStatementsResponse"];
type CompanyFilingsResponse = components["schemas"]["CompanyFilingsResponse"];
type CompanyBenchmarksSummaryResponse = components["schemas"]["CompanyBenchmarksSummaryResponse"];
type RatioLineageResponse = components["schemas"]["RatioLineageResponse"];
type CompanyBondSignalsResponse = components["schemas"]["CompanyBondSignalsResponse"];
type CompanyMarketOverlayResponse = components["schemas"]["CompanyMarketOverlayResponse"];
type SuggestedPeersResponse = components["schemas"]["SuggestedPeersResponse"];
type AnomalyDriversResponse = components["schemas"]["AnomalyDriversResponse"];

const SAMPLE_USER: UserProfileResponse = {
  user_id: "user-123",
  email: "analyst@finintel.vn",
  display_name: "Minh Anh",
  role: "RESEARCHER",
  consents: [],
  active_sessions_count: 1,
  created_at: "2026-01-01T00:00:00Z",
};

const SAMPLE_DGC_PROFILE: CompanyProfileResponse = {
  snapshot_id: "snap-2026-q1",
  ticker: "DGC",
  issuer_id: "issuer-dgc",
  company_name_vn: "CTCP Tập đoàn Hóa chất Đức Giang",
  accounting_regime: "CORPORATE",
  statement_scope: "CONSOLIDATED",
  period_view: "TTM",
  latest_taxonomy_version: "VAS_TT200_2014",
  latest_quality_status: "PASS",
  latest_warning_codes: [],
  growth_series: [
    {
      period_end_date: "2026-03-31",
      fiscal_year: 2026,
      fiscal_quarter: 1,
      taxonomy_version: "VAS_TT200_2014",
      IS_NET_REVENUE: 2_850_000_000_000,
      IS_NET_INCOME: 740_000_000_000,
      CF_OPERATING_CASH_FLOW: 690_000_000_000,
      revenue_growth_qoq: 0.084,
      revenue_growth_qoq_flag: "VALID",
      net_income_growth_qoq: 0.062,
      net_income_growth_qoq_flag: "VALID",
    },
  ],
  capital_structure_series: [],
  dupont_series: [],
  core_earnings_series: [
    {
      period_end_date: "2026-03-31",
      fiscal_year: 2026,
      fiscal_quarter: 1,
      taxonomy_version: "VAS_TT200_2014",
      core_operating_profit_ttm: 3_100_000_000_000,
      core_operating_profit_flag: "VALID",
      core_operating_margin: 0.285,
      core_operating_margin_flag: "VALID",
      non_core_distortion_to_assets: 0.012,
      non_core_distortion_to_assets_flag: "VALID",
      core_to_ebt_ratio: 0.91,
      core_to_ebt_ratio_flag: "VALID",
    },
  ],
  red_flags: [
    {
      period_end_date: "2026-03-31",
      flag_code: "RF_02_AR_VS_REVENUE_DIVERGENCE",
      severity: "MEDIUM",
      flag_title_vn: "Khoản phải thu tăng nhanh hơn doanh thu",
      explanation_text_vn:
        "Phải thu khách hàng ngắn hạn tăng nhanh hơn tốc độ tăng doanh thu thuần 4 quý.",
      evidence_json: JSON.stringify({
        dso: 46,
        dso_prior: 34,
        revenue_growth_yoy: 0.084,
      }),
      filing_id: "FILING-DGC-2026Q1",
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
      gross_margin: 0.362,
      current_ratio: 3.15,
    },
  ],
  ml_scores: [
    {
      issuer_id: "issuer-dgc",
      statement_scope: "CONSOLIDATED",
      period_type: "QUARTER",
      period_end_date: "2026-03-31",
      filing_id: "FILING-DGC-2026Q1",
      model_role: "CALIBRATED_PD_MODEL",
      altman_z_double_prime: 5.42,
      altman_em_score: 7.1,
      altman_zone: "SAFE_ZONE",
      piotroski_f_score: 7,
      piotroski_valid_components_count: 9,
      piotroski_missing_criteria: [],
      piotroski_na_reason: null,
      beneish_m8_score: -2.41,
      beneish_flag: "VALID",
      anomaly_percentile_rank: 18.5,
      statistical_outlier_flag: false,
      distress_risk_score: 0.021,
      calibrated_distress_prob: 0.018,
      risk_tier: "R1",
      risk_market_percentile: 12.0,
      market_base_rate: 0.082,
      relative_risk_lift: 0.22,
      model_version: "xgb_mono_platt_v2.4",
      shap_top_drivers: {
        base_value: 0.082,
        prediction_score: 0.018,
        other_features_delta: -0.016,
        top_risk_increasing: [
          { feature: "dso", display_name_vn: "Số ngày thu tiền (DSO)", shap_delta: 0.014 },
        ],
        top_risk_decreasing: [
          { feature: "current_ratio", display_name_vn: "Thanh toán hiện hành", shap_delta: -0.062 },
        ],
      },
    },
  ],
};

const SAMPLE_DGC_FILINGS: CompanyFilingsResponse = {
  snapshot_id: "snap-2026-q1",
  ticker: "DGC",
  issuer_id: "issuer-dgc",
  items: [
    {
      filing_id: "FILING-DGC-2026Q1",
      statement_type: "INCOME_STATEMENT",
      statement_scope: "CONSOLIDATED",
      period_type: "QUARTER",
      period_end_date: "2026-03-31",
      taxonomy_version: "VAS_TT200_2014",
      published_at: "2026-04-20",
      published_at_basis: "EXACT_FILING",
      effective_available_at: "2026-04-20",
      audit_status: "AUDITED",
      audit_opinion: "UNQUALIFIED",
      revision_no: 1,
      revision_reason: null,
      has_restatement: false,
      source_provider: "hose_pdf_extract",
    },
  ],
};

const SAMPLE_DGC_LINEAGE_ROE: RatioLineageResponse = {
  snapshot_id: "snap-2026-q1",
  ticker: "DGC",
  issuer_id: "issuer-dgc",
  statement_scope: "CONSOLIDATED",
  period_type: "QUARTER",
  fiscal_year: 2026,
  fiscal_quarter: 1,
  period_end_date: "2026-03-31",
  ratio_name: "roe_total",
  display_name_vn: "ROE Tổng (Vốn chủ sở hữu bình quân)",
  formula: "IS_NET_INCOME / Avg(BS_TOTAL_EQUITY_t, BS_TOTAL_EQUITY_{t-4})",
  ratio_value: 0.246,
  status_flag: "VALID",
  taxonomy_version: "VAS_TT200_2014",
  denominator_mode: "AVERAGE_STOCK",
  anchor_filing_id: "FILING-DGC-2026Q1",
  source_filing_ids: ["FILING-DGC-2026Q1", "FILING-DGC-2025Q1"],
  numerator_components: [
    {
      role: "NUMERATOR",
      metric_id: "IS_NET_INCOME",
      period_type: "QUARTER",
      fiscal_year: 2026,
      fiscal_quarter: 1,
      period_end_date: "2026-03-31",
      value: 3_150_000_000_000,
      filing_id: "FILING-DGC-2026Q1",
      taxonomy_version: "VAS_TT200_2014",
      derivation_method: "REPORTED_DIRECTLY",
      source_provider: "hose_pdf_extract",
      connector_name: "hose",
      published_at: "2026-04-20",
      published_at_basis: "EXACT_FILING",
      effective_available_at: "2026-04-20",
      canonical_content_sha256:
        "a1b2c3d4e5f678901234567890abcdef1234567890abcdef1234567890abcdef",
    },
  ],
  denominator_components: [
    {
      role: "DENOMINATOR",
      metric_id: "BS_TOTAL_EQUITY",
      period_type: "QUARTER",
      fiscal_year: 2026,
      fiscal_quarter: 1,
      period_end_date: "2026-03-31",
      value: 12_800_000_000_000,
      filing_id: "FILING-DGC-2026Q1",
      taxonomy_version: "VAS_TT200_2014",
      derivation_method: "REPORTED_DIRECTLY",
      source_provider: "hose_pdf_extract",
      connector_name: "hose",
      published_at: "2026-04-20",
      published_at_basis: "EXACT_FILING",
      effective_available_at: "2026-04-20",
      canonical_content_sha256:
        "ff00112233445566778899aabbccddeeff00112233445566778899aabbccddeeff",
    },
  ],
  orphan_filing_ids: [],
};

const SAMPLE_DGC_STATEMENTS: CompanyStatementsResponse = {
  snapshot_id: "snap-2026-q1",
  ticker: "DGC",
  issuer_id: "issuer-dgc",
  statement_type: "INCOME_STATEMENT",
  statement_scope: "CONSOLIDATED",
  period_type: "QUARTER",
  periods: [
    {
      period_end_date: "2026-03-31",
      fiscal_year: 2026,
      fiscal_quarter: 1,
      label: "Q1/2026",
      taxonomy_version: "VAS_TT200_2014",
      audit_status: "AUDITED",
    },
  ],
  rows: [
    {
      metric_id: "IS_NET_REVENUE",
      display_name_vn: "Doanh thu thuần",
      tt200_code: "10",
      tt99_code: "10",
      unit: "VND",
      is_total: false,
      comparable_across_taxonomy: true,
      sort_order: 1,
      values: { "2026-03-31": 2_850_000_000_000 },
      qoq_values: { "2026-03-31": 0.084 },
      qoq_flags: { "2026-03-31": "VALID" },
    },
  ],
};

const SAMPLE_DGC_SUMMARY: CompanyBenchmarksSummaryResponse = {
  snapshot_id: "snap-2026-q1",
  ticker: "DGC",
  issuer_id: "issuer-dgc",
  statement_scope: "CONSOLIDATED",
  period_type: "QUARTER",
  period_end_date: "2026-03-31",
  items: [
    {
      metric_name: "roe_total",
      display_name_vn: "ROE Tổng",
      category: "PROFITABILITY",
      unit: "%",
      format_type: "PERCENT",
      direction: "HIGHER_IS_BETTER",
      company_value: 0.246,
      peer_median: 0.142,
      peer_p25: 0.08,
      peer_p75: 0.21,
      percentile_rank: 88,
      peer_count: 18,
    },
  ],
};

const SAMPLE_DGC_BOND: CompanyBondSignalsResponse = {
  snapshot_id: "snap-2026-q1",
  issuer_id: "issuer-dgc",
  ticker: "DGC",
  has_bond_data: true,
  has_outstanding_bonds: false,
  as_of_date: "2026-03-31",
  outstanding_bond_vnd: 0,
  bond_maturity_12m_vnd: 0,
  total_cash_and_st_investments_vnd: 9_500_000_000_000,
  cash_period_end_date: "2026-03-31",
  bond_maturity_to_cash_ratio: 0,
  bond_payment_delay_flag: false,
  liquidity_pressure_status: "NO_BONDS",
  source_provider: "hnx_cbonds",
  source_url: null,
  payload_sha256: "b0nd1234567890abcdef1234567890abcdef",
};

const SAMPLE_DGC_OVERLAY: CompanyMarketOverlayResponse = {
  snapshot_id: "snap-2026-q1",
  issuer_id: "issuer-dgc",
  ticker: "DGC",
  as_of: "2026-03-31",
  latest_valuation: null,
  price_series: [],
  model_markers: [],
  regulatory_markers: [],
  earliest_warning_summary: null,
};

const SAMPLE_DGC_PEERS: SuggestedPeersResponse = {
  snapshot_id: "snap-2026-q1",
  ticker: "DGC",
  statement_scope: "CONSOLIDATED",
  period_type: "QUARTER",
  period_end_date: "2026-03-31",
  peer_basis: "ICB_LEVEL_2",
  peers: [],
};

const SAMPLE_DGC_ANOMALIES: AnomalyDriversResponse = {
  snapshot_id: "snap-2026-q1",
  ticker: "DGC",
  statement_scope: "CONSOLIDATED",
  period_type: "QUARTER",
  period_end_date: "2026-03-31",
  anomaly_percentile_rank: 18.5,
  statistical_outlier_flag: false,
  is_multivariate_outlier: false,
  drivers: [],
};

function makeSessionMock(
  status: SessionModule.SessionStatus,
  user: UserProfileResponse | null = null,
): SessionModule.SessionContextValue {
  return {
    status,
    user,
    lockedEmail: user?.email ?? null,
    isPrivacyShieldVisible: false,
    isLoading: status === "loading",
    isAuthenticated: status === "authenticated",
    login: jest.fn(),
    register: jest.fn(),
    signOut: jest.fn(),
    unlockWithBiometrics: jest.fn(),
    refreshProfile: jest.fn(),
    requestPasswordReset: jest.fn(),
    confirmPasswordReset: jest.fn(),
  };
}

function makeJsonResponse(status: number, body: unknown): Response {
  return new Response(body === null ? "null" : JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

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

function renderWithProviders(
  ui: React.ReactElement,
  options?: {
    initialLastTicker?: string;
    initialScope?: "CONSOLIDATED" | "SEPARATE";
    initialPeriodType?: "QUARTER" | "ANNUAL";
    initialPreference?: "light" | "dark" | "system";
  },
) {
  const client = createTestQueryClient();
  return render(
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

  it("contains all 39 exact live RATIO_LINEAGE_CATALOG keys and validates strictly", () => {
    const keys = Object.keys(RATIO_LINEAGE_CATALOG);
    expect(keys.length).toBe(39);
    expect(isCatalogRatioName("roe_total")).toBe(true);
    expect(isCatalogRatioName("gross_margin")).toBe(true);
    expect(isCatalogRatioName("core_to_ebt_ratio")).toBe(true);
    expect(isCatalogRatioName("non_core_distortion_to_assets")).toBe(true);

    expect(isCatalogRatioName("1Y PD")).toBe(false);
    expect(isCatalogRatioName("calibrated_distress_prob")).toBe(false);
    expect(isCatalogRatioName("altman_z_double_prime")).toBe(false);
    expect(isCatalogRatioName("BS_TOTAL_ASSETS")).toBe(false);
    expect(isCatalogRatioName("")).toBe(false);
    expect(isCatalogRatioName(null)).toBe(false);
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
      "/api/v2/companies/DGC/statements?statement_type=BALANCE_SHEET&statement_scope=SEPARATE&period_type=ANNUAL&periods_limit=12",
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

  function installDgcFetchMock(opts?: {
    profileOverride?: Partial<CompanyProfileResponse>;
    onRequest?: (url: string, init?: RequestInit) => void;
  }) {
    const requestedUrls: string[] = [];
    const lineageCalls: string[] = [];
    const handoffCalls: Array<{ body: Record<string, unknown>; headers: Headers }> = [];

    global.fetch = jest.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = (init?.method ?? "GET").toUpperCase();
      requestedUrls.push(url);
      opts?.onRequest?.(url, init);

      if (url.includes("/api/v3/workspace/handoff") && method === "PUT") {
        const headers = new Headers(init?.headers);
        const body = JSON.parse(String(init?.body ?? "{}")) as Record<string, unknown>;
        handoffCalls.push({ body, headers });
        return makeJsonResponse(200, {
          ...body,
          updated_at: "2026-04-20T10:00:00Z",
        });
      }
      if (url.includes("/api/v1/companies/DGC/profile")) {
        return makeJsonResponse(200, {
          ...SAMPLE_DGC_PROFILE,
          ...opts?.profileOverride,
        });
      }
      if (url.includes("/api/v2/companies/DGC/filings")) {
        return makeJsonResponse(200, SAMPLE_DGC_FILINGS);
      }
      if (url.includes("/api/v1/companies/DGC/lineage")) {
        lineageCalls.push(url);
        return makeJsonResponse(200, SAMPLE_DGC_LINEAGE_ROE);
      }
      if (url.includes("/api/v2/companies/DGC/statements")) {
        return makeJsonResponse(200, SAMPLE_DGC_STATEMENTS);
      }
      if (url.includes("/api/v2/companies/DGC/benchmarks/summary")) {
        return makeJsonResponse(200, SAMPLE_DGC_SUMMARY);
      }
      if (url.includes("/api/v3/companies/DGC/bond-signals")) {
        return makeJsonResponse(200, SAMPLE_DGC_BOND);
      }
      if (url.includes("/api/v2/companies/DGC/market-overlay")) {
        return makeJsonResponse(200, SAMPLE_DGC_OVERLAY);
      }
      if (url.includes("/api/v3/companies/DGC/suggested-peers")) {
        return makeJsonResponse(200, SAMPLE_DGC_PEERS);
      }
      if (url.includes("/api/v3/companies/DGC/anomaly-drivers")) {
        return makeJsonResponse(200, SAMPLE_DGC_ANOMALIES);
      }
      return makeJsonResponse(404, { detail: "Unexpected test URL" });
    }) as typeof fetch;

    return { requestedUrls, lineageCalls, handoffCalls };
  }

  it("renders DGC shell in Guest mode with 0 handoff calls, hits /lineage ONLY for roe_total, and uses 0 /lineage calls for 1Y PD, Red Flag, and BCTC row", async () => {
    jest.spyOn(SessionModule, "useSession").mockReturnValue(makeSessionMock("guest"));
    const { lineageCalls, handoffCalls } = installDgcFetchMock();

    const screen = renderWithProviders(<CompanyDossierRoute />);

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
    expect(screen.getByTestId("s08-tab-overview")).toBeTruthy();
    expect(screen.getByTestId("s08-tab-statements")).toBeTruthy();
    expect(screen.getByTestId("s08-tab-ratios")).toBeTruthy();
    expect(screen.getByTestId("s08-tab-quality")).toBeTruthy();
    expect(screen.getByTestId("s08-tab-model")).toBeTruthy();
    expect(screen.getByTestId("s08-tab-filings")).toBeTruthy();
    expect(screen.getByText(COMPLIANCE_DISCLAIMER_VI)).toBeTruthy();

    expect(handoffCalls.length).toBe(0);
    expect(lineageCalls.length).toBe(0);

    // Tear-sheet quick button routes to /companies/DGC/tear-sheet
    fireEvent.press(screen.getByTestId("s08-tear-sheet-btn"));
    expect(mockRouter.push).toHaveBeenCalledWith("/companies/DGC/tear-sheet");

    // 1. Ratio source: tapping "roe_total" KPI calls /api/v1/companies/DGC/lineage?ratio_name=roe_total and renders SHA-256
    fireEvent.press(screen.getByTestId("s08-kpi-roe-total"));

    await waitFor(() => {
      expect(screen.getByTestId("s15-source-drawer")).toBeTruthy();
      expect(screen.getByText(/a1b2c3d4/)).toBeTruthy();
    });
    expect(lineageCalls.length).toBe(1);
    expect(lineageCalls[0]).toContain("/api/v1/companies/DGC/lineage?ratio_name=roe_total");
    const drawer = within(screen.getByTestId("s15-source-drawer"));
    expect(drawer.getAllByText(/FILING-DGC-2026Q1/).length).toBeGreaterThanOrEqual(1);
    expect(drawer.getByText(/Đã kiểm toán \(Chấp nhận toàn phần\)/)).toBeTruthy();
    expect(drawer.getAllByText(/Lợi nhuận sau thuế TNDN/).length).toBeGreaterThanOrEqual(2);
    expect(drawer.getAllByText(/Vốn chủ sở hữu/).length).toBeGreaterThanOrEqual(2);
    expect(screen.queryByText(/IS_NET_INCOME|BS_TOTAL_EQUITY/)).toBeNull();

    // Close S15
    fireEvent.press(screen.getByTestId("s15-source-drawer-close-btn"));
    await waitFor(() => {
      expect(screen.queryByTestId("s15-source-drawer")).toBeNull();
    });

    // 2. Model source: tapping "1Y PD" renders direct provenance with 0 new /lineage calls
    fireEvent.press(screen.getByTestId("s08-kpi-1ypd"));
    await waitFor(() => {
      expect(screen.getByTestId("s15-source-drawer")).toBeTruthy();
      expect(screen.getByText(/xgb_mono_platt_v2\.4/)).toBeTruthy();
    });
    expect(lineageCalls.length).toBe(1);

    fireEvent.press(screen.getByTestId("s15-source-drawer-close-btn"));
    await waitFor(() => {
      expect(screen.queryByTestId("s15-source-drawer")).toBeNull();
    });

    // 3. Red Flag source: tapping Red Flag opens S15 directly with 0 new /lineage calls
    fireEvent.press(screen.getByTestId("s08-red-flag-item-0"));
    await waitFor(() => {
      expect(screen.getByTestId("s15-source-drawer")).toBeTruthy();
      expect(
        within(screen.getByTestId("s15-source-drawer")).getByText(
          /Khoản phải thu tăng nhanh hơn doanh thu/,
        ),
      ).toBeTruthy();
    });
    expect(screen.queryByText(/RF_02_AR_VS_REVENUE_DIVERGENCE/)).toBeNull();
    expect(lineageCalls.length).toBe(1);

    fireEvent.press(screen.getByTestId("s15-source-drawer-close-btn"));
    await waitFor(() => {
      expect(screen.queryByTestId("s15-source-drawer")).toBeNull();
    });

    // 4. Statement Row source: switch to BCTC tab and tap a row -> 0 new /lineage calls
    fireEvent.press(screen.getByTestId("s08-tab-statements"));
    await waitFor(() => {
      expect(screen.getByTestId("s08-statement-row-IS_NET_REVENUE")).toBeTruthy();
    });
    fireEvent.press(screen.getByTestId("s08-statement-row-IS_NET_REVENUE"));
    await waitFor(() => {
      expect(screen.getByTestId("s15-source-drawer")).toBeTruthy();
      expect(screen.getByText(/Mã TT200: 10/)).toBeTruthy();
    });
    expect(lineageCalls.length).toBe(1);
  });

  it("updates lastTicker and silently sends PUT /api/v3/workspace/handoff with skipSnapshotPin=true when authenticated", async () => {
    jest
      .spyOn(SessionModule, "useSession")
      .mockReturnValue(makeSessionMock("authenticated", SAMPLE_USER));
    setPinnedSnapshotId("snap-pin-999");

    let profileSnapshotHeader: string | null = null;
    const { handoffCalls } = installDgcFetchMock({
      onRequest: (url, init) => {
        if (url.includes("/api/v1/companies/DGC/profile")) {
          profileSnapshotHeader = new Headers(init?.headers).get(PIN_SNAPSHOT_HEADER_NAME);
        }
      },
    });

    const screen = renderWithProviders(<CompanyDossierRoute />);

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
  });

  it("lands directly on the 'Mô hình' tab when ?tab=model is supplied", async () => {
    jest.spyOn(SessionModule, "useSession").mockReturnValue(makeSessionMock("guest"));
    mockSearchParams = { ticker: "dgc", tab: "model" };
    installDgcFetchMock();

    const screen = renderWithProviders(<CompanyDossierRoute />);

    await waitFor(() => {
      expect(screen.getByTestId("s08-tab-model")).toBeTruthy();
    });

    expect(screen.getByTestId("s08-tab-model").props.accessibilityState).toEqual({
      selected: true,
    });
    expect(screen.getByTestId("s08-model-summary-panel")).toBeTruthy();
  });

  it("renders financial institution exclusion notice cleanly for BANK / EXCLUDED entities and handles TT99 metadata", async () => {
    jest.spyOn(SessionModule, "useSession").mockReturnValue(makeSessionMock("guest"));
    global.fetch = jest.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes("/api/v1/companies/VCB/profile")) {
        return makeJsonResponse(200, {
          ...SAMPLE_DGC_PROFILE,
          ticker: "VCB",
          issuer_id: "issuer-vcb",
          company_name_vn: "Ngân hàng TMCP Ngoại thương Việt Nam",
          accounting_regime: "BANK",
          latest_taxonomy_version: "VAS_TT99_2025",
          latest_quality_status: "MIXED_TAXONOMY",
          growth_series: [
            {
              period_end_date: "2024-12-31",
              fiscal_year: 2024,
              taxonomy_version: "VAS_TT200_2014",
            },
            {
              period_end_date: "2026-03-31",
              fiscal_year: 2026,
              taxonomy_version: "VAS_TT99_2025",
            },
          ],
          ml_scores: [],
          red_flags: [],
          ratios_table: [],
        });
      }
      if (url.includes("/api/v2/companies/VCB/filings")) {
        return makeJsonResponse(200, {
          snapshot_id: "snap-2026-q1",
          ticker: "VCB",
          issuer_id: "issuer-vcb",
          items: [],
        });
      }
      return makeJsonResponse(200, {});
    }) as typeof fetch;

    const screen = renderWithProviders(<CompanyDossierScreen ticker="VCB" />);

    await waitFor(() => {
      expect(screen.getByTestId("s08-financial-institution-notice")).toBeTruthy();
    });
    expect(screen.getByTestId("tt99-warning-banner")).toBeTruthy();
  });

  it("handles invalid ticker params gracefully without issuing network requests", async () => {
    jest.spyOn(SessionModule, "useSession").mockReturnValue(makeSessionMock("authenticated", SAMPLE_USER));
    const fetchSpy = jest.fn();
    global.fetch = fetchSpy as unknown as typeof fetch;

    const screen = renderWithProviders(<CompanyDossierScreen ticker="bad-ticker!" />);

    await waitFor(() => {
      expect(screen.getByTestId("s08-invalid-ticker-state")).toBeTruthy();
    });
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it("switches across all 6 tabs updating route tab param, handles negative equity & error retry, and enforces zero hardcoded hex", async () => {
    jest.spyOn(SessionModule, "useSession").mockReturnValue(makeSessionMock("guest"));

    let profileShouldFail = true;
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
              roe_total_flag: "NEGATIVE_OR_ZERO_EQUITY",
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
      if (url.includes("/api/v3/companies/DGC/bond-signals")) {
        return makeJsonResponse(200, SAMPLE_DGC_BOND);
      }
      return makeJsonResponse(200, {});
    }) as typeof fetch;

    const screen = renderWithProviders(<CompanyDossierRoute />, {
      initialPreference: "dark",
    });

    await waitFor(() => {
      expect(screen.getByTestId("s08-error-retry")).toBeTruthy();
    });

    profileShouldFail = false;
    fireEvent.press(screen.getByTestId("s08-error-retry-retry"));

    await waitFor(() => {
      expect(screen.getByTestId("s08-company-header")).toBeTruthy();
    });

    expect(screen.getByTestId("s08-kpi-roe-total-value").props.children).toBe("N/A · VCSH âm");
    expect(screen.getByTestId("negative-equity-note")).toBeTruthy();
    expect(screen.queryByTestId("tt99-warning-banner")).toBeNull();

    // Switch through Ratios, Quality, and Filings tabs
    fireEvent.press(screen.getByTestId("s08-tab-ratios"));
    expect(mockRouter.setParams).toHaveBeenCalledWith({ tab: "ratios" });
    await waitFor(() => {
      expect(screen.getByTestId("s08-ratio-row-roe_total")).toBeTruthy();
    });

    fireEvent.press(screen.getByTestId("s08-tab-quality"));
    expect(mockRouter.setParams).toHaveBeenCalledWith({ tab: "quality" });
    await waitFor(() => {
      expect(screen.getByTestId("s08-quality-flag-0")).toBeTruthy();
    });

    fireEvent.press(screen.getByTestId("s08-tab-filings"));
    expect(mockRouter.setParams).toHaveBeenCalledWith({ tab: "filings" });
    await waitFor(() => {
      expect(screen.getByTestId("s08-filing-row-0")).toBeTruthy();
    });

    // Enforce zero hardcoded hex colors across new company screen & route files
    const mobileRoot = path.resolve(__dirname, "..");
    const checkedFiles = [
      path.join(mobileRoot, "app", "companies", "[ticker]", "index.tsx"),
      path.join(mobileRoot, "src", "screens", "company", "index.tsx"),
      path.join(mobileRoot, "src", "screens", "company", "dossier-header.tsx"),
      path.join(mobileRoot, "src", "screens", "company", "source-drawer.tsx"),
      path.join(mobileRoot, "src", "screens", "company", "source-drawer-parts.tsx"),
      path.join(mobileRoot, "src", "screens", "company", "dossier-tab-panels.tsx"),
    ];
    for (const filePath of checkedFiles) {
      const content = fs.readFileSync(filePath, "utf8");
      expect(content).not.toMatch(/#[0-9a-fA-F]{3,8}\b/);
    }
  });
});
