"use client";

import * as React from "react";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { FileSearch, RefreshCw } from "lucide-react";
import { RunStatusBadge, VerifierStatusBadge } from "@/components/forensic/ForensicBadges";
import { EmptyState, ErrorState, PageSkeleton } from "@/components/layout/StateBlocks";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input, Select } from "@/components/ui/primitives";
import { useAuthSession } from "@/hooks/use-auth-workspace";
import { canUseForensicAgent } from "@/hooks/use-forensic-agent";
import { agentsApi } from "@/lib/agents-api";
import { COMPLIANCE_DISCLAIMER_VI } from "@/lib/compliance";
import { formatDateVi } from "@/lib/format";

const PAGE_SIZE = 20;

export default function InvestigationsHistoryPage() {
  const authSession = useAuthSession();
  const isAuthenticated = authSession.data?.authenticated === true;
  const allowed =
    isAuthenticated && canUseForensicAgent(authSession.data?.user?.role);

  const [tickerFilter, setTickerFilter] = React.useState("");
  const [statusFilter, setStatusFilter] = React.useState("");
  const [offset, setOffset] = React.useState(0);

  const listQuery = useQuery({
    queryKey: [
      "forensic-investigations-list",
      tickerFilter.trim().toUpperCase(),
      statusFilter,
      offset,
    ],
    queryFn: ({ signal }) =>
      agentsApi.listInvestigations(
        {
          ticker: tickerFilter.trim().toUpperCase() || undefined,
          status: (statusFilter || undefined) as
            | "PENDING"
            | "RUNNING"
            | "AWAITING_HUMAN"
            | "RESUME_PENDING"
            | "COMPLETED"
            | "ABSTAINED"
            | "FAILED"
            | "CANCELLED"
            | undefined,
          limit: PAGE_SIZE,
          offset,
        },
        signal,
      ),
    enabled: allowed,
  });

  if (authSession.isLoading) {
    return <PageSkeleton />;
  }

  if (!isAuthenticated) {
    return (
      <div className="mx-auto max-w-2xl space-y-4 py-8">
        <EmptyState
          title="Đăng nhập để xem lịch sử điều tra AI"
          description="Danh sách các phiên điều tra định lượng chuyên sâu gắn với tài khoản của bạn."
          actions={
            <Link
              href="/auth/login?next=/investigations"
              className={buttonVariants({ size: "sm" })}
            >
              Đăng nhập
            </Link>
          }
        />
        <p className="text-[11px] text-ink-subtle">{COMPLIANCE_DISCLAIMER_VI}</p>
      </div>
    );
  }

  const items = listQuery.data?.items ?? [];
  const total = listQuery.data?.total ?? 0;

  return (
    <div className="space-y-4">
      <div className="flex flex-col justify-between gap-3 border-b border-border pb-3 sm:flex-row sm:items-end">
        <div>
          <h1 className="flex items-center gap-2 text-xl font-semibold tracking-tight text-ink">
            <FileSearch className="size-5 text-accent-ink" aria-hidden="true" />
            <span>Lịch sử Điều tra AI Chuyên sâu</span>
          </h1>
          <p className="mt-1 text-[13px] text-ink-muted">
            Tra cứu lại các hồ sơ kiểm định định lượng, trạng thái phê duyệt HITL và bằng chứng BCTC đã chạy.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Input
            aria-label="Lọc theo mã chứng khoán"
            placeholder="Lọc mã CK (VD: FPT)..."
            value={tickerFilter}
            onChange={(e) => {
              setTickerFilter(e.target.value);
              setOffset(0);
            }}
            className="h-8 w-40 text-xs"
          />
          <Select
            aria-label="Lọc theo trạng thái phiên điều tra"
            value={statusFilter}
            onChange={(e) => {
              setStatusFilter(e.target.value);
              setOffset(0);
            }}
            className="h-8 text-xs"
          >
            <option value="">Tất cả trạng thái</option>
            <option value="AWAITING_HUMAN">Chờ chuyên gia duyệt</option>
            <option value="COMPLETED">Hoàn tất</option>
            <option value="RUNNING">Đang xử lý</option>
            <option value="ABSTAINED">Từ chối kết luận</option>
            <option value="FAILED">Thất bại</option>
          </Select>
          <Button
            type="button"
            variant="outline"
            size="xs"
            disabled={listQuery.isFetching}
            onClick={() => void listQuery.refetch()}
          >
            <RefreshCw className="size-3.5" aria-hidden="true" />
            <span>Tải lại</span>
          </Button>
        </div>
      </div>

      {listQuery.isLoading ? (
        <PageSkeleton />
      ) : listQuery.isError ? (
        <ErrorState
          message={
            listQuery.error instanceof Error
              ? listQuery.error.message
              : "Không thể tải danh sách phiên điều tra AI."
          }
          onRetry={() => void listQuery.refetch()}
        />
      ) : items.length === 0 ? (
        <EmptyState
          title="Chưa có phiên điều tra AI nào"
          description="Mở bất kỳ hồ sơ doanh nghiệp nào (ví dụ FPT, HPG, VNM) và bấm nút Điều tra AI để khởi tạo hồ sơ kiểm định đầu tiên."
          action={
            <Link href="/screener" className={buttonVariants({ size: "sm" })}>
              Đi tới Sàng lọc doanh nghiệp →
            </Link>
          }
        />
      ) : (
        <Card>
          <CardHeader className="border-b border-border py-2.5">
            <CardTitle className="text-sm">
              Danh sách phiên điều tra ({total.toLocaleString("vi-VN")})
            </CardTitle>
          </CardHeader>
          <CardContent className="overflow-x-auto p-0">
            <table className="w-full border-collapse text-xs">
              <thead>
                <tr className="border-b border-border bg-surface-muted/70 text-ink-muted">
                  <th className="px-3 py-2 text-left">Mã CK</th>
                  <th className="px-3 py-2 text-left">Trạng thái</th>
                  <th className="px-3 py-2 text-left">Kiểm định</th>
                  <th className="px-3 py-2 text-left">Thời điểm tạo</th>
                  <th className="px-3 py-2 text-right">Hồ sơ</th>
                </tr>
              </thead>
              <tbody>
                {items.map((run) => (
                  <tr key={run.run_id} className="border-b border-border/60 last:border-b-0">
                    <td className="px-3 py-2 font-mono font-semibold text-ink">
                      {run.ticker}
                    </td>
                    <td className="px-3 py-2">
                      <RunStatusBadge status={run.status} />
                    </td>
                    <td className="px-3 py-2">
                      {run.verifier_status ? (
                        <VerifierStatusBadge status={run.verifier_status} />
                      ) : (
                        <span className="text-ink-subtle">—</span>
                      )}
                    </td>
                    <td className="num px-3 py-2 text-ink-muted">
                      {formatDateVi(run.created_at)}
                    </td>
                    <td className="px-3 py-2 text-right">
                      <Link
                        href={`/investigations/${run.run_id}`}
                        className={buttonVariants({ variant: "outline", size: "xs" })}
                      >
                        Mở hồ sơ →
                      </Link>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            {total > PAGE_SIZE || offset > 0 ? (
              <div className="flex items-center justify-between gap-2 border-t border-border px-3 py-2 text-xs">
                <span className="num text-ink-muted">
                  Hiển thị {offset + 1}–{Math.min(offset + items.length, total)} / {total}
                </span>
                <div className="flex items-center gap-1.5">
                  <Button
                    type="button"
                    variant="outline"
                    size="xs"
                    disabled={offset === 0 || listQuery.isFetching}
                    onClick={() => setOffset((prev) => Math.max(0, prev - PAGE_SIZE))}
                  >
                    Trang trước
                  </Button>
                  <Button
                    type="button"
                    variant="outline"
                    size="xs"
                    disabled={offset + PAGE_SIZE >= total || listQuery.isFetching}
                    onClick={() => setOffset((prev) => prev + PAGE_SIZE)}
                  >
                    Trang sau
                  </Button>
                </div>
              </div>
            ) : null}
          </CardContent>
        </Card>
      )}
      <p className="text-[11px] text-ink-subtle">{COMPLIANCE_DISCLAIMER_VI}</p>
    </div>
  );
}
