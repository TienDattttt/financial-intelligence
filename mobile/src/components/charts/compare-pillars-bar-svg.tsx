import React, { useMemo, useState } from "react";
import { StyleSheet, Text, View, type LayoutChangeEvent } from "react-native";
import Svg, { Line, Rect, Text as SvgText } from "react-native-svg";

import type { BenchmarkSummaryItem } from "@/api/queries/company";
import { normalizeRadarPercentile } from "@/components/charts/pentagon-radar-svg";
import { useTheme } from "@/theme/theme-context";
import { formatIntegerVi } from "@/utils/format-vn";

export type ComparePillarId =
  | "PROFITABILITY"
  | "LIQUIDITY"
  | "LEVERAGE"
  | "EFFICIENCY_CF"
  | "GROWTH_QUALITY";

export interface ComparePillarDef {
  readonly id: ComparePillarId;
  readonly label: string;
  readonly shortLabel: string;
  readonly categories: readonly BenchmarkSummaryItem["category"][];
}

export const COMPARE_FIVE_PILLAR_DEFS: readonly ComparePillarDef[] = [
  { id: "PROFITABILITY", label: "Khả năng sinh lời", shortLabel: "Sinh lời", categories: ["PROFITABILITY"] },
  { id: "LIQUIDITY", label: "Thanh khoản", shortLabel: "Thanh khoản", categories: ["LIQUIDITY"] },
  { id: "LEVERAGE", label: "An toàn nợ", shortLabel: "An toàn nợ", categories: ["LEVERAGE"] },
  { id: "EFFICIENCY_CF", label: "Hiệu quả & Dòng tiền", shortLabel: "Hiệu quả & CF", categories: ["EFFICIENCY", "CASH_FLOW"] },
  { id: "GROWTH_QUALITY", label: "Tăng trưởng & Chất lượng LN", shortLabel: "Tăng trưởng & CL", categories: ["GROWTH", "FORENSIC"] },
];

export interface ComparePillarScore {
  readonly id: ComparePillarId;
  readonly shortLabel: string;
  readonly score: number | null;
}

export function computeCompareFivePillars(items: readonly BenchmarkSummaryItem[]): ComparePillarScore[] {
  return COMPARE_FIVE_PILLAR_DEFS.map((pillar) => {
    const catSet = new Set(pillar.categories);
    const vals: number[] = [];
    for (const item of items) {
      if (!catSet.has(item.category)) continue;
      const norm = normalizeRadarPercentile(item.percentile_rank, item.direction);
      if (norm !== null && Number.isFinite(norm)) vals.push(norm);
    }
    if (vals.length === 0) return { id: pillar.id, shortLabel: pillar.shortLabel, score: null };
    const avg = vals.reduce((acc, v) => acc + v, 0) / vals.length;
    return {
      id: pillar.id,
      shortLabel: pillar.shortLabel,
      score: Math.max(0, Math.min(100, Number(avg.toFixed(1)))),
    };
  });
}

export interface ComparePillarCompanyInput {
  readonly ticker: string;
  readonly items: readonly BenchmarkSummaryItem[];
  readonly color?: string;
}

export interface ComparePillarsBarSvgProps {
  readonly companies: readonly ComparePillarCompanyInput[];
  readonly seriesColors?: readonly string[];
  readonly emptyLabel?: string;
  readonly testID?: string;
}

const FALLBACK_WIDTH = 320;
const TOP_PAD = 18;
const BOTTOM_PAD = 14;
const LEFT_PAD = 4;
const SCORE_COL_WIDTH = 44;
const LABEL_HEADER_H = 15;
const BAR_H = 8;
const BAR_GAP = 4;
const GROUP_GAP = 12;

export function ComparePillarsBarSvg({
  companies,
  seriesColors,
  emptyLabel = "Chưa đủ dữ liệu phân vị ngành để đối chiếu 5 trụ cột.",
  testID = "s19-pillars-chart",
}: ComparePillarsBarSvgProps): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const [canvasWidth, setCanvasWidth] = useState<number>(FALLBACK_WIDTH);

  const handleLayout = (event: LayoutChangeEvent) => {
    const nextW = Math.floor(event.nativeEvent.layout.width);
    if (nextW > 100 && Math.abs(nextW - canvasWidth) >= 2) setCanvasWidth(nextW);
  };

  const palette = useMemo<readonly string[]>(
    () =>
      seriesColors && seriesColors.length > 0
        ? seriesColors
        : [colors.brand.accentInk, colors.market.up, colors.quintile.q2, colors.risk.high, colors.risk.mid],
    [colors, seriesColors],
  );

  const computed = useMemo(
    () =>
      companies.slice(0, 5).map((comp, idx) => ({
        ticker: comp.ticker,
        color: comp.color ?? palette[idx % palette.length],
        pillars: computeCompareFivePillars(comp.items),
      })),
    [companies, palette],
  );

  const hasAnyScore = useMemo(
    () => computed.some((c) => c.pillars.some((p) => p.score !== null)),
    [computed],
  );

  const accessibilityLabel = useMemo(() => {
    if (!hasAnyScore || computed.length === 0) {
      return `Biểu đồ 5 trụ cột sức khỏe tài chính: ${emptyLabel}`;
    }
    const summary = COMPARE_FIVE_PILLAR_DEFS.map((def, pIdx) => {
      const vals = computed
        .map((c) => {
          const s = c.pillars[pIdx]?.score;
          return `${c.ticker} ${s !== null && s !== undefined ? `${formatIntegerVi(s)}/100` : "chưa có"}`;
        })
        .join(", ");
      return `${def.shortLabel}: ${vals}`;
    }).join("; ");
    return `So sánh 5 trụ cột phân vị ngành (trung vị ngành 50): ${summary}.`;
  }, [computed, emptyLabel, hasAnyScore]);

  if (!hasAnyScore || computed.length === 0) {
    return (
      <View
        testID={`${testID}-empty`}
        accessible
        accessibilityRole="text"
        accessibilityLabel={accessibilityLabel}
        style={[
          styles.emptyBox,
          { backgroundColor: colors.surface.surfaceMuted, borderColor: colors.border.default, borderRadius: radius.md, padding: spacing[3] },
        ]}
      >
        <Text style={{ color: colors.ink.muted, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.bodyCompact.fontSize, textAlign: "center" }}>
          {emptyLabel}
        </Text>
      </View>
    );
  }

  const safeWidth = Number.isFinite(canvasWidth) && canvasWidth > 120 ? canvasWidth : FALLBACK_WIDTH;
  const trackLeft = LEFT_PAD;
  const trackWidth = Math.max(80, safeWidth - trackLeft - SCORE_COL_WIDTH - 6);
  const medianX = Number((trackLeft + trackWidth * 0.5).toFixed(2));
  const barsBlockH = computed.length * BAR_H + Math.max(0, computed.length - 1) * BAR_GAP;
  const groupH = LABEL_HEADER_H + barsBlockH + GROUP_GAP;
  const chartHeight = TOP_PAD + COMPARE_FIVE_PILLAR_DEFS.length * groupH - GROUP_GAP + BOTTOM_PAD;

  return (
    <View testID={testID} style={{ gap: spacing[2] }}>
      <View
        testID={`${testID}-chart`}
        accessible
        accessibilityRole="image"
        accessibilityLabel={accessibilityLabel}
        onLayout={handleLayout}
        style={styles.chartWrap}
      >
        <Svg testID={`${testID}-svg`} width={safeWidth} height={chartHeight} viewBox={`0 0 ${safeWidth} ${chartHeight}`}>
          <SvgText x={medianX} y={11} fill={colors.ink.subtle} fontSize={9.5} fontWeight="600" textAnchor="middle">
            Trung vị ngành 50
          </SvgText>
          <Line
            testID={`${testID}-median-line`}
            x1={medianX}
            y1={TOP_PAD - 2}
            x2={medianX}
            y2={chartHeight - BOTTOM_PAD + 2}
            stroke={colors.ink.subtle}
            strokeWidth={1.3}
            strokeDasharray="4 3"
          />

          {COMPARE_FIVE_PILLAR_DEFS.map((pillar, pIdx) => {
            const groupTop = TOP_PAD + pIdx * groupH;
            return (
              <React.Fragment key={pillar.id}>
                <SvgText x={trackLeft} y={groupTop + 10} fill={colors.ink.primary} fontSize={11} fontWeight="700" textAnchor="start">
                  {pillar.shortLabel}
                </SvgText>
                {computed.map((comp, cIdx) => {
                  const score = comp.pillars[pIdx]?.score ?? null;
                  const barY = groupTop + LABEL_HEADER_H + cIdx * (BAR_H + BAR_GAP);
                  const barW = score !== null ? Math.max(3, Number(((score / 100) * trackWidth).toFixed(2))) : 0;
                  return (
                    <React.Fragment key={`${pillar.id}-${comp.ticker}`}>
                      <Rect x={trackLeft} y={barY} width={trackWidth} height={BAR_H} rx={3} fill={colors.surface.surfaceMuted} />
                      {barW > 0 ? (
                        <Rect x={trackLeft} y={barY} width={Math.min(trackWidth, barW)} height={BAR_H} rx={3} fill={comp.color} />
                      ) : null}
                      <SvgText
                        x={safeWidth - 2}
                        y={barY + BAR_H - 0.5}
                        fill={score !== null ? colors.ink.primary : colors.ink.subtle}
                        fontSize={9.5}
                        fontWeight="700"
                        textAnchor="end"
                      >
                        {score !== null ? `${formatIntegerVi(score)}/100` : "—"}
                      </SvgText>
                    </React.Fragment>
                  );
                })}
              </React.Fragment>
            );
          })}
        </Svg>
      </View>

      <View style={[styles.legendRow, { gap: spacing[2] }]}>
        {computed.map((comp) => (
          <View key={comp.ticker} style={styles.legendItem}>
            <View style={[styles.swatch, { backgroundColor: comp.color, borderRadius: radius.sm }]} />
            <Text style={{ color: colors.ink.primary, fontFamily: typography.fontFamily.monoPrimary, fontSize: typography.scale.caption.fontSize, fontWeight: "700" }}>
              {comp.ticker}
            </Text>
          </View>
        ))}
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  chartWrap: { width: "100%", overflow: "hidden" },
  emptyBox: { borderWidth: 1, borderCurve: "continuous" },
  legendRow: { flexDirection: "row", flexWrap: "wrap", alignItems: "center", justifyContent: "center" },
  legendItem: { flexDirection: "row", alignItems: "center", gap: 5 },
  swatch: { width: 10, height: 10 },
});
