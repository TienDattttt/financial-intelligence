import { utf8ByteLength } from "@/utils/export-file-io-shared";

export const GUEST_WATCHLIST_STORAGE_KEY = "finintel_guest_watchlist_v1";
export const MAX_GUEST_WATCHLIST_ITEMS = 50;
export const MAX_WATCHLIST_IMPORT_JSON_BYTES = 262_144;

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

export type WatchlistImportParseResult =
  | { readonly ok: true; readonly tickers: string[] }
  | { readonly ok: false; readonly errorVi: string };

/**
 * Parses and validates a Watchlist JSON payload (`["HPG", "FPT"]`, `{ tickers: [...] }`, or `{ items: [...] }`).
 */
export function parseWatchlistImportJson(rawText: string): WatchlistImportParseResult {
  if (typeof rawText !== "string" || rawText.trim().length === 0) {
    return {
      ok: false,
      errorVi: "Tệp JSON danh sách theo dõi đang trống.",
    };
  }
  if (utf8ByteLength(rawText) > MAX_WATCHLIST_IMPORT_JSON_BYTES) {
    return {
      ok: false,
      errorVi: "Tệp JSON vượt quá giới hạn 256 KB. Vui lòng chọn tệp danh sách hợp lệ.",
    };
  }

  let parsed: unknown;
  try {
    parsed = JSON.parse(rawText);
  } catch {
    return {
      ok: false,
      errorVi: "Không thể đọc tệp JSON danh sách theo dõi. Vui lòng kiểm tra cú pháp JSON.",
    };
  }

  let rawEntries: unknown[] | null = null;
  if (Array.isArray(parsed)) {
    rawEntries = parsed;
  } else if (parsed && typeof parsed === "object") {
    const obj = parsed as Record<string, unknown>;
    if (Array.isArray(obj.tickers)) {
      rawEntries = obj.tickers;
    } else if (Array.isArray(obj.items)) {
      rawEntries = obj.items;
    }
  }

  if (!rawEntries) {
    return {
      ok: false,
      errorVi: "Định dạng tệp JSON không hợp lệ. Cần mảng mã chứng khoán (VD: [\"FPT\", \"HPG\"]).",
    };
  }

  const candidateStrings: string[] = [];
  for (const entry of rawEntries) {
    if (typeof entry === "string") {
      candidateStrings.push(entry);
    } else if (
      entry &&
      typeof entry === "object" &&
      typeof (entry as { ticker?: unknown }).ticker === "string"
    ) {
      candidateStrings.push((entry as { ticker: string }).ticker);
    }
  }

  const tickers = normalizeGuestTickerList(candidateStrings);
  if (tickers.length === 0) {
    return {
      ok: false,
      errorVi: "Không tìm thấy mã chứng khoán hợp lệ (1–10 ký tự A–Z, 0–9) trong tệp JSON.",
    };
  }

  return { ok: true, tickers };
}
