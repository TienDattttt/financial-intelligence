import type { QueryClient } from "@tanstack/react-query";
import { openDatabaseAsync, type SQLiteDatabase } from "expo-sqlite";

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

const SQLITE_DB_NAME = "finintel_public_cache.db";

let dbPromise: Promise<SQLiteDatabase> | null = null;

async function getDatabase(): Promise<SQLiteDatabase> {
  if (!dbPromise) {
    dbPromise = (async () => {
      const db = await openDatabaseAsync(SQLITE_DB_NAME);
      await db.execAsync(
        "CREATE TABLE IF NOT EXISTS public_query_cache (" +
          "cache_key TEXT PRIMARY KEY NOT NULL, " +
          "payload TEXT NOT NULL, " +
          "buster TEXT NOT NULL, " +
          "updated_at INTEGER NOT NULL" +
          ");",
      );
      return db;
    })().catch((err) => {
      dbPromise = null;
      throw err;
    });
  }
  return dbPromise;
}

export function resetSqlitePersisterForTests(): void {
  dbPromise = null;
}

const nativeSqliteAdapter: PublicCacheStorageAdapter = {
  async getItem(key: string): Promise<string | null> {
    const db = await getDatabase();
    const row = await db.getFirstAsync<{ payload?: string }>(
      "SELECT payload FROM public_query_cache WHERE cache_key = ? LIMIT 1;",
      [key],
    );
    return typeof row?.payload === "string" ? row.payload : null;
  },

  async setItem(
    key: string,
    payload: string,
    buster: string,
    updatedAt: number,
  ): Promise<void> {
    const db = await getDatabase();
    await db.runAsync(
      "INSERT OR REPLACE INTO public_query_cache (cache_key, payload, buster, updated_at) VALUES (?, ?, ?, ?);",
      [key, payload, buster, updatedAt],
    );
  },

  async removeItem(key: string): Promise<void> {
    const db = await getDatabase();
    await db.runAsync("DELETE FROM public_query_cache WHERE cache_key = ?;", [key]);
  },

  async clearAll(): Promise<void> {
    const db = await getDatabase();
    await db.runAsync("DELETE FROM public_query_cache;");
  },
};

export function createPublicSqlitePersister(
  getBuster: () => string | null | undefined,
  options?: CreatePublicPersisterOptions,
): PublicCachePersister {
  return buildPublicCachePersister(nativeSqliteAdapter, getBuster, options);
}

export async function clearPersistedCacheStorage(): Promise<void> {
  await nativeSqliteAdapter.clearAll();
}

export async function purgeAllClientCaches(queryClient?: QueryClient): Promise<void> {
  await purgeAllClientCachesWithAdapter(nativeSqliteAdapter, queryClient);
}
