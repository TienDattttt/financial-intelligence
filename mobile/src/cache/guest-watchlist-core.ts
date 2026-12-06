export const GUEST_WATCHLIST_STORAGE_KEY = "finintel_guest_watchlist_v1";
export const MAX_GUEST_WATCHLIST_ITEMS = 50;

const TICKER_RE = /^[A-Z0-9]{1,10}$/;

/**
 * Normalizes and validates a Vietnamese stock ticker symbol.
 * Returns null if blank or outside the canonical `[A-Z0-9]{1,10}` format.
 */
export function normalizeGuestTicker(raw: string | null | undefined): string | null {
  if (typeof raw !== "string") {
    return null;
  }
  const cleaned = raw.trim().toUpperCase();
  return TICKER_RE.test(cleaned) ? cleaned : null;
}

/**
 * Deduplicates and normalizes a list of ticker symbols preserving first-seen order.
 */
export function normalizeGuestTickerList(rawTickers: readonly string[]): string[] {
  const seen = new Set<string>();
  const result: string[] = [];
  for (const raw of rawTickers) {
    const ticker = normalizeGuestTicker(raw);
    if (!ticker || seen.has(ticker)) {
      continue;
    }
    seen.add(ticker);
    result.push(ticker);
    if (result.length >= MAX_GUEST_WATCHLIST_ITEMS) {
      break;
    }
  }
  return result;
}
