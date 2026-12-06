import React, { useMemo, useState } from "react";
import { StyleSheet, Text, View, type LayoutChangeEvent } from "react-native";
import Svg, { Line, Rect, Text as SvgText } from "react-native-svg";

import type { StressSectorSummaryItem } from "@/api/queries/pro-analytics";
import { sanitizeTextVi } from "@/compliance/legal";
import { useTheme } from "@/theme/theme-context";
import { TABULAR_NUMS_STYLE, formatIntegerVi, formatPercentVi } from "@/utils/format-vn";

export interface StressImpactSvgProps {
  readonly sectors: readonly StressSectorSummaryItem[];
  readonly pinnedSectorMap?: ReadonlyMap<string, StressSectorSummaryItem>;
  readonly maxSectors?: number;
  readonly emptyLabel?: string;
  readonly testID?: string;
}

const FALLBACK_WIDTH = 320;
const ROW_HEIGHT = 44;
const TOP_PAD = 8;
const BOTTOM_PAD = 18;
const LEFT_PAD = 4;
const RIGHT_PAD = 4;

function clampRatio01(value: number | null | undefined): number {
  if (typeof value !== "number" || !Number.isFinite(value)) {
    return 0;
  }
  return Math.max(0, Math.min(1, value));
}

function truncateLabel(raw: string, maxChars = 24): string {
  if (raw.length <= maxChars) return raw;
  return `${raw.slice(0, maxChars - 1)}…`;
}

export function StressImpactSvg({
  sectors,
  pinnedSectorMap,
  maxSectors = 6,
  emptyLabel = "Chưa có dữ liệu phân bổ dư nợ rủi ro theo ngành.",
  testID = "s20-stress-impact",
}: StressImpactSvgProps): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const [canvasWidth, setCanvasWidth] = useState<number>(FALLBACK_WIDTH);

  const handleLayout = (event: LayoutChangeEvent) => {
    const nextW = Math.floor(event.nativeEvent.layout.width);
    if (nextW > 0 && Math.abs(nextW - canvasWidth) >= 2) {
      setCanvasWidth(nextW);
    }
  };

  const rankedSectors = useMemo(() => {
    const valid = sectors.filter(
      (item) =>
        typeof item.stressed_debt_at_risk_pct === "number" &&
        Number.isFinite(item.stressed_debt_at_risk_pct) &&
        typeof item.baseline_debt_at_risk_pct === "number" &&
        Number.isFinite(item.baseline_debt_at_risk_pct),
    );
    return [...valid]
      .sort((a, b) => {
        const deltaB = b.stressed_debt_at_risk_pct - b.baseline_debt_at_risk_pct;
        const deltaA = a.stressed_debt_at_risk_pct - a.baseline_debt_at_risk_pct;
        if (Math.abs(deltaB - deltaA) > 1e-6) {
          return deltaB - deltaA;
        }
        return b.stressed_debt_at_risk_pct - a.stressed_debt_at_risk_pct;
      })
      .slice(0, Math.max(1, maxSectors));
  }, [maxSectors, sectors]);

  const safeWidth =
    Number.isFinite(canvasWidth) && canvasWidth > 120 ? canvasWidth : FALLBACK_WIDTH;
  const chartHeight = TOP_PAD + rankedSectors.length * ROW_HEIGHT + BOTTOM_PAD;
  const barTrackWidth = Math.max(60, safeWidth - LEFT_PAD - RIGHT_PAD);

  const maxObservedPct = useMemo(() => {
    let peak = 0.25;
    for (const item of rankedSectors) {
      peak = Math.max(
        peak,
        clampRatio01(item.baseline_debt_at_risk_pct),
        clampRatio01(item.stressed_debt_at_risk_pct),
      );
      const pinned = pinnedSectorMap?.get(item.icb_code_level2);
      if (pinned) {
        peak = Math.max(peak, clampRatio01(pinned.stressed_debt_at_risk_pct));
      }
    }
    return Math.min(1, Math.max(0.25, peak * 1.12));
  }, [pinnedSectorMap, rankedSectors]);

  const accessibilityLabel = useMemo(() => {
    if (rankedSectors.length === 0) {
      return `Biểu đồ tác động stress-test theo ngành: ${emptyLabel}`;
    }
    const summary = rankedSectors
      .map((s) => {
        const name = sanitizeTextVi(s.icb_name_level2, s.icb_code_level2);
        const base = formatPercentVi(s.baseline_debt_at_risk_pct, { decimals: 1 });
        const stressed = formatPercentVi(s.stressed_debt_at_risk_pct, { decimals: 1 });
        return `${name}: cơ sở ${base}, sau sốc ${stressed}`;
      })
      .join("; ");
    return `Biểu đồ tỷ trọng nợ rủi ro theo ngành (trước và sau cú sốc): ${summary}.`;
  }, [emptyLabel, rankedSectors]);

  if (rankedSectors.length === 0) {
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
          height={chartHeight}
          viewBox={`0 0 ${safeWidth} ${chartHeight}`}
        >
          {[0.25, 0.5, 0.75, 1].map((tick) => {
            const tickX = LEFT_PAD + tick * barTrackWidth;
            const safeX = Number.isFinite(tickX) ? Number(tickX.toFixed(2)) : LEFT_PAD;
            const pctValue = tick * maxObservedPct;
            return (
              <React.Fragment key={tick}>
                <Line
                  x1={safeX}
                  y1={TOP_PAD}
                  x2={safeX}
                  y2={chartHeight - BOTTOM_PAD}
                  stroke={colors.border.chartSplitLine}
                  strokeWidth={1}
                  strokeDasharray="3 3"
                />
                <SvgText
                  x={safeX}
                  y={chartHeight - 4}
                  fill={colors.ink.subtle}
                  fontSize={9.5}
                  textAnchor="end"
                >
                  {formatPercentVi(pctValue, { decimals: 0 })}
                </SvgText>
              </React.Fragment>
            );
          })}

          {rankedSectors.map((sector, idx) => {
            const rowTop = TOP_PAD + idx * ROW_HEIGHT;
            const sectorLabel = truncateLabel(
              sanitizeTextVi(sector.icb_name_level2, sector.icb_code_level2),
              26,
            );
            const basePct = clampRatio01(sector.baseline_debt_at_risk_pct);
            const stressedPct = clampRatio01(sector.stressed_debt_at_risk_pct);
            const baseW = Math.max(
              2,
              Number(((basePct / maxObservedPct) * barTrackWidth).toFixed(2)),
            );
            const stressedW = Math.max(
              2,
              Number(((stressedPct / maxObservedPct) * barTrackWidth).toFixed(2)),
            );

            const isWorse = stressedPct > basePct + 1e-4;
            const stressedColor = isWorse ? colors.risk.high : colors.risk.low;
            const pinned = pinnedSectorMap?.get(sector.icb_code_level2);
            const pinnedX = pinned
              ? Number(
                  (
                    LEFT_PAD +
                    (clampRatio01(pinned.stressed_debt_at_risk_pct) / maxObservedPct) *
                      barTrackWidth
                  ).toFixed(2),
                )
              : null;

            const deltaText = `${formatPercentVi(basePct, { decimals: 1 })} → ${formatPercentVi(
              stressedPct,
              { decimals: 1 },
            )}`;

            return (
              <React.Fragment key={sector.icb_code_level2 || String(idx)}>
                <SvgText
                  x={LEFT_PAD}
                  y={rowTop + 12}
                  fill={colors.ink.primary}
                  fontSize={11}
                  fontWeight="600"
                  textAnchor="start"
                >
                  {sectorLabel}
                </SvgText>
                <SvgText
                  x={safeWidth - RIGHT_PAD}
                  y={rowTop + 12}
                  fill={isWorse ? colors.risk.high : colors.ink.muted}
                  fontSize={10.5}
                  fontWeight="600"
                  textAnchor="end"
                >
                  {`${deltaText} (${formatIntegerVi(sector.newly_distressed_count)} mới)`}
                </SvgText>

                <Rect
                  x={LEFT_PAD}
                  y={rowTop + 17}
                  width={barTrackWidth}
                  height={16}
                  rx={4}
                  fill={colors.surface.surfaceMuted}
                />
                <Rect
                  x={LEFT_PAD}
                  y={rowTop + 18}
                  width={Number.isFinite(baseW) ? Math.min(barTrackWidth, baseW) : 2}
                  height={6}
                  rx={2.5}
                  fill={colors.brand.accentInk}
                />
                <Rect
                  x={LEFT_PAD}
                  y={rowTop + 26}
                  width={Number.isFinite(stressedW) ? Math.min(barTrackWidth, stressedW) : 2}
                  height={6}
                  rx={2.5}
                  fill={stressedColor}
                />
                {pinnedX !== null && Number.isFinite(pinnedX) ? (
                  <Line
                    x1={Math.min(LEFT_PAD + barTrackWidth, Math.max(LEFT_PAD, pinnedX))}
                    y1={rowTop + 15}
                    x2={Math.min(LEFT_PAD + barTrackWidth, Math.max(LEFT_PAD, pinnedX))}
                    y2={rowTop + 35}
                    stroke={colors.risk.mid}
                    strokeWidth={2}
                  />
                ) : null}
              </React.Fragment>
            );
          })}
        </Svg>
      </View>

      <View style={[styles.legendRow, { gap: spacing[3] }]}>
        <View style={[styles.legendItem, { gap: spacing[1] }]}>
          <View
            style={[
              styles.swatch,
              { backgroundColor: colors.brand.accentInk, borderRadius: radius.sm },
            ]}
          />
          <Text
            style={[
              TABULAR_NUMS_STYLE,
              {
                color: colors.ink.muted,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.caption.fontSize,
              },
            ]}
          >
            Nợ rủi ro cơ sở
          </Text>
        </View>
        <View style={[styles.legendItem, { gap: spacing[1] }]}>
          <View
            style={[
              styles.swatch,
              { backgroundColor: colors.risk.high, borderRadius: radius.sm },
            ]}
          />
          <Text
            style={[
              TABULAR_NUMS_STYLE,
              {
                color: colors.ink.muted,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.caption.fontSize,
              },
            ]}
          >
            Sau cú sốc
          </Text>
        </View>
        {pinnedSectorMap && pinnedSectorMap.size > 0 ? (
          <View style={[styles.legendItem, { gap: spacing[1] }]}>
            <View
              style={[
                styles.markerSwatch,
                { backgroundColor: colors.risk.mid },
              ]}
            />
            <Text
              style={[
                TABULAR_NUMS_STYLE,
                {
                  color: colors.risk.mid,
                  fontFamily: typography.fontFamily.sansPrimary,
                  fontSize: typography.scale.caption.fontSize,
                  fontWeight: "600",
                },
              ]}
            >
              Mốc Kịch bản A
            </Text>
          </View>
        ) : null}
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  chartWrap: {
    width: "100%",
    overflow: "hidden",
  },
  emptyBox: {
    borderWidth: 1,
    borderCurve: "continuous",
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
  swatch: {
    width: 10,
    height: 10,
  },
  markerSwatch: {
    width: 3,
    height: 12,
  },
});
