"use client";

import * as React from "react";
import { useQuery } from "@tanstack/react-query";
import { ErrorState, TableSkeleton } from "@/components/layout/StateBlocks";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/primitives";
import { ApiError } from "@/lib/api-client";
import { hitlApi } from "@/lib/auth-api";
import { formatRedFlagCodeLabel } from "@/lib/domain-labels";
import { formatPercent } from "@/lib/format";

const REASON_LABELS_VI: Record<string, string> = {
  CONSTRUCTION_PROGRESS_BILLING: "Nghiệm thu xây dựng theo tiến độ",
  HOLDING_ASSOCIATE_DIVIDENDS: "Cổ tức công ty liên kết / tập đoàn",
  SEASONAL_WORKING_CAPITAL: "Vốn lưu động theo mùa vụ ngành",
  TRANSIENT_CAPEX_EXPANSION: "Giải ngân CAPEX mở rộng tạm thời",
  ACCOUNTING_RECLASSIFICATION: "Phân loại lại khoản mục kế toán",
  CONFIRMED_FUNDAMENTAL_RISK: "Rủi ro cơ bản đã xác nhận",
  OTHER: "Lý do chuyên môn khác",
};

function humanizeSignalCode(raw: string): string {
  const label = formatRedFlagCodeLabel(raw);
  if (/^RF_(?:0[1-9]|10)\b/i.test(label)) {
    return label.replace(/^RF_0?(\d+)[A-Z0-9_]*/i, "Quy tắc $1");
  }
  return label;
}

export function OpsHitlSummaryTab() {
  const [icbFilter, setIcbFilter] = React.useState("");

  const trimmedIcb = icbFilter.trim();
  const summaryQuery = useQuery({
    queryKey: ["hitl-summary", trimmedIcb],
    queryFn: ({ signal }) =>
      hitlApi.getSummary(
        { icbCodeLevel2: trimmedIcb || undefined },
        signal,
      ),
    placeholderData: (prev) => prev,
  });

  if (summaryQuery.isLoading) {
    return <TableSkeleton rows={5} />;
  }

  if (summaryQuery.isError) {
    return (
      <ErrorState
        message={
          summaryQuery.error instanceof ApiError
            ? summaryQuery.error.message
            : "Không thể tải báo cáo tổng hợp phản hồi chuyên gia (HITL)."
        }
        onRetry={() => void summaryQuery.refetch()}
      />
    );
  }

  const data = summaryQuery.data;
  const items = data?.items ?? [];

  return (
    <Card>
      <CardHeader className="flex flex-wrap flex-row items-center justify-between gap-2 py-2.5">
        <div>
          <CardTitle className="text-sm">
            Tổng hợp phản hồi chuyên gia (HITL ·{" "}
            {(data?.total_feedback ?? 0).toLocaleString("vi-VN")} đánh giá)
          </CardTitle>
          {data?.overall_false_positive_rate != null ? (
            <p className="mt-0.5 text-[11px] text-ink-muted">
              Tỷ lệ ngoại lệ ngành tổng thể:{" "}
              <strong className="num text-ink">
                {formatPercent(data.overall_false_positive_rate, { decimals: 1 })}
              </strong>
            </p>
          ) : null}
        </div>
        <Input
          aria-label="Lọc mã ngành ICB cấp 2"
          placeholder="Lọc ICB cấp 2 (VD: 2300)..."
          value={icbFilter}
          onChange={(e) => setIcbFilter(e.target.value)}
          className="h-7 w-48 text-xs"
        />
      </CardHeader>
      <CardContent className="space-y-3 p-3.5 text-xs">
        {data?.mrm_governance_note ? (
          <div className="rounded-md border border-border bg-canvas px-3 py-2 text-[11px] text-ink-muted">
            {data.mrm_governance_note}
          </div>
        ) : null}

        {items.length === 0 ? (
          <p className="text-ink-muted">
            Chưa có phản hồi chuyên gia nào được ghi nhận cho lát cắt hiện tại.
          </p>
        ) : (
          <div className="overflow-x-auto rounded border border-border">
            <table className="w-full border-collapse text-xs">
              <thead>
                <tr className="border-b border-border bg-surface-muted/70 text-ink-muted">
                  <th className="px-3 py-2 text-left">Quy tắc kế toán</th>
                  <th className="px-3 py-2 text-left">Ngành ICB</th>
                  <th className="num px-3 py-2 text-right">Tổng</th>
                  <th className="num px-3 py-2 text-right">Xác nhận rủi ro</th>
                  <th className="num px-3 py-2 text-right">Ngoại lệ ngành</th>
                  <th className="num px-3 py-2 text-right">Tỷ lệ ngoại lệ</th>
                  <th className="px-3 py-2 text-left">Lý do phổ biến</th>
                </tr>
              </thead>
              <tbody>
                {items.map((cell) => (
                  <tr
                    key={`${cell.signal_code}-${cell.icb_code_level2}`}
                    className="border-b border-border/60 last:border-b-0"
                  >
                    <td className="px-3 py-2 font-medium text-ink">
                      {humanizeSignalCode(cell.signal_code)}
                    </td>
                    <td className="px-3 py-2 font-mono text-ink-muted">
                      {cell.icb_code_level2 || "—"}
                    </td>
                    <td className="num px-3 py-2 text-right text-ink">
                      {cell.total_count}
                    </td>
                    <td className="num px-3 py-2 text-right text-risk-high">
                      {cell.confirmed_risk_count}
                    </td>
                    <td className="num px-3 py-2 text-right text-risk-low">
                      {cell.benign_exception_count}
                    </td>
                    <td className="num px-3 py-2 text-right font-semibold text-ink">
                      {formatPercent(cell.false_positive_rate, { decimals: 1 })}
                    </td>
                    <td className="px-3 py-2 text-[11px] text-ink-muted">
                      {(cell.top_reason_categories ?? [])
                        .map((r) => REASON_LABELS_VI[r] ?? r)
                        .join(", ") || "—"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </CardContent>
    </Card>
  );
}
