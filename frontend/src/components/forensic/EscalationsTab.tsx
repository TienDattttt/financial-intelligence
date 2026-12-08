"use client";

import * as React from "react";
import { AlertTriangle, CheckCircle2, FileSearch, ShieldAlert } from "lucide-react";
import { EscalationStatusBadge } from "@/components/forensic/ForensicBadges";
import { useForensicDrawerActions } from "@/components/providers/overlay-context";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input, Select } from "@/components/ui/primitives";
import {
  useForensicEscalations,
  usePatchForensicEscalation,
} from "@/hooks/use-forensic-agent";
import {
  AgentApiError,
  type EscalationPatchStatus,
  type EscalationStatus,
} from "@/lib/agents-api";
import {
  ESCALATION_CATEGORY_LABELS,
  formatDateTimeVi,
  sanitizeForensicText,
} from "@/lib/forensic-labels";
import { cn } from "@/lib/utils";

const MAX_NOTE_LEN = 1000;

export function EscalationsTab() {
  const { openForensicDrawer } = useForensicDrawerActions();
  const [statusFilter, setStatusFilter] = React.useState<"" | EscalationStatus>("");
  const [selectedId, setSelectedId] = React.useState<string>("");
  const [draftNotes, setDraftNotes] = React.useState<Record<string, string>>({});
  const [feedback, setFeedback] = React.useState<{
    kind: "success" | "error";
    text: string;
  } | null>(null);

  const escalationsQuery = useForensicEscalations({
    status: statusFilter || undefined,
    limit: 50,
    offset: 0,
  });
  const patchMutation = usePatchForensicEscalation();

  const items = React.useMemo(
    () => escalationsQuery.data?.items ?? [],
    [escalationsQuery.data?.items],
  );
  const activeItem =
    items.find((item) => item.escalation_id === selectedId) ?? items[0] ?? null;
  const activeNote = activeItem
    ? (draftNotes[activeItem.escalation_id] ??
      (activeItem.resolution_note ?? "").slice(0, MAX_NOTE_LEN))
    : "";

  const handleSelectItem = (escalationId: string) => {
    setSelectedId(escalationId);
    setFeedback(null);
  };

  const handlePatch = (nextStatus: EscalationPatchStatus) => {
    if (!activeItem) return;
    setFeedback(null);
    const cleanedNote = sanitizeForensicText(activeNote).slice(0, MAX_NOTE_LEN);
    patchMutation.mutate(
      {
        escalationId: activeItem.escalation_id,
        payload: {
          status: nextStatus,
          resolution_note: cleanedNote || null,
        },
      },
      {
        onSuccess: (updated) => {
          setFeedback({
            kind: "success",
            text:
              updated.status === "CLOSED"
                ? `Đã đóng mục giám sát AI cho ${updated.ticker}.`
                : `Đã xác nhận tiếp nhận mục giám sát AI cho ${updated.ticker}.`,
          });
          setDraftNotes((prev) => ({
            ...prev,
            [updated.escalation_id]: (updated.resolution_note ?? "").slice(0, MAX_NOTE_LEN),
          }));
        },
        onError: (err) => {
          setFeedback({
            kind: "error",
            text:
              err instanceof AgentApiError
                ? err.detail
                : "Không thể cập nhật trạng thái mục giám sát AI.",
          });
        },
      },
    );
  };

  return (
    <div className="space-y-3">
      {feedback ? (
        <div
          role={feedback.kind === "error" ? "alert" : "status"}
          className={cn(
            "flex items-center gap-2 rounded-md border px-3 py-2 text-xs",
            feedback.kind === "success"
              ? "border-risk-low/35 bg-risk-low-soft text-risk-low"
              : "border-risk-high/35 bg-risk-high-soft text-risk-high",
          )}
        >
          {feedback.kind === "error" ? (
            <AlertTriangle className="size-3.5 shrink-0" aria-hidden="true" />
          ) : (
            <CheckCircle2 className="size-3.5 shrink-0" aria-hidden="true" />
          )}
          <span>{feedback.text}</span>
        </div>
      ) : null}

      <div className="grid gap-4 lg:grid-cols-12">
        <Card className="lg:col-span-5">
          <CardHeader className="flex flex-row items-center justify-between gap-2 py-2.5">
            <CardTitle className="flex items-center gap-1.5 text-sm">
              <ShieldAlert className="size-4 text-accent-ink" aria-hidden="true" />
              Mục chuyển cấp từ Điều tra AI ({escalationsQuery.data?.total ?? 0})
            </CardTitle>
            <Select
              aria-label="Lọc trạng thái giám sát AI"
              value={statusFilter}
              onChange={(e) => {
                setStatusFilter(e.target.value as "" | EscalationStatus);
                setFeedback(null);
              }}
              className="h-7 text-xs"
            >
              <option value="">Tất cả trạng thái</option>
              <option value="OPEN">Chờ tiếp nhận</option>
              <option value="ACKNOWLEDGED">Đã tiếp nhận</option>
              <option value="CLOSED">Đã đóng</option>
            </Select>
          </CardHeader>
          <CardContent className="space-y-2 p-3">
            {escalationsQuery.isLoading ? (
              <p className="text-xs text-ink-muted">Đang tải danh sách giám sát AI...</p>
            ) : escalationsQuery.isError ? (
              <p role="alert" className="text-xs text-risk-high">
                {escalationsQuery.error instanceof AgentApiError
                  ? escalationsQuery.error.detail
                  : "Không thể tải danh sách mục giám sát AI."}
              </p>
            ) : items.length === 0 ? (
              <p className="text-xs text-ink-muted">
                Chưa có mục chuyển cấp nào khớp bộ lọc trạng thái hiện tại.
              </p>
            ) : (
              items.map((item) => (
                <button
                  key={item.escalation_id}
                  type="button"
                  onClick={() => handleSelectItem(item.escalation_id)}
                  className={cn(
                    "w-full rounded-md border p-2.5 text-left text-xs transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
                    activeItem?.escalation_id === item.escalation_id
                      ? "border-accent-ink bg-accent-soft/60"
                      : "border-border hover:bg-surface-hover/50",
                  )}
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="font-mono font-semibold text-ink">
                      {item.ticker} · {ESCALATION_CATEGORY_LABELS[item.category]}
                    </span>
                    <EscalationStatusBadge status={item.status} />
                  </div>
                  <p className="mt-1 line-clamp-2 text-[11px] text-ink-muted">
                    {sanitizeForensicText(item.summary_vi)}
                  </p>
                  <div className="num mt-1 text-[10px] text-ink-subtle">
                    Cập nhật: {formatDateTimeVi(item.updated_at)}
                  </div>
                </button>
              ))
            )}
          </CardContent>
        </Card>

        <Card className="lg:col-span-7">
          <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-2 py-2.5">
            <CardTitle className="text-sm">
              {activeItem
                ? `Chi tiết giám sát: ${activeItem.ticker} · ${ESCALATION_CATEGORY_LABELS[activeItem.category]}`
                : "Chọn một mục chuyển cấp để xử lý"}
            </CardTitle>
            {activeItem ? (
              <Button
                type="button"
                variant="outline"
                size="xs"
                onClick={() =>
                  openForensicDrawer({
                    ticker: activeItem.ticker,
                    runId: activeItem.run_id,
                  })
                }
              >
                <FileSearch className="size-3.5" aria-hidden="true" />
                Mở hồ sơ điều tra
              </Button>
            ) : null}
          </CardHeader>
          <CardContent className="space-y-3 p-3.5 text-xs">
            {activeItem ? (
              <>
                <div className="space-y-1.5 rounded-md border border-border bg-canvas p-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <EscalationStatusBadge status={activeItem.status} />
                    <span className="num text-[11px] text-ink-muted">
                      Khởi tạo: {formatDateTimeVi(activeItem.created_at)}
                    </span>
                  </div>
                  <p className="leading-5 text-ink">
                    {sanitizeForensicText(activeItem.summary_vi)}
                  </p>
                  <p className="num text-[11px] text-ink-muted">
                    Bằng chứng định lượng kèm theo: {activeItem.evidence_refs.length} mục đã đối chiếu.
                  </p>
                </div>

                <label htmlFor="esc-resolution-note" className="block space-y-1">
                  <div className="flex items-center justify-between">
                    <span className="font-medium text-ink">
                      Ghi chú xử lý vận hành (tối đa {MAX_NOTE_LEN} ký tự)
                    </span>
                    <span className="num text-[11px] text-ink-subtle">
                      {activeNote.length}/{MAX_NOTE_LEN}
                    </span>
                  </div>
                  <Input
                    id="esc-resolution-note"
                    maxLength={MAX_NOTE_LEN}
                    placeholder="Ghi nhận kết quả rà soát đối chiếu nguồn dữ liệu..."
                    value={activeNote}
                    disabled={patchMutation.isPending}
                    onChange={(e) =>
                      setDraftNotes((prev) => ({
                        ...prev,
                        [activeItem.escalation_id]: e.target.value.slice(0, MAX_NOTE_LEN),
                      }))
                    }
                    className="h-8 text-xs"
                  />
                </label>

                <div className="flex flex-wrap items-center gap-2">
                  {activeItem.status !== "CLOSED" ? (
                    <Button
                      type="button"
                      size="xs"
                      variant="outline"
                      disabled={
                        patchMutation.isPending || activeItem.status === "ACKNOWLEDGED"
                      }
                      onClick={() => handlePatch("ACKNOWLEDGED")}
                    >
                      Xác nhận tiếp nhận
                    </Button>
                  ) : null}
                  <Button
                    type="button"
                    size="xs"
                    disabled={
                      patchMutation.isPending || activeItem.status === "CLOSED"
                    }
                    onClick={() => handlePatch("CLOSED")}
                  >
                    Đóng mục giám sát
                  </Button>
                </div>
              </>
            ) : (
              <p className="text-ink-muted">
                Chọn một mục ở cột bên trái để xem tóm tắt, mở hồ sơ điều tra gốc và cập nhật trạng thái xử lý.
              </p>
            )}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
