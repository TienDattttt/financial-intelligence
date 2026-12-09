"use client";

import * as React from "react";
import Link from "next/link";
import { Dialog } from "@base-ui/react/dialog";
import { ExternalLink, FileSearch, RefreshCw, ShieldAlert, X } from "lucide-react";
import {
  AbstentionsSection,
  InvestigationLaunchCard,
  TerminalOutcomeCard,
} from "@/components/forensic/DisclosureAbstentionPanels";
import {
  AtomicClaimsSection,
  CertifiedDossierView,
} from "@/components/forensic/DossierSections";
import {
  AgentErrorBanner,
  ExecutionModeBadge,
  RunStatusBadge,
  VerifierStatusBadge,
} from "@/components/forensic/ForensicBadges";
import { HitlReviewCard } from "@/components/forensic/HitlReviewCard";
import { ToolTraceAccordion } from "@/components/forensic/ToolTraceAccordion";
import { useOverlayState } from "@/components/providers/overlay-context";
import { Button, buttonVariants } from "@/components/ui/button";
import { Select, Skeleton } from "@/components/ui/primitives";
import { useAuthSession, useOptionalQueryClient } from "@/hooks/use-auth-workspace";
import {
  canUseForensicAgent,
  isTerminalInvestigationStatus,
  useForensicInvestigation,
  useForensicInvestigations,
  useResumeForensicInvestigation,
  useStartForensicInvestigation,
} from "@/hooks/use-forensic-agent";
import {
  AgentApiError,
  parseCertifiedDossier,
  parseInterruptPayload,
} from "@/lib/agents-api";
import {
  clearObservedSnapshotId,
  publishObservedSnapshotId,
} from "@/lib/api-client";
import { COMPLIANCE_DISCLAIMER_VI } from "@/lib/compliance";
import { RUN_STATUS_META, sanitizeForensicText } from "@/lib/forensic-labels";
import { formatDateVi } from "@/lib/format";

export function InvestigationDrawer() {
  const overlay = useOverlayState();
  const queryClient = useOptionalQueryClient();
  const authSession = useAuthSession();
  const userRole =
    authSession.data?.authenticated === true ? authSession.data?.user?.role : null;
  const allowed = canUseForensicAgent(userRole);

  const drawer = overlay?.forensicDrawer;
  const open = Boolean(drawer?.open && drawer?.ticker);
  const ticker = drawer?.ticker ?? "";
  const triggerEventId = drawer?.triggerEventId ?? null;
  const explicitRunId = drawer?.runId ?? null;
  const closeDrawer = overlay?.closeForensicDrawer;
  const setDrawerRunId = overlay?.setForensicDrawerRunId;

  const [includePdf, setIncludePdf] = React.useState(true);
  const [hitlEnabled, setHitlEnabled] = React.useState(true);
  const historyContextKey = `${ticker}|${triggerEventId ?? ""}`;
  const [selectedHistoryState, setSelectedHistoryState] = React.useState<{
    key: string;
    runId: string;
  } | null>(null);
  const selectedHistoryRunId =
    selectedHistoryState?.key === historyContextKey
      ? selectedHistoryState.runId
      : null;

  const listQuery = useForensicInvestigations(
    { ticker, trigger_event_id: triggerEventId ?? undefined, limit: 5 },
    { enabled: open && allowed && Boolean(ticker) && !explicitRunId },
  );
  const historyItems = listQuery.data?.items ?? [];
  const resolvedRunId =
    explicitRunId ?? selectedHistoryRunId ?? historyItems[0]?.run_id ?? null;

  const detailQuery = useForensicInvestigation(resolvedRunId, {
    enabled: open && allowed && Boolean(resolvedRunId),
  });
  const startMutation = useStartForensicInvestigation();
  const resumeMutation = useResumeForensicInvestigation();
  const { reset: resetStartMutation } = startMutation;
  const { reset: resetResumeMutation } = resumeMutation;
  const startGenRef = React.useRef(0);
  const liveContextRef = React.useRef({ open, ticker });
  React.useEffect(() => {
    liveContextRef.current = { open, ticker };
  }, [open, ticker]);

  React.useEffect(() => {
    startGenRef.current += 1;
    resetStartMutation();
    resetResumeMutation();
  }, [ticker, triggerEventId, resetStartMutation, resetResumeMutation]);

  const detail = detailQuery.data ?? null;
  const dossier = React.useMemo(() => parseCertifiedDossier(detail?.dossier), [detail?.dossier]);
  const interruptPayload = React.useMemo(
    () => parseInterruptPayload(detail?.interrupt_payload),
    [detail?.interrupt_payload],
  );
  const announcement = open && detail?.status ? RUN_STATUS_META[detail.status].announcementVi : "";

  const handleStart = (opts?: { forceRefresh?: boolean; skipPin?: boolean }) => {
    if (!ticker) return;
    const targetTicker = ticker;
    const gen = ++startGenRef.current;
    startMutation.mutate(
      {
        ticker: targetTicker,
        trigger_event_id: triggerEventId,
        include_pdf: includePdf,
        hitl_enabled: hitlEnabled,
        force_refresh: opts?.forceRefresh ?? false,
        skipPinnedSnapshot: opts?.skipPin ?? false,
      },
      {
        onSuccess: (created) => {
          if (
            startGenRef.current !== gen ||
            !liveContextRef.current.open ||
            liveContextRef.current.ticker !== targetTicker
          ) {
            return;
          }
          if (created.snapshot_id) {
            publishObservedSnapshotId(created.snapshot_id);
          }
          setDrawerRunId?.(created.run_id);
        },
      },
    );
  };

  const handleResetExpiredSnapshot = () => {
    clearObservedSnapshotId();
    void queryClient?.invalidateQueries({ queryKey: ["health"] });
    void queryClient?.invalidateQueries({ queryKey: ["meta-periods"] });
    startMutation.reset();
    resumeMutation.reset();
    handleStart({ forceRefresh: false, skipPin: true });
  };

  const resumeBannerError =
    resumeMutation.error instanceof AgentApiError &&
    (resumeMutation.error.status === 409 || resumeMutation.error.status === 401)
      ? resumeMutation.error
      : null;
  const activeError =
    startMutation.error ??
    resumeBannerError ??
    detailQuery.error ??
    listQuery.error;
  const canForceRefresh =
    allowed && Boolean(detail) && isTerminalInvestigationStatus(detail?.status);
  const isWaitingWorker =
    detail?.status === "PENDING" ||
    detail?.status === "RUNNING" ||
    detail?.status === "RESUME_PENDING";
  const disclaimerText = sanitizeForensicText(
    detail?.compliance_disclaimer_vi,
    COMPLIANCE_DISCLAIMER_VI,
  );

  return (
    <Dialog.Root
      open={open}
      onOpenChange={(nextOpen) => {
        if (!nextOpen) {
          startGenRef.current += 1;
          startMutation.reset();
          resumeMutation.reset();
          closeDrawer?.();
        }
      }}
    >
      <Dialog.Portal>
        <Dialog.Backdrop className="fixed inset-0 z-50 bg-ink/35 transition-opacity duration-[260ms] ease-[cubic-bezier(0.22,1,0.36,1)] data-[starting-style]:opacity-0 data-[ending-style]:opacity-0 motion-reduce:transition-none dark:bg-black/55" />
        <Dialog.Popup
          aria-modal="true"
          aria-label={`Hồ sơ điều tra AI cho ${ticker || "doanh nghiệp"}`}
          className="fixed inset-y-0 right-0 z-50 flex h-full w-full max-w-[560px] flex-col border-l border-border-strong bg-surface text-ink shadow-popover transition-transform duration-[260ms] ease-[cubic-bezier(0.22,1,0.36,1)] focus:outline-none data-[starting-style]:translate-x-full data-[ending-style]:translate-x-full motion-reduce:transition-none"
        >
          <div role="status" aria-live="polite" aria-atomic="true" className="sr-only">
            {announcement}
          </div>

          <div className="flex items-start justify-between gap-2 border-b border-border px-4 py-3">
            <div className="min-w-0 space-y-1">
              <div className="flex flex-wrap items-center gap-1.5">
                <span className="inline-flex items-center gap-1 text-xs font-medium text-accent-ink">
                  <FileSearch className="size-3.5" aria-hidden="true" />
                  <span>Điều tra cảnh báo sớm AI</span>
                </span>
                {ticker ? (
                  <span className="rounded-sm bg-primary px-1.5 py-0.5 font-mono text-[11px] font-semibold text-primary-foreground">
                    {ticker}
                  </span>
                ) : null}
              </div>
              <Dialog.Title className="truncate text-[15px] font-semibold text-ink">
                Hồ sơ phân tích điều tra {ticker}
              </Dialog.Title>
              <Dialog.Description className="text-xs text-ink-muted">
                {detail
                  ? `Dữ liệu đến ${formatDateVi(detail.as_of_date)} · ${
                      detail.trigger_type === "ALERT_EVENT"
                        ? "Tự động từ cảnh báo"
                        : "Theo yêu cầu chuyên viên"
                    }`
                  : "Đối chiếu đa nguồn định lượng BCTC, TT99/2025, kịch bản sốc và công bố thông tin."}
              </Dialog.Description>
              {detail ? (
                <div className="flex flex-wrap items-center gap-1.5 pt-1">
                  <RunStatusBadge status={detail.status} />
                  {detail.verifier_status ? (
                    <VerifierStatusBadge status={detail.verifier_status} />
                  ) : null}
                  <ExecutionModeBadge mode={detail.execution_mode} />
                </div>
              ) : null}
            </div>

            <div className="flex shrink-0 items-center gap-1">
              {allowed && resolvedRunId ? (
                <Link
                  href={`/investigations/${encodeURIComponent(resolvedRunId)}`}
                  onClick={() => closeDrawer?.()}
                  className={buttonVariants({ variant: "outline", size: "xs" })}
                >
                  <ExternalLink className="size-3" aria-hidden="true" />
                  <span className="hidden sm:inline">Mở toàn trang</span>
                </Link>
              ) : null}
              {canForceRefresh ? (
                <Button
                  type="button"
                  variant="outline"
                  size="xs"
                  disabled={startMutation.isPending}
                  onClick={() => handleStart({ forceRefresh: true })}
                  aria-label="Làm mới phiên điều tra"
                >
                  <RefreshCw className="size-3" aria-hidden="true" />
                  <span className="hidden sm:inline">Làm mới</span>
                </Button>
              ) : null}
              <Dialog.Close
                render={
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon-sm"
                    aria-label="Đóng ngăn kéo điều tra AI"
                  />
                }
              >
                <X className="size-4" aria-hidden="true" />
              </Dialog.Close>
            </div>
          </div>

          <div className="flex-1 space-y-4 overflow-y-auto p-4">
            {!allowed ? (
              <div className="space-y-2 rounded-lg border border-border bg-canvas p-4 text-xs">
                <p className="flex items-center gap-1.5 font-semibold text-ink">
                  <ShieldAlert className="size-4 text-accent-ink" aria-hidden="true" />
                  <span>Tính năng dành cho Chuyên viên phân tích &amp; Vận hành</span>
                </p>
                <p className="leading-5 text-ink-muted">
                  Tài khoản hiện tại không có quyền khởi tạo hoặc xem phiên điều tra AI tự động. Vui lòng sử dụng tài khoản vai trò Chuyên viên phân tích hoặc Vận hành nội bộ.
                </p>
              </div>
            ) : (
              <>
                {!explicitRunId && historyItems.length > 1 ? (
                  <div className="flex items-center justify-between gap-2 rounded-md border border-border bg-canvas px-3 py-2 text-xs">
                    <span className="font-medium text-ink-muted">Lịch sử phiên:</span>
                    <Select
                      aria-label="Chọn phiên điều tra trong lịch sử"
                      value={resolvedRunId ?? ""}
                      onChange={(e) =>
                        setSelectedHistoryState(
                          e.target.value
                            ? { key: historyContextKey, runId: e.target.value }
                            : null,
                        )
                      }
                      className="h-7 flex-1 text-xs"
                    >
                      {historyItems.map((item) => (
                        <option key={item.run_id} value={item.run_id}>
                          {formatDateVi(item.as_of_date)} ·{" "}
                          {RUN_STATUS_META[item.status]?.label ?? item.status}
                        </option>
                      ))}
                    </Select>
                  </div>
                ) : null}

                {activeError ? (
                  <AgentErrorBanner
                    error={activeError}
                    onResetSnapshot={handleResetExpiredSnapshot}
                    onRetrySync={() => {
                      startMutation.reset();
                      resumeMutation.reset();
                      void detailQuery.refetch();
                      void listQuery.refetch();
                    }}
                  />
                ) : null}

                {!resolvedRunId && !listQuery.isLoading ? (
                  <InvestigationLaunchCard
                    ticker={ticker}
                    includePdf={includePdf}
                    hitlEnabled={hitlEnabled}
                    isPending={startMutation.isPending}
                    onChangeIncludePdf={setIncludePdf}
                    onChangeHitlEnabled={setHitlEnabled}
                    onStart={() => handleStart({ forceRefresh: false })}
                  />
                ) : null}

                {listQuery.isLoading || (detailQuery.isLoading && !detail) ? (
                  <div className="space-y-3" aria-busy="true" aria-label="Đang tải hồ sơ điều tra">
                    <Skeleton className="h-20 w-full" />
                    <Skeleton className="h-28 w-full" />
                    <Skeleton className="h-24 w-full" />
                  </div>
                ) : null}

                {isWaitingWorker && detail ? (
                  <div className="space-y-2 rounded-md border border-border bg-canvas p-3 text-xs">
                    <p className="font-medium text-ink">
                      {RUN_STATUS_META[detail.status].announcementVi}
                    </p>
                    <Skeleton className="h-10 w-full" />
                  </div>
                ) : null}

                {detail?.status === "AWAITING_HUMAN" && interruptPayload ? (
                  <>
                    <HitlReviewCard
                      key={detail.run_id}
                      runId={detail.run_id}
                      ticker={detail.ticker}
                      interruptPayload={interruptPayload}
                      expiresAt={detail.awaiting_human_expires_at}
                      userRole={userRole}
                      isSubmitting={resumeMutation.isPending}
                      submitError={resumeMutation.error}
                      onSubmit={(payload, idempotencyKey) => {
                        resumeMutation.mutate({ runId: detail.run_id, payload, idempotencyKey });
                      }}
                    />
                    <AtomicClaimsSection claims={interruptPayload.claims} />
                    <AbstentionsSection abstentions={interruptPayload.abstentions} />
                  </>
                ) : null}

                {dossier ? <CertifiedDossierView dossier={dossier} /> : null}

                {!dossier && (detail?.status === "FAILED" || detail?.status === "CANCELLED") ? (
                  <TerminalOutcomeCard
                    status={detail.status}
                    errorCode={detail.error_code}
                    isPending={startMutation.isPending}
                    onRestart={() => handleStart({ forceRefresh: true })}
                  />
                ) : null}

                {detail && detail.steps.length > 0 ? (
                  <ToolTraceAccordion steps={detail.steps} />
                ) : null}
              </>
            )}
          </div>

          <footer className="border-t border-border bg-surface-muted/40 px-4 py-2.5 text-[11px] leading-4 text-ink-subtle">
            {disclaimerText}
          </footer>
        </Dialog.Popup>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
