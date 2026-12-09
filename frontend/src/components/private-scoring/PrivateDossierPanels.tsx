"use client";

import * as React from "react";
import { AlertTriangle } from "lucide-react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { SegmentedControl } from "@/components/ui/segmented-control";
import {
  formatMultiple,
  formatNumber,
  formatPercent,
  formatVndBillions,
} from "@/lib/format";
import type {
  PrivateDupontBreakdown,
  PrivateParsedFactLine,
} from "@/types/api";

type PrivateStmtTab = "BALANCE_SHEET" | "INCOME_STATEMENT" | "CASH_FLOW";

const STMT_OPTIONS: readonly { value: PrivateStmtTab; label: string }[] = [
  { value: "BALANCE_SHEET", label: "Bảng CĐKT" },
  { value: "INCOME_STATEMENT", label: "Báo cáo KQKD" },
  { value: "CASH_FLOW", label: "Lưu chuyển tiền tệ" },
];

export function PrivateQg1WarningsPanel({
  warnings,
}: {
  warnings?: readonly string[];
}) {
  if (!warnings || warnings.length === 0) return null;
  return (
    <div
      role="status"
      className="space-y-1.5 rounded border border-risk-mid/40 bg-risk-mid-soft/30 p-3 text-xs"
    >
      <p className="flex items-center gap-1.5 font-semibold text-risk-mid">
        <AlertTriangle className="size-4 shrink-0" aria-hidden="true" />
        <span>Lưu ý kiểm định kế toán QG1 (không chặn chấm điểm)</span>
      </p>
      <ul className="list-disc space-y-1 pl-4 text-ink">
        {warnings.map((warn, idx) => (
          <li key={`qg1-warn-${idx}`}>{warn}</li>
        ))}
      </ul>
    </div>
  );
}

export function PrivateParsedStatementsPreview({
  lines,
  periods,
}: {
  lines: readonly PrivateParsedFactLine[];
  periods: readonly string[];
}) {
  const [stmtTab, setStmtTab] = React.useState<PrivateStmtTab>("BALANCE_SHEET");

  if (!lines || lines.length === 0) return null;

  const filtered = lines.filter((line) => line.statement_type === stmtTab);
  const effectiveRows = filtered.length > 0 ? filtered : lines;

  return (
    <div className="space-y-2 rounded border border-border bg-canvas/40 p-3 text-xs">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="font-semibold text-ink">
          Dữ liệu BCTC chuẩn hóa đã trích xuất (Đơn vị: Tỷ VND)
        </span>
        <SegmentedControl
          ariaLabel="Chọn bảng báo cáo trích xuất"
          value={stmtTab}
          onChange={setStmtTab}
          size="xs"
          options={[...STMT_OPTIONS]}
        />
      </div>
      <div className="max-h-56 overflow-auto rounded border border-border bg-surface">
        <table className="w-full border-collapse text-xs">
          <thead>
            <tr className="border-b border-border bg-surface-muted text-ink-muted">
              <th className="px-2 py-1.5 text-left">Mã số</th>
              <th className="px-2 py-1.5 text-left">Khoản mục</th>
              {periods.map((period) => (
                <th key={period} className="num px-2 py-1.5 text-right">
                  {period}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {effectiveRows.map((row) => (
              <tr
                key={`${row.statement_type}-${row.vas_code}-${row.metric_id}`}
                className="border-b border-border/60 last:border-b-0"
              >
                <td className="px-2 py-1 font-mono text-[11px] text-ink-muted">
                  {row.vas_code}
                </td>
                <td className="px-2 py-1 text-ink">{row.line_label_vn}</td>
                {periods.map((period) => (
                  <td key={period} className="num px-2 py-1 text-right text-ink">
                    {formatVndBillions(row.values_by_period?.[period] ?? null)}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

export function PrivateDupontBreakdownCard({
  dupont,
}: {
  dupont?: PrivateDupontBreakdown | null;
}) {
  if (!dupont) return null;
  const cells = [
    {
      label: "ROE Tổng",
      value: formatPercent(dupont.roe_total, { decimals: 1 }),
    },
    {
      label: "ROE Cổ đông công ty mẹ",
      value: formatPercent(dupont.roe_parent, { decimals: 1 }),
    },
    {
      label: "Hệ số gánh nặng thuế",
      value: formatNumber(dupont.tax_burden, 2),
    },
    {
      label: "Hệ số gánh nặng lãi vay",
      value: formatNumber(dupont.interest_burden, 2),
    },
    {
      label: "Biên EBIT",
      value: formatPercent(dupont.ebit_margin, { decimals: 1 }),
    },
    {
      label: "Vòng quay tổng tài sản",
      value: formatMultiple(dupont.asset_turnover, 2),
    },
    {
      label: "Đòn bẩy VCSH (Tài sản/VCSH)",
      value: formatMultiple(dupont.equity_multiplier_total, 2),
    },
  ];

  return (
    <Card>
      <CardHeader className="pb-2">
        <CardTitle className="text-sm">
          Phân rã DuPont 5 nhân tố (Kỳ đánh giá mới nhất)
        </CardTitle>
      </CardHeader>
      <CardContent>
        <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-4 lg:grid-cols-7">
          {cells.map((cell) => (
            <div
              key={cell.label}
              className="rounded border border-border bg-canvas px-2.5 py-2 text-xs"
            >
              <span className="block text-[11px] text-ink-muted">
                {cell.label}
              </span>
              <span className="num mt-0.5 block text-sm font-semibold text-ink">
                {cell.value}
              </span>
            </div>
          ))}
        </div>
      </CardContent>
    </Card>
  );
}
