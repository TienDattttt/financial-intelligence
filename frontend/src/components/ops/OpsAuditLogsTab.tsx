"use client";

import * as React from "react";
import { useQuery } from "@tanstack/react-query";
import { ErrorState, TableSkeleton } from "@/components/layout/StateBlocks";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge, Input } from "@/components/ui/primitives";
import { ApiError } from "@/lib/api-client";
import {
  formatAuditActionLabelVi,
  formatAuditOutcomeLabelVi,
} from "@/lib/audit-labels";
import { opsApi } from "@/lib/auth-api";
import { formatDateVi } from "@/lib/format";

const AUDIT_PAGE_SIZE = 30;

export function OpsAuditLogsTab() {
  const [actionFilter, setActionFilter] = React.useState("");
  const [offset, setOffset] = React.useState(0);

  const trimmedAction = actionFilter.trim();
  const auditQuery = useQuery({
    queryKey: ["ops-audit-logs", AUDIT_PAGE_SIZE, offset, trimmedAction],
    queryFn: ({ signal }) =>
      opsApi.getAuditLogs(
        {
          limit: AUDIT_PAGE_SIZE,
          offset,
          action: trimmedAction || undefined,
        },
        signal,
      ),
    placeholderData: (prev) => prev,
  });

  const items = auditQuery.data?.items ?? [];
  const total = auditQuery.data?.total ?? 0;

  return (
    <Card>
      <CardHeader className="flex flex-wrap flex-row items-center justify-between gap-2 py-2.5">
        <CardTitle className="text-sm">
          Nhật ký kiểm toán hệ thống ({total.toLocaleString("vi-VN")})
        </CardTitle>
        <Input
          aria-label="Lọc hành động kiểm toán"
          placeholder="Lọc mã hành động (VD: QA_TICKET_DECIDED)..."
          value={actionFilter}
          onChange={(e) => {
            setActionFilter(e.target.value);
            setOffset(0);
          }}
          className="h-7 w-64 text-xs"
        />
      </CardHeader>
      <CardContent className="p-0">
        {auditQuery.isLoading ? (
          <div className="p-4">
            <TableSkeleton rows={5} />
          </div>
        ) : auditQuery.isError ? (
          <div className="p-4">
            <ErrorState
              message={
                auditQuery.error instanceof ApiError
                  ? auditQuery.error.message
                  : "Không thể tải nhật ký kiểm toán."
              }
              onRetry={() => void auditQuery.refetch()}
            />
          </div>
        ) : items.length === 0 ? (
          <p className="p-4 text-xs text-ink-muted">
            Không có bản ghi kiểm toán nào khớp bộ lọc hiện tại.
          </p>
        ) : (
          <>
            <div className="overflow-x-auto">
              <table className="w-full border-collapse text-xs">
                <thead>
                  <tr className="border-b border-border bg-surface-muted/70 text-ink-muted">
                    <th className="px-3 py-2 text-left">Thời điểm</th>
                    <th className="px-3 py-2 text-left">Hành động</th>
                    <th className="px-3 py-2 text-left">Vai trò</th>
                    <th className="px-3 py-2 text-left">Tài nguyên</th>
                    <th className="px-3 py-2 text-right">Kết quả</th>
                  </tr>
                </thead>
                <tbody>
                  {items.map((ev) => (
                    <tr key={ev.audit_id} className="border-b border-border/60">
                      <td className="num px-3 py-2 text-ink-muted">
                        {formatDateVi(ev.created_at)}
                      </td>
                      <td className="px-3 py-2 font-medium text-ink">
                        <div>{formatAuditActionLabelVi(ev.action)}</div>
                        <div className="font-mono text-[10px] text-ink-subtle">{ev.action}</div>
                      </td>
                      <td className="px-3 py-2 text-ink-muted">{ev.actor_role}</td>
                      <td className="px-3 py-2 font-mono text-[11px] text-ink-muted">
                        {ev.resource_id}
                      </td>
                      <td className="px-3 py-2 text-right">
                        <Badge
                          className={
                            ev.outcome === "SUCCESS"
                              ? "bg-risk-low-soft text-risk-low"
                              : "bg-risk-high-soft text-risk-high"
                          }
                        >
                          {formatAuditOutcomeLabelVi(ev.outcome)}
                        </Badge>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {total > AUDIT_PAGE_SIZE || offset > 0 ? (
              <div className="flex items-center justify-between gap-2 border-t border-border px-4 py-2 text-xs">
                <span className="num text-ink-muted">
                  Hiển thị {offset + 1}–{Math.min(offset + items.length, total)} /{" "}
                  {total}
                </span>
                <div className="flex items-center gap-1.5">
                  <Button
                    type="button"
                    variant="outline"
                    size="xs"
                    disabled={offset === 0 || auditQuery.isFetching}
                    onClick={() =>
                      setOffset((prev) => Math.max(0, prev - AUDIT_PAGE_SIZE))
                    }
                  >
                    Trang trước
                  </Button>
                  <Button
                    type="button"
                    variant="outline"
                    size="xs"
                    disabled={
                      offset + AUDIT_PAGE_SIZE >= total || auditQuery.isFetching
                    }
                    onClick={() => setOffset((prev) => prev + AUDIT_PAGE_SIZE)}
                  >
                    Trang sau
                  </Button>
                </div>
              </div>
            ) : null}
          </>
        )}
      </CardContent>
    </Card>
  );
}
