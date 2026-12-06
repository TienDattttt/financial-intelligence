import React, { useMemo, useState } from "react";
import { StyleSheet, Text, View, type LayoutChangeEvent } from "react-native";
import Svg, { Circle, Line, Polygon, Text as SvgText } from "react-native-svg";

import type { BenchmarkSummaryItem } from "@/api/queries/company";
import { useTheme } from "@/theme/theme-context";
import { TABULAR_NUMS_STYLE, formatIntegerVi } from "@/utils/format-vn";

export type RadarPillarId =
  | "PROFITABILITY"
  | "LIQUIDITY"
  | "LEVERAGE"
  | "EFFICIENCY"
  | "CASH_FLOW";

export interface RadarPillarDef {
  readonly id: RadarPillarId;
  readonly label: string;
  readonly shortLabel: string;
  readonly categories: readonly BenchmarkSummaryItem["category"][];
  readonly fallbackCategories?: readonly BenchmarkSummaryItem["category"][];
}

export const PENTAGON_PILLAR_DEFS: readonly RadarPillarDef[] = [
  {
    id: "PROFITABILITY",
    label: "Khả năng sinh lời",
    shortLabel: "Sinh lời",
    categories: ["PROFITABILITY"],
  },
  {
    id: "LIQUIDITY",
    label: "Thanh khoản",
    shortLabel: "Thanh khoản",
    categories: ["LIQUIDITY"],
  },
  {
    id: "LEVERAGE",
    label: "Đòn bẩy tài chính",
    shortLabel: "Đòn bẩy",
    categories: ["LEVERAGE"],
  },
  {
    id: "EFFICIENCY",
    label: "Hiệu quả hoạt động",
    shortLabel: "Hiệu quả",
    categories: ["EFFICIENCY"],
    fallbackCategories: ["GROWTH"],
  },
  {
    id: "CASH_FLOW",
    label: "Dòng tiền",
    shortLabel: "Dòng tiền",
    categories: ["CASH_FLOW"],
    fallbackCategories: ["FORENSIC"],
  },
];

export interface RadarPillarScore {
  readonly id: RadarPillarId;
  readonly label: string;
  readonly shortLabel: string;
  readonly score: number | null;
  readonly metricCount: number;
}

export interface RadarSeries {
  readonly id: string;
  readonly label: string;
  readonly values: readonly (number | null | undefined)[];
  readonly color?: string;
}

export interface PentagonRadarSvgProps {
  readonly series: readonly RadarSeries[];
  readonly pillars?: readonly RadarPillarDef[];
  readonly benchmarkValues?: readonly (number | null)[];
  readonly showBenchmarkMedian?: boolean;
  readonly benchmarkLabel?: string;
  readonly emptyLabel?: string;
  readonly testID?: string;
}

const CHART_HEIGHT = 236;
const FALLBACK_WIDTH = 310;
const RING_STEPS = [25, 50, 75, 100] as const;

export function normalizeRadarPercentile(
  percentileRank: number | null | undefined,
  direction: BenchmarkSummaryItem["direction"],
): number | null {
  if (
    typeof percentileRank !== "number" ||
    !Number.isFinite(percentileRank) ||
    direction === "NEUTRAL"
  ) {
    return null;
  }
  const clamped = Math.max(0, Math.min(100, percentileRank));
  return direction === "LOWER_IS_BETTER" ? 100 - clamped : clamped;
}

export function computePentagonPillarScores(
  items: readonly BenchmarkSummaryItem[],
): RadarPillarScore[] {
  return PENTAGON_PILLAR_DEFS.map((pillar) => {
    const primarySet = new Set(pillar.categories);
    const collect = (cats: Set<BenchmarkSummaryItem["category"]>): number[] => {
      const scores: number[] = [];
      for (const item of items) {
        if (!cats.has(item.category)) continue;
        const norm = normalizeRadarPercentile(item.percentile_rank, item.direction);
        if (norm !== null && Number.isFinite(norm)) {
          scores.push(norm);
        }
      }
      return scores;
    };

    let scores = collect(primarySet);
    if (scores.length === 0 && pillar.fallbackCategories) {
      scores = collect(new Set(pillar.fallbackCategories));
    }

    if (scores.length === 0) {
      return {
        id: pillar.id,
        label: pillar.label,
        shortLabel: pillar.shortLabel,
        score: null,
        metricCount: 0,
      };
    }

    const avg = scores.reduce((sum, v) => sum + v, 0) / scores.length;
    const rounded = Number.isFinite(avg) ? Math.max(0, Math.min(100, Number(avg.toFixed(1)))) : null;
    return {
      id: pillar.id,
      label: pillar.label,
      shortLabel: pillar.shortLabel,
      score: rounded,
      metricCount: scores.length,
    };
  });
}

function clampScore(value: number | null | undefined): number | null {
  if (typeof value !== "number" || !Number.isFinite(value)) return null;
  return Math.max(0, Math.min(100, value));
}

function vertexPoint(
  cx: number,
  cy: number,
  radius: number,
  axisIdx: number,
  axisCount: number,
  score0to100: number,
): { readonly x: number; readonly y: number } {
  const safeScore = clampScore(score0to100) ?? 0;
  const angle = -Math.PI / 2 + (axisIdx * 2 * Math.PI) / Math.max(1, axisCount);
  const r = (safeScore / 100) * radius;
  const x = cx + r * Math.cos(angle);
  const y = cy + r * Math.sin(angle);
  return {
    x: Number.isFinite(x) ? Number(x.toFixed(2)) : cx,
    y: Number.isFinite(y) ? Number(y.toFixed(2)) : cy,
  };
}

function pointsAttr(pts: readonly { readonly x: number; readonly y: number }[]): string {
  return pts.map((p) => `${p.x},${p.y}`).join(" ");
}

export function PentagonRadarSvg({
  series,
  pillars = PENTAGON_PILLAR_DEFS,
  benchmarkValues = [50, 50, 50, 50, 50],
  showBenchmarkMedian = true,
  benchmarkLabel = "Trung vị ngành (P50)",
  emptyLabel = "Chưa đủ dữ liệu phân vị để vẽ biểu đồ 5 trụ cột.",
  testID = "s10-pentagon-radar",
}: PentagonRadarSvgProps): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const [canvasWidth, setCanvasWidth] = useState<number>(FALLBACK_WIDTH);

  const handleLayout = (event: LayoutChangeEvent) => {
    const nextW = Math.floor(event.nativeEvent.layout.width);
    if (nextW > 0 && Math.abs(nextW - canvasWidth) >= 2) {
      setCanvasWidth(nextW);
    }
  };

  const seriesPalette = useMemo<readonly string[]>(
    () => [
      colors.brand.accentInk,
      colors.market.up,
      colors.quintile.q2,
      colors.risk.high,
      colors.risk.mid,
    ],
    [colors.brand.accentInk, colors.market.up, colors.quintile.q2, colors.risk.high, colors.risk.mid],
  );

  const activeSeries = useMemo(
    () =>
      series.slice(0, 5).map((item, idx) => ({
        ...item,
        resolvedColor: item.color ?? seriesPalette[idx % seriesPalette.length],
        clampedValues: pillars.map((_, pIdx) => clampScore(item.values[pIdx])),
      })),
    [pillars, series, seriesPalette],
  );

  const hasAnyFiniteValue = useMemo(
    () => activeSeries.some((s) => s.clampedValues.some((v) => v !== null)),
    [activeSeries],
  );

  const safeWidth =
    Number.isFinite(canvasWidth) && canvasWidth > 0 ? canvasWidth : FALLBACK_WIDTH;
  const cx = Number((safeWidth / 2).toFixed(2));
  const cy = Number((CHART_HEIGHT / 2 + 4).toFixed(2));
  const maxRadius = Math.max(48, Math.min(safeWidth * 0.3, CHART_HEIGHT * 0.34));
  const axisCount = pillars.length;

  const medianPoints = useMemo(() => {
    if (!showBenchmarkMedian) return [];
    return pillars.map((_, idx) =>
      vertexPoint(cx, cy, maxRadius, idx, axisCount, clampScore(benchmarkValues[idx]) ?? 50),
    );
  }, [axisCount, benchmarkValues, cx, cy, maxRadius, pillars, showBenchmarkMedian]);

  const accessibilityLabel = useMemo(() => {
    if (!hasAnyFiniteValue || activeSeries.length === 0) {
      return `Biểu đồ radar 5 trụ cột: ${emptyLabel}`;
    }
    const seriesSummary = activeSeries
      .map((s) => {
        const parts = pillars.map((p, idx) => {
          const val = s.clampedValues[idx];
          return `${p.shortLabel} ${val !== null ? `${formatIntegerVi(val)}/100` : "chưa có dữ liệu"}`;
        });
        return `${s.label}: ${parts.join(", ")}`;
      })
      .join(". ");
    return `Biểu đồ radar 5 trụ cột so sánh ${benchmarkLabel}: ${seriesSummary}.`;
  }, [activeSeries, benchmarkLabel, emptyLabel, hasAnyFiniteValue, pillars]);

  if (!hasAnyFiniteValue || activeSeries.length === 0) {
    return (
      <View
        testID={`${testID}-empty`}
        accessible
        accessibilityRole="text"
        accessibilityLabel={accessibilityLabel}
        style={[
          styles.emptyBox,
          {
            backgroundColor: colors.surface.surfaceMuted,
            borderColor: colors.border.default,
            borderRadius: radius.md,
            padding: spacing[3],
          },
        ]}
      >
        <Text
          style={{
            color: colors.ink.muted,
            fontFamily: typography.fontFamily.sansPrimary,
            fontSize: typography.scale.bodyCompact.fontSize,
            textAlign: "center",
          }}
        >
          {emptyLabel}
        </Text>
      </View>
    );
  }

  return (
    <View style={{ gap: spacing[2] }}>
      <View
        testID={`${testID}-chart`}
        accessible
        accessibilityRole="image"
        accessibilityLabel={accessibilityLabel}
        onLayout={handleLayout}
        style={styles.chartWrap}
      >
        <Svg
          testID={`${testID}-svg`}
          width={safeWidth}
          height={CHART_HEIGHT}
          viewBox={`0 0 ${safeWidth} ${CHART_HEIGHT}`}
        >
          {RING_STEPS.map((ring) => {
            const ringPts = pillars.map((_, idx) =>
              vertexPoint(cx, cy, maxRadius, idx, axisCount, ring),
            );
            return (
              <Polygon
                key={ring}
                points={pointsAttr(ringPts)}
                fill="none"
                stroke={colors.border.chartSplitLine}
                strokeWidth={1}
              />
            );
          })}

          {pillars.map((pillar, idx) => {
            const outer = vertexPoint(cx, cy, maxRadius, idx, axisCount, 100);
            const labelRadius = maxRadius + 20;
            const angle = -Math.PI / 2 + (idx * 2 * Math.PI) / Math.max(1, axisCount);
            const rawLx = cx + labelRadius * Math.cos(angle);
            const rawLy = cy + labelRadius * Math.sin(angle);
            const lx = Number.isFinite(rawLx) ? Number(rawLx.toFixed(2)) : cx;
            const ly = Number.isFinite(rawLy) ? Number(rawLy.toFixed(2)) : cy;
            const cos = Math.cos(angle);
            const textAnchor =
              Math.abs(cos) < 0.2 ? "middle" : cos > 0 ? "start" : "end";
            const dy = idx === 0 ? -2 : Math.sin(angle) > 0.4 ? 8 : 3;

            return (
              <React.Fragment key={pillar.id}>
                <Line
                  x1={cx}
                  y1={cy}
                  x2={outer.x}
                  y2={outer.y}
                  stroke={colors.border.chartSplitLine}
                  strokeWidth={1}
                />
                <SvgText
                  x={lx}
                  y={ly + dy}
                  fill={colors.ink.muted}
                  fontSize={10.5}
                  fontWeight="600"
                  textAnchor={textAnchor}
                >
                  {pillar.shortLabel}
                </SvgText>
              </React.Fragment>
            );
          })}

          {showBenchmarkMedian && medianPoints.length === axisCount ? (
            <Polygon
              testID={`${testID}-median-polygon`}
              points={pointsAttr(medianPoints)}
              fill="none"
              stroke={colors.ink.subtle}
              strokeWidth={1.5}
              strokeDasharray="4 3"
            />
          ) : null}

          {activeSeries.map((s, sIdx) => {
            const polyPts = pillars.map((_, idx) =>
              vertexPoint(cx, cy, maxRadius, idx, axisCount, s.clampedValues[idx] ?? 0),
            );
            return (
              <React.Fragment key={s.id}>
                <Polygon
                  testID={`${testID}-series-${sIdx}`}
                  points={pointsAttr(polyPts)}
                  fill={s.resolvedColor}
                  fillOpacity={activeSeries.length === 1 ? 0.16 : 0.08}
                  stroke={s.resolvedColor}
                  strokeWidth={2}
                  strokeLinejoin="round"
                />
                {s.clampedValues.map((val, idx) => {
                  if (val === null) return null;
                  const pt = polyPts[idx];
                  if (!pt) return null;
                  return (
                    <Circle
                      key={`${s.id}-${idx}`}
                      cx={pt.x}
                      cy={pt.y}
                      r={3.2}
                      fill={s.resolvedColor}
                      stroke={colors.surface.surface}
                      strokeWidth={1.2}
                    />
                  );
                })}
              </React.Fragment>
            );
          })}
        </Svg>
      </View>

      <View style={[styles.legendRow, { gap: spacing[2] }]}>
        {activeSeries.map((s) => (
          <View key={s.id} style={[styles.legendItem, { gap: 5 }]}>
            <View
              style={[
                styles.legendSwatch,
                { backgroundColor: s.resolvedColor, borderRadius: radius.sm },
              ]}
            />
            <Text
              maxFontSizeMultiplier={1.6}
              style={{
                color: colors.ink.primary,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.caption.fontSize,
                fontWeight: "600",
              }}
            >
              {s.label}
            </Text>
          </View>
        ))}
        {showBenchmarkMedian ? (
          <View style={[styles.legendItem, { gap: 5 }]}>
            <View
              style={[
                styles.medianSwatch,
                { borderColor: colors.ink.subtle },
              ]}
            />
            <Text
              maxFontSizeMultiplier={1.6}
              style={{
                color: colors.ink.muted,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.caption.fontSize,
              }}
            >
              {benchmarkLabel}
            </Text>
          </View>
        ) : null}
      </View>

      {activeSeries.length === 1 ? (
        <View style={[styles.pillarPillsRow, { gap: spacing["1_5"] }]}>
          {pillars.map((p, idx) => {
            const val = activeSeries[0]?.clampedValues[idx] ?? null;
            return (
              <View
                key={p.id}
                style={[
                  styles.pillarPill,
                  {
                    backgroundColor: colors.surface.surfaceMuted,
                    borderColor: colors.border.default,
                    borderRadius: radius.md,
                    paddingHorizontal: spacing[2],
                    paddingVertical: 4,
                  },
                ]}
              >
                <Text
                  maxFontSizeMultiplier={1.5}
                  style={{
                    color: colors.ink.muted,
                    fontFamily: typography.fontFamily.sansPrimary,
                    fontSize: typography.scale.caption.fontSize,
                  }}
                >
                  {p.shortLabel}
                </Text>
                <Text
                  maxFontSizeMultiplier={1.5}
                  style={[
                    TABULAR_NUMS_STYLE,
                    {
                      color: colors.ink.primary,
                      fontFamily: typography.fontFamily.monoPrimary,
                      fontSize: typography.scale.caption.fontSize,
                      fontWeight: "700",
                    },
                  ]}
                >
                  {val !== null ? `${formatIntegerVi(val)}/100` : "—"}
                </Text>
              </View>
            );
          })}
        </View>
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  chartWrap: {
    width: "100%",
    overflow: "hidden",
    alignItems: "center",
  },
  emptyBox: {
    borderWidth: 1,
    borderCurve: "continuous",
  },
  legendRow: {
    flexDirection: "row",
    flexWrap: "wrap",
    alignItems: "center",
    justifyContent: "center",
  },
  legendItem: {
    flexDirection: "row",
    alignItems: "center",
  },
  legendSwatch: {
    width: 10,
    height: 10,
  },
  medianSwatch: {
    width: 12,
    height: 0,
    borderTopWidth: 1.5,
    borderStyle: "dashed",
  },
  pillarPillsRow: {
    flexDirection: "row",
    flexWrap: "wrap",
  },
  pillarPill: {
    flexDirection: "row",
    alignItems: "center",
    gap: 4,
    borderWidth: 1,
    borderCurve: "continuous",
  },
});
