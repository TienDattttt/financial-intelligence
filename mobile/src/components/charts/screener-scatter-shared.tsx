import React from "react";
import { Pressable, StyleSheet, Text, View } from "react-native";

import type { ScreenerItem } from "@/api/queries/screener";
import { sanitizeTextVi } from "@/compliance/legal";
import { Button } from "@/components/button";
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
} from "@/utils/format-vn";

export type ScatterXMetricKey =
  | "altman_z_double_prime"
  | "debt_to_equity"
  | "roe_total"
  | "beneish_m8_score";

export interface ScatterMetricMeta {
  readonly key: ScatterXMetricKey;
  readonly label: string;
  readonly axisTitle: string;
  readonly domain: readonly [number, number];
  readonly formatValue: (val: number | null | undefined) => string;
}

export const SCATTER_X_METRICS: readonly ScatterMetricMeta[] = [
  {
    key: "altman_z_double_prime",
    label: "Altman Z″",
    axisTitle: "Trục X: Altman Z″ (−6 → 12) · Trục Y: XS kiệt quệ 1Y (%)",
    domain: [-6, 12],
    formatValue: (val) => formatNumberVi(val, 2),
  },
  {
    key: "debt_to_equity",
    label: "Nợ / VCSH",
    axisTitle: "Trục X: Nợ / VCSH (0 → 6×) · Trục Y: XS kiệt quệ 1Y (%)",
    domain: [0, 6],
    formatValue: (val) => formatMultipleVi(val, 2),
  },
  {
    key: "roe_total",
    label: "ROE (%)",
    axisTitle: "Trục X: ROE (−50% → 50%) · Trục Y: XS kiệt quệ 1Y (%)",
    domain: [-0.5, 0.5],
    formatValue: (val) => formatPercentVi(val, { decimals: 1 }),
  },
  {
    key: "beneish_m8_score",
    label: "M-Score",
    axisTitle: "Trục X: Beneish M-Score (−6 → 4) · Trục Y: XS kiệt quệ 1Y (%)",
    domain: [-6, 4],
    formatValue: (val) => formatNumberVi(val, 2),
  },
];

export const SCATTER_METRIC_TABS: readonly TabOption<ScatterXMetricKey>[] =
  SCATTER_X_METRICS.map((m) => ({
    key: m.key,
    label: m.label,
    testID: `scatter-x-metric-${m.key}`,
  }));

export const SCATTER_PLOT_HEIGHT = 240;
export const SCATTER_PAD = {
  top: 14,
  right: 14,
  bottom: 24,
  left: 40,
} as const;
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

export type ScatterYMode = "distress_prob" | "piotroski_f_score";

export interface ScatterLegendItem {
  readonly label: string;
  readonly color: string;
}

export interface ScatterGridResult {
  readonly metricMeta: ScatterMetricMeta;
  readonly yMode: ScatterYMode;
  readonly legendItems: readonly ScatterLegendItem[];
  readonly points: readonly ScatterProjectedPoint[];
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
  if (normalized === "R1" || normalized === "R2") return colors.risk.low;
  if (normalized === "R3") return colors.risk.mid;
  if (normalized === "R4" || normalized === "R5") return colors.risk.high;

  const zone = typeof altmanZone === "string" ? altmanZone.trim().toUpperCase() : "";
  if (zone === "SAFE_ZONE") return colors.risk.low;
  if (zone === "GREY_ZONE") return colors.risk.mid;
  if (zone === "DISTRESS_ZONE") return colors.risk.high;
  return colors.risk.neutralFlag;
}

function clamp(value: number, min: number, max: number): number {
  return Math.min(max, Math.max(min, value));
}

export function computeScatterPlotData(
  items: readonly ScreenerItem[],
  xMetric: ScatterXMetricKey,
  chartWidth: number,
  chartHeight: number,
  colors: SemanticColorTokens,
): ScatterGridResult {
  const hasCalibratedPd = items.some(
    (it) =>
      typeof it.calibrated_distress_prob === "number" &&
      Number.isFinite(it.calibrated_distress_prob),
  );
  const yMode: ScatterYMode = hasCalibratedPd ? "distress_prob" : "piotroski_f_score";

  const baseMeta =
    SCATTER_X_METRICS.find((m) => m.key === xMetric) ?? SCATTER_X_METRICS[0];
  const metricMeta: ScatterMetricMeta =
    yMode === "piotroski_f_score"
      ? {
          ...baseMeta,
          axisTitle: baseMeta.axisTitle.replace(
            "Trục Y: XS kiệt quệ 1Y (%)",
            "Trục Y: Piotroski F-Score (0 → 9)",
          ),
        }
      : baseMeta;
  const [xMin, xMax] = metricMeta.domain;
  const xSpan = Math.max(0.0001, xMax - xMin);

  const plotLeft = SCATTER_PAD.left;
  const plotRight = Math.max(plotLeft + 80, chartWidth - SCATTER_PAD.right);
  const plotTop = SCATTER_PAD.top;
  const plotBottom = Math.max(plotTop + 80, chartHeight - SCATTER_PAD.bottom);
  const plotW = plotRight - plotLeft;
  const plotH = plotBottom - plotTop;

  const sliced = items.slice(0, SCATTER_MAX_POINTS);
  const points: ScatterProjectedPoint[] = [];
  let skippedCount = 0;

  for (const item of sliced) {
    const rawX = item[xMetric];
    const rawY =
      yMode === "distress_prob" ? item.calibrated_distress_prob : item.piotroski_f_score;
    if (
      typeof rawX !== "number" ||
      !Number.isFinite(rawX) ||
      typeof rawY !== "number" ||
      !Number.isFinite(rawY)
    ) {
      skippedCount += 1;
      continue;
    }

    const clampedX = clamp(rawX, xMin, xMax);
    const yNormalized =
      yMode === "distress_prob" ? clamp(rawY, 0, 1) : clamp(rawY, 0, 9) / 9;

    const cx = plotLeft + ((clampedX - xMin) / xSpan) * plotW;
    const cy = plotBottom - yNormalized * plotH;

    points.push({
      item,
      cx,
      cy,
      radius: item.critical_red_flag_count > 0 ? 5.5 : 4.5,
      color: resolveScatterPointColor(item.risk_tier, colors, item.altman_zone),
      xValue: rawX,
      yValue: rawY,
    });
  }

  const xMid = (xMin + xMax) / 2;
  const xTicks = [xMin, xMid, xMax].map((val) => ({
    pos: plotLeft + ((val - xMin) / xSpan) * plotW,
    label:
      xMetric === "roe_total"
        ? formatPercentVi(val, { decimals: 0 })
        : formatNumberVi(val, 1),
  }));

  const yTicks =
    yMode === "distress_prob"
      ? [0, 0.5, 1].map((val) => ({
          pos: plotBottom - val * plotH,
          label: formatPercentVi(val, { decimals: 0 }),
        }))
      : [0, 5, 9].map((val) => ({
          pos: plotBottom - (val / 9) * plotH,
          label: formatIntegerVi(val),
        }));

  const hasRiskTier = points.some((pt) => {
    const t =
      typeof pt.item.risk_tier === "string"
        ? pt.item.risk_tier.trim().toUpperCase()
        : "";
    return RISK_TIER_CODES.has(t);
  });

  const legendItems: readonly ScatterLegendItem[] =
    hasRiskTier || (yMode === "distress_prob" && points.length === 0)
      ? [
          { label: "R1–R2 Thấp", color: colors.risk.low },
          { label: "R3 Trung bình", color: colors.risk.mid },
          { label: "R4–R5 Cao", color: colors.risk.high },
        ]
      : [
          { label: "Vùng an toàn", color: colors.risk.low },
          { label: "Vùng xám", color: colors.risk.mid },
          { label: "Vùng nguy cơ", color: colors.risk.high },
        ];

  return {
    metricMeta,
    yMode,
    legendItems,
    points,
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
    const dx = point.cx - tapX;
    const dy = point.cy - tapY;
    const distSq = dx * dx + dy * dy;
    if (distSq <= bestDistSq) {
      bestDistSq = distSq;
      best = point;
    }
  }

  return best;
}

export function ScatterHeaderControls({
  xMetric,
  onChangeXMetric,
  grid,
}: {
  readonly xMetric: ScatterXMetricKey;
  readonly onChangeXMetric: (key: ScatterXMetricKey) => void;
  readonly grid: ScatterGridResult;
}): React.ReactElement {
  const { colors, spacing, typography } = useTheme();
  return (
    <View style={{ gap: spacing[2] }}>
      <ScrollablePillTabs
        testID="scatter-x-metric-tabs"
        options={SCATTER_METRIC_TABS}
        value={xMetric}
        onChange={onChangeXMetric}
      />
      <View style={styles.metaRow}>
        <Text
          style={{
            color: colors.ink.muted,
            fontFamily: typography.fontFamily.sansPrimary,
            fontSize: typography.scale.caption.fontSize,
            flex: 1,
          }}
        >
          {grid.metricMeta.axisTitle}
        </Text>
        <Text
          style={[
            TABULAR_NUMS_STYLE,
            {
              color: colors.ink.subtle,
              fontFamily: typography.fontFamily.monoPrimary,
              fontSize: typography.scale.caption.fontSize,
            },
          ]}
        >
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

  return (
    <View style={{ gap: spacing[2] }}>
      <View style={[styles.legendRow, { gap: spacing[3] }]}>
        {grid.legendItems.map((entry) => (
          <View key={entry.label} style={[styles.legendItem, { gap: spacing[1] }]}>
            <View
              style={[
                styles.legendDot,
                { backgroundColor: entry.color, borderRadius: radius.pill },
              ]}
            />
            <Text
              style={{
                color: colors.ink.muted,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.caption.fontSize,
              }}
            >
              {entry.label}
            </Text>
          </View>
        ))}
      </View>

      {selectedPoint ? (
        <View
          testID="scatter-selected-card"
          style={[
            styles.inspectCard,
            {
              backgroundColor: colors.surface.surfaceMuted,
              borderColor: colors.border.strong,
              borderRadius: radius.md,
              padding: spacing[3],
              gap: spacing[2],
            },
          ]}
        >
          <View style={styles.inspectTop}>
            <View style={{ flex: 1, minWidth: 0 }}>
              <Text
                style={[
                  TABULAR_NUMS_STYLE,
                  {
                    color: colors.ink.primary,
                    fontFamily: typography.fontFamily.monoPrimary,
                    fontSize: typography.scale.sectionTitle.fontSize,
                    fontWeight: "700",
                  },
                ]}
              >
                {selectedPoint.item.ticker}
              </Text>
              <Text
                numberOfLines={1}
                style={{
                  color: colors.ink.muted,
                  fontFamily: typography.fontFamily.sansPrimary,
                  fontSize: typography.scale.bodyCompact.fontSize,
                }}
              >
                {sanitizeTextVi(selectedPoint.item.company_name_vn, selectedPoint.item.ticker)}
              </Text>
            </View>
            <RiskTierBadge tier={selectedPoint.item.risk_tier} compact />
          </View>

          <View style={[styles.inspectMetrics, { gap: spacing[3] }]}>
            <Text
              style={[
                TABULAR_NUMS_STYLE,
                {
                  color: colors.ink.primary,
                  fontFamily: typography.fontFamily.monoPrimary,
                  fontSize: typography.scale.caption.fontSize,
                },
              ]}
            >
              {`${grid.metricMeta.label}: ${grid.metricMeta.formatValue(selectedPoint.xValue)}`}
            </Text>
            <Text
              style={[
                TABULAR_NUMS_STYLE,
                {
                  color: colors.ink.primary,
                  fontFamily: typography.fontFamily.monoPrimary,
                  fontSize: typography.scale.caption.fontSize,
                },
              ]}
            >
              {grid.yMode === "piotroski_f_score"
                ? `F-Score: ${formatIntegerVi(selectedPoint.yValue)}/9`
                : `1Y PD: ${formatPercentVi(selectedPoint.yValue)}`}
            </Text>
          </View>

          <View style={[styles.inspectActions, { gap: spacing[2] }]}>
            <Pressable
              onPress={onClearSelection}
              hitSlop={8}
              accessibilityRole="button"
              accessibilityLabel="Bỏ chọn điểm"
              style={styles.clearTextBtn}
            >
              <Text
                style={{
                  color: colors.ink.muted,
                  fontFamily: typography.fontFamily.sansPrimary,
                  fontSize: typography.scale.label.fontSize,
                  fontWeight: "600",
                }}
              >
                Bỏ chọn
              </Text>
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
        <Text
          style={{
            color: colors.ink.subtle,
            fontFamily: typography.fontFamily.sansPrimary,
            fontSize: typography.scale.caption.fontSize,
          }}
        >
          Chạm vào một điểm trên đồ thị để xem thông số và mở hồ sơ doanh nghiệp.
        </Text>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  metaRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    gap: 8,
  },
  legendRow: {
    flexDirection: "row",
    flexWrap: "wrap",
    alignItems: "center",
  },
  legendItem: {
    flexDirection: "row",
    alignItems: "center",
  },
  legendDot: {
    width: 8,
    height: 8,
  },
  inspectCard: {
    borderWidth: 1,
    borderCurve: "continuous",
  },
  inspectTop: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    gap: 8,
  },
  inspectMetrics: {
    flexDirection: "row",
    flexWrap: "wrap",
  },
  inspectActions: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "flex-end",
  },
  clearTextBtn: {
    minHeight: 44,
    paddingHorizontal: 10,
    justifyContent: "center",
  },
});
