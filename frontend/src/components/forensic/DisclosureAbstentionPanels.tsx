"use client";

import * as React from "react";
import {
  AlertTriangle,
  ExternalLink,
  FileText,
  Info,
  Play,
  RefreshCw,
  XCircle,
} from "lucide-react";
import { FORENSIC_TONE_CLASS } from "@/components/forensic/ForensicBadges";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/primitives";
import {
  getAgentErrorDetailVi,
  isSafeDisclosureUrl,
  type AbstentionItem,
  type PdfForensicExtract,
} from "@/lib/agents-api";
import {
  formatAbstentionDetailVi,
  formatAbstentionDomainVi,
  formatAbstentionReasonVi,
  formatPdfDocTypeVi,
  sanitizeForensicText,
} from "@/lib/forensic-labels";
import { cn } from "@/lib/utils";

export function PdfExtractPanel({ extract }: { extract: PdfForensicExtract | null }) {
  if (!extract) return null;
  const safeHref = isSafeDisclosureUrl(extract.source_url)
    ? extract.source_url
    : null;
  const modeLabel =
    extract.extraction_mode === "TEXT"
      ? "Văn bản PDF gốc"
      : "Văn bản công bố chính thức";

  return (
    <section
      aria-labelledby="pdf-extract-heading"
      className="space-y-2 rounded-md border border-border bg-surface p-3 text-xs"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3
          id="pdf-extract-heading"
          className="flex items-center gap-1.5 font-semibold text-ink"
        >
          <FileText className="size-3.5 text-accent-ink" aria-hidden="true" />
          <span>Trích đoạn tài liệu công bố</span>
        </h3>
        <Badge className="border border-border bg-canvas text-[11px] text-ink-muted">
          {formatPdfDocTypeVi(extract.doc_type)} · {modeLabel}
          {extract.routed_pages.length > 0
            ? ` · Trang ${extract.routed_pages.join(", ")}`
            : ""}
        </Badge>
      </div>
      {extract.quotes.length > 0 ? (
        <ul className="space-y-2">
          {extract.quotes.map((q, idx) => (
            <li
              key={`${q.page_number}-${idx}`}
              className="rounded border border-border bg-canvas p-2.5"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="font-medium text-ink">
                  Trang {q.page_number} · {formatPdfDocTypeVi(q.topic)}
                </span>
                {q.contradicts_numeric_ledger ? (
                  <Badge className={cn("border", FORENSIC_TONE_CLASS.high)}>
                    <AlertTriangle className="size-3" aria-hidden="true" />
                    <span>Khác biệt số liệu BCTC</span>
                  </Badge>
                ) : null}
              </div>
              <blockquote className="mt-1 border-l-2 border-border-strong pl-2.5 text-[11px] text-ink-muted">
                &ldquo;{sanitizeForensicText(q.exact_quote_vi)}&rdquo;
              </blockquote>
            </li>
          ))}
        </ul>
      ) : null}
      {safeHref ? (
        <a
          href={safeHref}
          target="_blank"
          rel="noopener noreferrer"
          className="inline-flex min-h-6 items-center gap-1 font-medium text-accent-ink hover:underline"
        >
          <span>Mở tài liệu công bố gốc (tab mới)</span>
          <ExternalLink className="size-3" aria-hidden="true" />
        </a>
      ) : null}
    </section>
  );
}

export function AbstentionsSection({
  abstentions,
}: {
  abstentions: readonly AbstentionItem[];
}) {
  if (abstentions.length === 0) return null;
  return (
    <section aria-labelledby="abstentions-heading" className="space-y-2">
      <h3 id="abstentions-heading" className="text-xs font-semibold text-ink-muted">
        Phạm vi dữ liệu bảo lưu ({abstentions.length})
      </h3>
      <ul className="space-y-1.5">
        {abstentions.map((item, idx) => (
          <li
            key={`${item.domain}-${item.reason_code}-${idx}`}
            className="flex items-start gap-2 rounded-md border border-border bg-surface-muted/40 p-2.5 text-xs"
          >
            <Info className="mt-0.5 size-3.5 shrink-0 text-ink-muted" aria-hidden="true" />
            <div className="min-w-0 space-y-0.5">
              <p className="font-medium text-ink">
                {formatAbstentionDomainVi(item.domain)} ·{" "}
                <span className="text-ink-muted">
                  {formatAbstentionReasonVi(item.reason_code)}
                </span>
              </p>
              <p className="text-[11px] text-ink-muted">
                {formatAbstentionDetailVi(
                  item.domain,
                  item.reason_code,
                  item.detail_vi,
                )}
              </p>
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}

export function InvestigationLaunchCard({
  ticker,
  includePdf,
  hitlEnabled,
  isPending,
  onChangeIncludePdf,
  onChangeHitlEnabled,
  onStart,
}: {
  ticker: string;
  includePdf: boolean;
  hitlEnabled: boolean;
  isPending: boolean;
  onChangeIncludePdf: (next: boolean) => void;
  onChangeHitlEnabled: (next: boolean) => void;
  onStart: () => void;
}) {
  return (
    <section className="space-y-3 rounded-lg border border-border bg-canvas p-4 text-xs">
      <h3 className="text-[13px] font-semibold text-ink">
        Khởi tạo phiên điều tra cho {ticker}
      </h3>
      <p className="leading-5 text-ink-muted">
        Hệ thống sẽ khóa bản dữ liệu hiện hành, chạy 6 công cụ định lượng độc lập và kiểm chứng toàn bộ con số trước khi trình bày kết luận.
      </p>
      <div className="space-y-2">
        <label className="flex min-h-6 cursor-pointer items-center gap-2 text-ink">
          <input
            type="checkbox"
            checked={includePdf}
            onChange={(e) => onChangeIncludePdf(e.target.checked)}
            className="size-4 accent-primary"
          />
          <span>Đọc chọn lọc tài liệu giải trình PDF (nếu khả dụng)</span>
        </label>
        <label className="flex min-h-6 cursor-pointer items-center gap-2 text-ink">
          <input
            type="checkbox"
            checked={hitlEnabled}
            onChange={(e) => onChangeHitlEnabled(e.target.checked)}
            className="size-4 accent-primary"
          />
          <span>Tạm dừng chờ chuyên viên rà soát &amp; chỉnh kịch bản sốc (HITL)</span>
        </label>
      </div>
      <Button type="button" size="sm" disabled={isPending} onClick={onStart}>
        <Play className="size-3.5" aria-hidden="true" />
        {isPending ? "Đang khởi tạo..." : "Bắt đầu điều tra AI"}
      </Button>
    </section>
  );
}

export function TerminalOutcomeCard({
  status,
  errorCode,
  isPending,
  onRestart,
}: {
  status: "FAILED" | "CANCELLED";
  errorCode?: string | null;
  isPending: boolean;
  onRestart: () => void;
}) {
  const isFailed = status === "FAILED";
  return (
    <section
      role={isFailed ? "alert" : "status"}
      className={cn(
        "space-y-2.5 rounded-lg border p-4 text-xs",
        isFailed
          ? "border-risk-high/35 bg-risk-high-soft text-risk-high"
          : "border-border bg-canvas text-ink",
      )}
    >
      <div className="flex items-start gap-2">
        {isFailed ? (
          <AlertTriangle className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
        ) : (
          <XCircle className="mt-0.5 size-4 shrink-0 text-ink-muted" aria-hidden="true" />
        )}
        <div className="space-y-1">
          <h3 className="text-[13px] font-semibold">
            {isFailed
              ? "Phiên điều tra không thể hoàn tất"
              : "Phiên điều tra đã được hủy"}
          </h3>
          <p className={cn("leading-5", !isFailed && "text-ink-muted")}>
            {isFailed
              ? getAgentErrorDetailVi(errorCode)
              : "Phiên điều tra đã dừng theo yêu cầu trước bước chứng thực hồ sơ cuối cùng."}
          </p>
        </div>
      </div>
      <Button
        type="button"
        size="xs"
        variant="outline"
        disabled={isPending}
        onClick={onRestart}
      >
        <RefreshCw className="size-3" aria-hidden="true" />
        {isPending ? "Đang khởi tạo..." : "Tạo phiên điều tra mới"}
      </Button>
    </section>
  );
}
