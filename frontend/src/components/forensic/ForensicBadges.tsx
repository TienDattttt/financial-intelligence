"use client";

import * as React from "react";
import Link from "next/link";
import {
  AlertTriangle,
  Calculator,
  CheckCircle2,
  Clock,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  XCircle,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/primitives";
import {
  AgentApiError,
  type EscalationStatus,
  type ExecutionMode,
  type RunStatus,
  type VerifierStatus,
} from "@/lib/agents-api";
import type { RiskTone } from "@/lib/domain-labels";
import {
  ESCALATION_STATUS_META,
  RUN_STATUS_META,
  VERIFIER_STATUS_META,
} from "@/lib/forensic-labels";
import { cn } from "@/lib/utils";

export const FORENSIC_TONE_CLASS: Record<RiskTone, string> = {
  low: "border-risk-low/30 bg-risk-low-soft text-risk-low",
  mid: "border-risk-mid/35 bg-risk-mid-soft text-risk-mid",
  high: "border-risk-high/35 bg-risk-high-soft text-risk-high",
  neutral: "border-border bg-surface-muted text-ink-muted",
};

export function RunStatusBadge({ status }: { status: RunStatus }) {
  const meta = RUN_STATUS_META[status];
  const Icon =
    status === "COMPLETED"
      ? CheckCircle2
      : status === "FAILED"
        ? XCircle
        : status === "AWAITING_HUMAN" || status === "ABSTAINED"
          ? AlertTriangle
          : Clock;
  return (
    <Badge className={cn("border", FORENSIC_TONE_CLASS[meta.tone])}>
      <Icon className="size-3 shrink-0" aria-hidden="true" />
      <span>{meta.label}</span>
    </Badge>
  );
}

export function VerifierStatusBadge({ status }: { status: VerifierStatus }) {
  const meta = VERIFIER_STATUS_META[status];
  const Icon =
    status === "CERTIFIED" || status === "REPAIRED_CERTIFIED"
      ? ShieldCheck
      : status === "ABSTAINED"
        ? AlertTriangle
        : ShieldAlert;
  return (
    <Badge
      className={cn("border", FORENSIC_TONE_CLASS[meta.tone])}
      title={meta.description}
    >
      <Icon className="size-3 shrink-0" aria-hidden="true" />
      <span>{meta.label}</span>
    </Badge>
  );
}

export function ExecutionModeBadge({ mode }: { mode: ExecutionMode }) {
  if (mode !== "DETERMINISTIC_ONLY") return null;
  return (
    <Badge className="border border-accent-ink/30 bg-accent-soft text-accent-ink">
      <Calculator className="size-3 shrink-0" aria-hidden="true" />
      <span>Định lượng thuần · 0 LLM</span>
    </Badge>
  );
}

export function EscalationStatusBadge({ status }: { status: EscalationStatus }) {
  const meta = ESCALATION_STATUS_META[status];
  const Icon =
    status === "CLOSED"
      ? CheckCircle2
      : status === "ACKNOWLEDGED"
        ? Clock
        : AlertTriangle;
  return (
    <Badge className={cn("border", FORENSIC_TONE_CLASS[meta.tone])}>
      <Icon className="size-3 shrink-0" aria-hidden="true" />
      <span>{meta.label}</span>
    </Badge>
  );
}

export function AgentErrorBanner({
  error,
  onResetSnapshot,
  onRetrySync,
}: {
  error: AgentApiError | Error;
  onResetSnapshot?: () => void;
  onRetrySync?: () => void;
}) {
  const apiErr = error instanceof AgentApiError ? error : null;
  const initialRetry = apiErr?.retryAfterSec ?? 0;
  const [countdown, setCountdown] = React.useState<{
    err: AgentApiError | Error;
    left: number;
  }>({
    err: error,
    left: initialRetry,
  });
  const remainingSec = countdown.err === error ? countdown.left : initialRetry;

  React.useEffect(() => {
    if (initialRetry <= 0) return;
    const id = window.setInterval(() => {
      setCountdown((prev) => {
        const current = prev.err === error ? prev.left : initialRetry;
        return { err: error, left: current > 1 ? current - 1 : 0 };
      });
    }, 1000);
    return () => window.clearInterval(id);
  }, [error, initialRetry]);

  const isUnauthorized = apiErr?.status === 401;
  const isExpired =
    apiErr?.status === 410 || apiErr?.errorCode === "SNAPSHOT_EXPIRED";
  const isConflict = apiErr?.status === 409;
  const isRateLimited = apiErr?.status === 429;
  const detailText = apiErr
    ? apiErr.detail
    : "Không thể tải hoặc khởi tạo phiên điều tra.";
  const alreadyHasRetryHint = /thử lại sau/i.test(detailText);

  return (
    <div
      role="alert"
      className="space-y-2 rounded-md border border-risk-high/35 bg-risk-high-soft p-3 text-xs text-risk-high"
    >
      <div className="flex items-start gap-2">
        <AlertTriangle className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
        <p className="font-medium">{detailText}</p>
      </div>
      {isRateLimited && remainingSec > 0 && !alreadyHasRetryHint ? (
        <p className="num text-[11px]">
          Vui lòng thử lại sau {remainingSec} giây.
        </p>
      ) : null}
      {isUnauthorized ? (
        <Link
          href="/auth/login"
          className="inline-flex items-center gap-1 rounded-md border border-border bg-surface px-2.5 py-1 text-[11px] font-medium text-ink transition-colors hover:bg-surface-hover"
        >
          Đăng nhập lại
        </Link>
      ) : null}
      {isExpired && onResetSnapshot ? (
        <Button type="button" size="xs" variant="outline" onClick={onResetSnapshot}>
          <RefreshCw className="size-3" aria-hidden="true" />
          Tải lại dữ liệu mới nhất
        </Button>
      ) : null}
      {isConflict && onRetrySync ? (
        <Button type="button" size="xs" variant="outline" onClick={onRetrySync}>
          <RefreshCw className="size-3" aria-hidden="true" />
          Đồng bộ trạng thái mới nhất
        </Button>
      ) : null}
    </div>
  );
}
