import { apiRequestBinary } from "@/api/client";
import { buildCompanyXlsxExportPath } from "@/api/queries/company";
import {
  XLSX_MIME_TYPE,
  resolveExportFilename,
  resolveHtmlFallbackFilename,
  type TearSheetPdfOutcome,
  type TearSheetPrintInput,
  type TearSheetXlsxInput,
  type TearSheetXlsxOutcome,
} from "./tear-sheet-export-shared";

export type {
  TearSheetPdfOutcome,
  TearSheetPrintInput,
  TearSheetXlsxInput,
  TearSheetXlsxOutcome,
} from "./tear-sheet-export-shared";

function triggerWebBlobDownload(blob: Blob, filename: string): void {
  if (typeof document === "undefined" || typeof URL === "undefined") {
    return;
  }
  const objectUrl = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = objectUrl;
  anchor.download = filename;
  anchor.style.display = "none";
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  setTimeout(() => {
    URL.revokeObjectURL(objectUrl);
  }, 1_000);
}

export async function exportTearSheetPdf({
  ticker,
  html,
}: TearSheetPrintInput): Promise<TearSheetPdfOutcome> {
  if (typeof document === "undefined" || !document.body) {
    return { status: "downloaded" };
  }

  return new Promise<TearSheetPdfOutcome>((resolve) => {
    const iframe = document.createElement("iframe");
    iframe.setAttribute("aria-hidden", "true");
    iframe.style.position = "fixed";
    iframe.style.right = "0";
    iframe.style.bottom = "0";
    iframe.style.width = "0";
    iframe.style.height = "0";
    iframe.style.border = "0";
    iframe.style.opacity = "0";
    iframe.style.pointerEvents = "none";

    let cleaned = false;
    const cleanup = () => {
      if (cleaned) return;
      cleaned = true;
      iframe.remove();
    };

    let settled = false;
    const printOrFallback = () => {
      if (settled) return;
      settled = true;
      try {
        const win = iframe.contentWindow;
        if (win && typeof win.print === "function") {
          win.focus();
          win.print();
          setTimeout(cleanup, 60_000);
          resolve({ status: "printed" });
          return;
        }
      } catch {
        // Fallback to downloadable HTML Tear-Sheet if iframe printing is blocked.
      }
      cleanup();
      const htmlBlob = new Blob([html], { type: "text/html;charset=utf-8" });
      triggerWebBlobDownload(htmlBlob, resolveHtmlFallbackFilename(ticker));
      resolve({ status: "downloaded" });
    };

    iframe.onload = () => {
      setTimeout(printOrFallback, 60);
    };
    document.body.appendChild(iframe);

    const fallbackDoc = iframe.contentDocument;
    if (typeof iframe.srcdoc === "string") {
      iframe.srcdoc = html;
    } else if (fallbackDoc) {
      fallbackDoc.open();
      fallbackDoc.write(html);
      fallbackDoc.close();
      setTimeout(printOrFallback, 60);
    } else {
      printOrFallback();
    }
  });
}

export async function exportCompanyXlsxFile({
  ticker,
  scope,
  periodType,
  periodEndDate,
  periodsLimit = 20,
}: TearSheetXlsxInput): Promise<TearSheetXlsxOutcome> {
  const path = buildCompanyXlsxExportPath(ticker, {
    scope,
    periodType,
    periodsLimit,
    periodEndDate,
  });
  const binaryRes = await apiRequestBinary(path, {
    headers: { Accept: XLSX_MIME_TYPE },
  });

  const filename = resolveExportFilename(ticker, periodEndDate, binaryRes.filename);
  if (typeof Blob !== "undefined") {
    const blob = new Blob([binaryRes.data], { type: XLSX_MIME_TYPE });
    triggerWebBlobDownload(blob, filename);
  }
  return { status: "downloaded", filename };
}
