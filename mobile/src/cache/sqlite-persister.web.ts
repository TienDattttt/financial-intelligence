import type { QueryClient } from "@tanstack/react-query";

import {
  PUBLIC_CACHE_MAX_AGE_MS,
  PUBLIC_CACHE_STORAGE_KEY,
  buildPublicCachePersister,
  purgeAllClientCachesWithAdapter,
  type CreatePublicPersisterOptions,
  type PublicCachePersister,
  type PublicCacheStorageAdapter,
} from "./persister-core";

export { PUBLIC_CACHE_MAX_AGE_MS, PUBLIC_CACHE_STORAGE_KEY };
export type { CreatePublicPersisterOptions, PublicCachePersister };

const memoryFallbackStore = new Map<string, string>();
const trackedKeys = new Set<string>([PUBLIC_CACHE_STORAGE_KEY]);

function getSafeWebStorage(): Storage | null {
  try {
    if (
      typeof window !== "undefined" &&
      typeof document !== "undefined" &&
      window.localStorage
    ) {
      return window.localStorage;
    }
  } catch {
    // Restricted browser storage falls back to in-memory map.
  }
  return null;
}

const webStorageAdapter: PublicCacheStorageAdapter = {
  async getItem(key: string): Promise<string | null> {
    trackedKeys.add(key);
    const storage = getSafeWebStorage();
    if (storage) {
      try {
        const stored = storage.getItem(key);
        if (stored !== null) {
          return stored;
        }
      } catch {
        // Fall through to in-memory fallback.
      }
    }
    return memoryFallbackStore.get(key) ?? null;
  },

  async setItem(
    key: string,
    payload: string,
    _buster: string,
    _updatedAt: number,
  ): Promise<void> {
    trackedKeys.add(key);
    memoryFallbackStore.set(key, payload);
    const storage = getSafeWebStorage();
    if (storage) {
      try {
        storage.setItem(key, payload);
      } catch {
        // Evict stale localStorage value before falling back to in-memory cache.
        try {
          storage.removeItem(key);
        } catch {
          // Ignore restricted web storage errors.
        }
      }
    }
  },

  async removeItem(key: string): Promise<void> {
    memoryFallbackStore.delete(key);
    const storage = getSafeWebStorage();
    if (storage) {
      try {
        storage.removeItem(key);
      } catch {
        // Ignore restricted web storage errors.
      }
    }
  },

  async clearAll(): Promise<void> {
    memoryFallbackStore.clear();
    const storage = getSafeWebStorage();
    if (storage) {
      for (const key of trackedKeys) {
        try {
          storage.removeItem(key);
        } catch {
          // Ignore restricted web storage errors.
        }
      }
    }
  },
};

export function createPublicSqlitePersister(
  getBuster: () => string | null | undefined,
  options?: CreatePublicPersisterOptions,
): PublicCachePersister {
  return buildPublicCachePersister(webStorageAdapter, getBuster, options);
}

export async function clearPersistedCacheStorage(): Promise<void> {
  await webStorageAdapter.clearAll();
}

export async function purgeAllClientCaches(queryClient?: QueryClient): Promise<void> {
  await purgeAllClientCachesWithAdapter(webStorageAdapter, queryClient);
}
