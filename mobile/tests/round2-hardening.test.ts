import fs from "node:fs";
import path from "node:path";
import React from "react";
import { Text } from "react-native";
import { act, fireEvent, render, waitFor } from "@testing-library/react-native";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ConfigContext, ExpoConfig } from "expo/config";

import {
  advanceApiAuthEpoch,
  apiRequest,
  configureApiAuthHandlers,
  getPinnedSnapshotId,
  refreshAccessTokenSingleFlight,
  resetApiClientForTests,
  setPinnedSnapshotId,
} from "@/api/client";
import { sanitizeClientError } from "@/api/sanitizer";
import { buildMarketChangesQueryKey } from "@/api/queries/overview";
import { validatePasswordStrengthVi } from "@/auth/auth-validation";
import { SessionProvider, useSession } from "@/auth/session-provider";
import { resetTokenStorageForTests } from "@/auth/token-storage";
import {
  PRIVATE_QUERY_PREFIXES,
  isPublicPersistableQueryKey,
} from "@/cache/public-cache-policy";
import { resetSqlitePersisterForTests } from "@/cache/sqlite-persister";
import { DestructiveConfirmDialog } from "@/components/destructive-confirm-dialog";
import { ScrollablePillTabs } from "@/components/segmented-tabs";
import { ToastProvider } from "@/components";
import { GlobalContextProvider } from "@/context/global-context";
import { isSafeInternalPushRoute } from "@/notifications/push-route";
import { AlertsChannelsTab } from "@/screens/alerts/channels-tab";
import { RegisterScreen } from "@/screens/auth/register-screen";
import { CodeSnippetsCard } from "@/screens/developers/developers-parts";
import { Tt99MrmTabView } from "@/screens/methodology/methodology-parts";
import { OpsQaScreen } from "@/screens/ops/qa-screen";
import { RecentActivityCard } from "@/screens/profile/quota-and-activity-section";
import { ThemeProvider } from "@/theme/theme-context";
import { normalizeSearchText } from "@/utils/format-vn";
import { SAMPLE_MODEL_CARD, SAMPLE_QUALITY_SUMMARY } from "./fixtures/pro-tools-fixtures";

const MOBILE_ROOT = path.resolve(__dirname, "..");

jest.mock("expo-router", () => ({
  useRouter: () => ({
    push: jest.fn(),
    replace: jest.fn(),
    back: jest.fn(),
    canGoBack: jest.fn(() => true),
  }),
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

const mockInstallRows = new Map<string, { marker_key: string; marker_value: string; updated_at: number }>();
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
      }
      return { changes: 1, lastInsertRowId: 1 };
    }),
    getFirstAsync: jest.fn(async (sql: string, params: unknown[] = []) => {
      if (sql.includes("FROM install_state")) {
        return mockInstallRows.get(String(params[0] ?? "")) ?? null;
      }
      return null;
    }),
    getAllAsync: jest.fn(async () => []),
  })),
}));

function makeJsonResponse(status: number, body: unknown, headers: Record<string, string> = {}): Response {
  return new Response(body === undefined ? null : JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json", ...headers },
  });
}

describe("Stage E Round #2 Hardening Suite", () => {
  const originalFetch = global.fetch;

  beforeEach(() => {
    jest.clearAllMocks();
    mockSecureStore.clear();
    mockInstallRows.clear();
    mockInstallRows.set("install_marker", {
      marker_key: "install_marker",
      marker_value: "1",
      updated_at: Date.now(),
    });
    resetApiClientForTests();
    resetSqlitePersisterForTests();
    resetTokenStorageForTests();
  });

  afterEach(() => {
    global.fetch = originalFetch;
    resetApiClientForTests();
    jest.restoreAllMocks();
  });

  it("handles pre-refresh transient failure -> 401 retry + notifyAuthFailure on rejection", async () => {
    const onAuthFailure = jest.fn();
    let refreshCall = 0;

    global.fetch = jest.fn(async () => makeJsonResponse(401, { detail: "Token revoked" })) as typeof fetch;

    configureApiAuthHandlers({
      getAccessToken: () => "unexpired-but-revoked",
      shouldRefreshBeforeRequest: () => true,
      refreshAccessToken: async () => {
        refreshCall += 1;
        if (refreshCall === 1) {
          throw new TypeError("Network glitch during pre-refresh");
        }
        return null;
      },
      onAuthFailure,
    });

    await expect(apiRequest("/api/v3/workspace/watchlists")).rejects.toMatchObject({ status: 401 });
    expect(refreshCall).toBe(2);
    expect(onAuthFailure).toHaveBeenCalledTimes(1);
  });

  it("restricts 404 snapshot rollover retry to GET/HEAD and never clobbers a newer X-Snapshot-ID pin", async () => {
    // 1. POST returning 404 must NOT retry or clear pinnedSnapshotId
    setPinnedSnapshotId("snap-v1");
    let postCalls = 0;
    global.fetch = jest.fn(async () => {
      postCalls += 1;
      return makeJsonResponse(404, { detail: "Item not found" });
    }) as typeof fetch;

    await expect(
      apiRequest("/api/v3/workspace/notes", { method: "POST", body: JSON.stringify({ x: 1 }) }),
    ).rejects.toMatchObject({ status: 404 });
    expect(postCalls).toBe(1);
    expect(getPinnedSnapshotId()).toBe("snap-v1");

    // 2. GET returning 404 WITH newer X-Snapshot-ID header updates pin and retries without clobbering
    const seenPins: Array<string | null> = [];
    global.fetch = jest.fn(async (_input: RequestInfo | URL, init?: RequestInit) => {
      const pin = new Headers(init?.headers).get("X-Pin-Snapshot-ID");
      seenPins.push(pin);
      if (pin === "snap-v1") {
        return makeJsonResponse(404, { detail: "Old snapshot" }, { "X-Snapshot-ID": "snap-v2" });
      }
      return makeJsonResponse(200, { ok: true }, { "X-Snapshot-ID": "snap-v2" });
    }) as typeof fetch;

    const ok = await apiRequest<{ ok: boolean }>("/api/v1/companies/DGC/profile");
    expect(ok).toEqual({ ok: true });
    expect(seenPins).toEqual(["snap-v1", "snap-v2"]);
    expect(getPinnedSnapshotId()).toBe("snap-v2");
  });

  it("guards notifyAuthFailure with auth epoch across rapid signOut + login and respects Boolean(latestToken)", async () => {
    const onAuthFailure = jest.fn();
    let resolvePendingRefresh!: (val: string | null) => void;

    configureApiAuthHandlers({
      getAccessToken: () => "",
      refreshAccessToken: () =>
        new Promise<string | null>((resolve) => {
          resolvePendingRefresh = resolve;
        }),
      onAuthFailure,
    });

    const staleFlight = refreshAccessTokenSingleFlight("old-token");
    await Promise.resolve();
    advanceApiAuthEpoch();
    resolvePendingRefresh(null);
    await staleFlight;

    expect(onAuthFailure).not.toHaveBeenCalled();

    // Verify Boolean("") prevents resurrecting lastRefreshedToken
    resetApiClientForTests();
    let currentToken = "tok-1";
    global.fetch = jest.fn(async () => makeJsonResponse(401, { detail: "Unauthorized" })) as typeof fetch;
    configureApiAuthHandlers({
      getAccessToken: () => currentToken,
      refreshAccessToken: async () => {
        currentToken = "";
        return "tok-2";
      },
    });
    await apiRequest("/api/v3/workspace/me").catch(() => undefined);
    const outcome = await refreshAccessTokenSingleFlight("tok-2");
    expect(outcome).toBe("tok-2");
  });

  it("checks sanitizer leak regexes BEFORE /\\bnot found\\b/i", () => {
    const msg = sanitizeClientError("File /app/src/finintel/store.py not found", 500);
    expect(msg).not.toContain("/src/");
    expect(msg).toBe("Không thể tải dữ liệu từ máy chủ phân tích.");
  });

  it("preserves extra.eas.projectId and normalizes port/case in app.config.ts", () => {
    const configPath = path.join(MOBILE_ROOT, "app.config.ts");
    const factory = jest.requireActual(configPath) as {
      default: (ctx: ConfigContext) => ExpoConfig;
    };
    const prevDomain = process.env.EXPO_PUBLIC_WEB_DOMAIN;
    process.env.EXPO_PUBLIC_WEB_DOMAIN = "HTTPS://APP.FININTEL.VN:8443/companies";

    try {
      const result = factory.default({
        config: {
          name: "FinIntel Continuity",
          slug: "finintel-mobile",
          extra: {
            eas: { projectId: "eas-proj-123" },
          },
        } as ExpoConfig,
        projectRoot: MOBILE_ROOT,
        staticConfigPath: null,
        packageJsonPath: path.join(MOBILE_ROOT, "package.json"),
      });

      expect(result.extra?.eas).toEqual({ projectId: "eas-proj-123" });
      expect(result.extra?.webDomain).toBe("app.finintel.vn");
      expect(result.ios?.associatedDomains).toEqual(["applinks:app.finintel.vn"]);
    } finally {
      if (prevDomain === undefined) {
        delete process.env.EXPO_PUBLIC_WEB_DOMAIN;
      } else {
        process.env.EXPO_PUBLIC_WEB_DOMAIN = prevDomain;
      }
    }
  });

  it("clears PRIVATE_QUERY_PREFIXES on direct login() and clears local session on confirmPasswordReset()", async () => {
    const queryClient = new QueryClient();
    for (const prefix of PRIVATE_QUERY_PREFIXES) {
      queryClient.setQueryData([prefix, "stale-user-a"], { leaked: true });
    }
    queryClient.setQueryData(["overview", "public"], { total: 700 });

    global.fetch = jest.fn(async (input: RequestInfo | URL) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.endsWith("/api/v3/auth/mobile/login")) {
        return makeJsonResponse(200, {
          session_token: "new-user-b-token",
          token_type: "Bearer",
          expires_at: new Date(Date.now() + 72 * 3600_000).toISOString(),
          max_expires_at: new Date(Date.now() + 240 * 3600_000).toISOString(),
          device_label: "FinIntel iOS",
          user: {
            user_id: "user-b",
            email: "userb@finintel.vn",
            display_name: "User B",
            role: "USER",
            consents: [],
            active_sessions_count: 1,
            created_at: "2026-12-01T00:00:00Z",
          },
        });
      }
      if (url.endsWith("/api/v3/auth/password-reset/confirm")) {
        return makeJsonResponse(200, { status: "OK", message: "Reset complete" });
      }
      return makeJsonResponse(200, {});
    }) as typeof fetch;

    const sessionRef: { current: ReturnType<typeof useSession> | null } = { current: null };
    function Probe() {
      const session = useSession();
      sessionRef.current = session;
      return React.createElement(Text, { testID: "status" }, session.status);
    }

    const screen = await render(
      React.createElement(
        ThemeProvider,
        null,
        React.createElement(SessionProvider, { queryClient }, React.createElement(Probe)),
      ),
    );

    await waitFor(() => {
      expect(screen.getByTestId("status").props.children).toBe("guest");
    });

    await act(async () => {
      await sessionRef.current?.login({
        email: "userb@finintel.vn",
        password: "StrongPassword!2026",
      });
    });

    for (const prefix of PRIVATE_QUERY_PREFIXES) {
      expect(queryClient.getQueryData([prefix, "stale-user-a"])).toBeUndefined();
    }
    expect(queryClient.getQueryData(["overview", "public"])).toEqual({ total: 700 });
    expect(screen.getByTestId("status").props.children).toBe("authenticated");

    await act(async () => {
      await sessionRef.current?.confirmPasswordReset("A".repeat(43), "NewStrongPass!2026");
    });
    expect(screen.getByTestId("status").props.children).toBe("guest");
    expect(mockSecureStore.size).toBe(0);
    queryClient.clear();
  });

  it("validates push-route duplicate tab params, normalizeSearchText multi-spaces, password ×/÷ guard, and PRIVATE_QUERY_PREFIXES parity", () => {
    expect(isSafeInternalPushRoute("/companies/HPG?tab=model&tab=bad")).toBe(false);
    expect(isSafeInternalPushRoute("/companies/HPG?tab=unknown")).toBe(false);
    expect(isSafeInternalPushRoute("/companies/HPG?tab=model&tab=ratios")).toBe(true);
    expect(isSafeInternalPushRoute("/alerts?tab=channels")).toBe(true);
    expect(isSafeInternalPushRoute("/alerts?tab=model")).toBe(false);

    expect(normalizeSearchText("  Công   ty\t\nHòa   Phát  ")).toBe("cong ty hoa phat");

    expect(validatePasswordStrengthVi("1234567890×÷")).not.toBeNull();
    expect(validatePasswordStrengthVi("Abcdefghijk×")).toBeNull();

    expect(PRIVATE_QUERY_PREFIXES).toEqual([
      "auth",
      "workspace",
      "alerts",
      "private-credit",
      "b2b",
      "ops",
      "hitl",
      "quota",
      "audit",
      "forensic-agent",
    ]);
    expect(isPublicPersistableQueryKey(["hitl", "summary"])).toBe(false);
    expect(isPublicPersistableQueryKey(["audit", "my-activity"])).toBe(false);
    expect(isPublicPersistableQueryKey(["quota", "me"])).toBe(false);
    expect(isPublicPersistableQueryKey(["forensic-agent", "investigations"])).toBe(false);

    expect(buildMarketChangesQueryKey("CONSOLIDATED", "QUARTER", 10)).toEqual([
      "market-changes",
      "CONSOLIDATED",
      "QUARTER",
      10,
      "all",
    ]);
  });

  it("enforces UI/a11y polish: ScrollablePillTabs tablist role, DestructiveConfirmDialog loading lock, OpsQa lazy tabs, and VN audit outcomes", async () => {
    const pillTree = await render(
      React.createElement(
        ThemeProvider,
        null,
        React.createElement(ScrollablePillTabs, {
          testID: "pill-tabs",
          options: [
            { key: "a", label: "Tab A" },
            { key: "b", label: "Tab B" },
          ],
          value: "a",
          onChange: jest.fn(),
        }),
      ),
    );
    expect(pillTree.getByTestId("pill-tabs").props.accessibilityRole).toBe("tablist");

    const dialogTree = await render(
      React.createElement(
        ThemeProvider,
        null,
        React.createElement(DestructiveConfirmDialog, {
          testID: "confirm-dlg",
          visible: true,
          loading: true,
          title: "Xóa",
          description: "Mô tả",
          onCancel: jest.fn(),
          onConfirm: jest.fn(),
        }),
      ),
    );
    const dialogJson = dialogTree.toJSON() as { type?: string; props?: { onRequestClose?: unknown }; children?: unknown[] } | null;
    expect(dialogJson?.type).toBe("Modal");
    expect(dialogJson?.props?.onRequestClose).toBeUndefined();

    const activityTree = await render(
      React.createElement(
        ThemeProvider,
        null,
        React.createElement(
          ToastProvider,
          null,
          React.createElement(RecentActivityCard, {
            isLoading: false,
            isError: false,
            onRetry: jest.fn(),
            data: {
              total: 2,
              limit: 15,
              offset: 0,
              items: [
                {
                  audit_id: 1,
                  actor_user_id: "u1",
                  actor_subject_hash: "s1",
                  actor_role: "USER",
                  action: "AUTH_ACCOUNT_DELETE_DENIED",
                  resource_type: "auth",
                  resource_id: "u1",
                  outcome: "DENIED",
                  ip_hash: "ip1",
                  metadata_json: {},
                  created_at: "2026-12-06T00:00:00Z",
                },
                {
                  audit_id: 2,
                  actor_user_id: "u1",
                  actor_subject_hash: "s1",
                  actor_role: "USER",
                  action: "WORKSPACE_WATCHLIST_CREATE",
                  resource_type: "workspace",
                  resource_id: "w1",
                  outcome: "FAILURE",
                  ip_hash: "ip1",
                  metadata_json: {},
                  created_at: "2026-12-06T00:00:00Z",
                },
              ],
            },
          }),
        ),
      ),
    );
    expect(activityTree.getByText("Từ chối xóa tài khoản")).toBeTruthy();
    expect(activityTree.getByText("Bị từ chối")).toBeTruthy();
    expect(activityTree.getByText("Tạo danh sách theo dõi")).toBeTruthy();
    expect(activityTree.getByText("Thất bại")).toBeTruthy();

    // OpsQaScreen mounts with activeTab="queue" -> only fetches /api/v3/ops/qa-queue, NOT quarantine/hitl/audit
    const opsUrls: string[] = [];
    global.fetch = jest.fn(async (input: RequestInfo | URL) => {
      const url = typeof input === "string" ? input : input.toString();
      opsUrls.push(url);
      if (url.includes("/api/v3/ops/qa-queue")) {
        return makeJsonResponse(200, { snapshot_id: "snap-1", items: [], total: 0 });
      }
      return makeJsonResponse(200, {});
    }) as typeof fetch;

    const opsClient = new QueryClient({
      defaultOptions: { queries: { retry: false, gcTime: Infinity } },
    });
    const sessionMod = require("@/auth/session-provider") as typeof import("@/auth/session-provider");
    jest.spyOn(sessionMod, "useSession").mockReturnValue({
      status: "authenticated",
      user: {
        user_id: "ops-1",
        email: "ops@finintel.vn",
        display_name: "Ops",
        role: "INTERNAL_OPS",
        consents: [],
        active_sessions_count: 1,
        created_at: "2026-12-01T00:00:00Z",
        email_verified: true,
      },
      lockedEmail: null,
      isPrivacyShieldVisible: false,
      isLoading: false,
      isAuthenticated: true,
      login: jest.fn(),
      register: jest.fn(),
      signOut: jest.fn(),
      unlockWithBiometrics: jest.fn(),
      refreshProfile: jest.fn(),
      requestPasswordReset: jest.fn(),
      confirmPasswordReset: jest.fn(),
    });

    const opsTree = await render(
      React.createElement(
        ThemeProvider,
        null,
        React.createElement(
          GlobalContextProvider,
          null,
          React.createElement(
            QueryClientProvider,
            { client: opsClient },
            React.createElement(ToastProvider, null, React.createElement(OpsQaScreen)),
          ),
        ),
      ),
    );
    await waitFor(() => {
      expect(opsTree.getByTestId("s25-queue-empty")).toBeTruthy();
    });
    expect(opsUrls.some((u) => u.includes("/api/v3/ops/qa-queue"))).toBe(true);
    expect(opsUrls.some((u) => u.includes("/quality/quarantine"))).toBe(false);
    expect(opsUrls.some((u) => u.includes("/api/v3/hitl/summary"))).toBe(false);
    expect(opsUrls.some((u) => u.includes("/api/v3/ops/audit-logs"))).toBe(false);
    opsClient.clear();
  });

  it("verifies UX copy & safety regressions: Alerts Telegram P0 fix, Register 201+login-fail recovery, MRM drift float formatting, and public API snippets", async () => {
    // 1. RegisterScreen: 201 register + failed subsequent login shows created notice & direct login CTA without re-registering 409
    let registerCalls = 0;
    let loginCalls = 0;
    global.fetch = jest.fn(async (input: RequestInfo | URL) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.endsWith("/api/v3/auth/register")) {
        registerCalls += 1;
        return makeJsonResponse(201, {
          user_id: "u-reg-1",
          email: "moi@congty.vn",
          display_name: "Minh Quân",
          role: "USER",
          consents: [],
          active_sessions_count: 0,
          created_at: "2026-12-06T00:00:00Z",
        });
      }
      if (url.endsWith("/api/v3/auth/mobile/login")) {
        loginCalls += 1;
        return makeJsonResponse(503, { detail: "Service temporarily busy" });
      }
      return makeJsonResponse(200, {});
    }) as typeof fetch;

    const regTree = await render(
      React.createElement(
        ThemeProvider,
        null,
        React.createElement(SessionProvider, null, React.createElement(RegisterScreen)),
      ),
    );
    await fireEvent.changeText(regTree.getByTestId("s03-display-name-input"), "Minh Quân");
    await fireEvent.changeText(regTree.getByTestId("s03-email-input"), "moi@congty.vn");
    await fireEvent.changeText(regTree.getByTestId("s03-password-input"), "FinIntelSecure!2026");
    await fireEvent.press(regTree.getByTestId("s03-consent-account-core"));
    await act(async () => {
      await fireEvent.press(regTree.getByTestId("s03-submit-btn"));
    });
    await waitFor(() => {
      expect(regTree.getByTestId("s03-created-login-notice")).toBeTruthy();
      expect(regTree.getByTestId("s03-go-login-after-register-btn")).toBeTruthy();
    });
    expect(registerCalls).toBe(1);
    expect(loginCalls).toBe(1);
    // Retrying submit for the same email skips /register (no 409 loop) and retries /mobile/login
    await act(async () => {
      await fireEvent.press(regTree.getByTestId("s03-submit-btn"));
    });
    expect(registerCalls).toBe(1);
    expect(loginCalls).toBe(2);
    await regTree.unmount();

    // 2. AlertsChannelsTab P0 fix: empty telegram_chat_id with telegram_enabled=true saves cleanly with telegram_enabled=false
    const putPayloads: Array<Record<string, unknown>> = [];
    const baseSub = {
      subscription_id: "sub-p0",
      watchlist_id: null,
      event_types: ["NEW_FILING_PUBLISHED"],
      in_app_enabled: true,
      email_digest_enabled: false,
      email_frequency: "DAILY_DIGEST",
      telegram_enabled: true,
      telegram_chat_id: null as string | null,
      webhook_enabled: false,
      webhook_url: null,
      webhook_secret_configured: false,
      merton_dtd_threshold: 1.5,
      is_active: true,
      push_enabled: true,
      has_alert_consent: true,
      updated_at: "2026-12-06T00:00:00Z",
    };
    global.fetch = jest.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input.toString();
      const method = (init?.method ?? "GET").toUpperCase();
      if (url.endsWith("/api/v3/alerts/subscriptions") && method === "GET") {
        return makeJsonResponse(200, baseSub);
      }
      if (url.endsWith("/api/v3/alerts/subscriptions") && method === "PUT") {
        const body = JSON.parse(String(init?.body ?? "{}")) as Record<string, unknown>;
        putPayloads.push(body);
        return makeJsonResponse(200, { ...baseSub, ...body });
      }
      if (url.endsWith("/api/v3/alerts/devices")) {
        return makeJsonResponse(200, { devices: [] });
      }
      if (url.endsWith("/api/v3/auth/me")) {
        return makeJsonResponse(200, {
          user_id: "u1",
          email: "u1@finintel.vn",
          display_name: "U1",
          role: "USER",
          consents: [{ purpose: "ALERT_NOTIFICATIONS", policy_version: "2026.01", granted: true, active: true, recorded_at: "2026-12-01T00:00:00Z", withdrawn_at: null }],
          active_sessions_count: 1,
          created_at: "2026-12-01T00:00:00Z",
        });
      }
      return makeJsonResponse(200, {});
    }) as typeof fetch;

    const sessionMod = require("@/auth/session-provider") as typeof import("@/auth/session-provider");
    const sessionSpy = jest.spyOn(sessionMod, "useSession").mockReturnValue({
      status: "authenticated",
      user: {
        user_id: "u1",
        email: "u1@finintel.vn",
        display_name: "U1",
        role: "USER",
        consents: [{ purpose: "ALERT_NOTIFICATIONS", policy_version: "2026.01", granted: true, active: true, recorded_at: "2026-12-01T00:00:00Z", withdrawn_at: null }],
        active_sessions_count: 1,
        created_at: "2026-12-01T00:00:00Z",
        email_verified: true,
      },
      lockedEmail: null,
      isPrivacyShieldVisible: false,
      isLoading: false,
      isAuthenticated: true,
      login: jest.fn(),
      register: jest.fn(),
      signOut: jest.fn(),
      unlockWithBiometrics: jest.fn(),
      refreshProfile: jest.fn(),
      requestPasswordReset: jest.fn(),
      confirmPasswordReset: jest.fn(),
    });
    const alertsClient = new QueryClient({
      defaultOptions: { queries: { retry: false, gcTime: Infinity }, mutations: { retry: false } },
    });
    const chTree = await render(
      React.createElement(
        ThemeProvider,
        null,
        React.createElement(
          QueryClientProvider,
          { client: alertsClient },
          React.createElement(
            ToastProvider,
            null,
            React.createElement(AlertsChannelsTab, { enabled: true }),
          ),
        ),
      ),
    );
    await waitFor(() => {
      expect(chTree.getByTestId("s18-save-rules-btn")).toBeTruthy();
    });
    await act(async () => {
      await fireEvent.press(chTree.getByTestId("s18-save-rules-btn"));
    });
    await waitFor(() => {
      expect(putPayloads).toHaveLength(1);
    });
    expect(chTree.queryByTestId("s18-form-error")).toBeNull();
    expect(putPayloads[0]).toMatchObject({ telegram_enabled: false, telegram_chat_id: null });
    await chTree.unmount();
    alertsClient.clear();
    sessionSpy.mockRestore();

    // 3. Tt99MrmTabView formats DRIFT_BREACH 17-digit floats cleanly and localizes enums
    const driftModelCard = {
      ...SAMPLE_MODEL_CARD,
      tt99_mrm_gate: {
        ...SAMPLE_MODEL_CARD.tt99_mrm_gate!,
        verdict: "DRIFT_BREACH",
        max_feature_psi: 0.48392103489210347,
        max_missing_jump: 0.18234567890123456,
        summary_vi:
          "Phát hiện dịch chuyển phân bố TT200→TT99 vượt ngưỡng MRM (max PSI=0.48392103489210347, max thiếu hụt=0.18234567890123456): chặn tự động nâng cấp GA.",
      },
    };
    const mrmTree = await render(
      React.createElement(
        ThemeProvider,
        null,
        React.createElement(Tt99MrmTabView, {
          modelCard: driftModelCard,
          qualitySummary: SAMPLE_QUALITY_SUMMARY,
        }),
      ),
    );
    expect(mrmTree.getByText("Vượt ngưỡng dịch chuyển")).toBeTruthy();
    expect(mrmTree.getByText(/PSI tối đa 0,484/)).toBeTruthy();
    expect(mrmTree.getByText(/mức tăng khuyết thiếu 18,2%/)).toBeTruthy();
    expect(mrmTree.queryByText(/0\.48392103489210347/)).toBeNull();
    await mrmTree.unmount();

    // 4. CodeSnippetsCard falls back to https://api.finintel.vn instead of 127.0.0.1:8010
    const prevBase = process.env.EXPO_PUBLIC_API_BASE_URL;
    delete process.env.EXPO_PUBLIC_API_BASE_URL;
    try {
      const snipTree = await render(
        React.createElement(
          ThemeProvider,
          null,
          React.createElement(CodeSnippetsCard, { onCopy: jest.fn() }),
        ),
      );
      expect(snipTree.getByText(/https:\/\/api\.finintel\.vn\/api\/v3\/open\/companies\/DGC\/risk/)).toBeTruthy();
      expect(snipTree.queryByText(/127\.0\.0\.1/)).toBeNull();
      await snipTree.unmount();
    } finally {
      if (prevBase !== undefined) process.env.EXPO_PUBLIC_API_BASE_URL = prevBase;
    }
  });
});
