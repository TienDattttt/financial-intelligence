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

import { ApiError, shouldRetryQuery } from "@/api/client";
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

describe("Public-Only Offline Cache Policy & SQLite/Web Persisters", () => {
  beforeEach(async () => {
    mockSqliteStore.clear();
    mockSqliteWriteHistory.length = 0;
    resetSqlitePersisterForTests();
    await clearPersistedCacheStorage();
    await clearWebPersistedCacheStorage();
  });

  it("enforces strict public allowlist and rejects all 10 private domain prefixes", () => {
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
    const buster = "snap-web-1";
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

    expect(coldClient.getQueryData(["overview", "latest"])).toEqual({ total_issuers: 712 });
    expect(coldPersister.getLastRestoredSnapshotId()).toBe("snap-2026-01");

    const invalidateSpy = jest.spyOn(coldClient, "invalidateQueries");
    pinnedSnapshot = "snap-2026-02";
    const rolled = await coldPersister.reconcileObservedSnapshot(coldClient, "snap-2026-02");
    expect(rolled).toBe(true);
    expect(invalidateSpy).toHaveBeenCalledTimes(1);
    expect(coldPersister.getLastRestoredSnapshotId()).toBe("snap-2026-02");
    expect(mockSqliteStore.size).toBe(0);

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
    await new Promise((r) => setTimeout(r, 15));
    expect(mockSqliteStore.size).toBe(1);
    expect(persister.getLastRestoredSnapshotId()).toBe("snap-old");

    const unsubscribePersist = persistQueryClientSubscribe({
      queryClient: qc,
      ...persister.persistOptions,
    });

    mockSqliteWriteHistory.length = 0;
    const persistSpy = jest.spyOn(persister.persister, "persistClient");

    pinnedSnapshot = "snap-new";
    const rolled = await persister.reconcileObservedSnapshot(qc, "snap-new");
    expect(rolled).toBe(true);

    expect(qc.getQueryData(["screener", "inactive"])).toBeUndefined();
    expect(qc.getQueryState(["overview", "active"])?.isInvalidated).toBe(true);
    await new Promise((r) => setTimeout(r, 15));
    expect(mockSqliteStore.size).toBe(0);
    expect(mockSqliteWriteHistory).toHaveLength(0);
    for (const call of persistSpy.mock.calls) {
      expect(call[0].clientState.queries).toHaveLength(0);
    }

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

    const { getByTestId } = await render(
      React.createElement(NetworkProvider, null, React.createElement(NetworkProbe)),
    );

    await waitFor(() => {
      expect(getByTestId("net-type").props.children).toBe("wifi");
    });
    expect(getByTestId("net-online").props.children).toBe("true");
    expect(getByTestId("net-offline").props.children).toBe("false");
    expect(onlineManager.isOnline()).toBe(true);

    await act(() => {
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
