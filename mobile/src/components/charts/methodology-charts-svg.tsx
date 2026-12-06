import React, { useMemo, useState } from "react";
import { Pressable, StyleSheet, Text, View, type LayoutChangeEvent } from "react-native";
import Svg, { Circle, Line, Polyline, Rect, Text as SvgText } from "react-native-svg";

import type { ModelCardResponse } from "@/api/queries/private-b2b-ops";
import { getCatalogRatioLabelVi } from "@/compliance/ratio-lineage-catalog";
import { SegmentedTabs, type TabOption } from "@/components";
import { useTheme } from "@/theme/theme-context";
import { TABULAR_NUMS_STYLE, formatIntegerVi, formatNumberVi, formatPercentVi } from "@/utils/format-vn";

type WalkForwardMetric = "roc_auc" | "pr_auc" | "brier_skill_score" | "recall_at_top_10_percent";
type WalkForwardCohort = "all" | "unseen";

const FALLBACK_WIDTH = 312;
const COHORT_OPTIONS: readonly TabOption<WalkForwardCohort>[] = [
  { key: "all", label: "Toàn bộ OOS", testID: "s22-wf-cohort-all" },
  { key: "unseen", label: "DN chưa thấy", testID: "s22-wf-cohort-unseen" },
];
const METRIC_OPTIONS: readonly { readonly key: WalkForwardMetric; readonly label: string }[] = [
  { key: "roc_auc", label: "ROC-AUC" },
  { key: "pr_auc", label: "PR-AUC" },
  { key: "brier_skill_score", label: "BSS" },
  { key: "recall_at_top_10_percent", label: "Recall@10%" },
];
const MODEL_LABELS_VI: Record<string, string> = {
  Baseline_1_AltmanZ: "Altman Z″",
  Baseline_2_Logit: "Logit cơ sở",
  XGBoost: "XGBoost",
  lgbm_calibrated: "Mô hình hiệu chỉnh",
};
const FEATURE_LABELS_EXTRA_VI: Record<string, string> = {
  altman_z_double_prime: "Chỉ số Altman Z″",
  piotroski_f_score: "Điểm Piotroski F-Score",
  beneish_m8_score: "Điểm Beneish M-Score",
  merton_dtd: "Khoảng cách vỡ nợ Merton DTD",
  equity_volatility_1y: "Biến động cổ phiếu 1 năm",
  market_cap_log: "Quy mô vốn hóa (log)",
  tt96_late_filing_count: "Số lần chậm nộp BCTC",
  red_flag_count: "Số dấu hiệu cảnh báo",
  short_term_debt_ratio: "Tỷ trọng nợ ngắn hạn",
  cash_to_total_assets: "Tiền mặt / Tổng tài sản",
};

const formatModelLabel = (raw: string) =>
  MODEL_LABELS_VI[raw] ?? raw.replace(/^Baseline_\d+_/, "").replace(/_/g, " ");

function formatFeatureNameVi(feature: string): string {
  if (FEATURE_LABELS_EXTRA_VI[feature]) return FEATURE_LABELS_EXTRA_VI[feature];
  const fromCatalog = getCatalogRatioLabelVi(feature);
  return fromCatalog !== "Chỉ số tài chính" ? fromCatalog : feature.replace(/_/g, " ");
}

const truncateText = (v: string, max: number) => (v.length <= max ? v : `${v.slice(0, max - 1)}…`);

function resolveSummaryValue(
  item: ModelCardResponse["walk_forward"]["summary_all_oos"][number],
  metric: WalkForwardMetric,
): number | null {
  const pooled = item.pooled_point?.[metric];
  if (typeof pooled === "number" && Number.isFinite(pooled)) return pooled;
  if (metric === "roc_auc") return item.yearly_roc_auc_mean ?? null;
  if (metric === "pr_auc") return item.yearly_pr_auc_mean ?? null;
  if (metric === "brier_skill_score") return item.yearly_bss_mean ?? null;
  return item.yearly_recall_top10_mean ?? null;
}

function resolveCiBounds(
  item: ModelCardResponse["walk_forward"]["summary_all_oos"][number],
  metric: WalkForwardMetric,
): readonly [number, number] | null {
  const t = item.pooled_ci95?.[metric];
  if (Array.isArray(t) && t.length >= 2 && typeof t[0] === "number" && typeof t[1] === "number" && Number.isFinite(t[0]) && Number.isFinite(t[1])) {
    return [Math.min(t[0], t[1]), Math.max(t[0], t[1])] as const;
  }
  return null;
}

function useMeasuredWidth(): readonly [number, (e: LayoutChangeEvent) => void] {
  const [width, setWidth] = useState(FALLBACK_WIDTH);
  const onLayout = (e: LayoutChangeEvent) => {
    const next = Math.floor(e.nativeEvent.layout.width);
    if (next > 120 && Math.abs(next - width) >= 2) setWidth(next);
  };
  return [width, onLayout] as const;
}

function EmptyNote({ text, testID }: { readonly text: string; readonly testID?: string }) {
  const { colors, typography } = useTheme();
  return (
    <Text testID={testID} style={{ color: colors.ink.muted, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.caption.fontSize }}>
      {text}
    </Text>
  );
}

function LegendRow({ items }: { readonly items: readonly { readonly key: string; readonly label: string; readonly color: string }[] }) {
  const { colors, radius, spacing, typography } = useTheme();
  return (
    <View style={[styles.legendRow, { gap: spacing[3] }]}>
      {items.map((item) => (
        <View key={item.key} style={[styles.legendItem, { gap: spacing[1] }]}>
          <View style={[styles.swatch, { backgroundColor: item.color, borderRadius: radius.sm }]} />
          <Text style={{ color: colors.ink.muted, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.caption.fontSize }}>
            {item.label}
          </Text>
        </View>
      ))}
    </View>
  );
}

/** 1. Walk-Forward Pooled Comparison Bar Chart with 95% CI whiskers, Cohort toggle, and 4 metric pills. */
export function WalkForwardBarChartSvg({
  walkForward,
  cohort: controlledCohort,
  onCohortChange,
  metric: controlledMetric,
  onMetricChange,
  testID = "s22-walkforward-bar-chart",
}: {
  readonly walkForward: ModelCardResponse["walk_forward"];
  readonly cohort?: WalkForwardCohort;
  readonly onCohortChange?: (next: WalkForwardCohort) => void;
  readonly metric?: WalkForwardMetric;
  readonly onMetricChange?: (next: WalkForwardMetric) => void;
  readonly testID?: string;
}): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const [internalCohort, setInternalCohort] = useState<WalkForwardCohort>("all");
  const [internalMetric, setInternalMetric] = useState<WalkForwardMetric>("roc_auc");
  const [chartWidth, onLayout] = useMeasuredWidth();

  const cohort = controlledCohort ?? internalCohort;
  const metric = controlledMetric ?? internalMetric;
  const setCohort = onCohortChange ?? setInternalCohort;
  const setMetric = onMetricChange ?? setInternalMetric;

  const rows = useMemo(() => {
    const source = cohort === "unseen" ? walkForward.summary_true_unseen : walkForward.summary_all_oos;
    const order = ["Baseline_1_AltmanZ", "Baseline_2_Logit", "XGBoost"];
    return [...source]
      .sort((a, b) => (order.indexOf(a.model) === -1 ? 99 : order.indexOf(a.model)) - (order.indexOf(b.model) === -1 ? 99 : order.indexOf(b.model)))
      .map((item) => ({
        model: item.model,
        label: formatModelLabel(item.model),
        value: resolveSummaryValue(item, metric),
        ci: resolveCiBounds(item, metric),
        isPrimary: item.model === "XGBoost" || /xgboost|lgbm/i.test(item.model),
      }));
  }, [cohort, metric, walkForward.summary_all_oos, walkForward.summary_true_unseen]);

  const [minVal, maxVal] = useMemo(() => {
    let lo = 0;
    let hi = metric === "roc_auc" ? 1 : 0.5;
    for (const r of rows) {
      if (r.value !== null) {
        lo = Math.min(lo, r.value);
        hi = Math.max(hi, r.value);
      }
      if (r.ci) {
        lo = Math.min(lo, r.ci[0]);
        hi = Math.max(hi, r.ci[1]);
      }
    }
    const pad = Math.max(0.05, (hi - lo) * 0.12);
    return [lo < 0 ? lo - pad : 0, Math.min(1, hi + pad)] as const;
  }, [metric, rows]);

  const rowH = 44;
  const topPad = 8;
  const bottomPad = 18;
  const trackW = Math.max(80, chartWidth - 8);
  const svgH = topPad + Math.max(1, rows.length) * rowH + bottomPad;
  const span = Math.max(0.05, maxVal - minVal);
  const toX = (v: number) => 4 + ((v - minVal) / span) * trackW;
  const zeroX = toX(0);

  return (
    <View testID={testID} style={{ gap: spacing["2_5"] }}>
      <SegmentedTabs testID={`${testID}-cohort`} options={COHORT_OPTIONS} value={cohort} onChange={setCohort} />
      <View style={[styles.pillRow, { gap: spacing["1_5"] }]}>
        {METRIC_OPTIONS.map((opt) => {
          const active = metric === opt.key;
          return (
            <Pressable
              key={opt.key}
              testID={`${testID}-metric-${opt.key}`}
              accessibilityRole="button"
              accessibilityLabel={`Chọn chỉ số ${opt.label}`}
              accessibilityState={{ selected: active }}
              onPress={() => setMetric(opt.key)}
              style={[
                styles.borderedBox,
                {
                  backgroundColor: active ? colors.brand.accentSoft : colors.surface.surfaceMuted,
                  borderColor: active ? colors.brand.accentInk : colors.border.default,
                  borderRadius: radius.pill,
                  paddingHorizontal: spacing["2_5"],
                  paddingVertical: spacing[1],
                },
              ]}
            >
              <Text style={{ color: active ? colors.brand.accentInk : colors.ink.primary, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.caption.fontSize, fontWeight: active ? "700" : "500" }}>
                {opt.label}
              </Text>
            </Pressable>
          );
        })}
      </View>

      {rows.length === 0 ? (
        <EmptyNote text="Chưa có dữ liệu kiểm định cho phân nhóm này." />
      ) : (
        <View
          onLayout={onLayout}
          accessible
          accessibilityRole="image"
          accessibilityLabel={`Biểu đồ so sánh mô hình Walk-Forward theo ${metric}`}
          style={styles.chartWrap}
        >
          <Svg width={chartWidth} height={svgH} viewBox={`0 0 ${chartWidth} ${svgH}`}>
            {[0, 0.25, 0.5, 0.75, 1].map((frac) => {
              const val = minVal + frac * span;
              const x = toX(val);
              return (
                <React.Fragment key={frac}>
                  <Line x1={x} y1={topPad} x2={x} y2={svgH - bottomPad} stroke={colors.border.chartSplitLine} strokeWidth={1} strokeDasharray="3 3" />
                  <SvgText x={x} y={svgH - 4} fill={colors.ink.subtle} fontSize={9} textAnchor={frac === 0 ? "start" : frac === 1 ? "end" : "middle"}>
                    {formatNumberVi(val, 2)}
                  </SvgText>
                </React.Fragment>
              );
            })}
            {rows.map((row, idx) => {
              const y = topPad + idx * rowH;
              const barColor = row.isPrimary ? colors.brand.accentInk : idx === 1 ? colors.risk.mid : colors.ink.subtle;
              const valX = row.value !== null ? toX(row.value) : zeroX;
              const barLeft = Math.min(zeroX, valX);
              const barW = Math.max(2, Math.abs(valX - zeroX));
              const ciText = row.ci ? ` [${formatNumberVi(row.ci[0], 2)}–${formatNumberVi(row.ci[1], 2)}]` : "";
              const ciLoX = row.ci ? toX(row.ci[0]) : 0;
              const ciHiX = row.ci ? toX(row.ci[1]) : 0;
              return (
                <React.Fragment key={row.model}>
                  <SvgText x={4} y={y + 12} fill={colors.ink.primary} fontSize={11} fontWeight={row.isPrimary ? "700" : "600"}>
                    {row.label}
                  </SvgText>
                  <SvgText x={chartWidth - 4} y={y + 12} fill={row.isPrimary ? colors.brand.accentInk : colors.ink.muted} fontSize={10} fontWeight="600" textAnchor="end">
                    {`${formatNumberVi(row.value, 3)}${ciText}`}
                  </SvgText>
                  <Rect x={4} y={y + 18} width={trackW} height={14} rx={4} fill={colors.surface.surfaceMuted} />
                  <Rect x={barLeft} y={y + 18} width={barW} height={14} rx={4} fill={barColor} opacity={row.isPrimary ? 0.92 : 0.72} />
                  {row.ci ? (
                    <>
                      <Line x1={ciLoX} y1={y + 25} x2={ciHiX} y2={y + 25} stroke={colors.ink.primary} strokeWidth={1.6} />
                      <Line x1={ciLoX} y1={y + 20} x2={ciLoX} y2={y + 30} stroke={colors.ink.primary} strokeWidth={1.6} />
                      <Line x1={ciHiX} y1={y + 20} x2={ciHiX} y2={y + 30} stroke={colors.ink.primary} strokeWidth={1.6} />
                    </>
                  ) : null}
                </React.Fragment>
              );
            })}
          </Svg>
        </View>
      )}
    </View>
  );
}

/** 2. Walk-Forward Yearly Multi-Line Trend SVG (2021–2025). */
export function WalkForwardYearlyLineSvg({
  perYear,
  metric = "roc_auc",
  cohort = "all",
  testID = "s22-walkforward-yearly-line",
}: {
  readonly perYear: ModelCardResponse["walk_forward"]["per_year"];
  readonly metric?: WalkForwardMetric;
  readonly cohort?: WalkForwardCohort;
  readonly testID?: string;
}): React.ReactElement {
  const { colors, spacing } = useTheme();
  const [chartWidth, onLayout] = useMeasuredWidth();

  const sortedYears = useMemo(() => [...perYear].sort((a, b) => a.year - b.year), [perYear]);
  const modelKeys = useMemo(() => {
    const set = new Set<string>();
    for (const yr of sortedYears) {
      Object.keys((cohort === "unseen" ? yr.true_unseen_models : yr.models) ?? {}).forEach((k) => set.add(k));
    }
    const order = ["XGBoost", "Baseline_2_Logit", "Baseline_1_AltmanZ"];
    return Array.from(set).sort(
      (a, b) => (order.indexOf(a) === -1 ? 99 : order.indexOf(a)) - (order.indexOf(b) === -1 ? 99 : order.indexOf(b)),
    );
  }, [cohort, sortedYears]);

  if (sortedYears.length === 0 || modelKeys.length === 0) {
    return <EmptyNote testID={`${testID}-empty`} text="Chưa có chuỗi kiểm định từng năm cho phân nhóm đã chọn." />;
  }

  const padL = 34;
  const padR = 12;
  const padT = 12;
  const padB = 22;
  const svgH = 148;
  const plotW = Math.max(80, chartWidth - padL - padR);
  const plotH = svgH - padT - padB;

  let minY = metric === "brier_skill_score" ? 0 : 0.2;
  let maxY = metric === "roc_auc" ? 1 : 0.6;
  for (const yr of sortedYears) {
    const bag = cohort === "unseen" ? yr.true_unseen_models : yr.models;
    for (const key of modelKeys) {
      const v = bag?.[key]?.[metric];
      if (typeof v === "number" && Number.isFinite(v)) {
        minY = Math.min(minY, v);
        maxY = Math.max(maxY, v);
      }
    }
  }
  const ySpan = Math.max(0.1, maxY - minY);
  const toX = (idx: number) => (sortedYears.length === 1 ? padL + plotW / 2 : padL + (idx / (sortedYears.length - 1)) * plotW);
  const toY = (v: number) => padT + (1 - (v - minY) / ySpan) * plotH;
  const seriesColor = (key: string, idx: number) =>
    key === "XGBoost" || /xgboost|lgbm/i.test(key)
      ? colors.brand.accentInk
      : key === "Baseline_2_Logit" || idx === 1
        ? colors.risk.mid
        : colors.ink.subtle;

  return (
    <View testID={testID} style={{ gap: spacing[2] }}>
      <View
        onLayout={onLayout}
        accessible
        accessibilityRole="image"
        accessibilityLabel="Biểu đồ xu hướng hiệu năng kiểm định theo từng năm 2021 đến 2025"
        style={styles.chartWrap}
      >
        <Svg width={chartWidth} height={svgH} viewBox={`0 0 ${chartWidth} ${svgH}`}>
          {[0, 0.5, 1].map((frac) => {
            const val = minY + frac * ySpan;
            const y = toY(val);
            return (
              <React.Fragment key={frac}>
                <Line x1={padL} y1={y} x2={chartWidth - padR} y2={y} stroke={colors.border.chartSplitLine} strokeWidth={1} strokeDasharray="3 3" />
                <SvgText x={padL - 4} y={y + 3} fill={colors.ink.subtle} fontSize={9} textAnchor="end">
                  {formatNumberVi(val, 2)}
                </SvgText>
              </React.Fragment>
            );
          })}
          {sortedYears.map((yr, idx) => (
            <SvgText key={yr.year} x={toX(idx)} y={svgH - 5} fill={colors.ink.muted} fontSize={10} textAnchor="middle">
              {String(yr.year)}
            </SvgText>
          ))}
          {modelKeys.map((key, mIdx) => {
            const color = seriesColor(key, mIdx);
            const pts: { x: number; y: number }[] = [];
            sortedYears.forEach((yr, idx) => {
              const v = (cohort === "unseen" ? yr.true_unseen_models : yr.models)?.[key]?.[metric];
              if (typeof v === "number" && Number.isFinite(v)) pts.push({ x: toX(idx), y: toY(v) });
            });
            if (pts.length === 0) return null;
            const isPrimary = key === "XGBoost" || /xgboost|lgbm/i.test(key);
            return (
              <React.Fragment key={key}>
                <Polyline
                  points={pts.map((p) => `${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(" ")}
                  fill="none"
                  stroke={color}
                  strokeWidth={isPrimary ? 2.4 : 1.6}
                  strokeDasharray={isPrimary ? undefined : mIdx === 1 ? "5 3" : "2 3"}
                />
                {pts.map((p, pIdx) => (
                  <Circle key={`${key}-${pIdx}`} cx={p.x} cy={p.y} r={isPrimary ? 3.5 : 2.5} fill={color} />
                ))}
              </React.Fragment>
            );
          })}
        </Svg>
      </View>
      <LegendRow items={modelKeys.map((key, idx) => ({ key, label: formatModelLabel(key), color: seriesColor(key, idx) }))} />
    </View>
  );
}

/** 3. Tier Reliability Paired Bar SVG (R1 -> R5: Empirical Event Rate % vs Mean Predicted PD %). */
export function TierReliabilityBarSvg({
  reliability,
  testID = "s22-tier-reliability-chart",
}: {
  readonly reliability: ModelCardResponse["risk_tier_reliability"];
  readonly testID?: string;
}): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const [chartWidth, onLayout] = useMeasuredWidth();
  const tiers = useMemo(() => reliability.tiers ?? [], [reliability.tiers]);

  const maxPct = useMemo(() => {
    let peak = 0.05;
    for (const row of tiers) {
      if (typeof row.empirical_event_rate === "number") peak = Math.max(peak, row.empirical_event_rate);
      if (typeof row.mean_predicted_pd === "number") peak = Math.max(peak, row.mean_predicted_pd);
    }
    return Math.min(1, peak * 1.18);
  }, [tiers]);

  const padL = 34;
  const padR = 8;
  const padT = 14;
  const padB = 34;
  const svgH = 156;
  const plotW = Math.max(80, chartWidth - padL - padR);
  const plotH = svgH - padT - padB;
  const slotW = tiers.length > 0 ? plotW / tiers.length : plotW;
  const barW = Math.min(18, Math.max(8, (slotW - 14) / 2));

  return (
    <View testID={testID} style={{ gap: spacing[2] }}>
      <View style={styles.rowBetween}>
        <Text style={{ color: colors.ink.muted, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.caption.fontSize, flex: 1 }}>
          Đối chiếu xác suất dự báo trung bình và tỷ lệ sự kiện thực tế
        </Text>
        <View
          testID={`${testID}-monotonicity`}
          style={[
            styles.badge,
            {
              backgroundColor: reliability.is_monotone_non_decreasing ? colors.risk.lowSoft : colors.risk.midSoft,
              borderRadius: radius.pill,
              paddingHorizontal: spacing[2],
              paddingVertical: 3,
            },
          ]}
        >
          <Text style={{ color: reliability.is_monotone_non_decreasing ? colors.risk.low : colors.risk.mid, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.caption.fontSize, fontWeight: "700" }}>
            {reliability.is_monotone_non_decreasing ? "Đơn điệu tăng" : "Đang rà soát"}
          </Text>
        </View>
      </View>

      {tiers.length > 0 ? (
        <View onLayout={onLayout} accessible accessibilityRole="image" accessibilityLabel="Biểu đồ hiệu chuẩn xác suất phân nhóm R1 đến R5" style={styles.chartWrap}>
          <Svg width={chartWidth} height={svgH} viewBox={`0 0 ${chartWidth} ${svgH}`}>
            {[0, 0.5, 1].map((frac) => {
              const y = padT + (1 - frac) * plotH;
              return (
                <React.Fragment key={frac}>
                  <Line x1={padL} y1={y} x2={chartWidth - padR} y2={y} stroke={colors.border.chartSplitLine} strokeWidth={1} strokeDasharray="3 3" />
                  <SvgText x={padL - 4} y={y + 3} fill={colors.ink.subtle} fontSize={9} textAnchor="end">
                    {formatPercentVi(frac * maxPct, { decimals: 0 })}
                  </SvgText>
                </React.Fragment>
              );
            })}
            {tiers.map((row, idx) => {
              const cx = padL + slotW * idx + slotW / 2;
              const empH = Math.max(2, (Math.max(0, row.empirical_event_rate ?? 0) / maxPct) * plotH);
              const predH = Math.max(2, (Math.max(0, row.mean_predicted_pd ?? 0) / maxPct) * plotH);
              const baseY = padT + plotH;
              return (
                <React.Fragment key={row.risk_tier}>
                  <Rect x={cx - barW - 2} y={baseY - empH} width={barW} height={empH} rx={3} fill={colors.risk.high} />
                  <Rect x={cx + 2} y={baseY - predH} width={barW} height={predH} rx={3} fill={colors.brand.accentInk} />
                  <SvgText x={cx} y={baseY + 13} fill={colors.ink.primary} fontSize={10.5} fontWeight="700" textAnchor="middle">
                    {row.risk_tier}
                  </SvgText>
                  <SvgText x={cx} y={baseY + 25} fill={colors.ink.subtle} fontSize={8.5} textAnchor="middle">
                    {`n=${formatIntegerVi(row.count)}`}
                  </SvgText>
                </React.Fragment>
              );
            })}
          </Svg>
        </View>
      ) : null}

      <LegendRow
        items={[
          { key: "emp", label: "Tỷ lệ sự kiện thực tế %", color: colors.risk.high },
          { key: "pred", label: "XS dự báo TB %", color: colors.brand.accentInk },
        ]}
      />
    </View>
  );
}

/** 4. PSI Feature Drift Horizontal Bar Chart (Top 10 + toggle all, dashed 0,10 & 0,25 lines, tap-to-inspect HUD). */
export function PsiDriftBarSvg({
  drift,
  testID = "s22-psi-drift-chart",
}: {
  readonly drift: ModelCardResponse["taxonomy_drift_psi"];
  readonly testID?: string;
}): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const [showAll, setShowAll] = useState(false);
  const [selectedFeature, setSelectedFeature] = useState<string | null>(null);
  const [chartWidth, onLayout] = useMeasuredWidth();

  const sorted = useMemo(() => [...(drift.feature_drift ?? [])].sort((a, b) => (b.psi ?? -1) - (a.psi ?? -1)), [drift.feature_drift]);
  const visible = showAll ? sorted : sorted.slice(0, 10);
  const inspected = useMemo(() => sorted.find((f) => f.feature === selectedFeature) ?? visible[0] ?? null, [selectedFeature, sorted, visible]);

  if (sorted.length === 0) {
    return <EmptyNote testID={`${testID}-empty`} text="Chưa có dữ liệu phân tích PSI theo từng biến đặc trưng." />;
  }

  const maxPsi = Math.max(0.3, ...sorted.map((f) => f.psi ?? 0)) * 1.08;
  const rowH = 34;
  const topPad = 18;
  const bottomPad = 8;
  const svgH = topPad + visible.length * rowH + bottomPad;
  const trackW = Math.max(80, chartWidth - 8);
  const toX = (psiVal: number) => 4 + (Math.min(maxPsi, Math.max(0, psiVal)) / maxPsi) * trackW;
  const x010 = toX(0.1);
  const x025 = toX(0.25);

  return (
    <View testID={testID} style={{ gap: spacing[2] }}>
      {inspected ? (
        <View
          testID={`${testID}-hud`}
          style={[
            styles.borderedBox,
            { backgroundColor: colors.surface.surfaceMuted, borderColor: colors.border.default, borderRadius: radius.md, padding: spacing["2_5"], gap: 3 },
          ]}
        >
          <Text style={{ color: colors.ink.primary, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.label.fontSize, fontWeight: "700" }}>
            {`${formatFeatureNameVi(inspected.feature)} · PSI ${formatNumberVi(inspected.psi, 3)}`}
          </Text>
          <Text style={[TABULAR_NUMS_STYLE, { color: colors.ink.muted, fontFamily: typography.fontFamily.monoPrimary, fontSize: typography.scale.caption.fontSize }]}>
            {`Khuyết thiếu TT200: ${formatPercentVi(inspected.ref_missing_rate, { decimals: 1 })} → TT99: ${formatPercentVi(inspected.tgt_missing_rate, { decimals: 1 })} (Δ ${formatPercentVi(inspected.missing_rate_delta, { signed: true, decimals: 1 })})`}
          </Text>
        </View>
      ) : null}

      <View onLayout={onLayout} style={styles.chartWrap}>
        <Svg width={chartWidth} height={svgH} viewBox={`0 0 ${chartWidth} ${svgH}`}>
          <Line x1={x010} y1={topPad - 4} x2={x010} y2={svgH - bottomPad} stroke={colors.risk.mid} strokeWidth={1.2} strokeDasharray="3 3" />
          <SvgText x={x010} y={11} fill={colors.risk.mid} fontSize={9} fontWeight="700" textAnchor="middle">0,10</SvgText>
          <Line x1={x025} y1={topPad - 4} x2={x025} y2={svgH - bottomPad} stroke={colors.risk.high} strokeWidth={1.2} strokeDasharray="3 3" />
          <SvgText x={x025} y={11} fill={colors.risk.high} fontSize={9} fontWeight="700" textAnchor="middle">0,25</SvgText>
          {visible.map((item, idx) => {
            const y = topPad + idx * rowH;
            const psi = item.psi ?? 0;
            const barColor = psi >= 0.25 ? colors.risk.high : psi >= 0.1 ? colors.risk.mid : colors.risk.low;
            const barW = Math.max(2, toX(psi) - 4);
            const isSelected = inspected?.feature === item.feature;
            return (
              <React.Fragment key={item.feature}>
                <SvgText x={4} y={y + 11} fill={isSelected ? colors.brand.accentInk : colors.ink.primary} fontSize={10.5} fontWeight={isSelected ? "700" : "500"}>
                  {truncateText(formatFeatureNameVi(item.feature), 30)}
                </SvgText>
                <SvgText x={chartWidth - 4} y={y + 11} fill={barColor} fontSize={10} fontWeight="700" textAnchor="end">
                  {formatNumberVi(item.psi, 3)}
                </SvgText>
                <Rect x={4} y={y + 16} width={trackW} height={9} rx={3} fill={colors.surface.surfaceMuted} />
                <Rect x={4} y={y + 16} width={barW} height={9} rx={3} fill={barColor} />
              </React.Fragment>
            );
          })}
        </Svg>
        <View style={[StyleSheet.absoluteFill, { top: topPad }]} pointerEvents="box-none">
          {visible.map((item) => (
            <Pressable
              key={item.feature}
              testID={`${testID}-row-${item.feature}`}
              accessibilityRole="button"
              accessibilityLabel={`Xem chi tiết dịch chuyển PSI của ${formatFeatureNameVi(item.feature)}`}
              onPress={() => setSelectedFeature(item.feature)}
              style={{ height: rowH, width: "100%" }}
            />
          ))}
        </View>
      </View>

      {sorted.length > 10 ? (
        <Pressable
          testID="s22-psi-toggle-all"
          accessibilityRole="button"
          accessibilityLabel={showAll ? "Thu gọn danh sách top 10 biến" : `Xem tất cả ${sorted.length} biến`}
          onPress={() => setShowAll((prev) => !prev)}
          style={[
            styles.toggleBtn,
            { backgroundColor: colors.surface.surfaceMuted, borderColor: colors.border.default, borderRadius: radius.md, paddingVertical: spacing[2] },
          ]}
        >
          <Text style={{ color: colors.brand.accentInk, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.label.fontSize, fontWeight: "600" }}>
            {showAll ? "Thu gọn top 10 biến" : `Xem tất cả ${sorted.length} biến`}
          </Text>
        </Pressable>
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  chartWrap: { width: "100%", overflow: "hidden", position: "relative" },
  pillRow: { flexDirection: "row", flexWrap: "wrap" },
  borderedBox: { borderWidth: 1, borderCurve: "continuous" },
  rowBetween: { flexDirection: "row", alignItems: "center", justifyContent: "space-between", gap: 8 },
  badge: { borderCurve: "continuous" },
  legendRow: { flexDirection: "row", flexWrap: "wrap", alignItems: "center" },
  legendItem: { flexDirection: "row", alignItems: "center" },
  swatch: { width: 10, height: 10 },
  toggleBtn: { borderWidth: 1, borderCurve: "continuous", alignItems: "center", justifyContent: "center", minHeight: 40 },
});
