"use client";

import * as React from "react";
import { useRouter } from "next/navigation";
import { ArrowRight, Smartphone, X } from "lucide-react";
import { useAppState } from "@/components/providers/app-providers";
import { Button } from "@/components/ui/button";
import {
  isHandoffFreshFromMobile,
  parseWebCompanyTab,
  resolveSafeWebHandoffHref,
  useDismissMobileHandoffMutation,
  useWorkspaceHandoff,
} from "@/hooks/use-workspace-handoff";
import { STATEMENT_SCOPE_LABELS } from "@/lib/domain-labels";
import { formatDateVi } from "@/lib/format";
import type { StatementScope } from "@/types/api";

const COMPANY_TAB_LABELS: Record<string, string> = {
  overview: "Tổng quan 1 trang",
  statements: "Báo cáo tài chính",
  ratios: "Tỷ số & Ngành",
  quality: "Chất lượng LN & Cờ đỏ",
  model: "Mô hình & SHAP",
  lineage: "Nguồn dữ liệu",
};

export function MobileHandoffBanner({ enabled }: { enabled: boolean }) {
  const router = useRouter();
  const { statementScope, setStatementScope, setPeriodEndDate } = useAppState();
  const handoffQuery = useWorkspaceHandoff(enabled);
  const dismissMutation = useDismissMobileHandoffMutation();
  const [dismissedSignature, setDismissedSignature] = React.useState<string | null>(null);

  const handoff = handoffQuery.data;
  if (!enabled || !isHandoffFreshFromMobile(handoff)) {
    return null;
  }

  const signature = `${handoff.updated_at}|${handoff.route}|${handoff.ticker ?? ""}`;
  if (dismissedSignature === signature) {
    return null;
  }

  const mappedTab = handoff.tab ? parseWebCompanyTab(handoff.tab) : null;
  const tabLabel = mappedTab ? COMPANY_TAB_LABELS[mappedTab] ?? mappedTab : null;
  const scopeLabel =
    handoff.scope && (handoff.scope === "CONSOLIDATED" || handoff.scope === "SEPARATE")
      ? STATEMENT_SCOPE_LABELS[handoff.scope]
      : null;

  const handleResume = () => {
    const nextScope =
      handoff.scope === "CONSOLIDATED" || handoff.scope === "SEPARATE"
        ? (handoff.scope as StatementScope)
        : null;
    if (nextScope && nextScope !== statementScope) {
      setStatementScope(nextScope);
    }
    if (handoff.period && /^\d{4}-\d{2}-\d{2}$/.test(handoff.period)) {
      setPeriodEndDate(handoff.period);
    }
    router.push(resolveSafeWebHandoffHref(handoff));
  };

  const handleDismiss = () => {
    setDismissedSignature(signature);
    dismissMutation.mutate();
  };

  return (
    <section
      aria-label="Tiếp tục phiên phân tích từ thiết bị di động"
      className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-accent-ink/30 bg-accent-soft/50 px-3.5 py-2.5 text-xs text-ink"
    >
      <div className="flex min-w-0 items-center gap-2.5">
        <Smartphone className="size-4 shrink-0 text-accent-ink" aria-hidden="true" />
        <div className="min-w-0">
          <div className="font-semibold text-ink">
            Tiếp tục từ FinIntel Mobile
            {handoff.ticker ? (
              <span className="ml-1.5 rounded-sm border border-accent-ink/30 bg-surface px-1.5 py-0.5 font-mono text-[11px] text-accent-ink">
                {handoff.ticker.toUpperCase()}
              </span>
            ) : null}
          </div>
          <p className="text-[11px] text-ink-muted">
            {[
              tabLabel ? `Thẻ: ${tabLabel}` : `Đường dẫn: ${handoff.route}`,
              scopeLabel ? `Phạm vi: ${scopeLabel}` : null,
              handoff.period ? `Kỳ: ${formatDateVi(handoff.period)}` : null,
            ]
              .filter(Boolean)
              .join(" · ")}
          </p>
        </div>
      </div>

      <div className="flex shrink-0 items-center gap-2">
        <Button type="button" size="xs" onClick={handleResume}>
          <span>Mở tiếp</span>
          <ArrowRight className="size-3.5" aria-hidden="true" />
        </Button>
        <Button
          type="button"
          variant="ghost"
          size="xs"
          disabled={dismissMutation.isPending}
          onClick={handleDismiss}
        >
          <X className="size-3.5" aria-hidden="true" />
          <span>Ẩn thông báo</span>
        </Button>
      </div>
    </section>
  );
}
