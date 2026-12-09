import React from "react";
import {
  AccessibilityInfo,
  AppState,
  Dimensions,
  Platform,
  Text,
  type AppStateStatus,
} from "react-native";
import { act, cleanup, fireEvent, render, waitFor } from "@testing-library/react-native";
import NetInfo, { type NetInfoState, NetInfoStateType } from "@react-native-community/netinfo";
import {
  QueryClient,
  QueryClientProvider,
  focusManager,
  onlineManager,
} from "@tanstack/react-query";

import { resetApiClientForTests } from "@/api/client";
import * as SessionModule from "@/auth/session-provider";
import type { UserProfileResponse } from "@/auth/session-provider";
import { NetworkProvider, useNetworkStatus } from "@/cache/network-context";
import { ToastProvider } from "@/components";
import { GlobalContextProvider } from "@/context/global-context";
import { CompanyDossierScreen } from "@/screens/company";
import { MethodologyScreen } from "@/screens/methodology";
import { OverviewScreen } from "@/screens/overview";
import { OverlayProvider } from "@/screens/overlays/overlay-provider";
import { ScreenerScreen } from "@/screens/screener";
import { WatchlistScreen } from "@/screens/watchlist";
import { ThemeProvider } from "@/theme/theme-context";
import type { components } from "@/types/api.generated";

const mockRouter = {
  push: jest.fn(),
  replace: jest.fn(),
  back: jest.fn(),
  canGoBack: jest.fn(() => true),
  setParams: jest.fn(),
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

jest.mock("@gorhom/bottom-sheet", () => {
  const ReactActual = require("react") as typeof import("react");
  const { ScrollView, TextInput, View: RNView } = require("react-native");

  const BottomSheetModal = ReactActual.forwardRef<
    { present: () => void; dismiss: () => void; snapToIndex: () => void; close: () => void },
    { children?: React.ReactNode; onDismiss?: () => void }
  >((props, ref) => {
    ReactActual.useImperativeHandle(ref, () => ({
      present: jest.fn(),
      dismiss: () => props.onDismiss?.(),
      snapToIndex: jest.fn(),
      close: () => props.onDismiss?.(),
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
  >((props, ref) =>
    ReactActual.createElement(TextInput, {
      ...props,
      ref,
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
        initialNumToRender: 20,
        maxToRenderPerBatch: 20,
        ...props,
        ref,
      }),
    ),
  };
});

let mockNetInfoListeners: Array<(state: NetInfoState) => void> = [];
let mockInitialNetInfoState: NetInfoState = {
  type: NetInfoStateType.wifi,
  isConnected: true,
  isInternetReachable: true,
  details: {
    isConnectionExpensive: false,
    ssid: null,
    bssid: null,
    strength: null,
    ipAddress: null,
    subnet: null,
    frequency: null,
    linkSpeed: null,
    rxLinkSpeed: null,
    txLinkSpeed: null,
  },
};
const mockNetInfoUnsubscribe = jest.fn((cb?: (state: NetInfoState) => void) => {
  if (cb) {
    mockNetInfoListeners = mockNetInfoListeners.filter((listener) => listener !== cb);
  }
});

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
    addEventListener: jest.fn((cb: (state: NetInfoState) => void) => {
      mockNetInfoListeners.push(cb);
      return () => mockNetInfoUnsubscribe(cb);
    }),
    fetch: jest.fn(async () => mockInitialNetInfoState),
  },
}));

type SnapshotOverviewResponse = components["schemas"]["SnapshotOverviewResponse"];
type SectorRiskSummaryResponse = components["schemas"]["SectorRiskSummaryResponse"];
type MarketChangesResponse = components["schemas"]["MarketChangesResponse"];
type WatchlistsListResponse = components["schemas"]["WatchlistsListResponse"];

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
  ],
  top_deteriorating: [],
};

const SAMPLE_MARKET_CHANGES: MarketChangesResponse = {
  snapshot_id: "snap-2026-q1",
  statement_scope: "CONSOLIDATED",
  period_type: "QUARTER",
  items: [],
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

function makeNetState(overrides: Partial<NetInfoState>): NetInfoState {
  return {
    ...mockInitialNetInfoState,
    ...overrides,
  } as NetInfoState;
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

function NetworkProbe(): React.ReactElement {
  const status = useNetworkStatus();
  return <Text testID="network-status-probe">{status.isOnline ? "online" : "offline"}</Text>;
}

async function renderScreenWithProviders(ui: React.ReactElement, client: QueryClient) {
  return await render(
    <ThemeProvider initialPreference="light">
      <GlobalContextProvider initialScope="CONSOLIDATED" initialPeriodType="QUARTER">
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

describe("Data fetching lifecycle: AppState focus, NetInfo onlineManager, and paused offline states", () => {
  const originalFetch = global.fetch;
  const originalPlatformOs = Platform.OS;
  let originalAppStateCurrent: AppStateStatus;
  let appStateListeners: Array<(next: AppStateStatus) => void> = [];
  let appStateRemoveSpy: jest.Mock;

  beforeEach(() => {
    resetApiClientForTests();
    mockRouter.push.mockReset();
    mockRouter.replace.mockReset();
    mockRouter.back.mockReset();
    mockNetInfoListeners = [];
    mockNetInfoUnsubscribe.mockClear();
    mockInitialNetInfoState = makeNetState({
      type: NetInfoStateType.wifi,
      isConnected: true,
      isInternetReachable: true,
    });
    onlineManager.setOnline(true);
    focusManager.setFocused(true);

    originalAppStateCurrent = (AppState.currentState ?? "active") as AppStateStatus;
    appStateListeners = [];
    appStateRemoveSpy = jest.fn();

    jest.spyOn(AccessibilityInfo, "isReduceMotionEnabled").mockResolvedValue(true);
    jest.spyOn(Dimensions, "get").mockReturnValue({
      width: 375,
      height: 812,
      scale: 2,
      fontScale: 1,
    });
  });

  afterEach(() => {
    cleanup();
    for (const client of activeClients.splice(0)) {
      client.clear();
    }
    resetApiClientForTests();
    global.fetch = originalFetch;
    Platform.OS = originalPlatformOs;
    Object.defineProperty(AppState, "currentState", {
      configurable: true,
      value: originalAppStateCurrent,
    });
    onlineManager.setOnline(true);
    focusManager.setFocused(true);
    jest.restoreAllMocks();
  });

  function setupNativeAppStateMock(initialState: AppStateStatus) {
    Platform.OS = "ios";
    Object.defineProperty(AppState, "currentState", {
      configurable: true,
      value: initialState,
    });
    return jest
      .spyOn(AppState, "addEventListener")
      .mockImplementation((_type, handler) => {
        const listener = handler as (next: AppStateStatus) => void;
        appStateListeners.push(listener);
        return {
          remove: () => {
            appStateRemoveSpy();
            appStateListeners = appStateListeners.filter((item) => item !== listener);
          },
        } as ReturnType<typeof AppState.addEventListener>;
      });
  }

  it("syncs AppState background -> active to focusManager.isFocused() on native (ios) and removes listener on unmount", async () => {
    const addListenerSpy = setupNativeAppStateMock("background");

    const tree = await render(
      <NetworkProvider>
        <NetworkProbe />
      </NetworkProvider>,
    );

    await waitFor(() => {
      expect(addListenerSpy).toHaveBeenCalledWith("change", expect.any(Function));
    });
    expect(focusManager.isFocused()).toBe(false);

    await act(() => {
      appStateListeners.forEach((cb) => cb("active"));
    });
    expect(focusManager.isFocused()).toBe(true);

    await act(() => {
      appStateListeners.forEach((cb) => cb("background"));
    });
    expect(focusManager.isFocused()).toBe(false);

    await act(() => {
      appStateListeners.forEach((cb) => cb("active"));
    });
    expect(focusManager.isFocused()).toBe(true);

    await tree.unmount();
    expect(appStateRemoveSpy).toHaveBeenCalledTimes(1);
    expect(appStateListeners).toHaveLength(0);
    expect(mockNetInfoUnsubscribe).toHaveBeenCalledTimes(1);
  });

  it("does not attach AppState focus listener on web", async () => {
    Platform.OS = "web";
    const addListenerSpy = jest.spyOn(AppState, "addEventListener");

    const tree = await render(
      <NetworkProvider>
        <NetworkProbe />
      </NetworkProvider>,
    );

    await waitFor(() => {
      expect(tree.getByTestId("network-status-probe").props.children).toBe("online");
    });
    expect(addListenerSpy).not.toHaveBeenCalled();

    await tree.unmount();
  });

  it("syncs NetInfo connectivity transitions to onlineManager.isOnline() and NetworkStatus context", async () => {
    setupNativeAppStateMock("active");

    const tree = await render(
      <NetworkProvider>
        <NetworkProbe />
      </NetworkProvider>,
    );

    await waitFor(() => {
      expect(NetInfo.addEventListener).toHaveBeenCalledTimes(1);
      expect(tree.getByTestId("network-status-probe").props.children).toBe("online");
    });
    expect(onlineManager.isOnline()).toBe(true);

    await act(() => {
      mockNetInfoListeners.forEach((cb) =>
        cb(
          makeNetState({
            type: NetInfoStateType.none,
            isConnected: false,
            isInternetReachable: false,
          }),
        ),
      );
    });

    expect(onlineManager.isOnline()).toBe(false);
    expect(tree.getByTestId("network-status-probe").props.children).toBe("offline");

    await act(() => {
      mockNetInfoListeners.forEach((cb) =>
        cb(
          makeNetState({
            type: NetInfoStateType.wifi,
            isConnected: true,
            isInternetReachable: true,
          }),
        ),
      );
    });

    expect(onlineManager.isOnline()).toBe(true);
    expect(tree.getByTestId("network-status-probe").props.children).toBe("online");

    await tree.unmount();
    expect(mockNetInfoUnsubscribe).toHaveBeenCalledTimes(1);
  });

  it("OverviewScreen shows non-blank offline/retry state (not false empty) when fetchStatus === 'paused' with no cached data", async () => {
    setupNativeAppStateMock("active");
    mockInitialNetInfoState = makeNetState({
      type: NetInfoStateType.none,
      isConnected: false,
      isInternetReachable: false,
    });
    onlineManager.setOnline(false);

    jest.spyOn(SessionModule, "useSession").mockReturnValue(makeSessionMock("guest"));

    const fetchMock = jest.fn(async (input: RequestInfo | URL) => {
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
      return makeJsonResponse(404, { detail: "Unexpected route" });
    });
    global.fetch = fetchMock as typeof fetch;

    const client = createTestQueryClient();
    const screen = await render(
      <ThemeProvider initialPreference="light">
        <GlobalContextProvider initialScope="CONSOLIDATED" initialPeriodType="QUARTER">
          <NetworkProvider>
            <QueryClientProvider client={client}>
              <ToastProvider>
                <OverlayProvider>
                  <OverviewScreen />
                </OverlayProvider>
              </ToastProvider>
            </QueryClientProvider>
          </NetworkProvider>
        </GlobalContextProvider>
      </ThemeProvider>,
    );

    await waitFor(() => {
      expect(screen.getByTestId("s05-offline-retry")).toBeTruthy();
    });

    expect(screen.queryByTestId("s05-empty-state")).toBeNull();
    expect(screen.queryByTestId("s05-changes-empty")).toBeNull();
    expect(screen.queryAllByTestId(/skeleton-shimmer/)).toHaveLength(0);
    expect(fetchMock).not.toHaveBeenCalled();

    // Recover connectivity and tap retry -> fetches and renders KPIs
    await act(() => {
      mockNetInfoListeners.forEach((cb) =>
        cb(
          makeNetState({
            type: NetInfoStateType.wifi,
            isConnected: true,
            isInternetReachable: true,
          }),
        ),
      );
    });

    const retryBtn = screen.queryByTestId("s05-offline-retry-retry");
    if (retryBtn) {
      await act(async () => {
        await fireEvent.press(retryBtn);
      });
    }

    await waitFor(() => {
      expect(screen.getByTestId("s05-kpi-total")).toBeTruthy();
    });
    expect(screen.queryByTestId("s05-offline-retry")).toBeNull();
  });

  it("WatchlistScreen shows offline/retry state (not false empty watchlists) when authenticated & fetchStatus === 'paused' with no cached data", async () => {
    setupNativeAppStateMock("active");
    mockInitialNetInfoState = makeNetState({
      type: NetInfoStateType.none,
      isConnected: false,
      isInternetReachable: false,
    });
    onlineManager.setOnline(false);

    jest
      .spyOn(SessionModule, "useSession")
      .mockReturnValue(makeSessionMock("authenticated", SAMPLE_USER));

    const watchlistsPayload: WatchlistsListResponse = {
      watchlists: [
        {
          watchlist_id: "wl-default",
          name: "Theo dõi chính",
          is_default: true,
          items: ["DGC"],
          created_at: "2026-01-01T00:00:00Z",
          updated_at: "2026-01-01T00:00:00Z",
        },
      ],
      limits: {
        max_watchlists: 10,
        max_items_per_watchlist: 50,
        max_notes: 200,
        max_saved_screens: 20,
      },
    };

    const fetchMock = jest.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith("/api/v3/workspace/watchlists")) {
        return makeJsonResponse(200, watchlistsPayload);
      }
      if (url.includes("/api/v3/workspace/notes/")) {
        return makeJsonResponse(200, { notes: [] });
      }
      if (url.endsWith("/api/v3/workspace/saved-screens")) {
        return makeJsonResponse(200, { screens: [] });
      }
      return makeJsonResponse(404, { detail: "Unexpected route" });
    });
    global.fetch = fetchMock as typeof fetch;

    const client = createTestQueryClient();
    const screen = await render(
      <ThemeProvider initialPreference="light">
        <GlobalContextProvider initialScope="CONSOLIDATED" initialPeriodType="QUARTER">
          <NetworkProvider>
            <QueryClientProvider client={client}>
              <ToastProvider>
                <OverlayProvider>
                  <WatchlistScreen />
                </OverlayProvider>
              </ToastProvider>
            </QueryClientProvider>
          </NetworkProvider>
        </GlobalContextProvider>
      </ThemeProvider>,
    );

    await waitFor(() => {
      expect(screen.getByTestId("s16-cloud-offline-retry")).toBeTruthy();
    });

    expect(screen.queryByTestId("s16-cloud-empty-watchlists")).toBeNull();
    expect(fetchMock).not.toHaveBeenCalled();

    // Recover connectivity and tap retry -> loads cloud watchlist
    await act(() => {
      mockNetInfoListeners.forEach((cb) =>
        cb(
          makeNetState({
            type: NetInfoStateType.wifi,
            isConnected: true,
            isInternetReachable: true,
          }),
        ),
      );
    });

    const cloudRetryBtn = screen.queryByTestId("s16-cloud-offline-retry-retry");
    if (cloudRetryBtn) {
      await act(async () => {
        await fireEvent.press(cloudRetryBtn);
      });
    }

    await waitFor(() => {
      expect(screen.getByTestId("s16-cloud-ticker-DGC")).toBeTruthy();
    });
  });

  it("OverviewScreen does not render a duplicate inline s05-offline-stale-banner when cached data is shown offline", async () => {
    setupNativeAppStateMock("active");
    mockInitialNetInfoState = makeNetState({
      type: NetInfoStateType.none,
      isConnected: false,
      isInternetReachable: false,
    });
    onlineManager.setOnline(false);

    jest.spyOn(SessionModule, "useSession").mockReturnValue(makeSessionMock("guest"));

    const client = createTestQueryClient();
    client.setQueryData(
      ["overview", "snapshot", "CONSOLIDATED", "QUARTER", "latest"],
      SAMPLE_OVERVIEW,
    );
    client.setQueryData(
      ["sectors", "risk-summary", "CONSOLIDATED", "QUARTER", "latest"],
      SAMPLE_SECTORS_RESPONSE,
    );
    client.setQueryData(
      ["market-changes", "CONSOLIDATED", "QUARTER", 10, "all"],
      SAMPLE_MARKET_CHANGES,
    );

    const screen = await renderScreenWithProviders(<OverviewScreen />, client);

    await waitFor(() => {
      expect(screen.getByTestId("s05-kpi-total")).toBeTruthy();
    });

    expect(screen.queryByTestId("s05-offline-stale-banner")).toBeNull();
    expect(screen.getByText(/Cập nhật/)).toBeTruthy();
  });

  it("CompanyDossierScreen shows s08-offline-retry (not s08-empty-state) when fetchStatus === 'paused' with no cached data", async () => {
    setupNativeAppStateMock("active");
    mockInitialNetInfoState = makeNetState({
      type: NetInfoStateType.none,
      isConnected: false,
      isInternetReachable: false,
    });
    onlineManager.setOnline(false);

    jest.spyOn(SessionModule, "useSession").mockReturnValue(makeSessionMock("guest"));

    const fetchMock = jest.fn(async () => makeJsonResponse(404, { detail: "Offline" }));
    global.fetch = fetchMock as typeof fetch;

    const client = createTestQueryClient();
    const screen = await renderScreenWithProviders(<CompanyDossierScreen ticker="DGC" />, client);

    await waitFor(() => {
      expect(screen.getByTestId("s08-offline-retry")).toBeTruthy();
    });

    expect(screen.queryByTestId("s08-empty-state")).toBeNull();
    expect(screen.queryAllByTestId(/skeleton-shimmer/)).toHaveLength(0);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("ScreenerScreen shows s06-offline-retry (not s06-empty-state) when fetchStatus === 'paused' with no cached data, and recovers on retry", async () => {
    setupNativeAppStateMock("active");
    mockInitialNetInfoState = makeNetState({
      type: NetInfoStateType.none,
      isConnected: false,
      isInternetReachable: false,
    });
    onlineManager.setOnline(false);

    jest.spyOn(SessionModule, "useSession").mockReturnValue(makeSessionMock("guest"));

    const screenerPayload: components["schemas"]["ScreenerResponse"] = {
      snapshot_id: "snap-2026-q1",
      statement_scope: "CONSOLIDATED",
      period_type: "QUARTER",
      period_end_date: "2026-03-31",
      total: 1,
      limit: 100,
      offset: 0,
      items: [
        {
          issuer_id: "issuer-dgc",
          ticker: "DGC",
          company_name_vn: "Tập đoàn Hóa chất Đức Giang",
          exchange: "HOSE",
          accounting_regime: "CORPORATE",
          icb_code_level2: "1300",
          icb_name_level2: "Hóa chất",
          statement_scope: "CONSOLIDATED",
          period_type: "QUARTER",
          period_end_date: "2026-03-31",
          taxonomy_version: "TT200_2014",
          calibrated_distress_prob: 0.018,
          risk_tier: "R1",
          altman_z_double_prime: 5.4,
          altman_zone: "SAFE_ZONE",
          beneish_m8_score: -2.4,
          beneish_flag: "VALID",
          piotroski_f_score: 8,
          red_flag_count: 0,
          critical_red_flag_count: 0,
          roe_total: 0.24,
          roe_total_flag: null,
          debt_to_equity: 0.25,
        },
      ],
    };

    const fetchMock = jest.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes("/api/v1/screener")) {
        return makeJsonResponse(200, screenerPayload);
      }
      return makeJsonResponse(404, { detail: "Unexpected route" });
    });
    global.fetch = fetchMock as typeof fetch;

    const client = createTestQueryClient();
    const screen = await renderScreenWithProviders(<ScreenerScreen />, client);

    await waitFor(() => {
      expect(screen.getByTestId("s06-offline-retry")).toBeTruthy();
    });

    expect(screen.queryByTestId("s06-empty-state")).toBeNull();
    expect(screen.queryAllByTestId(/skeleton-shimmer/)).toHaveLength(0);
    expect(fetchMock).not.toHaveBeenCalled();

    await act(() => {
      mockNetInfoListeners.forEach((cb) =>
        cb(
          makeNetState({
            type: NetInfoStateType.wifi,
            isConnected: true,
            isInternetReachable: true,
          }),
        ),
      );
    });

    const s06RetryBtn = screen.queryByTestId("s06-offline-retry-retry");
    if (s06RetryBtn) {
      await act(async () => {
        await fireEvent.press(s06RetryBtn);
      });
    }

    await waitFor(() => {
      expect(screen.getByTestId("s06-card-DGC")).toBeTruthy();
    });
    expect(screen.queryByTestId("s06-offline-retry")).toBeNull();
  });

  it("MethodologyScreen shows s22-offline-retry (not blank null) across tabs when fetchStatus === 'paused' with no cached data", async () => {
    setupNativeAppStateMock("active");
    mockInitialNetInfoState = makeNetState({
      type: NetInfoStateType.none,
      isConnected: false,
      isInternetReachable: false,
    });
    onlineManager.setOnline(false);

    jest.spyOn(SessionModule, "useSession").mockReturnValue(makeSessionMock("guest"));

    const fetchMock = jest.fn(async () => makeJsonResponse(404, { detail: "Offline" }));
    global.fetch = fetchMock as typeof fetch;

    const client = createTestQueryClient();
    const screen = await renderScreenWithProviders(<MethodologyScreen />, client);

    await waitFor(() => {
      expect(screen.getByTestId("s22-offline-retry")).toBeTruthy();
    });
    expect(screen.queryAllByTestId(/skeleton-shimmer/)).toHaveLength(0);

    await fireEvent.press(screen.getByTestId("s22-tab-model"));
    await waitFor(() => {
      expect(screen.getByTestId("s22-offline-retry")).toBeTruthy();
    });

    await fireEvent.press(screen.getByTestId("s22-tab-tt99"));
    await waitFor(() => {
      expect(screen.getByTestId("s22-offline-retry")).toBeTruthy();
    });

    expect(fetchMock).not.toHaveBeenCalled();
  });
});
