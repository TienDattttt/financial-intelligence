import React, { useMemo, useState } from "react";
import { Pressable, StyleSheet, Text, View, useWindowDimensions, type LayoutChangeEvent } from "react-native";
import Svg, { Line, Rect, Text as SvgText } from "react-native-svg";

import { useTheme } from "@/theme/theme-context";
import { TABULAR_NUMS_STYLE } from "@/utils/format-vn";
import { triggerFilterToggleHaptic } from "@/utils/haptics";

export interface StatementTrendBarPoint {
  readonly key: string;
  readonly label: string;
  readonly value: number | null;
  readonly formattedValue: string;
  readonly isTaxonomyBoundary?: boolean;
}

export interface StatementTrendBarSvgProps {
  readonly points: readonly StatementTrendBarPoint[];
  readonly unitLabel?: string;
  readonly testID?: string;
}

const CHART_HEIGHT = 128;
const PAD_TOP = 12;
const PAD_BOTTOM = 22;
const PAD_X = 6;

export function StatementTrendBarSvg({
  points,
  unitLabel,
  testID = "s09-statement-trend-bar",
}: StatementTrendBarSvgProps): React.ReactElement | null {
  const { width: windowWidth } = useWindowDimensions();
  const { colors, radius, spacing, typography } = useTheme();
  const [selectedIdx, setSelectedIdx] = useState<number | null>(null);
  const [measuredWidth, setMeasuredWidth] = useState<number>(Math.max(220, Math.min(380, Math.floor(windowWidth - 64))));

  const visiblePoints = useMemo(() => points.slice(-12), [points]);
  const hasNumeric = useMemo(
    () => visiblePoints.some((p) => typeof p.value === "number" && Number.isFinite(p.value)),
    [visiblePoints],
  );

  const handleLayout = (event: LayoutChangeEvent) => {
    const nextW = Math.floor(event.nativeEvent.layout.width);
    if (nextW > 0 && Math.abs(nextW - measuredWidth) >= 2) setMeasuredWidth(nextW);
  };

  const activeIdx = selectedIdx !== null && selectedIdx >= 0 && selectedIdx < visiblePoints.length ? selectedIdx : visiblePoints.length - 1;
  const activePoint = visiblePoints[activeIdx] ?? null;
  const chartWidth = Math.max(180, Number.isFinite(measuredWidth) ? measuredWidth : 280);
  const plotW = Math.max(80, chartWidth - PAD_X * 2);
  const plotH = CHART_HEIGHT - PAD_TOP - PAD_BOTTOM;

  const geometry = useMemo(() => {
    if (!hasNumeric || visiblePoints.length === 0) return null;
    const finiteVals = visiblePoints.map((p) => p.value).filter((v): v is number => typeof v === "number" && Number.isFinite(v));
    let minV = Math.min(0, ...finiteVals);
    let maxV = Math.max(0, ...finiteVals);
    if (maxV - minV < 1e-6) maxV += 1;
    const pad = (maxV - minV) * 0.1;
    const dMin = minV < 0 ? minV - pad : 0;
    const dMax = maxV > 0 ? maxV + pad : 0;
    const span = Math.max(1e-6, dMax - dMin);
    const slotW = plotW / visiblePoints.length;
    const barW = Math.max(8, Math.min(24, slotW * 0.62));
    const toY = (v: number) => Number((PAD_TOP + (1 - (v - dMin) / span) * plotH).toFixed(2));
    const zeroY = toY(0);

    const bars = visiblePoints.map((pt, idx) => {
      const cx = Number((PAD_X + idx * slotW + slotW / 2).toFixed(2));
      const valid = typeof pt.value === "number" && Number.isFinite(pt.value);
      const valY = valid ? toY(pt.value as number) : zeroY;
      return {
        cx,
        topY: Math.min(valY, zeroY),
        h: valid ? Math.max(2.5, Math.abs(zeroY - valY)) : 0,
        isNegative: valid && (pt.value as number) < 0,
        pt,
      };
    });
    return { bars, slotW, barW, zeroY };
  }, [hasNumeric, plotH, plotW, visiblePoints]);

  if (!hasNumeric || !geometry || !activePoint) return null;
  const labelStep = visiblePoints.length > 6 ? 2 : 1;

  return (
    <View
      testID={testID}
      style={[
        styles.container,
        { backgroundColor: colors.surface.surfaceMuted, borderColor: colors.border.default, borderRadius: radius.md, padding: spacing["2_5"], gap: spacing["1_5"] },
      ]}
    >
      <View style={[styles.hudRow, { gap: spacing[2] }]}>
        <Text style={{ color: colors.ink.muted, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.caption.fontSize, fontWeight: "600" }}>
          {`Xu hướng ${visiblePoints.length} kỳ · ${activePoint.label}${unitLabel ? ` (${unitLabel})` : ""}`}
        </Text>
        <Text
          selectable
          style={[
            TABULAR_NUMS_STYLE,
            {
              color: typeof activePoint.value === "number" && activePoint.value < 0 ? colors.risk.high : colors.brand.accentInk,
              fontFamily: typography.fontFamily.monoPrimary,
              fontSize: typography.scale.caption.fontSize,
              fontWeight: "700",
            },
          ]}
        >
          {activePoint.formattedValue}
        </Text>
      </View>

      <View
        onLayout={handleLayout}
        accessible
        accessibilityRole="image"
        accessibilityLabel={`Biểu đồ cột xu hướng ${visiblePoints.length} kỳ: ${activePoint.label} đạt ${activePoint.formattedValue}.`}
        style={styles.canvasWrap}
      >
        <Svg testID={`${testID}-svg`} width={chartWidth} height={CHART_HEIGHT} viewBox={`0 0 ${chartWidth} ${CHART_HEIGHT}`}>
          <Line x1={PAD_X} y1={geometry.zeroY} x2={PAD_X + plotW} y2={geometry.zeroY} stroke={colors.border.strong} strokeWidth={1.1} />

          {geometry.bars.map((bar, idx) => {
            const isActive = idx === activeIdx;
            const barColor = bar.isNegative ? colors.risk.high : colors.brand.accentInk;
            return (
              <React.Fragment key={bar.pt.key}>
                {bar.pt.isTaxonomyBoundary ? (
                  <Line x1={Number((PAD_X + idx * geometry.slotW).toFixed(2))} y1={PAD_TOP} x2={Number((PAD_X + idx * geometry.slotW).toFixed(2))} y2={CHART_HEIGHT - PAD_BOTTOM} stroke={colors.risk.mid} strokeWidth={1.4} strokeDasharray="3 2" />
                ) : null}
                {bar.h > 0 ? (
                  <Rect testID={`${testID}-bar-${idx}`} x={Number((bar.cx - geometry.barW / 2).toFixed(2))} y={Number(bar.topY.toFixed(2))} width={Number(geometry.barW.toFixed(2))} height={Number(bar.h.toFixed(2))} rx={2.5} ry={2.5} fill={barColor} fillOpacity={isActive ? 1 : 0.65} />
                ) : null}
                {idx % labelStep === 0 || idx === visiblePoints.length - 1 ? (
                  <SvgText x={bar.cx} y={CHART_HEIGHT - 5} fill={isActive ? colors.ink.primary : colors.ink.subtle} fontSize={8.5} fontWeight={isActive ? "700" : "500"} textAnchor="middle">
                    {bar.pt.label}
                  </SvgText>
                ) : null}
              </React.Fragment>
            );
          })}
        </Svg>

        <View style={[styles.touchOverlay, { left: PAD_X, width: plotW, height: CHART_HEIGHT }]}>
          {visiblePoints.map((pt, idx) => (
            <Pressable
              key={pt.key}
              testID={`${testID}-col-${idx}`}
              onPress={() => {
                void triggerFilterToggleHaptic();
                setSelectedIdx(idx);
              }}
              accessibilityRole="button"
              accessibilityLabel={`Xem giá trị kỳ ${pt.label}: ${pt.formattedValue}`}
              style={styles.touchSlice}
            />
          ))}
        </View>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  container: { borderWidth: 1, borderCurve: "continuous" },
  hudRow: { flexDirection: "row", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap" },
  canvasWrap: { width: "100%", position: "relative", overflow: "hidden" },
  touchOverlay: { position: "absolute", top: 0, flexDirection: "row" },
  touchSlice: { flex: 1, height: "100%" },
});
