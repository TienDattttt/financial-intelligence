import fs from "node:fs";
import path from "node:path";
import React from "react";
import { Text } from "react-native";
import { act, fireEvent, render, waitFor, within } from "@testing-library/react-native";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import * as DocumentPicker from "expo-document-picker";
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
  WATCHLISTS_QUERY_KEY,
  SAVED_SCREENS_QUERY_KEY,
  buildNotesQueryKey,
  buildScreenerHrefFromSavedScreen,
  summarizeSavedScreenFilters,
} from "@/api/queries/workspace";
import { SessionProvider } from "@/auth/session-provider";
import {
  AUTH_SESSION_STORAGE_KEY,
  resetTokenStorageForTests,
} from "@/auth/token-storage";
import {
  parseWatchlistImportJson,
} from "@/cache/guest-watchlist-core";
import {
  getGuestWatchlistTickers,
  importGuestWatchlistTickers,
  resetGuestWatchlistStoreForTests,
} from "@/cache/guest-watchlist-store";
import { NetworkProvider } from "@/cache/network-context";
import { isPublicPersistableQueryKey } from "@/cache/public-cache-policy";
import { COMPLIANCE_DISCLAIMER_VI } from "@/compliance/legal";
import { ToastProvider } from "@/components";
import { GlobalContextProvider } from "@/context/global-context";
import { OverlayProvider } from "@/screens/overlays/overlay-provider";
import { MoreScreen } from "@/screens/more";
import { WatchlistScreen } from "@/screens/watchlist";
import { ThemeProvider, useTheme } from "@/theme/theme-context";
import { DARK_COLORS, LIGHT_COLORS } from "@/theme/tokens.generated";
import type { components } from "@/types/api.generated";
import MoreTabRoute from "../app/(tabs)/more";
import WatchlistTabRoute from "../app/(tabs)/watchlist";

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
  usePathname: () => "/(tabs)/watchlist",
  useLocalSearchParams: () => ({}),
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
  readAsStringAsync: jest.fn(async () => '["DGC", "MWG"]'),
}));

jest.mock("expo-document-picker", () => ({
  getDocumentAsync: jest.fn(async () => ({ canceled: true, assets: null })),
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
type GuestRow = { ticker: string; added_at: number };

const mockInstallRows = new Map<string, InstallRow>();
const mockGuestRows = new Map<string, GuestRow>();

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
      }
      return { changes: 1, lastInsertRowId: 1 };
    }),
    getAllAsync: jest.fn(async (sql: string) => {
      if (sql.includes("FROM guest_watchlist")) {
        return Array.from(mockGuestRows.values()).sort((a, b) => a.added_at - b.added_at);
      }
      return [];
    }),
    getFirstAsync: jest.fn(async (sql: string, params: unknown[] = []) => {
      if (sql.includes("FROM install_state")) {
        return mockInstallRows.get(String(params[0] ?? "")) ?? null;
      }
      return null;
    }),
  })),
}));

function makeJsonResponse(
  data: unknown,
  status = 200,
  headers: Record<string, string> = {},
): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    headers: new Headers({
      "Content-Type": "application/json",
      ...headers,
    }),
    json: async () => data,
  } as unknown as Response;
}

function makeUserProfile(
  role: Schemas["UserRole"] = "USER",
  email = "analyst@finintel.vn",
): Schemas["UserProfileResponse"] {
  return {
    user_id: "11111111-1111-4111-8111-111111111111",
    email,
    display_name: role === "INTERNAL_OPS" ? "Quản trị Ops" : "Nhà phân tích",
    role,
    consents: [
      {
        purpose: "ACCOUNT_CORE",
        policy_version: "2026.01",
        granted: true,
        active: true,
        recorded_at: "2026-04-01T00:00:00Z",
        withdrawn_at: null,
      },
    ],
    active_sessions_count: 1,
    created_at: "2026-04-01T00:00:00Z",
    email_verified: true,
  };
}

function seedAuthenticatedSession(role: Schemas["UserRole"] = "USER"): void {
  const futureExp = new Date(Date.now() + 7 * 86_400_000).toISOString();
  const futureMax = new Date(Date.now() + 28 * 86_400_000).toISOString();
  mockInstallRows.set("install_marker", {
    marker_key: "install_marker",
    marker_value: "install-test-1",
    updated_at: Date.now(),
  });
  mockSecureStore.set(
    AUTH_SESSION_STORAGE_KEY,
    JSON.stringify({
      sessionToken: `tok-${role.toLowerCase()}`,
      expiresAt: futureExp,
      maxExpiresAt: futureMax,
      userSummary: {
        user_id: "11111111-1111-4111-8111-111111111111",
        email: "analyst@finintel.vn",
        display_name: role === "INTERNAL_OPS" ? "Quản trị Ops" : "Nhà phân tích",
        role,
      },
    }),
  );
}

const SAMPLE_WATCHLIST_DEFAULT: Schemas["WatchlistResponseItem"] = {
  watchlist_id: "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa1",
  name: "Danh mục Chính",
  is_default: true,
  items: ["VNM", "FPT"],
  created_at: "2026-04-01T08:00:00Z",
  updated_at: "2026-04-02T08:00:00Z",
};

const SAMPLE_WATCHLIST_BANK: Schemas["WatchlistResponseItem"] = {
  watchlist_id: "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa2",
  name: "Ngân hàng",
  is_default: false,
  items: ["VCB"],
  created_at: "2026-04-01T09:00:00Z",
  updated_at: "2026-04-02T09:00:00Z",
};

const SAMPLE_LIMITS: Schemas["WatchlistLimitsInfo"] = {
  max_watchlists: 10,
  max_items_per_watchlist: 50,
  max_notes: 200,
  max_saved_screens: 20,
};

const SAMPLE_NOTE_1: Schemas["AnalystNoteItem"] = {
  note_id: "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbb1",
  ticker: "VNM",
  period_end_date: "2026-03-31",
  title: "Biên lợi nhuận Q1",
  content: "Biên gộp duy trì ổn định trong kỳ báo cáo mới nhất.",
  created_at: "2026-04-02T10:00:00Z",
  updated_at: "2026-04-02T10:00:00Z",
};

const SAMPLE_SAVED_SCREEN: Schemas["SavedScreenItem"] = {
  screen_id: "cccccccc-cccc-4ccc-8ccc-ccccccccccc1",
  name: "Bất động sản HOSE R4+",
  filters_json: {
    icb_code_level2: "8600",
    exchange: "HOSE",
    risk_tiers: ["R4", "R5"],
  },
  created_at: "2026-04-01T12:00:00Z",
  updated_at: "2026-04-02T12:00:00Z",
};

function createTestQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: { retry: false, gcTime: 0 },
      mutations: { retry: false },
    },
  });
}

async function renderWithAppProviders(
  ui: React.ReactElement,
  queryClient = createTestQueryClient(),
) {
  return await render(
    <ThemeProvider>
      <GlobalContextProvider>
        <NetworkProvider>
          <QueryClientProvider client={queryClient}>
            <SessionProvider queryClient={queryClient} autoHideSplash={false}>
              <ToastProvider>
                <OverlayProvider>{ui}</OverlayProvider>
              </ToastProvider>
            </SessionProvider>
          </QueryClientProvider>
        </NetworkProvider>
      </GlobalContextProvider>
    </ThemeProvider>,
  );
}

describe("Plan 2 Task 9: S16 Watchlist & S26 Institutional Directory Hub", () => {
  let fetchSpy: jest.SpyInstance;

  beforeEach(() => {
    jest.clearAllMocks();
    resetApiClientForTests();
    resetTokenStorageForTests();
    resetGuestWatchlistStoreForTests();
    mockSecureStore.clear();
    mockInstallRows.clear();
    mockGuestRows.clear();

    fetchSpy = jest.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : "";
      if (url.includes("/api/v3/auth/me")) {
        return makeJsonResponse(makeUserProfile("USER"));
      }
      return makeJsonResponse({ detail: "Not found" }, 404);
    });
  });

  afterEach(() => {
    fetchSpy.mockRestore();
  });

  it("enforces private non-persistable workspace query keys", () => {
    expect(WATCHLISTS_QUERY_KEY[0]).toBe("workspace");
    expect(SAVED_SCREENS_QUERY_KEY[0]).toBe("workspace");
    expect(buildNotesQueryKey("vnm")[0]).toBe("workspace");

    expect(isPublicPersistableQueryKey(WATCHLISTS_QUERY_KEY)).toBe(false);
    expect(isPublicPersistableQueryKey(SAVED_SCREENS_QUERY_KEY)).toBe(false);
    expect(isPublicPersistableQueryKey(buildNotesQueryKey("VNM"))).toBe(false);

    const href = buildScreenerHrefFromSavedScreen(SAMPLE_SAVED_SCREEN);
    expect(href).toContain("/(tabs)/screener");
    expect(href).toContain("sector=8600");
    expect(summarizeSavedScreenFilters({ altman_zone: "DISTRESS_ZONE" })).toEqual([
      "Altman: Nguy cơ",
    ]);
    expect(summarizeSavedScreenFilters({ altman_zone: "SAFE_ZONE" })).toEqual([
      "Altman: An toàn",
    ]);
    expect(summarizeSavedScreenFilters({ altman_zone: "GREY_ZONE" })).toEqual([
      "Altman: Vùng xám",
    ]);
  });

  it("S16 Guest Mode: adds/removes tickers locally, validates format, routes to company, and shows Cloud sync CTA without calling /api/v3/workspace/*", async () => {
    mockGuestRows.set("HPG", { ticker: "HPG", added_at: 100 });

    const screen = await renderWithAppProviders(<WatchlistTabRoute />);

    await waitFor(() => {
      expect(screen.getByTestId("s16-guest-sync-cta")).toBeTruthy();
      expect(screen.getByText("Đăng nhập để đồng bộ Watchlist lên Cloud")).toBeTruthy();
      expect(screen.getByTestId("s16-guest-ticker-HPG")).toBeTruthy();
    });

    // Reject invalid ticker symbol locally
    await fireEvent.changeText(screen.getByTestId("s16-guest-ticker-input"), "VNM@!");
    await act(async () => {
      await fireEvent.press(screen.getByTestId("s16-guest-add-btn"));
    });
    expect(screen.getByTestId("s16-guest-error")).toBeTruthy();

    // Add valid ticker symbol (lowercased input normalized to VNM)
    await fireEvent.changeText(screen.getByTestId("s16-guest-ticker-input"), "vnm");
    await act(async () => {
      await fireEvent.press(screen.getByTestId("s16-guest-add-btn"));
    });

    await waitFor(async () => {
      expect(screen.getByTestId("s16-guest-ticker-VNM")).toBeTruthy();
      const stored = await getGuestWatchlistTickers();
      expect(stored).toEqual(["HPG", "VNM"]);
    });

    // Tapping ticker opens company detail
    await fireEvent.press(screen.getByTestId("s16-guest-ticker-VNM"));
    expect(mockRouter.push).toHaveBeenCalledWith("/companies/VNM");

    // Remove ticker from local store
    await act(async () => {
      await fireEvent.press(screen.getByTestId("s16-guest-remove-HPG"));
    });
    await waitFor(async () => {
      expect(screen.queryByTestId("s16-guest-ticker-HPG")).toBeNull();
      const stored = await getGuestWatchlistTickers();
      expect(stored).toEqual(["VNM"]);
    });

    // Pressing sync CTA navigates to login
    await fireEvent.press(screen.getByTestId("s16-guest-login-btn"));
    expect(mockRouter.push).toHaveBeenCalledWith("/(auth)/login");

    // Zero unauthenticated workspace API calls
    const workspaceCalls = fetchSpy.mock.calls.filter((call) =>
      String(call[0]).includes("/api/v3/workspace/"),
    );
    expect(workspaceCalls).toHaveLength(0);
    expect(screen.getByText(COMPLIANCE_DISCLAIMER_VI)).toBeTruthy();
  });

  it("S16 Authenticated Mode: manages cloud watchlists, analyst notes CRUD, and saved screens quick-apply", async () => {
    seedAuthenticatedSession("USER");

    let watchlistsState: Schemas["WatchlistResponseItem"][] = [
      { ...SAMPLE_WATCHLIST_DEFAULT, items: [...SAMPLE_WATCHLIST_DEFAULT.items] },
      { ...SAMPLE_WATCHLIST_BANK, items: [...SAMPLE_WATCHLIST_BANK.items] },
    ];
    let notesState: Schemas["AnalystNoteItem"][] = [{ ...SAMPLE_NOTE_1 }];
    let savedScreensState: Schemas["SavedScreenItem"][] = [{ ...SAMPLE_SAVED_SCREEN }];

    fetchSpy.mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : "";
      const method = (init?.method ?? "GET").toUpperCase();
      const headers = new Headers(init?.headers);

      if (url.includes("/api/v3/workspace/")) {
        // Must skip snapshot pin on workspace endpoints
        expect(headers.get(PIN_SNAPSHOT_HEADER_NAME)).toBeNull();
        expect(headers.get(MOBILE_CSRF_HEADER_NAME)).toBe(MOBILE_CSRF_HEADER_VALUE);
      }

      if (url.endsWith("/api/v3/auth/me")) {
        return makeJsonResponse(makeUserProfile("USER"));
      }
      if (url.includes("/api/v2/market/changes") && method === "GET") {
        return makeJsonResponse({
          snapshot_id: "snap-wl-1",
          total: 2,
          items: [
            { ticker: "VNM", company_name_vn: "CTCP Sữa Việt Nam", icb_name_level2: "Thực phẩm & Đồ uống", risk_tier_prev: "R1", risk_tier_curr: "R2", distressed_prob_1y_curr: 0.025, delta_prob_1y: 0.008, deteriorated: true, active_red_flag_count: 1, new_red_flag_codes: ["RF_01"] },
            { ticker: "FPT", company_name_vn: "CTCP FPT", icb_name_level2: "Công nghệ thông tin", risk_tier_prev: "R1", risk_tier_curr: "R1", distressed_prob_1y_curr: 0.009, delta_prob_1y: -0.002, deteriorated: false, active_red_flag_count: 0, new_red_flag_codes: [] },
          ],
        });
      }
      if (url.endsWith("/api/v3/workspace/watchlists") && method === "GET") {
        return makeJsonResponse({
          watchlists: watchlistsState,
          limits: SAMPLE_LIMITS,
        } satisfies Schemas["WatchlistsListResponse"]);
      }
      if (url.endsWith("/api/v3/workspace/watchlists") && method === "POST") {
        const body = JSON.parse(String(init?.body ?? "{}")) as { name: string };
        const created: Schemas["WatchlistResponseItem"] = {
          watchlist_id: "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa3",
          name: body.name,
          is_default: false,
          items: [],
          created_at: "2026-04-03T08:00:00Z",
          updated_at: "2026-04-03T08:00:00Z",
        };
        watchlistsState = [...watchlistsState, created];
        return makeJsonResponse(created, 201);
      }
      if (url.includes("/api/v3/workspace/watchlists/") && url.includes("/items/")) {
        const parts = url.split("/");
        const ticker = decodeURIComponent(parts[parts.length - 1] ?? "").toUpperCase();
        const wlId = parts[parts.length - 3];
        if (method === "PUT") {
          watchlistsState = watchlistsState.map((wl) =>
            wl.watchlist_id === wlId && !wl.items.includes(ticker)
              ? { ...wl, items: [...wl.items, ticker] }
              : wl,
          );
          const updated = watchlistsState.find((w) => w.watchlist_id === wlId)!;
          return makeJsonResponse(updated);
        }
        if (method === "DELETE") {
          watchlistsState = watchlistsState.map((wl) =>
            wl.watchlist_id === wlId
              ? { ...wl, items: wl.items.filter((t) => t !== ticker) }
              : wl,
          );
          return makeJsonResponse({ status: "DELETED", id: ticker });
        }
      }
      if (url.includes("/api/v3/workspace/watchlists/") && method === "PATCH") {
        const wlId = url.split("/").pop()!;
        const body = JSON.parse(String(init?.body ?? "{}")) as { name: string };
        watchlistsState = watchlistsState.map((wl) =>
          wl.watchlist_id === wlId ? { ...wl, name: body.name } : wl,
        );
        return makeJsonResponse(watchlistsState.find((w) => w.watchlist_id === wlId)!);
      }
      if (url.includes("/api/v3/workspace/watchlists/") && method === "DELETE") {
        const wlId = url.split("/").pop()!;
        watchlistsState = watchlistsState.filter((wl) => wl.watchlist_id !== wlId);
        return makeJsonResponse({ status: "DELETED", id: wlId });
      }
      if (url.includes("/api/v3/workspace/notes/VNM/") && method === "PATCH") {
        const noteId = url.split("/").pop()!;
        const body = JSON.parse(String(init?.body ?? "{}")) as Schemas["AnalystNoteUpdateRequest"];
        notesState = notesState.map((n) =>
          n.note_id === noteId
            ? {
                ...n,
                title: body.title ?? n.title,
                content: body.content ?? n.content,
              }
            : n,
        );
        return makeJsonResponse(notesState.find((n) => n.note_id === noteId)!);
      }
      if (url.includes("/api/v3/workspace/notes/VNM/") && method === "DELETE") {
        const noteId = url.split("/").pop()!;
        notesState = notesState.filter((n) => n.note_id !== noteId);
        return makeJsonResponse({ status: "DELETED", id: noteId });
      }
      if (url.endsWith("/api/v3/workspace/notes/VNM") && method === "GET") {
        return makeJsonResponse({
          ticker: "VNM",
          notes: notesState,
        } satisfies Schemas["AnalystNotesListResponse"]);
      }
      if (url.endsWith("/api/v3/workspace/notes/VNM") && method === "POST") {
        const body = JSON.parse(String(init?.body ?? "{}")) as Schemas["AnalystNoteCreateRequest"];
        const created: Schemas["AnalystNoteItem"] = {
          note_id: "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbb2",
          ticker: "VNM",
          period_end_date: body.period_end_date ?? null,
          title: body.title,
          content: body.content,
          created_at: "2026-04-03T10:00:00Z",
          updated_at: "2026-04-03T10:00:00Z",
        };
        notesState = [created, ...notesState];
        return makeJsonResponse(created, 201);
      }
      if (url.endsWith("/api/v3/workspace/saved-screens") && method === "GET") {
        return makeJsonResponse({
          screens: savedScreensState,
        } satisfies Schemas["SavedScreensListResponse"]);
      }
      if (url.includes("/api/v3/workspace/saved-screens/") && method === "DELETE") {
        const screenId = url.split("/").pop()!;
        savedScreensState = savedScreensState.filter((s) => s.screen_id !== screenId);
        return makeJsonResponse({ status: "DELETED", id: screenId });
      }
      return makeJsonResponse({ detail: "Not found" }, 404);
    });

    // Pre-seed authenticated state by calling WatchlistScreen inside SessionProvider
    // and tapping unlock if needed, or testing authenticated SessionProvider flow.
    // To keep test deterministic across native/web SessionProvider boot, trigger login via helper consumer.
    const qc = createTestQueryClient();
    const screen = await renderWithAppProviders(<WatchlistScreen />, qc);

    // Wait explicitly for locked/loading skeleton state before asserting zero workspace calls
    await waitFor(() => {
      expect(screen.getByTestId("s16-loading-skeleton")).toBeTruthy();
    });

    const earlyCalls = fetchSpy.mock.calls.filter((call) =>
      String(call[0]).includes("/api/v3/workspace/"),
    );
    expect(earlyCalls).toHaveLength(0);

    // Trigger session login to reach authenticated state cleanly
    await act(async () => {
      await SecureStore.deleteItemAsync(AUTH_SESSION_STORAGE_KEY);
    });

    // Re-render with a small helper that exposes session.login so we test authenticated mode directly
    await screen.unmount();
    const { useSession } = require("@/auth/session-provider") as typeof import("@/auth/session-provider");

    function AuthenticatedHarness(): React.ReactElement {
      const session = useSession();
      React.useEffect(() => {
        if (session.status === "guest") {
          void session.login({ email: "analyst@finintel.vn", password: "Password123!" });
        }
      }, [session]);
      return <WatchlistScreen />;
    }

    // Pin a snapshot ID to verify workspace requests still strip X-Snapshot-Id via skipSnapshotPin: true
    setPinnedSnapshotId("snap-pinned-test");

    fetchSpy.mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : "";
      const method = (init?.method ?? "GET").toUpperCase();
      if (url.includes("/api/v3/workspace/")) {
        const headers = new Headers(init?.headers);
        expect(headers.get(PIN_SNAPSHOT_HEADER_NAME)).toBeNull();
        expect(headers.get(MOBILE_CSRF_HEADER_NAME)).toBe(MOBILE_CSRF_HEADER_VALUE);
        expect(headers.get("Authorization")).toBe("Bearer tok-auth-1");
      }
      if (url.endsWith("/api/v3/auth/mobile/login") && method === "POST") {
        return makeJsonResponse({
          session_token: "tok-auth-1",
          token_type: "Bearer",
          expires_at: new Date(Date.now() + 7 * 86_400_000).toISOString(),
          max_expires_at: new Date(Date.now() + 28 * 86_400_000).toISOString(),
          user: makeUserProfile("USER"),
        } satisfies Schemas["MobileLoginResponse"]);
      }
      if (url.includes("/api/v2/market/changes") && method === "GET") {
        return makeJsonResponse({
          snapshot_id: "snap-wl-1",
          total: 2,
          items: [
            { ticker: "VNM", company_name_vn: "CTCP Sữa Việt Nam", icb_name_level2: "Thực phẩm & Đồ uống", risk_tier_prev: "R1", risk_tier_curr: "R2", distressed_prob_1y_curr: 0.025, delta_prob_1y: 0.008, deteriorated: true, active_red_flag_count: 1, new_red_flag_codes: ["RF_01"] },
            { ticker: "FPT", company_name_vn: "CTCP FPT", icb_name_level2: "Công nghệ thông tin", risk_tier_prev: "R1", risk_tier_curr: "R1", distressed_prob_1y_curr: 0.009, delta_prob_1y: -0.002, deteriorated: false, active_red_flag_count: 0, new_red_flag_codes: [] },
          ],
        });
      }
      if (url.endsWith("/api/v3/workspace/watchlists") && method === "GET") {
        return makeJsonResponse({
          watchlists: watchlistsState,
          limits: SAMPLE_LIMITS,
        } satisfies Schemas["WatchlistsListResponse"]);
      }
      if (url.endsWith("/api/v3/workspace/watchlists") && method === "POST") {
        const body = JSON.parse(String(init?.body ?? "{}")) as { name: string };
        const created: Schemas["WatchlistResponseItem"] = {
          watchlist_id: "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa3",
          name: body.name,
          is_default: false,
          items: [],
          created_at: "2026-04-03T08:00:00Z",
          updated_at: "2026-04-03T08:00:00Z",
        };
        watchlistsState = [...watchlistsState, created];
        return makeJsonResponse(created, 201);
      }
      if (url.includes("/api/v3/workspace/watchlists/") && url.includes("/items/")) {
        const parts = url.split("/");
        const ticker = decodeURIComponent(parts[parts.length - 1] ?? "").toUpperCase();
        const wlId = parts[parts.length - 3];
        if (method === "PUT") {
          watchlistsState = watchlistsState.map((wl) =>
            wl.watchlist_id === wlId && !wl.items.includes(ticker)
              ? { ...wl, items: [...wl.items, ticker] }
              : wl,
          );
          return makeJsonResponse(watchlistsState.find((w) => w.watchlist_id === wlId)!);
        }
        if (method === "DELETE") {
          watchlistsState = watchlistsState.map((wl) =>
            wl.watchlist_id === wlId
              ? { ...wl, items: wl.items.filter((t) => t !== ticker) }
              : wl,
          );
          return makeJsonResponse({ status: "DELETED", id: ticker });
        }
      }
      if (url.includes("/api/v3/workspace/watchlists/") && method === "PATCH") {
        const wlId = url.split("/").pop()!;
        const body = JSON.parse(String(init?.body ?? "{}")) as { name: string };
        watchlistsState = watchlistsState.map((wl) =>
          wl.watchlist_id === wlId ? { ...wl, name: body.name } : wl,
        );
        return makeJsonResponse(watchlistsState.find((w) => w.watchlist_id === wlId)!);
      }
      if (url.endsWith("/api/v3/workspace/notes/VNM") && method === "GET") {
        return makeJsonResponse({
          ticker: "VNM",
          notes: notesState,
        } satisfies Schemas["AnalystNotesListResponse"]);
      }
      if (url.endsWith("/api/v3/workspace/notes/VNM") && method === "POST") {
        const body = JSON.parse(String(init?.body ?? "{}")) as Schemas["AnalystNoteCreateRequest"];
        const created: Schemas["AnalystNoteItem"] = {
          note_id: "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbb2",
          ticker: "VNM",
          period_end_date: body.period_end_date ?? null,
          title: body.title,
          content: body.content,
          created_at: "2026-04-03T10:00:00Z",
          updated_at: "2026-04-03T10:00:00Z",
        };
        notesState = [created, ...notesState];
        return makeJsonResponse(created, 201);
      }
      if (url.includes("/api/v3/workspace/notes/VNM/") && method === "PATCH") {
        const noteId = url.split("/").pop()!;
        const body = JSON.parse(String(init?.body ?? "{}")) as Schemas["AnalystNoteUpdateRequest"];
        notesState = notesState.map((n) =>
          n.note_id === noteId
            ? { ...n, title: body.title ?? n.title, content: body.content ?? n.content }
            : n,
        );
        return makeJsonResponse(notesState.find((n) => n.note_id === noteId)!);
      }
      if (url.endsWith("/api/v3/workspace/saved-screens") && method === "GET") {
        return makeJsonResponse({
          screens: savedScreensState,
        } satisfies Schemas["SavedScreensListResponse"]);
      }
      if (url.includes("/api/v3/workspace/saved-screens/") && method === "DELETE") {
        const screenId = url.split("/").pop()!;
        savedScreensState = savedScreensState.filter((s) => s.screen_id !== screenId);
        return makeJsonResponse({ status: "DELETED", id: screenId });
      }
      return makeJsonResponse({ detail: "Not found" }, 404);
    });

    mockInstallRows.clear();
    mockSecureStore.clear();
    const authScreen = await renderWithAppProviders(<AuthenticatedHarness />);

    await waitFor(() => {
      expect(authScreen.getByTestId("s16-cloud-watchlist-panel")).toBeTruthy();
      expect(authScreen.getByTestId("s16-cloud-ticker-VNM")).toBeTruthy();
      expect(authScreen.getByTestId("s16-cloud-item-counter")).toBeTruthy();
      expect(authScreen.getByTestId("s16-portfolio-risk-bar")).toBeTruthy();
      expect(authScreen.getByText(/CTCP Sữa Việt Nam/)).toBeTruthy();
      expect(authScreen.getByText("Biên lợi nhuận Q1")).toBeTruthy();
      expect(authScreen.getByText("Bất động sản HOSE R4+")).toBeTruthy();
    });

    // 1-tap Compare Watchlist CTA launches /compare?tickers=...
    await fireEvent.press(authScreen.getByTestId("s16-compare-watchlist-btn"));
    expect(mockRouter.push).toHaveBeenCalledWith(expect.stringContaining("/compare?tickers="));

    // Add ticker via PUT /items/DGC
    await fireEvent.changeText(authScreen.getByTestId("s16-cloud-ticker-input"), "DGC");
    await act(async () => {
      await fireEvent.press(authScreen.getByTestId("s16-cloud-add-btn"));
    });
    await waitFor(() => {
      expect(authScreen.getByTestId("s16-cloud-ticker-DGC")).toBeTruthy();
    });

    // Remove ticker via DELETE /items/DGC shows confirmation toast
    await act(async () => {
      await fireEvent.press(authScreen.getByTestId("s16-cloud-remove-DGC"));
    });
    await waitFor(() => {
      expect(authScreen.queryByTestId("s16-cloud-ticker-DGC")).toBeNull();
      expect(authScreen.getByText(/Đã xóa DGC khỏi/)).toBeTruthy();
    });

    // Create Analyst Note on VNM with period_end_date (Mốc kỳ BCTC)
    await fireEvent.changeText(authScreen.getByTestId("s16-note-title-input"), "Dòng tiền CFO");
    await fireEvent.changeText(authScreen.getByTestId("s16-note-period-input"), "2025-12-31");
    await fireEvent.changeText(authScreen.getByTestId("s16-note-content-input"), "CFO tăng trưởng tích cực so với cùng kỳ.");
    await act(async () => {
      await fireEvent.press(authScreen.getByTestId("s16-note-create-btn"));
    });
    await waitFor(() => {
      expect(authScreen.getByText("Dòng tiền CFO")).toBeTruthy();
      expect(authScreen.getByTestId("s16-note-period-badge-bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbb2")).toBeTruthy();
    });

    // Edit existing Analyst Note
    await fireEvent.press(authScreen.getByTestId(`s16-note-edit-${SAMPLE_NOTE_1.note_id}`));
    await fireEvent.changeText(
      authScreen.getByTestId(`s16-note-edit-content-${SAMPLE_NOTE_1.note_id}`),
      "Cập nhật nhận định biên gộp Q1.",
    );
    await act(async () => {
      await fireEvent.press(authScreen.getByTestId(`s16-note-save-${SAMPLE_NOTE_1.note_id}`));
    });
    await waitFor(() => {
      expect(authScreen.getByText("Cập nhật nhận định biên gộp Q1.")).toBeTruthy();
    });

    // Quick-apply saved screen routes to /(tabs)/screener
    await fireEvent.press(authScreen.getByTestId(`s16-saved-screen-apply-${SAMPLE_SAVED_SCREEN.screen_id}`));
    expect(mockRouter.push).toHaveBeenCalledWith(
      expect.stringContaining("/(tabs)/screener"),
    );

    // Delete saved screen via DestructiveConfirmDialog
    await fireEvent.press(authScreen.getByTestId(`s16-saved-screen-delete-${SAMPLE_SAVED_SCREEN.screen_id}`));
    await fireEvent.press(authScreen.getByTestId("s16-delete-screen-dialog-step1-btn"));
    await act(async () => {
      await fireEvent.press(authScreen.getByTestId("s16-delete-screen-dialog-confirm-btn"));
    });
    await waitFor(() => {
      expect(
        authScreen.queryByTestId(`s16-saved-screen-card-${SAMPLE_SAVED_SCREEN.screen_id}`),
      ).toBeNull();
    });

    // Create a new watchlist
    await fireEvent.press(authScreen.getByTestId("s16-create-watchlist-btn"));
    await fireEvent.changeText(authScreen.getByTestId("s16-create-watchlist-input"), "Thép & Vật liệu");
    await act(async () => {
      await fireEvent.press(authScreen.getByTestId("s16-create-watchlist-submit"));
    });
    await waitFor(() => {
      expect(authScreen.getByText("Thép & Vật liệu")).toBeTruthy();
    });

    // Rename newly created watchlist
    await fireEvent.press(authScreen.getByTestId("s16-rename-watchlist-btn"));
    await fireEvent.changeText(authScreen.getByTestId("s16-rename-watchlist-input"), "Thép & Xây dựng");
    await act(async () => {
      await fireEvent.press(authScreen.getByTestId("s16-rename-watchlist-submit"));
    });
    await waitFor(() => {
      expect(authScreen.getByText("Thép & Xây dựng")).toBeTruthy();
    });
    await authScreen.unmount();
  });

  it("S26 Institutional Directory Hub: enforces strict RBAC for /ops/qa (USER & RESEARCHER hidden, INTERNAL_OPS visible) and toggles theme preference", async () => {
    const { useSession } = require("@/auth/session-provider") as typeof import("@/auth/session-provider");

    function ThemeProbe(): React.ReactElement {
      const { mode, preference, colors } = useTheme();
      return (
        <Text testID="theme-probe">{`${preference}:${mode}:${colors.surface.canvas}`}</Text>
      );
    }

    let currentRole: Schemas["UserRole"] | "GUEST" = "USER";

    // Pin a snapshot ID to verify workspace requests still strip X-Snapshot-Id via skipSnapshotPin: true
    setPinnedSnapshotId("snap-pinned-test");

    fetchSpy.mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : "";
      const method = (init?.method ?? "GET").toUpperCase();
      if (url.includes("/api/v3/workspace/")) {
        const headers = new Headers(init?.headers);
        expect(headers.get(PIN_SNAPSHOT_HEADER_NAME)).toBeNull();
        expect(headers.get(MOBILE_CSRF_HEADER_NAME)).toBe(MOBILE_CSRF_HEADER_VALUE);
        expect(headers.get("Authorization")).toBe("Bearer tok-auth-1");
      }
      if (url.endsWith("/api/v3/auth/mobile/login") && method === "POST") {
        const role: Schemas["UserRole"] =
          currentRole === "GUEST" ? "USER" : currentRole;
        return makeJsonResponse({
          session_token: `tok-${role.toLowerCase()}`,
          token_type: "Bearer",
          expires_at: new Date(Date.now() + 7 * 86_400_000).toISOString(),
          max_expires_at: new Date(Date.now() + 28 * 86_400_000).toISOString(),
          user: makeUserProfile(role),
        } satisfies Schemas["MobileLoginResponse"]);
      }
      if (url.includes("/api/v3/alerts/notifications") && method === "GET") {
        return makeJsonResponse({ items: [], total: 3, unread_count: 3, limit: 1, offset: 0 });
      }
      if (url.endsWith("/api/v3/auth/mobile/logout") && method === "POST") {
        return makeJsonResponse({ message: "Đã đăng xuất." });
      }
      return makeJsonResponse({}, 404);
    });

    function MoreRoleHarness(): React.ReactElement {
      const session = useSession();
      React.useEffect(() => {
        if (currentRole !== "GUEST" && session.status === "guest") {
          void session.login({ email: "ops@finintel.vn", password: "Password123!" });
        }
      }, [session]);
      return (
        <>
          <ThemeProbe />
          <MoreTabRoute />
        </>
      );
    }

    // 1. USER role -> /ops/qa MUST be hidden
    currentRole = "USER";
    const userScreen = await renderWithAppProviders(<MoreRoleHarness />);
    await waitFor(() => {
      expect(userScreen.getByTestId("s26-signout-btn")).toBeTruthy();
      expect(userScreen.getByTestId("s26-alerts-unread-badge")).toBeTruthy();
      expect(userScreen.getByText("3 chưa đọc")).toBeTruthy();
    });
    expect(userScreen.queryByTestId("s26-link-ops-qa")).toBeNull();
    expect(userScreen.getByTestId("s26-link-alerts")).toBeTruthy();
    expect(userScreen.getByTestId("s26-link-compare")).toBeTruthy();
    expect(userScreen.getByTestId("s26-link-stress-test")).toBeTruthy();
    expect(userScreen.getByTestId("s26-link-private-scoring")).toBeTruthy();
    expect(userScreen.getByTestId("s26-link-methodology")).toBeTruthy();
    expect(userScreen.getByTestId("s26-link-developers")).toBeTruthy();
    expect(within(userScreen.getByTestId("s26-link-developers")).queryByText("Nhà nghiên cứu")).toBeNull();
    expect(userScreen.getByTestId("s26-link-investigations")).toBeTruthy();
    expect(within(userScreen.getByTestId("s26-link-investigations")).queryByText("Nhà nghiên cứu")).toBeNull();
    expect(userScreen.getByTestId("s26-link-profile")).toBeTruthy();

    // Theme selector toggles setPreference
    await fireEvent.press(userScreen.getByTestId("s26-theme-dark"));
    expect(userScreen.getByTestId("theme-probe").props.children).toBe(
      `dark:dark:${DARK_COLORS.surface.canvas}`,
    );
    await fireEvent.press(userScreen.getByTestId("s26-theme-light"));
    expect(userScreen.getByTestId("theme-probe").props.children).toBe(
      `light:light:${LIGHT_COLORS.surface.canvas}`,
    );

    await userScreen.unmount();
    mockSecureStore.clear();
    mockInstallRows.clear();

    // 2. RESEARCHER role -> /ops/qa MUST be hidden
    currentRole = "RESEARCHER";
    const researcherScreen = await renderWithAppProviders(<MoreRoleHarness />);
    await waitFor(() => {
      expect(researcherScreen.getByTestId("s26-signout-btn")).toBeTruthy();
    });
    expect(researcherScreen.queryByTestId("s26-link-ops-qa")).toBeNull();

    await researcherScreen.unmount();
    mockSecureStore.clear();
    mockInstallRows.clear();

    // 3. INTERNAL_OPS role -> /ops/qa MUST be rendered & clickable
    currentRole = "INTERNAL_OPS";
    const opsScreen = await renderWithAppProviders(<MoreRoleHarness />);
    await waitFor(() => {
      expect(opsScreen.getByTestId("s26-link-ops-qa")).toBeTruthy();
    });
    await fireEvent.press(opsScreen.getByTestId("s26-link-ops-qa"));
    expect(mockRouter.push).toHaveBeenCalledWith("/ops/qa");
    expect(opsScreen.getByText(COMPLIANCE_DISCLAIMER_VI)).toBeTruthy();
    await opsScreen.unmount();

    // 4. Guest role -> /ops/qa hidden & login CTA visible
    mockSecureStore.clear();
    mockInstallRows.clear();
    currentRole = "GUEST";
    const guestScreen = await renderWithAppProviders(<MoreScreen />);
    await waitFor(() => {
      expect(guestScreen.getByTestId("s26-login-btn")).toBeTruthy();
    });
    expect(guestScreen.queryByTestId("s26-link-ops-qa")).toBeNull();
    await fireEvent.press(guestScreen.getByTestId("s26-login-btn"));
    expect(mockRouter.push).toHaveBeenCalledWith("/(auth)/login");
  });

  it("contains zero hardcoded hex colors, zero banned suppressions, and zero prohibited Apple 3.1.1 / VN legal copy", () => {
    const targetFiles = [
      "src/api/queries/workspace.ts",
      "src/screens/watchlist/guest-watchlist-section.tsx",
      "src/screens/watchlist/notes-and-screens-section.tsx",
      "src/screens/watchlist/index.tsx",
      "src/screens/more/index.tsx",
      "app/(tabs)/watchlist.tsx",
      "app/(tabs)/more.tsx",
    ];
    const hexPattern = /#[0-9a-fA-F]{3,8}\b/g;
    const bannedSuppressions = new RegExp(
      ["@" + "ts-ignore", "@" + "ts-expect-error", "eslint-" + "disable"].join("|"),
    );
    const prohibitedCopy = /nâng cấp|gói trả phí|\bsubscription\b|\bupgrade\b/i;

    for (const relPath of targetFiles) {
      const fullPath = path.join(MOBILE_ROOT, relPath);
      expect(fs.existsSync(fullPath)).toBe(true);
      const content = fs.readFileSync(fullPath, "utf8");
      expect(content.match(hexPattern)).toBeNull();
      expect(content).not.toMatch(bannedSuppressions);
      expect(content).not.toMatch(prohibitedCopy);
    }
  });

  it("validates Watchlist JSON imports and exports/imports finintel-watchlist.json in both Guest and Cloud modes (D12)", async () => {
    expect(parseWatchlistImportJson("{invalid-json")).toEqual({
      ok: false,
      errorVi: expect.stringMatching(/JSON/i),
    });
    expect(parseWatchlistImportJson("[]")).toEqual({
      ok: false,
      errorVi: expect.stringMatching(/mã chứng khoán|hợp lệ/i),
    });
    expect(parseWatchlistImportJson(JSON.stringify(["../bad", "???", ""]))).toEqual({
      ok: false,
      errorVi: expect.stringMatching(/mã chứng khoán|hợp lệ/i),
    });
    expect(parseWatchlistImportJson(JSON.stringify([" fpt ", "DGC", "FPT", "../bad"]))).toEqual({
      ok: true,
      tickers: ["FPT", "DGC"],
    });
    expect(parseWatchlistImportJson(JSON.stringify({ tickers: ["vnm", "hpg"] }))).toEqual({
      ok: true,
      tickers: ["VNM", "HPG"],
    });

    const importedLocal = await importGuestWatchlistTickers(["hpg", "FPT", "HPG"]);
    expect(importedLocal).toEqual({ tickers: ["HPG", "FPT"], addedCount: 2 });
    mockGuestRows.clear();

    // 1. Guest Mode JSON export & import + oversized (>256 KB) rejection
    mockGuestRows.set("HPG", { ticker: "HPG", added_at: 100 });
    const guestScreen = await renderWithAppProviders(<WatchlistTabRoute />);
    await waitFor(() => {
      expect(guestScreen.getByTestId("s16-guest-ticker-HPG")).toBeTruthy();
    });

    await fireEvent.press(guestScreen.getByTestId("s16-export-json-btn"));
    await waitFor(() => {
      expect(FileSystem.writeAsStringAsync).toHaveBeenCalledWith(
        expect.stringContaining("finintel-watchlist.json"),
        JSON.stringify(["HPG"], null, 2),
        expect.any(Object),
      );
      expect(Sharing.shareAsync).toHaveBeenCalled();
    });

    // Oversized > 256 KB file rejected gracefully with Vietnamese message
    (DocumentPicker.getDocumentAsync as jest.Mock).mockResolvedValueOnce({
      canceled: false,
      assets: [
        {
          name: "huge.json",
          uri: "file:///cache/huge.json",
          size: 300_000,
          mimeType: "application/json",
          lastModified: Date.now(),
        },
      ],
    });
    await fireEvent.press(guestScreen.getByTestId("s16-import-json-btn"));
    await waitFor(() => {
      expect(guestScreen.getAllByText(/256 KB/i).length).toBeGreaterThanOrEqual(1);
    });

    // Valid Guest JSON import
    (DocumentPicker.getDocumentAsync as jest.Mock).mockResolvedValueOnce({
      canceled: false,
      assets: [
        {
          name: "finintel-watchlist.json",
          uri: "file:///cache/finintel-watchlist.json",
          size: 28,
          mimeType: "application/json",
          lastModified: Date.now(),
        },
      ],
    });
    (FileSystem.readAsStringAsync as jest.Mock).mockResolvedValueOnce(
      JSON.stringify([" dgc ", "MWG", "../bad"]),
    );
    await fireEvent.press(guestScreen.getByTestId("s16-import-json-btn"));
    await waitFor(() => {
      expect(guestScreen.getByTestId("s16-guest-ticker-DGC")).toBeTruthy();
      expect(guestScreen.getByTestId("s16-guest-ticker-MWG")).toBeTruthy();
    });
    await guestScreen.unmount();

    // 2. Cloud Authenticated Mode JSON export & import via POST /api/v3/workspace/watchlists/import-local
    mockGuestRows.clear();
    mockInstallRows.clear();
    mockSecureStore.clear();

    let cloudItems = ["VNM", "FPT"];
    let importLocalPayload: Record<string, unknown> | null = null;

    fetchSpy.mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : "";
      const method = (init?.method ?? "GET").toUpperCase();
      if (url.endsWith("/api/v3/auth/mobile/login") && method === "POST") {
        return makeJsonResponse({
          session_token: "tok-auth-import",
          token_type: "Bearer",
          expires_at: new Date(Date.now() + 7 * 86_400_000).toISOString(),
          max_expires_at: new Date(Date.now() + 28 * 86_400_000).toISOString(),
          user: makeUserProfile("USER"),
        } satisfies Schemas["MobileLoginResponse"]);
      }
      if (url.endsWith("/api/v3/workspace/watchlists") && method === "GET") {
        return makeJsonResponse({
          watchlists: [{ ...SAMPLE_WATCHLIST_DEFAULT, items: cloudItems }],
          limits: SAMPLE_LIMITS,
        } satisfies Schemas["WatchlistsListResponse"]);
      }
      if (url.endsWith("/api/v3/workspace/watchlists/import-local") && method === "POST") {
        importLocalPayload = JSON.parse(String(init?.body ?? "{}")) as Record<string, unknown>;
        const incoming = Array.isArray(importLocalPayload.tickers)
          ? (importLocalPayload.tickers as string[])
          : [];
        const merged = Array.from(new Set([...cloudItems, ...incoming]));
        const added = merged.length - cloudItems.length;
        cloudItems = merged;
        return makeJsonResponse({
          added_count: added,
          skipped_duplicates: incoming.length - added,
          truncated_by_limit: 0,
          watchlist: { ...SAMPLE_WATCHLIST_DEFAULT, items: cloudItems },
        } satisfies Schemas["ImportLocalWatchlistResponse"]);
      }
      if (url.includes("/api/v2/market/changes")) {
        return makeJsonResponse({ snapshot_id: "snap-wl-1", total: 0, items: [] });
      }
      if (url.includes("/api/v3/workspace/notes/")) {
        return makeJsonResponse({ ticker: "VNM", notes: [] });
      }
      if (url.endsWith("/api/v3/workspace/saved-screens")) {
        return makeJsonResponse({ screens: [] });
      }
      return makeJsonResponse({}, 404);
    });

    const { useSession } = require("@/auth/session-provider") as typeof import("@/auth/session-provider");
    function CloudImportHarness(): React.ReactElement {
      const session = useSession();
      React.useEffect(() => {
        if (session.status === "guest") {
          void session.login({ email: "analyst@finintel.vn", password: "Password123!" });
        }
      }, [session]);
      return <WatchlistScreen />;
    }

    (FileSystem.writeAsStringAsync as jest.Mock).mockClear();
    const cloudScreen = await renderWithAppProviders(<CloudImportHarness />);
    await waitFor(() => {
      expect(cloudScreen.getByTestId("s16-cloud-ticker-VNM")).toBeTruthy();
    });

    await fireEvent.press(cloudScreen.getByTestId("s16-export-json-btn"));
    await waitFor(() => {
      expect(FileSystem.writeAsStringAsync).toHaveBeenCalledWith(
        expect.stringContaining("finintel-watchlist.json"),
        JSON.stringify(["VNM", "FPT"], null, 2),
        expect.any(Object),
      );
    });

    (DocumentPicker.getDocumentAsync as jest.Mock).mockResolvedValueOnce({
      canceled: false,
      assets: [
        {
          name: "finintel-watchlist.json",
          uri: "file:///cache/finintel-watchlist.json",
          size: 24,
          mimeType: "application/json",
          lastModified: Date.now(),
        },
      ],
    });
    (FileSystem.readAsStringAsync as jest.Mock).mockResolvedValueOnce(
      JSON.stringify(["DGC", "MWG"]),
    );

    await fireEvent.press(cloudScreen.getByTestId("s16-import-json-btn"));
    await waitFor(() => {
      expect(importLocalPayload).toEqual({ tickers: ["DGC", "MWG"] });
      expect(cloudScreen.getByTestId("s16-cloud-ticker-DGC")).toBeTruthy();
      expect(cloudScreen.getByTestId("s16-cloud-ticker-MWG")).toBeTruthy();
    });
  });
});
