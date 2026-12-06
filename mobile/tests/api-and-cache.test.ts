import React from "react";
import { Text, View } from "react-native";
import { act, render, waitFor } from "@testing-library/react-native";
import NetInfo from "@react-native-community/netinfo";
import { QueryClient, onlineManager } from "@tanstack/react-query";
import {
  persistQueryClientRestore,
  persistQueryClientSave,
} from "@tanstack/react-query-persist-client";

import { resolveApiBaseUrl, DEFAULT_API_BASE_URL } from "@/api/config";
import { INTERNAL_LEAK_RE, sanitizeClientError } from "@/api/sanitizer";
import {
  ApiError,
  apiRequest,
  configureApiAuthHandlers,
  getPinnedSnapshotId,
  resetApiClientForTests,
  setPinnedSnapshotId,
  subscribeObservedSnapshotId,
} from "@/api/client";
import {
  PRIVATE_QUERY_PREFIXES,
  PUBLIC_PERSISTABLE_QUERY_PREFIXES,
  isPublicPersistableQueryKey,
} from "@/cache/public-cache-policy";
import {
  PUBLIC_CACHE_MAX_AGE_MS,
  clearPersistedCacheStorage,
  createPublicSqlitePersister,
  purgeAllClientCaches,
} from "@/cache/sqlite-persister";
import {
  clearPersistedCacheStorage as clearWebPersistedCacheStorage,
  createPublicSqlitePersister as createWebPublicPersister,
  purgeAllClientCaches as purgeAllWebClientCaches,
} from "@/cache/sqlite-persister.web";
import { NetworkProvider, useNetworkStatus } from "@/cache/network-context";

jest.mock("@react-native-community/netinfo", () => {
  const defaultState = {
    type: "wifi",
    isConnected: true,
    isInternetReachable: true,
  };
  return {
    __esModule: true,
    NetInfoStateType: {
      unknown: "unknown",
      none: "none",
      cellular: "cellular",
      wifi: "wifi",
      bluetooth: "bluetooth",
      ethernet: "ethernet",
      wimax: "wimax",
      vpn: "vpn",
      other: "other",
    },
    default: {
      addEventListener: jest.fn(() => jest.fn()),
      fetch: jest.fn(async () => defaultState),
      refresh: jest.fn(async () => defaultState),
      configure: jest.fn(),
      useNetInfo: jest.fn(() => defaultState),
    },
  };
});

type SqliteRow = { cache_key: string; payload: string; buster: string; updated_at: number };

const mockSqliteStore = new Map<string, SqliteRow>();

jest.mock("expo-sqlite", () => ({
  openDatabaseAsync: jest.fn(async () => ({
    execAsync: jest.fn(async () => undefined),
    runAsync: jest.fn(async (sql: string, params: unknown[] = []) => {
      if (sql.includes("INSERT OR REPLACE INTO public_query_cache")) {
        const [cacheKey, payload, buster, updatedAt] = params as [
          string,
          string,
          string,
          number,
        ];
        mockSqliteStore.set(cacheKey, {
          cache_key: cacheKey,
          payload,
          buster,
          updated_at: updatedAt,
        });
      } else if (sql.includes("DELETE FROM public_query_cache WHERE cache_key")) {
        const [cacheKey] = params as [string];
        mockSqliteStore.delete(cacheKey);
      } else if (sql.includes("DELETE FROM public_query_cache")) {
        mockSqliteStore.clear();
      }
      return { changes: 1, lastInsertRowId: 1 };
    }),
    getFirstAsync: jest.fn(async (sql: string, params: unknown[] = []) => {
      if (sql.includes("FROM public_query_cache WHERE cache_key")) {
        const [cacheKey] = params as [string];
        return mockSqliteStore.get(cacheKey) ?? null;
      }
      return null;
    }),
  })),
}));

function makeJsonResponse(
  status: number,
  body: unknown,
  headers: Record<string, string> = {},
): Response {
  return new Response(body === undefined ? null : JSON.stringify(body), {
    status,
    headers: {
      "Content-Type": "application/json",
      ...headers,
    },
  });
}

function NetworkProbe() {
  const status = useNetworkStatus();
  return React.createElement(
    View,
    null,
    React.createElement(Text, { testID: "net-online" }, String(status.isOnline)),
    React.createElement(Text, { testID: "net-offline" }, String(status.isOffline)),
    React.createElement(Text, { testID: "net-type" }, String(status.connectionType)),
  );
}

describe("API Config & Error Sanitizer", () => {
  const prevEnvUrl = process.env.EXPO_PUBLIC_API_BASE_URL;

  afterEach(() => {
    if (prevEnvUrl === undefined) {
      delete process.env.EXPO_PUBLIC_API_BASE_URL;
    } else {
      process.env.EXPO_PUBLIC_API_BASE_URL = prevEnvUrl;
    }
  });

  it("resolves EXPO_PUBLIC_API_BASE_URL and strips trailing slashes with clean localhost default", () => {
    delete process.env.EXPO_PUBLIC_API_BASE_URL;
    expect(resolveApiBaseUrl()).toBe(DEFAULT_API_BASE_URL);
    expect(DEFAULT_API_BASE_URL).toBe("http://127.0.0.1:8010");

    process.env.EXPO_PUBLIC_API_BASE_URL = "https://api.finintel.vn///";
    expect(resolveApiBaseUrl()).toBe("https://api.finintel.vn");
    expect(resolveApiBaseUrl("http://localhost:8000/")).toBe("http://localhost:8000");
  });

  it("sanitizes internal leaks and maps 403 to generic VN copy without legacy RAG text", () => {
    expect(INTERNAL_LEAK_RE.test("Traceback /src/foo.py")).toBe(true);

    const msg403 = sanitizeClientError("Traceback /src/foo.py", 403);
    expect(msg403).not.toContain("/src/");
    expect(msg403).not.toContain("Traceback");
    expect(msg403).not.toContain("/profile");
    expect(msg403.toLowerCase()).not.toContain("rag");
    expect(msg403).toContain("không có quyền");

    const msg404 = sanitizeClientError("C:\\finintel\\snap.parquet missing", 404);
    expect(msg404).toContain("Không tìm thấy dữ liệu");

    const msg422 = sanitizeClientError("BS_110 invalid", 422);
    expect(msg422).toContain("không hợp lệ");

    const msg429 = sanitizeClientError("", 429);
    expect(msg429).toContain("quá nhiều yêu cầu");

    const msg503 = sanitizeClientError("postgresql://user:pass@db/fin", 503);
    expect(msg503).toContain("chưa sẵn sàng");
  });
});

describe("HTTP Client, Snapshot Pinning & Single-Flight Refresh", () => {
  const originalFetch = global.fetch;

  beforeEach(() => {
    resetApiClientForTests();
    jest.useRealTimers();
  });

  afterEach(() => {
    global.fetch = originalFetch;
    resetApiClientForTests();
  });

  it("sends credentials: omit, X-Requested-With: FinIntel-Mobile, and pins X-Snapshot-ID except health & meta periods", async () => {
    const capturedCalls: Array<{ url: string; init: RequestInit }> = [];

    global.fetch = jest.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input.toString();
      capturedCalls.push({ url, init: init ?? {} });
      if (url.endsWith("/api/v1/health")) {
        return makeJsonResponse(200, { status: "ok" }, { "X-Snapshot-ID": "snap-2026-01" });
      }
      if (url.includes("/api/v2/meta/periods")) {
        return makeJsonResponse(200, { periods: [] }, { "X-Snapshot-ID": "snap-2026-01" });
      }
      return makeJsonResponse(200, { ok: true }, { "X-Snapshot-ID": "snap-2026-01" });
    }) as typeof fetch;

    configureApiAuthHandlers({
      getAccessToken: () => "token-abc",
    });

    const observed: string[] = [];
    const unsubscribe = subscribeObservedSnapshotId((sid) => observed.push(sid), 0);

    // 1. Health check must NOT send X-Pin-Snapshot-ID even if pinned
    setPinnedSnapshotId("snap-old");
    await apiRequest("/api/v1/health");
    const healthHeaders = new Headers(capturedCalls[0].init.headers);
    expect(capturedCalls[0].init.credentials).toBe("omit");
    expect(healthHeaders.get("X-Requested-With")).toBe("FinIntel-Mobile");
    expect(healthHeaders.get("Authorization")).toBe("Bearer token-abc");
    expect(healthHeaders.get("X-Pin-Snapshot-ID")).toBeNull();
    expect(getPinnedSnapshotId()).toBe("snap-2026-01");

    // 2. Meta periods must NOT send X-Pin-Snapshot-ID
    await apiRequest("/api/v2/meta/periods?limit=10");
    const periodsHeaders = new Headers(capturedCalls[1].init.headers);
    expect(capturedCalls[1].init.credentials).toBe("omit");
    expect(periodsHeaders.get("X-Requested-With")).toBe("FinIntel-Mobile");
    expect(periodsHeaders.get("X-Pin-Snapshot-ID")).toBeNull();

    // 3. Analytical read MUST send X-Pin-Snapshot-ID
    await apiRequest("/api/v1/companies/DGC/profile", { method: "POST", body: JSON.stringify({ a: 1 }) });
    const profileHeaders = new Headers(capturedCalls[2].init.headers);
    expect(capturedCalls[2].init.credentials).toBe("omit");
    expect(profileHeaders.get("X-Requested-With")).toBe("FinIntel-Mobile");
    expect(profileHeaders.get("X-Pin-Snapshot-ID")).toBe("snap-2026-01");

    await new Promise((r) => setTimeout(r, 20));
    expect(observed).toEqual(["snap-2026-01"]);
    unsubscribe();
  });

  it("recovers transparently from stale-snapshot 410/404 rollover by clearing pin and retrying once", async () => {
    setPinnedSnapshotId("snap-gc-expired");
    const pinHeadersSeen: Array<string | null> = [];

    global.fetch = jest.fn(async (_input: RequestInfo | URL, init?: RequestInit) => {
      const headers = new Headers(init?.headers);
      const sentPin = headers.get("X-Pin-Snapshot-ID");
      pinHeadersSeen.push(sentPin);

      if (sentPin === "snap-gc-expired") {
        return makeJsonResponse(410, { detail: "Snapshot no longer active" });
      }
      return makeJsonResponse(
        200,
        { ticker: "DGC" },
        { "X-Snapshot-ID": "snap-active-v2" },
      );
    }) as typeof fetch;

    const result = await apiRequest<{ ticker: string }>("/api/v1/companies/DGC/profile");
    expect(result).toEqual({ ticker: "DGC" });
    expect(pinHeadersSeen).toEqual(["snap-gc-expired", null]);
    expect(getPinnedSnapshotId()).toBe("snap-active-v2");
  });

  it("also recovers transparently on stale-snapshot 404 rollover when pin header was sent", async () => {
    setPinnedSnapshotId("snap-gc-404");
    const pinHeadersSeen: Array<string | null> = [];

    global.fetch = jest.fn(async (_input: RequestInfo | URL, init?: RequestInit) => {
      const headers = new Headers(init?.headers);
      const sentPin = headers.get("X-Pin-Snapshot-ID");
      pinHeadersSeen.push(sentPin);

      if (sentPin === "snap-gc-404") {
        return makeJsonResponse(404, { detail: "Snapshot not found" });
      }
      return makeJsonResponse(
        200,
        { ticker: "FPT" },
        { "X-Snapshot-ID": "snap-active-v3" },
      );
    }) as typeof fetch;

    const result = await apiRequest<{ ticker: string }>("/api/v1/companies/FPT/profile");
    expect(result).toEqual({ ticker: "FPT" });
    expect(pinHeadersSeen).toEqual(["snap-gc-404", null]);
    expect(getPinnedSnapshotId()).toBe("snap-active-v3");
  });

  it("triggers ONLY 1 /api/v3/auth/mobile/refresh call on 5 concurrent 401 responses and replays all 5", async () => {
    let currentToken = "stale-token-1";
    let refreshCallCount = 0;
    const authHeadersOnDataCalls: string[] = [];

    global.fetch = jest.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input.toString();
      const headers = new Headers(init?.headers);
      const auth = headers.get("Authorization") ?? "";

      if (url.endsWith("/api/v3/auth/mobile/refresh")) {
        refreshCallCount += 1;
        await new Promise((r) => setTimeout(r, 15));
        currentToken = "fresh-token-2";
        return makeJsonResponse(200, {
          session_token: "fresh-token-2",
          expires_at: "2027-01-01T00:00:00Z",
        });
      }

      authHeadersOnDataCalls.push(auth);
      if (auth === "Bearer stale-token-1") {
        return makeJsonResponse(401, { detail: "Expired" });
      }
      if (auth === "Bearer fresh-token-2") {
        const idx = url.split("/").pop();
        return makeJsonResponse(200, { item: idx });
      }
      return makeJsonResponse(401, { detail: "Unauthorized" });
    }) as typeof fetch;

    configureApiAuthHandlers({
      getAccessToken: () => currentToken,
    });

    const results = await Promise.all([
      apiRequest<{ item: string }>("/api/v3/workspace/1"),
      apiRequest<{ item: string }>("/api/v3/workspace/2"),
      apiRequest<{ item: string }>("/api/v3/workspace/3"),
      apiRequest<{ item: string }>("/api/v3/workspace/4"),
      apiRequest<{ item: string }>("/api/v3/workspace/5"),
    ]);

    expect(refreshCallCount).toBe(1);
    expect(results).toEqual([
      { item: "1" },
      { item: "2" },
      { item: "3" },
      { item: "4" },
      { item: "5" },
    ]);
    expect(authHeadersOnDataCalls.filter((h) => h === "Bearer fresh-token-2")).toHaveLength(5);
  });

  it("triggers at most 1 refresh on 5 concurrent pre-expiry (< 48h) requests and calls onAuthFailure once if refresh fails", async () => {
    let refreshCount = 0;
    let shouldPreRefresh = true;
    const onAuthFailure = jest.fn();

    global.fetch = jest.fn(async (input: RequestInfo | URL) => {
      const url = typeof input === "string" ? input : input.toString();
      return makeJsonResponse(200, { path: url });
    }) as typeof fetch;

    configureApiAuthHandlers({
      getAccessToken: () => "token-live",
      shouldRefreshBeforeRequest: () => shouldPreRefresh,
      refreshAccessToken: async () => {
        refreshCount += 1;
        await new Promise((r) => setTimeout(r, 15));
        shouldPreRefresh = false;
        return "token-renewed";
      },
      onAuthFailure,
    });

    await Promise.all([
      apiRequest("/api/v1/snapshot/overview"),
      apiRequest("/api/v1/snapshot/overview"),
      apiRequest("/api/v1/snapshot/overview"),
      apiRequest("/api/v1/snapshot/overview"),
      apiRequest("/api/v1/snapshot/overview"),
    ]);

    expect(refreshCount).toBe(1);
    expect(onAuthFailure).not.toHaveBeenCalled();

    // Now simulate failed refresh on 401 -> onAuthFailure invoked once per failed flight
    global.fetch = jest.fn(async () => makeJsonResponse(401, { detail: "Invalid" })) as typeof fetch;
    configureApiAuthHandlers({
      getAccessToken: () => "bad-token",
      refreshAccessToken: async () => {
        await new Promise((r) => setTimeout(r, 10));
        return null;
      },
      onAuthFailure,
    });

    const settled = await Promise.allSettled([
      apiRequest("/api/v3/workspace/w1"),
      apiRequest("/api/v3/workspace/w2"),
      apiRequest("/api/v3/workspace/w3"),
    ]);

    expect(settled.every((s) => s.status === "rejected")).toBe(true);
    expect(onAuthFailure).toHaveBeenCalledTimes(1);
    if (settled[0].status === "rejected") {
      expect(settled[0].reason).toBeInstanceOf(ApiError);
      expect((settled[0].reason as ApiError).status).toBe(401);
    }
  });
});

describe("Public-Only Offline Cache Policy & SQLite/Web Persisters", () => {
  beforeEach(async () => {
    mockSqliteStore.clear();
    await clearPersistedCacheStorage();
    await clearWebPersistedCacheStorage();
  });

  it("enforces strict public allowlist and rejects all 7 private domain prefixes", () => {
    expect(PRIVATE_QUERY_PREFIXES).toEqual([
      "auth",
      "workspace",
      "alerts",
      "private-credit",
      "b2b",
      "ops",
      "quota",
    ]);

    for (const priv of PRIVATE_QUERY_PREFIXES) {
      expect(isPublicPersistableQueryKey([priv])).toBe(false);
      expect(isPublicPersistableQueryKey([priv, "detail", 123])).toBe(false);
      expect(isPublicPersistableQueryKey(["company", "DGC", priv])).toBe(false);
    }

    expect(isPublicPersistableQueryKey([])).toBe(false);
    expect(isPublicPersistableQueryKey(["unknown-domain"])).toBe(false);

    for (const pub of PUBLIC_PERSISTABLE_QUERY_PREFIXES) {
      expect(isPublicPersistableQueryKey([pub, "DGC"])).toBe(true);
    }
  });

  it("dehydrates ONLY public queries to SQLite, invalidates on snapshotBuster change, and purges on 401/logout", async () => {
    let activeBuster = "snap-100";
    const persister = createPublicSqlitePersister(() => activeBuster);
    expect(persister.maxAge).toBe(PUBLIC_CACHE_MAX_AGE_MS);
    expect(PUBLIC_CACHE_MAX_AGE_MS).toBe(24 * 60 * 60 * 1000);

    const queryClient = new QueryClient({
      defaultOptions: {
        queries: {
          gcTime: PUBLIC_CACHE_MAX_AGE_MS,
          staleTime: 60_000,
        },
      },
    });

    queryClient.setQueryData(["overview", "latest"], { total_issuers: 700 });
    queryClient.setQueryData(["company", "DGC", "profile"], { ticker: "DGC" });
    queryClient.setQueryData(["auth", "me"], { email: "secret@finintel.vn" });
    queryClient.setQueryData(["workspace", "watchlist"], ["DGC", "FPT"]);
    queryClient.setQueryData(["alerts", "rules"], [{ id: "rule-1" }]);
    queryClient.setQueryData(["private-credit", "memo"], { internal: true });
    queryClient.setQueryData(["b2b", "keys"], ["key-123"]);
    queryClient.setQueryData(["ops", "audit"], ["quarantine"]);
    queryClient.setQueryData(["quota", "usage"], { remaining: 5 });

    await persistQueryClientSave({
      queryClient,
      persister,
      buster: persister.buster,
      dehydrateOptions: persister.dehydrateOptions,
    });

    // Restore into fresh QueryClient with matching snapshotBuster
    const restoredClient = new QueryClient({
      defaultOptions: { queries: { gcTime: Infinity } },
    });
    await persistQueryClientRestore({
      queryClient: restoredClient,
      persister,
      maxAge: persister.maxAge,
      buster: activeBuster,
    });

    expect(restoredClient.getQueryData(["overview", "latest"])).toEqual({ total_issuers: 700 });
    expect(restoredClient.getQueryData(["company", "DGC", "profile"])).toEqual({ ticker: "DGC" });
    for (const priv of PRIVATE_QUERY_PREFIXES) {
      const queries = restoredClient.getQueryCache().findAll({ queryKey: [priv] });
      expect(queries).toHaveLength(0);
    }

    // Snapshot rollover invalidates persisted cache
    activeBuster = "snap-101";
    const rolledClient = new QueryClient({
      defaultOptions: { queries: { gcTime: Infinity } },
    });
    await persistQueryClientRestore({
      queryClient: rolledClient,
      persister,
      maxAge: persister.maxAge,
      buster: activeBuster,
    });
    expect(rolledClient.getQueryData(["overview", "latest"])).toBeUndefined();

    // Expired (> 24h) persisted entry is discarded on restore
    await persister.persistClient({
      timestamp: Date.now() - (PUBLIC_CACHE_MAX_AGE_MS + 1_000),
      buster: activeBuster,
      clientState: {
        queries: [
          {
            queryKey: ["overview", "stale"],
            queryHash: '["overview","stale"]',
            dehydratedAt: Date.now() - (PUBLIC_CACHE_MAX_AGE_MS + 1_000),
            state: {
              data: { stale: true },
              dataUpdateCount: 1,
              dataUpdatedAt: Date.now() - (PUBLIC_CACHE_MAX_AGE_MS + 1_000),
              error: null,
              errorUpdateCount: 0,
              errorUpdatedAt: 0,
              fetchFailureCount: 0,
              fetchFailureReason: null,
              fetchMeta: null,
              isInvalidated: false,
              status: "success",
              fetchStatus: "idle",
            },
          },
          {
            queryKey: ["auth", "leaked"],
            queryHash: '["auth","leaked"]',
            dehydratedAt: Date.now(),
            state: {
              data: { token: "secret" },
              dataUpdateCount: 1,
              dataUpdatedAt: Date.now(),
              error: null,
              errorUpdateCount: 0,
              errorUpdatedAt: 0,
              fetchFailureCount: 0,
              fetchFailureReason: null,
              fetchMeta: null,
              isInvalidated: false,
              status: "success",
              fetchStatus: "idle",
            },
          },
        ],
        mutations: [],
      },
    });
    const storedAfterDirectPersist = Array.from(mockSqliteStore.values())[0]?.payload ?? "";
    expect(storedAfterDirectPersist).not.toContain("secret");
    expect(await persister.restoreClient()).toBeUndefined();

    // Save again under snap-101 then purgeAllClientCaches -> wipes BOTH queryClient and SQLite
    await persistQueryClientSave({
      queryClient,
      persister,
      buster: activeBuster,
      dehydrateOptions: persister.dehydrateOptions,
    });
    expect(mockSqliteStore.size).toBeGreaterThan(0);

    await purgeAllClientCaches(queryClient);
    restoredClient.clear();
    rolledClient.clear();
    expect(queryClient.getQueryCache().getAll()).toHaveLength(0);
    expect(mockSqliteStore.size).toBe(0);
  });

  it("maintains identical public-only + purge contract in sqlite-persister.web.ts", async () => {
    let buster = "snap-web-1";
    const webPersister = createWebPublicPersister(() => buster);

    const qc = new QueryClient({
      defaultOptions: { queries: { gcTime: Infinity } },
    });
    qc.setQueryData(["screener", "default"], [{ ticker: "DGC" }]);
    qc.setQueryData(["auth", "session"], { token: "never-persist" });

    await persistQueryClientSave({
      queryClient: qc,
      persister: webPersister,
      buster: webPersister.buster,
      dehydrateOptions: webPersister.dehydrateOptions,
    });

    const restored = new QueryClient({
      defaultOptions: { queries: { gcTime: Infinity } },
    });
    await persistQueryClientRestore({
      queryClient: restored,
      persister: webPersister,
      maxAge: webPersister.maxAge,
      buster,
    });
    expect(restored.getQueryData(["screener", "default"])).toEqual([{ ticker: "DGC" }]);
    expect(restored.getQueryData(["auth", "session"])).toBeUndefined();

    await purgeAllWebClientCaches(qc);
    restored.clear();
    expect(qc.getQueryCache().getAll()).toHaveLength(0);

    const afterPurge = new QueryClient({
      defaultOptions: { queries: { gcTime: Infinity } },
    });
    await persistQueryClientRestore({
      queryClient: afterPurge,
      persister: webPersister,
      maxAge: webPersister.maxAge,
      buster,
    });
    expect(afterPurge.getQueryData(["screener", "default"])).toBeUndefined();
    afterPurge.clear();
  });
});

describe("NetworkProvider & useNetworkStatus", () => {
  it("tracks online/offline transitions and syncs TanStack onlineManager", async () => {
    let listener: ((state: { isConnected: boolean | null; isInternetReachable: boolean | null; type: string }) => void) | null = null;
    (NetInfo.addEventListener as jest.Mock).mockImplementation((cb) => {
      listener = cb;
      return jest.fn();
    });
    (NetInfo.fetch as jest.Mock).mockResolvedValue({
      type: "wifi",
      isConnected: true,
      isInternetReachable: true,
    });

    const { getByTestId } = render(
      React.createElement(NetworkProvider, null, React.createElement(NetworkProbe)),
    );

    await waitFor(() => {
      expect(getByTestId("net-type").props.children).toBe("wifi");
    });
    expect(getByTestId("net-online").props.children).toBe("true");
    expect(getByTestId("net-offline").props.children).toBe("false");
    expect(onlineManager.isOnline()).toBe(true);

    act(() => {
      listener?.({
        type: "none",
        isConnected: false,
        isInternetReachable: false,
      });
    });

    expect(getByTestId("net-online").props.children).toBe("false");
    expect(getByTestId("net-offline").props.children).toBe("true");
    expect(onlineManager.isOnline()).toBe(false);
  });
});
