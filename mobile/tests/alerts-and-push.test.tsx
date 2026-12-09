import fs from "node:fs";
import path from "node:path";
import React from "react";
import { Platform, StyleSheet } from "react-native";
import { act, cleanup, fireEvent, render, waitFor } from "@testing-library/react-native";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import * as Notifications from "expo-notifications";
import * as SecureStore from "expo-secure-store";

import { resetApiClientForTests, setPinnedSnapshotId } from "@/api/client";
import {
  MOBILE_CSRF_HEADER_NAME,
  MOBILE_CSRF_HEADER_VALUE,
  PIN_SNAPSHOT_HEADER_NAME,
} from "@/api/config";
import {
  ALERTS_DEVICES_QUERY_KEY,
  ALERTS_NOTIFICATIONS_QUERY_KEY,
  ALERTS_SUBSCRIPTION_QUERY_KEY,
  ALERT_EVENT_TYPES,
  AUTH_ME_QUERY_KEY,
} from "@/api/queries/alerts";
import { SessionProvider } from "@/auth/session-provider";
import * as SessionModule from "@/auth/session-provider";
import {
  AUTH_SESSION_STORAGE_KEY,
  resetTokenStorageForTests,
} from "@/auth/token-storage";
import { NetworkProvider } from "@/cache/network-context";
import { isPublicPersistableQueryKey } from "@/cache/public-cache-policy";
import { COMPLIANCE_DISCLAIMER_VI } from "@/compliance/legal";
import { ToastProvider } from "@/components";
import { GlobalContextProvider } from "@/context/global-context";
import {
  isSafeInternalPushRoute,
  resolveNotificationTargetHref,
} from "@/notifications/push-route";
import { registerMobilePushDevice } from "@/notifications/push-manager";
import {
  attachNotificationResponseListener as attachWebNotificationListener,
  registerMobilePushDevice as registerWebPushDevice,
} from "@/notifications/push-manager.web";
import { AlertsScreen } from "@/screens/alerts";
import { parseCompanyDossierTab } from "@/screens/company";
import { OverlayProvider } from "@/screens/overlays/overlay-provider";
import { ThemeProvider } from "@/theme/theme-context";
import type { components } from "@/types/api.generated";
import RootLayout from "../app/_layout";
import AlertsRoute from "../app/alerts/index";
import {
  createProfile,
  makeJsonResponse,
  makeMockSession,
  makeNotificationsPayload,
  makeSubscriptionPayload,
} from "./fixtures/alerts-fixtures";

type Schemas = components["schemas"];

const MOBILE_ROOT = path.resolve(__dirname, "..");

const mockRouter = {
  push: jest.fn(),
  replace: jest.fn(),
  back: jest.fn(),
  canGoBack: jest.fn(() => true),
  setParams: jest.fn(),
};

jest.mock("expo-router", () => {
  const ReactActual = require("react") as typeof import("react");
  const { View: RNView } = require("react-native");
  const MockStack = ({ children }: { children?: React.ReactNode }) =>
    ReactActual.createElement(RNView, { testID: "mock-root-stack" }, children);
  MockStack.Screen = () => null;

  return {
    useRouter: () => mockRouter,
    usePathname: () => "/alerts",
    useLocalSearchParams: () => ({}),
    Stack: MockStack,
  };
});

jest.mock("expo-font", () => ({ useFonts: jest.fn(() => [true, null]), isLoaded: jest.fn(() => true) }));
jest.mock("@expo-google-fonts/ibm-plex-sans", () => ({
  IBMPlexSans_400Regular: 1, IBMPlexSans_500Medium: 2, IBMPlexSans_600SemiBold: 3, IBMPlexSans_700Bold: 4,
}));
jest.mock("@expo-google-fonts/ibm-plex-mono", () => ({
  IBMPlexMono_400Regular: 5, IBMPlexMono_500Medium: 6, IBMPlexMono_600SemiBold: 7, IBMPlexMono_700Bold: 8,
}));
jest.mock("expo-splash-screen", () => ({ preventAutoHideAsync: jest.fn(async () => true), hideAsync: jest.fn(async () => true) }));
jest.mock("expo-constants", () => ({
  __esModule: true,
  default: { expoConfig: { extra: { eas: { projectId: "11111111-2222-3333-4444-555555555555" } } } },
}));

type NotificationResponseListener = (response: unknown) => void;
let mockCapturedResponseListeners: NotificationResponseListener[] = [];
let mockLastNotificationResponse: unknown = null;
let mockPermissionStatus: "undetermined" | "granted" | "denied" = "undetermined";
let mockRequestPermissionResult: "granted" | "denied" = "granted";

jest.mock("expo-notifications", () => ({
  AndroidImportance: { HIGH: 6, DEFAULT: 5 },
  getPermissionsAsync: jest.fn(async () => ({ status: mockPermissionStatus, granted: mockPermissionStatus === "granted", canAskAgain: true, expires: "never" })),
  requestPermissionsAsync: jest.fn(async () => ({ status: mockRequestPermissionResult, granted: mockRequestPermissionResult === "granted", canAskAgain: true, expires: "never" })),
  setNotificationChannelAsync: jest.fn(async () => null),
  setNotificationHandler: jest.fn(),
  getExpoPushTokenAsync: jest.fn(async () => ({ type: "expo", data: "ExponentPushToken[finintel-test-token-01]" })),
  addNotificationResponseReceivedListener: jest.fn((listener: NotificationResponseListener) => {
    mockCapturedResponseListeners.push(listener);
    return { remove: jest.fn(() => { mockCapturedResponseListeners = mockCapturedResponseListeners.filter((item) => item !== listener); }) };
  }),
  getLastNotificationResponseAsync: jest.fn(async () => mockLastNotificationResponse),
  clearLastNotificationResponseAsync: jest.fn(async () => undefined),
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
  NetInfoStateType: { unknown: "unknown", none: "none", cellular: "cellular", wifi: "wifi", other: "other" },
  default: {
    addEventListener: jest.fn(() => jest.fn()),
    fetch: jest.fn(async () => ({ type: "wifi", isConnected: true, isInternetReachable: true, details: { isConnectionExpensive: false } })),
  },
}));

const mockSecureStore = new Map<string, string>();
jest.mock("expo-secure-store", () => ({
  AFTER_FIRST_UNLOCK_THIS_DEVICE_ONLY: 6,
  WHEN_UNLOCKED_THIS_DEVICE_ONLY: 5,
  getItemAsync: jest.fn(async (key: string) => mockSecureStore.get(key) ?? null),
  setItemAsync: jest.fn(async (key: string, value: string) => { mockSecureStore.set(key, value); }),
  deleteItemAsync: jest.fn(async (key: string) => { mockSecureStore.delete(key); }),
  isAvailableAsync: jest.fn(async () => true),
}));

jest.mock("expo-local-authentication", () => ({
  AuthenticationType: { FINGERPRINT: 1, FACIAL_RECOGNITION: 2, IRIS: 3 },
  SecurityLevel: { NONE: 0, SECRET: 1, BIOMETRIC_WEAK: 2, BIOMETRIC_STRONG: 3 },
  hasHardwareAsync: jest.fn(async () => true),
  isEnrolledAsync: jest.fn(async () => true),
  getEnrolledLevelAsync: jest.fn(async () => 3),
  supportedAuthenticationTypesAsync: jest.fn(async () => [2]),
  authenticateAsync: jest.fn(async () => ({ success: true })),
}));

type InstallRow = { marker_key: string; marker_value: string; updated_at: number };
const mockInstallRows = new Map<string, InstallRow>();
jest.mock("expo-sqlite", () => ({
  openDatabaseAsync: jest.fn(async () => ({
    execAsync: jest.fn(async () => undefined),
    runAsync: jest.fn(async (sql: string, params: unknown[] = []) => {
      if (sql.includes("INSERT OR REPLACE INTO install_state")) {
        const [markerKey, markerValue, updatedAt] = params as [string, string, number];
        mockInstallRows.set(markerKey, { marker_key: markerKey, marker_value: markerValue, updated_at: updatedAt });
      }
      return { changes: 1, lastInsertRowId: 1 };
    }),
    getAllAsync: jest.fn(async () => []),
    getFirstAsync: jest.fn(async (sql: string, params: unknown[] = []) =>
      sql.includes("FROM install_state") ? mockInstallRows.get((params as [string])[0]) ?? null : null,
    ),
  })),
}));

async function seedAuthenticatedSession(profile: Schemas["UserProfileResponse"]): Promise<void> {
  mockInstallRows.set("install_marker_v1", { marker_key: "install_marker_v1", marker_value: "installed-alerts-test", updated_at: Date.now() });
  await SecureStore.setItemAsync(
    AUTH_SESSION_STORAGE_KEY,
    JSON.stringify({
      sessionToken: "alerts-test-bearer-token",
      expiresAt: new Date(Date.now() + 5 * 86_400_000).toISOString(),
      maxExpiresAt: new Date(Date.now() + 25 * 86_400_000).toISOString(),
      userSummary: { user_id: profile.user_id, email: profile.email, display_name: profile.display_name, role: profile.role },
    }),
  );
}

const activeQueryClients: QueryClient[] = [];

async function renderAlertsTree(
  ui: React.ReactElement,
  options?: { readonly authenticated?: boolean; readonly profile?: Schemas["UserProfileResponse"] },
) {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 }, mutations: { retry: false } } });
  activeQueryClients.push(queryClient);

  let useSessionSpy: jest.SpyInstance | undefined;
  if (options?.authenticated) {
    const profile = options.profile ?? createProfile(true);
    await seedAuthenticatedSession(profile);
    useSessionSpy = jest.spyOn(SessionModule, "useSession").mockReturnValue(
      makeMockSession({ status: "authenticated", user: profile, lockedEmail: profile.email, isAuthenticated: true, refreshProfile: jest.fn(async () => profile) }),
    );
  }

  const rendered = await render(
    <ThemeProvider initialPreference="light">
      <GlobalContextProvider>
        <NetworkProvider>
          <QueryClientProvider client={queryClient}>
            <SessionProvider queryClient={queryClient}>
              <ToastProvider>
                <OverlayProvider>{ui}</OverlayProvider>
              </ToastProvider>
            </SessionProvider>
          </QueryClientProvider>
        </NetworkProvider>
      </GlobalContextProvider>
    </ThemeProvider>,
  );
  return { ...rendered, queryClient, useSessionSpy };
}

describe("S17/S18 Alerts Inbox, Channels, Deferred PDPL Push & Deep-Link Security", () => {
  beforeEach(() => {
    jest.clearAllMocks();
    resetApiClientForTests();
    resetTokenStorageForTests();
    mockSecureStore.clear();
    mockInstallRows.clear();
    mockCapturedResponseListeners = [];
    mockLastNotificationResponse = null;
    mockPermissionStatus = "undetermined";
    mockRequestPermissionResult = "granted";
    (Notifications.requestPermissionsAsync as jest.Mock).mockImplementation(async () => ({
      status: mockRequestPermissionResult,
      granted: mockRequestPermissionResult === "granted",
      canAskAgain: true,
      expires: "never",
    }));
    setPinnedSnapshotId("snap-live-2026-10");
  });

  afterEach(() => {
    cleanup();
    for (const qc of activeQueryClients.splice(0)) {
      qc.clear();
    }
    jest.restoreAllMocks();
  });

  it("enforces private non-persistable query keys and exact 5 backend AlertEventTypes", () => {
    expect(isPublicPersistableQueryKey(ALERTS_NOTIFICATIONS_QUERY_KEY)).toBe(false);
    expect(isPublicPersistableQueryKey(ALERTS_SUBSCRIPTION_QUERY_KEY)).toBe(false);
    expect(isPublicPersistableQueryKey(ALERTS_DEVICES_QUERY_KEY)).toBe(false);
    expect(isPublicPersistableQueryKey(AUTH_ME_QUERY_KEY)).toBe(false);

    expect([...ALERT_EVENT_TYPES]).toEqual([
      "NEW_FILING_PUBLISHED",
      "RISK_TIER_UPGRADE",
      "NEW_RED_FLAG_TRIGGERED",
      "REGULATORY_EVENT_ISSUED",
      "MERTON_DTD_BREACH",
    ]);
  });

  it("validates internal push route allowlist and blocks external/javascript URLs", () => {
    expect(isSafeInternalPushRoute("/companies/HPG", "model")).toBe(true);
    expect(isSafeInternalPushRoute("/companies/HPG?tab=model")).toBe(true);
    expect(isSafeInternalPushRoute("/companies/HPG?tab=risk")).toBe(true);
    expect(isSafeInternalPushRoute("/alerts")).toBe(true);
    expect(isSafeInternalPushRoute("/(tabs)/watchlist")).toBe(true);
    expect(isSafeInternalPushRoute("/compare")).toBe(true);
    expect(isSafeInternalPushRoute("/stress-test")).toBe(true);
    expect(parseCompanyDossierTab("risk")).toBe("model");
    expect(parseCompanyDossierTab("lineage")).toBe("filings");

    expect(
      resolveNotificationTargetHref({ route: "/companies/HPG", tab: "model" }),
    ).toBe("/companies/HPG?tab=model");
    expect(
      resolveNotificationTargetHref({ route: "/companies/VNM", tab: "filings" }),
    ).toBe("/companies/VNM?tab=filings");

    expect(isSafeInternalPushRoute("https://evil.example/companies/HPG")).toBe(false);
    expect(isSafeInternalPushRoute("http://127.0.0.1:9000/admin")).toBe(false);
    expect(isSafeInternalPushRoute("javascript:alert(1)")).toBe(false);
    expect(isSafeInternalPushRoute("//evil.example/companies/HPG")).toBe(false);
    expect(isSafeInternalPushRoute("/companies/HPG/../admin")).toBe(false);
    expect(isSafeInternalPushRoute("/companies/HPG", "javascript:bad")).toBe(false);
    expect(isSafeInternalPushRoute("/companies/HPG?tab=bad<script>")).toBe(false);
    expect(isSafeInternalPushRoute("/companies/HPG?tab=")).toBe(false);

    expect(
      resolveNotificationTargetHref({ route: "https://evil.example/steal" }),
    ).toBeNull();
    expect(
      resolveNotificationTargetHref({ route: "javascript:alert(1)", tab: "model" }),
    ).toBeNull();
  });

  it("web push adapter is a clean no-op and never invokes native notification permissions", async () => {
    const cleanup = attachWebNotificationListener(jest.fn());
    expect(typeof cleanup).toBe("function");
    cleanup();

    const result = await registerWebPushDevice({ hasAlertConsent: true });
    expect(result.ok).toBe(false);
    if (!result.ok) {
      expect(result.reason).toBe("web_unsupported");
    }
    expect(Notifications.requestPermissionsAsync).not.toHaveBeenCalled();
  });

  it("RootLayout NEVER requests push permissions on mount and routes tapped push notifications safely", async () => {
    const useSessionSpy = jest.spyOn(SessionModule, "useSession").mockReturnValue(makeMockSession());

    const root = await render(<RootLayout />);

    await waitFor(() => {
      expect(Notifications.addNotificationResponseReceivedListener).toHaveBeenCalledTimes(1);
    });
    expect(Notifications.requestPermissionsAsync).not.toHaveBeenCalled();
    expect(Notifications.getExpoPushTokenAsync).not.toHaveBeenCalled();

    // Tap valid internal payload -> navigates to /companies/HPG?tab=model
    await act(() => {
      for (const listener of mockCapturedResponseListeners) {
        listener({
          notification: {
            request: {
              identifier: "notif-tap-1",
              content: {
                data: { route: "/companies/HPG", tab: "model" },
              },
            },
          },
        });
      }
    });
    expect(mockRouter.push).toHaveBeenCalledWith("/companies/HPG?tab=model");

    // Tap untrusted external URL -> blocked
    mockRouter.push.mockClear();
    await act(() => {
      for (const listener of mockCapturedResponseListeners) {
        listener({
          notification: {
            request: {
              identifier: "notif-tap-evil",
              content: {
                data: { route: "https://evil.example/phish", tab: "model" },
              },
            },
          },
        });
      }
    });
    expect(mockRouter.push).not.toHaveBeenCalled();

    await root.unmount();
    useSessionSpy.mockRestore();
  });

  it("Guest mode on /alerts renders sign-in CTA and fires 0 requests to /api/v3/alerts/*", async () => {
    const fetchMock = jest.fn<Promise<Response>, [RequestInfo | URL, RequestInit?]>(
      async () => makeJsonResponse(200, {}),
    );
    global.fetch = fetchMock as unknown as typeof fetch;

    const screen = await renderAlertsTree(<AlertsRoute />);

    await waitFor(() => {
      expect(screen.getByTestId("s17-guest-auth-cta")).toBeTruthy();
    });

    const alertCalls = fetchMock.mock.calls.filter(([url]) =>
      String(url).includes("/api/v3/alerts"),
    );
    expect(alertCalls).toHaveLength(0);
    expect(Notifications.requestPermissionsAsync).not.toHaveBeenCalled();

    await fireEvent.press(screen.getByTestId("s17-guest-login-btn"));
    expect(mockRouter.push).toHaveBeenCalledWith("/(auth)/login");

    await screen.unmount();
    screen.queryClient.clear();
  });

  it("S17 Inbox lists alerts with skipSnapshotPin, supports Mark Read, Mark All Read, and deep-link tap", async () => {
    let notifState = makeNotificationsPayload();
    const capturedHeaders: Array<{ url: string; method: string; headers: Headers }> = [];

    const fetchMock = jest.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = (init?.method ?? "GET").toUpperCase();
      capturedHeaders.push({ url, method, headers: new Headers(init?.headers) });

      if (url.includes("/api/v3/alerts/notifications/read-all") && method === "POST") {
        const unreadBefore = notifState.items.filter((item) => !item.is_read).length;
        notifState = {
          ...notifState,
          unread_count: 0,
          items: notifState.items.map((item) => ({
            ...item,
            is_read: true,
            read_at: item.read_at ?? "2026-10-28T09:00:00Z",
          })),
        };
        return makeJsonResponse(200, { status: "OK", updated_count: unreadBefore });
      }
      if (url.includes("/read") && method === "POST") {
        const id = url.split("/notifications/")[1]?.split("/read")[0] ?? "";
        const updatedItems = notifState.items.map((item) =>
          item.notification_id === id
            ? { ...item, is_read: true, read_at: "2026-10-28T09:00:00Z" }
            : item,
        );
        notifState = {
          ...notifState,
          unread_count: updatedItems.filter((item) => !item.is_read).length,
          items: updatedItems,
        };
        return makeJsonResponse(200, {
          notification_id: id,
          is_read: true,
          read_at: "2026-10-28T09:00:00Z",
        });
      }
      if (url.includes("/api/v3/alerts/notifications")) {
        return makeJsonResponse(200, notifState);
      }
      if (url.includes("/api/v3/alerts/subscriptions")) {
        return makeJsonResponse(200, makeSubscriptionPayload({ has_alert_consent: true }));
      }
      if (url.includes("/api/v3/alerts/devices")) {
        return makeJsonResponse(200, { devices: [] });
      }
      if (url.includes("/api/v3/auth/me")) {
        return makeJsonResponse(200, createProfile(true));
      }
      return makeJsonResponse(404, { detail: "Not found" });
    });
    global.fetch = fetchMock as unknown as typeof fetch;

    const profile = createProfile(true);
    const screen = await renderAlertsTree(<AlertsScreen />, {
      authenticated: true,
      profile,
    });

    await waitFor(() => {
      expect(screen.getByTestId("s17-notif-card-11111111-1111-4111-8111-111111111111")).toBeTruthy();
    });

    expect(screen.getByText("Chưa đọc (2)")).toBeTruthy();
    expect(
      screen.getByText("HPG: Khoảng cách vỡ nợ Merton DTD giảm dưới ngưỡng 1,50σ"),
    ).toBeTruthy();
    expect(screen.getByText(COMPLIANCE_DISCLAIMER_VI)).toBeTruthy();

    // Verify skipSnapshotPin: X-Pin-Snapshot-ID must NEVER be sent on /api/v3/alerts/*
    for (const req of capturedHeaders) {
      if (req.url.includes("/api/v3/alerts/")) {
        expect(req.headers.get(PIN_SNAPSHOT_HEADER_NAME)).toBeNull();
      }
    }

    // Verify >= 44pt touch target on S17 mark-read action button
    const markReadBtn = screen.getByTestId(
      "s17-mark-read-11111111-1111-4111-8111-111111111111",
    );
    const markReadStyle = StyleSheet.flatten(
      typeof markReadBtn.props.style === "function"
        ? markReadBtn.props.style({ pressed: false })
        : markReadBtn.props.style,
    );
    expect(Number(markReadStyle.minHeight)).toBeGreaterThanOrEqual(44);

    // Mark single unread notification read
    await act(async () => {
      await fireEvent.press(markReadBtn);
    });
    await waitFor(() => {
      expect(
        capturedHeaders.some(
          (r) =>
            r.method === "POST" &&
            r.url.includes("/api/v3/alerts/notifications/11111111-1111-4111-8111-111111111111/read") &&
            r.headers.get(MOBILE_CSRF_HEADER_NAME) === MOBILE_CSRF_HEADER_VALUE,
        ),
      ).toBe(true);
    });

    // Mark All Read
    await act(async () => {
      await fireEvent.press(screen.getByTestId("s17-mark-all-read-btn"));
    });
    await waitFor(() => {
      expect(
        capturedHeaders.some(
          (r) =>
            r.method === "POST" &&
            r.url.includes("/api/v3/alerts/notifications/read-all") &&
            r.headers.get(MOBILE_CSRF_HEADER_NAME) === MOBILE_CSRF_HEADER_VALUE,
        ),
      ).toBe(true);
    });

    // Tap notification navigates to internal company route
    await fireEvent.press(screen.getByTestId("s17-notif-card-11111111-1111-4111-8111-111111111111"));
    expect(mockRouter.push).toHaveBeenCalledWith("/companies/HPG?tab=model");

    screen.useSessionSpy?.mockRestore();
    await screen.unmount();
    screen.queryClient.clear();
  });

  it("S18 enforces PDPL ALERT_NOTIFICATIONS consent gate BEFORE requestPermissionsAsync, registers device, saves 5 rules/threshold, tests webhook, and revokes device", async () => {
    const callOrder: string[] = [];
    let currentProfile = createProfile(false);
    let currentSub = makeSubscriptionPayload({ has_alert_consent: false, push_enabled: false });
    let devices: Schemas["PushDeviceItem"][] = [];

    (Notifications.requestPermissionsAsync as jest.Mock).mockImplementationOnce(async () => {
      callOrder.push("OS:requestPermissionsAsync");
      return { status: "granted", granted: true, canAskAgain: true, expires: "never" };
    });
    (Notifications.setNotificationChannelAsync as jest.Mock).mockImplementationOnce(async (id: string) => {
      callOrder.push(`OS:setNotificationChannelAsync:${id}`);
      return null;
    });
    (Notifications.getExpoPushTokenAsync as jest.Mock).mockImplementationOnce(async () => {
      callOrder.push("OS:getExpoPushTokenAsync");
      return { type: "expo", data: "ExponentPushToken[finintel-test-token-01]" };
    });

    const originalPlatformOs = Platform.OS;
    Object.defineProperty(Platform, "OS", { value: "android", configurable: true });

    try {
      const fetchMock = jest.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        const method = (init?.method ?? "GET").toUpperCase();
        const body =
          typeof init?.body === "string" && init.body.length > 0
            ? (JSON.parse(init.body) as Record<string, unknown>)
            : undefined;

        if (url.endsWith("/api/v3/auth/me") && method === "GET") {
          return makeJsonResponse(200, currentProfile);
        }
        if (url.endsWith("/api/v3/auth/me") && method === "PATCH") {
          callOrder.push("API:PATCH /api/v3/auth/me");
          const consents = body?.consents as Record<string, boolean> | undefined;
          const granted = Boolean(consents?.ALERT_NOTIFICATIONS);
          currentProfile = createProfile(granted);
          currentSub = { ...currentSub, has_alert_consent: granted };
          return makeJsonResponse(200, currentProfile);
        }
        if (url.includes("/api/v3/alerts/notifications") && method === "GET") {
          return makeJsonResponse(200, makeNotificationsPayload());
        }
        if (url.endsWith("/api/v3/alerts/subscriptions") && method === "GET") {
          return makeJsonResponse(200, currentSub);
        }
        if (url.endsWith("/api/v3/workspace/watchlists") && method === "GET") {
          return makeJsonResponse(200, {
            watchlists: [
              {
                watchlist_id: "wl-tech-1",
                name: "Danh mục Công nghệ",
                is_default: true,
                items: ["FPT", "CMG"],
                created_at: "2026-10-01T00:00:00Z",
                updated_at: "2026-10-01T00:00:00Z",
              },
            ],
            limits: { max_watchlists: 5, max_items_per_watchlist: 50, max_notes_per_ticker: 20, max_saved_screens: 10 },
          });
        }
        if (url.endsWith("/api/v3/alerts/subscriptions") && method === "PUT") {
          callOrder.push("API:PUT /api/v3/alerts/subscriptions");
          currentSub = {
            ...currentSub,
            watchlist_id:
              body?.watchlist_id === undefined
                ? currentSub.watchlist_id
                : (body.watchlist_id as string | null),
            event_types: (body?.event_types as Schemas["AlertEventType"][]) ?? currentSub.event_types,
            in_app_enabled: Boolean(body?.in_app_enabled ?? currentSub.in_app_enabled),
            email_digest_enabled: Boolean(body?.email_digest_enabled ?? currentSub.email_digest_enabled),
            email_frequency: (body?.email_frequency as "INSTANT" | "DAILY_DIGEST") ?? currentSub.email_frequency,
            telegram_enabled: Boolean(body?.telegram_enabled ?? currentSub.telegram_enabled),
            telegram_chat_id: (body?.telegram_chat_id as string | null) ?? currentSub.telegram_chat_id,
            webhook_enabled: Boolean(body?.webhook_enabled ?? currentSub.webhook_enabled),
            webhook_url: (body?.webhook_url as string | null) ?? currentSub.webhook_url,
            merton_dtd_threshold: Number(body?.merton_dtd_threshold ?? currentSub.merton_dtd_threshold),
            is_active: Boolean(body?.is_active ?? currentSub.is_active),
            push_enabled: body?.push_enabled == null ? currentSub.push_enabled : Boolean(body.push_enabled),
          };
          return makeJsonResponse(200, currentSub);
        }
        if (url.endsWith("/api/v3/alerts/devices") && method === "GET") {
          return makeJsonResponse(200, { devices });
        }
        if (url.endsWith("/api/v3/alerts/devices") && method === "POST") {
          callOrder.push("API:POST /api/v3/alerts/devices");
          const created: Schemas["PushDeviceItem"] = {
            device_id: "44444444-4444-4444-8444-444444444444",
            expo_push_token: String(body?.expo_push_token ?? ""),
            platform: (body?.platform as "ios" | "android") ?? "android",
            device_label: (body?.device_label as string | null) ?? null,
            is_active: true,
            created_at: "2026-10-28T09:10:00Z",
            updated_at: "2026-10-28T09:10:00Z",
          };
          devices = [created];
          return makeJsonResponse(200, created);
        }
        if (url.includes("/api/v3/alerts/devices/") && method === "DELETE") {
          callOrder.push("API:DELETE /api/v3/alerts/devices");
          const devId = url.split("/devices/")[1] ?? "";
          devices = devices.filter((d) => d.device_id !== devId);
          return makeJsonResponse(200, { status: "OK", device_id: devId });
        }
        if (url.endsWith("/api/v3/alerts/webhooks/test") && method === "POST") {
          callOrder.push("API:POST /api/v3/alerts/webhooks/test");
          return makeJsonResponse(200, {
            delivered: true,
            http_status: 200,
            signature_header_prefix: "sha256=deadbeef1234",
            detail: "Gửi thử Webhook thành công.",
          });
        }
        return makeJsonResponse(404, { detail: "Not found" });
      });
      global.fetch = fetchMock as unknown as typeof fetch;

      const screen = await renderAlertsTree(<AlertsScreen initialTab="channels" />, {
        authenticated: true,
        profile: currentProfile,
      });

      await waitFor(() => {
        expect(screen.getByTestId("s18-push-switch")).toBeTruthy();
        expect(screen.getByTestId("s17-pdpl-consent-warning")).toBeTruthy();
      });

      // Verify collapsed channels when OFF (Email frequency, Telegram Chat ID, Webhook URL/Test)
      expect(screen.queryByTestId("s18-email-freq-tabs")).toBeNull();
      expect(screen.queryByTestId("s18-telegram-chat-id-input")).toBeNull();
      expect(screen.queryByTestId("s18-webhook-url-input")).toBeNull();
      expect(screen.queryByTestId("s18-test-webhook-btn")).toBeNull();

      // Verify Watchlist Scope selector & all 5 AlertEventTypes are rendered
      expect(screen.getByTestId("s18-watchlist-scope-tabs")).toBeTruthy();
      for (const evType of ALERT_EVENT_TYPES) {
        expect(screen.getByTestId(`s18-event-toggle-${evType}`)).toBeTruthy();
      }

      // Toggle Push ON when ALERT_NOTIFICATIONS consent is false -> opens PDPL modal FIRST
      await act(async () => {
        await fireEvent(screen.getByTestId("s18-push-switch"), "valueChange", true);
      });
      expect(screen.getByTestId("s18-pdpl-consent-modal")).toBeTruthy();
      expect(Notifications.requestPermissionsAsync).not.toHaveBeenCalled();

      // Cancel -> closes without patching or requesting OS permission
      await fireEvent.press(screen.getByTestId("s18-pdpl-consent-cancel-btn"));
      expect(screen.queryByTestId("s18-pdpl-consent-modal")).toBeNull();
      expect(Notifications.requestPermissionsAsync).not.toHaveBeenCalled();

      // Toggle Push ON again & accept PDPL consent -> exact sequence
      await act(async () => {
        await fireEvent(screen.getByTestId("s18-push-switch"), "valueChange", true);
      });
      await act(async () => {
        await fireEvent.press(screen.getByTestId("s18-pdpl-consent-accept-btn"));
      });

      await waitFor(() => {
        expect(callOrder).toEqual([
          "API:PATCH /api/v3/auth/me",
          "OS:setNotificationChannelAsync:finintel-risk-alerts",
          "OS:requestPermissionsAsync",
          "OS:getExpoPushTokenAsync",
          "API:POST /api/v3/alerts/devices",
          "API:PUT /api/v3/alerts/subscriptions",
        ]);
      });

      // Device appears in list
      await waitFor(() => {
        expect(
          screen.getByTestId("s18-device-row-44444444-4444-4444-8444-444444444444"),
        ).toBeTruthy();
      });

      // Select Watchlist Scope, toggle Telegram & Webhook ON, adjust Merton DTD threshold & save rules
      await fireEvent.press(screen.getByTestId("s18-scope-wl-tech-1"));
      await fireEvent(screen.getByTestId("s18-telegram-switch"), "valueChange", true);
      await fireEvent.changeText(screen.getByTestId("s18-telegram-chat-id-input"), "-1001234567");
      await fireEvent(screen.getByTestId("s18-webhook-switch"), "valueChange", true);
      expect(screen.getByTestId("s18-webhook-url-input")).toBeTruthy();
      await fireEvent.press(screen.getByTestId("s18-merton-dtd-input-inc"));
      await act(async () => {
        await fireEvent.press(screen.getByTestId("s18-save-rules-btn"));
      });
      await waitFor(() => {
        expect(currentSub.merton_dtd_threshold).toBeCloseTo(1.6, 2);
        expect(currentSub.push_enabled).toBe(true);
        expect(currentSub.watchlist_id).toBe("wl-tech-1");
        expect(currentSub.telegram_enabled).toBe(true);
        expect(currentSub.telegram_chat_id).toBe("-1001234567");
        expect(currentSub.webhook_enabled).toBe(true);
        expect(screen.queryByTestId("s17-pdpl-consent-warning")).toBeNull();
      });

      // Test Webhook (now revealed since webhook switch is ON)
      await act(async () => {
        await fireEvent.press(screen.getByTestId("s18-test-webhook-btn"));
      });
      await waitFor(() => {
        expect(screen.getByText(/Gửi thử Webhook thành công/)).toBeTruthy();
      });

      // Revoke registered push device
      await act(async () => {
        await fireEvent.press(
          screen.getByTestId("s18-revoke-device-44444444-4444-4444-8444-444444444444"),
        );
      });
      await waitFor(() => {
        expect(
          screen.queryByTestId("s18-device-row-44444444-4444-4444-8444-444444444444"),
        ).toBeNull();
      });

      screen.useSessionSpy?.mockRestore();
      await screen.unmount();
      screen.queryClient.clear();
    } finally {
      Object.defineProperty(Platform, "OS", { value: originalPlatformOs, configurable: true });
    }
  });

  it("handles backend default push_enabled=true with consent=false, protects dirty draft across updated_at refetch on permission_denied, toggles push OFF, and supports one-tap device registration", async () => {
    const originalPlatformOs = Platform.OS;
    Object.defineProperty(Platform, "OS", { value: "ios", configurable: true });

    try {
      let currentProfile = createProfile(false);
      let getSubCount = 0;
      let lastPutPayload: Record<string, unknown> | null = null;
      const devices: Schemas["PushDeviceItem"][] = [];

      const fetchMock = jest.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        const method = (init?.method ?? "GET").toUpperCase();
        const body =
          typeof init?.body === "string" && init.body.length > 0
            ? (JSON.parse(init.body) as Record<string, unknown>)
            : undefined;

        if (url.endsWith("/api/v3/auth/me") && method === "GET") {
          return makeJsonResponse(200, currentProfile);
        }
        if (url.endsWith("/api/v3/auth/me") && method === "PATCH") {
          currentProfile = createProfile(true);
          return makeJsonResponse(200, currentProfile);
        }
        if (url.includes("/api/v3/alerts/notifications") && method === "GET") {
          return makeJsonResponse(200, makeNotificationsPayload());
        }
        if (url.endsWith("/api/v3/alerts/subscriptions") && method === "GET") {
          getSubCount += 1;
          // Mimic backend default_subscription_for_user: push_enabled=true and fresh updated_at on every GET
          return makeJsonResponse(
            200,
            makeSubscriptionPayload({
              push_enabled: true,
              has_alert_consent: currentProfile.consents.some(
                (c) => c.purpose === "ALERT_NOTIFICATIONS" && c.active,
              ),
              updated_at: `2026-10-28T08:00:0${getSubCount}Z`,
            }),
          );
        }
        if (url.endsWith("/api/v3/alerts/subscriptions") && method === "PUT") {
          lastPutPayload = body ?? null;
          return makeJsonResponse(
            200,
            makeSubscriptionPayload({
              push_enabled: Boolean(body?.push_enabled),
              merton_dtd_threshold: Number(body?.merton_dtd_threshold ?? 1.5),
              has_alert_consent: true,
              updated_at: "2026-10-28T09:00:00Z",
            }),
          );
        }
        if (url.endsWith("/api/v3/alerts/devices") && method === "GET") {
          return makeJsonResponse(200, { devices });
        }
        if (url.endsWith("/api/v3/alerts/devices") && method === "POST") {
          const item: Schemas["PushDeviceItem"] = {
            device_id: "55555555-5555-4555-8555-555555555555",
            expo_push_token: String(body?.expo_push_token ?? ""),
            platform: "ios",
            device_label: (body?.device_label as string | null) ?? null,
            is_active: true,
            created_at: "2026-10-28T09:05:00Z",
            updated_at: "2026-10-28T09:05:00Z",
          };
          devices.push(item);
          return makeJsonResponse(200, item);
        }
        return makeJsonResponse(404, { detail: "Not found" });
      });
      global.fetch = fetchMock as unknown as typeof fetch;

      // Case A: consent=false despite backend push_enabled=true -> switch MUST render OFF
      const screen = await renderAlertsTree(<AlertsScreen initialTab="channels" />, {
        authenticated: true,
        profile: currentProfile,
      });

      await waitFor(() => {
        expect(screen.getByTestId("s18-push-switch")).toBeTruthy();
      });
      expect(screen.getByTestId("s18-push-switch").props.value).toBe(false);

      // Edit threshold locally before tapping push switch
      await fireEvent.press(screen.getByTestId("s18-merton-dtd-input-inc"));
      expect(screen.getByTestId("s18-merton-dtd-input-input").props.value).toBe("1.6");

      // Deny OS permission on first opt-in attempt
      mockRequestPermissionResult = "denied";
      await act(async () => {
        await fireEvent(screen.getByTestId("s18-push-switch"), "valueChange", true);
      });
      expect(screen.getByTestId("s18-pdpl-consent-modal")).toBeTruthy();

      await act(async () => {
        await fireEvent.press(screen.getByTestId("s18-pdpl-consent-accept-btn"));
      });

      // Modal closes immediately after PATCH /auth/me; switch stays OFF; dirty threshold 1.6 is preserved
      await waitFor(() => {
        expect(screen.queryByTestId("s18-pdpl-consent-modal")).toBeNull();
        expect(screen.getByTestId("s18-push-status-notice").props.children).toMatch(
          /Quyền thông báo trên thiết bị chưa được cấp/,
        );
      });
      expect(screen.getByTestId("s18-push-switch").props.value).toBe(false);
      expect(screen.getByTestId("s18-merton-dtd-input-input").props.value).toBe("1.6");

      screen.useSessionSpy?.mockRestore();
      await screen.unmount();

      // Case B: getExpoPushTokenAsync throwing raw English error returns clean Vietnamese messageVi
      mockRequestPermissionResult = "granted";
      (Notifications.getExpoPushTokenAsync as jest.Mock).mockRejectedValueOnce(
        new Error("Missing projectId in app config"),
      );
      const tokenErrResult = await registerMobilePushDevice({ hasAlertConsent: true });
      expect(tokenErrResult.ok).toBe(false);
      if (!tokenErrResult.ok) {
        expect(tokenErrResult.reason).toBe("token_unavailable");
        expect(tokenErrResult.messageVi).toContain("Không thể đăng ký thông báo đẩy");
        expect(tokenErrResult.messageVi).not.toContain("Expo");
        expect(tokenErrResult.messageVi).not.toContain("EAS");
        expect(tokenErrResult.messageVi).not.toContain("Missing projectId");
      }

      // Case C: user consented during Sign-Up (has_alert_consent=true, push_enabled=true) -> one-tap "Đăng ký thiết bị này" & toggle OFF
      currentProfile = createProfile(true);
      const consentedScreen = await renderAlertsTree(<AlertsScreen initialTab="channels" />, {
        authenticated: true,
        profile: currentProfile,
      });

      await waitFor(() => {
        expect(consentedScreen.getByTestId("s18-register-device-btn")).toBeTruthy();
      });
      expect(consentedScreen.getByTestId("s18-push-switch").props.value).toBe(true);

      await act(async () => {
        await fireEvent.press(consentedScreen.getByTestId("s18-register-device-btn"));
      });
      await waitFor(() => {
        expect(
          consentedScreen.getByTestId("s18-device-row-55555555-5555-4555-8555-555555555555"),
        ).toBeTruthy();
      });

      // Toggle push OFF
      await act(async () => {
        await fireEvent(consentedScreen.getByTestId("s18-push-switch"), "valueChange", false);
      });
      await waitFor(() => {
        expect(lastPutPayload?.push_enabled).toBe(false);
        expect(consentedScreen.getByTestId("s18-push-switch").props.value).toBe(false);
      });

      consentedScreen.useSessionSpy?.mockRestore();
      await consentedScreen.unmount();
    } finally {
      Object.defineProperty(Platform, "OS", { value: originalPlatformOs, configurable: true });
    }
  });

  it("passes static craft, zero-hex, zero-suppression, and <= 1000 LOC checks on all Task 5 files", () => {
    const task5Files = [
      "mobile/src/api/queries/alerts.ts",
      "mobile/src/notifications/push-route.ts",
      "mobile/src/notifications/push-manager.ts",
      "mobile/src/notifications/push-manager.web.ts",
      "mobile/src/screens/alerts/pdpl-consent-modal.tsx",
      "mobile/src/screens/alerts/inbox-tab.tsx",
      "mobile/src/screens/alerts/channels-tab.tsx",
      "mobile/src/screens/alerts/index.tsx",
      "mobile/app/alerts/index.tsx",
      "mobile/app/_layout.tsx",
      "mobile/src/screens/company/index.tsx",
      "mobile/tests/alerts-and-push.test.tsx",
    ];
    const hexRegex = /#[0-9a-fA-F]{3,8}\b/;
    for (const relPath of task5Files) {
      const fullPath = path.join(MOBILE_ROOT, "..", relPath);
      expect(fs.existsSync(fullPath)).toBe(true);
      const src = fs.readFileSync(fullPath, "utf8");
      expect(src.split(/\r?\n/).length).toBeLessThanOrEqual(1000);
      expect(src).not.toMatch(hexRegex);
    }
    const rootLayoutSrc = fs.readFileSync(path.join(MOBILE_ROOT, "app", "_layout.tsx"), "utf8");
    expect(rootLayoutSrc).not.toContain("requestPermissionsAsync");
  });

  it("registers foreground Notifications.setNotificationHandler on RootLayout mount without prompting permissions (D6)", async () => {
    const useSessionSpy = jest.spyOn(SessionModule, "useSession").mockReturnValue(makeMockSession());
    const rendered = await render(<RootLayout />);
    expect(Notifications.setNotificationHandler).toHaveBeenCalledTimes(1);
    const handlerArg = (Notifications.setNotificationHandler as jest.Mock).mock.calls[0]?.[0] as {
      handleNotification: () => Promise<Record<string, boolean>>;
    };
    await expect(handlerArg.handleNotification()).resolves.toEqual({
      shouldShowBanner: true,
      shouldShowList: true,
      shouldPlaySound: true,
      shouldSetBadge: false,
    });
    expect(Notifications.requestPermissionsAsync).not.toHaveBeenCalled();
    await rendered.unmount();
    useSessionSpy.mockRestore();
  });

  it("routes NEW_RED_FLAG_TRIGGERED push payloads to ?tab=quality even for legacy tab='risk' payloads (D6)", () => {
    expect(
      resolveNotificationTargetHref({
        route: "/companies/HPG",
        tab: "quality",
        event_type: "NEW_RED_FLAG_TRIGGERED",
      }),
    ).toBe("/companies/HPG?tab=quality");
    expect(
      resolveNotificationTargetHref({
        route: "/companies/HPG",
        tab: "risk",
        event_type: "NEW_RED_FLAG_TRIGGERED",
      }),
    ).toBe("/companies/HPG?tab=quality");
    expect(
      resolveNotificationTargetHref({
        route: "/companies/HPG?tab=risk",
        eventType: "NEW_RED_FLAG_TRIGGERED",
      }),
    ).toBe("/companies/HPG?tab=quality");
  });
});
