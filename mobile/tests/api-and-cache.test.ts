import React from "react";
import { Text, View } from "react-native";
import { act, render, waitFor } from "@testing-library/react-native";
import NetInfo from "@react-native-community/netinfo";
import { openDatabaseAsync } from "expo-sqlite";
import { QueryClient, QueryObserver, onlineManager } from "@tanstack/react-query";
import {
  persistQueryClientRestore,
  persistQueryClientSave,
  persistQueryClientSubscribe,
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
  shouldRetryQuery,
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
  resetSqlitePersisterForTests,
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
const mockSqliteWriteHistory: Array<{ payload: string; buster: string }> = [];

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
        mockSqliteWriteHistory.push({ payload, buster });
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

  it("aborts immediately on < 48h pre-refresh auth rejection (1 refresh, 1 onAuthFailure) and preserves session on transient error", async () => {
    const fetchMock = jest.fn(async () => makeJsonResponse(200, { ok: true }));
    global.fetch = fetchMock as typeof fetch;

    const onAuthFailure = jest.fn();
    let refreshAttempts = 0;

    // 1. Confirmed auth rejection during <48h pre-refresh
    configureApiAuthHandlers({
      getAccessToken: () => "expiring-soon-token",
      shouldRefreshBeforeRequest: () => true,
      refreshAccessToken: async () => {
        refreshAttempts += 1;
        return null;
      },
      onAuthFailure,
    });

    await expect(apiRequest("/api/v3/workspace/items")).rejects.toMatchObject({
      status: 401,
    });
    expect(refreshAttempts).toBe(1);
    expect(onAuthFailure).toHaveBeenCalledTimes(1);
    expect(fetchMock).not.toHaveBeenCalled();

    // 2. Transient network error during <48h pre-refresh must NOT call onAuthFailure and proceeds with unexpired token
    onAuthFailure.mockClear();
    refreshAttempts = 0;
    configureApiAuthHandlers({
      getAccessToken: () => "still-valid-token",
      shouldRefreshBeforeRequest: () => true,
      refreshAccessToken: async () => {
        refreshAttempts += 1;
        throw new TypeError("Network request failed");
      },
      onAuthFailure,
    });

    const okRes = await apiRequest<{ ok: boolean }>("/api/v1/snapshot/overview");
    expect(okRes).toEqual({ ok: true });
    expect(refreshAttempts).toBe(1);
    expect(onAuthFailure).not.toHaveBeenCalled();
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const sentAuth = new Headers(
      (fetchMock.mock.calls[0] as unknown as [string, RequestInit])[1].headers,
    ).get("Authorization");
    expect(sentAuth).toBe("Bearer still-valid-token");
  });

  it("overwrites explicit init.headers Authorization on 401 replay and skips refresh/onAuthFailure on Guest 401", async () => {
    const seenAuthHeaders: Array<string | null> = [];
    let refreshCount = 0;
    const onAuthFailure = jest.fn();

    global.fetch = jest.fn(async (_input: RequestInfo | URL, init?: RequestInit) => {
      const headers = new Headers(init?.headers);
      const auth = headers.get("Authorization");
      seenAuthHeaders.push(auth);
      if (auth === "Bearer refreshed-token") {
        return makeJsonResponse(200, { replayed: true });
      }
      return makeJsonResponse(401, { detail: "Unauthorized" });
    }) as typeof fetch;

    configureApiAuthHandlers({
      getAccessToken: () => "stale-from-store",
      refreshAccessToken: async () => {
        refreshCount += 1;
        return "refreshed-token";
      },
      onAuthFailure,
    });

    const replayed = await apiRequest<{ replayed: boolean }>("/api/v3/workspace/me", {
      headers: { Authorization: "Bearer explicit-stale-header" },
    });
    expect(replayed).toEqual({ replayed: true });
    expect(refreshCount).toBe(1);
    expect(seenAuthHeaders).toEqual([
      "Bearer explicit-stale-header",
      "Bearer refreshed-token",
    ]);

    // Guest 401 (no Authorization header) must NOT invoke refreshAccessToken or onAuthFailure
    refreshCount = 0;
    configureApiAuthHandlers({
      getAccessToken: () => null,
      refreshAccessToken: async () => {
        refreshCount += 1;
        return "should-not-run";
      },
      onAuthFailure,
    });

    await expect(apiRequest("/api/v3/workspace/me")).rejects.toMatchObject({
      status: 401,
    });
    expect(refreshCount).toBe(0);
    expect(onAuthFailure).not.toHaveBeenCalled();
  });

  it("never replays failedToken on staggered 401s when getAccessToken lags behind rotation", async () => {
    let storeToken = "stale-1";
    let refreshCalls = 0;
    const rotatedTokens: string[] = [];
    const seenAuthHeaders: string[] = [];

    global.fetch = jest.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input.toString();
      const headers = new Headers(init?.headers);
      const auth = headers.get("Authorization") ?? "";
      seenAuthHeaders.push(auth);

      if (url.endsWith("/req-slow") && auth === "Bearer stale-1") {
        // Return 401 AFTER req-fast has already finished refreshing
        await new Promise((r) => setTimeout(r, 35));
        return makeJsonResponse(401, { detail: "Expired" });
      }
      if (auth === "Bearer stale-1") {
        return makeJsonResponse(401, { detail: "Expired" });
      }
      if (auth === "Bearer fresh-2") {
        return makeJsonResponse(200, { ok: url });
      }
      return makeJsonResponse(401, { detail: "Unauthorized" });
    }) as typeof fetch;

    // Deliberately keep getAccessToken returning "stale-1" (lagging store update)
    configureApiAuthHandlers({
      getAccessToken: () => storeToken,
      refreshAccessToken: async () => {
        refreshCalls += 1;
        await new Promise((r) => setTimeout(r, 10));
        return "fresh-2";
      },
      onTokensRotated: (nextToken) => {
        rotatedTokens.push(nextToken);
      },
    });

    const [fastRes, slowRes] = await Promise.all([
      apiRequest<{ ok: string }>("/req-fast"),
      apiRequest<{ ok: string }>("/req-slow"),
    ]);

    expect(refreshCalls).toBe(1);
    expect(rotatedTokens).toEqual(["fresh-2"]);
    expect(fastRes.ok).toContain("/req-fast");
    expect(slowRes.ok).toContain("/req-slow");
    expect(seenAuthHeaders.filter((h) => h === "Bearer fresh-2")).toHaveLength(2);
    expect(seenAuthHeaders.filter((h) => h === "Bearer stale-1")).toHaveLength(2);
    void storeToken;
  });

  it("clears lastRefreshedToken on onAuthFailure so a delayed 401 never resurrects fresh-2, and isolates onTokensRotated errors", async () => {
    let storeToken: string | null = "stale-1";
    let refreshStep = 0;
    const seenAuthHeaders: string[] = [];
    const onAuthFailure = jest.fn(() => {
      storeToken = null;
    });

    global.fetch = jest.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input.toString();
      const auth = new Headers(init?.headers).get("Authorization") ?? "";
      seenAuthHeaders.push(auth);

      if (url.endsWith("/delayed-req") && auth === "Bearer stale-1") {
        // Delay so epoch 0->1 refresh AND subsequent auth failure both finish first
        await new Promise((r) => setTimeout(r, 45));
        return makeJsonResponse(401, { detail: "Expired" });
      }
      if (url.endsWith("/fast-req") && auth === "Bearer fresh-2") {
        return makeJsonResponse(200, { ok: true });
      }
      return makeJsonResponse(401, { detail: "Unauthorized" });
    }) as typeof fetch;

    configureApiAuthHandlers({
      getAccessToken: () => storeToken,
      refreshAccessToken: async () => {
        refreshStep += 1;
        if (refreshStep === 1) {
          storeToken = "fresh-2";
          return "fresh-2";
        }
        return null;
      },
      onTokensRotated: () => {
        // Storage callback failure must NOT leave refreshEpoch broken or crash replay
        throw new Error("Keychain write failed");
      },
      onAuthFailure,
    });

    // Launch delayed request at epoch 0 alongside fast request
    const delayedPromise = apiRequest("/delayed-req");
    await apiRequest("/fast-req");
    // Now fast-req succeeded with fresh-2 despite onTokensRotated throwing.
    // Next, fresh-2 fails 401 -> refresh returns null -> onAuthFailure clears storeToken to null.
    await expect(apiRequest("/revoke-check")).rejects.toMatchObject({ status: 401 });
    expect(onAuthFailure).toHaveBeenCalledTimes(1);
    expect(storeToken).toBeNull();

    // Delayed 401 from epoch 0 finishes AFTER onAuthFailure -> MUST NOT replay "fresh-2"!
    seenAuthHeaders.length = 0;
    await expect(delayedPromise).rejects.toMatchObject({ status: 401 });
    expect(seenAuthHeaders).not.toContain("Bearer fresh-2");
  });
});

describe("Public-Only Offline Cache Policy & SQLite/Web Persisters", () => {
  beforeEach(async () => {
    mockSqliteStore.clear();
    mockSqliteWriteHistory.length = 0;
    resetSqlitePersisterForTests();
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

  it("hydrates offline cold-start when pinnedSnapshotId is null and invalidates cleanly on subsequent snapshot rollover", async () => {
    let pinnedSnapshot: string | null = "snap-2026-01";
    const onlinePersister = createPublicSqlitePersister(() => pinnedSnapshot);

    const onlineClient = new QueryClient({
      defaultOptions: { queries: { gcTime: Infinity } },
    });
    onlineClient.setQueryData(["overview", "latest"], { total_issuers: 712 });

    await persistQueryClientSave({
      queryClient: onlineClient,
      ...onlinePersister.persistOptions,
    });
    onlineClient.clear();

    // Cold-start offline boot: pinnedSnapshot is null -> persistOptions.buster is ""
    pinnedSnapshot = null;
    const coldPersister = createPublicSqlitePersister(() => pinnedSnapshot);
    expect(coldPersister.persistOptions.buster).toBe("");

    const coldClient = new QueryClient({
      defaultOptions: { queries: { gcTime: Infinity } },
    });
    await persistQueryClientRestore({
      queryClient: coldClient,
      ...coldPersister.persistOptions,
    });

    // Offline hydration MUST succeed and remember the stored snapshot ID
    expect(coldClient.getQueryData(["overview", "latest"])).toEqual({ total_issuers: 712 });
    expect(coldPersister.getLastRestoredSnapshotId()).toBe("snap-2026-01");

    // When online response arrives with a different X-Snapshot-ID, invalidate stale public queries & clear old blob
    const invalidateSpy = jest.spyOn(coldClient, "invalidateQueries");
    pinnedSnapshot = "snap-2026-02";
    const rolled = await coldPersister.reconcileObservedSnapshot(coldClient, "snap-2026-02");
    expect(rolled).toBe(true);
    expect(invalidateSpy).toHaveBeenCalledTimes(1);
    expect(coldPersister.getLastRestoredSnapshotId()).toBe("snap-2026-02");
    expect(mockSqliteStore.size).toBe(0);

    // Subsequent save (even with stale "" mount buster) tags the blob with live "snap-2026-02"
    coldClient.setQueryData(["overview", "latest"], { total_issuers: 725 });
    await persistQueryClientSave({
      queryClient: coldClient,
      persister: coldPersister,
      buster: "",
      dehydrateOptions: coldPersister.dehydrateOptions,
    });
    const savedRow = Array.from(mockSqliteStore.values())[0];
    expect(savedRow?.buster).toBe("snap-2026-02");

    invalidateSpy.mockRestore();
    coldClient.clear();
  });

  it("prevents persistQueryClientSubscribe from re-persisting stale old-snapshot data under nextSnapshotId and resets snapshot state on purge", async () => {
    let pinnedSnapshot: string | null = "snap-old";
    const persister = createPublicSqlitePersister(() => pinnedSnapshot);

    const qc = new QueryClient({
      defaultOptions: { queries: { gcTime: Infinity } },
    });

    // Active observer keeps ["overview", "active"] active while ["screener", "inactive"] is inactive
    let resolveRefetch!: (val: { snapshot: string }) => void;
    const refetchPromise = new Promise<{ snapshot: string }>((resolve) => {
      resolveRefetch = resolve;
    });
    const observer = new QueryObserver(qc, {
      queryKey: ["overview", "active"],
      queryFn: () => refetchPromise,
      staleTime: 60_000,
    });
    qc.setQueryData(["overview", "active"], { snapshot: "old-active" });
    qc.setQueryData(["screener", "inactive"], { snapshot: "old-inactive" });
    const unsubscribeObserver = observer.subscribe(() => undefined);

    await persistQueryClientSave({
      queryClient: qc,
      ...persister.persistOptions,
    });
    // Drain TanStack notifyManager setup tick before mounting rollover subscriber
    await new Promise((r) => setTimeout(r, 15));
    expect(mockSqliteStore.size).toBe(1);
    expect(persister.getLastRestoredSnapshotId()).toBe("snap-old");

    const unsubscribePersist = persistQueryClientSubscribe({
      queryClient: qc,
      ...persister.persistOptions,
    });

    // Clear write log right before rollover so we assert 0 stale writes during reconcile
    mockSqliteWriteHistory.length = 0;
    const persistSpy = jest.spyOn(persister.persister, "persistClient");

    // Roll forward to snap-new while subscriber is mounted
    pinnedSnapshot = "snap-new";
    const rolled = await persister.reconcileObservedSnapshot(qc, "snap-new");
    expect(rolled).toBe(true);

    // Inactive old query was removed, active query is invalidated, and SQLite MUST NOT re-persist old data under snap-new
    expect(qc.getQueryData(["screener", "inactive"])).toBeUndefined();
    expect(qc.getQueryState(["overview", "active"])?.isInvalidated).toBe(true);
    await new Promise((r) => setTimeout(r, 15));
    expect(mockSqliteStore.size).toBe(0);
    expect(mockSqliteWriteHistory).toHaveLength(0);
    for (const call of persistSpy.mock.calls) {
      expect(call[0].clientState.queries).toHaveLength(0);
    }

    // Once new snapshot data actually succeeds, it persists cleanly under snap-new
    resolveRefetch({ snapshot: "new-active" });
    await new Promise((r) => setTimeout(r, 15));
    expect(mockSqliteWriteHistory).toHaveLength(1);
    expect(mockSqliteWriteHistory[0]?.buster).toBe("snap-new");
    expect(mockSqliteWriteHistory[0]?.payload).toContain("new-active");
    expect(mockSqliteWriteHistory[0]?.payload).not.toContain("old-active");
    const newRow = Array.from(mockSqliteStore.values())[0];
    expect(newRow?.buster).toBe("snap-new");
    expect(newRow?.payload).toContain("new-active");
    expect(newRow?.payload).not.toContain("old-active");

    persistSpy.mockRestore();

    // purgeAllClientCaches resets lastRestoredSnapshotId to null
    await purgeAllClientCaches(qc);
    expect(persister.getLastRestoredSnapshotId()).toBeNull();

    unsubscribePersist();
    unsubscribeObserver();
    qc.clear();
  });

  it("handles real web localStorage read/write/clear and evicts stale localStorage on QuotaExceededError", async () => {
    const backing = new Map<string, string>();
    let throwQuotaOnSet = false;
    const removedKeys: string[] = [];

    const fakeStorage = {
      getItem: (k: string) => backing.get(k) ?? null,
      setItem: (k: string, v: string) => {
        if (throwQuotaOnSet) {
          throw new Error("QuotaExceededError");
        }
        backing.set(k, v);
      },
      removeItem: (k: string) => {
        removedKeys.push(k);
        backing.delete(k);
      },
      clear: () => backing.clear(),
      key: () => null,
      length: 0,
    };

    const g = globalThis as unknown as {
      window?: Record<string, unknown>;
      document?: Record<string, unknown>;
    };
    const prevWindow = g.window;
    const prevDocument = g.document;
    const prevWindowLocalStorage =
      prevWindow && Object.getOwnPropertyDescriptor(prevWindow, "localStorage");

    try {
      if (g.window) {
        Object.defineProperty(g.window, "localStorage", {
          configurable: true,
          value: fakeStorage,
        });
      } else {
        g.window = { localStorage: fakeStorage };
      }
      if (!g.document) {
        g.document = {};
      }

      const webPersister = createWebPublicPersister(() => "snap-web-quota");
      const qc = new QueryClient({
        defaultOptions: { queries: { gcTime: Infinity } },
      });
      qc.setQueryData(["overview", "v1"], { count: 10 });

      await persistQueryClientSave({
        queryClient: qc,
        ...webPersister.persistOptions,
      });
      expect(backing.size).toBe(1);
      expect(Array.from(backing.values())[0]).toContain("snap-web-quota");

      // Now trigger QuotaExceededError on write -> must remove stale localStorage key and serve fresh memory value
      throwQuotaOnSet = true;
      qc.setQueryData(["overview", "v1"], { count: 99 });
      await persistQueryClientSave({
        queryClient: qc,
        ...webPersister.persistOptions,
      });
      expect(removedKeys.length).toBeGreaterThan(0);
      expect(backing.size).toBe(0);

      const restored = new QueryClient({
        defaultOptions: { queries: { gcTime: Infinity } },
      });
      await persistQueryClientRestore({
        queryClient: restored,
        ...webPersister.persistOptions,
      });
      expect(restored.getQueryData(["overview", "v1"])).toEqual({ count: 99 });

      await purgeAllWebClientCaches(qc);
      restored.clear();
    } finally {
      if (prevWindow === undefined) {
        delete g.window;
      } else if (prevWindowLocalStorage) {
        Object.defineProperty(prevWindow, "localStorage", prevWindowLocalStorage);
      } else {
        delete (prevWindow as { localStorage?: unknown }).localStorage;
      }
      if (prevDocument === undefined) {
        delete g.document;
      } else {
        g.document = prevDocument;
      }
    }
  });

  it("recovers from transient SQLite openDatabaseAsync init failure instead of latching rejected promise", async () => {
    resetSqlitePersisterForTests();
    (openDatabaseAsync as jest.Mock).mockRejectedValueOnce(
      new Error("Transient SQLite lock"),
    );

    const persister = createPublicSqlitePersister(() => "snap-recover");
    await expect(persister.restoreClient()).rejects.toThrow("Transient SQLite lock");

    // Next attempt must retry openDatabaseAsync cleanly and succeed
    const qc = new QueryClient({
      defaultOptions: { queries: { gcTime: Infinity } },
    });
    qc.setQueryData(["overview", "ok"], { recovered: true });
    await persistQueryClientSave({
      queryClient: qc,
      ...persister.persistOptions,
    });

    const restored = new QueryClient({
      defaultOptions: { queries: { gcTime: Infinity } },
    });
    await persistQueryClientRestore({
      queryClient: restored,
      ...persister.persistOptions,
    });
    expect(restored.getQueryData(["overview", "ok"])).toEqual({ recovered: true });
    qc.clear();
    restored.clear();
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

describe("shouldRetryQuery 4xx guard", () => {
  it("stops retries immediately on non-transient 4xx ApiError and retries transient 408/429/5xx up to 2 times", () => {
    expect(shouldRetryQuery(0, new ApiError(400, "Bad Request"))).toBe(false);
    expect(shouldRetryQuery(0, new ApiError(401, "Unauthorized"))).toBe(false);
    expect(shouldRetryQuery(0, new ApiError(403, "Forbidden"))).toBe(false);
    expect(shouldRetryQuery(0, new ApiError(404, "Not Found"))).toBe(false);
    expect(shouldRetryQuery(0, new ApiError(422, "Unprocessable Entity"))).toBe(false);

    expect(shouldRetryQuery(0, new ApiError(408, "Timeout"))).toBe(true);
    expect(shouldRetryQuery(1, new ApiError(429, "Rate limited"))).toBe(true);
    expect(shouldRetryQuery(2, new ApiError(429, "Rate limited"))).toBe(false);
    expect(shouldRetryQuery(0, new ApiError(503, "Service Unavailable"))).toBe(true);
    expect(shouldRetryQuery(1, new Error("Network failure"))).toBe(true);
    expect(shouldRetryQuery(2, new Error("Network failure"))).toBe(false);
  });
});
