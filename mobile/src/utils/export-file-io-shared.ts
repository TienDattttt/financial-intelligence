import { arrayBufferToBase64 } from "@/screens/company/tear-sheet-export-shared";

export { arrayBufferToBase64 };

export const CSV_MIME_TYPE = "text/csv";
export const CSV_WEB_MIME_TYPE = "text/csv;charset=utf-8";
export const JSON_MIME_TYPE = "application/json";
export const JSON_WEB_MIME_TYPE = "application/json;charset=utf-8";
export const XLSX_MIME_TYPE =
  "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet";

export const CSV_UTI = "public.comma-separated-values-text";
export const JSON_UTI = "public.json";
export const XLSX_UTI = "org.openxmlformats.spreadsheetml.sheet";

export const DEFAULT_MAX_IMPORT_JSON_BYTES = 262_144;

export interface ExportFileOutcome {
  readonly status: "shared" | "saved" | "downloaded";
  readonly filename: string;
  readonly uri?: string;
}

export type PickJsonTextOutcome =
  | { readonly status: "picked"; readonly text: string; readonly filename: string }
  | { readonly status: "canceled" }
  | { readonly status: "error"; readonly errorVi: string };

export interface DownloadBinaryExportOptions {
  readonly apiPath: string;
  readonly acceptMimeType: string;
  readonly uti: string;
  readonly fallbackFilename: string;
  readonly dialogTitle: string;
}

export interface ExportTextFileOptions {
  readonly content: string;
  readonly filename: string;
  readonly mimeType: string;
  readonly uti: string;
  readonly dialogTitle: string;
}

export interface PickJsonTextOptions {
  readonly maxBytes?: number;
}

const NEGATIVE_NUMERIC_STRING_RE = /^-\d+(?:[.,]\d+)?$/;
const FORMULA_PREFIX_RE = /^[=+@\t\r]|^\s+[=+@]/;

export function utf8ByteLength(text: string): number {
  if (typeof TextEncoder !== "undefined") {
    return new TextEncoder().encode(text).byteLength;
  }
  let bytes = 0;
  for (let i = 0; i < text.length; i += 1) {
    const code = text.charCodeAt(i);
    if (code <= 0x7f) {
      bytes += 1;
    } else if (code <= 0x7ff) {
      bytes += 2;
    } else if (code >= 0xd800 && code <= 0xdbff) {
      bytes += 4;
      i += 1;
    } else {
      bytes += 3;
    }
  }
  return bytes;
}

export function sanitizeExportFilename(
  candidate: string | null | undefined,
  fallback: string,
): string {
  const safeFallback =
    fallback.replace(/[^A-Za-z0-9._-]/g, "_").replace(/^_+/, "") || "finintel-export.txt";
  if (typeof candidate !== "string") {
    return safeFallback;
  }
  const cleaned = candidate.replace(/[^A-Za-z0-9._-]/g, "_").replace(/^_+/, "").trim();
  return cleaned.length > 0 ? cleaned : safeFallback;
}

export function neutralizeCsvCell(value: string | number | null | undefined): string {
  if (value === null || value === undefined) {
    return "";
  }
  if (typeof value === "number") {
    return Number.isFinite(value) ? String(value) : "";
  }
  if (value.length === 0) {
    return "";
  }
  if (FORMULA_PREFIX_RE.test(value)) {
    return `'${value}`;
  }
  const trimmedStart = value.trimStart();
  if (trimmedStart.startsWith("-") && !NEGATIVE_NUMERIC_STRING_RE.test(value.trim())) {
    return `'${value}`;
  }
  return value;
}

function formatCsvQuotedCell(cell: string): string {
  if (
    cell.includes(",") ||
    cell.includes('"') ||
    cell.includes("\n") ||
    cell.includes("\r")
  ) {
    return `"${cell.replace(/"/g, '""')}"`;
  }
  return cell;
}

export function buildCsvContent(
  headers: readonly string[],
  rows: readonly (readonly (string | number | null | undefined)[])[],
): string {
  const headerLine = headers
    .map((h) => formatCsvQuotedCell(neutralizeCsvCell(h)))
    .join(",");
  const rowLines = rows.map((row) =>
    row.map((cell) => formatCsvQuotedCell(neutralizeCsvCell(cell))).join(","),
  );
  return `\uFEFF${[headerLine, ...rowLines].join("\r\n")}`;
}
