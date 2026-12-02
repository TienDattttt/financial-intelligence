"use client";

import * as React from "react";
import { formatSignedBillionsDelta } from "@/components/stress-test/StressComparisonSection";
import { AnimatedNumber } from "@/components/ui/animated-number";
import { InfoTooltip } from "@/components/ui/info-tooltip";
import {
  formatNumber,
  formatPercent,
  formatPercentPoints,
  formatVndBillions,
} from "@/lib/format";
import type { PortfolioStressMetrics, StressScope } from "@/lib/stress-test-helpers";
import type { StressTestResponse } from "@/types/api";

export interface StressSummaryKpiStripProps {
  scope: StressScope;
  activeResult: StressTestResponse;
  portfolioMetrics: PortfolioStressMetrics | null;
  icrTooltipText: string;
}

export function StressSummaryKpiStrip({
  scope,
  activeResult,
  portfolioMetrics,
  icrTooltipText,
}: StressSummaryKpiStripProps) {
  if (scope === "WATCHLIST" && portfolioMetrics) {
    return (
      <div className="grid grid-cols-1 divide-y divide-border overflow-hidden rounded-lg border border-border bg-surface shadow-xs sm:grid-cols-3 sm:divide-x sm:divide-y-0">
        <div className="p-3.5">
          <p className="flex items-center gap-1 text-xs font-medium text-ink-muted">
            <span>Tổng nợ chịu rủi ro danh mục (ICR &lt; 1)</span>
            <InfoTooltip label="Giải thích chỉ số ICR" text={icrTooltipText} />
          </p>
          <p className="num mt-1 text-2xl font-semibold text-risk-high">
            <AnimatedNumber
              value={portfolioMetrics.stressedDebtAtRiskVnd / 1_000_000_000}
              decimals={1}
              suffix=" tỷ đồng"
              flashOnChange
              higherIsWorse
            />
          </p>
          <p className="num mt-1 text-[11px] text-ink-muted">
            Tỷ trọng: {formatPercent(portfolioMetrics.stressedDebtAtRiskPct)} (cơ sở{" "}
            {formatPercent(portfolioMetrics.baselineDebtAtRiskPct)} ·{" "}
            {formatPercentPoints(portfolioMetrics.deltaDebtAtRiskPct, 1)})
          </p>
        </div>
        <div className="p-3.5">
          <p className="text-xs font-medium text-ink-muted">
            DN mới khó khăn trong danh mục
          </p>
          <p className="num mt-1 text-2xl font-semibold text-ink">
            <AnimatedNumber
              value={portfolioMetrics.newlyDistressedCount}
              decimals={0}
              flashOnChange
              higherIsWorse
            />
          </p>
          <p className="num mt-1 text-[11px] text-ink-muted">
            Đã đánh giá {formatNumber(portfolioMetrics.evaluatedCount, 0)} /{" "}
            {formatNumber(portfolioMetrics.requestedCount, 0)} mã
            {portfolioMetrics.missingCount > 0
              ? ` (${portfolioMetrics.missingCount} mã thiếu DL kỳ này)`
              : ""}
          </p>
        </div>
        <div className="p-3.5">
          <p className="text-xs font-medium text-ink-muted">
            Tổng dư nợ vay danh mục (tỷ đồng)
          </p>
          <p className="num mt-1 text-2xl font-semibold text-ink">
            <AnimatedNumber
              value={portfolioMetrics.totalDebtVnd / 1_000_000_000}
              decimals={0}
              suffix=" tỷ"
            />
          </p>
          <p className="num mt-1 text-[11px] text-ink-muted">
            Tăng thêm nợ rủi ro:{" "}
            {formatSignedBillionsDelta(portfolioMetrics.deltaDebtAtRiskVnd)}
          </p>
        </div>
      </div>
    );
  }

  return (
    <div className="grid grid-cols-1 divide-y divide-border overflow-hidden rounded-lg border border-border bg-surface shadow-xs sm:grid-cols-3 sm:divide-x sm:divide-y-0">
      <div className="p-3.5">
        <p className="flex items-center gap-1 text-xs font-medium text-ink-muted">
          <span>Tỷ trọng nợ rủi ro (ICR &lt; 1)</span>
          <InfoTooltip label="Giải thích chỉ số ICR" text={icrTooltipText} />
        </p>
        <p className="num mt-1 text-2xl font-semibold text-risk-high">
          <AnimatedNumber
            value={activeResult.stressed_debt_at_risk_pct * 100}
            decimals={1}
            suffix="%"
            flashOnChange
            higherIsWorse
          />
        </p>
        <p className="num mt-1 text-[11px] text-ink-muted">
          Cơ sở: {formatPercent(activeResult.baseline_debt_at_risk_pct)} · Thay đổi{" "}
          {formatPercentPoints(
            activeResult.stressed_debt_at_risk_pct -
              activeResult.baseline_debt_at_risk_pct,
            1,
          )}
        </p>
      </div>
      <div className="p-3.5">
        <p className="text-xs font-medium text-ink-muted">
          DN mới gặp khó khăn trả lãi
        </p>
        <p className="num mt-1 text-2xl font-semibold text-ink">
          <AnimatedNumber
            value={activeResult.newly_distressed_count}
            decimals={0}
            flashOnChange
            higherIsWorse
          />
        </p>
        <p className="num mt-1 text-[11px] text-ink-muted">
          Trên tổng {formatNumber(activeResult.total_issuers_evaluated, 0)} DN được đánh giá
        </p>
      </div>
      <div className="p-3.5">
        <p className="text-xs font-medium text-ink-muted">
          Tổng dư nợ vay đánh giá (tỷ đồng)
        </p>
        <p className="num mt-1 text-2xl font-semibold text-ink">
          <AnimatedNumber
            value={activeResult.total_debt_sum / 1_000_000_000}
            decimals={0}
            suffix=" tỷ"
          />
        </p>
        <p className="num mt-1 text-[11px] text-ink-muted">
          Nợ rủi ro sau sốc:{" "}
          {formatVndBillions(
            activeResult.total_debt_sum * activeResult.stressed_debt_at_risk_pct,
            { decimals: 0, zeroAsZero: true },
          )}{" "}
          tỷ đồng
        </p>
      </div>
    </div>
  );
}
