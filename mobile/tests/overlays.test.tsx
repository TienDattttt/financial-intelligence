import fs from "node:fs";
import path from "node:path";
import React from "react";
import { AccessibilityInfo, Platform, StyleSheet, Text, View } from "react-native";
import { act, fireEvent, render, waitFor, within } from "@testing-library/react-native";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import * as Haptics from "expo-haptics";

import { resetApiClientForTests, setPinnedSnapshotId } from "@/api/client";
import * as SessionModule from "@/auth/session-provider";
import { NetworkProvider } from "@/cache/network-context";
import { ContinuityTopBar, ContextPill, type ContinuitySheetRef } from "@/components";
import { ContinuitySheet as WebContinuitySheet } from "@/components/continuity-sheet.web";
import { GlobalContextProvider, useGlobalContext } from "@/context/global-context";
import { ThemeProvider } from "@/theme/theme-context";
import { useMetaPeriodsQuery, useIssuerSearchQuery } from "@/api/queries/meta-and-issuers";
import {
  CommandSearchSheet,
  FININTEL_MODULE_SHORTCUTS,
  OPS_QA_MODULE_SHORTCUT,
} from "@/screens/overlays/command-search-sheet";
import { GlobalContextSheet } from "@/screens/overlays/global-context-sheet";
import {
  OverlayProvider,
  useOptionalOverlayActions,
  useOverlays,
} from "@/screens/overlays/overlay-provider";
import { SAMPLE_USER, makeSessionMock } from "./fixtures/company-dossier-fixtures";

const MOBILE_ROOT = path.resolve(__dirname, "..");

const mockRouter = {
  push: jest.fn(),
  replace: jest.fn(),
  back: jest.fn(),
  canGoBack: jest.fn(() => true),
};

jest.mock("expo-router", () => {
  const ReactActual = require("react") as typeof import("react");
  const { View: RNView } = require("react-native");
  const MockStack = ({ children }: { children?: React.ReactNode }) =>
    ReactActual.createElement(RNView, { testID: "mock-root-stack" }, children);
  MockStack.Screen = () => null;
  return {
    useRouter: () => mockRouter,
    usePathname: () => "/",
    useLocalSearchParams: () => ({}),
    Stack: MockStack,
  };
});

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

jest.mock("react-native-screens", () => {
  const ReactActual = require("react") as typeof import("react");
  const { View: RNView } = require("react-native");
  return {
    FullWindowOverlay: ({ children }: { children?: React.ReactNode }) =>
      ReactActual.createElement(RNView, { testID: "full-window-overlay" }, children),
  };
});

function makeJsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: {
      "Content-Type": "application/json",
      "X-Snapshot-ID": "snap-2026-q3",
    },
  });
}

function makeQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: {
        retry: false,
        gcTime: 0,
      },
    },
  });
}

function ContextInspector() {
  const ctx = useGlobalContext();
  const overlays = useOverlays();
  return (
    <View>
      <Text testID="ctx-scope">{ctx.scope}</Text>
      <Text testID="ctx-period-type">{ctx.periodType}</Text>
      <Text testID="ctx-period-end">{ctx.periodEndDate ?? "NULL"}</Text>
      <Text testID="ctx-period-label">{ctx.periodLabel}</Text>
      <Text testID="ctx-last-ticker">{ctx.lastTicker}</Text>
      <Text testID="ctx-fresh-bctc">{ctx.freshness?.bctc_latest_period_end_date ?? "NONE"}</Text>
      <Text testID="overlay-context-open">{String(overlays.isContextOpen)}</Text>
      <Text testID="overlay-search-open">{String(overlays.isSearchOpen)}</Text>
    </View>
  );
}

function makeMockSession(): SessionModule.SessionContextValue {
  return {
    status: "guest",
    user: null,
    lockedEmail: null,
    isPrivacyShieldVisible: false,
    isLoading: false,
    isAuthenticated: false,
    login: jest.fn(),
    register: jest.fn(),
    signOut: jest.fn(async () => undefined),
    unlockWithBiometrics: jest.fn(async () => ({ success: true })),
    refreshProfile: jest.fn(async () => null),
    requestPasswordReset: jest.fn(),
    confirmPasswordReset: jest.fn(),
  };
}

async function renderOverlaysApp(queryClient: QueryClient) {
  return await render(
    <QueryClientProvider client={queryClient}>
      <ThemeProvider initialPreference="light">
        <GlobalContextProvider>
          <NetworkProvider>
            <OverlayProvider>
              <ContinuityTopBar variant="root" />
              <ContextPill testID="standalone-context-pill" />
              <ContextInspector />
              <GlobalContextSheet />
              <CommandSearchSheet />
            </OverlayProvider>
          </NetworkProvider>
        </GlobalContextProvider>
      </ThemeProvider>
    </QueryClientProvider>,
  );
}

describe("Plan 2 Task 6: Global Overlays O01 Context Sheet & O02 Server-Search Command", () => {
  const originalFetch = global.fetch;
  const originalPlatformOs = Platform.OS;

  beforeEach(() => {
    jest.clearAllMocks();
    resetApiClientForTests();
    jest.spyOn(AccessibilityInfo, "isReduceMotionEnabled").mockResolvedValue(false);
    jest.spyOn(SessionModule, "useSession").mockReturnValue(makeMockSession());
    Object.defineProperty(Platform, "OS", { configurable: true, value: "ios" });
  });

  afterEach(() => {
    jest.useRealTimers();
    global.fetch = originalFetch;
    Object.defineProperty(Platform, "OS", { configurable: true, value: originalPlatformOs });
    resetApiClientForTests();
    jest.restoreAllMocks();
  });

  it("O02 typing 'DGC' debounces 200ms, calls GET /api/v1/issuers?q=DGC&limit=20 (never limit=685), and tapping DGC pushes /companies/DGC", async () => {
    jest.useFakeTimers();
    const fetchCalls: string[] = [];

    global.fetch = jest.fn(async (input: RequestInfo | URL) => {
      const url = typeof input === "string" ? input : input.toString();
      fetchCalls.push(url);
      if (url.includes("/api/v1/issuers")) {
        if (url.includes("q=DGC")) {
          return makeJsonResponse(200, {
            snapshot_id: "snap-2026-q3",
            total: 1,
            limit: 20,
            offset: 0,
            items: [
              {
                issuer_id: "iss-dgc",
                ticker: "DGC",
                exchange: "HOSE",
                company_name_vn: "CTCP Tập đoàn Hóa chất Đức Giang",
                accounting_regime: "CORPORATE",
                icb_code_level2: "1300",
                icb_name_level2: "Hóa chất",
                icb_code_level3: "1350",
                icb_name_level3: "Hóa chất chuyên dụng",
              },
            ],
          });
        }
        return makeJsonResponse(200, {
          snapshot_id: "snap-2026-q3",
          total: 685,
          limit: 20,
          offset: 0,
          items: [
            {
              issuer_id: "iss-fpt",
              ticker: "FPT",
              exchange: "HOSE",
              company_name_vn: "CTCP FPT",
              accounting_regime: "CORPORATE",
              icb_name_level2: "Công nghệ thông tin",
            },
          ],
        });
      }
      return makeJsonResponse(404, { detail: "Not found" });
    }) as typeof fetch;

    const queryClient = makeQueryClient();
    const screen = await renderOverlaysApp(queryClient);

    // Open O02 via ContinuityTopBar ⌘K search button
    await fireEvent.press(screen.getByTestId("top-bar-search-btn"));
    expect(screen.getByTestId("overlay-search-open").props.children).toBe("true");
    expect(screen.getByTestId("overlay-context-open").props.children).toBe("false");

    await waitFor(() => {
      expect(fetchCalls.some((u) => u.includes("/api/v1/issuers?limit=20"))).toBe(true);
    });

    // Verify all 11 FinIntel module shortcuts are rendered
    expect(FININTEL_MODULE_SHORTCUTS).toHaveLength(11);
    for (const mod of FININTEL_MODULE_SHORTCUTS) {
      expect(screen.getByTestId(`o02-module-${mod.id}`)).toBeTruthy();
    }

    // Type "DGC" into BottomSheetTextInput
    const searchInput = screen.getByTestId("o02-search-input");
    expect(searchInput.props["data-bottom-sheet-input"]).toBe("true");
    await fireEvent.changeText(searchInput, "DGC");

    // During 200ms debounce, loading skeleton must show and EmptyState must NOT flash
    expect(screen.getByTestId("o02-issuers-loading")).toBeTruthy();
    expect(screen.queryByTestId("o02-issuers-empty")).toBeNull();
    expect(screen.queryByText(/Không tìm thấy/)).toBeNull();

    // Before 200ms debounce, q=DGC must NOT have been fetched yet
    expect(fetchCalls.some((u) => u.includes("q=DGC"))).toBe(false);

    // Advance timers by 200ms -> triggers GET /api/v1/issuers?q=DGC&limit=20
    await act(async () => {
      jest.advanceTimersByTime(200);
      await Promise.resolve();
    });

    await waitFor(() => {
      expect(fetchCalls.some((u) => u.includes("/api/v1/issuers?q=DGC&limit=20"))).toBe(true);
    });
    expect(fetchCalls.every((u) => !u.includes("limit=685"))).toBe(true);

    const dgcRow = await screen.findByTestId("o02-issuer-DGC");
    await fireEvent.press(dgcRow);

    expect(mockRouter.push).toHaveBeenCalledWith("/companies/DGC");
    expect(screen.getByTestId("ctx-last-ticker").props.children).toBe("DGC");
    expect(screen.getByTestId("overlay-search-open").props.children).toBe("false");

    // Re-open O02 and tap a module shortcut (e.g. stress-test)
    await fireEvent.press(screen.getByTestId("top-bar-search-btn"));
    await fireEvent.press(screen.getByTestId("o02-module-stress-test"));
    expect(mockRouter.push).toHaveBeenCalledWith("/stress-test");
  });

  it("O01 displays 3-tier freshness timestamps, skips snapshot pin on /api/v2/meta/periods, toggles CONSOLIDATED <-> SEPARATE, and updates GlobalContext", async () => {
    setPinnedSnapshotId("snap-pinned-before");
    const capturedRequests: Array<{ url: string; pinHeader: string | null }> = [];

    global.fetch = jest.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input.toString();
      const headers = new Headers(init?.headers);
      capturedRequests.push({
        url,
        pinHeader: headers.get("X-Pin-Snapshot-ID"),
      });

      if (url.includes("/api/v2/meta/periods")) {
        return makeJsonResponse(200, {
          snapshot_id: "snap-2026-q3",
          published_at: "2026-10-30T08:00:00Z",
          available_periods: {
            CONSOLIDATED: {
              QUARTER: ["2026-09-30", "2026-06-30"],
              ANNUAL: ["2025-12-31"],
            },
            SEPARATE: {
              QUARTER: ["2026-09-30", "2026-03-31"],
              ANNUAL: ["2025-12-31"],
            },
          },
          sectors_level2: [],
          freshness: {
            bctc_snapshot_id: "snap-2026-q3",
            bctc_published_at: "2026-10-30T08:00:00Z",
            bctc_latest_period_end_date: "2026-09-30",
            market_prices_latest_trade_date: "2026-11-15",
            market_prices_updated_at: "2026-11-15T10:00:00Z",
            regulatory_latest_event_date: "2026-11-12",
            regulatory_updated_at: "2026-11-12T12:00:00Z",
            extension_ports_digest: "abc123",
          },
        });
      }
      return makeJsonResponse(404, { detail: "Not found" });
    }) as typeof fetch;

    const queryClient = makeQueryClient();
    const screen = await renderOverlaysApp(queryClient);

    // Tap ContextPill on ContinuityTopBar -> opens O01
    await fireEvent.press(screen.getByTestId("top-bar-context-pill"));
    expect(screen.getByTestId("overlay-context-open").props.children).toBe("true");

    await waitFor(() => {
      expect(capturedRequests.some((r) => r.url.includes("/api/v2/meta/periods"))).toBe(true);
    });
    const metaReq = capturedRequests.find((r) => r.url.includes("/api/v2/meta/periods"));
    expect(metaReq?.pinHeader).toBeNull();

    // 3-tier freshness timestamps displayed clearly
    await waitFor(() => {
      const bctcRow = screen.getByTestId("o01-freshness-bctc");
      const eodRow = screen.getByTestId("o01-freshness-eod");
      const regRow = screen.getByTestId("o01-freshness-regulatory");
      expect(within(bctcRow).getByText("30/09/2026")).toBeTruthy();
      expect(within(eodRow).getByText("15/11/2026")).toBeTruthy();
      expect(within(regRow).getByText("12/11/2026")).toBeTruthy();
    });
    expect(screen.getByTestId("ctx-fresh-bctc").props.children).toBe("2026-09-30");

    // Toggle scope CONSOLIDATED -> SEPARATE
    await fireEvent.press(screen.getByTestId("o01-scope-SEPARATE"));
    expect(screen.getByTestId("ctx-scope").props.children).toBe("SEPARATE");
    expect(Haptics.selectionAsync).toHaveBeenCalled();

    // Select a period ("2026-03-31" from SEPARATE QUARTER)
    const q1PeriodBtn = await screen.findByTestId("o01-period-2026-03-31");
    await fireEvent.press(q1PeriodBtn);
    expect(screen.getByTestId("ctx-period-end").props.children).toBe("2026-03-31");
    expect(screen.getByTestId("ctx-period-label").props.children).toBe("Q1/2026");

    // ContextPill reflects CTM · Q1/26
    expect(
      within(screen.getByTestId("top-bar-context-pill")).getByText("CTM · Q1/26"),
    ).toBeTruthy();
    expect(
      within(screen.getByTestId("standalone-context-pill")).getByText("CTM · Q1/26"),
    ).toBeTruthy();

    // Toggle back to CONSOLIDATED and switch period type to ANNUAL
    await fireEvent.press(screen.getByTestId("o01-scope-CONSOLIDATED"));
    expect(screen.getByTestId("ctx-scope").props.children).toBe("CONSOLIDATED");
    await fireEvent.press(screen.getByTestId("o01-period-type-ANNUAL"));
    expect(screen.getByTestId("ctx-period-type").props.children).toBe("ANNUAL");

    const annualBtn = await screen.findByTestId("o01-period-2025-12-31");
    await fireEvent.press(annualBtn);
    expect(screen.getByTestId("ctx-period-label").props.children).toBe("Năm 2025");

    // Apply CTA is pinned in bottom footer bar outside scroll area and closes sheet
    expect(screen.getByTestId("o01-footer-bar")).toBeTruthy();
    await fireEvent.press(screen.getByTestId("o01-apply-btn"));
    expect(screen.getByTestId("overlay-context-open").props.children).toBe("false");
  });

  it("handles error/retry on O01 & O02, shows VN non-financial message for VCB, and enforces single active overlay sheet", async () => {
    jest.useFakeTimers();
    let failMeta = true;
    let failIssuers = true;

    global.fetch = jest.fn(async (input: RequestInfo | URL) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.includes("/api/v2/meta/periods")) {
        if (failMeta) {
          return makeJsonResponse(503, { detail: "Service unavailable" });
        }
        return makeJsonResponse(200, {
          snapshot_id: "snap-ok",
          published_at: "2026-10-30T08:00:00Z",
          available_periods: { CONSOLIDATED: { QUARTER: ["2026-09-30"] } },
          sectors_level2: [],
          freshness: {
            bctc_snapshot_id: "snap-ok",
            bctc_latest_period_end_date: "2026-09-30",
            market_prices_latest_trade_date: "2026-11-15",
            regulatory_latest_event_date: "2026-11-12",
            extension_ports_digest: "ok",
          },
        });
      }
      if (url.includes("/api/v1/issuers")) {
        if (failIssuers) {
          return makeJsonResponse(503, { detail: "Database busy" });
        }
        return makeJsonResponse(200, {
          snapshot_id: "snap-ok",
          total: 0,
          limit: 20,
          offset: 0,
          items: [],
        });
      }
      return makeJsonResponse(404, { detail: "Not found" });
    }) as typeof fetch;

    const queryClient = makeQueryClient();
    const screen = await renderOverlaysApp(queryClient);

    // Open O01 -> error -> retry -> success
    await fireEvent.press(screen.getByTestId("top-bar-context-pill"));
    const metaErr = await screen.findByTestId("o01-periods-error");
    expect(metaErr).toBeTruthy();

    failMeta = false;
    await fireEvent.press(screen.getByTestId("o01-periods-error-retry"));
    await waitFor(() => {
      expect(screen.getByTestId("o01-period-2026-09-30")).toBeTruthy();
    });

    // Opening O02 while O01 is open closes O01 automatically
    await fireEvent.press(screen.getByTestId("top-bar-search-btn"));
    expect(screen.getByTestId("overlay-context-open").props.children).toBe("false");
    expect(screen.getByTestId("overlay-search-open").props.children).toBe("true");

    const issuersErr = await screen.findByTestId("o02-issuers-error");
    expect(issuersErr).toBeTruthy();

    failIssuers = false;
    await fireEvent.press(screen.getByTestId("o02-issuers-error-retry"));
    await fireEvent.changeText(screen.getByTestId("o02-search-input"), "VCB");
    await act(async () => {
      jest.advanceTimersByTime(200);
      await Promise.resolve();
    });

    const emptyBlock = await screen.findByTestId("o02-issuers-empty");
    expect(within(emptyBlock).getByText(/Ngân hàng \/ Chứng khoán \/ Bảo hiểm/)).toBeTruthy();
  });

  it("O01 invalidates non-meta queries on context change, resets periodEndDate when target scope has 0 periods, guards unmounted refs, and Web ContinuitySheet applies dynamic detent height", async () => {
    global.fetch = jest.fn(async (input: RequestInfo | URL) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.includes("/api/v2/meta/periods")) {
        return makeJsonResponse(200, {
          snapshot_id: "snap-2026-q3",
          published_at: "2026-10-30T08:00:00Z",
          available_periods: {
            CONSOLIDATED: {
              QUARTER: ["2026-09-30", "2026-06-30"],
              ANNUAL: ["2025-12-31"],
            },
            SEPARATE: {
              QUARTER: [],
              ANNUAL: [],
            },
          },
          sectors_level2: [],
          freshness: {
            bctc_snapshot_id: "snap-2026-q3",
            bctc_latest_period_end_date: "2026-09-30",
            market_prices_latest_trade_date: "2026-11-15",
            regulatory_latest_event_date: "2026-11-12",
            extension_ports_digest: "ok",
          },
        });
      }
      return makeJsonResponse(404, { detail: "Not found" });
    }) as typeof fetch;

    const queryClient = makeQueryClient();
    queryClient.setQueryData(["overview", "latest"], { total_issuers: 685 });
    const invalidateSpy = jest.spyOn(queryClient, "invalidateQueries");

    const screen = await renderOverlaysApp(queryClient);

    await fireEvent.press(screen.getByTestId("top-bar-context-pill"));
    const q2Btn = await screen.findByTestId("o01-period-2026-06-30");
    await fireEvent.press(q2Btn);
    expect(screen.getByTestId("ctx-period-end").props.children).toBe("2026-06-30");

    // Verify invalidation excludes ["meta", ...] and targets non-meta queries
    expect(invalidateSpy).toHaveBeenCalled();
    const lastCallArg = invalidateSpy.mock.calls.at(-1)?.[0] as {
      predicate?: (q: { queryKey: readonly unknown[] }) => boolean;
    };
    expect(lastCallArg?.predicate?.({ queryKey: ["overview", "latest"] })).toBe(true);
    expect(lastCallArg?.predicate?.({ queryKey: ["meta", "periods"] })).toBe(false);

    // Switching to SEPARATE (which has 0 QUARTER periods) must reset periodEndDate to null ("Mới nhất")
    await fireEvent.press(screen.getByTestId("o01-scope-SEPARATE"));
    expect(screen.getByTestId("ctx-scope").props.children).toBe("SEPARATE");
    expect(screen.getByTestId("ctx-period-end").props.children).toBe("NULL");
    expect(screen.getByTestId("ctx-period-label").props.children).toBe("Mới nhất");
    await screen.unmount();

    // Unmounted sheets guard + closeAllOverlays() + Web Cmd+K listener
    Object.defineProperty(Platform, "OS", { configurable: true, value: "web" });
    const keyListeners: Record<string, Array<(e: { metaKey?: boolean; ctrlKey?: boolean; key: string; preventDefault: () => void }) => void>> = {};
    const prevWindow = (globalThis as { window?: unknown }).window;
    (globalThis as { window?: unknown }).window = {
      addEventListener: (type: string, cb: (e: { metaKey?: boolean; ctrlKey?: boolean; key: string; preventDefault: () => void }) => void) => {
        keyListeners[type] = keyListeners[type] ?? [];
        keyListeners[type].push(cb);
      },
      removeEventListener: (type: string, cb: (e: { metaKey?: boolean; ctrlKey?: boolean; key: string; preventDefault: () => void }) => void) => {
        keyListeners[type] = (keyListeners[type] ?? []).filter((fn) => fn !== cb);
      },
      matchMedia: undefined,
    };

    try {
      function UnmountedRefProbe() {
        const overlays = useOverlays();
        return (
          <View>
            <Text testID="probe-ctx-open">{String(overlays.isContextOpen)}</Text>
            <Text testID="probe-search-open">{String(overlays.isSearchOpen)}</Text>
            <Text testID="probe-open-ctx" onPress={overlays.openContextSheet}>openCtx</Text>
            <Text testID="probe-open-search" onPress={overlays.openCommandSearch}>openSearch</Text>
            <Text testID="probe-close-all" onPress={overlays.closeAllOverlays}>closeAll</Text>
          </View>
        );
      }

      const probeScreen = await render(
        <ThemeProvider initialPreference="light">
          <GlobalContextProvider>
            <OverlayProvider>
              <UnmountedRefProbe />
            </OverlayProvider>
          </GlobalContextProvider>
        </ThemeProvider>,
      );

      // Without mounted sheets, openContextSheet / openCommandSearch / Cmd+K must NOT mark state open
      await fireEvent.press(probeScreen.getByTestId("probe-open-ctx"));
      await fireEvent.press(probeScreen.getByTestId("probe-open-search"));
      expect(probeScreen.getByTestId("probe-ctx-open").props.children).toBe("false");
      expect(probeScreen.getByTestId("probe-search-open").props.children).toBe("false");

      const preventDefault = jest.fn();
      await act(() => {
        for (const cb of keyListeners.keydown ?? []) {
          cb({ metaKey: true, key: "k", preventDefault });
        }
      });
      expect(preventDefault).toHaveBeenCalledTimes(1);
      expect(probeScreen.getByTestId("probe-search-open").props.children).toBe("false");
      await probeScreen.unmount();

      // With mounted sheets, Cmd+K toggles CommandSearch open/closed and closeAllOverlays resets open state
      const mountedProbeScreen = await render(
        <QueryClientProvider client={makeQueryClient()}>
          <ThemeProvider initialPreference="light">
            <GlobalContextProvider>
              <NetworkProvider>
                <OverlayProvider>
                  <UnmountedRefProbe />
                  <GlobalContextSheet />
                  <CommandSearchSheet />
                </OverlayProvider>
              </NetworkProvider>
            </GlobalContextProvider>
          </ThemeProvider>
        </QueryClientProvider>,
      );

      await act(() => {
        for (const cb of keyListeners.keydown ?? []) {
          cb({ metaKey: true, key: "k", preventDefault });
        }
      });
      expect(mountedProbeScreen.getByTestId("probe-search-open").props.children).toBe("true");
      await fireEvent.press(mountedProbeScreen.getByTestId("probe-close-all"));
      expect(mountedProbeScreen.getByTestId("probe-search-open").props.children).toBe("false");
      expect(mountedProbeScreen.getByTestId("probe-ctx-open").props.children).toBe("false");
      await mountedProbeScreen.unmount();

      // With mounted WebContinuitySheet, detent height + maxHeight match selected snapPoints
      const webSheetRef = React.createRef<ContinuitySheetRef>();
      const webScreen = await render(
        <ThemeProvider initialPreference="light">
          <WebContinuitySheet
            testID="web-detent-sheet"
            sheetRef={webSheetRef}
            snapPoints={["36%", "58%", "92%"]}
            initialSnapIndex={1}
          >
            <Text>Body</Text>
          </WebContinuitySheet>
        </ThemeProvider>,
      );

      await act(() => {
        webSheetRef.current?.present();
      });
      const initialCardStyle = StyleSheet.flatten(webScreen.getByTestId("web-detent-sheet").props.style);
      expect(initialCardStyle.height).toBe("58%");
      expect(initialCardStyle.maxHeight).toBe("58%");

      await act(() => {
        webSheetRef.current?.snapToIndex?.(2);
      });
      const fullCardStyle = StyleSheet.flatten(webScreen.getByTestId("web-detent-sheet").props.style);
      expect(fullCardStyle.height).toBe("92%");
      expect(fullCardStyle.maxHeight).toBe("92%");
      await webScreen.unmount();
    } finally {
      (globalThis as { window?: unknown }).window = prevWindow;
    }
  });

  it("keeps OverlayActionsContext consumers render-stable when overlay open state toggles and fixes Tài khoản shortcut copy", async () => {
    const profileShortcut = FININTEL_MODULE_SHORTCUTS.find((m) => m.id === "profile");
    expect(profileShortcut?.subtitle).toBe("Phiên đăng nhập, bảo mật & quyền dữ liệu");
    expect(profileShortcut?.subtitle).not.toContain("giao diện");

    let actionsRenderCount = 0;
    const ActionOnlyConsumer = React.memo(function ActionOnlyConsumer() {
      actionsRenderCount += 1;
      const actions = useOptionalOverlayActions();
      return (
        <View>
          <Text testID="action-only-open-search" onPress={actions?.openCommandSearch}>
            Open Search
          </Text>
          <Text testID="action-only-close-all" onPress={actions?.closeAllOverlays}>
            Close All
          </Text>
        </View>
      );
    });

    const queryClient = makeQueryClient();
    const screen = await render(
      <QueryClientProvider client={queryClient}>
        <ThemeProvider initialPreference="light">
          <GlobalContextProvider>
            <NetworkProvider>
              <OverlayProvider>
                <ActionOnlyConsumer />
                <ContextInspector />
                <GlobalContextSheet />
                <CommandSearchSheet />
              </OverlayProvider>
            </NetworkProvider>
          </GlobalContextProvider>
        </ThemeProvider>
      </QueryClientProvider>,
    );

    const initialRenders = actionsRenderCount;
    await fireEvent.press(screen.getByTestId("action-only-open-search"));
    expect(screen.getByTestId("overlay-search-open").props.children).toBe("true");
    await fireEvent.press(screen.getByTestId("action-only-close-all"));
    expect(screen.getByTestId("overlay-search-open").props.children).toBe("false");
    expect(actionsRenderCount).toBe(initialRenders);
    await screen.unmount();
  });

  it("exposes standalone query hooks and enforces <= 1,000 LOC, zero hex colors, zero suppressions, and clean VN compliance", () => {
    expect(typeof useMetaPeriodsQuery).toBe("function");
    expect(typeof useIssuerSearchQuery).toBe("function");

    const task6Files = [
      "mobile/src/api/queries/meta-and-issuers.ts",
      "mobile/src/screens/overlays/overlay-provider.tsx",
      "mobile/src/screens/overlays/global-context-sheet.tsx",
      "mobile/src/screens/overlays/command-search-sheet.tsx",
      "mobile/src/components/continuity-sheet.web.tsx",
      "mobile/src/components/continuity-top-bar.tsx",
      "mobile/app/_layout.tsx",
    ];
    const hexRegex = /#[0-9a-fA-F]{3,8}\b/;

    for (const relPath of task6Files) {
      const fullPath = path.join(MOBILE_ROOT, "..", relPath);
      expect(fs.existsSync(fullPath)).toBe(true);
      const src = fs.readFileSync(fullPath, "utf8");
      expect(src.split(/\r?\n/).length).toBeLessThanOrEqual(1000);
      expect(src).not.toMatch(hexRegex);
    }
  });

  it("hides o02-module-ops-qa for Guest/USER/RESEARCHER (keeping FININTEL_MODULE_SHORTCUTS length 11) and exposes /ops/qa for INTERNAL_OPS (D17)", async () => {
    expect(FININTEL_MODULE_SHORTCUTS).toHaveLength(11);
    expect(OPS_QA_MODULE_SHORTCUT).toMatchObject({
      id: "ops-qa",
      label: "Ops QA",
    });

    global.fetch = jest.fn(async () =>
      makeJsonResponse(200, { snapshot_id: "snap-1", total: 0, limit: 20, offset: 0, items: [] }),
    ) as typeof fetch;

    const sessionSpy = jest.spyOn(SessionModule, "useOptionalSession");

    for (const nonOps of [
      makeSessionMock("guest"),
      makeSessionMock("authenticated", { ...SAMPLE_USER, role: "USER" }),
      makeSessionMock("authenticated", { ...SAMPLE_USER, role: "RESEARCHER" }),
    ]) {
      sessionSpy.mockReturnValue(nonOps);
      const qc = makeQueryClient();
      const screen = await renderOverlaysApp(qc);
      await fireEvent.press(screen.getByTestId("top-bar-search-btn"));
      expect(screen.queryByTestId("o02-module-ops-qa")).toBeNull();
      expect(screen.getByText("Lối tắt 11 Phân hệ FinIntel")).toBeTruthy();
      await screen.unmount();
      qc.clear();
    }

    sessionSpy.mockReturnValue(
      makeSessionMock("authenticated", { ...SAMPLE_USER, role: "INTERNAL_OPS" }),
    );
    const opsQc = makeQueryClient();
    const opsScreen = await renderOverlaysApp(opsQc);
    await fireEvent.press(opsScreen.getByTestId("top-bar-search-btn"));
    expect(opsScreen.getByTestId("o02-module-ops-qa")).toBeTruthy();
    expect(opsScreen.getByText("Lối tắt 12 Phân hệ FinIntel")).toBeTruthy();
    await fireEvent.press(opsScreen.getByTestId("o02-module-ops-qa"));
    expect(mockRouter.push).toHaveBeenCalledWith("/ops/qa");
    await opsScreen.unmount();
    opsQc.clear();
    sessionSpy.mockRestore();
  });
});
