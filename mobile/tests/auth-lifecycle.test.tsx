import fs from "node:fs";
import path from "node:path";
import React from "react";
import { AppState, type AppStateStatus, Text, View } from "react-native";
import { act, fireEvent, render, waitFor } from "@testing-library/react-native";
import { QueryClient } from "@tanstack/react-query";
import * as LocalAuthentication from "expo-local-authentication";
import * as SecureStore from "expo-secure-store";
import { openDatabaseAsync } from "expo-sqlite";

import * as apiClientModule from "@/api/client";
import { apiRequest, resetApiClientForTests } from "@/api/client";
import { resetSqlitePersisterForTests } from "@/cache/sqlite-persister";
import { ThemeProvider } from "@/theme/theme-context";
import {
  getGuestWatchlistTickers,
  addGuestWatchlistTicker,
  removeGuestWatchlistTicker,
  clearGuestWatchlistTickers,
  resetGuestWatchlistStoreForTests,
} from "@/cache/guest-watchlist-store";
import {
  GUEST_WATCHLIST_STORAGE_KEY,
  getGuestWatchlistTickers as getWebGuestWatchlistTickers,
  addGuestWatchlistTicker as addWebGuestWatchlistTicker,
  removeGuestWatchlistTicker as removeWebGuestWatchlistTicker,
  clearGuestWatchlistTickers as clearWebGuestWatchlistTickers,
  resetGuestWatchlistStoreForTests as resetWebGuestWatchlistStoreForTests,
} from "@/cache/guest-watchlist-store.web";
import {
  AUTH_SESSION_STORAGE_KEY,
  bootstrapTokenStorage,
  isSessionExpiringSoon,
  resetTokenStorageForTests,
} from "@/auth/token-storage";
import {
  bootstrapTokenStorage as bootstrapWebTokenStorage,
  readStoredSession as readWebStoredSession,
  writeStoredSession as writeWebStoredSession,
  clearStoredSession as clearWebStoredSession,
  resetTokenStorageForTests as resetWebTokenStorageForTests,
} from "@/auth/token-storage.web";
import { authenticateWithBiometrics } from "@/auth/biometrics";
import { authenticateWithBiometrics as authenticateWebBiometrics } from "@/auth/biometrics.web";
import { SessionProvider, useSession } from "@/auth/session-provider";
import { AppSwitcherShield } from "@/auth/app-switcher-shield";
import { UnlockScreen } from "@/screens/auth/unlock-screen";
import { LoginScreen } from "@/screens/auth/login-screen";
import { RegisterScreen } from "@/screens/auth/register-screen";
import { ResetPasswordScreen } from "@/screens/auth/reset-password-screen";
import { redirectSystemPath } from "../app/+native-intent";

const mockRouter = {
  push: jest.fn(),
  replace: jest.fn(),
  back: jest.fn(),
  canGoBack: jest.fn(() => true),
};
let mockLocalSearchParams: Record<string, string | string[] | undefined> = {};
let mockPathname = "/";

jest.mock("expo-router", () => ({
  useRouter: () => mockRouter,
  useLocalSearchParams: () => mockLocalSearchParams,
  usePathname: () => mockPathname,
}));

const mockSecureStore = new Map<string, { value: string; options?: SecureStore.SecureStoreOptions }>();

jest.mock("expo-secure-store", () => ({
  AFTER_FIRST_UNLOCK_THIS_DEVICE_ONLY: 6,
  WHEN_UNLOCKED_THIS_DEVICE_ONLY: 5,
  getItemAsync: jest.fn(async (key: string) => mockSecureStore.get(key)?.value ?? null),
  setItemAsync: jest.fn(
    async (key: string, value: string, options?: SecureStore.SecureStoreOptions) => {
      mockSecureStore.set(key, { value, options });
    },
  ),
  deleteItemAsync: jest.fn(async (key: string) => {
    mockSecureStore.delete(key);
  }),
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
type GuestRow = { ticker: string; added_at: number };
type PublicCacheRow = { cache_key: string; payload: string; buster: string; updated_at: number };

const mockInstallRows = new Map<string, InstallRow>();
const mockGuestRows = new Map<string, GuestRow>();
const mockPublicCacheRows = new Map<string, PublicCacheRow>();

jest.mock("expo-sqlite", () => ({
  openDatabaseAsync: jest.fn(async () => ({
    execAsync: jest.fn(async () => undefined),
    runAsync: jest.fn(async (sql: string, params: unknown[] = []) => {
      if (sql.includes("INSERT OR REPLACE INTO install_state")) {
        const [markerKey, markerValue, updatedAt] = params as [string, string, number];
        mockInstallRows.set(markerKey, {
          marker_key: markerKey,
          marker_value: markerValue,
          updated_at: updatedAt,
        });
      } else if (sql.includes("INSERT OR IGNORE INTO guest_watchlist")) {
        const [ticker, addedAt] = params as [string, number];
        if (!mockGuestRows.has(ticker)) {
          mockGuestRows.set(ticker, { ticker, added_at: addedAt });
        }
      } else if (sql.includes("DELETE FROM guest_watchlist WHERE ticker")) {
        const [ticker] = params as [string];
        mockGuestRows.delete(ticker);
      } else if (sql.includes("DELETE FROM guest_watchlist")) {
        mockGuestRows.clear();
      } else if (sql.includes("INSERT OR REPLACE INTO public_query_cache")) {
        const [cacheKey, payload, buster, updatedAt] = params as [
          string,
          string,
          string,
          number,
        ];
        mockPublicCacheRows.set(cacheKey, {
          cache_key: cacheKey,
          payload,
          buster,
          updated_at: updatedAt,
        });
      } else if (sql.includes("DELETE FROM public_query_cache WHERE cache_key")) {
        const [cacheKey] = params as [string];
        mockPublicCacheRows.delete(cacheKey);
      } else if (sql.includes("DELETE FROM public_query_cache")) {
        mockPublicCacheRows.clear();
      }
      return { changes: 1, lastInsertRowId: 1 };
    }),
    getFirstAsync: jest.fn(async (sql: string, params: unknown[] = []) => {
      if (sql.includes("FROM install_state WHERE marker_key")) {
        const [markerKey] = params as [string];
        return mockInstallRows.get(markerKey) ?? null;
      }
      if (sql.includes("FROM public_query_cache WHERE cache_key")) {
        const [cacheKey] = params as [string];
        return mockPublicCacheRows.get(cacheKey) ?? null;
      }
      return null;
    }),
    getAllAsync: jest.fn(async (sql: string) => {
      if (sql.includes("FROM guest_watchlist")) {
        return Array.from(mockGuestRows.values()).sort((a, b) => a.added_at - b.added_at);
      }
      return [];
    }),
  })),
}));

function makeJsonResponse(status: number, body: unknown): Response {
  return new Response(body === undefined ? null : JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function futureIso(hoursFromNow: number): string {
  return new Date(Date.now() + hoursFromNow * 60 * 60 * 1000).toISOString();
}

const SAMPLE_USER = {
  user_id: "11111111-1111-4111-8111-111111111111",
  email: "analyst@finintel.vn",
  display_name: "Nguyễn Minh Tuấn",
  role: "USER" as const,
  consents: [
    {
      purpose: "ACCOUNT_CORE" as const,
      policy_version: "2026.01",
      granted: true,
      active: true,
      recorded_at: "2026-12-01T00:00:00Z",
      withdrawn_at: null,
    },
  ],
  active_sessions_count: 1,
  created_at: "2026-12-01T00:00:00Z",
};

interface SessionProbeProps {
  readonly sessionRef?: React.MutableRefObject<ReturnType<typeof useSession> | null>;
}

function SessionProbe({ sessionRef }: SessionProbeProps) {
  const session = useSession();
  if (sessionRef) {
    sessionRef.current = session;
  }
  return React.createElement(
    React.Fragment,
    null,
    React.createElement(
      View,
      null,
      React.createElement(Text, { testID: "session-status" }, session.status),
      React.createElement(Text, { testID: "session-email" }, session.user?.email ?? "NONE"),
      React.createElement(Text, { testID: "session-locked-email" }, session.lockedEmail ?? "NONE"),
      React.createElement(Text, { testID: "privacy-shield" }, String(session.isPrivacyShieldVisible)),
    ),
    React.createElement(AppSwitcherShield, { visible: session.isPrivacyShieldVisible }),
  );
}

describe("Auth Lifecycle, Reinstall Keychain Guard, Biometrics & S01–S04", () => {
  const originalFetch = global.fetch;
  let appStateListeners: Array<(next: AppStateStatus) => void> = [];

  beforeEach(() => {
    jest.clearAllMocks();
    mockSecureStore.clear();
    mockInstallRows.clear();
    mockGuestRows.clear();
    mockPublicCacheRows.clear();
    mockLocalSearchParams = {};
    mockPathname = "/";
    resetApiClientForTests();
    resetSqlitePersisterForTests();
    resetTokenStorageForTests();
    resetWebTokenStorageForTests();
    resetGuestWatchlistStoreForTests();
    resetWebGuestWatchlistStoreForTests();

    appStateListeners = [];
    Object.defineProperty(AppState, "currentState", {
      configurable: true,
      writable: true,
      value: "active",
    });
    jest.spyOn(AppState, "addEventListener").mockImplementation((_type, handler) => {
      appStateListeners.push(handler as (next: AppStateStatus) => void);
      return {
        remove: () => {
          appStateListeners = appStateListeners.filter((h) => h !== handler);
        },
      };
    });
  });

  afterEach(() => {
    global.fetch = originalFetch;
    jest.restoreAllMocks();
    resetApiClientForTests();
  });

  it("holds loading during bootstrap and purges stale Keychain token when install_marker is absent (reinstall -> guest)", async () => {
    // Arrange: simulate leftover iOS Keychain token from a prior install while SQLite is fresh (no install_marker)
    mockSecureStore.set(AUTH_SESSION_STORAGE_KEY, {
      value: JSON.stringify({
        sessionToken: "stale-keychain-token-from-old-install",
        expiresAt: futureIso(120),
        maxExpiresAt: futureIso(600),
        userSummary: {
          user_id: SAMPLE_USER.user_id,
          email: SAMPLE_USER.email,
          display_name: SAMPLE_USER.display_name,
          role: SAMPLE_USER.role,
        },
      }),
    });
    expect(mockInstallRows.size).toBe(0);

    let resolveMarkerRead: ((row: InstallRow | null) => void) | null = null;
    const db = await openDatabaseAsync("finintel_install_state.db");
    jest.spyOn(db, "getFirstAsync").mockImplementationOnce(
      () =>
        new Promise<InstallRow | null>((resolve) => {
          resolveMarkerRead = resolve;
        }),
    );

    const { getByTestId } = render(
      React.createElement(
        ThemeProvider,
        null,
        React.createElement(SessionProvider, null, React.createElement(SessionProbe)),
      ),
    );

    // Loading state is held while install_marker + token bootstrap is in flight
    expect(getByTestId("session-status").props.children).toBe("loading");

    await act(async () => {
      resolveMarkerRead?.(null);
    });

    await waitFor(() => {
      expect(getByTestId("session-status").props.children).toBe("guest");
    });

    expect(SecureStore.deleteItemAsync).toHaveBeenCalledWith(
      AUTH_SESSION_STORAGE_KEY,
      expect.objectContaining({
        keychainAccessible: SecureStore.AFTER_FIRST_UNLOCK_THIS_DEVICE_ONLY,
      }),
    );
    expect(mockSecureStore.has(AUTH_SESSION_STORAGE_KEY)).toBe(false);
    expect(mockInstallRows.has("install_marker")).toBe(true);

    // Subsequent boot WITH install_marker + valid Keychain token enters "locked" (S01)
    mockSecureStore.set(AUTH_SESSION_STORAGE_KEY, {
      value: JSON.stringify({
        sessionToken: "fresh-valid-token",
        expiresAt: futureIso(120),
        maxExpiresAt: futureIso(600),
        userSummary: {
          user_id: SAMPLE_USER.user_id,
          email: SAMPLE_USER.email,
          display_name: SAMPLE_USER.display_name,
          role: SAMPLE_USER.role,
        },
      }),
    });

    const secondRender = render(
      React.createElement(
        ThemeProvider,
        null,
        React.createElement(SessionProvider, null, React.createElement(SessionProbe)),
      ),
    );

    await waitFor(() => {
      expect(secondRender.getByTestId("session-status").props.children).toBe("locked");
    });
    expect(secondRender.getByTestId("session-locked-email").props.children).toBe(SAMPLE_USER.email);
  });

  it("purges expired stored session and verifies web token-storage & guest-watchlist parity", async () => {
    mockInstallRows.set("install_marker", {
      marker_key: "install_marker",
      marker_value: "1",
      updated_at: Date.now(),
    });
    mockSecureStore.set(AUTH_SESSION_STORAGE_KEY, {
      value: JSON.stringify({
        sessionToken: "expired-token",
        expiresAt: futureIso(-2),
        maxExpiresAt: futureIso(100),
      }),
    });

    const booted = await bootstrapTokenStorage();
    expect(booted).toBeNull();
    expect(mockSecureStore.has(AUTH_SESSION_STORAGE_KEY)).toBe(false);

    // < 48h pre-refresh guard avoids refresh loops when expiresAt already reached maxExpiresAt
    expect(isSessionExpiringSoon(futureIso(24), futureIso(200))).toBe(true);
    expect(isSessionExpiringSoon(futureIso(24), futureIso(24))).toBe(false);
    expect(isSessionExpiringSoon(futureIso(72), futureIso(200))).toBe(false);

    // Web adapter reinstall guard + session storage parity
    await clearWebStoredSession();
    await writeWebStoredSession({
      sessionToken: "stale-web-token",
      expiresAt: futureIso(72),
      maxExpiresAt: futureIso(400),
    });
    // Without install_marker in web storage, bootstrapWebTokenStorage purges stale token -> null
    expect(await bootstrapWebTokenStorage()).toBeNull();
    // After install_marker is set, newly written token persists across web bootstrap
    await writeWebStoredSession({
      sessionToken: "live-web-token",
      expiresAt: futureIso(72),
      maxExpiresAt: futureIso(400),
    });
    expect((await bootstrapWebTokenStorage())?.sessionToken).toBe("live-web-token");
    await clearWebStoredSession();

    // Native + Web guest watchlist CRUD parity
    expect(await addGuestWatchlistTicker(" dgc ")).toEqual(["DGC"]);
    expect(await addGuestWatchlistTicker("fpt")).toEqual(["DGC", "FPT"]);
    expect(await addGuestWatchlistTicker("DGC")).toEqual(["DGC", "FPT"]);
    expect(await removeGuestWatchlistTicker("DGC")).toEqual(["FPT"]);
    await clearGuestWatchlistTickers();
    expect(await getGuestWatchlistTickers()).toEqual([]);

    await clearWebGuestWatchlistTickers();
    expect(await addWebGuestWatchlistTicker("vcb")).toEqual(["VCB"]);
    expect(await removeWebGuestWatchlistTicker("VCB")).toEqual([]);
    expect(await getWebGuestWatchlistTickers()).toEqual([]);

    expect(await authenticateWebBiometrics()).toMatchObject({
      success: false,
      error: "not_available",
    });
  });

  it("S02 login sends non-PII device_label, imports local guest watchlist ['DGC','FPT'], and clears local list", async () => {
    mockInstallRows.set("install_marker", {
      marker_key: "install_marker",
      marker_value: "1",
      updated_at: Date.now(),
    });
    await addGuestWatchlistTicker("DGC");
    await addGuestWatchlistTicker("FPT");

    const requests: Array<{ url: string; method: string; body: Record<string, unknown>; auth: string | null }> = [];
    global.fetch = jest.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input.toString();
      const headers = new Headers(init?.headers);
      const body = typeof init?.body === "string" ? (JSON.parse(init.body) as Record<string, unknown>) : {};
      requests.push({
        url,
        method: init?.method ?? "GET",
        body,
        auth: headers.get("Authorization"),
      });

      if (url.endsWith("/api/v3/auth/mobile/login")) {
        return makeJsonResponse(200, {
          session_token: "mobile-token-login-1",
          token_type: "Bearer",
          expires_at: futureIso(168),
          max_expires_at: futureIso(720),
          device_label: body.device_label ?? null,
          user: SAMPLE_USER,
        });
      }
      if (url.endsWith("/api/v3/workspace/watchlists/import-local")) {
        return makeJsonResponse(200, {
          watchlist: {
            watchlist_id: "wl-1",
            name: "Danh sách mặc định",
            is_default: true,
            items: ["DGC", "FPT"],
            created_at: "2026-12-06T00:00:00Z",
          },
          added_count: 2,
          skipped_duplicates: 0,
          truncated_by_limit: 0,
        });
      }
      return makeJsonResponse(404, { detail: "Not found" });
    }) as typeof fetch;

    const { getByTestId } = render(
      React.createElement(
        ThemeProvider,
        null,
        React.createElement(
          SessionProvider,
          null,
          React.createElement(LoginScreen),
          React.createElement(SessionProbe),
        ),
      ),
    );

    await waitFor(() => {
      expect(getByTestId("session-status").props.children).toBe("guest");
    });

    fireEvent.changeText(getByTestId("s02-email-input"), "analyst@finintel.vn");
    fireEvent.changeText(getByTestId("s02-password-input"), "FinIntelSecure!2026");

    await act(async () => {
      fireEvent.press(getByTestId("s02-submit-btn"));
    });

    await waitFor(() => {
      expect(getByTestId("session-status").props.children).toBe("authenticated");
    });

    expect(requests).toHaveLength(2);
    expect(requests[0].url).toContain("/api/v3/auth/mobile/login");
    expect(requests[0].body.email).toBe("analyst@finintel.vn");
    expect(typeof requests[0].body.device_label).toBe("string");
    expect(String(requests[0].body.device_label).length).toBeLessThanOrEqual(48);
    expect(String(requests[0].body.device_label)).not.toContain("analyst");

    expect(requests[1].url).toContain("/api/v3/workspace/watchlists/import-local");
    expect(requests[1].auth).toBe("Bearer mobile-token-login-1");
    expect(requests[1].body).toEqual({ tickers: ["DGC", "FPT"] });

    expect(await getGuestWatchlistTickers()).toEqual([]);
    expect(SecureStore.setItemAsync).toHaveBeenCalledWith(
      AUTH_SESSION_STORAGE_KEY,
      expect.any(String),
      expect.objectContaining({
        keychainAccessible: SecureStore.AFTER_FIRST_UNLOCK_THIS_DEVICE_ONLY,
      }),
    );
    expect(mockRouter.replace).toHaveBeenCalledWith("/");
  });

  it("S03 registration sends accept_account_core + accept_alert_notifications and immediately chains mobile/login", async () => {
    mockInstallRows.set("install_marker", {
      marker_key: "install_marker",
      marker_value: "1",
      updated_at: Date.now(),
    });

    const callOrder: Array<{ path: string; body: Record<string, unknown> }> = [];
    global.fetch = jest.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input.toString();
      const body = typeof init?.body === "string" ? (JSON.parse(init.body) as Record<string, unknown>) : {};
      callOrder.push({ path: url, body });

      if (url.endsWith("/api/v3/auth/register")) {
        return makeJsonResponse(201, SAMPLE_USER);
      }
      if (url.endsWith("/api/v3/auth/mobile/login")) {
        return makeJsonResponse(200, {
          session_token: "token-after-register",
          token_type: "Bearer",
          expires_at: futureIso(168),
          max_expires_at: futureIso(720),
          device_label: body.device_label ?? null,
          user: SAMPLE_USER,
        });
      }
      return makeJsonResponse(404, { detail: "Not found" });
    }) as typeof fetch;

    const { getByTestId } = render(
      React.createElement(
        ThemeProvider,
        null,
        React.createElement(
          SessionProvider,
          null,
          React.createElement(RegisterScreen),
          React.createElement(SessionProbe),
        ),
      ),
    );

    await waitFor(() => {
      expect(getByTestId("session-status").props.children).toBe("guest");
    });

    fireEvent.changeText(getByTestId("s03-display-name-input"), "Nguyễn Minh Tuấn");
    fireEvent.changeText(getByTestId("s03-email-input"), "analyst@finintel.vn");
    fireEvent.changeText(getByTestId("s03-password-input"), "FinIntelSecure!2026");

    // Attempting submit before checking required ACCOUNT_CORE consent is blocked locally
    await act(async () => {
      fireEvent.press(getByTestId("s03-submit-btn"));
    });
    expect(callOrder).toHaveLength(0);
    expect(getByTestId("s03-error-banner")).toBeTruthy();

    // Check both PDPL checkboxes separately
    fireEvent.press(getByTestId("s03-consent-account-core"));
    fireEvent.press(getByTestId("s03-consent-alert-notifications"));

    await act(async () => {
      fireEvent.press(getByTestId("s03-submit-btn"));
    });

    await waitFor(() => {
      expect(getByTestId("session-status").props.children).toBe("authenticated");
    });

    expect(callOrder).toHaveLength(2);
    expect(callOrder[0].path).toContain("/api/v3/auth/register");
    expect(callOrder[0].body).toEqual({
      email: "analyst@finintel.vn",
      password: "FinIntelSecure!2026",
      display_name: "Nguyễn Minh Tuấn",
      accepted_consent_version: "2026.01",
      accept_account_core: true,
      accept_alert_notifications: true,
    });
    expect(callOrder[1].path).toContain("/api/v3/auth/mobile/login");
    expect(mockRouter.replace).toHaveBeenCalledWith("/");
  });

  it("S04 auto-fills token param from route params and redirectSystemPath normalizes deep links (Review Focus #5)", async () => {
    expect(
      redirectSystemPath({ path: "https://finintel.vn/auth/reset-password?token=abc123", initial: true }),
    ).toBe("/reset-password?token=abc123");
    expect(redirectSystemPath({ path: "finintel://auth/reset-password?token=tok43", initial: false })).toBe(
      "/reset-password?token=tok43",
    );
    expect(redirectSystemPath({ path: "/company/DGC", initial: false })).toBe("/companies/DGC");
    expect(redirectSystemPath({ path: "/companies/DGC", initial: false })).toBe("/companies/DGC");
    expect(
      redirectSystemPath({ path: "https://app.finintel.vn/companies/DGC?tab=ratios", initial: true }),
    ).toBe("/companies/DGC?tab=ratios");

    const fortyThreeCharToken = "A".repeat(43);
    mockLocalSearchParams = { token: fortyThreeCharToken };
    mockInstallRows.set("install_marker", {
      marker_key: "install_marker",
      marker_value: "1",
      updated_at: Date.now(),
    });

    global.fetch = jest.fn(async (input: RequestInfo | URL) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.endsWith("/api/v3/auth/password-reset/confirm")) {
        return makeJsonResponse(200, {
          status: "OK",
          message: "Mật khẩu đã được đặt lại thành công.",
        });
      }
      return makeJsonResponse(202, { status: "ACCEPTED", message: "Đã gửi" });
    }) as typeof fetch;

    const { getByTestId } = render(
      React.createElement(
        ThemeProvider,
        null,
        React.createElement(SessionProvider, null, React.createElement(ResetPasswordScreen)),
      ),
    );

    expect(getByTestId("s04-token-input").props.value).toBe(fortyThreeCharToken);
    fireEvent.changeText(getByTestId("s04-new-password-input"), "NewFinIntel!2026");

    await act(async () => {
      fireEvent.press(getByTestId("s04-confirm-submit-btn"));
    });

    await waitFor(() => {
      expect(getByTestId("s04-confirm-success")).toBeTruthy();
    });
  });

  it("AppState inactive shows privacy shield, background->active > 60s re-locks, S01 unlocks or switches account & wipes caches, and <48h refresh persists rotated token", async () => {
    mockInstallRows.set("install_marker", {
      marker_key: "install_marker",
      marker_value: "1",
      updated_at: Date.now(),
    });

    const queryClient = new QueryClient();
    queryClient.setQueryData(["overview", "latest"], { total_issuers: 685 });
    mockPublicCacheRows.set("finintel_public_query_cache_v1", {
      cache_key: "finintel_public_query_cache_v1",
      payload: '{"overview":true}',
      buster: "snap-1",
      updated_at: Date.now(),
    });

    let nowMs = 1_765_000_000_000;
    const nowSpy = jest.spyOn(Date, "now").mockImplementation(() => nowMs);

    global.fetch = jest.fn(async (input: RequestInfo | URL) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.endsWith("/api/v3/auth/mobile/login")) {
        return makeJsonResponse(200, {
          session_token: "initial-session-token",
          token_type: "Bearer",
          // Expires in 24h (< 48h window) -> triggers proactive silent refresh on API calls
          expires_at: new Date(nowMs + 24 * 60 * 60 * 1000).toISOString(),
          max_expires_at: new Date(nowMs + 300 * 60 * 60 * 1000).toISOString(),
          device_label: "FinIntel iOS",
          user: SAMPLE_USER,
        });
      }
      if (url.endsWith("/api/v3/auth/mobile/refresh")) {
        return makeJsonResponse(200, {
          session_token: "rotated-session-token-2",
          token_type: "Bearer",
          expires_at: new Date(nowMs + 168 * 60 * 60 * 1000).toISOString(),
        });
      }
      if (url.endsWith("/api/v3/workspace/watchlists")) {
        return makeJsonResponse(200, { watchlists: [] });
      }
      if (url.endsWith("/api/v3/auth/mobile/logout")) {
        return makeJsonResponse(200, { status: "OK", message: "Đã đăng xuất." });
      }
      return makeJsonResponse(404, { detail: "Not found" });
    }) as typeof fetch;

    const { getByTestId } = render(
      React.createElement(
        ThemeProvider,
        null,
        React.createElement(
          SessionProvider,
          { queryClient },
          React.createElement(LoginScreen),
          React.createElement(UnlockScreen),
          React.createElement(SessionProbe),
        ),
      ),
    );

    await waitFor(() => {
      expect(getByTestId("session-status").props.children).toBe("guest");
    });

    // Guest transitioning to inactive MUST NOT show privacy shield
    act(() => {
      appStateListeners.forEach((cb) => cb("inactive"));
    });
    expect(getByTestId("privacy-shield").props.children).toBe("false");
    act(() => {
      appStateListeners.forEach((cb) => cb("active"));
    });

    // Sign in
    fireEvent.changeText(getByTestId("s02-email-input"), "analyst@finintel.vn");
    fireEvent.changeText(getByTestId("s02-password-input"), "FinIntelSecure!2026");
    await act(async () => {
      fireEvent.press(getByTestId("s02-submit-btn"));
    });

    await waitFor(() => {
      expect(getByTestId("session-status").props.children).toBe("authenticated");
    });

    // < 48h pre-expiry silent refresh triggers and saves rotated token to SecureStore immediately
    await act(async () => {
      await apiRequest("/api/v3/workspace/watchlists");
    });
    const storedAfterRefresh = mockSecureStore.get(AUTH_SESSION_STORAGE_KEY)?.value ?? "";
    expect(storedAfterRefresh).toContain("rotated-session-token-2");

    // AppState === "inactive" when authenticated shows App Switcher Privacy Shield
    act(() => {
      appStateListeners.forEach((cb) => cb("inactive"));
    });
    expect(
      getByTestId("privacy-shield", { includeHiddenElements: true }).props.children,
    ).toBe("true");
    expect(getByTestId("app-switcher-shield")).toBeTruthy();

    // Short background (< 60s) -> active stays authenticated
    act(() => {
      appStateListeners.forEach((cb) => cb("background"));
    });
    nowMs += 30_000;
    act(() => {
      appStateListeners.forEach((cb) => cb("active"));
    });
    expect(getByTestId("privacy-shield").props.children).toBe("false");
    expect(getByTestId("session-status").props.children).toBe("authenticated");

    // Long background (> 60s) -> active sets status = "locked"
    act(() => {
      appStateListeners.forEach((cb) => cb("background"));
    });
    nowMs += 61_000;
    act(() => {
      appStateListeners.forEach((cb) => cb("active"));
    });
    expect(getByTestId("privacy-shield").props.children).toBe("false");
    expect(getByTestId("session-status").props.children).toBe("locked");

    // Unlock via S01 biometrics (verifying disableDeviceFallback: false)
    await act(async () => {
      fireEvent.press(getByTestId("s01-biometric-unlock-btn"));
    });
    expect(LocalAuthentication.authenticateAsync).toHaveBeenCalledWith(
      expect.objectContaining({ disableDeviceFallback: false }),
    );
    await waitFor(() => {
      expect(getByTestId("session-status").props.children).toBe("authenticated");
    });

    // Direct biometrics helper also sets disableDeviceFallback: false
    const bioRes = await authenticateWithBiometrics();
    expect(bioRes.success).toBe(true);

    // Switch account on S01 wipes caches + SecureStore and navigates to /(auth)/login
    await act(async () => {
      fireEvent.press(getByTestId("s01-switch-account-btn"));
    });
    await waitFor(() => {
      expect(getByTestId("session-status").props.children).toBe("guest");
    });
    expect(mockSecureStore.has(AUTH_SESSION_STORAGE_KEY)).toBe(false);
    expect(queryClient.getQueryCache().getAll()).toHaveLength(0);
    expect(mockPublicCacheRows.size).toBe(0);
    expect(mockRouter.replace).toHaveBeenCalledWith("/(auth)/login");

    queryClient.clear();
    nowSpy.mockRestore();
  });

  it("purges client caches and reverts to guest when single-flight refresh rejects with 401 (onAuthFailure)", async () => {
    mockInstallRows.set("install_marker", {
      marker_key: "install_marker",
      marker_value: "1",
      updated_at: Date.now(),
    });

    const queryClient = new QueryClient({
      defaultOptions: { queries: { gcTime: 0 } },
    });
    queryClient.setQueryData(["overview", "latest"], { total_issuers: 685 });
    mockPublicCacheRows.set("finintel_public_query_cache_v1", {
      cache_key: "finintel_public_query_cache_v1",
      payload: '{"overview":true}',
      buster: "snap-1",
      updated_at: Date.now(),
    });

    global.fetch = jest.fn(async (input: RequestInfo | URL) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.endsWith("/api/v3/auth/mobile/login")) {
        return makeJsonResponse(200, {
          session_token: "token-will-be-revoked",
          token_type: "Bearer",
          expires_at: futureIso(120),
          max_expires_at: futureIso(600),
          device_label: "FinIntel iOS",
          user: SAMPLE_USER,
        });
      }
      if (url.endsWith("/api/v3/workspace/watchlists")) {
        return makeJsonResponse(401, { detail: "Session revoked" });
      }
      if (url.endsWith("/api/v3/auth/mobile/refresh")) {
        return makeJsonResponse(401, { detail: "Refresh rejected" });
      }
      return makeJsonResponse(404, { detail: "Not found" });
    }) as typeof fetch;

    const { getByTestId } = render(
      React.createElement(
        ThemeProvider,
        null,
        React.createElement(
          SessionProvider,
          { queryClient },
          React.createElement(LoginScreen),
          React.createElement(SessionProbe),
        ),
      ),
    );

    await waitFor(() => {
      expect(getByTestId("session-status").props.children).toBe("guest");
    });

    fireEvent.changeText(getByTestId("s02-email-input"), "analyst@finintel.vn");
    fireEvent.changeText(getByTestId("s02-password-input"), "FinIntelSecure!2026");
    await act(async () => {
      fireEvent.press(getByTestId("s02-submit-btn"));
    });

    await waitFor(() => {
      expect(getByTestId("session-status").props.children).toBe("authenticated");
    });

    await act(async () => {
      await expect(apiRequest("/api/v3/workspace/watchlists")).rejects.toMatchObject({
        status: 401,
      });
    });

    await waitFor(() => {
      expect(getByTestId("session-status").props.children).toBe("guest");
    });
    expect(mockSecureStore.has(AUTH_SESSION_STORAGE_KEY)).toBe(false);
    expect(queryClient.getQueryCache().getAll()).toHaveLength(0);
    expect(mockPublicCacheRows.size).toBe(0);

    queryClient.clear();
  });

  it("ignores in-flight refresh and onTokensRotated after signOut so guest state is never resurrected", async () => {
    mockInstallRows.set("install_marker", {
      marker_key: "install_marker",
      marker_value: "1",
      updated_at: Date.now(),
    });

    let capturedHandlers: apiClientModule.ApiAuthHandlers = {};
    const origConfigure = apiClientModule.configureApiAuthHandlers;
    jest
      .spyOn(apiClientModule, "configureApiAuthHandlers")
      .mockImplementation((handlers: apiClientModule.ApiAuthHandlers) => {
        capturedHandlers = handlers;
        origConfigure(handlers);
      });

    let resolveRefresh: ((res: Response) => void) | null = null;
    global.fetch = jest.fn(async (input: RequestInfo | URL) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.endsWith("/api/v3/auth/mobile/login")) {
        return makeJsonResponse(200, {
          session_token: "token-before-signout",
          token_type: "Bearer",
          expires_at: futureIso(120),
          max_expires_at: futureIso(600),
          device_label: "FinIntel iOS",
          user: SAMPLE_USER,
        });
      }
      if (url.endsWith("/api/v3/workspace/watchlists")) {
        return makeJsonResponse(401, { detail: "Token expired" });
      }
      if (url.endsWith("/api/v3/auth/mobile/refresh")) {
        return new Promise<Response>((resolve) => {
          resolveRefresh = resolve;
        });
      }
      if (url.endsWith("/api/v3/auth/mobile/logout")) {
        return makeJsonResponse(200, { status: "OK", message: "Đã đăng xuất." });
      }
      return makeJsonResponse(404, { detail: "Not found" });
    }) as typeof fetch;

    const sessionRef: React.MutableRefObject<ReturnType<typeof useSession> | null> = {
      current: null,
    };

    const { getByTestId } = render(
      React.createElement(
        ThemeProvider,
        null,
        React.createElement(
          SessionProvider,
          null,
          React.createElement(LoginScreen),
          React.createElement(SessionProbe, { sessionRef }),
        ),
      ),
    );

    await waitFor(() => {
      expect(getByTestId("session-status").props.children).toBe("guest");
    });

    fireEvent.changeText(getByTestId("s02-email-input"), "analyst@finintel.vn");
    fireEvent.changeText(getByTestId("s02-password-input"), "FinIntelSecure!2026");
    await act(async () => {
      fireEvent.press(getByTestId("s02-submit-btn"));
    });

    await waitFor(() => {
      expect(getByTestId("session-status").props.children).toBe("authenticated");
    });
    expect(mockSecureStore.get(AUTH_SESSION_STORAGE_KEY)?.value).toContain("token-before-signout");

    // Start API call that triggers 401 -> single-flight refresh (held pending)
    let inFlightRequest!: Promise<unknown>;
    act(() => {
      inFlightRequest = apiRequest("/api/v3/workspace/watchlists").catch((err) => err);
    });

    await waitFor(() => {
      expect(resolveRefresh).not.toBeNull();
    });

    // Sign out while refresh is in-flight
    await act(async () => {
      await sessionRef.current?.signOut();
    });
    expect(getByTestId("session-status").props.children).toBe("guest");
    expect(mockSecureStore.has(AUTH_SESSION_STORAGE_KEY)).toBe(false);

    // Resolve the stale in-flight refresh AFTER signOut completed
    await act(async () => {
      resolveRefresh?.(
        makeJsonResponse(200, {
          session_token: "resurrected-token-must-not-persist",
          token_type: "Bearer",
          expires_at: futureIso(168),
        }),
      );
      await inFlightRequest;
    });

    expect(getByTestId("session-status").props.children).toBe("guest");
    expect(mockSecureStore.has(AUTH_SESSION_STORAGE_KEY)).toBe(false);

    // Calling onTokensRotated directly while guest must also be ignored
    await act(async () => {
      await capturedHandlers.onTokensRotated?.("rogue-rotated-token-while-guest");
    });
    expect(getByTestId("session-status").props.children).toBe("guest");
    expect(mockSecureStore.has(AUTH_SESSION_STORAGE_KEY)).toBe(false);
  });

  it("covers web localStorage/sessionStorage branches and resets guest-watchlist.web on null or malformed JSON", async () => {
    const createMockStorage = (backing: Map<string, string>): Storage => ({
      get length() {
        return backing.size;
      },
      clear: () => {
        backing.clear();
      },
      getItem: (key: string) => (backing.has(key) ? backing.get(key)! : null),
      key: (index: number) => Array.from(backing.keys())[index] ?? null,
      removeItem: (key: string) => {
        backing.delete(key);
      },
      setItem: (key: string, value: string) => {
        backing.set(key, String(value));
      },
    });

    const localMap = new Map<string, string>();
    const sessionMap = new Map<string, string>();
    const mockLocalStorage = createMockStorage(localMap);
    const mockSessionStorage = createMockStorage(sessionMap);

    const origWindowDesc = Object.getOwnPropertyDescriptor(globalThis, "window");
    const targetWindow =
      typeof (globalThis as { window?: unknown }).window === "object" &&
      (globalThis as { window?: unknown }).window !== null
        ? ((globalThis as unknown as { window: Record<string, unknown> }).window)
        : ({} as Record<string, unknown>);

    if (!origWindowDesc) {
      Object.defineProperty(globalThis, "window", {
        configurable: true,
        writable: true,
        value: targetWindow,
      });
    }

    const origLocalStorageDesc = Object.getOwnPropertyDescriptor(targetWindow, "localStorage");
    const origSessionStorageDesc = Object.getOwnPropertyDescriptor(targetWindow, "sessionStorage");

    Object.defineProperty(targetWindow, "localStorage", {
      configurable: true,
      writable: true,
      value: mockLocalStorage,
    });
    Object.defineProperty(targetWindow, "sessionStorage", {
      configurable: true,
      writable: true,
      value: mockSessionStorage,
    });

    try {
      resetWebTokenStorageForTests();
      resetWebGuestWatchlistStoreForTests();

      // 1. guest-watchlist-store.web.ts with real localStorage mock
      expect(await addWebGuestWatchlistTicker("DGC")).toEqual(["DGC"]);
      expect(localMap.get(GUEST_WATCHLIST_STORAGE_KEY)).toBe('["DGC"]');

      // External clear of localStorage (getItem -> null) must NOT return stale memoryTickers
      localMap.delete(GUEST_WATCHLIST_STORAGE_KEY);
      expect(await getWebGuestWatchlistTickers()).toEqual([]);
      expect(await addWebGuestWatchlistTicker("FPT")).toEqual(["FPT"]);

      // Malformed JSON in localStorage must clear memoryTickers, remove key, and return []
      localMap.set(GUEST_WATCHLIST_STORAGE_KEY, "{not-valid-json");
      expect(await getWebGuestWatchlistTickers()).toEqual([]);
      expect(localMap.has(GUEST_WATCHLIST_STORAGE_KEY)).toBe(false);

      // Non-array JSON in localStorage must clear memoryTickers, remove key, and return []
      await addWebGuestWatchlistTicker("VCB");
      localMap.set(GUEST_WATCHLIST_STORAGE_KEY, '{"ticker":"VCB"}');
      expect(await getWebGuestWatchlistTickers()).toEqual([]);
      expect(localMap.has(GUEST_WATCHLIST_STORAGE_KEY)).toBe(false);

      // 2. token-storage.web.ts with localStorage (install_marker) + sessionStorage (session)
      sessionMap.set(
        AUTH_SESSION_STORAGE_KEY,
        JSON.stringify({
          sessionToken: "stale-web-session",
          expiresAt: futureIso(72),
          maxExpiresAt: futureIso(400),
        }),
      );
      // Absent install_marker purges sessionStorage and writes install_marker to localStorage
      expect(await bootstrapWebTokenStorage()).toBeNull();
      expect(sessionMap.has(AUTH_SESSION_STORAGE_KEY)).toBe(false);
      expect(localMap.get("finintel_install_marker_v1")).toBe("1");

      // Writing a valid session stores in sessionStorage (not localStorage)
      await writeWebStoredSession({
        sessionToken: "fresh-web-session",
        expiresAt: futureIso(72),
        maxExpiresAt: futureIso(400),
        userSummary: {
          user_id: SAMPLE_USER.user_id,
          email: SAMPLE_USER.email,
          display_name: SAMPLE_USER.display_name,
          role: SAMPLE_USER.role,
        },
      });
      expect(localMap.has(AUTH_SESSION_STORAGE_KEY)).toBe(false);
      expect(sessionMap.get(AUTH_SESSION_STORAGE_KEY)).toContain("fresh-web-session");
      expect((await bootstrapWebTokenStorage())?.sessionToken).toBe("fresh-web-session");

      // Malformed sessionStorage payload returns null cleanly
      sessionMap.set(AUTH_SESSION_STORAGE_KEY, "corrupt-json");
      expect(await readWebStoredSession()).toBeNull();

      // Expired session in sessionStorage is purged by bootstrapWebTokenStorage
      await writeWebStoredSession({
        sessionToken: "expired-web-session",
        expiresAt: futureIso(-1),
        maxExpiresAt: futureIso(100),
      });
      expect(await bootstrapWebTokenStorage()).toBeNull();
      expect(sessionMap.has(AUTH_SESSION_STORAGE_KEY)).toBe(false);
    } finally {
      if (origLocalStorageDesc) {
        Object.defineProperty(targetWindow, "localStorage", origLocalStorageDesc);
      } else {
        delete targetWindow.localStorage;
      }
      if (origSessionStorageDesc) {
        Object.defineProperty(targetWindow, "sessionStorage", origSessionStorageDesc);
      } else {
        delete targetWindow.sessionStorage;
      }
      if (!origWindowDesc) {
        delete (globalThis as { window?: unknown }).window;
      } else {
        Object.defineProperty(globalThis, "window", origWindowDesc);
      }
      resetWebTokenStorageForTests();
      resetWebGuestWatchlistStoreForTests();
    }
  });

  it("unlockWithBiometrics rejects expired session on locked wake and wipes tokens and cache into guest", async () => {
    mockInstallRows.set("install_marker", {
      marker_key: "install_marker",
      marker_value: "1",
      updated_at: Date.now(),
    });

    let nowMs = 1_765_000_000_000;
    const nowSpy = jest.spyOn(Date, "now").mockImplementation(() => nowMs);

    // Valid at boot (expires in 2 hours) so SessionProvider enters "locked"
    mockSecureStore.set(AUTH_SESSION_STORAGE_KEY, {
      value: JSON.stringify({
        sessionToken: "will-expire-while-locked",
        expiresAt: new Date(nowMs + 2 * 60 * 60 * 1000).toISOString(),
        maxExpiresAt: new Date(nowMs + 100 * 60 * 60 * 1000).toISOString(),
        userSummary: {
          user_id: SAMPLE_USER.user_id,
          email: SAMPLE_USER.email,
          display_name: SAMPLE_USER.display_name,
          role: SAMPLE_USER.role,
        },
      }),
    });

    const queryClient = new QueryClient();
    queryClient.setQueryData(["overview", "latest"], { total_issuers: 685 });
    mockPublicCacheRows.set("finintel_public_query_cache_v1", {
      cache_key: "finintel_public_query_cache_v1",
      payload: '{"overview":true}',
      buster: "snap-1",
      updated_at: nowMs,
    });

    const sessionRef: React.MutableRefObject<ReturnType<typeof useSession> | null> = {
      current: null,
    };

    const { getByTestId } = render(
      React.createElement(
        ThemeProvider,
        null,
        React.createElement(
          SessionProvider,
          { queryClient },
          React.createElement(UnlockScreen),
          React.createElement(SessionProbe, { sessionRef }),
        ),
      ),
    );

    await waitFor(() => {
      expect(getByTestId("session-status").props.children).toBe("locked");
    });

    // Advance time past session expiry while locked
    nowMs += 3 * 60 * 60 * 1000;

    let unlockResult: Awaited<ReturnType<NonNullable<typeof sessionRef.current>["unlockWithBiometrics"]>> | undefined;
    await act(async () => {
      unlockResult = await sessionRef.current?.unlockWithBiometrics();
    });

    expect(unlockResult).toEqual({ success: false, error: "session_expired" });
    expect(getByTestId("session-status").props.children).toBe("guest");
    expect(mockSecureStore.has(AUTH_SESSION_STORAGE_KEY)).toBe(false);
    expect(queryClient.getQueryCache().getAll()).toHaveLength(0);
    expect(mockPublicCacheRows.size).toBe(0);

    queryClient.clear();
    nowSpy.mockRestore();
  });

  it("contains zero hardcoded hex colors in mobile/src/auth and mobile/src/screens/auth", () => {
    const dirsToScan = [
      path.resolve(__dirname, "..", "src", "auth"),
      path.resolve(__dirname, "..", "src", "screens", "auth"),
    ];
    const hexColorRe = /#[0-9a-fA-F]{3,8}\b/;

    for (const dir of dirsToScan) {
      if (!fs.existsSync(dir)) continue;
      for (const file of fs.readdirSync(dir)) {
        if (!file.endsWith(".ts") && !file.endsWith(".tsx")) continue;
        const content = fs.readFileSync(path.join(dir, file), "utf8");
        expect(hexColorRe.test(content)).toBe(false);
      }
    }
  });
});
