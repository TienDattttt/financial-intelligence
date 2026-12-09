"use client";

import * as React from "react";
import Link from "next/link";
import {
  ChevronDown,
  Download,
  FileSpreadsheet,
  FileText,
  Printer,
  X,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { observeResponseSnapshotHeader } from "@/lib/api-client";
import {
  buildScreenerExportUrl,
  parseContentDispositionFilename,
} from "@/lib/saved-screens-store";
import { cn } from "@/lib/utils";
import type {
  PeriodType,
  ScreenerQueryParams,
  StatementScope,
} from "@/types/api";

const XLSX_MIME_ACCEPT =
  "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet, application/json";

const INTERNAL_LEAK_RE =
  /([A-Za-z]:\\|\/(?:src|data|Users)\/|\.parquet\b|\.sqlite\b|\.py\b|Traceback)/i;

export function buildCompanyXlsxExportUrl(
  ticker: string,
  opts?: {
    statementScope?: StatementScope;
    periodType?: PeriodType;
    periodsLimit?: number;
    periodEndDate?: string | null;
  },
): string {
  const cleanTicker = ticker.trim().toUpperCase();
  const search = new URLSearchParams();
  if (opts?.statementScope) search.set("statement_scope", opts.statementScope);
  if (opts?.periodType) search.set("period_type", opts.periodType);
  if (opts?.periodsLimit) search.set("periods_limit", String(opts.periodsLimit));
  if (opts?.periodEndDate) search.set("period_end_date", opts.periodEndDate);
  const qs = search.toString();
  const base = `/api/v3/exports/companies/${encodeURIComponent(cleanTicker)}.xlsx`;
  return qs ? `${base}?${qs}` : base;
}

export function buildScreenerXlsxExportUrl(params: ScreenerQueryParams): string {
  return buildScreenerExportUrl(params).replace(
    "/api/v1/screener/export",
    "/api/v3/exports/screener.xlsx",
  );
}

function formatXlsxError(status: number | null, detail?: string | null): string {
  if (status === null) {
    return "Không thể kết nối máy chủ để tải tệp Excel. Vui lòng thử lại.";
  }
  if (status === 401) {
    return "Vui lòng đăng nhập để tải báo cáo Excel (.xlsx).";
  }
  if (status === 403) {
    return "Tài khoản hiện tại chưa đủ quyền xuất báo cáo Excel này.";
  }
  if (status === 404) {
    return "Không tìm thấy dữ liệu xuất Excel cho yêu cầu hiện tại.";
  }
  if (status === 422) {
    return "Tham số lọc không hợp lệ, không thể xuất Excel.";
  }
  if (status === 429) {
    return "Bạn đã đạt giới hạn lượt xuất Excel trong ngày. Vui lòng kiểm tra hạn mức tại Hồ sơ.";
  }
  if (status === 503) {
    return "Dịch vụ xuất báo cáo Excel hiện tạm thời chưa sẵn sàng.";
  }
  const cleaned = (detail ?? "").replace(/\s+/g, " ").trim();
  if (cleaned && !INTERNAL_LEAK_RE.test(cleaned)) {
    return `Xuất Excel thất bại: ${cleaned.slice(0, 160)}`;
  }
  return "Xuất tệp Excel thất bại do lỗi máy chủ phân tích.";
}

export async function downloadXlsxWithFetch(
  xlsxUrl: string,
  fallbackFilename: string,
): Promise<{ ok: true } | { ok: false; error: string }> {
  try {
    const res = await fetch(xlsxUrl, {
      credentials: "include",
      headers: { Accept: XLSX_MIME_ACCEPT },
    });
    observeResponseSnapshotHeader(res);
    if (!res.ok) {
      let detail = "";
      try {
        const payload = (await res.json()) as { detail?: unknown };
        if (typeof payload.detail === "string") detail = payload.detail;
      } catch {
        detail = "";
      }
      return { ok: false, error: formatXlsxError(res.status, detail) };
    }
    const blob = await res.blob();
    const filename = parseContentDispositionFilename(
      res.headers.get("Content-Disposition"),
      fallbackFilename,
    );
    const objectUrl = URL.createObjectURL(blob);
    try {
      const anchor = document.createElement("a");
      anchor.href = objectUrl;
      anchor.download = filename;
      document.body.appendChild(anchor);
      anchor.click();
      document.body.removeChild(anchor);
    } finally {
      URL.revokeObjectURL(objectUrl);
    }
    return { ok: true };
  } catch {
    return { ok: false, error: formatXlsxError(null) };
  }
}

export interface ExportActionMenuProps {
  xlsxUrl: string;
  xlsxFallbackFilename: string;
  onDownloadCsv?: () => Promise<void> | void;
  tearSheetHref?: string;
  onPrintReport?: () => void;
  disabled?: boolean;
  label?: string;
  className?: string;
  onError?: (message: string | null) => void;
}

export function ExportActionMenu({
  xlsxUrl,
  xlsxFallbackFilename,
  onDownloadCsv,
  tearSheetHref,
  onPrintReport,
  disabled = false,
  label = "Xuất báo cáo",
  className,
  onError,
}: ExportActionMenuProps) {
  const [open, setOpen] = React.useState(false);
  const [downloading, setDownloading] = React.useState(false);
  const [localError, setLocalError] = React.useState<string | null>(null);
  const rootRef = React.useRef<HTMLDivElement | null>(null);

  React.useEffect(() => {
    if (!open) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    const onMouseDown = (e: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    window.addEventListener("mousedown", onMouseDown);
    return () => {
      window.removeEventListener("keydown", onKeyDown);
      window.removeEventListener("mousedown", onMouseDown);
    };
  }, [open]);

  const handleDownloadXlsx = React.useCallback(async () => {
    setOpen(false);
    setDownloading(true);
    setLocalError(null);
    onError?.(null);
    try {
      const result = await downloadXlsxWithFetch(xlsxUrl, xlsxFallbackFilename);
      if (!result.ok) {
        setLocalError(result.error);
        onError?.(result.error);
      }
    } finally {
      setDownloading(false);
    }
  }, [onError, xlsxFallbackFilename, xlsxUrl]);

  return (
    <div ref={rootRef} className={cn("relative inline-block", className)}>
      <Button
        type="button"
        variant="outline"
        size="xs"
        disabled={disabled || downloading}
        aria-expanded={open}
        aria-haspopup="menu"
        onClick={() => setOpen((v) => !v)}
      >
        <Download className="size-3.5" aria-hidden="true" />
        <span>{downloading ? "Đang xuất Excel..." : label}</span>
        <ChevronDown className="size-3 text-ink-muted" aria-hidden="true" />
      </Button>

      {open ? (
        <div
          role="menu"
          aria-label="Tùy chọn xuất báo cáo"
          className="absolute right-0 z-30 mt-1.5 w-60 max-w-[90vw] rounded-lg border border-border-strong bg-surface p-1 text-xs text-ink shadow-popover"
        >
          <button
            type="button"
            role="menuitem"
            disabled={downloading}
            onClick={() => {
              void handleDownloadXlsx();
            }}
            className="flex w-full items-center gap-2 rounded-md px-2.5 py-2 text-left font-medium text-ink hover:bg-surface-hover disabled:opacity-50"
          >
            <FileSpreadsheet className="size-3.5 shrink-0 text-accent-ink" aria-hidden="true" />
            <span>Tải Excel (.xlsx)</span>
          </button>

          {onDownloadCsv ? (
            <button
              type="button"
              role="menuitem"
              onClick={() => {
                setOpen(false);
                void onDownloadCsv();
              }}
              className="flex w-full items-center gap-2 rounded-md px-2.5 py-2 text-left font-medium text-ink hover:bg-surface-hover"
            >
              <Download className="size-3.5 shrink-0 text-ink-muted" aria-hidden="true" />
              <span>Tải CSV (.csv)</span>
            </button>
          ) : null}

          {tearSheetHref ? (
            <Link
              href={tearSheetHref}
              role="menuitem"
              onClick={() => setOpen(false)}
              className="flex w-full items-center gap-2 rounded-md px-2.5 py-2 text-left font-medium text-ink hover:bg-surface-hover"
            >
              <FileText className="size-3.5 shrink-0 text-accent-ink" aria-hidden="true" />
              <span>Mở Tear-Sheet (A4 / PDF)</span>
            </Link>
          ) : null}

          {onPrintReport ? (
            <button
              type="button"
              role="menuitem"
              onClick={() => {
                setOpen(false);
                onPrintReport();
              }}
              className="flex w-full items-center gap-2 rounded-md px-2.5 py-2 text-left font-medium text-ink hover:bg-surface-hover"
            >
              <Printer className="size-3.5 shrink-0 text-ink-muted" aria-hidden="true" />
              <span>In trang hiện tại</span>
            </button>
          ) : null}
        </div>
      ) : null}

      {localError && !onError ? (
        <div
          role="alert"
          className="absolute right-0 z-40 mt-1.5 flex w-72 max-w-[90vw] items-start justify-between gap-2 rounded-md border border-risk-high/30 bg-surface p-2.5 text-[11px] text-risk-high shadow-popover"
        >
          <span>{localError}</span>
          <button
            type="button"
            aria-label="Đóng thông báo lỗi xuất tệp"
            onClick={() => setLocalError(null)}
            className="shrink-0 rounded p-0.5 hover:bg-surface-hover"
          >
            <X className="size-3" />
          </button>
        </div>
      ) : null}
    </div>
  );
}
