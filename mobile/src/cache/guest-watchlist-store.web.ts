import {
  GUEST_WATCHLIST_STORAGE_KEY,
  MAX_GUEST_WATCHLIST_ITEMS,
  normalizeGuestTicker,
  normalizeGuestTickerList,
} from "./guest-watchlist-core";

export { GUEST_WATCHLIST_STORAGE_KEY, MAX_GUEST_WATCHLIST_ITEMS };

let memoryTickers: string[] = [];

function getSafeLocalStorage(): Storage | null {
  try {
    if (typeof window !== "undefined" && window.localStorage) {
      return window.localStorage;
    }
  } catch {
    // Restricted browser storage falls back to in-memory array.
  }
  return null;
}

function readStoredList(): string[] {
  const storage = getSafeLocalStorage();
  if (storage) {
    let raw: string | null;
    try {
      raw = storage.getItem(GUEST_WATCHLIST_STORAGE_KEY);
    } catch {
      // Restricted browser storage falls back to in-memory array.
      return [...memoryTickers];
    }

    if (raw === null || raw === "") {
      memoryTickers = [];
      return [];
    }

    try {
      const parsed: unknown = JSON.parse(raw);
      if (Array.isArray(parsed)) {
        const normalized = normalizeGuestTickerList(
          parsed.filter((item): item is string => typeof item === "string"),
        );
        memoryTickers = normalized;
        return normalized;
      }
    } catch {
      // Malformed JSON in web storage: clear memory fallback and remove corrupt key.
    }

    memoryTickers = [];
    try {
      storage.removeItem(GUEST_WATCHLIST_STORAGE_KEY);
    } catch {
      // Ignore restricted web storage cleanup errors.
    }
    return [];
  }
  return [...memoryTickers];
}

function writeStoredList(tickers: string[]): void {
  const normalized = normalizeGuestTickerList(tickers);
  memoryTickers = normalized;
  const storage = getSafeLocalStorage();
  if (storage) {
    try {
      if (normalized.length === 0) {
        storage.removeItem(GUEST_WATCHLIST_STORAGE_KEY);
      } else {
        storage.setItem(GUEST_WATCHLIST_STORAGE_KEY, JSON.stringify(normalized));
      }
    } catch {
      // Ignore restricted web storage quota/security errors.
    }
  }
}

export function resetGuestWatchlistStoreForTests(): void {
  memoryTickers = [];
}

export async function getGuestWatchlistTickers(): Promise<string[]> {
  return readStoredList();
}

export async function addGuestWatchlistTicker(rawTicker: string): Promise<string[]> {
  const ticker = normalizeGuestTicker(rawTicker);
  const current = readStoredList();
  if (!ticker) {
    return current;
  }
  if (current.includes(ticker) || current.length >= MAX_GUEST_WATCHLIST_ITEMS) {
    return current;
  }
  const next = [...current, ticker];
  writeStoredList(next);
  return next;
}

export async function removeGuestWatchlistTicker(rawTicker: string): Promise<string[]> {
  const ticker = normalizeGuestTicker(rawTicker);
  const current = readStoredList();
  if (!ticker) {
    return current;
  }
  const next = current.filter((item) => item !== ticker);
  writeStoredList(next);
  return next;
}

export async function clearGuestWatchlistTickers(): Promise<void> {
  writeStoredList([]);
}
