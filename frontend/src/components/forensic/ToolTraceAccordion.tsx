"use client";

import * as React from "react";
import { ChevronDown, Clock, Layers } from "lucide-react";
import type { InvestigationStepItem } from "@/lib/agents-api";
import {
  formatStepTitleVi,
  sanitizeForensicText,
  summarizeStepResultVi,
} from "@/lib/forensic-labels";
import { formatNumber } from "@/lib/format";

export function ToolTraceAccordion({
  steps,
}: {
  steps: readonly InvestigationStepItem[];
}) {
  if (steps.length === 0) return null;

  const totalMs = steps.reduce(
    (acc, step) => acc + Math.max(0, step.latency_ms ?? 0),
    0,
  );

  return (
    <details className="group rounded-lg border border-border bg-surface text-xs">
      <summary className="flex min-h-9 cursor-pointer list-none items-center justify-between gap-2 px-3 py-2 font-medium text-ink select-none hover:bg-surface-hover/50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring [&::-webkit-details-marker]:hidden">
        <span className="flex min-w-0 items-center gap-1.5">
          <Layers className="size-3.5 shrink-0 text-accent-ink" aria-hidden="true" />
          <span className="truncate">
            Nhật ký bước xử lý minh bạch ({steps.length} bước)
          </span>
        </span>
        <span className="flex shrink-0 items-center gap-2 text-[11px] text-ink-muted">
          <span className="num inline-flex items-center gap-1">
            <Clock className="size-3" aria-hidden="true" />
            {formatNumber(totalMs, 0)} ms
          </span>
          <ChevronDown
            className="size-3.5 transition-transform duration-150 group-open:rotate-180 motion-reduce:transition-none"
            aria-hidden="true"
          />
        </span>
      </summary>
      <ol className="divide-y divide-border border-t border-border px-3 py-1">
        {steps.map((step) => (
          <li key={step.step_id} className="space-y-1 py-2">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="font-medium text-ink">
                {step.step_index}. {sanitizeForensicText(formatStepTitleVi(step))}
              </span>
              <span className="num text-[11px] text-ink-muted">
                {formatNumber(step.latency_ms, 0)} ms
              </span>
            </div>
            <p className="text-[11px] leading-4 text-ink-muted">
              {sanitizeForensicText(
                summarizeStepResultVi(step),
                "Đã hoàn tất bước thu thập bằng chứng.",
              )}
            </p>
            {step.result_sha256 ? (
              <p className="font-mono text-[10px] text-ink-subtle">
                Mã kiểm chứng: {step.result_sha256.slice(0, 10)}
              </p>
            ) : null}
          </li>
        ))}
      </ol>
    </details>
  );
}
