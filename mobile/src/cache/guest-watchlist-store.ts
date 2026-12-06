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
