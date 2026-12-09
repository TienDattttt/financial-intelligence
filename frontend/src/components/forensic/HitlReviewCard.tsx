"use client";

import * as React from "react";
import { z } from "zod";
import {
  AlertTriangle,
  CheckCircle2,
  Clock,
  ShieldAlert,
  SlidersHorizontal,
  XCircle,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/primitives";
import { isInternalOps } from "@/hooks/use-forensic-agent";
import {
  AgentApiError,
  createIdempotencyKey,
  type HumanResumeAction,
  type InterruptPayload,
  type ResumeInvestigationInput,
} from "@/lib/agents-api";
import {
  ESCALATION_CATEGORY_LABELS,
  formatDateTimeVi,
  sanitizeForensicText,
} from "@/lib/forensic-labels";

function strictShockNumber(
  label: string,
  min: number,
  max: number,
  minMsg: string,
  maxMsg: string,
) {
  return z
    .string()
    .transform((raw) => raw.trim().replace(/\u2212/g, "-").replace(/,/g, "."))
    .refine((val) => val.length > 0, { message: `Vui lòng nhập ${label}.` })
    .transform((val) => Number(val))
    .refine((num) => Number.isFinite(num), { message: `Nhập số hợp lệ cho ${label}.` })
    .refine((num) => num >= min, { message: minMsg })
    .refine((num) => num <= max, { message: maxMsg });
}

const HitlShockFormSchema = z.object({
  revenueShockPctUi: strictShockNumber(
    "cú sốc doanh thu (%)",
    -80,
    50,
    "Cú sốc doanh thu tối thiểu là −80%.",
    "Cú sốc doanh thu tối đa là +50%.",
  ),
  grossMarginShockPpUi: strictShockNumber(
    "cú sốc biên gộp (điểm %)",
    -50,
    20,
    "Cú sốc biên gộp tối thiểu là −50 điểm %.",
    "Cú sốc biên gộp tối đa là +20 điểm %.",
  ),
  interestRateShockBpsUi: strictShockNumber(
    "cú sốc lãi suất (bps)",
    -500,
    1500,
    "Cú sốc lãi suất tối thiểu là −500 bps.",
    "Cú sốc lãi suất tối đa là +1.500 bps.",
  ),
  dsoShockDaysUi: strictShockNumber(
    "cú sốc kỳ thu tiền DSO (ngày)",
    -90,
    180,
    "Cú sốc DSO tối thiểu là −90 ngày.",
    "Cú sốc DSO tối đa là +180 ngày.",
  ),
  dioShockDaysUi: strictShockNumber(
    "cú sốc kỳ tồn kho DIO (ngày)",
    -90,
    180,
    "Cú sốc DIO tối thiểu là −90 ngày.",
    "Cú sốc DIO tối đa là +180 ngày.",
  ),
  fxDepreciationPctUi: strictShockNumber(
    "cú sốc tỷ giá VND (%)",
    -30,
    50,
    "Cú sốc tỷ giá tối thiểu là −30%.",
    "Cú sốc tỷ giá tối đa là +50%.",
  ),
});

function roundDec(val: number, places: number): number {
  const factor = Math.pow(10, places);
  return Math.round(val * factor) / factor;
}

function ShockNumberField({
  id, label, hint, value, error, disabled, onChange,
}: {
  id: string; label: string; hint: string;
  value: string; error?: string; disabled: boolean; onChange: (val: string) => void;
}) {
  return (
    <label htmlFor={id} className="block space-y-1">
      <span className="block text-[11px] font-medium text-ink">{label}</span>
      <Input
        id={id}
        type="text"
        inputMode="decimal"
        disabled={disabled}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        aria-invalid={Boolean(error)}
        aria-describedby={error ? `${id}-err` : `${id}-hint`}
        className="num h-8 text-xs"
      />
      <span id={`${id}-hint`} className="block text-[10px] text-ink-subtle">{hint}</span>
      {error ? (
        <span id={`${id}-err`} role="alert" className="block text-[11px] text-risk-high">
          {error}
        </span>
      ) : null}
    </label>
  );
}

export interface HitlReviewCardProps {
  runId: string;
  ticker: string;
  interruptPayload: InterruptPayload;
  expiresAt?: string | null;
  userRole: string | null | undefined;
  isSubmitting: boolean;
  submitError?: AgentApiError | Error | null;
  onSubmit: (payload: ResumeInvestigationInput, idempotencyKey: string) => void;
}

export function HitlReviewCard({
  runId, ticker, interruptPayload, expiresAt, userRole, isSubmitting, submitError, onSubmit,
}: HitlReviewCardProps) {
  const proposed = interruptPayload.proposed_stress_shocks;
  const [revPctInput, setRevPctInput] = React.useState(() =>
    String(roundDec(proposed.revenue_shock_pct * 100, 1)),
  );
  const [gmPpInput, setGmPpInput] = React.useState(() =>
    String(roundDec(proposed.gross_margin_shock_pp * 100, 1)),
  );
  const [irBpsInput, setIrBpsInput] = React.useState(() =>
    String(roundDec(proposed.interest_rate_shock_bps, 0)),
  );
  const [dsoDaysInput, setDsoDaysInput] = React.useState(() =>
    String(roundDec(proposed.dso_shock_days ?? 0, 1)),
  );
  const [dioDaysInput, setDioDaysInput] = React.useState(() =>
    String(roundDec(proposed.dio_shock_days ?? 0, 1)),
  );
  const [fxPctInput, setFxPctInput] = React.useState(() =>
    String(roundDec((proposed.fx_depreciation_pct ?? 0) * 100, 1)),
  );
  const [approveEscalation, setApproveEscalation] = React.useState(false);
  const [fieldErrors, setFieldErrors] = React.useState<Record<string, string>>({});
  const intentRef = React.useRef<{ signature: string; key: string } | null>(null);

  React.useEffect(() => {
    intentRef.current = null;
  }, [runId]);

  React.useEffect(() => {
    if (
      submitError instanceof AgentApiError &&
      submitError.status === 409 &&
      submitError.errorCode === "IDEMPOTENCY_CONFLICT"
    ) {
      intentRef.current = null;
    }
  }, [submitError]);

  const canApproveOpsTicket = isInternalOps(userRole);
  const effectiveExpiry = expiresAt ?? interruptPayload.awaiting_human_expires_at;
  const proposedEsc = interruptPayload.proposed_ops_escalation;

  const resolveIntentKey = (signature: string): string => {
    if (intentRef.current?.signature === signature) return intentRef.current.key;
    const nextKey = createIdempotencyKey();
    intentRef.current = { signature, key: nextKey };
    return nextKey;
  };

  const triggerAction = (action: HumanResumeAction) => {
    setFieldErrors({});
    const approveFlag = canApproveOpsTicket && Boolean(proposedEsc) && approveEscalation;
    if (action === "ADJUST_STRESS") {
      const parsed = HitlShockFormSchema.safeParse({
        revenueShockPctUi: revPctInput,
        grossMarginShockPpUi: gmPpInput,
        interestRateShockBpsUi: irBpsInput,
        dsoShockDaysUi: dsoDaysInput,
        dioShockDaysUi: dioDaysInput,
        fxDepreciationPctUi: fxPctInput,
      });
      if (!parsed.success) {
        const nextErrors: Record<string, string> = {};
        for (const issue of parsed.error.issues) {
          const key = String(issue.path[0] ?? "form");
          if (!nextErrors[key]) nextErrors[key] = issue.message;
        }
        setFieldErrors(nextErrors);
        return;
      }
      const stressOverrides = {
        scenario_name: proposed.scenario_name || `HITL Stress ${ticker}`,
        revenue_shock_pct: roundDec(parsed.data.revenueShockPctUi / 100, 4),
        gross_margin_shock_pp: roundDec(parsed.data.grossMarginShockPpUi / 100, 4),
        interest_rate_shock_bps: roundDec(parsed.data.interestRateShockBpsUi, 1),
        dso_shock_days: roundDec(parsed.data.dsoShockDaysUi, 1),
        dio_shock_days: roundDec(parsed.data.dioShockDaysUi, 1),
        fx_depreciation_pct: roundDec(parsed.data.fxDepreciationPctUi / 100, 4),
      };
      const sig = `${runId}|${action}|${JSON.stringify(stressOverrides)}|${approveFlag}`;
      onSubmit(
        { action, stress_overrides: stressOverrides, approve_ops_qa_ticket: approveFlag },
        resolveIntentKey(sig),
      );
      return;
    }
    const effectiveApproveFlag = action === "APPROVE" ? approveFlag : false;
    const sig = `${runId}|${action}|${effectiveApproveFlag}`;
    onSubmit(
      {
        action,
        stress_overrides: null,
        approve_ops_qa_ticket: effectiveApproveFlag,
      },
      resolveIntentKey(sig),
    );
  };

  return (
    <section
      aria-labelledby="hitl-review-heading"
      className="space-y-3 rounded-lg border border-risk-mid/40 bg-risk-mid-soft/35 p-3.5 text-xs"
    >
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="flex items-center gap-1.5 font-semibold text-ink">
          <SlidersHorizontal className="size-4 shrink-0 text-risk-mid" aria-hidden="true" />
          <h3 id="hitl-review-heading" className="text-[13px]">
            Chờ chuyên viên rà soát &amp; phê duyệt (HITL)
          </h3>
        </div>
        {effectiveExpiry ? (
          <span className="num inline-flex items-center gap-1 rounded-sm border border-risk-mid/30 bg-surface px-2 py-0.5 text-[11px] font-medium text-risk-mid">
            <Clock className="size-3" aria-hidden="true" />
            Hạn 24 giờ: {formatDateTimeVi(effectiveExpiry)}
          </span>
        ) : null}
      </div>

      <p className="leading-5 text-ink">
        {sanitizeForensicText(
          interruptPayload.preliminary_summary_vi,
          "Bản tổng hợp sơ bộ đã vượt qua cổng kiểm chứng trước phê duyệt.",
        )}
      </p>

      <fieldset className="space-y-2.5 rounded-md border border-border bg-surface p-3">
        <legend className="px-1 text-[11px] font-semibold text-ink-muted">
          Tùy chỉnh tham số kịch bản sốc IMF (tính lại tại bộ nhớ, 0 chi phí LLM)
        </legend>
        <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-3">
          <ShockNumberField
            id="hitl-rev-shock" label="Sốc doanh thu (%)" hint="Biên độ: −80% đến +50%"
            value={revPctInput} error={fieldErrors.revenueShockPctUi}
            disabled={isSubmitting} onChange={setRevPctInput}
          />
          <ShockNumberField
            id="hitl-gm-shock" label="Sốc biên gộp (điểm %)" hint="Biên độ: −50 đến +20 điểm %"
            value={gmPpInput} error={fieldErrors.grossMarginShockPpUi}
            disabled={isSubmitting} onChange={setGmPpInput}
          />
          <ShockNumberField
            id="hitl-ir-shock" label="Sốc lãi suất (bps)" hint="Biên độ: −500 đến +1.500 bps"
            value={irBpsInput} error={fieldErrors.interestRateShockBpsUi}
            disabled={isSubmitting} onChange={setIrBpsInput}
          />
          <ShockNumberField
            id="hitl-dso-shock" label="Sốc kỳ thu tiền DSO (ngày)" hint="Biên độ: −90 đến +180 ngày"
            value={dsoDaysInput} error={fieldErrors.dsoShockDaysUi}
            disabled={isSubmitting} onChange={setDsoDaysInput}
          />
          <ShockNumberField
            id="hitl-dio-shock" label="Sốc kỳ tồn kho DIO (ngày)" hint="Biên độ: −90 đến +180 ngày"
            value={dioDaysInput} error={fieldErrors.dioShockDaysUi}
            disabled={isSubmitting} onChange={setDioDaysInput}
          />
          <ShockNumberField
            id="hitl-fx-shock" label="Sốc tỷ giá VND (%)" hint="Biên độ: −30% đến +50%"
            value={fxPctInput} error={fieldErrors.fxDepreciationPctUi}
            disabled={isSubmitting} onChange={setFxPctInput}
          />
        </div>
      </fieldset>

      {proposedEsc ? (
        <div className="space-y-2 rounded-md border border-border bg-surface p-3">
          <div className="flex items-center gap-1.5 font-semibold text-ink">
            <ShieldAlert className="size-3.5 text-risk-high" aria-hidden="true" />
            <span>Đề xuất chuyển cấp QA: {ESCALATION_CATEGORY_LABELS[proposedEsc.category]}</span>
          </div>
          <p className="text-ink-muted">{sanitizeForensicText(proposedEsc.summary_vi)}</p>
          {canApproveOpsTicket ? (
            <label className="flex min-h-6 cursor-pointer items-start gap-2 pt-1 text-ink">
              <input
                type="checkbox"
                checked={approveEscalation}
                disabled={isSubmitting}
                onChange={(e) => setApproveEscalation(e.target.checked)}
                className="mt-0.5 size-4 rounded border-border-strong accent-primary"
              />
              <span>Phê duyệt tạo mục giám sát vận hành trên bảng điều khiển Ops QA</span>
            </label>
          ) : null}
        </div>
      ) : null}

      {submitError ? (
        <div role="alert" className="flex items-start gap-1.5 rounded-md border border-risk-high/35 bg-risk-high-soft px-2.5 py-2 text-risk-high">
          <AlertTriangle className="mt-0.5 size-3.5 shrink-0" aria-hidden="true" />
          <span>
            {submitError instanceof AgentApiError
              ? submitError.detail
              : "Không thể gửi quyết định phê duyệt. Vui lòng thử lại."}
          </span>
        </div>
      ) : null}

      <div className="flex flex-wrap items-center gap-2 pt-1">
        <Button type="button" size="sm" disabled={isSubmitting} onClick={() => triggerAction("APPROVE")}>
          <CheckCircle2 className="size-3.5" aria-hidden="true" />
          Phê duyệt &amp; Chứng thực
        </Button>
        <Button type="button" size="sm" variant="outline" disabled={isSubmitting} onClick={() => triggerAction("ADJUST_STRESS")}>
          <SlidersHorizontal className="size-3.5" aria-hidden="true" />
          Áp dụng cú sốc &amp; Chứng thực
        </Button>
        <Button type="button" size="sm" variant="destructive" disabled={isSubmitting} onClick={() => triggerAction("CANCEL")}>
          <XCircle className="size-3.5" aria-hidden="true" />
          Hủy phiên
        </Button>
      </div>
    </section>
  );
}
