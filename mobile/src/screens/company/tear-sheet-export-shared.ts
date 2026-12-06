import type { PeriodType, StatementScope } from "@/context/global-context";

export const XLSX_MIME_TYPE =
  "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet";

export interface TearSheetPrintInput {
  readonly ticker: string;
  readonly html: string;
}

export interface TearSheetPdfOutcome {
  readonly status: "shared" | "saved" | "printed" | "downloaded";
  readonly uri?: string;
}

export interface TearSheetXlsxInput {
  readonly ticker: string;
  readonly scope: StatementScope;
  readonly periodType: PeriodType;
  readonly periodEndDate?: string | null;
  readonly periodsLimit?: number;
}

export interface TearSheetXlsxOutcome {
  readonly status: "shared" | "saved" | "downloaded";
  readonly filename: string;
  readonly uri?: string;
}

const BASE64_CHARS =
  "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";

export function arrayBufferToBase64(buffer: ArrayBuffer): string {
  const bytes = new Uint8Array(buffer);
  const len = bytes.length;
  if (len === 0) return "";
  let out = "";
  for (let i = 0; i < len; i += 3) {
    const b1 = bytes[i] ?? 0;
    const hasB2 = i + 1 < len;
    const hasB3 = i + 2 < len;
    const b2 = hasB2 ? bytes[i + 1] ?? 0 : 0;
    const b3 = hasB3 ? bytes[i + 2] ?? 0 : 0;

    const c1 = b1 >> 2;
    const c2 = ((b1 & 0x03) << 4) | (b2 >> 4);
    const c3 = ((b2 & 0x0f) << 2) | (b3 >> 6);
    const c4 = b3 & 0x3f;

    out += BASE64_CHARS[c1];
    out += BASE64_CHARS[c2];
    out += hasB2 ? BASE64_CHARS[c3] : "=";
    out += hasB3 ? BASE64_CHARS[c4] : "=";
  }
  return out;
}

export function resolveExportFilename(
  ticker: string,
  periodEndDate: string | null | undefined,
  serverFilename: string | null | undefined,
): string {
  const safeServer =
    typeof serverFilename === "string"
      ? serverFilename.replace(/[^A-Za-z0-9._-]/g, "_").trim()
      : "";
  if (safeServer && safeServer.toLowerCase().endsWith(".xlsx")) {
    return safeServer;
  }
  const safeTicker =
    ticker.trim().toUpperCase().replace(/[^A-Z0-9_-]/g, "") || "company";
  const periodSuffix =
    typeof periodEndDate === "string" && /^\d{4}-\d{2}-\d{2}$/.test(periodEndDate.trim())
      ? `-${periodEndDate.trim()}`
      : "";
  return `finintel-${safeTicker}${periodSuffix}.xlsx`;
}

export function resolveHtmlFallbackFilename(ticker: string): string {
  const safeTicker =
    ticker.trim().toUpperCase().replace(/[^A-Z0-9_-]/g, "") || "company";
  return `finintel-${safeTicker}-tear-sheet.html`;
}
