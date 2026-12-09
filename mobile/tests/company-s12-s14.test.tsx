import fs from "node:fs";
import path from "node:path";
import React from "react";
import { AccessibilityInfo, Dimensions } from "react-native";
import { act, fireEvent, render, waitFor, within } from "@testing-library/react-native";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import * as FileSystem from "expo-file-system/legacy";
import * as Print from "expo-print";
import * as Sharing from "expo-sharing";

import { PIN_SNAPSHOT_HEADER_NAME } from "@/api/config";
import {
  ApiError,
  apiRequestBinary,
  configureApiAuthHandlers,
  resetApiClientForTests,
  setPinnedSnapshotId,
} from "@/api/client";
import { buildCompanyXlsxExportPath } from "@/api/queries/company";
import {
  IBM_PLEX_MONO_LATIN_500_WOFF2,
  IBM_PLEX_MONO_LATIN_700_WOFF2,
  IBM_PLEX_MONO_VIETNAMESE_500_WOFF2,
  IBM_PLEX_MONO_VIETNAMESE_700_WOFF2,
  IBM_PLEX_SANS_LATIN_400_WOFF2,
  IBM_PLEX_SANS_LATIN_600_WOFF2,
  IBM_PLEX_SANS_LATIN_700_WOFF2,
  IBM_PLEX_SANS_VIETNAMESE_400_WOFF2,
  IBM_PLEX_SANS_VIETNAMESE_600_WOFF2,
  IBM_PLEX_SANS_VIETNAMESE_700_WOFF2,
} from "@/assets/fonts/ibm-plex-vi-subset.base64";
import * as SessionModule from "@/auth/session-provider";
import { NetworkProvider } from "@/cache/network-context";
import { COMPLIANCE_DISCLAIMER_VI } from "@/compliance/legal";
import { ToastProvider } from "@/components";
import { ShapWaterfallSvg, buildShapWaterfallDrivers } from "@/components/charts/shap-waterfall-svg";
import { GlobalContextProvider } from "@/context/global-context";
import { CompanyDossierScreen } from "@/screens/company";
import { FilingsTab } from "@/screens/company/tabs/filings-tab";
import { ModelTab } from "@/screens/company/tabs/model-tab";
import { exportCompanyXlsxFile, exportTearSheetPdf } from "@/screens/company/tear-sheet-export";
import * as WebExportModule from "@/screens/company/tear-sheet-export.web";
import { buildTearSheetHtml } from "@/screens/company/tear-sheet-html";
import { TearSheetScreen } from "@/screens/company/tear-sheet-screen";
import { OverlayProvider } from "@/screens/overlays/overlay-provider";
import { ThemeProvider } from "@/theme/theme-context";
import { LIGHT_COLORS } from "@/theme/tokens.generated";
import TearSheetRoute from "../app/companies/[ticker]/tear-sheet";

import {
  SAMPLE_DGC_ANOMALIES,
  SAMPLE_DGC_BOND,
  SAMPLE_DGC_FILINGS,
  SAMPLE_DGC_LINEAGE_ROE,
  SAMPLE_DGC_OVERLAY,
  SAMPLE_DGC_PROFILE,
  SAMPLE_DGC_SUMMARY,
  SAMPLE_USER,
  SAMPLE_VCB_PROFILE,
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
  usePathname: () => "/companies/DGC/tear-sheet",
  useLocalSearchParams: () => mockSearchParams,
}));

jest.mock("expo-haptics", () => ({
  ImpactFeedbackStyle: { Light: "light", Medium: "medium", Heavy: "heavy" },
  NotificationFeedbackType: { Success: "success", Warning: "warning", Error: "error" },
  selectionAsync: jest.fn(async () => undefined),
  impactAsync: jest.fn(async () => undefined),
  notificationAsync: jest.fn(async () => undefined),
}));

jest.mock("expo-print", () => ({
  printToFileAsync: jest.fn(async () => ({
    uri: "file:///cache/tear-sheet-DGC.pdf",
    numberOfPages: 1,
  })),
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

const RICH_OVERLAY = {
  ...SAMPLE_DGC_OVERLAY,
  as_of: "2026-04-20",
  latest_valuation: {
    trade_date: "2026-04-20",
    close_adj: 112_500,
    close_raw: 112_500,
    volume: 1_850_000,
    shares_outstanding_market: 379_778_000,
    running_drawdown_pct: -0.042,
    drawdown_from_first_warning_pct: null,
    market_cap_vnd: 42_725_000_000_000,
    pe_ttm: 13.4,
    pb_ratio: 3.1,
    pe_flag: "VALID",
    pb_flag: "VALID",
    shares_source: "HOSE",
    merton_dtd: 2.84,
    equity_volatility_1y: 0.312,
    naive_edf: 0.0023,
    dtd_flag: "VALID",
  },
};

const RICH_ANOMALIES = {
  ...SAMPLE_DGC_ANOMALIES,
  anomaly_percentile_rank: 96.4,
  statistical_outlier_flag: true,
  is_multivariate_outlier: true,
  drivers: [
    {
      metric_name: "roe_total",
      display_name_vn: "ROE Tổng (Vốn chủ sở hữu bình quân)",
      company_value: 0.246,
      peer_median: 0.142,
      sector_z: 2.41,
      abs_sector_z: 2.41,
      direction_vs_sector: "ABOVE_MEDIAN" as const,
      peer_group_level: "ICB_LEVEL_2",
      peer_count: 18,
    },
    {
      metric_name: "custom_non_catalog_feature",
      display_name_vn: "Tốc độ tích lũy dòng tiền tự do",
      company_value: 0.19,
      peer_median: 0.07,
      sector_z: -1.85,
      abs_sector_z: 1.85,
      direction_vs_sector: "BELOW_MEDIAN" as const,
      peer_group_level: "ICB_LEVEL_2",
      peer_count: 18,
    },
  ],
};

const RICH_FILINGS = {
  ...SAMPLE_DGC_FILINGS,
  items: [
    ...SAMPLE_DGC_FILINGS.items.map((item) => ({
      ...item,
      revision_reason: "ORIGINAL",
    })),
    {
      filing_id: "FILING-DGC-2025Q4-REV",
      statement_type: "BALANCE_SHEET",
      statement_scope: "CONSOLIDATED",
      period_type: "QUARTER",
      period_end_date: "2025-12-31",
      taxonomy_version: "VAS_TT99_2025",
      published_at: "2026-03-30",
      published_at_basis: "EXACT_FILING",
      effective_available_at: "2026-03-31",
      audit_status: "REVIEWED",
      audit_opinion: "QUALIFIED",
      revision_no: 2,
      revision_reason: "Điều chỉnh phân loại phải thu dài hạn theo soát xét bán niên.",
      has_restatement: true,
      source_provider: "hnx_pdf_extract",
    },
  ],
};

function makeXlsxBytes(): Uint8Array<ArrayBuffer> {
  return new Uint8Array([0x50, 0x4b, 0x03, 0x04, 0x14, 0x00, 0x06, 0x00]);
}

describe("S12-S14 Components, Embedded Fonts, Binary Client & Routes", () => {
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
      width: 375,
      height: 812,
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

  it("renders ShapWaterfallSvg diverging bars with Light/Dark tokens, Vietnamese accessibilityLabel, and zero NaN", async () => {
    const ml = SAMPLE_DGC_PROFILE.ml_scores[0];
    const drivers = buildShapWaterfallDrivers(ml.shap_top_drivers);
    expect(drivers.length).toBe(2);

    const lightScreen = await renderWithProviders(
      <ShapWaterfallSvg
        testID="test-shap"
        drivers={drivers}
        baseValue={ml.shap_top_drivers?.base_value}
        predictionScore={ml.shap_top_drivers?.prediction_score}
        otherFeaturesDelta={ml.shap_top_drivers?.other_features_delta}
      />,
      "light",
    );
    expect(lightScreen.getByTestId("test-shap-chart")).toBeTruthy();
    expect(lightScreen.getByTestId("test-shap-chart").props.accessibilityLabel).toContain(
      "Biểu đồ SHAP",
    );
    expect(lightScreen.getByTestId("test-shap-bar-0")).toBeTruthy();
    expect(lightScreen.getByTestId("test-shap-bar-1")).toBeTruthy();
    expect(JSON.stringify(lightScreen.toJSON())).not.toContain("NaN");

    const darkEmpty = await renderWithProviders(
      <ShapWaterfallSvg
        testID="test-shap-empty"
        drivers={[
          { key: "bad", label: "Không hợp lệ", delta: Number.NaN },
        ]}
      />,
      "dark",
    );
    expect(darkEmpty.getByTestId("test-shap-empty-empty")).toBeTruthy();
    expect(JSON.stringify(darkEmpty.toJSON())).not.toContain("NaN");
  });

  it("renders S12 ModelTab with SHAP waterfall, Merton DTD, Anomaly Drivers, and 0 /lineage calls on model provenance", async () => {
    jest.spyOn(SessionModule, "useSession").mockReturnValue(makeSessionMock("guest"));
    const lineageCalls: string[] = [];
    global.fetch = jest.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes("/api/v1/companies/DGC/profile")) {
        return makeJsonResponse(200, SAMPLE_DGC_PROFILE);
      }
      if (url.includes("/api/v2/companies/DGC/filings")) {
        return makeJsonResponse(200, RICH_FILINGS);
      }
      if (url.includes("/api/v2/companies/DGC/market-overlay")) {
        return makeJsonResponse(200, RICH_OVERLAY);
      }
      if (url.includes("/api/v3/companies/DGC/anomaly-drivers")) {
        return makeJsonResponse(200, RICH_ANOMALIES);
      }
      if (url.includes("/api/v1/companies/DGC/lineage")) {
        lineageCalls.push(url);
        return makeJsonResponse(200, SAMPLE_DGC_LINEAGE_ROE);
      }
      if (url.includes("/api/v3/companies/DGC/bond-signals")) {
        return makeJsonResponse(200, SAMPLE_DGC_BOND);
      }
      return makeJsonResponse(200, {});
    }) as typeof fetch;

    const screen = await renderWithProviders(<CompanyDossierScreen ticker="DGC" initialTab="model" />);

    await waitFor(() => {
      expect(screen.getByTestId("s12-shap-waterfall-chart")).toBeTruthy();
      expect(screen.getByTestId("s12-merton-card")).toBeTruthy();
      expect(screen.getByTestId("s12-anomaly-card")).toBeTruthy();
    });

    expect(
      within(screen.getByTestId("s12-merton-card")).getAllByText(/2,84\s*σ/).length,
    ).toBeGreaterThanOrEqual(1);
    expect(within(screen.getByTestId("s12-merton-card")).getByText(/0,23%/)).toBeTruthy();
    expect(within(screen.getByTestId("s12-merton-card")).getByText(/31,2%/)).toBeTruthy();
    expect(within(screen.getByTestId("s12-anomaly-card")).getByText(/96,4%/)).toBeTruthy();
    expect(within(screen.getByTestId("s12-anomaly-card")).getByText(/Bất thường thống kê/)).toBeTruthy();
    expect(screen.getByTestId("s12-merton-source-btn").props.hitSlop).toEqual({
      top: 6,
      bottom: 6,
      left: 4,
      right: 4,
    });

    await fireEvent.press(screen.getByTestId("s08-model-inspect-btn"));
    await waitFor(() => {
      expect(screen.getByTestId("s15-source-drawer")).toBeTruthy();
    });
    expect(lineageCalls.length).toBe(0);

    await fireEvent.press(screen.getByTestId("s15-source-drawer-close-btn"));
    await waitFor(() => {
      expect(screen.queryByTestId("s15-source-drawer")).toBeNull();
    });

    // Non-catalog anomaly driver MUST open kind: "model" with 0 /lineage calls (preventing 422)
    await fireEvent.press(screen.getByTestId("s12-anomaly-driver-1"));
    await waitFor(() => {
      expect(screen.getByTestId("s15-source-drawer")).toBeTruthy();
    });
    expect(lineageCalls.length).toBe(0);

    await fireEvent.press(screen.getByTestId("s15-source-drawer-close-btn"));
    await waitFor(() => {
      expect(screen.queryByTestId("s15-source-drawer")).toBeNull();
    });

    // Catalog-eligible anomaly driver (roe_total) opens /lineage cleanly
    await fireEvent.press(screen.getByTestId("s12-anomaly-driver-0"));
    await waitFor(() => {
      expect(lineageCalls.length).toBe(1);
    });
    expect(lineageCalls[0]).toContain("/api/v1/companies/DGC/lineage?ratio_name=roe_total");

    // Zero-debt Merton fallback state renders clearly
    const zeroDebtScreen = await renderWithProviders(
      <ModelTab
        ticker="DGC"
        periodType="QUARTER"
        latestMl={SAMPLE_DGC_PROFILE.ml_scores[0]}
        marketOverlay={{
          ...RICH_OVERLAY,
          latest_valuation: {
            ...RICH_OVERLAY.latest_valuation,
            merton_dtd: null,
            naive_edf: null,
            dtd_flag: "ZERO_FINANCIAL_DEBT",
          },
        }}
        anomalyDrivers={SAMPLE_DGC_ANOMALIES}
        onOpenModelSource={jest.fn()}
        onOpenSource={jest.fn()}
      />,
    );
    expect(
      zeroDebtScreen.getAllByText("Không có nợ vay tài chính").length,
    ).toBeGreaterThanOrEqual(1);
  });

  it("renders S13 FilingsTab with audit opinion, restatement reason, PIT dates, and ZERO fake PDF links", async () => {
    const onOpenSource = jest.fn();
    const screen = await renderWithProviders(
      <FilingsTab
        ticker="DGC"
        periodType="QUARTER"
        filings={RICH_FILINGS.items}
        isLoading={false}
        isError={false}
        onRetry={jest.fn()}
        onOpenSource={onOpenSource}
      />,
    );

    expect(screen.getByTestId("s08-filings-panel")).toBeTruthy();
    expect(screen.getByTestId("s08-filing-row-0")).toBeTruthy();
    expect(screen.getByTestId("s08-filing-row-1")).toBeTruthy();
    expect(screen.getByText(/Điều chỉnh phân loại phải thu dài hạn/)).toBeTruthy();
    expect(screen.queryByText(/Lý do điều chỉnh: ORIGINAL/)).toBeNull();
    expect(screen.getByText(/Ý kiến ngoại trừ/)).toBeTruthy();
    expect(screen.getAllByText(/Có điều chỉnh hồi tố/).length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText(/31\/03\/2026/)).toBeTruthy();

    // Never fabricate PDF download buttons or fake .pdf URLs
    const serialized = JSON.stringify(screen.toJSON());
    expect(serialized).not.toMatch(/https?:\/\/[^\s"]+\.pdf/i);
    expect(screen.queryByText(/Tải PDF gốc/i)).toBeNull();

    // Filter to restatements only (with >=44pt hitSlop)
    expect(screen.getByTestId("s13-filter-all").props.hitSlop).toEqual({
      top: 6,
      bottom: 6,
      left: 4,
      right: 4,
    });
    await fireEvent.press(screen.getByTestId("s13-filter-restated"));
    expect(screen.queryByText(/FILING-DGC-2026Q1/)).toBeNull();
    expect(screen.getByText(/FILING-DGC-2025Q4-REV/)).toBeTruthy();

    await fireEvent.press(screen.getByTestId("s08-filing-row-0"));
    expect(onOpenSource).toHaveBeenCalledWith(
      expect.objectContaining({
        kind: "statement_row",
        ticker: "DGC",
      }),
    );
  });

  it("embeds real base64 Vietnamese woff2 subsets and builds XSS-safe Forced-Light A4 HTML with 0 external CDNs", () => {
    const fontUris = [
      IBM_PLEX_SANS_VIETNAMESE_400_WOFF2,
      IBM_PLEX_SANS_VIETNAMESE_600_WOFF2,
      IBM_PLEX_SANS_VIETNAMESE_700_WOFF2,
      IBM_PLEX_SANS_LATIN_400_WOFF2,
      IBM_PLEX_SANS_LATIN_600_WOFF2,
      IBM_PLEX_SANS_LATIN_700_WOFF2,
      IBM_PLEX_MONO_VIETNAMESE_500_WOFF2,
      IBM_PLEX_MONO_VIETNAMESE_700_WOFF2,
      IBM_PLEX_MONO_LATIN_500_WOFF2,
      IBM_PLEX_MONO_LATIN_700_WOFF2,
    ];
    for (const uri of fontUris) {
      expect(uri.startsWith("data:font/woff2;base64,")).toBe(true);
      const b64 = uri.slice("data:font/woff2;base64,".length);
      const decoded = Buffer.from(b64, "base64");
      expect(decoded.subarray(0, 4).toString("ascii")).toBe("wOF2");
    }

    const html = buildTearSheetHtml({
      profile: {
        ...SAMPLE_DGC_PROFILE,
        company_name_vn: 'CTCP Hóa chất <script>alert("xss")</script> Đức Giang',
        latest_quality_status: "MIXED_TAXONOMY",
        ml_scores: [
          {
            ...SAMPLE_DGC_PROFILE.ml_scores[0],
            relative_risk_lift: 2.4,
          },
          ...SAMPLE_DGC_PROFILE.ml_scores.slice(1),
        ],
      },
      scope: "CONSOLIDATED",
      periodType: "QUARTER",
      periodEndDate: "2026-03-31",
      exchange: "HOSE",
      sectorLabel: "Hóa chất · Hóa chất cơ bản",
      benchmarks: SAMPLE_DGC_SUMMARY.items,
      filings: RICH_FILINGS.items,
      marketOverlay: RICH_OVERLAY,
    });

    expect(html).toContain("@font-face");
    expect(html).toContain("data:font/woff2;base64,");
    expect(html).not.toMatch(/fonts\.googleapis\.com|fonts\.gstatic\.com|https?:\/\//i);
    expect(html).not.toContain('class="eyebrow"');
    expect(html).not.toContain("text-transform: uppercase");
    expect(html).toContain('<span class="exchange-pill mono">HOSE</span>');
    expect(html).toContain("Hóa chất · Hóa chất cơ bản");
    expect(html).toContain("2,4× TB thị trường");
    expect(html).toContain("shap-narrative");
    expect(html).toContain("flag-item");
    expect(html).toContain("Trung bình");
    expect(html).toContain(LIGHT_COLORS.surface.surface);
    expect(html).toContain(LIGHT_COLORS.brand.primary);
    expect(html).toContain(COMPLIANCE_DISCLAIMER_VI);
    expect(html).toContain("TT99/2025");
    expect(html).not.toContain("<script>");
    expect(html).toContain("&lt;script&gt;");
    expect(html).toContain("<svg");

    // Zero-delta SHAP bar renders width="0" (never clamped to 4px)
    const zeroShapHtml = buildTearSheetHtml({
      profile: {
        ...SAMPLE_DGC_PROFILE,
        ml_scores: [
          {
            ...SAMPLE_DGC_PROFILE.ml_scores[0],
            shap_top_drivers: {
              base_value: 0.05,
              prediction_score: 0.05,
              other_features_delta: 0,
              top_risk_increasing: [{ feature: "dso", display_name_vn: "DSO", shap_delta: 0 }],
              top_risk_decreasing: [],
            },
          },
        ],
      },
      scope: "CONSOLIDATED",
      periodType: "QUARTER",
      periodEndDate: "2026-03-31",
    });
    expect(zeroShapHtml).toContain('width="0"');
  });

  it("supports authenticated binary XLSX download with Bearer + snapshot pin + single-flight refresh", async () => {
    setPinnedSnapshotId("snap-pin-xlsx");
    let currentToken = "expired-token";
    let refreshCalls = 0;

    configureApiAuthHandlers({
      getAccessToken: () => currentToken,
      refreshAccessToken: async () => {
        refreshCalls += 1;
        currentToken = "fresh-token";
        return currentToken;
      },
    });

    const authHeaders: string[] = [];
    const pinHeaders: (string | null)[] = [];
    global.fetch = jest.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const headers = new Headers(init?.headers);
      authHeaders.push(headers.get("Authorization") ?? "");
      pinHeaders.push(headers.get(PIN_SNAPSHOT_HEADER_NAME));
      expect(init?.credentials).toBe("omit");
      expect(headers.get("X-Requested-With")).toBe("FinIntel-Mobile");

      if (authHeaders.length === 1) {
        return makeJsonResponse(401, { detail: "Token expired" });
      }
      return new Response(makeXlsxBytes(), {
        status: 200,
        headers: {
          "Content-Type":
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
          "Content-Disposition": 'attachment; filename="finintel-DGC-2026-03-31.xlsx"',
        },
      });
    }) as typeof fetch;

    const pathStr = buildCompanyXlsxExportPath("dgc", {
      scope: "CONSOLIDATED",
      periodType: "QUARTER",
      periodsLimit: 20,
      periodEndDate: "2026-03-31",
    });
    expect(pathStr).toBe(
      "/api/v3/exports/companies/DGC.xlsx?statement_scope=CONSOLIDATED&period_type=QUARTER&periods_limit=20&period_end_date=2026-03-31",
    );

    const res = await apiRequestBinary(pathStr);
    expect(refreshCalls).toBe(1);
    expect(authHeaders).toEqual(["Bearer expired-token", "Bearer fresh-token"]);
    expect(pinHeaders).toEqual(["snap-pin-xlsx", "snap-pin-xlsx"]);
    expect(res.data.byteLength).toBe(8);
    expect(res.filename).toBe("finintel-DGC-2026-03-31.xlsx");
  });

  it("executes native & web Tear-Sheet export adapters cleanly without crashes", async () => {
    const pdfRes = await exportTearSheetPdf({ ticker: "DGC", html: "<html><body>DGC</body></html>" });
    expect(Print.printToFileAsync).toHaveBeenCalledTimes(1);
    expect(Sharing.shareAsync).toHaveBeenCalledWith(
      "file:///cache/tear-sheet-DGC.pdf",
      expect.objectContaining({ mimeType: "application/pdf" }),
    );
    expect(pdfRes.status).toBe("shared");

    global.fetch = jest.fn(async () => {
      return new Response(makeXlsxBytes(), {
        status: 200,
        headers: {
          "Content-Type":
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
          "Content-Disposition": 'attachment; filename="finintel-DGC-test.xlsx"',
        },
      });
    }) as typeof fetch;

    const xlsxRes = await exportCompanyXlsxFile({
      ticker: "DGC",
      scope: "CONSOLIDATED",
      periodType: "QUARTER",
      periodEndDate: "2026-03-31",
    });
    expect(FileSystem.writeAsStringAsync).toHaveBeenCalledWith(
      "file:///cache/finintel-DGC-test.xlsx",
      expect.any(String),
      { encoding: FileSystem.EncodingType.Base64 },
    );
    expect(xlsxRes.filename).toBe("finintel-DGC-test.xlsx");

    // Web adapter fallback handles headless document absence gracefully
    const webPdf = await WebExportModule.exportTearSheetPdf({
      ticker: "DGC",
      html: "<html><body>DGC</body></html>",
    });
    expect(["printed", "downloaded"]).toContain(webPdf.status);

    const webXlsx = await WebExportModule.exportCompanyXlsxFile({
      ticker: "DGC",
      scope: "CONSOLIDATED",
      periodType: "QUARTER",
      periodEndDate: "2026-03-31",
    });
    expect(webXlsx.status).toBe("downloaded");
    expect(webXlsx.filename).toBe("finintel-DGC-test.xlsx");
  });

  it("renders S14 TearSheetScreen in Forced-Light preview, gates Guest XLSX to /(auth)/login, and handles 401/429/503 + EXCLUDED", async () => {
    jest.spyOn(SessionModule, "useSession").mockReturnValue(makeSessionMock("guest"));
    global.fetch = jest.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes("/api/v1/companies/DGC/profile")) {
        return makeJsonResponse(200, SAMPLE_DGC_PROFILE);
      }
      if (url.includes("/api/v2/companies/DGC/filings")) {
        return makeJsonResponse(200, RICH_FILINGS);
      }
      if (url.includes("/api/v2/companies/DGC/benchmarks/summary")) {
        return makeJsonResponse(200, SAMPLE_DGC_SUMMARY);
      }
      if (url.includes("/api/v2/companies/DGC/market-overlay")) {
        return makeJsonResponse(200, RICH_OVERLAY);
      }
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
      return makeJsonResponse(200, {});
    }) as typeof fetch;

    const guestScreen = await renderWithProviders(<TearSheetRoute />, "dark");

    await waitFor(() => {
      expect(guestScreen.getByTestId("s14-tear-sheet-preview")).toBeTruthy();
      expect(guestScreen.getByTestId("s14-pit-valuation-strip")).toBeTruthy();
      expect(guestScreen.getByTestId("s14-shap-narrative")).toBeTruthy();
      expect(guestScreen.getByTestId("s14-red-flags-list")).toBeTruthy();
      expect(guestScreen.getByText(/DGC \(HOSE\)/)).toBeTruthy();
    });
    expect(guestScreen.getByText(/Hóa chất · Hóa chất cơ bản/)).toBeTruthy();
    expect(within(guestScreen.getByTestId("s14-pit-valuation-strip")).getByText("Giá thực tế")).toBeTruthy();
    expect(within(guestScreen.getByTestId("s14-pit-valuation-strip")).getByText("Vốn hóa PIT")).toBeTruthy();
    expect(within(guestScreen.getByTestId("s14-pit-valuation-strip")).getByText("Merton DTD")).toBeTruthy();

    // Forced-Light A4 paper surface even in dark mode
    const previewStyle = guestScreen.getByTestId("s14-a4-paper").props.style;
    expect(JSON.stringify(previewStyle)).toContain(LIGHT_COLORS.surface.surface);

    // PDF export works for Guest
    await fireEvent.press(guestScreen.getByTestId("s14-export-pdf-btn"));
    await waitFor(() => {
      expect(Print.printToFileAsync).toHaveBeenCalledTimes(1);
    });

    // Guest XLSX CTA navigates to /(auth)/login
    expect(guestScreen.getByTestId("s14-xlsx-auth-cta")).toBeTruthy();
    await fireEvent.press(guestScreen.getByTestId("s14-export-xlsx-btn"));
    await waitFor(() => {
      expect(guestScreen.getByTestId("toast-snackbar")).toBeTruthy();
    });
    await fireEvent.press(guestScreen.getByTestId("s14-xlsx-login-btn"));
    expect(mockRouter.push).toHaveBeenCalledWith("/(auth)/login");

    // Authenticated error codes 429, 503, 401 & 200 success
    jest
      .spyOn(SessionModule, "useSession")
      .mockReturnValue(makeSessionMock("authenticated", SAMPLE_USER));
    let xlsxAttempt = 0;
    global.fetch = jest.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes("/api/v1/companies/DGC/profile")) {
        return makeJsonResponse(200, SAMPLE_DGC_PROFILE);
      }
      if (url.includes("/api/v2/companies/DGC/filings")) {
        return makeJsonResponse(200, RICH_FILINGS);
      }
      if (url.includes("/api/v2/companies/DGC/benchmarks/summary")) {
        return makeJsonResponse(200, SAMPLE_DGC_SUMMARY);
      }
      if (url.includes("/api/v2/companies/DGC/market-overlay")) {
        return makeJsonResponse(200, RICH_OVERLAY);
      }
      if (url.includes("/api/v3/exports/companies/DGC.xlsx")) {
        xlsxAttempt += 1;
        if (xlsxAttempt === 1) {
          return makeJsonResponse(429, { detail: "Daily Excel export quota exceeded." });
        }
        if (xlsxAttempt === 2) {
          return makeJsonResponse(503, { detail: "Export concurrency bulkhead saturated." });
        }
        if (xlsxAttempt === 3) {
          return makeJsonResponse(401, { detail: "Authentication required" });
        }
        return new Response(makeXlsxBytes(), {
          status: 200,
          headers: {
            "Content-Type":
              "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            "Content-Disposition": 'attachment; filename="finintel-DGC-2026Q1.xlsx"',
          },
        });
      }
      return makeJsonResponse(404, {});
    }) as typeof fetch;

    const authScreen = await renderWithProviders(<TearSheetScreen ticker="DGC" />, "light");
    await waitFor(() => {
      expect(authScreen.getByTestId("s14-export-xlsx-btn")).toBeTruthy();
    });

    // 429 Quota toast (no raw HTTP status leaks)
    await fireEvent.press(authScreen.getByTestId("s14-export-xlsx-btn"));
    await waitFor(() => {
      expect(within(authScreen.getByTestId("toast-snackbar")).getByText(/hạn mức/i)).toBeTruthy();
    });
    expect(authScreen.queryByText(/HTTP 429/)).toBeNull();

    // 503 Bulkhead toast & banner (no raw HTTP status leaks)
    await fireEvent.press(authScreen.getByTestId("s14-export-xlsx-btn"));
    await waitFor(() => {
      expect(within(authScreen.getByTestId("toast-snackbar")).getByText(/bận/i)).toBeTruthy();
    });
    expect(authScreen.queryByText(/HTTP 503/)).toBeNull();

    // 401 Auth CTA (no raw HTTP status leaks)
    await fireEvent.press(authScreen.getByTestId("s14-export-xlsx-btn"));
    await waitFor(() => {
      expect(authScreen.getByTestId("s14-xlsx-login-btn")).toBeTruthy();
    });
    expect(authScreen.queryByText(/HTTP 401/)).toBeNull();

    // Deep-linked Tear-Sheet back fallback replaces to /companies/DGC when !router.canGoBack()
    mockRouter.canGoBack.mockReturnValueOnce(false);
    await fireEvent.press(authScreen.getByTestId("top-bar-back-btn"));
    expect(mockRouter.replace).toHaveBeenCalledWith("/companies/DGC");

    // 200 Success
    await fireEvent.press(authScreen.getByTestId("s14-export-xlsx-btn"));
    await waitFor(() => {
      expect(
        within(authScreen.getByTestId("toast-snackbar")).getByText(/finintel-DGC-2026Q1\.xlsx/),
      ).toBeTruthy();
    });

    // EXCLUDED entity guard (VCB) + gated /filings
    const vcbRequestedUrls: string[] = [];
    global.fetch = jest.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      vcbRequestedUrls.push(url);
      if (url.includes("/api/v1/companies/VCB/profile")) {
        return makeJsonResponse(200, SAMPLE_VCB_PROFILE);
      }
      return makeJsonResponse(404, {});
    }) as typeof fetch;

    const vcbScreen = await renderWithProviders(<TearSheetScreen ticker="VCB" />);
    await waitFor(() => {
      expect(vcbScreen.getByTestId("s08-financial-institution-notice")).toBeTruthy();
    });
    expect(vcbScreen.queryByTestId("s14-export-pdf-btn")).toBeNull();
    expect(vcbRequestedUrls.some((u) => u.includes("/filings"))).toBe(false);
  });

  it("handles loading, error+retry, and empty states cleanly across S12, S13, S14 and round-trips base64", async () => {
    jest.spyOn(SessionModule, "useSession").mockReturnValue(makeSessionMock("guest"));
    const { arrayBufferToBase64, resolveHtmlFallbackFilename } = require("@/screens/company/tear-sheet-export-shared") as typeof import("@/screens/company/tear-sheet-export-shared");
    const sampleBytes = makeXlsxBytes();
    expect(arrayBufferToBase64(sampleBytes.buffer as ArrayBuffer)).toBe(
      Buffer.from(sampleBytes).toString("base64"),
    );
    expect(resolveHtmlFallbackFilename("../dgc?x=1")).toBe("finintel-DGCX1-tear-sheet.html");

    const onRetryFilings = jest.fn();
    const filingsError = await renderWithProviders(
      <FilingsTab
        ticker="DGC"
        periodType="QUARTER"
        filings={[]}
        isLoading={false}
        isError
        errorMessage="Lỗi mạng"
        onRetry={onRetryFilings}
        onOpenSource={jest.fn()}
      />,
    );
    await fireEvent.press(filingsError.getByText("Thử lại"));
    expect(onRetryFilings).toHaveBeenCalledTimes(1);

    const filingsEmpty = await renderWithProviders(
      <FilingsTab
        ticker="DGC"
        periodType="QUARTER"
        filings={[]}
        isLoading={false}
        isError={false}
        onRetry={jest.fn()}
        onOpenSource={jest.fn()}
      />,
    );
    expect(filingsEmpty.getByText("Chưa có hồ sơ công bố")).toBeTruthy();

    const onRetryMerton = jest.fn();
    const onRetryAnomaly = jest.fn();
    const modelError = await renderWithProviders(
      <ModelTab
        ticker="DGC"
        periodType="QUARTER"
        latestMl={{
          ...SAMPLE_DGC_PROFILE.ml_scores[0],
          shap_top_drivers: null,
          shap_top_drivers_json: JSON.stringify(SAMPLE_DGC_PROFILE.ml_scores[0].shap_top_drivers),
        }}
        marketOverlayError
        marketOverlayErrorMessage="Lỗi Merton"
        onRetryMarketOverlay={onRetryMerton}
        anomalyDriversError
        anomalyDriversErrorMessage="Lỗi Anomaly"
        onRetryAnomalyDrivers={onRetryAnomaly}
        onOpenModelSource={jest.fn()}
        onOpenSource={jest.fn()}
      />,
    );
    expect(modelError.getByTestId("s12-shap-waterfall-chart")).toBeTruthy();
    await fireEvent.press(modelError.getByTestId("s12-merton-error-retry"));
    await fireEvent.press(modelError.getByTestId("s12-anomaly-error-retry"));
    expect(onRetryMerton).toHaveBeenCalledTimes(1);
    expect(onRetryAnomaly).toHaveBeenCalledTimes(1);

    const invalidTearSheet = await renderWithProviders(<TearSheetScreen ticker="invalid!" />);
    expect(invalidTearSheet.getByText("Mã chứng khoán không hợp lệ")).toBeTruthy();

    // Negative-equity flags on ratio row & Merton pb_flag render "N/A · VCSH âm" in both HTML & Preview
    const negEquityProfile = {
      ...SAMPLE_DGC_PROFILE,
      ratios_table: [
        {
          period_end_date: "2026-03-31",
          roe_total: -1.42,
          roe_total_flag: "NEGATIVE_OR_ZERO_EQUITY",
        },
      ],
    };
    const negOverlay = {
      ...RICH_OVERLAY,
      latest_valuation: {
        ...RICH_OVERLAY.latest_valuation,
        pb_ratio: -2.1,
        pb_flag: "NEGATIVE_OR_ZERO_EQUITY",
      },
    };
    const negHtml = buildTearSheetHtml({
      profile: negEquityProfile,
      scope: "CONSOLIDATED",
      periodType: "QUARTER",
      periodEndDate: "2026-03-31",
      benchmarks: SAMPLE_DGC_SUMMARY.items,
      filings: [
        {
          ...SAMPLE_DGC_FILINGS.items[0],
          audit_status: "UNAUDITED",
          audit_opinion: "NOT_APPLICABLE",
          revision_reason: "ORIGINAL",
        },
      ],
      marketOverlay: negOverlay,
    });
    expect(negHtml.match(/N\/A · VCSH âm/g)?.length).toBe(2);
    expect(negHtml).not.toContain("Điều chỉnh hồ sơ: ORIGINAL");
    expect(negHtml).not.toContain("Không áp dụng kiểm toán");

    global.fetch = jest.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes("/api/v1/companies/DGC/profile")) {
        return makeJsonResponse(200, negEquityProfile);
      }
      if (url.includes("/api/v2/companies/DGC/filings")) {
        return makeJsonResponse(200, RICH_FILINGS);
      }
      if (url.includes("/api/v2/companies/DGC/benchmarks/summary")) {
        return makeJsonResponse(200, SAMPLE_DGC_SUMMARY);
      }
      if (url.includes("/api/v2/companies/DGC/market-overlay")) {
        return makeJsonResponse(200, negOverlay);
      }
      return makeJsonResponse(200, {});
    }) as typeof fetch;

    const negPreview = await renderWithProviders(<TearSheetScreen ticker="DGC" />);
    await waitFor(() => {
      expect(negPreview.getAllByText(/N\/A · VCSH âm/).length).toBeGreaterThanOrEqual(2);
    });
    expect(negPreview.queryByText(/FININTEL ·/)).toBeNull();
    expect(negPreview.getByText("Vùng an toàn")).toBeTruthy();
    expect(negPreview.getByText("Vùng an toàn").props.numberOfLines).toBe(2);
    expect(negPreview.getByText("Bình thường")).toBeTruthy();
    expect(negPreview.getByText("Bình thường").props.numberOfLines).toBe(2);

    await fireEvent.press(negPreview.getByTestId("s14-export-xlsx-btn"));
    await waitFor(() => {
      expect(negPreview.getByTestId("toast-snackbar")).toBeTruthy();
    });
    expect(negPreview.queryByText(/\/api\/v3\/exports/)).toBeNull();
  });

  it("enforces zero hardcoded hex colors across S12-S14 source and route files", () => {
    const mobileRoot = path.resolve(__dirname, "..");
    const checkedFiles = [
      path.join(mobileRoot, "app", "companies", "[ticker]", "tear-sheet.tsx"),
      path.join(mobileRoot, "src", "components", "charts", "shap-waterfall-svg.tsx"),
      path.join(mobileRoot, "src", "screens", "company", "company-dossier-utils.ts"),
      path.join(mobileRoot, "src", "screens", "company", "tabs", "model-tab.tsx"),
      path.join(mobileRoot, "src", "screens", "company", "tabs", "filings-tab.tsx"),
      path.join(mobileRoot, "src", "screens", "company", "tear-sheet-html.ts"),
      path.join(mobileRoot, "src", "screens", "company", "tear-sheet-export.ts"),
      path.join(mobileRoot, "src", "screens", "company", "tear-sheet-export.web.ts"),
      path.join(mobileRoot, "src", "screens", "company", "tear-sheet-export-shared.ts"),
      path.join(mobileRoot, "src", "screens", "company", "tear-sheet-screen.tsx"),
    ];
    for (const filePath of checkedFiles) {
      const content = fs.readFileSync(filePath, "utf8");
      expect(content).not.toMatch(/#[0-9a-fA-F]{3,8}\b/);
    }
  });

  it("aligns Tear-Sheet pe_flag ('OK' | 'VALID') and pb_flag ('NEGATIVE_EQUITY' | 'NEGATIVE_DENOMINATOR') across HTML and preview (D14)", () => {
    const okValuationHtml = buildTearSheetHtml({
      profile: SAMPLE_DGC_PROFILE,
      scope: "CONSOLIDATED",
      periodType: "QUARTER",
      periodEndDate: "2026-03-31",
      benchmarks: SAMPLE_DGC_SUMMARY.items,
      filings: SAMPLE_DGC_FILINGS.items,
      marketOverlay: {
        ...RICH_OVERLAY,
        latest_valuation: {
          ...RICH_OVERLAY.latest_valuation,
          pe_ttm: 14.25,
          pe_flag: "OK",
          pb_ratio: 2.35,
          pb_flag: "OK",
        },
      },
    });
    expect(okValuationHtml).toContain("14,25×");
    expect(okValuationHtml).toContain("2,35×");

    const negDenomHtml = buildTearSheetHtml({
      profile: SAMPLE_DGC_PROFILE,
      scope: "CONSOLIDATED",
      periodType: "QUARTER",
      periodEndDate: "2026-03-31",
      benchmarks: SAMPLE_DGC_SUMMARY.items,
      filings: SAMPLE_DGC_FILINGS.items,
      marketOverlay: {
        ...RICH_OVERLAY,
        latest_valuation: {
          ...RICH_OVERLAY.latest_valuation,
          pe_ttm: -8.5,
          pe_flag: "NEGATIVE_DENOMINATOR",
          pb_ratio: -1.4,
          pb_flag: "NEGATIVE_EQUITY",
        },
      },
    });
    expect(negDenomHtml).not.toContain("8,50×");
    expect(negDenomHtml).toContain("N/A · VCSH âm");
  });
});
