import {
  type DehydrateOptions,
  type Query,
  type QueryClient,
  notifyManager,
} from "@tanstack/react-query";
import type {
  PersistQueryClientOptions,
  PersistedClient,
  Persister,
} from "@tanstack/react-query-persist-client";

import { subscribeObservedSnapshotId } from "@/api/client";
import { isPublicPersistableQueryKey } from "./public-cache-policy";

export const PUBLIC_CACHE_MAX_AGE_MS = 24 * 60 * 60 * 1000;
export const PUBLIC_CACHE_STORAGE_KEY = "finintel_public_query_cache_v1";

export interface PublicCacheStorageAdapter {
  getItem: (key: string) => Promise<string | null>;
  setItem: (key: string, payload: string, buster: string, updatedAt: number) => Promise<void>;
  removeItem: (key: string) => Promise<void>;
  clearAll: () => Promise<void>;
}

export interface CreatePublicPersisterOptions {
  maxAge?: number;
  key?: string;
}

export interface PublicCachePersister extends Persister {
  readonly persister: Persister;
  readonly maxAge: number;
  readonly buster: string;
  readonly dehydrateOptions: DehydrateOptions;
  readonly persistOptions: Omit<PersistQueryClientOptions, "queryClient">;
  readonly getLastRestoredSnapshotId: () => string | null;
  readonly reconcileObservedSnapshot: (
    queryClient: QueryClient,
    observedSnapshotId: string | null | undefined,
  ) => Promise<boolean>;
  readonly attachSnapshotRollover: (queryClient: QueryClient) => () => void;
}

let purgeGeneration = 0;

function sanitizePersistedClient(
  client: PersistedClient,
  effectiveBuster: string,
): PersistedClient {
  const safeQueries = Array.isArray(client.clientState?.queries)
    ? client.clientState.queries.filter((q) => isPublicPersistableQueryKey(q.queryKey))
    : [];

  return {
    timestamp: typeof client.timestamp === "number" ? client.timestamp : Date.now(),
    buster: effectiveBuster,
    clientState: {
      queries: safeQueries,
      mutations: [],
    },
  };
}

export function buildPublicCachePersister(
  adapter: PublicCacheStorageAdapter,
  getBuster: () => string | null | undefined,
  options?: CreatePublicPersisterOptions,
): PublicCachePersister {
  const maxAge = options?.maxAge ?? PUBLIC_CACHE_MAX_AGE_MS;
  const storageKey = options?.key ?? PUBLIC_CACHE_STORAGE_KEY;
  let lastRestoredSnapshotId: string | null = null;
  let localPurgeGen = purgeGeneration;
  let isReconcilingSnapshot = false;

  const syncPurgeGeneration = (): void => {
    if (localPurgeGen !== purgeGeneration) {
      lastRestoredSnapshotId = null;
      localPurgeGen = purgeGeneration;
    }
  };

  const resolveBuster = (): string => {
    const raw = getBuster();
    return typeof raw === "string" ? raw.trim() : "";
  };

  const dehydrateOptions: DehydrateOptions = {
    shouldDehydrateMutation: () => false,
    shouldDehydrateQuery: (query: Query) =>
      !isReconcilingSnapshot &&
      query.state.status === "success" &&
      !query.state.isInvalidated &&
      isPublicPersistableQueryKey(query.queryKey),
  };

  const persistClient = async (persistedClient: PersistedClient): Promise<void> => {
    if (isReconcilingSnapshot) {
      return;
    }
    syncPurgeGeneration();
    const liveBuster = resolveBuster();
    const effectiveBuster =
      liveBuster || lastRestoredSnapshotId || persistedClient.buster || "";
    const sanitized = sanitizePersistedClient(persistedClient, effectiveBuster);
    if (sanitized.clientState.queries.length === 0) {
      await adapter.removeItem(storageKey);
      return;
    }
    if (effectiveBuster) {
      lastRestoredSnapshotId = effectiveBuster;
    }
    await adapter.setItem(
      storageKey,
      JSON.stringify(sanitized),
      effectiveBuster,
      sanitized.timestamp,
    );
  };

  const restoreClient = async (): Promise<PersistedClient | undefined> => {
    syncPurgeGeneration();
    const raw = await adapter.getItem(storageKey);
    if (!raw) {
      lastRestoredSnapshotId = null;
      return undefined;
    }

    let parsed: PersistedClient;
    try {
      parsed = JSON.parse(raw) as PersistedClient;
    } catch {
      lastRestoredSnapshotId = null;
      await adapter.removeItem(storageKey);
      return undefined;
    }

    const currentBuster = resolveBuster();
    const storedBuster = typeof parsed.buster === "string" ? parsed.buster.trim() : "";

    if (currentBuster && storedBuster !== currentBuster) {
      lastRestoredSnapshotId = null;
      await adapter.removeItem(storageKey);
      return undefined;
    }

    if (
      typeof parsed.timestamp !== "number" ||
      Date.now() - parsed.timestamp > maxAge
    ) {
      lastRestoredSnapshotId = null;
      await adapter.removeItem(storageKey);
      return undefined;
    }

    // Track stored snapshot ID for rollover reconciliation while aligning returned
    // buster with currentBuster ("") on cold-start/offline boots so TanStack hydrates.
    lastRestoredSnapshotId = storedBuster || null;
    const alignedBuster = currentBuster || "";
    const sanitized = sanitizePersistedClient(parsed, alignedBuster);
    if (sanitized.clientState.queries.length === 0) {
      lastRestoredSnapshotId = null;
      await adapter.removeItem(storageKey);
      return undefined;
    }

    return sanitized;
  };

  const removeClient = async (): Promise<void> => {
    syncPurgeGeneration();
    lastRestoredSnapshotId = null;
    await adapter.removeItem(storageKey);
  };

  const reconcileObservedSnapshot = async (
    queryClient: QueryClient,
    observedSnapshotId: string | null | undefined,
  ): Promise<boolean> => {
    syncPurgeGeneration();
    const nextSnapshotId =
      typeof observedSnapshotId === "string" ? observedSnapshotId.trim() : "";
    if (!nextSnapshotId) {
      return false;
    }
    if (lastRestoredSnapshotId && lastRestoredSnapshotId !== nextSnapshotId) {
      lastRestoredSnapshotId = nextSnapshotId;
      isReconcilingSnapshot = true;
      try {
        await adapter.removeItem(storageKey);
        notifyManager.batch(() => {
          void queryClient.invalidateQueries({
            predicate: (query) => isPublicPersistableQueryKey(query.queryKey),
          });
          queryClient.removeQueries({
            type: "inactive",
            predicate: (query) => isPublicPersistableQueryKey(query.queryKey),
          });
        });
      } finally {
        isReconcilingSnapshot = false;
      }
      return true;
    }
    lastRestoredSnapshotId = nextSnapshotId;
    return false;
  };

  const attachSnapshotRollover = (queryClient: QueryClient): (() => void) => {
    return subscribeObservedSnapshotId((observedSnapshotId) => {
      void reconcileObservedSnapshot(queryClient, observedSnapshotId);
    }, 0);
  };

  const persister: Persister = {
    persistClient,
    restoreClient,
    removeClient,
  };

  return {
    persister,
    persistClient,
    restoreClient,
    removeClient,
    maxAge,
    get buster(): string {
      return resolveBuster();
    },
    dehydrateOptions,
    get persistOptions(): Omit<PersistQueryClientOptions, "queryClient"> {
      return {
        persister,
        maxAge,
        buster: resolveBuster(),
        dehydrateOptions,
      };
    },
    getLastRestoredSnapshotId: () => {
      syncPurgeGeneration();
      return lastRestoredSnapshotId;
    },
    reconcileObservedSnapshot,
    attachSnapshotRollover,
  };
}

export async function purgeAllClientCachesWithAdapter(
  adapter: PublicCacheStorageAdapter,
  queryClient?: QueryClient,
): Promise<void> {
  purgeGeneration += 1;
  if (queryClient) {
    await queryClient.cancelQueries();
    queryClient.getQueryCache().clear();
    queryClient.getMutationCache().clear();
    queryClient.clear();
  }
  await adapter.clearAll();
}
