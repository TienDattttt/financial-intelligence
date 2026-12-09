"use client";

import * as React from "react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { ArrowLeft, FileSearch, RefreshCw, ShieldAlert } from "lucide-react";
import {
  AbstentionsSection,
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
import { EmptyState, PageSkeleton } from "@/components/layout/StateBlocks";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/primitives";
import { useAuthSession, useOptionalQueryClient } from "@/hooks/use-auth-workspace";
import {
  canUseForensicAgent,
  isTerminalInvestigationStatus,
  useForensicInvestigation,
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

const UUID_RE =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export default function InvestigationDetailPage() {
  const params = useParams<{ runId: string }>();
  const router = useRouter();
  const queryClient = useOptionalQueryClient();
  const authSession = useAuthSession();

  const cleanRunId = React.useMemo(
    () => decodeURIComponent(params.runId ?? "").trim(),
    [params.runId],
  );
  const isValidUuid = UUID_RE.test(cleanRunId);

  const isAuthenticated = authSession.data?.authenticated === true;
  const userRole = isAuthenticated ? authSession.data?.user?.role : null;
  const allowed = isAuthenticated && canUseForensicAgent(userRole);

  const detailQuery = useForensicInvestigation(isValidUuid ? cleanRunId : null, {
    enabled: isValidUuid && allowed,
  });
  const startMutation = useStartForensicInvestigation();
  const resumeMutation = useResumeForensicInvestigation();

  const detail = detailQuery.data ?? null;
  const dossier = React.useMemo(
    () => parseCertifiedDossier(detail?.dossier),
    [detail?.dossier],
  );
  const interruptPayload = React.useMemo(
    () => parseInterruptPayload(detail?.interrupt_payload),
    [detail?.interrupt_payload],
  );

  if (!isValidUuid) {
    return (
      <div className="mx-auto max-w-2xl py-8">
        <EmptyState
          title="Mã phiên điều tra không hợp lệ"
          description="Đường dẫn hồ sơ điều tra yêu cầu định danh UUID hợp lệ. Vui lòng kiểm tra lại liên kết hoặc mở hồ sơ từ trang doanh nghiệp."
          action={
            <Link
              href="/screener"
              className={buttonVariants({ variant: "outline", size: "sm" })}
            >
              Mở bảng sàng lọc
            </Link>
          }
        />
      </div>
    );
  }

  if (authSession.isLoading) {
    return <PageSkeleton />;
  }

  if (!isAuthenticated) {
    return (
      <div className="mx-auto max-w-2xl space-y-4 py-8">
        <EmptyState
          title="Đăng nhập để xem hồ sơ điều tra AI"
          description="Hồ sơ điều tra định lượng được kiểm soát quyền truy cập theo tài khoản Chuyên viên phân tích hoặc Vận hành nội bộ."
          actions={
            <>
              <Link
                href={`/auth/login?next=${encodeURIComponent(`/investigations/${cleanRunId}`)}`}
                className={buttonVariants({ variant: "default", size: "sm" })}
              >
                Đăng nhập
              </Link>
              <Link
                href="/"
                className={buttonVariants({ variant: "outline", size: "sm" })}
              >
                Quay lại Tổng quan
              </Link>
            </>
          }
        />
        <p className="text-[11px] text-ink-subtle">{COMPLIANCE_DISCLAIMER_VI}</p>
      </div>
    );
  }

  if (!allowed) {
    return (
      <div className="mx-auto max-w-2xl py-8">
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2 text-base text-ink">
              <ShieldAlert className="size-4 text-accent-ink" aria-hidden="true" />
              <span>Tính năng dành cho Chuyên viên phân tích &amp; Vận hành</span>
            </CardTitle>
          </CardHeader>
          <CardContent className="space-y-3 text-xs text-ink-muted">
            <p className="leading-5">
              Tài khoản hiện tại không có quyền xem hoặc phê duyệt phiên điều tra AI tự động. Vui lòng sử dụng tài khoản vai trò Nhà nghiên cứu hoặc Vận hành nội bộ.
            </p>
            <div className="flex flex-wrap gap-2">
              <Link
                href="/profile"
                className={buttonVariants({ variant: "default", size: "sm" })}
              >
                Mở Hồ sơ cá nhân
              </Link>
              <Link
                href="/"
                className={buttonVariants({ variant: "outline", size: "sm" })}
              >
                Quay lại Tổng quan
              </Link>
            </div>
          </CardContent>
        </Card>
      </div>
    );
  }

  const launchFollowUpRun = (opts: { forceRefresh: boolean; skipPin?: boolean }) => {
    if (!detail?.ticker) return;
    startMutation.mutate(
      {
        ticker: detail.ticker,
        trigger_event_id: detail.trigger_event_id ?? null,
        include_pdf: detail.include_pdf ?? true,
        hitl_enabled: detail.hitl_enabled ?? true,
        force_refresh: opts.forceRefresh,
        skipPinnedSnapshot: opts.skipPin ?? false,
      },
      {
        onSuccess: (created) => {
          if (created.snapshot_id) {
            publishObservedSnapshotId(created.snapshot_id);
          }
          router.push(`/investigations/${encodeURIComponent(created.run_id)}`);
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
    if (detail?.ticker) {
      launchFollowUpRun({ forceRefresh: false, skipPin: true });
    } else {
      void detailQuery.refetch();
    }
  };

  const resumeBannerError =
    resumeMutation.error instanceof AgentApiError &&
    (resumeMutation.error.status === 409 || resumeMutation.error.status === 401)
      ? resumeMutation.error
      : null;
  const activeError =
    startMutation.error ?? resumeBannerError ?? detailQuery.error;
  const canForceRefresh =
    Boolean(detail) && isTerminalInvestigationStatus(detail?.status);
  const isWaitingWorker =
    detail?.status === "PENDING" ||
    detail?.status === "RUNNING" ||
    detail?.status === "RESUME_PENDING";
  const disclaimerText = sanitizeForensicText(
    detail?.compliance_disclaimer_vi,
    COMPLIANCE_DISCLAIMER_VI,
  );
  const announcement = detail?.status
    ? RUN_STATUS_META[detail.status].announcementVi
    : "";

  return (
    <div className="mx-auto max-w-4xl space-y-4">
      <div role="status" aria-live="polite" aria-atomic="true" className="sr-only">
        {announcement}
      </div>

      <header className="flex flex-wrap items-start justify-between gap-3 rounded-lg border border-border bg-surface p-4">
        <div className="space-y-1">
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="inline-flex items-center gap-1 text-xs font-medium text-accent-ink">
              <FileSearch className="size-3.5" aria-hidden="true" />
              <span>Hồ sơ điều tra cảnh báo sớm AI</span>
            </span>
            {detail?.ticker ? (
              <span className="rounded-sm bg-primary px-1.5 py-0.5 font-mono text-[11px] font-semibold text-primary-foreground">
                {detail.ticker}
              </span>
            ) : null}
          </div>
          <h1 className="text-lg font-semibold text-ink">
            {detail
              ? `Hồ sơ phân tích điều tra ${detail.ticker}`
              : "Đang nạp hồ sơ điều tra định lượng"}
          </h1>
          <p className="text-xs text-ink-muted">
            {detail
              ? `Dữ liệu đến ${formatDateVi(detail.as_of_date)} · ${
                  detail.trigger_type === "ALERT_EVENT"
                    ? "Tự động từ cảnh báo"
                    : "Theo yêu cầu chuyên viên"
                }`
              : "Đối chiếu đa nguồn định lượng BCTC, TT99/2025, kịch bản sốc và công bố thông tin."}
          </p>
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

        <div className="flex flex-wrap items-center gap-2">
          {detail?.ticker ? (
            <Link
              href={`/companies/${encodeURIComponent(detail.ticker)}`}
              className={buttonVariants({ variant: "outline", size: "xs" })}
            >
              <ArrowLeft className="size-3.5" aria-hidden="true" />
              <span>Xem hồ sơ {detail.ticker}</span>
            </Link>
          ) : null}
          {canForceRefresh ? (
            <Button
              type="button"
              variant="outline"
              size="xs"
              disabled={startMutation.isPending}
              aria-label="Làm mới phiên điều tra"
              onClick={() => launchFollowUpRun({ forceRefresh: true })}
            >
              <RefreshCw className="size-3.5" aria-hidden="true" />
              <span>Làm mới</span>
            </Button>
          ) : null}
        </div>
      </header>

      {activeError ? (
        <AgentErrorBanner
          error={activeError}
          onResetSnapshot={handleResetExpiredSnapshot}
          onRetrySync={() => {
            startMutation.reset();
            resumeMutation.reset();
            void detailQuery.refetch();
          }}
        />
      ) : null}

      {detailQuery.isLoading && !detail ? (
        <div className="space-y-3" aria-busy="true" aria-label="Đang tải hồ sơ điều tra">
          <Skeleton className="h-24 w-full" />
          <Skeleton className="h-36 w-full" />
          <Skeleton className="h-28 w-full" />
        </div>
      ) : null}

      {isWaitingWorker && detail ? (
        <div className="space-y-2 rounded-lg border border-border bg-surface p-4 text-xs">
          <p className="font-medium text-ink">
            {RUN_STATUS_META[detail.status].announcementVi}
          </p>
          <Skeleton className="h-10 w-full" />
        </div>
      ) : null}

      {detail?.status === "AWAITING_HUMAN" && interruptPayload ? (
        <div className="space-y-4">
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
              resumeMutation.mutate({
                runId: detail.run_id,
                payload,
                idempotencyKey,
              });
            }}
          />
          <AtomicClaimsSection claims={interruptPayload.claims} />
          <AbstentionsSection abstentions={interruptPayload.abstentions} />
        </div>
      ) : null}

      {dossier ? <CertifiedDossierView dossier={dossier} /> : null}

      {!dossier && (detail?.status === "FAILED" || detail?.status === "CANCELLED") ? (
        <TerminalOutcomeCard
          status={detail.status}
          errorCode={detail.error_code}
          isPending={startMutation.isPending}
          onRestart={() => launchFollowUpRun({ forceRefresh: true })}
        />
      ) : null}

      {detail && detail.steps.length > 0 ? (
        <ToolTraceAccordion steps={detail.steps} />
      ) : null}

      <footer className="rounded-lg border border-border bg-surface-muted/40 px-4 py-3 text-[11px] leading-4 text-ink-subtle">
        {disclaimerText}
      </footer>
    </div>
  );
}
