import fs from "node:fs";
import path from "node:path";
import React from "react";
import { Linking, Pressable, Text } from "react-native";
import { act, fireEvent, render, waitFor } from "@testing-library/react-native";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import * as FileSystem from "expo-file-system/legacy";
import * as SecureStore from "expo-secure-store";
import * as Sharing from "expo-sharing";

import { resetApiClientForTests, setPinnedSnapshotId } from "@/api/client";
import {
  MOBILE_CSRF_HEADER_NAME,
  MOBILE_CSRF_HEADER_VALUE,
  PIN_SNAPSHOT_HEADER_NAME,
} from "@/api/config";
import {
  ACCOUNT_AUDIT_QUERY_KEY,
  ACCOUNT_PROFILE_QUERY_KEY,
  ACCOUNT_QUOTA_QUERY_KEY,
  ACCOUNT_SESSIONS_QUERY_KEY,
} from "@/api/queries/account";
import { SessionProvider, useSession } from "@/auth/session-provider";
import {
  AUTH_SESSION_STORAGE_KEY,
  INSTALL_MARKER_KEY,
  resetTokenStorageForTests,
} from "@/auth/token-storage";
import { NetworkProvider } from "@/cache/network-context";
import { isPublicPersistableQueryKey } from "@/cache/public-cache-policy";
import { resetSqlitePersisterForTests } from "@/cache/sqlite-persister";
import { COMPLIANCE_DISCLAIMER_VI } from "@/compliance/legal";
import { ToastProvider } from "@/components";
import { GlobalContextProvider } from "@/context/global-context";
import { OverlayProvider } from "@/screens/overlays/overlay-provider";
import { PDPL_EXPORT_FILENAME } from "@/screens/profile/pdpl-export-file";
import { exportPdplJsonFile as exportWebPdplJsonFile } from "@/screens/profile/pdpl-export-file.web";
import { buildPublicWebUrl } from "@/screens/profile/profile-parts";
import { RecentActivityCard } from "@/screens/profile/quota-and-activity-section";
import { ThemeProvider } from "@/theme/theme-context";
import type { components } from "@/types/api.generated";
import ProfileRoute from "../app/profile";

type Schemas = components["schemas"];

const MOBILE_ROOT = path.resolve(__dirname, "..");

const mockRouter = {
  push: jest.fn(),
  replace: jest.fn(),
  back: jest.fn(),
  canGoBack: jest.fn(() => true),
  setParams: jest.fn(),
};

jest.mock("expo-router", () => ({
  useRouter: () => mockRouter,
  usePathname: () => "/profile",
  useLocalSearchParams: () => ({}),
}));

jest.mock("expo-constants", () => ({
  __esModule: true,
  default: { expoConfig: { extra: { webDomain: "app.finintel.vn" } } },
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

const mockSecureStore = new Map<string, string>();

jest.mock("expo-secure-store", () => ({
  AFTER_FIRST_UNLOCK_THIS_DEVICE_ONLY: 6,
  WHEN_UNLOCKED_THIS_DEVICE_ONLY: 5,
  getItemAsync: jest.fn(async (key: string) => mockSecureStore.get(key) ?? null),
  setItemAsync: jest.fn(async (key: string, value: string) => {
    mockSecureStore.set(key, value);
  }),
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

jest.mock("expo-file-system/legacy", () => ({
  documentDirectory: "file:///mock-docs/",
  cacheDirectory: "file:///mock-cache/",
  EncodingType: { UTF8: "utf8", Base64: "base64" },
  writeAsStringAsync: jest.fn(async () => undefined),
}));

jest.mock("expo-sharing", () => ({
  isAvailableAsync: jest.fn(async () => true),
  shareAsync: jest.fn(async () => undefined),
}));

type InstallRow = { marker_key: string; marker_value: string; updated_at: number };
type PublicCacheRow = { cache_key: string; payload: string; buster: string; updated_at: number };

const mockInstallRows = new Map<string, InstallRow>();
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
        mockPublicCacheRows.delete(String(params[0] ?? ""));
      } else if (sql.includes("DELETE FROM public_query_cache")) {
        mockPublicCacheRows.clear();
      }
      return { changes: 1, lastInsertRowId: 1 };
    }),
    getFirstAsync: jest.fn(async (sql: string, params: unknown[] = []) => {
      if (sql.includes("FROM install_state")) {
        return mockInstallRows.get(String(params[0] ?? "")) ?? null;
      }
      if (sql.includes("FROM public_query_cache")) {
        return mockPublicCacheRows.get(String(params[0] ?? "")) ?? null;
      }
      return null;
    }),
    getAllAsync: jest.fn(async () => []),
  })),
}));

function makeJsonResponse(data: unknown, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    headers: new Headers({ "Content-Type": "application/json" }),
    json: async () => data,
  } as unknown as Response;
}

function makeProfile(alertActive: boolean): Schemas["UserProfileResponse"] {
  return {
    user_id: "11111111-2222-3333-4444-555555555555",
    email: "researcher@finintel.vn",
    display_name: "Nguyễn Minh Anh",
    role: "RESEARCHER",
    consents: [
      {
        purpose: "ACCOUNT_CORE",
        policy_version: "2026.01",
        granted: true,
        active: true,
        recorded_at: "2026-11-01T08:00:00Z",
        withdrawn_at: null,
      },
      {
        purpose: "ALERT_NOTIFICATIONS",
        policy_version: "2026.01",
        granted: alertActive,
        active: alertActive,
        recorded_at: "2026-11-01T08:00:00Z",
        withdrawn_at: alertActive ? null : "2026-11-05T08:00:00Z",
      },
    ],
    active_sessions_count: 2,
    created_at: "2026-11-01T08:00:00Z",
    email_verified: true,
  };
}

function makeSessions(): Schemas["SessionsListResponse"] {
  return {
    sessions: [
      {
        session_id: "aaaaaaaa-1111-2222-3333-444444444444",
        created_at: "2026-12-01T09:00:00Z",
        last_seen_at: "2026-12-06T07:30:00Z",
        expires_at: "2026-12-13T07:30:00Z",
        is_current: true,
        device_label: "FinIntel Web",
      },
      {
        session_id: "bbbbbbbb-1111-2222-3333-444444444444",
        created_at: "2026-11-29T10:00:00Z",
        last_seen_at: "2026-12-05T14:20:00Z",
        expires_at: "2026-12-12T14:20:00Z",
        is_current: false,
        device_label: "iPhone · iOS",
      },
    ],
  };
}

function makeQuota(): Schemas["MyQuotaResponse"] {
  return {
    authenticated: true,
    role: "RESEARCHER",
    quota_date: "2026-12-06",
    timezone: "Asia/Ho_Chi_Minh",
    reset_at: "2026-12-07T00:00:00+07:00",
    meters: [
      {
        meter: "xlsx_export",
        used: 3,
        limit: 20,
        remaining: 17,
        unlimited: false,
        reset_at: "2026-12-07T00:00:00+07:00",
      },
      {
        meter: "api_call",
        used: 42,
        limit: 500,
        remaining: 458,
        unlimited: false,
        reset_at: "2026-12-07T00:00:00+07:00",
      },
    ],
  };
}

function makeActivity(count = 1): Schemas["AuditLogsPageResponse"] {
  return {
    total: count,
    limit: 15,
    offset: 0,
    items: Array.from({ length: count }, (_, idx) => ({
      audit_id: 901 + idx,
      actor_user_id: "11111111-2222-3333-4444-555555555555",
      actor_subject_hash: "sub-hash-1",
      actor_role: "RESEARCHER",
      action: "AUTH_MOBILE_LOGIN",
      resource_type: "session",
      resource_id: "aaaaaaaa-1111-2222-3333-444444444444",
      outcome: "SUCCESS",
      ip_hash: "ip-hash-1",
      metadata_json: {},
      created_at: "2026-12-06T07:30:00Z",
    })),
  };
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

function SessionStatusProbe(): React.ReactElement {
  const session = useSession();
  return (
    <>
      <Text testID="session-status-probe">{session.status}</Text>
      {session.status === "locked" ? (
        <Pressable
          testID="test-unlock-session-btn"
          onPress={() => {
            void session.unlockWithBiometrics();
          }}
        />
      ) : null}
    </>
  );
}

async function unlockIfSeeded(screen: Awaited<ReturnType<typeof render>>) {
  await waitFor(() => {
    expect(screen.getByTestId("test-unlock-session-btn")).toBeTruthy();
  });
  await act(async () => {
    await fireEvent.press(screen.getByTestId("test-unlock-session-btn"));
  });
}

async function renderProfileWithRealSession(queryClient = createTestQueryClient()) {
  return {
    queryClient,
    ...await render(
      <ThemeProvider initialPreference="light">
        <GlobalContextProvider>
          <NetworkProvider>
            <QueryClientProvider client={queryClient}>
              <SessionProvider queryClient={queryClient}>
                <ToastProvider>
                  <OverlayProvider>
                    <SessionStatusProbe />
                    <ProfileRoute />
                  </OverlayProvider>
                </ToastProvider>
              </SessionProvider>
            </QueryClientProvider>
          </NetworkProvider>
        </GlobalContextProvider>
      </ThemeProvider>,
    ),
  };
}

function seedAuthenticatedSessionStorage(profile: Schemas["UserProfileResponse"]): void {
  mockInstallRows.set(INSTALL_MARKER_KEY, {
    marker_key: INSTALL_MARKER_KEY,
    marker_value: "1",
    updated_at: Date.now(),
  });
  const futureIso = new Date(Date.now() + 5 * 86_400_000).toISOString();
  const maxIso = new Date(Date.now() + 25 * 86_400_000).toISOString();
  mockSecureStore.set(
    AUTH_SESSION_STORAGE_KEY,
    JSON.stringify({
      sessionToken: "valid-mobile-session-token-999",
      expiresAt: futureIso,
      maxExpiresAt: maxIso,
      userSummary: {
        user_id: profile.user_id,
        email: profile.email,
        display_name: profile.display_name,
        role: profile.role,
      },
    }),
  );
}

describe("Plan 3 Task 8: S24 Profile, Quota, Sessions, PDPL JSON Export & X-Confirm-Password Deletion", () => {
  beforeEach(() => {
    resetApiClientForTests();
    resetTokenStorageForTests();
    resetSqlitePersisterForTests();
    mockSecureStore.clear();
    mockInstallRows.clear();
    mockPublicCacheRows.clear();
    jest.clearAllMocks();
  });

  afterEach(() => {
    for (const client of activeClients.splice(0, activeClients.length)) {
      client.clear();
    }
    jest.restoreAllMocks();
  });

  it("denies persistence for all private account, quota, and audit query keys", () => {
    expect(isPublicPersistableQueryKey(ACCOUNT_PROFILE_QUERY_KEY)).toBe(false);
    expect(isPublicPersistableQueryKey(ACCOUNT_SESSIONS_QUERY_KEY)).toBe(false);
    expect(isPublicPersistableQueryKey(ACCOUNT_QUOTA_QUERY_KEY)).toBe(false);
    expect(isPublicPersistableQueryKey(ACCOUNT_AUDIT_QUERY_KEY)).toBe(false);
    expect(isPublicPersistableQueryKey(["auth", "me"])).toBe(false);
  });

  it("renders Guest Sign-In CTA without firing authenticated /api/v3/ requests and opens legal links", async () => {
    process.env.EXPO_PUBLIC_WEB_DOMAIN = "https://portal.finintel.vn";
    const openUrlSpy = jest.spyOn(Linking, "openURL").mockResolvedValue(undefined as never);
    const fetchSpy = jest.fn();
    global.fetch = fetchSpy as unknown as typeof fetch;

    const screen = await renderProfileWithRealSession();

    await waitFor(() => {
      expect(screen.getByTestId("s24-guest-card")).toBeTruthy();
    });

    expect(screen.getByTestId("legal-footer")).toBeTruthy();
    expect(screen.getByText(COMPLIANCE_DISCLAIMER_VI)).toBeTruthy();
    expect(fetchSpy).not.toHaveBeenCalled();

    await fireEvent.press(screen.getByTestId("s24-guest-login-btn"));
    expect(mockRouter.push).toHaveBeenCalledWith("/(auth)/login");

    await fireEvent.press(screen.getByTestId("s24-link-privacy"));
    await fireEvent.press(screen.getByTestId("s24-link-account-deletion"));

    expect(openUrlSpy).toHaveBeenCalledWith("https://portal.finintel.vn/privacy");
    expect(openUrlSpy).toHaveBeenCalledWith("https://portal.finintel.vn/account-deletion");
    delete process.env.EXPO_PUBLIC_WEB_DOMAIN;
  });

  it("displays quota, sessions with device_label, toggles ALERT_NOTIFICATIONS consent, and revokes remote session", async () => {
    let profile = makeProfile(false);
    let sessions = makeSessions();
    seedAuthenticatedSessionStorage(profile);
    setPinnedSnapshotId("snap-should-not-pin-v3");

    const calls: Array<{ url: string; method: string; body?: string; headers: Headers }> = [];

    global.fetch = jest.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input.toString();
      const method = (init?.method ?? "GET").toUpperCase();
      const headers = new Headers(init?.headers);
      calls.push({
        url,
        method,
        body: typeof init?.body === "string" ? init.body : undefined,
        headers,
      });

      if (url.endsWith("/api/v3/auth/me") && method === "GET") {
        return Promise.resolve(makeJsonResponse(profile));
      }
      if (url.endsWith("/api/v3/auth/me") && method === "PATCH") {
        const parsed = JSON.parse(String(init?.body ?? "{}")) as {
          consents?: Record<string, boolean>;
        };
        if (parsed.consents && "ALERT_NOTIFICATIONS" in parsed.consents) {
          profile = makeProfile(Boolean(parsed.consents.ALERT_NOTIFICATIONS));
        }
        return Promise.resolve(makeJsonResponse(profile));
      }
      if (url.endsWith("/api/v3/quota/me")) {
        return Promise.resolve(makeJsonResponse(makeQuota()));
      }
      if (url.includes("/api/v3/audit/my-activity")) {
        return Promise.resolve(makeJsonResponse(makeActivity()));
      }
      if (url.endsWith("/api/v3/auth/sessions") && method === "GET") {
        return Promise.resolve(makeJsonResponse(sessions));
      }
      if (url.includes("/api/v3/auth/sessions/bbbbbbbb") && method === "DELETE") {
        sessions = {
          sessions: sessions.sessions.filter(
            (s) => s.session_id !== "bbbbbbbb-1111-2222-3333-444444444444",
          ),
        };
        return Promise.resolve(
          makeJsonResponse({ status: "OK", message: "Đã thu hồi phiên." }),
        );
      }
      return Promise.resolve(makeJsonResponse({ detail: "Not mocked" }, 500));
    }) as unknown as typeof fetch;

    const screen = await renderProfileWithRealSession();
    await unlockIfSeeded(screen);

    await waitFor(() => {
      expect(screen.getByText("iPhone · iOS")).toBeTruthy();
      expect(screen.getByText("3/20")).toBeTruthy();
      expect(screen.getByText("42/500")).toBeTruthy();
      expect(screen.getByTestId("s24-consent-account-core-badge")).toBeTruthy();
    });

    // Verify snapshot pinning is skipped on all /api/v3/* calls
    for (const call of calls) {
      expect(call.headers.has(PIN_SNAPSHOT_HEADER_NAME)).toBe(false);
      expect(call.headers.get(MOBILE_CSRF_HEADER_NAME)).toBe(MOBILE_CSRF_HEADER_VALUE);
    }

    // Toggle ALERT_NOTIFICATIONS consent -> PATCH /api/v3/auth/me
    await fireEvent(screen.getByTestId("s24-consent-alert-switch"), "valueChange", true);
    await waitFor(() => {
      const patchCall = calls.find((c) => c.url.endsWith("/api/v3/auth/me") && c.method === "PATCH");
      expect(patchCall).toBeTruthy();
      expect(JSON.parse(patchCall!.body ?? "{}")).toEqual({
        consents: { ALERT_NOTIFICATIONS: true },
      });
    });

    // Revoke remote iPhone · iOS session -> gated behind 2-step DestructiveConfirmDialog
    await act(async () => {
      await fireEvent.press(
        screen.getByTestId("s24-revoke-session-bbbbbbbb-1111-2222-3333-444444444444"),
      );
    });
    expect(screen.getByTestId("s24-revoke-session-dialog")).toBeTruthy();
    expect(
      calls.some(
        (c) =>
          c.method === "DELETE" &&
          c.url.endsWith("/api/v3/auth/sessions/bbbbbbbb-1111-2222-3333-444444444444"),
      ),
    ).toBe(false);

    await fireEvent.press(screen.getByTestId("s24-revoke-session-dialog-step1-btn"));
    await act(async () => {
      await fireEvent.press(screen.getByTestId("s24-revoke-session-dialog-confirm-btn"));
    });
    await waitFor(() => {
      expect(
        calls.some(
          (c) =>
            c.method === "DELETE" &&
            c.url.endsWith("/api/v3/auth/sessions/bbbbbbbb-1111-2222-3333-444444444444"),
        ),
      ).toBe(true);
      expect(screen.queryByText("iPhone · iOS")).toBeNull();
    });
  });

  it("exports PDPL JSON via native FileSystem + Sharing.shareAsync, handles 429 toast, and supports Web Blob download", async () => {
    const profile = makeProfile(true);
    seedAuthenticatedSessionStorage(profile);

    let exportAttempts = 0;
    const exportPayload = {
      user: { email: profile.email, display_name: profile.display_name },
      consents: profile.consents,
    };

    global.fetch = jest.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input.toString();
      const method = (init?.method ?? "GET").toUpperCase();
      if (url.endsWith("/api/v3/auth/me") && method === "GET") {
        return Promise.resolve(makeJsonResponse(profile));
      }
      if (url.endsWith("/api/v3/quota/me")) {
        return Promise.resolve(makeJsonResponse(makeQuota()));
      }
      if (url.includes("/api/v3/audit/my-activity")) {
        return Promise.resolve(makeJsonResponse(makeActivity()));
      }
      if (url.endsWith("/api/v3/auth/sessions")) {
        return Promise.resolve(makeJsonResponse(makeSessions()));
      }
      if (url.endsWith("/api/v3/auth/me/export")) {
        exportAttempts += 1;
        if (exportAttempts === 1) {
          return Promise.resolve(makeJsonResponse(exportPayload, 200));
        }
        return Promise.resolve(
          makeJsonResponse(
            {
              detail:
                "Bạn đã vượt quá giới hạn xuất dữ liệu cá nhân (tối đa 5 lần/giờ). Vui lòng thử lại sau 1800 giây.",
            },
            429,
          ),
        );
      }
      return Promise.resolve(makeJsonResponse({}, 200));
    }) as unknown as typeof fetch;

    const screen = await renderProfileWithRealSession();
    await unlockIfSeeded(screen);

    await waitFor(() => {
      expect(screen.getByTestId("s24-pdpl-export-btn")).toBeTruthy();
    });

    // 1) Successful export writes finintel-personal-data-export.json & calls Sharing.shareAsync
    await fireEvent.press(screen.getByTestId("s24-pdpl-export-btn"));

    await waitFor(() => {
      expect(FileSystem.writeAsStringAsync).toHaveBeenCalledWith(
        `file:///mock-docs/${PDPL_EXPORT_FILENAME}`,
        JSON.stringify(exportPayload, null, 2),
        expect.any(Object),
      );
      expect(Sharing.shareAsync).toHaveBeenCalledWith(
        `file:///mock-docs/${PDPL_EXPORT_FILENAME}`,
        expect.objectContaining({ mimeType: "application/json" }),
      );
    });

    // 2) Second export hits 429 rate limit -> renders clean Vietnamese toast
    await fireEvent.press(screen.getByTestId("s24-pdpl-export-btn"));

    await waitFor(() => {
      expect(screen.getByTestId("toast-snackbar")).toBeTruthy();
      expect(screen.getByText(/vượt quá giới hạn xuất dữ liệu cá nhân/i)).toBeTruthy();
    });

    // 3) Web Blob adapter triggers <a download="finintel-personal-data-export.json"> and revokes object URL
    const originalDoc = globalThis.document;
    const originalCreateUrl = URL.createObjectURL;
    const originalRevokeUrl = URL.revokeObjectURL;
    const anchor = {
      href: "",
      download: "",
      style: { display: "" },
      click: jest.fn(),
      remove: jest.fn(),
    };
    const createObjectUrlMock = jest.fn(() => "blob:finintel-pdpl-json");
    const revokeObjectUrlMock = jest.fn();
    URL.createObjectURL = createObjectUrlMock;
    URL.revokeObjectURL = revokeObjectUrlMock;
    Object.defineProperty(globalThis, "document", {
      configurable: true,
      value: {
        body: { appendChild: jest.fn() },
        createElement: jest.fn(() => anchor),
      },
    });

    try {
      jest.useFakeTimers();
      const webOutcome = await exportWebPdplJsonFile(exportPayload);
      expect(webOutcome).toEqual({
        status: "downloaded",
        filename: PDPL_EXPORT_FILENAME,
      });
      expect(createObjectUrlMock).toHaveBeenCalledTimes(1);
      expect(anchor.download).toBe(PDPL_EXPORT_FILENAME);
      expect(anchor.click).toHaveBeenCalledTimes(1);
      expect(revokeObjectUrlMock).not.toHaveBeenCalled();
      jest.advanceTimersByTime(1000);
      expect(revokeObjectUrlMock).toHaveBeenCalledWith("blob:finintel-pdpl-json");
    } finally {
      jest.useRealTimers();
      URL.createObjectURL = originalCreateUrl;
      URL.revokeObjectURL = originalRevokeUrl;
      Object.defineProperty(globalThis, "document", {
        configurable: true,
        value: originalDoc,
      });
    }
  });

  it("executes 2-step Account Deletion with X-Confirm-Password & undefined body, wipes SecureStore + query cache, and resets to Guest S05", async () => {
    const profile = makeProfile(true);
    seedAuthenticatedSessionStorage(profile);
    mockPublicCacheRows.set("finintel_public_query_cache_v1", {
      cache_key: "finintel_public_query_cache_v1",
      payload: JSON.stringify({ cached: true }),
      buster: "snap-1",
      updated_at: Date.now(),
    });

    const queryClient = createTestQueryClient();
    queryClient.setQueryData(["overview", "market"], { ok: true });

    let deleteCall:
      | {
          method: string;
          body: unknown;
          headers: Headers;
        }
      | undefined;
    let logoutCalled = false;

    global.fetch = jest.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input.toString();
      const method = (init?.method ?? "GET").toUpperCase();
      const headers = new Headers(init?.headers);

      if (url.endsWith("/api/v3/auth/mobile/logout")) {
        logoutCalled = true;
      }
      if (url.endsWith("/api/v3/auth/me") && method === "GET") {
        return Promise.resolve(makeJsonResponse(profile));
      }
      if (url.endsWith("/api/v3/quota/me")) {
        return Promise.resolve(makeJsonResponse(makeQuota()));
      }
      if (url.includes("/api/v3/audit/my-activity")) {
        return Promise.resolve(makeJsonResponse(makeActivity()));
      }
      if (url.endsWith("/api/v3/auth/sessions")) {
        return Promise.resolve(makeJsonResponse(makeSessions()));
      }
      if (url.endsWith("/api/v3/auth/me") && method === "DELETE") {
        if (headers.get("X-Confirm-Password") !== "MatKhauManh!2026") {
          return Promise.resolve(
            makeJsonResponse(
              { detail: "Cần xác thực lại mật khẩu chính xác để xóa tài khoản." },
              401,
            ),
          );
        }
        deleteCall = {
          method,
          body: init?.body,
          headers,
        };
        return Promise.resolve(
          makeJsonResponse({
            request_id: "del-req-001",
            status: "COMPLETED",
            sla_days: 0,
            anonymized_audit_logs: true,
            completed_at: "2026-12-06T08:00:00Z",
            legal_basis: "Nghị định 13/2023 & Luật 91/2025/QH15",
          }),
        );
      }
      return Promise.resolve(makeJsonResponse({}, 200));
    }) as unknown as typeof fetch;

    const screen = await renderProfileWithRealSession(queryClient);
    await unlockIfSeeded(screen);

    await waitFor(() => {
      expect(screen.getByTestId("session-status-probe").props.children).toBe("authenticated");
      expect(screen.getByTestId("s24-delete-account-btn")).toBeTruthy();
    });

    // Wrong password on DELETE /api/v3/auth/me -> 401 inline error, NO token refresh, session stays authenticated
    await act(async () => {
      await fireEvent.press(screen.getByTestId("s24-delete-account-btn"));
    });
    expect(screen.getByTestId("s24-delete-dialog")).toBeTruthy();

    await fireEvent.press(screen.getByTestId("s24-delete-dialog-step1-btn"));
    await fireEvent.changeText(
      screen.getByTestId("s24-delete-dialog-password-input"),
      "WrongPass!2026",
    );
    await act(async () => {
      await fireEvent.press(screen.getByTestId("s24-delete-dialog-confirm-btn"));
    });

    await waitFor(() => {
      expect(
        screen.getByText("Cần xác thực lại mật khẩu chính xác để xóa tài khoản."),
      ).toBeTruthy();
    });
    expect(screen.getByTestId("session-status-probe").props.children).toBe("authenticated");

    // Correct password -> DELETE /api/v3/auth/me succeeds and wipes session
    await fireEvent.changeText(
      screen.getByTestId("s24-delete-dialog-password-input"),
      "MatKhauManh!2026",
    );
    await act(async () => {
      await fireEvent.press(screen.getByTestId("s24-delete-dialog-confirm-btn"));
    });

    await waitFor(() => {
      expect(deleteCall).toBeDefined();
      expect(screen.getByTestId("session-status-probe").props.children).toBe("guest");
    });

    // Strict verification: X-Confirm-Password header, undefined body, no Content-Type, no X-Pin-Snapshot-ID
    expect(deleteCall!.method).toBe("DELETE");
    expect(deleteCall!.body).toBeUndefined();
    expect(deleteCall!.headers.get("X-Confirm-Password")).toBe("MatKhauManh!2026");
    expect(deleteCall!.headers.has("Content-Type")).toBe(false);
    expect(deleteCall!.headers.has(PIN_SNAPSHOT_HEADER_NAME)).toBe(false);

    // Verify SecureStore wiped, TanStack query cache wiped, persisted cache wiped, no extra logout call, routed to /(tabs)
    expect(SecureStore.deleteItemAsync).toHaveBeenCalledWith(
      AUTH_SESSION_STORAGE_KEY,
      expect.any(Object),
    );
    expect(mockSecureStore.has(AUTH_SESSION_STORAGE_KEY)).toBe(false);
    expect(queryClient.getQueryData(["overview", "market"])).toBeUndefined();
    expect(mockPublicCacheRows.size).toBe(0);
    expect(logoutCalled).toBe(false);
    expect(mockRouter.replace).toHaveBeenCalledWith("/(tabs)");
  });

  it("changes password, toggles full activity log (>8 items), supports single-device sign-out, and logs out all devices cleanly", async () => {
    const profile = makeProfile(true);
    seedAuthenticatedSessionStorage(profile);

    let passwordChangePayload: unknown = null;
    let logoutAllCalled = false;
    let singleLogoutCalled = false;

    global.fetch = jest.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input.toString();
      const method = (init?.method ?? "GET").toUpperCase();

      if (url.endsWith("/api/v3/auth/me") && method === "GET") return Promise.resolve(makeJsonResponse(profile));
      if (url.endsWith("/api/v3/quota/me")) return Promise.resolve(makeJsonResponse(makeQuota()));
      if (url.includes("/api/v3/audit/my-activity")) return Promise.resolve(makeJsonResponse(makeActivity(10)));
      if (url.endsWith("/api/v3/auth/sessions")) return Promise.resolve(makeJsonResponse(makeSessions()));
      if (url.endsWith("/api/v3/auth/password-change") && method === "POST") {
        passwordChangePayload = JSON.parse(String(init?.body ?? "{}"));
        return Promise.resolve(makeJsonResponse({ status: "OK", message: "Đổi mật khẩu thành công." }));
      }
      if (url.endsWith("/api/v3/auth/mobile/logout") && method === "POST") {
        singleLogoutCalled = true;
        return Promise.resolve(makeJsonResponse({ status: "OK", message: "Đã đăng xuất." }));
      }
      if (url.endsWith("/api/v3/auth/logout-all") && method === "POST") {
        logoutAllCalled = true;
        return Promise.resolve(makeJsonResponse({ status: "OK", message: "Đã thu hồi 2 phiên đăng nhập." }));
      }
      return Promise.resolve(makeJsonResponse({}, 200));
    }) as unknown as typeof fetch;

    const screen = await renderProfileWithRealSession();
    await unlockIfSeeded(screen);

    await waitFor(() => {
      expect(screen.getByTestId("s24-change-password-btn")).toBeTruthy();
      expect(screen.getByTestId("s24-logout-all-btn")).toBeTruthy();
      expect(screen.getByTestId("s24-signout-device-btn")).toBeTruthy();
      expect(screen.getByTestId("s24-activity-toggle-all")).toBeTruthy();
    });

    // Activity log shows first 8 items initially, then reveals items 9-10 on toggle
    expect(screen.queryByTestId("s24-activity-row-910")).toBeNull();
    await fireEvent.press(screen.getByTestId("s24-activity-toggle-all"));
    expect(screen.getByTestId("s24-activity-row-910")).toBeTruthy();

    await fireEvent.changeText(screen.getByTestId("s24-current-password-input"), "OldPass!2026");
    await fireEvent.changeText(screen.getByTestId("s24-new-password-input"), "NewStrongPass!2026");
    await fireEvent.changeText(screen.getByTestId("s24-confirm-new-password-input"), "NewStrongPass!2026");
    await act(async () => {
      await fireEvent.press(screen.getByTestId("s24-change-password-btn"));
    });
    await waitFor(() => {
      expect(passwordChangePayload).toEqual({ current_password: "OldPass!2026", new_password: "NewStrongPass!2026" });
    });

    // Logout all devices -> gated behind 2-step DestructiveConfirmDialog
    await act(async () => {
      await fireEvent.press(screen.getByTestId("s24-logout-all-btn"));
    });
    expect(screen.getByTestId("s24-logout-all-dialog")).toBeTruthy();
    expect(logoutAllCalled).toBe(false);
    await fireEvent.press(screen.getByTestId("s24-logout-all-dialog-step1-btn"));
    await act(async () => {
      await fireEvent.press(screen.getByTestId("s24-logout-all-dialog-confirm-btn"));
    });
    await waitFor(() => {
      expect(logoutAllCalled).toBe(true);
      expect(screen.getByTestId("session-status-probe").props.children).toBe("guest");
    });
    expect(mockRouter.replace).toHaveBeenCalledWith("/(tabs)");

    // Single-device sign out ("Đăng xuất thiết bị này") in Identity card
    await screen.unmount();
    seedAuthenticatedSessionStorage(profile);
    const singleScreen = await renderProfileWithRealSession();
    await unlockIfSeeded(singleScreen);
    await waitFor(() => {
      expect(singleScreen.getByTestId("s24-signout-device-btn")).toBeTruthy();
    });
    await act(async () => {
      await fireEvent.press(singleScreen.getByTestId("s24-signout-device-btn"));
    });
    await waitFor(() => {
      expect(singleLogoutCalled).toBe(true);
      expect(singleScreen.getByTestId("session-status-probe").props.children).toBe("guest");
    });
  });

  it("keeps S24 profile modules free of hardcoded hex colors, suppressions, and over-limit LOC", () => {
    const profileFiles = [
      path.join(MOBILE_ROOT, "src/api/queries/account.ts"),
      path.join(MOBILE_ROOT, "src/screens/profile/pdpl-export-file.ts"),
      path.join(MOBILE_ROOT, "src/screens/profile/pdpl-export-file.web.ts"),
      path.join(MOBILE_ROOT, "src/screens/profile/profile-parts.tsx"),
      path.join(MOBILE_ROOT, "src/screens/profile/quota-and-activity-section.tsx"),
      path.join(MOBILE_ROOT, "src/screens/profile/security-and-pdpl-section.tsx"),
      path.join(MOBILE_ROOT, "src/screens/profile/index.tsx"),
      path.join(MOBILE_ROOT, "app/profile.tsx"),
    ];
    const suppressionRe = new RegExp(
      "@" + "ts-ignore|@" + "ts-expect-error|eslint-" + "disable",
    );
    for (const filePath of profileFiles) {
      const content = fs.readFileSync(filePath, "utf-8");
      expect(content.split(/\r?\n/).length).toBeLessThanOrEqual(1000);
      expect(content).not.toMatch(/#[0-9a-fA-F]{3,8}\b/);
      expect(content).not.toMatch(suppressionRe);
    }
  });

  it("normalizes EXPO_PUBLIC_WEB_DOMAIN subpaths/localhost schemes and supports optional static .html suffix for legal links (D13)", () => {
    const prevDomain = process.env.EXPO_PUBLIC_WEB_DOMAIN;
    const prevSuffix = process.env.EXPO_PUBLIC_LEGAL_PATH_SUFFIX;
    try {
      process.env.EXPO_PUBLIC_WEB_DOMAIN = "https://selfhosted.finintel.vn/dashboard/?ref=app";
      delete process.env.EXPO_PUBLIC_LEGAL_PATH_SUFFIX;
      expect(buildPublicWebUrl("/privacy")).toBe("https://selfhosted.finintel.vn/privacy");

      process.env.EXPO_PUBLIC_WEB_DOMAIN = "localhost:3000";
      expect(buildPublicWebUrl("/account-deletion")).toBe("http://localhost:3000/account-deletion");

      process.env.EXPO_PUBLIC_WEB_DOMAIN = "https://static.finintel.vn";
      process.env.EXPO_PUBLIC_LEGAL_PATH_SUFFIX = ".html";
      expect(buildPublicWebUrl("/privacy")).toBe("https://static.finintel.vn/privacy.html");
    } finally {
      if (prevDomain === undefined) {
        delete process.env.EXPO_PUBLIC_WEB_DOMAIN;
      } else {
        process.env.EXPO_PUBLIC_WEB_DOMAIN = prevDomain;
      }
      if (prevSuffix === undefined) {
        delete process.env.EXPO_PUBLIC_LEGAL_PATH_SUFFIX;
      } else {
        process.env.EXPO_PUBLIC_LEGAL_PATH_SUFFIX = prevSuffix;
      }
    }
  });

  it("renders unified Vietnamese labels for API_KEY_*, AGENT_*, OPS_*, and ALERT_PUSH_DEVICE_DETACHED in RecentActivityCard (D16)", async () => {
    const screen = await render(
      <ThemeProvider initialPreference="light">
        <ToastProvider>
          <RecentActivityCard
            isLoading={false}
            isError={false}
            onRetry={() => undefined}
            data={{
              total: 4,
              limit: 20,
              offset: 0,
              items: [
                {
                  audit_id: 101,
                  actor_user_id: "u1",
                  actor_subject_hash: "subj-1",
                  actor_role: "RESEARCHER",
                  action: "API_KEY_CREATED",
                  resource_type: "api_key",
                  resource_id: "k1",
                  outcome: "SUCCESS",
                  ip_hash: "ip-1",
                  created_at: "2026-12-09T06:00:00Z",
                  metadata_json: {},
                },
                {
                  audit_id: 102,
                  actor_user_id: "u1",
                  actor_subject_hash: "subj-1",
                  actor_role: "RESEARCHER",
                  action: "AGENT_INVESTIGATION_CREATED",
                  resource_type: "forensic_run",
                  resource_id: "r1",
                  outcome: "SUCCESS",
                  ip_hash: "ip-1",
                  created_at: "2026-12-09T06:01:00Z",
                  metadata_json: {},
                },
                {
                  audit_id: 103,
                  actor_user_id: "u1",
                  actor_subject_hash: "subj-1",
                  actor_role: "USER",
                  action: "ALERT_PUSH_DEVICE_DETACHED",
                  resource_type: "alert_push_device",
                  resource_id: "d1",
                  outcome: "SUCCESS",
                  ip_hash: "ip-1",
                  created_at: "2026-12-09T06:02:00Z",
                  metadata_json: {},
                },
                {
                  audit_id: 104,
                  actor_user_id: "u1",
                  actor_subject_hash: "subj-1",
                  actor_role: "INTERNAL_OPS",
                  action: "OPS_QA_TICKET_ASSIGNED",
                  resource_type: "ops_quarantine_ticket",
                  resource_id: "t1",
                  outcome: "SUCCESS",
                  ip_hash: "ip-1",
                  created_at: "2026-12-09T06:03:00Z",
                  metadata_json: {},
                },
              ],
            }}
          />
        </ToastProvider>
      </ThemeProvider>,
    );

    expect(screen.queryByText("Thao tác tài khoản")).toBeNull();
  });
});
