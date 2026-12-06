import type { DehydrateOptions, Query, QueryClient } from "@tanstack/react-query";
import type {
  PersistQueryClientOptions,
  PersistedClient,
  Persister,
} from "@tanstack/react-query-persist-client";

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
}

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

  const resolveBuster = (): string => {
    const raw = getBuster();
    return typeof raw === "string" ? raw.trim() : "";
  };

  const dehydrateOptions: DehydrateOptions = {
    shouldDehydrateMutation: () => false,
    shouldDehydrateQuery: (query: Query) =>
      query.state.status === "success" && isPublicPersistableQueryKey(query.queryKey),
  };

  const persistClient = async (persistedClient: PersistedClient): Promise<void> => {
    const effectiveBuster = persistedClient.buster || resolveBuster();
    const sanitized = sanitizePersistedClient(persistedClient, effectiveBuster);
    if (sanitized.clientState.queries.length === 0) {
      await adapter.removeItem(storageKey);
      return;
    }
    await adapter.setItem(
      storageKey,
      JSON.stringify(sanitized),
      effectiveBuster,
      sanitized.timestamp,
    );
  };

  const restoreClient = async (): Promise<PersistedClient | undefined> => {
    const raw = await adapter.getItem(storageKey);
    if (!raw) {
      return undefined;
    }

    let parsed: PersistedClient;
    try {
      parsed = JSON.parse(raw) as PersistedClient;
    } catch {
      await adapter.removeItem(storageKey);
      return undefined;
    }

    const currentBuster = resolveBuster();
    const storedBuster = typeof parsed.buster === "string" ? parsed.buster : "";
    if (currentBuster && storedBuster !== currentBuster) {
      await adapter.removeItem(storageKey);
      return undefined;
    }

    if (
      typeof parsed.timestamp !== "number" ||
      Date.now() - parsed.timestamp > maxAge
    ) {
      await adapter.removeItem(storageKey);
      return undefined;
    }

    const sanitized = sanitizePersistedClient(parsed, storedBuster);
    if (sanitized.clientState.queries.length === 0) {
      await adapter.removeItem(storageKey);
      return undefined;
    }

    return sanitized;
  };

  const removeClient = async (): Promise<void> => {
    await adapter.removeItem(storageKey);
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
  };
}

export async function purgeAllClientCachesWithAdapter(
  adapter: PublicCacheStorageAdapter,
  queryClient?: QueryClient,
): Promise<void> {
  if (queryClient) {
    await queryClient.cancelQueries();
    queryClient.getQueryCache().clear();
    queryClient.getMutationCache().clear();
    queryClient.clear();
  }
  await adapter.clearAll();
}
