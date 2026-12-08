import React from "react";
import { AppState, type AppStateStatus, Text, View } from "react-native";
import { act, fireEvent, render, waitFor } from "@testing-library/react-native";
import { QueryClient } from "@tanstack/react-query";
import * as LocalAuthentication from "expo-local-authentication";
import * as SecureStore from "expo-secure-store";

import * as apiClientModule from "@/api/client";
import { apiRequest, resetApiClientForTests } from "@/api/client";
import { resetSqlitePersisterForTests } from "@/cache/sqlite-persister";
import { ThemeProvider } from "@/theme/theme-context";
import { resetGuestWatchlistStoreForTests } from "@/cache/guest-watchlist-store";
import {
  GUEST_WATCHLIST_STORAGE_KEY,
  getGuestWatchlistTickers as getWebGuestWatchlistTickers,
  addGuestWatchlistTicker as addWebGuestWatchlistTicker,
  resetGuestWatchlistStoreForTests as resetWebGuestWatchlistStoreForTests,
} from "@/cache/guest-watchlist-store.web";
import {
  AUTH_SESSION_STORAGE_KEY,
  resetTokenStorageForTests,
} from "@/auth/token-storage";
import {
  bootstrapTokenStorage as bootstrapWebTokenStorage,
  readStoredSession as readWebStoredSession,
  writeStoredSession as writeWebStoredSession,
  resetTokenStorageForTests as resetWebTokenStorageForTests,
} from "@/auth/token-storage.web";
import { authenticateWithBiometrics } from "@/auth/biometrics";
import { SessionProvider, useSession } from "@/auth/session-provider";
import { AppSwitcherShield } from "@/auth/app-switcher-shield";
import { UnlockScreen } from "@/screens/auth/unlock-screen";
import { LoginScreen } from "@/screens/auth/login-screen";

const mockRouter = {
  push: jest.fn(),
  replace: jest.fn(),
  back: jest.fn(),
  canGoBack: jest.fn(() => true),
};

jest.mock("expo-router", () => ({
  useRouter: () => mockRouter,
  useLocalSearchParams: () => ({}),
  usePathname: () => "/",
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
      React.createElement(Text, { testID: "privacy-shield" }, String(session.isPrivacyShieldVisible)),
    ),
    React.createElement(AppSwitcherShield, { visible: session.isPrivacyShieldVisible }),
  );
}

describe("Auth Session Security, Privacy Shield, Refresh Races & Web Storage", () => {
  const originalFetch = global.fetch;
  let appStateListeners: Array<(next: AppStateStatus) => void> = [];

  beforeEach(() => {
    jest.clearAllMocks();
    mockSecureStore.clear();
    mockInstallRows.clear();
    mockGuestRows.clear();
    mockPublicCacheRows.clear();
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

    const { getByTestId } = await render(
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

    await act(() => {
      appStateListeners.forEach((cb) => cb("inactive"));
    });
    expect(getByTestId("privacy-shield").props.children).toBe("false");
    await act(() => {
      appStateListeners.forEach((cb) => cb("active"));
    });

    await fireEvent.changeText(getByTestId("s02-email-input"), "analyst@finintel.vn");
    await fireEvent.changeText(getByTestId("s02-password-input"), "FinIntelSecure!2026");
    await act(async () => {
      await fireEvent.press(getByTestId("s02-submit-btn"));
    });

    await waitFor(() => {
      expect(getByTestId("session-status").props.children).toBe("authenticated");
    });

    await act(async () => {
      await apiRequest("/api/v3/workspace/watchlists");
    });
    const storedAfterRefresh = mockSecureStore.get(AUTH_SESSION_STORAGE_KEY)?.value ?? "";
    expect(storedAfterRefresh).toContain("rotated-session-token-2");

    await act(() => {
      appStateListeners.forEach((cb) => cb("inactive"));
    });
    expect(
      getByTestId("privacy-shield", { includeHiddenElements: true }).props.children,
    ).toBe("true");
    expect(getByTestId("app-switcher-shield")).toBeTruthy();

    await act(() => {
      appStateListeners.forEach((cb) => cb("background"));
    });
    nowMs += 30_000;
    await act(() => {
      appStateListeners.forEach((cb) => cb("active"));
    });
    expect(getByTestId("privacy-shield").props.children).toBe("false");
    expect(getByTestId("session-status").props.children).toBe("authenticated");

    await act(() => {
      appStateListeners.forEach((cb) => cb("background"));
    });
    nowMs += 61_000;
    await act(() => {
      appStateListeners.forEach((cb) => cb("active"));
    });
    expect(getByTestId("privacy-shield").props.children).toBe("false");
    expect(getByTestId("session-status").props.children).toBe("locked");

    await act(async () => {
      await fireEvent.press(getByTestId("s01-biometric-unlock-btn"));
    });
    expect(LocalAuthentication.authenticateAsync).toHaveBeenCalledWith(
      expect.objectContaining({ disableDeviceFallback: false }),
    );
    await waitFor(() => {
      expect(getByTestId("session-status").props.children).toBe("authenticated");
    });

    const bioRes = await authenticateWithBiometrics();
    expect(bioRes.success).toBe(true);

    // Tapping switch-account opens 2-step DestructiveConfirmDialog before revoking session
    await act(async () => {
      await fireEvent.press(getByTestId("s01-switch-account-btn"));
    });
    expect(getByTestId("s01-switch-account-dialog")).toBeTruthy();
    expect(
      getByTestId("session-status", { includeHiddenElements: true }).props.children,
    ).toBe("authenticated");

    await act(async () => {
      await fireEvent.press(getByTestId("s01-switch-account-dialog-step1-btn"));
    });
    expect(
      getByTestId("session-status", { includeHiddenElements: true }).props.children,
    ).toBe("authenticated");

    await act(async () => {
      await fireEvent.press(getByTestId("s01-switch-account-dialog-confirm-btn"));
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

    const { getByTestId } = await render(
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

    await fireEvent.changeText(getByTestId("s02-email-input"), "analyst@finintel.vn");
    await fireEvent.changeText(getByTestId("s02-password-input"), "FinIntelSecure!2026");
    await act(async () => {
      await fireEvent.press(getByTestId("s02-submit-btn"));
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

    const { getByTestId } = await render(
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

    await fireEvent.changeText(getByTestId("s02-email-input"), "analyst@finintel.vn");
    await fireEvent.changeText(getByTestId("s02-password-input"), "FinIntelSecure!2026");
    await act(async () => {
      await fireEvent.press(getByTestId("s02-submit-btn"));
    });

    await waitFor(() => {
      expect(getByTestId("session-status").props.children).toBe("authenticated");
    });
    expect(mockSecureStore.get(AUTH_SESSION_STORAGE_KEY)?.value).toContain("token-before-signout");

    let inFlightRequest!: Promise<unknown>;
    await act(() => {
      inFlightRequest = apiRequest("/api/v3/workspace/watchlists").catch((err) => err);
    });

    await waitFor(() => {
      expect(resolveRefresh).not.toBeNull();
    });

    await act(async () => {
      await sessionRef.current?.signOut();
    });
    expect(getByTestId("session-status").props.children).toBe("guest");
    expect(mockSecureStore.has(AUTH_SESSION_STORAGE_KEY)).toBe(false);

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

      expect(await addWebGuestWatchlistTicker("DGC")).toEqual(["DGC"]);
      expect(localMap.get(GUEST_WATCHLIST_STORAGE_KEY)).toBe('["DGC"]');

      localMap.delete(GUEST_WATCHLIST_STORAGE_KEY);
      expect(await getWebGuestWatchlistTickers()).toEqual([]);
      expect(await addWebGuestWatchlistTicker("FPT")).toEqual(["FPT"]);

      localMap.set(GUEST_WATCHLIST_STORAGE_KEY, "{not-valid-json");
      expect(await getWebGuestWatchlistTickers()).toEqual([]);
      expect(localMap.has(GUEST_WATCHLIST_STORAGE_KEY)).toBe(false);

      await addWebGuestWatchlistTicker("VCB");
      localMap.set(GUEST_WATCHLIST_STORAGE_KEY, '{"ticker":"VCB"}');
      expect(await getWebGuestWatchlistTickers()).toEqual([]);
      expect(localMap.has(GUEST_WATCHLIST_STORAGE_KEY)).toBe(false);

      sessionMap.set(
        AUTH_SESSION_STORAGE_KEY,
        JSON.stringify({
          sessionToken: "stale-web-session",
          expiresAt: futureIso(72),
          maxExpiresAt: futureIso(400),
        }),
      );
      expect(await bootstrapWebTokenStorage()).toBeNull();
      expect(sessionMap.has(AUTH_SESSION_STORAGE_KEY)).toBe(false);
      expect(localMap.get("finintel_install_marker_v1")).toBe("1");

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

      sessionMap.set(AUTH_SESSION_STORAGE_KEY, "corrupt-json");
      expect(await readWebStoredSession()).toBeNull();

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

    const { getByTestId } = await render(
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
});
