import React from "react";
import { Pressable, StyleSheet, Text, View } from "react-native";

import type { ScreenerItem } from "@/api/queries/screener";
import { sanitizeTextVi } from "@/compliance/legal";
import { Button } from "@/components/button";
import { AlertTriangleIcon } from "@/components/icons";
import { RiskTierBadge } from "@/components/risk-tier-badge";
import { ScrollablePillTabs, type TabOption } from "@/components/segmented-tabs";
import { useTheme } from "@/theme/theme-context";
import type { SemanticColorTokens } from "@/theme/tokens.generated";
import {
  TABULAR_NUMS_STYLE,
  formatIntegerVi,
  formatMultipleVi,
  formatNumberVi,
  formatPercentVi,
  formatVndBillionsVi,
} from "@/utils/format-vn";
import { triggerFilterToggleHaptic } from "@/utils/haptics";

export type ScatterMetricKey =
  | "altman_z_double_prime"
  | "calibrated_distress_prob"
  | "piotroski_f_score"
  | "beneish_m8_score"
  | "roe_total"
  | "roa"
  | "ebit_margin"
  | "core_operating_margin"
  | "accruals_to_assets"
  | "debt_to_equity"
  | "interest_coverage"
  | "red_flag_count"
  | "pe_ttm"
  | "pb_ratio"
  | "market_cap_vnd"
  | "revenue_growth_yoy"
  | "risk_market_percentile"
  | "relative_risk_lift";

export type ScatterXMetricKey = ScatterMetricKey;

export interface ScatterReferenceLineDef {
  readonly value: number;
  readonly label: string;
  readonly tone: "high" | "mid" | "low";
}

export interface ScatterMetricMeta {
  readonly key: ScatterMetricKey;
  readonly label: string;
  readonly shortRangeLabel: string;
  readonly domain: readonly [number, number] | "auto_positive";
  readonly tickFormat: "number" | "percent" | "percent100" | "int" | "multiple" | "billions";
  readonly formatValue: (val: number | null | undefined) => string;
  readonly referenceLines?: readonly ScatterReferenceLineDef[];
}

export const SCATTER_METRICS: readonly ScatterMetricMeta[] = [
  {
    key: "altman_z_double_prime",
    label: "Altman Z″",
    shortRangeLabel: "−6 → 12",
    domain: [-6, 12],
    tickFormat: "number",
    formatValue: (v) => formatNumberVi(v, 2),
    referenceLines: [
      { value: 1.1, label: "1,10", tone: "high" },
      { value: 2.6, label: "2,60", tone: "low" },
    ],
  },
  { key: "calibrated_distress_prob", label: "XS kiệt quệ 1Y (%)", shortRangeLabel: "0% → 100%", domain: [0, 1], tickFormat: "percent", formatValue: (v) => formatPercentVi(v, { decimals: 1 }) },
  {
    key: "piotroski_f_score",
    label: "Piotroski F-Score",
    shortRangeLabel: "0 → 9",
    domain: [0, 9],
    tickFormat: "int",
    formatValue: (v) => (typeof v === "number" && Number.isFinite(v) ? `${formatIntegerVi(v)}/9` : "—"),
    referenceLines: [
      { value: 4, label: "F=4", tone: "high" },
      { value: 7, label: "F=7", tone: "low" },
    ],
  },
  {
    key: "beneish_m8_score",
    label: "M-Score",
    shortRangeLabel: "−6 → 4",
    domain: [-6, 4],
    tickFormat: "number",
    formatValue: (v) => formatNumberVi(v, 2),
    referenceLines: [{ value: -1.78, label: "−1,78", tone: "high" }],
  },
  { key: "roe_total", label: "ROE (%)", shortRangeLabel: "−50% → 50%", domain: [-0.5, 0.5], tickFormat: "percent", formatValue: (v) => formatPercentVi(v, { decimals: 1 }) },
  { key: "roa", label: "ROA (%)", shortRangeLabel: "−30% → 40%", domain: [-0.3, 0.4], tickFormat: "percent", formatValue: (v) => formatPercentVi(v, { decimals: 1 }) },
  { key: "ebit_margin", label: "Biên EBIT (%)", shortRangeLabel: "−50% → 60%", domain: [-0.5, 0.6], tickFormat: "percent", formatValue: (v) => formatPercentVi(v, { decimals: 1 }) },
  { key: "core_operating_margin", label: "Biên LN lõi (%)", shortRangeLabel: "−50% → 60%", domain: [-0.5, 0.6], tickFormat: "percent", formatValue: (v) => formatPercentVi(v, { decimals: 1 }) },
  { key: "accruals_to_assets", label: "Dồn tích / TS (%)", shortRangeLabel: "−40% → 40%", domain: [-0.4, 0.4], tickFormat: "percent", formatValue: (v) => formatPercentVi(v, { decimals: 1 }) },
  { key: "debt_to_equity", label: "Nợ / VCSH", shortRangeLabel: "0 → 6×", domain: [0, 6], tickFormat: "multiple", formatValue: (v) => formatMultipleVi(v, 2) },
  { key: "interest_coverage", label: "Trả lãi (×)", shortRangeLabel: "−5 → 30×", domain: [-5, 30], tickFormat: "multiple", formatValue: (v) => formatMultipleVi(v, 1) },
  { key: "red_flag_count", label: "Số cờ đỏ", shortRangeLabel: "0 → 8", domain: [0, 8], tickFormat: "int", formatValue: (v) => formatIntegerVi(v) },
  { key: "pe_ttm", label: "P/E TTM", shortRangeLabel: "0 → 50×", domain: [0, 50], tickFormat: "multiple", formatValue: (v) => formatMultipleVi(v, 1) },
  { key: "pb_ratio", label: "P/B", shortRangeLabel: "0 → 8×", domain: [0, 8], tickFormat: "multiple", formatValue: (v) => formatMultipleVi(v, 2) },
  { key: "market_cap_vnd", label: "Vốn hóa (tỷ)", shortRangeLabel: "tỷ VND", domain: "auto_positive", tickFormat: "billions", formatValue: (v) => formatVndBillionsVi(v, { decimals: 0, withUnit: true }) },
  { key: "revenue_growth_yoy", label: "TT DT YoY (%)", shortRangeLabel: "−60% → 100%", domain: [-0.6, 1.0], tickFormat: "percent", formatValue: (v) => formatPercentVi(v, { decimals: 1, signed: true }) },
  { key: "risk_market_percentile", label: "Phân vị rủi ro (%)", shortRangeLabel: "0% → 100%", domain: [0, 100], tickFormat: "percent100", formatValue: (v) => formatPercentVi(v, { decimals: 1, alreadyPercent: true }) },
  { key: "relative_risk_lift", label: "So nền (×)", shortRangeLabel: "0 → 6×", domain: [0, 6], tickFormat: "multiple", formatValue: (v) => formatMultipleVi(v, 1) },
];

export const SCATTER_X_METRICS = SCATTER_METRICS;
export const SCATTER_METRIC_TABS: readonly TabOption<ScatterMetricKey>[] = SCATTER_METRICS.map((m) => ({
  key: m.key,
  label: m.label,
  testID: `scatter-x-metric-${m.key}`,
}));
export const SCATTER_Y_METRIC_TABS: readonly TabOption<ScatterMetricKey>[] = SCATTER_METRICS.map((m) => ({
  key: m.key,
  label: m.label,
  testID: `scatter-y-metric-${m.key}`,
}));

export const SCATTER_PLOT_HEIGHT = 256;
export const SCATTER_PAD = { top: 16, right: 16, bottom: 24, left: 44 } as const;
export const SCATTER_MAX_POINTS = 685;

export interface ScreenerScatterSkiaProps {
  readonly items: readonly ScreenerItem[];
  readonly onSelectTicker: (ticker: string) => void;
  readonly testID?: string;
}

export interface ScatterProjectedPoint {
  readonly item: ScreenerItem;
  readonly cx: number;
  readonly cy: number;
  readonly radius: number;
  readonly color: string;
  readonly xValue: number;
  readonly yValue: number;
}

export type ScatterYMode = "distress_prob" | "piotroski_f_score" | "custom";
export interface ScatterLegendItem {
  readonly label: string;
  readonly color: string;
}
export interface ScatterProjectedRefLine {
  readonly key: string;
  readonly axis: "x" | "y";
  readonly pos: number;
  readonly label: string;
  readonly color: string;
}
export interface ScatterGridResult {
  readonly metricMeta: ScatterMetricMeta & { readonly axisTitle: string };
  readonly yMetricMeta: ScatterMetricMeta;
  readonly yMode: ScatterYMode;
  readonly legendItems: readonly ScatterLegendItem[];
  readonly points: readonly ScatterProjectedPoint[];
  readonly referenceLines: readonly ScatterProjectedRefLine[];
  readonly xTicks: readonly { readonly pos: number; readonly label: string }[];
  readonly yTicks: readonly { readonly pos: number; readonly label: string }[];
  readonly plotLeft: number;
  readonly plotRight: number;
  readonly plotTop: number;
  readonly plotBottom: number;
  readonly skippedCount: number;
}

const RISK_TIER_CODES = new Set(["R1", "R2", "R3", "R4", "R5"]);

export function resolveScatterPointColor(
  riskTier: string | null | undefined,
  colors: SemanticColorTokens,
  altmanZone?: string | null,
): string {
  const normalized = typeof riskTier === "string" ? riskTier.trim().toUpperCase() : "";
  if (normalized === "R1") return colors.quintile.q5;
  if (normalized === "R2") return colors.quintile.q4;
  if (normalized === "R3") return colors.risk.mid;
  if (normalized === "R4") return colors.quintile.q2;
  if (normalized === "R5") return colors.quintile.q1;
  const zone = typeof altmanZone === "string" ? altmanZone.trim().toUpperCase() : "";
  if (zone === "SAFE_ZONE") return colors.risk.low;
  if (zone === "GREY_ZONE") return colors.risk.mid;
  if (zone === "DISTRESS_ZONE") return colors.risk.high;
  return colors.risk.neutralFlag;
}

function clamp(value: number, min: number, max: number): number {
  return Math.min(max, Math.max(min, value));
}

function resolveMetricDomain(meta: ScatterMetricMeta, values: readonly number[]): readonly [number, number] {
  if (meta.domain !== "auto_positive") return meta.domain;
  if (values.length === 0) return [0, 10_000_000_000_000];
  const sorted = [...values].filter((v) => v >= 0).sort((a, b) => a - b);
  const p95 = sorted[Math.min(sorted.length - 1, Math.floor(sorted.length * 0.95))] ?? 1;
  return [0, Math.max(1_000_000_000_000, p95 * 1.05)];
}

function formatAxisTick(value: number, meta: ScatterMetricMeta): string {
  switch (meta.tickFormat) {
    case "percent":
      return formatPercentVi(value, { decimals: 0 });
    case "percent100":
      return formatPercentVi(value, { decimals: 0, alreadyPercent: true });
    case "int":
      return formatIntegerVi(Math.round(value));
    case "multiple":
      return formatNumberVi(value, 1);
    case "billions": {
      const bn = value / 1_000_000_000;
      return bn >= 1000 ? `${formatNumberVi(bn / 1000, 0)}Nt` : `${formatIntegerVi(bn)}t`;
    }
    default:
      return formatNumberVi(value, 1);
  }
}

export function getScatterMetricMeta(key: ScatterMetricKey): ScatterMetricMeta {
  return SCATTER_METRICS.find((m) => m.key === key) ?? SCATTER_METRICS[0];
}

export function computeScatterPlotData(
  items: readonly ScreenerItem[],
  xMetric: ScatterMetricKey,
  chartWidth: number,
  chartHeight: number,
  colors: SemanticColorTokens,
  explicitYMetric?: ScatterMetricKey | null,
): ScatterGridResult {
  const hasCalibratedPd = items.some(
    (it) => typeof it.calibrated_distress_prob === "number" && Number.isFinite(it.calibrated_distress_prob),
  );
  const resolvedYMetric: ScatterMetricKey =
    explicitYMetric ?? (hasCalibratedPd ? "calibrated_distress_prob" : "piotroski_f_score");
  const yMode: ScatterYMode =
    resolvedYMetric === "calibrated_distress_prob"
      ? "distress_prob"
      : resolvedYMetric === "piotroski_f_score"
        ? "piotroski_f_score"
        : "custom";

  const xMeta = getScatterMetricMeta(xMetric);
  const yMeta = getScatterMetricMeta(resolvedYMetric);
  const metricMeta = {
    ...xMeta,
    axisTitle: `Trục X: ${xMeta.label} (${xMeta.shortRangeLabel}) · Trục Y: ${yMeta.label} (${yMeta.shortRangeLabel})`,
  };

  const sliced = items.slice(0, SCATTER_MAX_POINTS);
  const rawXValues: number[] = [];
  const rawYValues: number[] = [];
  for (const item of sliced) {
    const rx = item[xMetric];
    const ry = item[resolvedYMetric];
    if (typeof rx === "number" && Number.isFinite(rx)) rawXValues.push(rx);
    if (typeof ry === "number" && Number.isFinite(ry)) rawYValues.push(ry);
  }

  const [xMin, xMax] = resolveMetricDomain(xMeta, rawXValues);
  const [yMin, yMax] = resolveMetricDomain(yMeta, rawYValues);
  const xSpan = Math.max(0.0001, xMax - xMin);
  const ySpan = Math.max(0.0001, yMax - yMin);

  const plotLeft = SCATTER_PAD.left;
  const plotRight = Math.max(plotLeft + 80, chartWidth - SCATTER_PAD.right);
  const plotTop = SCATTER_PAD.top;
  const plotBottom = Math.max(plotTop + 80, chartHeight - SCATTER_PAD.bottom);
  const plotW = plotRight - plotLeft;
  const plotH = plotBottom - plotTop;

  const points: ScatterProjectedPoint[] = [];
  let skippedCount = 0;
  for (const item of sliced) {
    const rawX = item[xMetric];
    const rawY = item[resolvedYMetric];
    if (typeof rawX !== "number" || !Number.isFinite(rawX) || typeof rawY !== "number" || !Number.isFinite(rawY)) {
      skippedCount += 1;
      continue;
    }
    points.push({
      item,
      cx: plotLeft + ((clamp(rawX, xMin, xMax) - xMin) / xSpan) * plotW,
      cy: plotBottom - ((clamp(rawY, yMin, yMax) - yMin) / ySpan) * plotH,
      radius: item.critical_red_flag_count > 0 ? 5.5 : 4.5,
      color: resolveScatterPointColor(item.risk_tier, colors, item.altman_zone),
      xValue: rawX,
      yValue: rawY,
    });
  }

  const xTicks = [xMin, (xMin + xMax) / 2, xMax].map((val) => ({
    pos: plotLeft + ((val - xMin) / xSpan) * plotW,
    label: formatAxisTick(val, xMeta),
  }));
  const yTicks = (resolvedYMetric === "piotroski_f_score" ? [0, 5, 9] : [yMin, (yMin + yMax) / 2, yMax]).map((val) => ({
    pos: plotBottom - ((val - yMin) / ySpan) * plotH,
    label: formatAxisTick(val, yMeta),
  }));

  const refColor = (tone: ScatterReferenceLineDef["tone"]) =>
    tone === "high" ? colors.risk.high : tone === "low" ? colors.risk.low : colors.risk.mid;

  const referenceLines: ScatterProjectedRefLine[] = [];
  for (const ref of xMeta.referenceLines ?? []) {
    if (ref.value > xMin && ref.value < xMax) {
      referenceLines.push({
        key: `ref-x-${xMeta.key}-${ref.value}`,
        axis: "x",
        pos: plotLeft + ((ref.value - xMin) / xSpan) * plotW,
        label: ref.label,
        color: refColor(ref.tone),
      });
    }
  }
  for (const ref of yMeta.referenceLines ?? []) {
    if (ref.value > yMin && ref.value < yMax) {
      referenceLines.push({
        key: `ref-y-${yMeta.key}-${ref.value}`,
        axis: "y",
        pos: plotBottom - ((ref.value - yMin) / ySpan) * plotH,
        label: ref.label,
        color: refColor(ref.tone),
      });
    }
  }

  const hasRiskTier = points.some((pt) =>
    RISK_TIER_CODES.has(typeof pt.item.risk_tier === "string" ? pt.item.risk_tier.trim().toUpperCase() : ""),
  );
  const legendItems: readonly ScatterLegendItem[] =
    hasRiskTier || (yMode === "distress_prob" && points.length === 0)
      ? [
          { label: "R1", color: colors.quintile.q5 },
          { label: "R2", color: colors.quintile.q4 },
          { label: "R3", color: colors.risk.mid },
          { label: "R4", color: colors.quintile.q2 },
          { label: "R5", color: colors.quintile.q1 },
        ]
      : [
          { label: "Vùng an toàn", color: colors.risk.low },
          { label: "Vùng xám", color: colors.risk.mid },
          { label: "Vùng nguy cơ", color: colors.risk.high },
        ];

  return {
    metricMeta,
    yMetricMeta: yMeta,
    yMode,
    legendItems,
    points,
    referenceLines,
    xTicks,
    yTicks,
    plotLeft,
    plotRight,
    plotTop,
    plotBottom,
    skippedCount,
  };
}

export function findNearestScatterPoint(
  points: readonly ScatterProjectedPoint[],
  tapX: number,
  tapY: number,
  maxRadius = 26,
): ScatterProjectedPoint | null {
  let best: ScatterProjectedPoint | null = null;
  let bestDistSq = maxRadius * maxRadius;
  for (const point of points) {
    const distSq = (point.cx - tapX) ** 2 + (point.cy - tapY) ** 2;
    if (distSq <= bestDistSq) {
      bestDistSq = distSq;
      best = point;
    }
  }
  return best;
}

export function buildDashedSegments(
  x1: number,
  y1: number,
  x2: number,
  y2: number,
  dashLength = 5,
  gapLength = 4,
): readonly { readonly x1: number; readonly y1: number; readonly x2: number; readonly y2: number }[] {
  const totalLen = Math.hypot(x2 - x1, y2 - y1);
  if (totalLen <= 0) return [];
  const ux = (x2 - x1) / totalLen;
  const uy = (y2 - y1) / totalLen;
  const segments: { x1: number; y1: number; x2: number; y2: number }[] = [];
  for (let cursor = 0; cursor < totalLen; cursor += dashLength + gapLength) {
    const end = Math.min(totalLen, cursor + dashLength);
    segments.push({ x1: x1 + ux * cursor, y1: y1 + uy * cursor, x2: x1 + ux * end, y2: y1 + uy * end });
  }
  return segments;
}

function formatScatterTopPct(percentile: number | null | undefined): string | null {
  if (typeof percentile !== "number" || !Number.isFinite(percentile)) return null;
  const topPct = Math.max(0.1, 100 - Math.max(0, Math.min(100, percentile)));
  return topPct > 50
    ? `An toàn ${formatNumberVi(Math.min(99.9, topPct), 0)}%`
    : `Top ${formatNumberVi(topPct, topPct < 10 ? 1 : 0)}%`;
}

export function ScatterHeaderControls({
  xMetric,
  yMetric,
  editingAxis,
  onChangeEditingAxis,
  onChangeXMetric,
  onChangeYMetric,
  onSwapAxes,
  grid,
}: {
  readonly xMetric: ScatterMetricKey;
  readonly yMetric: ScatterMetricKey;
  readonly editingAxis: "x" | "y";
  readonly onChangeEditingAxis: (axis: "x" | "y") => void;
  readonly onChangeXMetric: (key: ScatterMetricKey) => void;
  readonly onChangeYMetric: (key: ScatterMetricKey) => void;
  readonly onSwapAxes: () => void;
  readonly grid: ScatterGridResult;
}): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const isEditingX = editingAxis === "x";

  return (
    <View style={{ gap: spacing[2] }}>
      <View style={[styles.axisSelectorRow, { gap: spacing["1_5"] }]}>
        <Pressable
          testID="scatter-axis-x-btn"
          onPress={() => {
            void triggerFilterToggleHaptic();
            onChangeEditingAxis("x");
          }}
          accessibilityRole="tab"
          accessibilityLabel={`Chọn chỉ số cho trục X, hiện tại ${grid.metricMeta.label}`}
          accessibilityState={{ selected: isEditingX }}
          style={({ pressed }) => [
            styles.axisSelectorPill,
            {
              backgroundColor: isEditingX ? colors.brand.accentSoft : pressed ? colors.surface.surfaceHover : colors.surface.surfaceMuted,
              borderColor: isEditingX ? colors.brand.accentInk : colors.border.default,
              borderRadius: radius.md,
              paddingHorizontal: spacing[2],
            },
          ]}
        >
          <Text numberOfLines={1} style={[typography.scale.caption, { color: isEditingX ? colors.brand.accentInk : colors.ink.primary, fontWeight: "700" }]}>
            {`X: ${grid.metricMeta.label}`}
          </Text>
        </Pressable>

        <Pressable
          testID="scatter-swap-axes-btn"
          onPress={() => {
            void triggerFilterToggleHaptic();
            onSwapAxes();
          }}
          hitSlop={{ top: 6, bottom: 6, left: 4, right: 4 }}
          accessibilityRole="button"
          accessibilityLabel="Hoán đổi trục X và trục Y"
          style={({ pressed }) => [
            styles.swapBtn,
            { backgroundColor: pressed ? colors.surface.surfaceHover : colors.surface.surfaceMuted, borderColor: colors.border.strong, borderRadius: radius.md },
          ]}
        >
          <Text style={[typography.scale.label, { color: colors.ink.primary, fontFamily: typography.fontFamily.monoPrimary, fontWeight: "700" }]}>
            ⇄
          </Text>
        </Pressable>

        <Pressable
          testID="scatter-axis-y-btn"
          onPress={() => {
            void triggerFilterToggleHaptic();
            onChangeEditingAxis("y");
          }}
          accessibilityRole="tab"
          accessibilityLabel={`Chọn chỉ số cho trục Y, hiện tại ${grid.yMetricMeta.label}`}
          accessibilityState={{ selected: !isEditingX }}
          style={({ pressed }) => [
            styles.axisSelectorPill,
            {
              backgroundColor: !isEditingX ? colors.brand.accentSoft : pressed ? colors.surface.surfaceHover : colors.surface.surfaceMuted,
              borderColor: !isEditingX ? colors.brand.accentInk : colors.border.default,
              borderRadius: radius.md,
              paddingHorizontal: spacing[2],
            },
          ]}
        >
          <Text numberOfLines={1} style={[typography.scale.caption, { color: !isEditingX ? colors.brand.accentInk : colors.ink.primary, fontWeight: "700" }]}>
            {`Y: ${grid.yMetricMeta.label}`}
          </Text>
        </Pressable>
      </View>

      <ScrollablePillTabs
        testID={isEditingX ? "scatter-x-metric-tabs" : "scatter-y-metric-tabs"}
        options={isEditingX ? SCATTER_METRIC_TABS : SCATTER_Y_METRIC_TABS}
        value={isEditingX ? xMetric : yMetric}
        onChange={isEditingX ? onChangeXMetric : onChangeYMetric}
      />

      <View style={styles.metaRow}>
        <Text numberOfLines={2} style={[typography.scale.caption, { color: colors.ink.muted, flex: 1 }]}>
          {grid.metricMeta.axisTitle}
        </Text>
        <Text style={[TABULAR_NUMS_STYLE, typography.scale.caption, { color: colors.ink.subtle, fontFamily: typography.fontFamily.monoPrimary }]}>
          {`${formatIntegerVi(grid.points.length)} điểm`}
        </Text>
      </View>
    </View>
  );
}

export function ScatterFooterLegendAndInspect({
  grid,
  selectedPoint,
  onSelectTicker,
  onClearSelection,
}: {
  readonly grid: ScatterGridResult;
  readonly selectedPoint: ScatterProjectedPoint | null;
  readonly onSelectTicker: (ticker: string) => void;
  readonly onClearSelection: () => void;
}): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const selectedTopLabel = selectedPoint ? formatScatterTopPct(selectedPoint.item.risk_market_percentile) : null;
  const selectedLiftLabel =
    selectedPoint && typeof selectedPoint.item.relative_risk_lift === "number" && Number.isFinite(selectedPoint.item.relative_risk_lift)
      ? `${formatNumberVi(selectedPoint.item.relative_risk_lift, 1)}× nền`
      : null;
  const selectedSector = selectedPoint ? sanitizeTextVi(selectedPoint.item.icb_name_level2, "") : "";

  return (
    <View style={{ gap: spacing[2] }}>
      <View style={[styles.legendRow, { gap: spacing[3] }]}>
        {grid.legendItems.map((entry) => (
          <View key={entry.label} style={[styles.legendItem, { gap: spacing[1] }]}>
            <View style={[styles.legendDot, { backgroundColor: entry.color, borderRadius: radius.pill }]} />
            <Text style={[typography.scale.caption, { color: colors.ink.muted }]}>{entry.label}</Text>
          </View>
        ))}
      </View>

      {selectedPoint ? (
        <View
          testID="scatter-selected-card"
          style={[styles.inspectCard, { backgroundColor: colors.surface.surfaceMuted, borderColor: colors.border.strong, borderRadius: radius.md, padding: spacing[3], gap: spacing[2] }]}
        >
          <View style={styles.inspectTop}>
            <View style={{ flex: 1, minWidth: 0 }}>
              <View style={[styles.inspectTickerRow, { gap: spacing["1_5"] }]}>
                <Text style={[TABULAR_NUMS_STYLE, typography.scale.sectionTitle, { color: colors.ink.primary, fontFamily: typography.fontFamily.monoPrimary, fontWeight: "700" }]}>
                  {selectedPoint.item.ticker}
                </Text>
                {selectedSector ? (
                  <Text numberOfLines={1} style={[typography.scale.caption, { color: colors.ink.subtle, flexShrink: 1 }]}>
                    {selectedSector}
                  </Text>
                ) : null}
              </View>
              <Text numberOfLines={1} style={[typography.scale.bodyCompact, { color: colors.ink.muted }]}>
                {sanitizeTextVi(selectedPoint.item.company_name_vn, selectedPoint.item.ticker)}
              </Text>
            </View>
            <RiskTierBadge tier={selectedPoint.item.risk_tier} compact />
          </View>

          <View style={[styles.inspectMetrics, { gap: spacing["2_5"] }]}>
            <Text style={[TABULAR_NUMS_STYLE, typography.scale.caption, { color: colors.ink.primary, fontFamily: typography.fontFamily.monoPrimary, fontWeight: "600" }]}>
              {`${grid.metricMeta.label}: ${grid.metricMeta.formatValue(selectedPoint.xValue)}`}
            </Text>
            <Text style={[TABULAR_NUMS_STYLE, typography.scale.caption, { color: colors.ink.primary, fontFamily: typography.fontFamily.monoPrimary, fontWeight: "600" }]}>
              {grid.yMode === "piotroski_f_score"
                ? `F-Score: ${formatIntegerVi(selectedPoint.yValue)}/9`
                : grid.yMode === "distress_prob"
                  ? `1Y PD: ${formatPercentVi(selectedPoint.yValue)}`
                  : `${grid.yMetricMeta.label}: ${grid.yMetricMeta.formatValue(selectedPoint.yValue)}`}
            </Text>
            {selectedTopLabel ? (
              <Text style={[TABULAR_NUMS_STYLE, typography.scale.caption, { color: colors.ink.muted, fontFamily: typography.fontFamily.monoPrimary }]}>
                {selectedTopLabel}
              </Text>
            ) : null}
            {selectedLiftLabel ? (
              <Text style={[TABULAR_NUMS_STYLE, typography.scale.caption, { color: colors.ink.muted, fontFamily: typography.fontFamily.monoPrimary }]}>
                {selectedLiftLabel}
              </Text>
            ) : null}
            <View style={[styles.flagInline, { gap: 3 }]}>
              {selectedPoint.item.red_flag_count > 0 ? (
                <AlertTriangleIcon size={12} color={selectedPoint.item.critical_red_flag_count > 0 ? colors.risk.high : colors.risk.mid} />
              ) : null}
              <Text
                style={[
                  TABULAR_NUMS_STYLE,
                  typography.scale.caption,
                  {
                    color: selectedPoint.item.critical_red_flag_count > 0 ? colors.risk.high : selectedPoint.item.red_flag_count > 0 ? colors.risk.mid : colors.ink.subtle,
                    fontFamily: typography.fontFamily.monoPrimary,
                    fontWeight: "600",
                  },
                ]}
              >
                {`${formatIntegerVi(selectedPoint.item.red_flag_count)} cờ đỏ`}
              </Text>
            </View>
          </View>

          <View style={[styles.inspectActions, { gap: spacing[2] }]}>
            <Pressable
              onPress={onClearSelection}
              hitSlop={8}
              accessibilityRole="button"
              accessibilityLabel="Bỏ chọn điểm"
              style={styles.clearTextBtn}
            >
              <Text style={[typography.scale.label, { color: colors.ink.muted }]}>Bỏ chọn</Text>
            </Pressable>
            <Button
              testID="scatter-open-company-btn"
              title={`Xem ${selectedPoint.item.ticker}`}
              size="sm"
              variant="primary"
              onPress={() => onSelectTicker(selectedPoint.item.ticker)}
            />
          </View>
        </View>
      ) : (
        <Text style={[typography.scale.caption, { color: colors.ink.subtle }]}>
          Chạm vào một điểm trên đồ thị để xem thông số và mở hồ sơ doanh nghiệp.
        </Text>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  axisSelectorRow: { flexDirection: "row", alignItems: "center" },
  axisSelectorPill: { flex: 1, minHeight: 36, borderWidth: 1, borderCurve: "continuous", alignItems: "center", justifyContent: "center" },
  swapBtn: { width: 38, height: 36, borderWidth: 1, borderCurve: "continuous", alignItems: "center", justifyContent: "center" },
  metaRow: { flexDirection: "row", alignItems: "center", justifyContent: "space-between", gap: 8 },
  legendRow: { flexDirection: "row", flexWrap: "wrap", alignItems: "center" },
  legendItem: { flexDirection: "row", alignItems: "center" },
  legendDot: { width: 8, height: 8 },
  inspectCard: { borderWidth: 1, borderCurve: "continuous" },
  inspectTop: { flexDirection: "row", alignItems: "center", justifyContent: "space-between", gap: 8 },
  inspectTickerRow: { flexDirection: "row", alignItems: "baseline" },
  inspectMetrics: { flexDirection: "row", flexWrap: "wrap", alignItems: "center" },
  flagInline: { flexDirection: "row", alignItems: "center" },
  inspectActions: { flexDirection: "row", alignItems: "center", justifyContent: "flex-end" },
  clearTextBtn: { minHeight: 44, paddingHorizontal: 10, justifyContent: "center" },
});
