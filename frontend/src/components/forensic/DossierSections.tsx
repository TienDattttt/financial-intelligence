"use client";

import * as React from "react";
import { AlertTriangle, CheckCircle2 } from "lucide-react";
import {
  AbstentionsSection,
  PdfExtractPanel,
} from "@/components/forensic/DisclosureAbstentionPanels";
import { FORENSIC_TONE_CLASS } from "@/components/forensic/ForensicBadges";
import { Badge } from "@/components/ui/primitives";
import type { AtomicClaim, CertifiedForensicDossier } from "@/lib/agents-api";
import {
  CLAIM_CATEGORY_LABELS,
  formatBillionsWithUnit,
  formatClaimValueVi,
  sanitizeForensicText,
} from "@/lib/forensic-labels";
import {
  formatDateVi,
  formatMultiple,
  formatNumber,
  formatPercent,
} from "@/lib/format";
import { cn } from "@/lib/utils";

function asFiniteNumber(val: unknown): number | null {
  return typeof val === "number" && Number.isFinite(val) ? val : null;
}

function asRecord(val: unknown): Record<string, unknown> | null {
  return val && typeof val === "object" && !Array.isArray(val)
    ? (val as Record<string, unknown>)
    : null;
}

export function AtomicClaimsSection({ claims }: { claims: readonly AtomicClaim[] }) {
  if (claims.length === 0) return null;
  return (
    <section aria-labelledby="forensic-claims-heading" className="space-y-2">
      <h3 id="forensic-claims-heading" className="text-xs font-semibold text-ink-muted">
        Luận điểm định lượng đã đối chiếu ({claims.length})
      </h3>
      <ul className="space-y-2">
        {claims.map((claim) => (
          <li
            key={claim.claim_id}
            className="rounded-md border border-border bg-surface p-2.5 text-xs"
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <Badge className="border border-border bg-canvas text-[11px] text-ink-muted">
                {CLAIM_CATEGORY_LABELS[claim.category]}
              </Badge>
              {claim.claimed_value !== null && claim.claimed_value !== undefined ? (
                <span className="num font-semibold text-ink">
                  {formatClaimValueVi(claim.claimed_value, claim.unit, claim.metric_key)}
                </span>
              ) : null}
            </div>
            <p className="mt-1.5 leading-5 text-ink">
              {sanitizeForensicText(claim.statement_vi)}
            </p>
            {claim.exact_quote_vi ? (
              <blockquote className="mt-1.5 border-l-2 border-accent-ink/40 pl-2.5 text-[11px] italic text-ink-muted">
                &ldquo;{sanitizeForensicText(claim.exact_quote_vi)}&rdquo;
              </blockquote>
            ) : null}
            <div className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-0.5 text-[11px] text-ink-subtle">
              {claim.as_of_date ? (
                <span className="num">Kỳ: {formatDateVi(claim.as_of_date)}</span>
              ) : null}
              {claim.filing_ids.length > 0 ? (
                <span className="num">Hồ sơ đối chiếu: {claim.filing_ids.length} BCTC</span>
              ) : null}
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}

export function Tt99BridgePanel({
  bridge,
  assessmentVi,
}: {
  bridge: Record<string, unknown> | null | undefined;
  assessmentVi?: string | null;
}) {
  const cur = asRecord(bridge?.current);
  const base = asRecord(bridge?.baseline);
  const deltas = asRecord(bridge?.deltas);
  const hasTt99 = bridge?.has_tt99_period === true;
  const suspected = bridge?.reclassification_artifact_suspected === true;
  if (!hasTt99 && !cur && !assessmentVi) return null;

  const pureCashRatio = asFiniteNumber(cur?.pure_cash_ratio);
  const canonCashRatio = asFiniteNumber(cur?.canonical_cash_ratio);
  const cashGap = asFiniteNumber(cur?.cash_ratio_gap);
  const pureNetDebt = asFiniteNumber(cur?.net_debt_pure_cash_vnd);
  const canonNetDebt = asFiniteNumber(cur?.canonical_net_debt_vnd);
  const stInvDelta = asFiniteNumber(deltas?.st_investments_delta_vnd);
  const stRecDelta = asFiniteNumber(deltas?.st_receivables_delta_vnd);
  const noteVi =
    typeof bridge?.comparability_note_vi === "string"
      ? bridge.comparability_note_vi
      : null;

  return (
    <section
      aria-labelledby="tt99-bridge-heading"
      className="space-y-2 rounded-md border border-border bg-canvas p-3 text-xs"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 id="tt99-bridge-heading" className="font-semibold text-ink">
          Cầu đối chiếu Tiền mặt thuần TT99/2025
        </h3>
        {suspected ? (
          <Badge className={cn("border", FORENSIC_TONE_CLASS.mid)}>
            <AlertTriangle className="size-3" aria-hidden="true" />
            <span>Nghi vấn ảnh hưởng phân loại TT99</span>
          </Badge>
        ) : null}
      </div>
      {assessmentVi ? (
        <p className="leading-5 text-ink">{sanitizeForensicText(assessmentVi)}</p>
      ) : null}
      {cur ? (
        <dl className="grid grid-cols-1 gap-2 pt-1 sm:grid-cols-2">
          <div className="rounded border border-border bg-surface p-2">
            <dt className="text-[11px] text-ink-muted">Tỷ lệ tiền mặt thuần</dt>
            <dd className="num mt-0.5 font-semibold text-ink">
              {formatMultiple(pureCashRatio, 2)}
            </dd>
          </div>
          <div className="rounded border border-border bg-surface p-2">
            <dt className="text-[11px] text-ink-muted">Tỷ lệ tiền + ĐTTC NH</dt>
            <dd className="num mt-0.5 font-semibold text-ink">
              {formatMultiple(canonCashRatio, 2)}
            </dd>
          </div>
          <div className="rounded border border-border bg-surface p-2">
            <dt className="text-[11px] text-ink-muted">Nợ ròng (tiền mặt thuần)</dt>
            <dd className="num mt-0.5 font-semibold text-ink">
              {formatBillionsWithUnit(pureNetDebt)}
            </dd>
          </div>
          <div className="rounded border border-border bg-surface p-2">
            <dt className="text-[11px] text-ink-muted">Nợ ròng (chuẩn hợp nhất)</dt>
            <dd className="num mt-0.5 font-semibold text-ink">
              {formatBillionsWithUnit(canonNetDebt)}
            </dd>
          </div>
        </dl>
      ) : null}
      {base && (stInvDelta !== null || stRecDelta !== null || cashGap !== null) ? (
        <p className="num text-[11px] text-ink-muted">
          Chênh lệch tỷ lệ tiền mặt: {formatMultiple(cashGap, 2)} · Biến động ĐTTC ngắn hạn:{" "}
          {formatBillionsWithUnit(stInvDelta)} · Biến động phải thu ngắn hạn:{" "}
          {formatBillionsWithUnit(stRecDelta)}.
        </p>
      ) : null}
      {noteVi ? (
        <p className="text-[11px] text-ink-subtle">{sanitizeForensicText(noteVi)}</p>
      ) : null}
    </section>
  );
}

export function StressSummaryPanel({
  reverseStress,
  humanStress,
}: {
  reverseStress?: Record<string, unknown> | null;
  humanStress?: Record<string, unknown> | null;
}) {
  if (!reverseStress && !humanStress) return null;
  const irBreak = asFiniteNumber(reverseStress?.breakeven_interest_rate_shock_bps);
  const revBreak = asFiniteNumber(reverseStress?.breakeven_revenue_shock_pct);
  const humanIcr = asFiniteNumber(humanStress?.stressed_interest_coverage);
  const humanAtRisk = humanStress?.stressed_debt_at_risk === true;

  return (
    <section
      aria-labelledby="stress-summary-heading"
      className="space-y-2 rounded-md border border-border bg-canvas p-3 text-xs"
    >
      <h3 id="stress-summary-heading" className="font-semibold text-ink">
        Kết quả kiểm định sức chịu đựng IMF
      </h3>
      <dl className="grid grid-cols-1 gap-2 sm:grid-cols-2">
        <div className="rounded border border-border bg-surface p-2">
          <dt className="text-[11px] text-ink-muted">Ngưỡng vỡ ICR (lãi suất)</dt>
          <dd className="num mt-0.5 font-semibold text-ink">
            {irBreak === null
              ? "Chưa chạm ngưỡng"
              : irBreak === 0
                ? "0 bps (đã chạm ngưỡng)"
                : irBreak > 0
                  ? `+${formatNumber(irBreak, 0)} bps`
                  : `${formatNumber(irBreak, 0)} bps`}
          </dd>
        </div>
        <div className="rounded border border-border bg-surface p-2">
          <dt className="text-[11px] text-ink-muted">Ngưỡng vỡ ICR (doanh thu)</dt>
          <dd className="num mt-0.5 font-semibold text-ink">
            {revBreak !== null
              ? formatPercent(revBreak, { signed: true, decimals: 1 })
              : "Chưa chạm ngưỡng"}
          </dd>
        </div>
      </dl>
      {humanStress ? (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded border border-border bg-surface p-2">
          <span className="text-ink-muted">
            Kịch bản chuyên viên · ICR sau sốc:{" "}
            <strong className="num text-ink">{formatMultiple(humanIcr, 2)}</strong>
          </span>
          <Badge
            className={cn(
              "border",
              humanAtRisk ? FORENSIC_TONE_CLASS.high : FORENSIC_TONE_CLASS.low,
            )}
          >
            {humanAtRisk ? (
              <AlertTriangle className="size-3" aria-hidden="true" />
            ) : (
              <CheckCircle2 className="size-3" aria-hidden="true" />
            )}
            <span>{humanAtRisk ? "Nợ chịu rủi ro (ICR < 1)" : "Đảm bảo trả lãi"}</span>
          </Badge>
        </div>
      ) : null}
    </section>
  );
}

export function CertifiedDossierView({ dossier }: { dossier: CertifiedForensicDossier }) {
  const cleanChecks = dossier.recommended_checks_vi
    .map((item) => sanitizeForensicText(item, ""))
    .filter(Boolean);

  return (
    <div className="space-y-4">
      <section
        aria-labelledby="forensic-summary-heading"
        className="space-y-1.5 rounded-md border border-border bg-canvas p-3 text-xs"
      >
        <h3 id="forensic-summary-heading" className="font-semibold text-ink">
          Tóm tắt điều tra định lượng
        </h3>
        <p className="leading-5 text-ink">
          {sanitizeForensicText(dossier.executive_summary_vi)}
        </p>
      </section>
      <Tt99BridgePanel bridge={dossier.tt99_bridge} assessmentVi={dossier.tt99_assessment_vi} />
      <AtomicClaimsSection claims={dossier.claims} />
      <StressSummaryPanel
        reverseStress={dossier.reverse_stress_summary}
        humanStress={dossier.human_stress_result}
      />
      <PdfExtractPanel extract={dossier.pdf_extract} />
      <AbstentionsSection abstentions={dossier.abstentions} />
      {cleanChecks.length > 0 ? (
        <section
          aria-labelledby="forensic-checks-heading"
          className="space-y-1.5 rounded-md border border-border bg-canvas p-3 text-xs"
        >
          <h3 id="forensic-checks-heading" className="font-semibold text-ink">
            Hạng mục cần đối chiếu tiếp theo
          </h3>
          <ul className="list-disc space-y-1 pl-4 leading-5 text-ink-muted">
            {cleanChecks.map((check, idx) => (
              <li key={idx}>{check}</li>
            ))}
          </ul>
        </section>
      ) : null}
    </div>
  );
}
