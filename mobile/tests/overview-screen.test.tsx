import fs from "node:fs";
import path from "node:path";
import React from "react";
import { AccessibilityInfo, Dimensions, processColor } from "react-native";
import { act, fireEvent, render, waitFor } from "@testing-library/react-native";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

import { resetApiClientForTests } from "@/api/client";
import * as SessionModule from "@/auth/session-provider";
import type { UserProfileResponse } from "@/auth/session-provider";
import { NetworkProvider } from "@/cache/network-context";
import { isPublicPersistableQueryKey } from "@/cache/public-cache-policy";
import { COMPLIANCE_DISCLAIMER_VI } from "@/compliance/legal";
import { GlobalContextProvider } from "@/context/global-context";
import { ToastProvider } from "@/components";
import { OverlayProvider } from "@/screens/overlays/overlay-provider";
import { ThemeProvider } from "@/theme/theme-context";
import { DARK_COLORS, LIGHT_COLORS } from "@/theme/tokens.generated";
import type { components } from "@/types/api.generated";

import {
  WORKSPACE_HANDOFF_QUERY_KEY,
  buildMarketChangesPath,
  buildMarketChangesQueryKey,
  buildMarketOverviewQueryKey,
  buildSectorRiskSummaryPath,
  buildSectorRiskSummaryQueryKey,
  isHandoffFreshFromWeb,
} from "@/api/queries/overview";
import * as OverviewQueries from "@/api/queries/overview";
import { SectorHeatmapSvg } from "@/components/charts/sector-heatmap-svg";
import { OverviewScreen } from "@/screens/overview";
import OverviewTabScreen from "../app/(tabs)/index";

const MOBILE_ROOT = path.resolve(__dirname, "..");

const mockRouter = {
  push: jest.fn(),
  replace: jest.fn(),
  back: jest.fn(),
  canGoBack: jest.fn(() => true),
};

jest.mock("expo-router", () => ({
  useRouter: () => mockRouter,
  usePathname: () => "/",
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

type SnapshotOverviewResponse = components["schemas"]["SnapshotOverviewResponse"];
type SectorRiskSummaryResponse = components["schemas"]["SectorRiskSummaryResponse"];
type MarketChangesResponse = components["schemas"]["MarketChangesResponse"];
type WorkspaceHandoffResponse = components["schemas"]["WorkspaceHandoffResponse"];

const SAMPLE_OVERVIEW: SnapshotOverviewResponse = {
  snapshot_id: "snap-2026-q1",
  published_at: "2026-04-15T08:00:00Z",
  storage_backend: "ducklake",
  total_issuers: 720,
  total_ratio_periods: 14400,
  pass_periods: 13920,
  warning_periods: 480,
  quarantined_rows: 12,
};

const SAMPLE_SECTORS_RESPONSE: SectorRiskSummaryResponse = {
  snapshot_id: "snap-2026-q1",
  statement_scope: "CONSOLIDATED",
  period_type: "QUARTER",
  period_end_date: "2026-03-31",
  total_issuers: 720,
  safe_zone_count: 410,
  grey_zone_count: 195,
  distress_zone_count: 115,
  beneish_flagged_count: 64,
  high_red_flag_count: 88,
  sectors: [
    {
      icb_code_level2: "8600",
      icb_name_level2: "Bất động sản",
      issuer_count: 112,
      safe_zone_count: 34,
      grey_zone_count: 40,
      distress_zone_count: 38,
      beneish_flagged_count: 18,
      high_red_flag_count: 27,
      median_distress_prob: 0.215,
      avg_red_flags: 1.65,
      total_debt_sum: 320_000_000_000_000,
    },
    {
      icb_code_level2: "2300",
      icb_name_level2: "Xây dựng và Vật liệu",
      issuer_count: 95,
      safe_zone_count: 42,
      grey_zone_count: 30,
      distress_zone_count: 23,
      beneish_flagged_count: 12,
      high_red_flag_count: 19,
      median_distress_prob: 0.142,
      avg_red_flags: 1.15,
      total_debt_sum: 140_000_000_000_000,
    },
    {
      icb_code_level2: "9500",
      icb_name_level2: "Công nghệ thông tin",
      issuer_count: 28,
      safe_zone_count: 23,
      grey_zone_count: 4,
      distress_zone_count: 1,
      beneish_flagged_count: 1,
      high_red_flag_count: 2,
      median_distress_prob: 0.021,
      avg_red_flags: 0.25,
      total_debt_sum: 18_000_000_000_000,
    },
    {
      icb_code_level2: "3500",
      icb_name_level2: "Thực phẩm và Đồ uống",
      issuer_count: 68,
      safe_zone_count: 45,
      grey_zone_count: 15,
      distress_zone_count: 8,
      beneish_flagged_count: 5,
      high_red_flag_count: 7,
      median_distress_prob: 0.068,
      avg_red_flags: 0.55,
      total_debt_sum: 75_000_000_000_000,
    },
    {
      icb_code_level2: "1300",
      icb_name_level2: "Hóa chất",
      issuer_count: 34,
      safe_zone_count: 24,
      grey_zone_count: 7,
      distress_zone_count: 3,
      beneish_flagged_count: 2,
      high_red_flag_count: 3,
      median_distress_prob: 0.045,
      avg_red_flags: 0.42,
      total_debt_sum: 22_000_000_000_000,
    },
  ],
  top_deteriorating: [],
};

const SAMPLE_MARKET_CHANGES: MarketChangesResponse = {
  snapshot_id: "snap-2026-q1",
  statement_scope: "CONSOLIDATED",
  period_type: "QUARTER",
  items: [
    {
      issuer_id: "issuer-nvl",
      ticker: "NVL",
      company_name_vn: "Tập đoàn Đầu tư Địa ốc No Va",
      icb_name_level2: "Bất động sản",
      prev_period_end_date: "2025-12-31",
      curr_period_end_date: "2026-03-31",
      altman_zone_prev: "GREY_ZONE",
      altman_zone_curr: "DISTRESS_ZONE",
      distress_prob_prev: 0.19,
      distress_prob_curr: 0.285,
      distress_prob_delta: 0.095,
      risk_tier_prev: "R4",
      risk_tier_curr: "R5",
      risk_market_percentile_curr: 96.4,
      market_base_rate_curr: 0.082,
      relative_risk_lift_curr: 3.47,
      red_flag_count_prev: 2,
      red_flag_count_curr: 4,
      new_red_flag_codes: ["RF_01_CASH_CRUNCH", "RF_04_ACCRUAL_SPIKE"],
      resolved_red_flag_codes: [],
      deteriorated: true,
    },
    {
      issuer_id: "issuer-dgc",
      ticker: "DGC",
      company_name_vn: "Tập đoàn Hóa chất Đức Giang",
      icb_name_level2: "Hóa chất",
      prev_period_end_date: "2025-12-31",
      curr_period_end_date: "2026-03-31",
      altman_zone_prev: "SAFE_ZONE",
      altman_zone_curr: "SAFE_ZONE",
      distress_prob_prev: 0.025,
      distress_prob_curr: 0.018,
      distress_prob_delta: -0.007,
      risk_tier_prev: "R1",
      risk_tier_curr: "R1",
      risk_market_percentile_curr: 12.1,
      market_base_rate_curr: 0.082,
      relative_risk_lift_curr: 0.22,
      red_flag_count_prev: 0,
      red_flag_count_curr: 0,
      new_red_flag_codes: [],
      resolved_red_flag_codes: [],
      deteriorated: false,
    },
  ],
};

const SAMPLE_USER: UserProfileResponse = {
  user_id: "user-123",
  email: "analyst@finintel.vn",
  display_name: "Minh Anh",
  role: "RESEARCHER",
  consents: [],
  active_sessions_count: 1,
  created_at: "2026-01-01T00:00:00Z",
  email_verified: true,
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
      queries: {
        retry: false,
        gcTime: Infinity,
      },
      mutations: {
        retry: false,
      },
    },
  });
  activeClients.push(client);
  return client;
}

async function renderWithProviders(
  ui: React.ReactElement,
  options?: {
    queryClient?: QueryClient;
    initialPreference?: "light" | "dark" | "system";
    initialScope?: "CONSOLIDATED" | "SEPARATE";
    initialPeriodType?: "QUARTER" | "ANNUAL";
    initialPeriodEndDate?: string | null;
  },
) {
  const client = options?.queryClient ?? createTestQueryClient();
  return await render(
    <ThemeProvider initialPreference={options?.initialPreference ?? "light"}>
      <GlobalContextProvider
        initialScope={options?.initialScope ?? "CONSOLIDATED"}
        initialPeriodType={options?.initialPeriodType ?? "QUARTER"}
        initialPeriodEndDate={options?.initialPeriodEndDate ?? null}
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

describe("Overview queries & public cache policy", () => {
  it("aligns public query keys with PUBLIC_PERSISTABLE_QUERY_PREFIXES and keeps handoff private", () => {
    const overviewKey = buildMarketOverviewQueryKey("CONSOLIDATED", "QUARTER", "2026-03-31");
    const sectorKey = buildSectorRiskSummaryQueryKey("SEPARATE", "ANNUAL", "2025-12-31");
    const changesKey = buildMarketChangesQueryKey("CONSOLIDATED", "QUARTER", 10);

    expect(isPublicPersistableQueryKey(overviewKey)).toBe(true);
    expect(isPublicPersistableQueryKey(sectorKey)).toBe(true);
    expect(isPublicPersistableQueryKey(changesKey)).toBe(true);
    expect(isPublicPersistableQueryKey(WORKSPACE_HANDOFF_QUERY_KEY)).toBe(false);

    expect(buildSectorRiskSummaryPath("SEPARATE", "ANNUAL", "2025-12-31")).toBe(
      "/api/v2/sectors/risk-summary?statement_scope=SEPARATE&period_type=ANNUAL&period_end_date=2025-12-31",
    );
    expect(buildMarketChangesPath("CONSOLIDATED", "QUARTER", 12)).toBe(
      "/api/v2/market/changes?statement_scope=CONSOLIDATED&period_type=QUARTER&limit=12",
    );
  });
});

describe("S05 OverviewScreen", () => {
  const originalFetch = global.fetch;

  beforeEach(() => {
    resetApiClientForTests();
    mockRouter.push.mockReset();
    mockRouter.replace.mockReset();
    mockRouter.back.mockReset();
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

  it("boots straight into S05 in Guest mode without login redirect or handoff fetch, and renders KPIs + heatmap + LegalFooter", async () => {
    jest.spyOn(SessionModule, "useSession").mockReturnValue(makeSessionMock("guest"));

    const requestedUrls: string[] = [];
    global.fetch = jest.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      requestedUrls.push(url);
      if (url.includes("/api/v1/snapshot/overview")) {
        return makeJsonResponse(200, SAMPLE_OVERVIEW);
      }
      if (url.includes("/api/v2/sectors/risk-summary")) {
        return makeJsonResponse(200, SAMPLE_SECTORS_RESPONSE);
      }
      if (url.includes("/api/v2/market/changes")) {
        return makeJsonResponse(200, SAMPLE_MARKET_CHANGES);
      }
      return makeJsonResponse(404, { detail: "Unexpected route" });
    }) as typeof fetch;

    const screen = await renderWithProviders(<OverviewTabScreen />, {
      initialScope: "SEPARATE",
      initialPeriodType: "ANNUAL",
      initialPeriodEndDate: "2025-12-31",
    });

    await waitFor(() => {
      expect(screen.getByTestId("s05-kpi-total")).toBeTruthy();
    });

    expect(mockRouter.replace).not.toHaveBeenCalled();
    expect(mockRouter.push).not.toHaveBeenCalled();
    expect(requestedUrls.some((url) => url.includes("/api/v3/workspace/handoff"))).toBe(false);
    expect(
      requestedUrls.some((url) =>
        url.includes(
          "/api/v2/sectors/risk-summary?statement_scope=SEPARATE&period_type=ANNUAL&period_end_date=2025-12-31",
        ),
      ),
    ).toBe(true);

    expect(screen.getByTestId("s05-kpi-total-value").props.children).toBe("720");
    expect(screen.getByTestId("s05-kpi-distress-value").props.children).toBe("115");
    expect(screen.getByTestId("s05-kpi-beneish-value").props.children).toBe("64");
    expect(screen.getByTestId("s05-kpi-redflags-value").props.children).toBe("88");

    expect(screen.queryByTestId("s05-handoff-banner")).toBeNull();
    expect(screen.getByTestId("sector-heatmap-svg")).toBeTruthy();
    expect(screen.getByTestId("sector-heatmap-tile-8600")).toBeTruthy();
    expect(screen.getByTestId("s05-market-change-NVL")).toBeTruthy();
    expect(screen.getByTestId("legal-footer")).toBeTruthy();
    expect(screen.getByText(COMPLIANCE_DISCLAIMER_VI)).toBeTruthy();

    // Ensure raw internal red flag codes never leak into rendered text
    expect(screen.queryByText(/RF_01_CASH_CRUNCH/)).toBeNull();

    // Filter Market Changes to "Suy giảm" only (NVL stays, DGC hidden)
    expect(screen.getByTestId("s05-market-change-DGC")).toBeTruthy();
    await fireEvent.press(screen.getByTestId("s05-changes-filter-deteriorated"));
    expect(screen.getByTestId("s05-market-change-NVL")).toBeTruthy();
    expect(screen.queryByTestId("s05-market-change-DGC")).toBeNull();

    // Tapping a market change item routes to /companies/NVL
    await fireEvent.press(screen.getByTestId("s05-market-change-NVL"));
    expect(mockRouter.push).toHaveBeenCalledWith("/companies/NVL");
  });

  it("hides DesktopHandoffBanner when handoff is stale (>7 days) or originated from mobile", async () => {
    jest
      .spyOn(SessionModule, "useSession")
      .mockReturnValue(makeSessionMock("authenticated", SAMPLE_USER));

    const staleHandoff: WorkspaceHandoffResponse = {
      route: "/companies/FPT",
      ticker: "FPT",
      tab: "overview",
      period: "2026-03-31",
      scope: "CONSOLIDATED",
      source_device: "web",
      updated_at: new Date(Date.now() - 8 * 24 * 60 * 60 * 1000).toISOString(),
    };

    global.fetch = jest.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes("/api/v1/snapshot/overview")) {
        return makeJsonResponse(200, SAMPLE_OVERVIEW);
      }
      if (url.includes("/api/v2/sectors/risk-summary")) {
        return makeJsonResponse(200, SAMPLE_SECTORS_RESPONSE);
      }
      if (url.includes("/api/v2/market/changes")) {
        return makeJsonResponse(200, SAMPLE_MARKET_CHANGES);
      }
      if (url.includes("/api/v3/workspace/handoff")) {
        return makeJsonResponse(200, staleHandoff);
      }
      return makeJsonResponse(404, { detail: "Unexpected route" });
    }) as typeof fetch;

    const screen = await renderWithProviders(<OverviewScreen />);
    await waitFor(() => {
      expect(screen.getByTestId("s05-kpi-total")).toBeTruthy();
    });
    expect(screen.queryByTestId("s05-handoff-banner")).toBeNull();
  });

  it("renders DesktopHandoffBanner for authenticated user with fresh web handoff, navigates on tap, and dismisses via PUT", async () => {
    jest
      .spyOn(SessionModule, "useSession")
      .mockReturnValue(makeSessionMock("authenticated", SAMPLE_USER));

    const handoffPayload: WorkspaceHandoffResponse = {
      route: "/companies/FPT",
      ticker: "FPT",
      tab: "overview",
      period: "2026-03-31",
      scope: "SEPARATE",
      source_device: "web",
      updated_at: new Date(Date.now() - 5 * 60_000).toISOString(),
    };

    const putBodies: Array<Record<string, unknown>> = [];
    global.fetch = jest.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = (init?.method ?? "GET").toUpperCase();
      if (url.includes("/api/v1/snapshot/overview")) {
        return makeJsonResponse(200, SAMPLE_OVERVIEW);
      }
      if (url.includes("/api/v2/sectors/risk-summary")) {
        return makeJsonResponse(200, SAMPLE_SECTORS_RESPONSE);
      }
      if (url.includes("/api/v2/market/changes")) {
        return makeJsonResponse(200, SAMPLE_MARKET_CHANGES);
      }
      if (url.includes("/api/v3/workspace/handoff")) {
        if (method === "PUT") {
          const parsed = JSON.parse(String(init?.body ?? "{}")) as Record<string, unknown>;
          putBodies.push(parsed);
          return makeJsonResponse(200, {
            ...handoffPayload,
            ...parsed,
            updated_at: new Date().toISOString(),
          });
        }
        return makeJsonResponse(200, handoffPayload);
      }
      return makeJsonResponse(404, { detail: "Unexpected route" });
    }) as typeof fetch;

    const screen = await renderWithProviders(<OverviewScreen />);

    await waitFor(() => {
      expect(screen.getByTestId("s05-handoff-banner")).toBeTruthy();
    });
    expect(screen.getByText(/Mã FPT/)).toBeTruthy();

    await fireEvent.press(screen.getByTestId("s05-handoff-banner-resume"));
    expect(mockRouter.push).toHaveBeenCalledWith("/companies/FPT?tab=overview");

    await waitFor(() => {
      expect(screen.getByTestId("s05-handoff-banner-dismiss")).toBeTruthy();
    });

    await act(async () => {
      await fireEvent.press(screen.getByTestId("s05-handoff-banner-dismiss"));
    });

    await waitFor(() => {
      expect(putBodies.length).toBe(1);
    });
    expect(putBodies[0]).toMatchObject({
      source_device: "mobile",
      route: "/",
    });
    await waitFor(() => {
      expect(screen.queryByTestId("s05-handoff-banner")).toBeNull();
    });
  });

  it("navigates to /(tabs)/screener with selected icb_code_level2 when tapping a SectorHeatmapSvg tile", async () => {
    jest.spyOn(SessionModule, "useSession").mockReturnValue(makeSessionMock("guest"));

    global.fetch = jest.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes("/api/v1/snapshot/overview")) {
        return makeJsonResponse(200, SAMPLE_OVERVIEW);
      }
      if (url.includes("/api/v2/sectors/risk-summary")) {
        return makeJsonResponse(200, SAMPLE_SECTORS_RESPONSE);
      }
      if (url.includes("/api/v2/market/changes")) {
        return makeJsonResponse(200, SAMPLE_MARKET_CHANGES);
      }
      return makeJsonResponse(404, { detail: "Not found" });
    }) as typeof fetch;

    const screen = await renderWithProviders(<OverviewScreen />);

    await waitFor(() => {
      expect(screen.getByTestId("sector-heatmap-tile-8600")).toBeTruthy();
    });

    const realEstateTile = screen.getByTestId("sector-heatmap-tile-8600");
    expect(realEstateTile.props.accessibilityRole).toBe("button");
    expect(realEstateTile.props.accessibilityLabel).toContain("Bất động sản");

    await fireEvent.press(realEstateTile);
    expect(mockRouter.push).toHaveBeenCalledWith("/(tabs)/screener?sector=8600");
  });

  it("binds SectorHeatmapSvg tile fills strictly to Light and Dark quintile theme tokens", async () => {
    const onSelect = jest.fn();
    const lightTree = await render(
      <ThemeProvider initialPreference="light">
        <SectorHeatmapSvg sectors={SAMPLE_SECTORS_RESPONSE.sectors} onSelectSector={onSelect} />
      </ThemeProvider>,
    );
    const lightRect = lightTree.getByTestId("sector-heatmap-rect-8600");
    const lightFillPayload =
      typeof lightRect.props.fill === "object" && lightRect.props.fill !== null
        ? (lightRect.props.fill as { payload?: number }).payload
        : lightRect.props.fill;
    expect(lightFillPayload).toBe(processColor(LIGHT_COLORS.quintile.q1));

    const darkTree = await render(
      <ThemeProvider initialPreference="dark">
        <SectorHeatmapSvg sectors={SAMPLE_SECTORS_RESPONSE.sectors} onSelectSector={onSelect} />
      </ThemeProvider>,
    );
    const darkRect = darkTree.getByTestId("sector-heatmap-rect-8600");
    const darkFillPayload =
      typeof darkRect.props.fill === "object" && darkRect.props.fill !== null
        ? (darkRect.props.fill as { payload?: number }).payload
        : darkRect.props.fill;
    expect(darkFillPayload).toBe(processColor(DARK_COLORS.quintile.q1));

    // Metric switch works cleanly
    await fireEvent.press(darkTree.getByTestId("sector-heatmap-metric-avg_red_flags"));
    expect(darkTree.getByTestId("sector-heatmap-tile-8600")).toBeTruthy();
  });

  it("defaults SectorHeatmapSvg to distress_zone_pct when median_distress_prob is null across sectors, while preserving manual metric switching", async () => {
    const nullPdSectors = SAMPLE_SECTORS_RESPONSE.sectors.map((sector) => ({
      ...sector,
      median_distress_prob: null,
    }));
    const tree = await render(
      <ThemeProvider initialPreference="light">
        <SectorHeatmapSvg sectors={nullPdSectors} onSelectSector={jest.fn()} />
      </ThemeProvider>,
    );

    // Automatically selects % Nguy cơ instead of rendering blank "—" tiles
    const distressZoneTab = tree.getByTestId("sector-heatmap-metric-distress_zone_pct");
    expect(distressZoneTab.props.accessibilityState?.selected).toBe(true);
    expect(tree.queryByText("—")).toBeNull();
    const rect = tree.getByTestId("sector-heatmap-rect-8600");
    const fillPayload =
      typeof rect.props.fill === "object" && rect.props.fill !== null
        ? (rect.props.fill as { payload?: number }).payload
        : rect.props.fill;
    expect(fillPayload).not.toBe(processColor(LIGHT_COLORS.surface.surfaceMuted));

    // User can still switch to XS kiệt quệ or Cờ đỏ TB anytime
    await fireEvent.press(tree.getByTestId("sector-heatmap-metric-distress_prob"));
    expect(
      tree.getByTestId("sector-heatmap-metric-distress_prob").props.accessibilityState?.selected,
    ).toBe(true);
    await fireEvent.press(tree.getByTestId("sector-heatmap-metric-avg_red_flags"));
    expect(
      tree.getByTestId("sector-heatmap-metric-avg_red_flags").props.accessibilityState?.selected,
    ).toBe(true);
  });

  it("renders SkeletonShimmer while loading and ErrorRetry (E01/E03) on failure with working retry", async () => {
    jest.spyOn(SessionModule, "useSession").mockReturnValue(makeSessionMock("guest"));

    let resolveSectors!: (res: Response) => void;
    let attempt = 0;
    global.fetch = jest.fn((input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes("/api/v2/sectors/risk-summary")) {
        attempt += 1;
        if (attempt === 1) {
          return new Promise<Response>((resolve) => {
            resolveSectors = resolve;
          });
        }
        return Promise.resolve(makeJsonResponse(200, SAMPLE_SECTORS_RESPONSE));
      }
      if (url.includes("/api/v1/snapshot/overview")) {
        return Promise.resolve(makeJsonResponse(200, SAMPLE_OVERVIEW));
      }
      return Promise.resolve(makeJsonResponse(200, SAMPLE_MARKET_CHANGES));
    }) as typeof fetch;

    const screen = await renderWithProviders(<OverviewScreen />);

    // Initial loading skeleton visible while sector summary is pending
    expect(screen.getAllByTestId(/skeleton-shimmer/).length).toBeGreaterThan(0);

    await waitFor(() => {
      expect(typeof resolveSectors).toBe("function");
    });

    // Resolve with 503 -> E03 ErrorRetry shown with sanitized message (zero traceback leak)
    await act(async () => {
      resolveSectors(makeJsonResponse(503, { detail: "Traceback /src/finintel/api.py" }));
    });

    await waitFor(() => {
      expect(screen.getByTestId("s05-error-retry")).toBeTruthy();
    });
    expect(screen.queryByText(/Traceback/)).toBeNull();

    // Retry succeeds
    await act(async () => {
      await fireEvent.press(screen.getByTestId("s05-error-retry-retry"));
    });

    await waitFor(() => {
      expect(screen.getByTestId("s05-kpi-total")).toBeTruthy();
    });
  });

  it("renders EmptyState when resolved data has zero sectors and zero market changes", async () => {
    jest.spyOn(SessionModule, "useSession").mockReturnValue(makeSessionMock("guest"));

    global.fetch = jest.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes("/api/v1/snapshot/overview")) {
        return makeJsonResponse(200, { ...SAMPLE_OVERVIEW, total_issuers: 0 });
      }
      if (url.includes("/api/v2/sectors/risk-summary")) {
        return makeJsonResponse(200, {
          ...SAMPLE_SECTORS_RESPONSE,
          total_issuers: 0,
          safe_zone_count: 0,
          grey_zone_count: 0,
          distress_zone_count: 0,
          beneish_flagged_count: 0,
          high_red_flag_count: 0,
          sectors: [],
          top_deteriorating: [],
        });
      }
      if (url.includes("/api/v2/market/changes")) {
        return makeJsonResponse(200, { ...SAMPLE_MARKET_CHANGES, items: [] });
      }
      return makeJsonResponse(404, { detail: "Not found" });
    }) as typeof fetch;

    const screen = await renderWithProviders(<OverviewScreen />);

    await waitFor(() => {
      expect(screen.getByTestId("s05-empty-state")).toBeTruthy();
    });
    expect(screen.getByTestId("legal-footer")).toBeTruthy();
  });

  it("contains zero hardcoded hex colors and zero banned suppressions in S05 modules", () => {
    const filesToCheck = [
      path.join(MOBILE_ROOT, "src", "api", "queries", "overview.ts"),
      path.join(MOBILE_ROOT, "src", "components", "charts", "sector-heatmap-svg.tsx"),
      path.join(MOBILE_ROOT, "src", "screens", "overview", "index.tsx"),
      path.join(MOBILE_ROOT, "app", "(tabs)", "index.tsx"),
    ];
    for (const filePath of filesToCheck) {
      expect(fs.existsSync(filePath)).toBe(true);
      const source = fs.readFileSync(filePath, "utf8");
      expect(source).not.toMatch(/#[0-9a-fA-F]{3,8}\b/);
      expect(source).not.toContain("@ts-" + "ignore");
      expect(source).not.toContain("eslint-" + "disable");
    }
  });

  it("renders live global unread alerts badge on ContinuityTopBar when authenticated, QoQ KPI deltas, health ribbon drilldown, quick tickers, and Watchlist Risk Pulse tab", async () => {
    jest
      .spyOn(SessionModule, "useSession")
      .mockReturnValue(makeSessionMock("authenticated", SAMPLE_USER));

    const requestedUrls: string[] = [];
    global.fetch = jest.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      requestedUrls.push(url);
      if (url.includes("/api/v3/alerts/notifications")) {
        return makeJsonResponse(200, { items: [], total: 7, unread_count: 7 });
      }
      if (url.includes("/api/v2/meta/periods")) {
        return makeJsonResponse(200, {
          snapshot_id: "snap-2026-q1",
          published_at: "2026-04-15T08:00:00Z",
          available_periods: {
            CONSOLIDATED: { QUARTER: ["2026-03-31", "2025-12-31"] },
          },
          sectors_level2: [],
          freshness: null,
        });
      }
      if (url.includes("/api/v1/snapshot/overview")) {
        return makeJsonResponse(200, SAMPLE_OVERVIEW);
      }
      if (url.includes("/api/v2/sectors/risk-summary") && url.includes("period_end_date=2025-12-31")) {
        return makeJsonResponse(200, {
          ...SAMPLE_SECTORS_RESPONSE,
          period_end_date: "2025-12-31",
          total_issuers: 710,
          distress_zone_count: 105,
          beneish_flagged_count: 68,
          high_red_flag_count: 80,
        });
      }
      if (url.includes("/api/v2/sectors/risk-summary")) {
        return makeJsonResponse(200, SAMPLE_SECTORS_RESPONSE);
      }
      if (url.includes("/api/v3/workspace/watchlists")) {
        return makeJsonResponse(200, {
          watchlists: [
            {
              watchlist_id: "wl-1",
              name: "Danh mục theo dõi",
              is_default: true,
              items: ["NVL", "DGC"],
              created_at: "2026-01-01T00:00:00Z",
              updated_at: "2026-03-31T00:00:00Z",
            },
          ],
          limits: { max_watchlists: 5, max_items_per_watchlist: 50 },
        });
      }
      if (url.includes("/api/v2/market/changes")) {
        return makeJsonResponse(200, SAMPLE_MARKET_CHANGES);
      }
      if (url.includes("/api/v3/workspace/handoff")) {
        return makeJsonResponse(200, null);
      }
      return makeJsonResponse(404, { detail: "Not found" });
    }) as typeof fetch;

    const screen = await renderWithProviders(<OverviewScreen />);

    await waitFor(() => {
      expect(screen.getByTestId("top-bar-alerts-badge")).toBeTruthy();
      expect(screen.getByTestId("s05-kpi-distress-qoq")).toBeTruthy();
    });

    expect(screen.getByText("7")).toBeTruthy();
    expect(screen.getByTestId("s05-kpi-distress-qoq").props.children).toBe("+10 kỳ trước");

    // Quick-open ticker strip navigates directly to /companies/HPG
    await fireEvent.press(screen.getByTestId("s05-quick-ticker-HPG"));
    expect(mockRouter.push).toHaveBeenCalledWith("/companies/HPG");

    // KPI drilldown navigates to Screener with matching filter
    await fireEvent.press(screen.getByTestId("s05-kpi-redflags"));
    expect(mockRouter.push).toHaveBeenCalledWith("/(tabs)/screener?min_red_flags=2");

    // Health ribbon segment deep-links to Screener
    await fireEvent.press(screen.getByTestId("s05-health-seg-safe"));
    expect(mockRouter.push).toHaveBeenCalledWith("/(tabs)/screener?altman_zone=SAFE_ZONE");

    // Switch to Watchlist Risk Pulse tab and verify tickers-filtered changes query
    await fireEvent.press(screen.getByTestId("s05-feed-tab-watchlist"));
    await waitFor(() => {
      expect(screen.getByTestId("s05-watchlist-pulse-list")).toBeTruthy();
    });
    expect(
      requestedUrls.some((url) => url.includes("/api/v2/market/changes") && url.includes("tickers=")),
    ).toBe(true);
  });

  it("supports SectorHeatmapSvg treemap size toggle, horizontal ranked bar chart mode, and tap-to-inspect inline summary bar", async () => {
    const onSelect = jest.fn();
    const view = await render(
      <ThemeProvider initialPreference="light">
        <SectorHeatmapSvg sectors={SAMPLE_SECTORS_RESPONSE.sectors} onSelectSector={onSelect} />
      </ThemeProvider>,
    );

    // Inline inspect bar starts focused on highest-risk sector (8600)
    expect(view.getByTestId("sector-heatmap-inspect-bar")).toBeTruthy();
    expect(view.getByText("320,0 N tỷ")).toBeTruthy();

    // Tap another sector tile (2300) -> updates inspect bar without leaving screen yet
    await fireEvent.press(view.getByTestId("sector-heatmap-tile-2300"));
    expect(onSelect).not.toHaveBeenCalled();
    expect(view.getByText("140,0 N tỷ")).toBeTruthy();
    expect(view.getByText("23/95")).toBeTruthy();

    // Tap primary CTA inside inspect bar -> drills down to Screener
    await fireEvent.press(view.getByTestId("sector-heatmap-inspect-filter-btn"));
    expect(onSelect).toHaveBeenCalledWith("2300");

    // Switch treemap size weighting to Tổng nợ
    await fireEvent.press(view.getByTestId("sector-heatmap-size-debt"));
    expect(view.getByTestId("sector-heatmap-svg")).toBeTruthy();

    // Switch to Horizontal Ranked Bar Chart mode
    await fireEvent.press(view.getByTestId("sector-heatmap-mode-ranked"));
    expect(view.getByTestId("sector-heatmap-ranked-list")).toBeTruthy();
    expect(view.getByTestId("sector-heatmap-rank-8600")).toBeTruthy();
  });

  it("restores scope BEFORE periodEndDate on handoff resume, normalizes lineage->filings, and blocks blank '/' web dismiss ping-pong (D4)", async () => {
    expect(
      isHandoffFreshFromWeb({
        route: "/",
        ticker: null,
        tab: null,
        period: null,
        scope: null,
        source_device: "web",
        updated_at: new Date().toISOString(),
      }),
    ).toBe(false);

    expect(
      isHandoffFreshFromWeb({
        route: "/stress-test",
        ticker: null,
        tab: null,
        period: null,
        scope: null,
        source_device: "web",
        updated_at: new Date().toISOString(),
      }),
    ).toBe(true);

    const applyFn = (
      OverviewQueries as unknown as {
        applyWorkspaceHandoffContext?: (
          h: WorkspaceHandoffResponse,
          actions: {
            setLastTicker: (t: string) => void;
            setScope: (s: "CONSOLIDATED" | "SEPARATE") => void;
            setPeriod: (endDate: string | null, label?: string) => void;
            setPeriodType: (pt: "QUARTER" | "ANNUAL") => void;
          },
          currentPt: "QUARTER" | "ANNUAL",
        ) => void;
      }
    ).applyWorkspaceHandoffContext;
    expect(typeof applyFn).toBe("function");

    const setScope = jest.fn();
    const setPeriod = jest.fn();
    const setPeriodType = jest.fn();
    const setLastTicker = jest.fn();

    applyFn!(
      {
        route: "/companies/FPT",
        ticker: "FPT",
        tab: "lineage",
        period: "2025-09-30",
        scope: "SEPARATE",
        source_device: "web",
        updated_at: new Date().toISOString(),
      },
      { setLastTicker, setScope, setPeriod, setPeriodType },
      "QUARTER",
    );

    expect(setLastTicker).toHaveBeenCalledWith("FPT");
    expect(setScope.mock.invocationCallOrder[0]).toBeLessThan(
      setPeriod.mock.invocationCallOrder[0],
    );
    expect(setScope).toHaveBeenCalledWith("SEPARATE");
    expect(setPeriod).toHaveBeenCalledWith("2025-09-30", expect.stringContaining("25"));

    setPeriod.mockClear();
    applyFn!(
      {
        route: "/companies/FPT",
        ticker: "FPT",
        tab: "overview",
        period: null,
        scope: "CONSOLIDATED",
        source_device: "web",
        updated_at: new Date().toISOString(),
      },
      { setLastTicker, setScope, setPeriod, setPeriodType },
      "QUARTER",
    );
    expect(setPeriod).toHaveBeenCalledWith(null);
  });
});
