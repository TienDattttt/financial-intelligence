import fs from "node:fs";
import path from "node:path";
import React from "react";
import { Text } from "react-native";
import { act, fireEvent, render, waitFor } from "@testing-library/react-native";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

import { resetApiClientForTests } from "@/api/client";
import { NetworkProvider } from "@/cache/network-context";
import { isPublicPersistableQueryKey } from "@/cache/public-cache-policy";
import { COMPLIANCE_DISCLAIMER_VI } from "@/compliance/legal";
import { ToastProvider } from "@/components";
import { GlobalContextProvider } from "@/context/global-context";
import { OverlayProvider } from "@/screens/overlays/overlay-provider";
import { ThemeProvider } from "@/theme/theme-context";
import type { components } from "@/types/api.generated";

import {
  SCREENER_PAGE_LIMIT,
  SCREENER_SEARCH_MAX_LENGTH,
  buildScreenerPath,
  buildScreenerQueryKey,
  buildScreenerQueryParams,
  createInitialScreenerFilters,
} from "@/api/queries/screener";
import {
  DEFAULT_MIN_COL_WIDTH,
  PinnedDataTable,
  resolvePinnedColumnWidth,
  type PinnedTableColumn,
} from "@/components/pinned-data-table";
import { ScreenerScreen } from "@/screens/screener";
import ScreenerTabScreen from "../app/(tabs)/screener";

const MOBILE_ROOT = path.resolve(__dirname, "..");

const mockRouter = {
  push: jest.fn(),
  replace: jest.fn(),
  back: jest.fn(),
  canGoBack: jest.fn(() => true),
  setParams: jest.fn(),
};

let mockSearchParams: {
  sector?: string | string[];
  exchange?: string | string[];
  q?: string | string[];
  altman_zone?: string | string[];
  beneish_flag?: string | string[];
  min_f_score?: string | string[];
  risk_tiers?: string | string[];
} = {};

jest.mock("expo-router", () => ({
  useRouter: () => mockRouter,
  usePathname: () => "/(tabs)/screener",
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

const mockSheetPresent = jest.fn();
const mockSheetDismiss = jest.fn();

jest.mock("@gorhom/bottom-sheet", () => {
  const ReactActual = require("react") as typeof import("react");
  const { ScrollView, TextInput, View: RNView } = require("react-native");

  const BottomSheetModal = ReactActual.forwardRef<
    { present: () => void; dismiss: () => void; snapToIndex: () => void; close: () => void },
    {
      children?: React.ReactNode;
      onDismiss?: () => void;
      containerComponent?: (props: { children?: React.ReactNode }) => React.ReactElement;
    }
  >((props, ref) => {
    ReactActual.useImperativeHandle(ref, () => ({
      present: () => {
        mockSheetPresent();
      },
      dismiss: () => {
        mockSheetDismiss();
        props.onDismiss?.();
      },
      snapToIndex: jest.fn(),
      close: () => {
        mockSheetDismiss();
        props.onDismiss?.();
      },
    }));
    const inner = ReactActual.createElement(
      RNView,
      { testID: "mock-bottom-sheet-modal" },
      props.children,
    );
    return props.containerComponent ? props.containerComponent({ children: inner }) : inner;
  });

  const BottomSheetTextInput = ReactActual.forwardRef<
    React.ElementRef<typeof TextInput>,
    React.ComponentProps<typeof TextInput>
  >((props, ref) =>
    ReactActual.createElement(TextInput, {
      ...props,
      ref,
      "data-bottom-sheet-input": "true",
    }),
  );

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

jest.mock("@shopify/react-native-skia", () => {
  const ReactActual = require("react") as typeof import("react");
  const { View: RNView } = require("react-native");
  const makeMockNode = (name: string) =>
    function SkiaMockNode(props: Record<string, unknown>) {
      return ReactActual.createElement(RNView, {
        ...props,
        testID: (props.testID as string | undefined) ?? `skia-${name}`,
      });
    };
  return {
    Canvas: makeMockNode("canvas"),
    Circle: makeMockNode("circle"),
    Line: makeMockNode("line"),
    RoundedRect: makeMockNode("rounded-rect"),
    Group: makeMockNode("group"),
    vec: (x: number, y: number) => ({ x, y }),
  };
});

jest.mock("@shopify/flash-list", () => {
  const ReactActual = require("react") as typeof import("react");
  const { FlatList } = require("react-native");
  return {
    FlashList: ReactActual.forwardRef((props: Record<string, unknown>, ref: unknown) =>
      ReactActual.createElement(FlatList, {
        initialNumToRender: 120,
        maxToRenderPerBatch: 120,
        ...props,
        ref,
      }),
    ),
  };
});

type ScreenerItem = components["schemas"]["ScreenerItem"];
type ScreenerResponse = components["schemas"]["ScreenerResponse"];
type MetaPeriodsResponse = components["schemas"]["MetaPeriodsResponse"];

function makeScreenerItem(overrides: Partial<ScreenerItem> & { ticker: string }): ScreenerItem {
  return {
    issuer_id: `id-${overrides.ticker}`,
    company_name_vn: `Công ty ${overrides.ticker}`,
    exchange: "HOSE",
    accounting_regime: "CORPORATE",
    icb_code_level2: "1300",
    icb_name_level2: "Hóa chất",
    statement_scope: "CONSOLIDATED",
    period_type: "QUARTER",
    period_end_date: "2026-03-31",
    roe_total: 0.184,
    roe_total_flag: null,
    debt_to_equity: 0.72,
    red_flag_count: 1,
    critical_red_flag_count: 0,
    altman_z_double_prime: 4.25,
    altman_zone: "SAFE_ZONE",
    piotroski_f_score: 7,
    beneish_m8_score: -2.35,
    beneish_flag: "VALID",
    calibrated_distress_prob: 0.042,
    risk_tier: "R2",
    ...overrides,
  };
}

const NAMED_SAMPLE_ITEMS_PAGE_1: ScreenerItem[] = [
  makeScreenerItem({
    ticker: "DGC",
    company_name_vn: "Tập đoàn Hóa chất Đức Giang",
    exchange: "HOSE",
    icb_code_level2: "1300",
    icb_name_level2: "Hóa chất",
    risk_tier: "R1",
    calibrated_distress_prob: 0.015,
    altman_z_double_prime: 6.4,
    piotroski_f_score: 8,
    roe_total: 0.285,
    roe_total_flag: null,
    debt_to_equity: 0.25,
    red_flag_count: 0,
  }),
  makeScreenerItem({
    ticker: "HPG",
    company_name_vn: "Tập đoàn Hòa Phát",
    exchange: "HOSE",
    icb_code_level2: "1700",
    icb_name_level2: "Tài nguyên Cơ bản",
    risk_tier: "R2",
    calibrated_distress_prob: 0.048,
    altman_z_double_prime: 3.1,
    piotroski_f_score: 7,
    roe_total: 0.142,
    roe_total_flag: null,
    debt_to_equity: 0.91,
    red_flag_count: 1,
  }),
  makeScreenerItem({
    ticker: "NEG",
    company_name_vn: "Doanh nghiệp VCSH âm",
    exchange: "HNX",
    icb_code_level2: "8600",
    icb_name_level2: "Bất động sản",
    risk_tier: "R5",
    calibrated_distress_prob: 0.412,
    altman_z_double_prime: -1.4,
    piotroski_f_score: 2,
    roe_total: null,
    roe_total_flag: "NEGATIVE_OR_ZERO_EQUITY",
    debt_to_equity: null,
    red_flag_count: 5,
    critical_red_flag_count: 2,
  }),
  makeScreenerItem({
    ticker: "MIS",
    company_name_vn: "Doanh nghiệp thiếu dữ liệu ROE",
    exchange: "UPCOM",
    icb_code_level2: "2300",
    icb_name_level2: "Xây dựng và Vật liệu",
    risk_tier: "R3",
    calibrated_distress_prob: 0.125,
    altman_z_double_prime: 1.85,
    piotroski_f_score: 5,
    roe_total: null,
    roe_total_flag: null,
    debt_to_equity: 1.4,
    red_flag_count: 2,
  }),
  makeScreenerItem({
    ticker: "FPT",
    company_name_vn: "Công ty Cổ phần FPT",
    exchange: "HOSE",
    icb_code_level2: "9500",
    icb_name_level2: "Công nghệ thông tin",
    risk_tier: "R1",
    calibrated_distress_prob: 0.011,
    altman_z_double_prime: 7.2,
    piotroski_f_score: 8,
    roe_total: 0.261,
    debt_to_equity: 0.55,
    red_flag_count: 0,
  }),
  makeScreenerItem({
    ticker: "VNM",
    company_name_vn: "Sữa Việt Nam",
    exchange: "HOSE",
    icb_code_level2: "3500",
    icb_name_level2: "Thực phẩm và Đồ uống",
    risk_tier: "R1",
    calibrated_distress_prob: 0.014,
    altman_z_double_prime: 6.1,
    piotroski_f_score: 7,
    roe_total: 0.294,
    debt_to_equity: 0.3,
    red_flag_count: 0,
  }),
];

const SAMPLE_ITEMS_PAGE_1: ScreenerItem[] = [
  ...NAMED_SAMPLE_ITEMS_PAGE_1,
  ...Array.from({ length: 94 }, (_, idx) =>
    makeScreenerItem({
      ticker: `M${String(idx + 7).padStart(3, "0")}`,
      company_name_vn: `Doanh nghiệp mẫu ${idx + 7}`,
      icb_code_level2: "1300",
      risk_tier: "R2",
    }),
  ),
];

const SAMPLE_ITEMS_PAGE_2: ScreenerItem[] = [
  makeScreenerItem({
    ticker: "MWG",
    company_name_vn: "Thế Giới Di Động",
    exchange: "HOSE",
    icb_code_level2: "5300",
    icb_name_level2: "Bán lẻ",
    risk_tier: "R2",
    calibrated_distress_prob: 0.036,
    altman_z_double_prime: 3.9,
    piotroski_f_score: 6,
    roe_total: 0.135,
    debt_to_equity: 0.85,
  }),
];

const SAMPLE_META_PERIODS: MetaPeriodsResponse = {
  snapshot_id: "snap-2026-q1",
  published_at: "2026-04-15T08:00:00Z",
  available_periods: {
    CONSOLIDATED: { QUARTER: ["2026-03-31"], ANNUAL: ["2025-12-31"] },
  },
  sectors_level2: [
    { icb_code_level2: "8600", icb_name_level2: "Bất động sản", issuer_count: 112 },
    { icb_code_level2: "1300", icb_name_level2: "Hóa chất", issuer_count: 35 },
    { icb_code_level2: "9500", icb_name_level2: "Công nghệ thông tin", issuer_count: 28 },
  ],
  freshness: null,
};

function makeJsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: {
      "Content-Type": "application/json",
      "X-Snapshot-ID": "snap-2026-q1",
    },
  });
}

function makeTestQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: { retry: false, gcTime: 0 },
      mutations: { retry: false },
    },
  });
}

async function renderWithProviders(
  ui: React.ReactElement,
  options?: {
    queryClient?: QueryClient;
    theme?: "light" | "dark";
  },
) {
  const queryClient = options?.queryClient ?? makeTestQueryClient();
  return await render(
    <ThemeProvider initialPreference={options?.theme ?? "light"}>
      <GlobalContextProvider>
        <NetworkProvider>
          <QueryClientProvider client={queryClient}>
            <ToastProvider>
              <OverlayProvider>{ui}</OverlayProvider>
            </ToastProvider>
          </QueryClientProvider>
        </NetworkProvider>
      </GlobalContextProvider>
    </ThemeProvider>,
  );
}

describe("Screener query builder & public cache policy", () => {
  it("enforces limit=100 by default, clamps limit <= 200, and builds valid /api/v1/screener query params", () => {
    expect(SCREENER_PAGE_LIMIT).toBe(100);

    const baseFilters = createInitialScreenerFilters("8600");
    const params = buildScreenerQueryParams({
      scope: "CONSOLIDATED",
      periodType: "QUARTER",
      periodEndDate: "2026-03-31",
      filters: {
        ...baseFilters,
        exchange: "HOSE",
        riskTiers: ["R5", "R4"],
        altmanZone: "DISTRESS_ZONE",
        beneishFlag: "HIGH_MANIPULATION_RISK_SCREEN",
        minFScore: 6,
        minRoePct: 15,
        maxRoePct: 40,
        minDebtToEquity: 0.5,
        maxDebtToEquity: 2.5,
      },
      offset: 100,
      limit: 999,
    });

    expect(params.limit).toBe(200);
    expect(params.offset).toBe(100);
    expect(params.icb_code_level2).toBe("8600");
    expect(params.exchange).toBe("HOSE");
    expect(params.risk_tiers).toBe("R4,R5");
    expect(params.altman_zone).toBe("DISTRESS_ZONE");
    expect(params.beneish_flag).toBe("HIGH_MANIPULATION_RISK_SCREEN");
    expect(params.min_f_score).toBe(6);
    expect(params.min_roe_parent).toBeCloseTo(0.15);
    expect(params.max_roe_parent).toBeCloseTo(0.4);
    expect(params.min_debt_to_equity).toBe(0.5);
    expect(params.max_debt_to_equity).toBe(2.5);

    const longQueryParams = buildScreenerQueryParams({
      scope: "CONSOLIDATED",
      periodType: "QUARTER",
      filters: {
        ...baseFilters,
        q: "A".repeat(120),
      },
    });
    expect(SCREENER_SEARCH_MAX_LENGTH).toBe(80);
    expect(longQueryParams.q).toHaveLength(80);

    const pathStr = buildScreenerPath({ ...params, limit: SCREENER_PAGE_LIMIT });
    expect(pathStr).toContain("/api/v1/screener?");
    expect(pathStr).toContain("limit=100");
    expect(pathStr).toContain("offset=100");
    expect(pathStr).toContain("icb_code_level2=8600");

    const key = buildScreenerQueryKey("CONSOLIDATED", "QUARTER", null, baseFilters);
    expect(key[0]).toBe("screener");
    expect(isPublicPersistableQueryKey(key)).toBe(true);
  });
});

describe("PinnedDataTable component invariants", () => {
  interface DemoRow {
    id: string;
    name: string;
    pd: string;
  }

  const columns: readonly PinnedTableColumn<DemoRow>[] = [
    {
      key: "pd",
      label: "1Y PD",
      minWidth: 32,
      renderCell: (row) => row.pd,
    },
    {
      key: "extra",
      label: "Chỉ số",
      minWidth: 88,
      renderCell: (row) => `${row.pd} · ok`,
    },
  ];

  it("enforces minColWidth >= 72, maxFontSizeMultiplier=1.35 in compact cells, and opens Dynamic Type detail modal on row tap", async () => {
    expect(DEFAULT_MIN_COL_WIDTH).toBe(72);
    expect(resolvePinnedColumnWidth(32)).toBe(72);
    expect(resolvePinnedColumnWidth(undefined)).toBe(72);
    expect(resolvePinnedColumnWidth(96)).toBe(96);

    const rows: DemoRow[] = [
      { id: "DGC", name: "Hóa chất Đức Giang", pd: "1,5%" },
    ];

    const screen = await renderWithProviders(
      <PinnedDataTable
        testID="test-pinned-table"
        data={rows}
        keyExtractor={(row) => row.id}
        pinnedColumnHeader="Mã CK"
        renderPinnedCell={(row) => <Text>{row.id}</Text>}
        getRowTitle={(row) => `${row.id} · ${row.name}`}
        columns={columns}
      />,
    );

    const narrowColHeader = screen.getByTestId("test-pinned-table-col-header-pd");
    expect(narrowColHeader.props.style).toEqual(
      expect.arrayContaining([expect.objectContaining({ width: 72 })]),
    );

    const compactCellText = screen.getByTestId("test-pinned-table-cell-DGC-pd");
    expect(compactCellText.props.maxFontSizeMultiplier).toBe(1.35);

    await fireEvent.press(screen.getByTestId("test-pinned-table-row-pin-DGC"));
    expect(screen.getByTestId("test-pinned-table-detail-modal")).toBeTruthy();
    expect(screen.getByText("DGC · Hóa chất Đức Giang")).toBeTruthy();

    // Backdrop tap dismisses detail modal cleanly
    await fireEvent.press(screen.getByTestId("test-pinned-table-detail-backdrop"));
    expect(screen.queryByTestId("test-pinned-table-detail-modal")).toBeNull();
  });
});

describe("S06 ScreenerScreen & S07 FilterSheet", () => {
  let fetchSpy: jest.SpyInstance;

  beforeEach(() => {
    jest.clearAllMocks();
    resetApiClientForTests();
    mockSearchParams = {};

    fetchSpy = jest.spyOn(global, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : "";
      if (url.includes("/api/v2/meta/periods")) {
        return makeJsonResponse(SAMPLE_META_PERIODS);
      }
      if (url.includes("/api/v1/screener")) {
        const parsed = new URL(url, "http://localhost");
        const offset = Number(parsed.searchParams.get("offset") ?? "0");
        const sector = parsed.searchParams.get("icb_code_level2");
        const allItems =
          offset === 0
            ? sector
              ? SAMPLE_ITEMS_PAGE_1.filter((item) => item.icb_code_level2 === sector)
              : SAMPLE_ITEMS_PAGE_1
            : SAMPLE_ITEMS_PAGE_2;
        const payload: ScreenerResponse = {
          snapshot_id: "snap-2026-q1",
          statement_scope: "CONSOLIDATED",
          period_type: "QUARTER",
          period_end_date: "2026-03-31",
          total: sector ? allItems.length : 101,
          limit: SCREENER_PAGE_LIMIT,
          offset,
          items: allItems,
        };
        return makeJsonResponse(payload);
      }
      return makeJsonResponse({}, 404);
    });
  });

  afterEach(() => {
    fetchSpy.mockRestore();
  });

  it("queries limit=100 on initial load, fetches offset=100 on next page, and renders compliance ROE labels", async () => {
    const screen = await renderWithProviders(<ScreenerScreen />);

    await waitFor(() => {
      expect(screen.getByTestId("s06-card-DGC")).toBeTruthy();
    });

    const screenerCalls = fetchSpy.mock.calls
      .map((call) => String(call[0]))
      .filter((url) => url.includes("/api/v1/screener"));
    expect(screenerCalls.length).toBeGreaterThanOrEqual(1);
    expect(screenerCalls[0]).toContain("limit=100");
    expect(screenerCalls[0]).toContain("offset=0");
    expect(screenerCalls[0]).not.toContain("limit=500");

    // NEG has roe_total: null, roe_total_flag: "NEGATIVE_OR_ZERO_EQUITY"
    expect(screen.getByText("N/A · VCSH âm")).toBeTruthy();
    // MIS has roe_total: null, roe_total_flag: null -> renders "—"
    expect(screen.getByTestId("s06-card-MIS")).toBeTruthy();
    expect(screen.getAllByText("—").length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText(COMPLIANCE_DISCLAIMER_VI)).toBeTruthy();

    // Trigger next page fetch
    const loadMoreBtn = screen.getByTestId("s06-load-more-btn");
    await fireEvent.press(loadMoreBtn);

    await waitFor(() => {
      expect(screen.getByTestId("s06-card-MWG")).toBeTruthy();
    });

    const page2Call = fetchSpy.mock.calls
      .map((call) => String(call[0]))
      .find((url) => url.includes("/api/v1/screener") && url.includes("offset=100"));
    expect(page2Call).toBeTruthy();
    expect(page2Call).toContain("limit=100");
  });

  it("pre-populates sector filter from S05 heatmap route param ?sector=8600", async () => {
    mockSearchParams = { sector: "8600" };
    const screen = await renderWithProviders(<ScreenerTabScreen />);

    await waitFor(() => {
      expect(screen.getByTestId("s06-card-NEG")).toBeTruthy();
    });

    const screenerCalls = fetchSpy.mock.calls
      .map((call) => String(call[0]))
      .filter((url) => url.includes("/api/v1/screener"));
    expect(screenerCalls.some((url) => url.includes("icb_code_level2=8600"))).toBe(true);
    expect(screen.queryByTestId("s06-card-DGC")).toBeNull();
  });

  it("supports selecting 2-5 issuers for floating Compare bar, enforces max 5 with toast, and switches across Table & Scatter views", async () => {
    const screen = await renderWithProviders(<ScreenerScreen />);

    await waitFor(() => {
      expect(screen.getByTestId("s06-card-DGC")).toBeTruthy();
    });

    expect(screen.queryByTestId("s06-compare-bar")).toBeNull();

    // Select 1st ticker (DGC) -> compare bar still hidden until >= 2
    await fireEvent.press(screen.getByTestId("s06-card-DGC-compare"));
    expect(screen.queryByTestId("s06-compare-bar")).toBeNull();

    // Select 2nd ticker (HPG) -> floating compare bar appears
    await fireEvent.press(screen.getByTestId("s06-card-HPG-compare"));
    expect(screen.getByTestId("s06-compare-bar")).toBeTruthy();

    await fireEvent.press(screen.getByTestId("s06-compare-go-btn"));
    expect(mockRouter.push).toHaveBeenCalledWith("/compare?tickers=DGC,HPG");

    // Select 3 more (total 5) and try 6th -> toast warning
    await fireEvent.press(screen.getByTestId("s06-card-NEG-compare"));
    await fireEvent.press(screen.getByTestId("s06-card-MIS-compare"));
    await fireEvent.press(screen.getByTestId("s06-card-FPT-compare"));
    await fireEvent.press(screen.getByTestId("s06-card-VNM-compare"));

    expect(screen.getByTestId("toast-snackbar")).toBeTruthy();

    // Switch to Table view
    await fireEvent.press(screen.getByTestId("s06-view-tabs-table"));
    await waitFor(() => {
      expect(screen.getByTestId("s06-pinned-table")).toBeTruthy();
    });

    // Switch to Scatter view
    await fireEvent.press(screen.getByTestId("s06-view-tabs-scatter"));
    await waitFor(() => {
      expect(screen.getByTestId("s06-scatter-chart")).toBeTruthy();
    });
  });

  it("updates sector filter reactively when initialSector route param changes while mounted", async () => {
    const screen = await renderWithProviders(<ScreenerScreen initialSector="8600" />);

    await waitFor(() => {
      expect(screen.getByTestId("s06-card-NEG")).toBeTruthy();
    });

    const queryClient = makeTestQueryClient();
    await screen.rerender(
      <ThemeProvider initialPreference="light">
        <GlobalContextProvider>
          <NetworkProvider>
            <QueryClientProvider client={queryClient}>
              <ToastProvider>
                <OverlayProvider>
                  <ScreenerScreen initialSector="1300" />
                </OverlayProvider>
              </ToastProvider>
            </QueryClientProvider>
          </NetworkProvider>
        </GlobalContextProvider>
      </ThemeProvider>,
    );

    await waitFor(() => {
      const sector1300Call = fetchSpy.mock.calls
        .map((call) => String(call[0]))
        .find(
          (url) =>
            url.includes("/api/v1/screener") &&
            url.includes("icb_code_level2=1300"),
        );
      expect(sector1300Call).toBeTruthy();
    });
  });

  it("shows inline footer retry on pagination failure and retries fetchNextPage cleanly", async () => {
    let page2Attempt = 0;
    fetchSpy.mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : "";
      if (url.includes("/api/v2/meta/periods")) {
        return makeJsonResponse(SAMPLE_META_PERIODS);
      }
      if (url.includes("/api/v1/screener")) {
        const parsed = new URL(url, "http://localhost");
        const offset = Number(parsed.searchParams.get("offset") ?? "0");
        if (offset === 100) {
          page2Attempt += 1;
          if (page2Attempt === 1) {
            return makeJsonResponse({ detail: "Temporary upstream failure" }, 502);
          }
          return makeJsonResponse({
            snapshot_id: "snap-2026-q1",
            statement_scope: "CONSOLIDATED",
            period_type: "QUARTER",
            period_end_date: "2026-03-31",
            total: 101,
            limit: SCREENER_PAGE_LIMIT,
            offset: 100,
            items: SAMPLE_ITEMS_PAGE_2,
          });
        }
        return makeJsonResponse({
          snapshot_id: "snap-2026-q1",
          statement_scope: "CONSOLIDATED",
          period_type: "QUARTER",
          period_end_date: "2026-03-31",
          total: 101,
          limit: SCREENER_PAGE_LIMIT,
          offset: 0,
          items: SAMPLE_ITEMS_PAGE_1,
        });
      }
      return makeJsonResponse({}, 404);
    });

    const screen = await renderWithProviders(<ScreenerScreen />);

    await waitFor(() => {
      expect(screen.getByTestId("s06-load-more-btn")).toBeTruthy();
    });

    await fireEvent.press(screen.getByTestId("s06-load-more-btn"));

    await waitFor(() => {
      expect(screen.getByTestId("s06-load-more-error")).toBeTruthy();
      expect(screen.getByTestId("s06-load-more-retry-btn")).toBeTruthy();
    });

    await fireEvent.press(screen.getByTestId("s06-load-more-retry-btn"));

    await waitFor(() => {
      expect(screen.getByTestId("s06-card-MWG")).toBeTruthy();
    });
  });

  it("clears ?sector= route param when user removes the active sector chip", async () => {
    mockSearchParams = { sector: "8600" };
    const screen = await renderWithProviders(<ScreenerTabScreen />);

    await waitFor(() => {
      expect(screen.getByTestId("s06-active-sector-chip")).toBeTruthy();
    });

    await fireEvent.press(screen.getByTestId("s06-active-sector-chip"));
    expect(mockRouter.setParams).toHaveBeenCalledWith({ sector: undefined });
  });

  it("hydrates all Saved Screen URL query params into GET /api/v1/screener and clears them on reset", async () => {
    mockSearchParams = {
      sector: "8600",
      exchange: "HOSE",
      risk_tiers: "R4,R5",
      min_f_score: "6",
    };
    const screen = await renderWithProviders(<ScreenerTabScreen />);

    await waitFor(() => {
      const hydratedCall = fetchSpy.mock.calls
        .map((call) => String(call[0]))
        .find(
          (url) =>
            url.includes("/api/v1/screener") &&
            url.includes("icb_code_level2=8600") &&
            url.includes("exchange=HOSE") &&
            url.includes("risk_tiers=R4%2CR5") &&
            url.includes("min_f_score=6"),
        );
      expect(hydratedCall).toBeTruthy();
    });

    await fireEvent.press(screen.getByTestId("s06-filter-btn"));
    await fireEvent.press(screen.getByTestId("s07-reset-btn"));
    expect(mockRouter.setParams).toHaveBeenCalledWith({
      sector: undefined,
      exchange: undefined,
      q: undefined,
      altman_zone: undefined,
      beneish_flag: undefined,
      min_f_score: undefined,
      risk_tiers: undefined,
    });
  });

  it("opens S07 Multi-Filter Sheet and applies risk tier, exchange, and F-Score filters", async () => {
    const screen = await renderWithProviders(<ScreenerScreen />);

    await waitFor(() => {
      expect(screen.getByTestId("s06-card-DGC")).toBeTruthy();
    });

    await fireEvent.press(screen.getByTestId("s06-filter-btn"));
    expect(mockSheetPresent).toHaveBeenCalled();

    await fireEvent.press(screen.getByTestId("s07-exchange-HOSE"));
    await fireEvent.press(screen.getByTestId("s07-risk-R4"));
    await fireEvent.press(screen.getByTestId("s07-fscore-6"));

    await act(async () => {
      await fireEvent.press(screen.getByTestId("s07-apply-btn"));
    });

    await waitFor(() => {
      const filteredCall = fetchSpy.mock.calls
        .map((call) => String(call[0]))
        .find(
          (url) =>
            url.includes("/api/v1/screener") &&
            url.includes("exchange=HOSE") &&
            url.includes("risk_tiers=R4") &&
            url.includes("min_f_score=6"),
        );
      expect(filteredCall).toBeTruthy();
    });
  });

  it("contains zero hardcoded hex colors and zero banned suppressions in Screener modules", () => {
    const screenerFiles = [
      "src/api/queries/screener.ts",
      "src/components/pinned-data-table.tsx",
      "src/components/charts/screener-scatter-shared.tsx",
      "src/components/charts/screener-scatter-skia.tsx",
      "src/components/charts/screener-scatter-skia.web.tsx",
      "src/screens/screener/filter-sheet.tsx",
      "src/screens/screener/screener-parts.tsx",
      "src/screens/screener/index.tsx",
      "app/(tabs)/screener.tsx",
    ];
    const hexPattern = /#[0-9a-fA-F]{3,8}\b/g;
    const bannedPattern = new RegExp(
      ["@" + "ts-ignore", "@" + "ts-expect-error", "eslint-" + "disable"].join("|"),
    );

    for (const relPath of screenerFiles) {
      const content = fs.readFileSync(path.join(MOBILE_ROOT, relPath), "utf8");
      expect(content.match(hexPattern)).toBeNull();
      expect(content).not.toMatch(bannedPattern);
    }
  });

  it("debounces S06 search input by 200ms, preserves previous list rows during refetch, and clears immediately", async () => {
    jest.useFakeTimers();
    try {
      const screen = await renderWithProviders(<ScreenerScreen />);

      await waitFor(() => {
        expect(screen.getByTestId("s06-card-DGC")).toBeTruthy();
      });

      const initialCalls = fetchSpy.mock.calls
        .map((call) => String(call[0]))
        .filter((url) => url.includes("/api/v1/screener")).length;

      const input = screen.getByTestId("s06-search-input");
      await fireEvent.changeText(input, "D");
      await fireEvent.changeText(input, "DG");
      await fireEvent.changeText(input, "DGC");

      await act(async () => {
        jest.advanceTimersByTime(150);
      });
      const callsBefore200 = fetchSpy.mock.calls
        .map((call) => String(call[0]))
        .filter((url) => url.includes("/api/v1/screener")).length;
      expect(callsBefore200).toBe(initialCalls);

      await act(async () => {
        jest.advanceTimersByTime(60);
      });

      await waitFor(() => {
        const searchCall = fetchSpy.mock.calls
          .map((call) => String(call[0]))
          .find((url) => url.includes("/api/v1/screener") && url.includes("q=DGC"));
        expect(searchCall).toBeTruthy();
      });
      // Previous cards remain mounted (keepPreviousData) without skeleton flash
      expect(screen.getByTestId("s06-cards-list")).toBeTruthy();

      await fireEvent.press(screen.getByTestId("s06-search-clear-btn"));
      expect(screen.getByTestId("s06-search-input").props.value).toBe("");
    } finally {
      jest.useRealTimers();
    }
  });

  it("supports full backend parity params, 4-category Filter Sheet with quick chips, removable filter chips, Presets, 20-option Sort Sheet, and Table Column-Group presets", async () => {
    const baseFilters = createInitialScreenerFilters(null);
    const fullParams = buildScreenerQueryParams({
      scope: "CONSOLIDATED",
      periodType: "QUARTER",
      filters: {
        ...baseFilters,
        minDistressProbPct: 10,
        maxDistressProbPct: 45,
        minRedFlags: 2,
        maxRedFlags: 6,
        anomalyFlag: true,
        clusterId: 3,
        minRoaPct: 5,
        maxRoaPct: 30,
        minRevenueGrowthYoyPct: 12,
        maxRevenueGrowthYoyPct: 80,
        minLiabilitiesToAssetsPct: 20,
        maxLiabilitiesToAssetsPct: 65,
        minCfoTtmBn: 100,
        maxCfoTtmBn: 5000,
        minPeTtm: 4,
        maxPeTtm: 12,
        minPbRatio: 0.5,
        maxPbRatio: 2.5,
        minMarketCapBnVnd: 1000,
        maxMarketCapBnVnd: 100000,
        sortBy: "pe_ttm",
        sortDir: "asc",
      },
    });
    expect(fullParams.min_distress_prob).toBeCloseTo(0.1);
    expect(fullParams.max_distress_prob).toBeCloseTo(0.45);
    expect(fullParams.min_red_flags).toBe(2);
    expect(fullParams.max_red_flags).toBe(6);
    expect(fullParams.anomaly_flag).toBe(true);
    expect(fullParams.cluster_id).toBe(3);
    expect(fullParams.min_roa).toBeCloseTo(0.05);
    expect(fullParams.min_revenue_growth_yoy).toBeCloseTo(0.12);
    expect(fullParams.min_liabilities_to_assets).toBeCloseTo(0.2);
    expect(fullParams.min_cfo_ttm).toBe(100_000_000_000);
    expect(fullParams.max_pe_ttm).toBe(12);
    expect(fullParams.max_pb_ratio).toBe(2.5);
    expect(fullParams.min_market_cap_bn_vnd).toBe(1000);
    expect(fullParams.sort_by).toBe("pe_ttm");

    const screen = await renderWithProviders(<ScreenerScreen />);
    await waitFor(() => {
      expect(screen.getByTestId("s06-card-DGC")).toBeTruthy();
    });

    // Apply 1-tap preset from Presets Sheet
    await fireEvent.press(screen.getByTestId("s06-presets-btn"));
    await fireEvent.press(screen.getByTestId("s06-preset-high-risk"));
    await waitFor(() => {
      expect(screen.getByTestId("s06-active-risk-chip")).toBeTruthy();
    });

    // Remove active risk chip individually
    await fireEvent.press(screen.getByTestId("s06-active-risk-chip"));
    expect(screen.queryByTestId("s06-active-risk-chip")).toBeNull();

    // Open Filter Sheet -> switch to Valuation tab -> tap P/E <= 10x preset -> Apply
    await fireEvent.press(screen.getByTestId("s06-filter-btn"));
    await fireEvent.press(screen.getByTestId("s07-cat-valuation"));
    await fireEvent.press(screen.getByTestId("s07-pe-preset-10"));
    await act(async () => {
      await fireEvent.press(screen.getByTestId("s07-apply-btn"));
    });

    await waitFor(() => {
      expect(screen.getByTestId("s06-active-pe-chip")).toBeTruthy();
      const peCall = fetchSpy.mock.calls
        .map((c) => String(c[0]))
        .find((u) => u.includes("/api/v1/screener") && u.includes("max_pe_ttm=10"));
      expect(peCall).toBeTruthy();
    });

    // Open 20-option Sort Sheet -> select pe_ttm
    await fireEvent.press(screen.getByTestId("s06-sort-picker-btn"));
    await fireEvent.press(screen.getByTestId("s06-sort-option-pe_ttm"));
    await waitFor(() => {
      const sortCall = fetchSpy.mock.calls
        .map((c) => String(c[0]))
        .find((u) => u.includes("/api/v1/screener") && u.includes("sort_by=pe_ttm"));
      expect(sortCall).toBeTruthy();
    });

    // Switch to Table view and switch Column-Group preset to Định giá
    await fireEvent.press(screen.getByTestId("s06-view-tabs-table"));
    await waitFor(() => {
      expect(screen.getByTestId("s06-table-col-group-tabs")).toBeTruthy();
    });
    await fireEvent.press(screen.getByTestId("s06-col-group-valuation"));
    expect(screen.getByTestId("s06-pinned-table-col-header-pe_ttm")).toBeTruthy();
  });
});
