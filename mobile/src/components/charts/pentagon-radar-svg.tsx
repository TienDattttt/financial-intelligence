import React, { useMemo, useState } from "react";
import { StyleSheet, Text, View, type LayoutChangeEvent } from "react-native";
import Svg, { Circle, Line, Polygon, Text as SvgText, TSpan } from "react-native-svg";

import type { BenchmarkSummaryItem } from "@/api/queries/company";
import { useTheme } from "@/theme/theme-context";
import { TABULAR_NUMS_STYLE, formatIntegerVi } from "@/utils/format-vn";

export type RadarPillarId =
  | "PROFITABILITY"
  | "LIQUIDITY"
  | "LEVERAGE"
  | "EFFICIENCY_CF"
  | "GROWTH_QUALITY";

export type RadarQuintile = 1 | 2 | 3 | 4 | 5;

export interface RadarPillarDef {
  readonly id: RadarPillarId;
  readonly label: string;
  readonly shortLabel: string;
  readonly categories: readonly BenchmarkSummaryItem["category"][];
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
    label: "Đòn bẩy & An toàn nợ",
    shortLabel: "An toàn nợ",
    categories: ["LEVERAGE"],
  },
  {
    id: "EFFICIENCY_CF",
    label: "Hiệu quả hoạt động & Dòng tiền",
    shortLabel: "Hiệu quả & CF",
    categories: ["EFFICIENCY", "CASH_FLOW"],
  },
  {
    id: "GROWTH_QUALITY",
    label: "Tăng trưởng & Chất lượng LN",
    shortLabel: "Tăng trưởng & CL",
    categories: ["GROWTH", "FORENSIC"],
  },
];

export interface RadarPillarScore {
  readonly id: RadarPillarId;
  readonly label: string;
  readonly shortLabel: string;
  readonly score: number | null;
  readonly quintile: RadarQuintile | null;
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

const CHART_HEIGHT = 244;
const FALLBACK_WIDTH = 310;
const RING_STEPS = [25, 50, 75, 100] as const;

export function getRadarQuintile(score: number | null | undefined): RadarQuintile | null {
  if (typeof score !== "number" || !Number.isFinite(score)) return null;
  const clamped = Math.max(0, Math.min(100, score));
  if (clamped >= 80) return 5;
  if (clamped >= 60) return 4;
  if (clamped >= 40) return 3;
  if (clamped >= 20) return 2;
  return 1;
}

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
    const catSet = new Set(pillar.categories);
    const scores: number[] = [];
    for (const item of items) {
      if (!catSet.has(item.category)) continue;
      const norm = normalizeRadarPercentile(item.percentile_rank, item.direction);
      if (norm !== null && Number.isFinite(norm)) {
        scores.push(norm);
      }
    }

    if (scores.length === 0) {
      return {
        id: pillar.id,
        label: pillar.label,
        shortLabel: pillar.shortLabel,
        score: null,
        quintile: null,
        metricCount: 0,
      };
    }

    const avg = scores.reduce((sum, v) => sum + v, 0) / scores.length;
    const rounded = Number.isFinite(avg)
      ? Math.max(0, Math.min(100, Number(avg.toFixed(1))))
      : null;
    return {
      id: pillar.id,
      label: pillar.label,
      shortLabel: pillar.shortLabel,
      score: rounded,
      quintile: getRadarQuintile(rounded),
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

function splitVertexLabel(shortLabel: string): readonly string[] {
  const ampIdx = shortLabel.indexOf(" & ");
  if (ampIdx > 0) {
    return [shortLabel.slice(0, ampIdx), shortLabel.slice(ampIdx + 1)];
  }
  return [shortLabel];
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
    [
      colors.brand.accentInk,
      colors.market.up,
      colors.quintile.q2,
      colors.risk.high,
      colors.risk.mid,
    ],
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

  const singleInsight = useMemo(() => {
    if (activeSeries.length !== 1) return null;
    const primary = activeSeries[0];
    if (!primary) return null;
    const valid = pillars
      .map((pillar, idx) => ({
        pillar,
        score: primary.clampedValues[idx] ?? null,
      }))
      .filter(
        (entry): entry is { readonly pillar: RadarPillarDef; readonly score: number } =>
          entry.score !== null,
      )
      .sort((a, b) => b.score - a.score);

    if (valid.length === 0) return null;
    const best = valid[0];
    const worst = valid[valid.length - 1];
    if (best && worst && best.pillar.id !== worst.pillar.id) {
      return `Mạnh nhất: ${best.pillar.shortLabel} (${formatIntegerVi(best.score)}/100) · Yếu nhất: ${worst.pillar.shortLabel} (${formatIntegerVi(worst.score)}/100)`;
    }
    return `Điểm sức khỏe ${primary.label}: ${formatIntegerVi(best?.score)}/100`;
  }, [activeSeries, pillars]);

  const safeWidth =
    Number.isFinite(canvasWidth) && canvasWidth > 0 ? canvasWidth : FALLBACK_WIDTH;
  const cx = Number((safeWidth / 2).toFixed(2));
  const cy = Number((CHART_HEIGHT / 2 + 4).toFixed(2));
  const maxRadius = Math.max(46, Math.min(safeWidth * 0.25, CHART_HEIGHT * 0.31));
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

  const resolveQuintileBadgeStyle = (q: RadarQuintile | null) => {
    if (q === 1) {
      return { bg: colors.risk.highSoft, fg: colors.risk.high };
    }
    if (q === 2) {
      return { bg: colors.risk.midSoft, fg: colors.risk.mid };
    }
    if (q === 4 || q === 5) {
      return { bg: colors.risk.lowSoft, fg: colors.risk.low };
    }
    return { bg: colors.surface.surfaceMuted, fg: colors.ink.muted };
  };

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
      {singleInsight ? (
        <Text
          testID={`${testID}-insight`}
          style={[
            TABULAR_NUMS_STYLE,
            {
              color: colors.ink.muted,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.caption.fontSize,
              lineHeight: typography.scale.caption.lineHeight,
            },
          ]}
        >
          {singleInsight}
        </Text>
      ) : null}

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
            const labelRadius = maxRadius + 16;
            const angle = -Math.PI / 2 + (idx * 2 * Math.PI) / Math.max(1, axisCount);
            const rawLx = cx + labelRadius * Math.cos(angle);
            const rawLy = cy + labelRadius * Math.sin(angle);
            const lx = Number.isFinite(rawLx) ? Number(rawLx.toFixed(2)) : cx;
            const ly = Number.isFinite(rawLy) ? Number(rawLy.toFixed(2)) : cy;
            const cos = Math.cos(angle);
            const textAnchor =
              Math.abs(cos) < 0.2 ? "middle" : cos > 0 ? "start" : "end";
            const baseDy = idx === 0 ? -4 : Math.sin(angle) > 0.4 ? 8 : 1;
            const lines = splitVertexLabel(pillar.shortLabel);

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
                  y={ly + baseDy}
                  fill={colors.ink.muted}
                  fontSize={10}
                  fontWeight="600"
                  textAnchor={textAnchor}
                >
                  {lines.length === 1 ? (
                    lines[0]
                  ) : (
                    <>
                      <TSpan x={lx} dy={0}>
                        {lines[0]}
                      </TSpan>
                      <TSpan x={lx} dy={12}>
                        {lines[1]}
                      </TSpan>
                    </>
                  )}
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
        <View
          testID={`${testID}-quintiles`}
          style={[
            styles.pillarGroup,
            {
              backgroundColor: colors.surface.surfaceMuted,
              borderRadius: radius.md,
            },
          ]}
        >
          {pillars.map((p, idx) => {
            const val = activeSeries[0]?.clampedValues[idx] ?? null;
            const quintile = getRadarQuintile(val);
            const qColors = resolveQuintileBadgeStyle(quintile);
            const isLast = idx === pillars.length - 1;
            return (
              <View
                key={p.id}
                testID={`${testID}-pillar-${p.id}`}
                style={[
                  styles.pillarRow,
                  {
                    paddingHorizontal: spacing["2_5"],
                    paddingVertical: spacing["1_5"],
                    borderBottomColor: colors.border.default,
                    borderBottomWidth: isLast ? 0 : StyleSheet.hairlineWidth,
                  },
                ]}
              >
                <Text
                  maxFontSizeMultiplier={1.5}
                  style={{
                    color: colors.ink.primary,
                    fontFamily: typography.fontFamily.sansPrimary,
                    fontSize: typography.scale.caption.fontSize,
                    fontWeight: "500",
                    flex: 1,
                    minWidth: 0,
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
                      minWidth: 44,
                      textAlign: "right",
                    },
                  ]}
                >
                  {val !== null ? `${formatIntegerVi(val)}/100` : "—"}
                </Text>
                <View
                  style={[
                    styles.quintileBadge,
                    {
                      backgroundColor: qColors.bg,
                      borderRadius: radius.pill,
                      paddingHorizontal: spacing[2],
                      paddingVertical: 2,
                    },
                  ]}
                >
                  <Text
                    maxFontSizeMultiplier={1.4}
                    style={[
                      TABULAR_NUMS_STYLE,
                      {
                        color: qColors.fg,
                        fontFamily: typography.fontFamily.sansPrimary,
                        fontSize: typography.scale.caption.fontSize,
                        fontWeight: "700",
                      },
                    ]}
                  >
                    {quintile ? `Mức ${quintile}/5` : "—"}
                  </Text>
                </View>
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
  pillarGroup: {
    borderCurve: "continuous",
    overflow: "hidden",
  },
  pillarRow: {
    flexDirection: "row",
    alignItems: "center",
    gap: 8,
  },
  quintileBadge: {
    minWidth: 56,
    alignItems: "center",
    borderCurve: "continuous",
  },
});
