"use client";

import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { formatNumber, formatPercent } from "@/lib/format";
import type {
  StratifiedAggregateItem,
  StratifiedPairComparisonItem,
  SurvivorshipSensitivityItem,
} from "@/types/api";

const STRATIFIED_METRICS: readonly { key: string; label: string }[] = [
  { key: "pr_auc", label: "ΔPR-AUC" },
  { key: "prg_auc", label: "ΔPRG-AUC (Flach & Kull 2015)" },
  { key: "roc_auc", label: "ΔROC-AUC" },
  { key: "brier_score", label: "ΔBrier" },
];

const WIN_COUNT_LABELS: readonly { key: string; label: string }[] = [
  { key: "pr_auc", label: "PR-AUC" },
  { key: "prg_auc", label: "PRG-AUC" },
  { key: "roc_auc", label: "ROC-AUC" },
  { key: "brier_score", label: "Brier" },
];

function formatSignedDelta(
  value: number | null | undefined,
  decimals = 3,
): string {
  if (typeof value !== "number" || !Number.isFinite(value)) return "—";
  const formatted = formatNumber(value, decimals);
  if (value > 0 && formatted !== "0") return `+${formatted}`;
  return formatted;
}

function StratifiedDeltaCell({
  aggregate,
  metricKey,
}: {
  aggregate: StratifiedAggregateItem | undefined;
  metricKey: string;
}) {
  const delta = aggregate?.delta_point?.[metricKey];
  const ci = aggregate?.delta_ci95?.[metricKey];
  const pVal = aggregate?.p_value_two_sided?.[metricKey];
  const hasCi =
    Array.isArray(ci) &&
    ci.length >= 2 &&
    typeof ci[0] === "number" &&
    typeof ci[1] === "number" &&
    Number.isFinite(ci[0]) &&
    Number.isFinite(ci[1]);
  const pText =
    typeof pVal === "number" && Number.isFinite(pVal)
      ? pVal < 0.001
        ? "p < 0,001"
        : `p = ${formatNumber(pVal, 3)}`
      : null;

  return (
    <td className="num px-3 py-2 text-right align-top">
      <div className="font-semibold text-ink">{formatSignedDelta(delta, 3)}</div>
      {hasCi ? (
        <div className="text-[11px] text-ink-muted">
          [{formatSignedDelta(ci[0], 3)}; {formatSignedDelta(ci[1], 3)}]
        </div>
      ) : null}
      {pText ? <div className="text-[11px] text-ink-subtle">{pText}</div> : null}
    </td>
  );
}

/**
 * Compact within-year stratified paired cluster bootstrap card (XGBoost vs Logit),
 * invariant to per-year Saerens prior-shift calibration.
 */
export function StratifiedBootstrapCard({
  comparison,
  scrollRegionClassName,
}: {
  comparison: StratifiedPairComparisonItem;
  scrollRegionClassName: string;
}) {
  const evalYears = comparison.evaluated_years ?? [];
  const winMap = comparison.per_year_win_count ?? {};

  return (
    <Card>
      <CardHeader className="flex flex-row flex-wrap items-start justify-between gap-2 py-2.5">
        <div>
          <CardTitle className="text-[14px]">
            Kiểm định Paired Cluster Bootstrap phân tầng theo năm — XGBoost vs Logit
          </CardTitle>
          <p className="mt-0.5 text-xs text-ink-muted">
            Bất biến tuyệt đối với hiệu chuẩn Saerens prior-shift theo từng năm ·{" "}
            {formatNumber(evalYears.length, 0)} năm kiểm định ·{" "}
            {formatNumber(comparison.n_clusters, 0)} cụm DN ·{" "}
            {formatNumber(comparison.n_bootstrap_valid, 0)} lần bootstrap
          </p>
        </div>
      </CardHeader>
      <CardContent className="space-y-3 p-3.5">
        <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-4">
          {WIN_COUNT_LABELS.map(({ key, label }) => {
            const pair = winMap[key];
            const wins = Array.isArray(pair) && pair.length >= 2 ? pair[0] : null;
            const total = Array.isArray(pair) && pair.length >= 2 ? pair[1] : null;
            return (
              <div key={key} className="rounded border border-border bg-canvas px-2.5 py-2">
                <p className="text-[11px] text-ink-muted">Số năm thắng ({label})</p>
                <p className="num mt-0.5 text-sm font-semibold text-ink">
                  {wins !== null && total !== null
                    ? `${formatNumber(wins, 0)}/${formatNumber(total, 0)} năm`
                    : "—"}
                </p>
              </div>
            );
          })}
        </div>

        <div
          tabIndex={0}
          role="region"
          aria-label="Bảng kiểm định Bootstrap phân tầng theo năm XGBoost vs Logit"
          className={scrollRegionClassName}
        >
          <table className="w-full min-w-[640px] border-collapse text-xs">
            <thead>
              <tr className="border-b border-border bg-surface-muted/70 text-ink-muted">
                <th scope="col" className="px-3 py-2 text-left font-semibold">
                  Phương pháp tổng hợp
                </th>
                {STRATIFIED_METRICS.map((m) => (
                  <th key={m.key} scope="col" className="px-3 py-2 text-right font-semibold">
                    {m.label}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {[
                { label: "Trung bình đều từng năm", agg: comparison.equal_year_macro },
                { label: "Trọng số theo số sự cố", agg: comparison.positive_weighted },
              ].map((row) => (
                <tr key={row.label} className="border-b border-border/60 hover:bg-surface-muted/40">
                  <td className="px-3 py-2 font-medium text-ink">{row.label}</td>
                  {STRATIFIED_METRICS.map((m) => (
                    <StratifiedDeltaCell key={m.key} aggregate={row.agg} metricKey={m.key} />
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </CardContent>
    </Card>
  );
}

/**
 * Manski (1990) survivorship sensitivity bounds & EBA/GL/2017/16 MoC card.
 */
export function ManskiSurvivorshipCard({
  sensitivity,
}: {
  sensitivity: SurvivorshipSensitivityItem;
}) {
  const fullWin =
    sensitivity.full_window_start_year && sensitivity.full_window_end_year
      ? `${sensitivity.full_window_start_year}–${sensitivity.full_window_end_year}`
      : "Toàn giai đoạn";
  const evalYears = sensitivity.evaluated_years ?? [];
  const evalWin =
    evalYears.length > 1
      ? `${evalYears[0]}–${evalYears[evalYears.length - 1]}`
      : evalYears.length === 1
        ? String(evalYears[0])
        : "Cửa sổ OOS";
  const lowScen = sensitivity.scenarios?.low;
  const midScen = sensitivity.scenarios?.mid;
  const highScen = sensitivity.scenarios?.high;
  const extTickers = sensitivity.external_forced_in_catalog_absent_from_v3_tickers ?? [];
  const hasV3Onset =
    sensitivity.v3_onset_verified_count !== null &&
    sensitivity.v3_onset_verified_count !== undefined;

  return (
    <Card>
      <CardHeader className="py-2.5">
        <div>
          <CardTitle className="text-[14px]">
            Phân tích độ nhạy thiên lệch sống sót Manski (1990) &amp; Hệ số EBA/GL/2017/16 MoC
          </CardTitle>
          <p className="mt-0.5 text-xs text-ink-muted">
            Định lượng biên độ tỷ lệ biến cố nền khi bổ sung các doanh nghiệp hủy niêm yết bắt buộc thiếu dữ liệu lịch sử
          </p>
        </div>
      </CardHeader>
      <CardContent
        className={`grid grid-cols-1 gap-3 p-3.5 sm:grid-cols-2 ${
          hasV3Onset ? "lg:grid-cols-4" : "lg:grid-cols-3"
        }`}
      >
        <div className="rounded border border-border bg-canvas p-2.5">
          <p className="text-[11px] text-ink-muted">Độ phủ hủy niêm yết ({fullWin})</p>
          <p className="num mt-0.5 text-sm font-semibold text-ink">
            {formatNumber(sensitivity.full_window_covered, 0)}/
            {formatNumber(sensitivity.full_window_total_forced, 0)} mã có dữ liệu
          </p>
          <p className="num mt-0.5 text-[11px] text-ink-subtle">
            Thiếu {formatNumber(sensitivity.full_window_missing, 0)}/
            {formatNumber(sensitivity.full_window_total_forced, 0)} (
            {formatPercent(sensitivity.full_window_omission_rate, { decimals: 2 })}) · DN:{" "}
            {formatNumber(sensitivity.corporate_only_missing_count, 0)}/
            {formatNumber(sensitivity.corporate_only_forced_total, 0)}
          </p>
        </div>

        <div className="rounded border border-border bg-canvas p-2.5">
          <p className="text-[11px] text-ink-muted">Biên độ Manski ({evalWin})</p>
          <p className="num mt-0.5 text-sm font-semibold text-ink">
            {formatPercent(sensitivity.observed_base_rate, { decimals: 2 })} →{" "}
            {lowScen && highScen
              ? `${formatPercent(lowScen.adjusted_base_rate, { decimals: 2 })}–${formatPercent(highScen.adjusted_base_rate, { decimals: 2 })}`
              : "—"}
          </p>
          <p className="num mt-0.5 text-[11px] text-ink-subtle">
            Bổ sung {formatNumber(sensitivity.window_missing_corporate_count, 0)} mã DN thiếu
            {midScen
              ? ` · Trung vị: ${formatPercent(midScen.adjusted_base_rate, { decimals: 2 })}`
              : ""}
          </p>
        </div>

        <div className="rounded border border-border bg-canvas p-2.5">
          <p className="text-[11px] text-ink-muted">Hệ số EBA/GL/2017/16 MoC</p>
          <p className="num mt-0.5 text-sm font-semibold text-ink">
            {lowScen?.moc_odds_multiplier != null && highScen?.moc_odds_multiplier != null
              ? `${formatNumber(lowScen.moc_odds_multiplier, 2)}×–${formatNumber(highScen.moc_odds_multiplier, 2)}×`
              : "—"}
          </p>
          <p className="mt-0.5 text-[11px] text-ink-subtle">
            Biên độ nhân Bayes-odds cận trên
          </p>
        </div>

        {hasV3Onset ? (
          <div className="rounded border border-border bg-canvas p-2.5">
            <p className="text-[11px] text-ink-muted">Đối chiếu khởi phát sổ V3</p>
            <p className="num mt-0.5 text-sm font-semibold text-ink">
              {formatNumber(sensitivity.v3_onset_verified_count, 0)}/
              {formatNumber(extTickers.length, 0)} mã đã ghi nhận
            </p>
            <p className="mt-0.5 truncate text-[11px] text-ink-subtle" title={extTickers.join(", ")}>
              {extTickers.length > 0 ? extTickers.join(", ") : "Không có mã lệch ngoài V3"}
            </p>
          </div>
        ) : null}
      </CardContent>
    </Card>
  );
}
