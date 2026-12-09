import { openDatabaseAsync, type SQLiteDatabase } from "expo-sqlite";

import {
  GUEST_WATCHLIST_STORAGE_KEY,
  MAX_GUEST_WATCHLIST_ITEMS,
  normalizeGuestTicker,
  normalizeGuestTickerList,
} from "./guest-watchlist-core";

export { GUEST_WATCHLIST_STORAGE_KEY, MAX_GUEST_WATCHLIST_ITEMS };

const GUEST_WATCHLIST_DB_NAME = "finintel_guest_watchlist.db";

let dbPromise: Promise<SQLiteDatabase> | null = null;

async function getDatabase(): Promise<SQLiteDatabase> {
  if (!dbPromise) {
    dbPromise = (async () => {
      const db = await openDatabaseAsync(GUEST_WATCHLIST_DB_NAME);
      await db.execAsync(
        "CREATE TABLE IF NOT EXISTS guest_watchlist (" +
          "ticker TEXT PRIMARY KEY NOT NULL, " +
          "added_at INTEGER NOT NULL" +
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

export function resetGuestWatchlistStoreForTests(): void {
  dbPromise = null;
}

export async function getGuestWatchlistTickers(): Promise<string[]> {
  const db = await getDatabase();
  const rows = await db.getAllAsync<{ ticker?: string }>(
    "SELECT ticker FROM guest_watchlist ORDER BY added_at ASC;",
  );
  const rawList = rows
    .map((row) => (typeof row.ticker === "string" ? row.ticker : ""))
    .filter(Boolean);
  return normalizeGuestTickerList(rawList);
}

export async function addGuestWatchlistTicker(rawTicker: string): Promise<string[]> {
  const ticker = normalizeGuestTicker(rawTicker);
  const current = await getGuestWatchlistTickers();
  if (!ticker) {
    return current;
  }
  if (current.includes(ticker) || current.length >= MAX_GUEST_WATCHLIST_ITEMS) {
    return current;
  }
  const db = await getDatabase();
  await db.runAsync(
    "INSERT OR IGNORE INTO guest_watchlist (ticker, added_at) VALUES (?, ?);",
    [ticker, Date.now()],
  );
  return getGuestWatchlistTickers();
}

export async function removeGuestWatchlistTicker(rawTicker: string): Promise<string[]> {
  const ticker = normalizeGuestTicker(rawTicker);
  if (!ticker) {
    return getGuestWatchlistTickers();
  }
  const db = await getDatabase();
  await db.runAsync("DELETE FROM guest_watchlist WHERE ticker = ?;", [ticker]);
  return getGuestWatchlistTickers();
}

export async function clearGuestWatchlistTickers(): Promise<void> {
  const db = await getDatabase();
  await db.runAsync("DELETE FROM guest_watchlist;");
}

export async function importGuestWatchlistTickers(
  rawTickers: readonly string[],
): Promise<{ tickers: string[]; addedCount: number }> {
  const normalizedIncoming = normalizeGuestTickerList(rawTickers);
  const current = await getGuestWatchlistTickers();
  if (normalizedIncoming.length === 0 || current.length >= MAX_GUEST_WATCHLIST_ITEMS) {
    return { tickers: current, addedCount: 0 };
  }

  const existingSet = new Set(current);
  const toInsert: string[] = [];
  for (const ticker of normalizedIncoming) {
    if (existingSet.has(ticker)) continue;
    existingSet.add(ticker);
    toInsert.push(ticker);
    if (current.length + toInsert.length >= MAX_GUEST_WATCHLIST_ITEMS) {
      break;
    }
  }

  if (toInsert.length === 0) {
    return { tickers: current, addedCount: 0 };
  }

  const db = await getDatabase();
  const baseTs = Date.now();
  for (let i = 0; i < toInsert.length; i += 1) {
    await db.runAsync(
      "INSERT OR IGNORE INTO guest_watchlist (ticker, added_at) VALUES (?, ?);",
      [toInsert[i]!, baseTs + i],
    );
  }
  const updated = await getGuestWatchlistTickers();
  return { tickers: updated, addedCount: toInsert.length };
}
