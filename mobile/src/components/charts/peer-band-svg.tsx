import React, { useMemo, useState } from "react";
import { StyleSheet, Text, View, type LayoutChangeEvent } from "react-native";
import Svg, { Circle, Line, Rect } from "react-native-svg";

import { formatNegativeEquityLabel } from "@/compliance/legal";
import { useTheme } from "@/theme/theme-context";
import { formatRatioByTypeVi } from "@/utils/format-vn";

export interface PeerBandSvgProps {
  readonly metricLabel: string;
  readonly companyValue?: number | null;
  readonly peerP25?: number | null;
  readonly peerMedian?: number | null;
  readonly peerP75?: number | null;
  readonly formatType?: string | null;
  readonly direction?: "HIGHER_IS_BETTER" | "LOWER_IS_BETTER" | "NEUTRAL";
  readonly percentileRank?: number | null;
  readonly negativeEquityFlag?: string | null;
  readonly width?: number;
  readonly testID?: string;
}

const BAND_HEIGHT = 22;
const PAD_X = 8;
const FALLBACK_WIDTH = 260;

function toFiniteOrNull(v: number | null | undefined): number | null {
  return typeof v === "number" && Number.isFinite(v) ? v : null;
}

export function PeerBandSvg({
  metricLabel,
  companyValue,
  peerP25,
  peerMedian,
  peerP75,
  formatType = "NUMBER",
  direction = "NEUTRAL",
  percentileRank,
  negativeEquityFlag,
  width: explicitWidth,
  testID = "peer-band",
}: PeerBandSvgProps): React.ReactElement {
  const { colors, radius, typography } = useTheme();
  const hasExplicitWidth =
    typeof explicitWidth === "number" &&
    Number.isFinite(explicitWidth) &&
    explicitWidth > PAD_X * 2;
  const [canvasWidth, setCanvasWidth] = useState<number>(FALLBACK_WIDTH);

  const handleLayout = (event: LayoutChangeEvent) => {
    const nextW = Math.floor(event.nativeEvent.layout.width);
    if (nextW > 0 && Math.abs(nextW - canvasWidth) >= 2) {
      setCanvasWidth(nextW);
    }
  };

  const negEquityLabel = formatNegativeEquityLabel(negativeEquityFlag);
  const safeCompany = negEquityLabel ? null : toFiniteOrNull(companyValue);
  const safeP25 = toFiniteOrNull(peerP25);
  const safeMedian = toFiniteOrNull(peerMedian);
  const safeP75 = toFiniteOrNull(peerP75);

  const finitePoints = useMemo(() => {
    const vals: number[] = [];
    if (safeCompany !== null) vals.push(safeCompany);
    if (safeP25 !== null) vals.push(safeP25);
    if (safeMedian !== null) vals.push(safeMedian);
    if (safeP75 !== null) vals.push(safeP75);
    return vals;
  }, [safeCompany, safeMedian, safeP25, safeP75]);

  const hasPeerBounds = safeP25 !== null || safeMedian !== null || safeP75 !== null;

  const dotColor = useMemo(() => {
    const p = toFiniteOrNull(percentileRank);
    if (p === null || direction === "NEUTRAL") return colors.brand.accentInk;
    const goodScore = direction === "LOWER_IS_BETTER" ? 100 - p : p;
    if (goodScore >= 65) return colors.risk.low;
    if (goodScore >= 35) return colors.risk.mid;
    return colors.risk.high;
  }, [colors.brand.accentInk, colors.risk.high, colors.risk.low, colors.risk.mid, direction, percentileRank]);

  const resolvedWidth = hasExplicitWidth ? Math.floor(explicitWidth) : canvasWidth;
  const safeWidth =
    Number.isFinite(resolvedWidth) && resolvedWidth > PAD_X * 2 ? resolvedWidth : FALLBACK_WIDTH;
  const usableWidth = Math.max(40, safeWidth - PAD_X * 2);

  const positions = useMemo(() => {
    if (finitePoints.length === 0) {
      return { p25X: null, medianX: null, p75X: null, companyX: null };
    }
    const rawMin = Math.min(...finitePoints);
    const rawMax = Math.max(...finitePoints);
    const rawSpan = rawMax - rawMin;
    const isDegenerate = !Number.isFinite(rawSpan) || rawSpan <= 1e-9;
    const pad = isDegenerate ? Math.max(Math.abs(rawMin) * 0.25, 1) : rawSpan * 0.14;
    const min = rawMin - pad;
    const max = rawMax + pad;
    const safeSpan = max - min;

    const toX = (val: number | null): number | null => {
      if (val === null || !Number.isFinite(val) || !Number.isFinite(safeSpan) || safeSpan <= 0) {
        return null;
      }
      const ratio = (val - min) / safeSpan;
      if (!Number.isFinite(ratio)) return null;
      const clamped = Math.max(0, Math.min(1, ratio));
      const x = PAD_X + clamped * usableWidth;
      return Number.isFinite(x) ? Number(x.toFixed(2)) : null;
    };

    return {
      p25X: toX(safeP25),
      medianX: toX(safeMedian),
      p75X: toX(safeP75),
      companyX: toX(safeCompany),
    };
  }, [finitePoints, safeCompany, safeMedian, safeP25, safeP75, usableWidth]);

  const accessibilityLabel = useMemo(() => {
    const companyText = negEquityLabel ?? formatRatioByTypeVi(safeCompany, formatType);
    const p25Text = formatRatioByTypeVi(safeP25, formatType);
    const medText = formatRatioByTypeVi(safeMedian, formatType);
    const p75Text = formatRatioByTypeVi(safeP75, formatType);
    return `Dải phân bố ngành ${metricLabel}: doanh nghiệp ${companyText}, P25 ${p25Text}, trung vị ${medText}, P75 ${p75Text}.`;
  }, [formatType, metricLabel, negEquityLabel, safeCompany, safeMedian, safeP25, safeP75]);

  if (!hasPeerBounds && safeCompany === null) {
    return (
      <View
        testID={`${testID}-empty`}
        accessible
        accessibilityRole="text"
        accessibilityLabel={accessibilityLabel}
        style={[
          styles.emptyRow,
          {
            backgroundColor: colors.surface.surface,
            borderRadius: radius.sm,
          },
        ]}
      >
        <Text
          maxFontSizeMultiplier={1.5}
          style={{
            color: colors.ink.subtle,
            fontFamily: typography.fontFamily.sansPrimary,
            fontSize: typography.scale.caption.fontSize,
          }}
        >
          Chưa đủ phân bố ngành
        </Text>
      </View>
    );
  }

  const iqrStart =
    positions.p25X !== null && positions.p75X !== null
      ? Math.min(positions.p25X, positions.p75X)
      : null;
  const iqrWidth =
    positions.p25X !== null && positions.p75X !== null
      ? Math.max(4, Math.abs(positions.p75X - positions.p25X))
      : null;

  return (
    <View
      testID={`${testID}-chart`}
      accessible
      accessibilityRole="image"
      accessibilityLabel={accessibilityLabel}
      onLayout={hasExplicitWidth ? undefined : handleLayout}
      style={styles.trackWrap}
    >
      <Svg
        testID={`${testID}-svg`}
        width={safeWidth}
        height={BAND_HEIGHT}
        viewBox={`0 0 ${safeWidth} ${BAND_HEIGHT}`}
      >
        <Line
          x1={PAD_X}
          y1={BAND_HEIGHT / 2}
          x2={safeWidth - PAD_X}
          y2={BAND_HEIGHT / 2}
          stroke={colors.border.default}
          strokeWidth={3}
          strokeLinecap="round"
        />

        {iqrStart !== null && iqrWidth !== null ? (
          <Rect
            testID={`${testID}-iqr`}
            x={iqrStart}
            y={BAND_HEIGHT / 2 - 4}
            width={iqrWidth}
            height={8}
            rx={4}
            ry={4}
            fill={colors.brand.accentSoft}
            stroke={colors.border.strong}
            strokeWidth={1}
          />
        ) : null}

        {positions.medianX !== null ? (
          <Line
            testID={`${testID}-median`}
            x1={positions.medianX}
            y1={4}
            x2={positions.medianX}
            y2={BAND_HEIGHT - 4}
            stroke={colors.ink.subtle}
            strokeWidth={2}
            strokeLinecap="round"
          />
        ) : null}

        {positions.companyX !== null ? (
          <Circle
            testID={`${testID}-company-dot`}
            cx={positions.companyX}
            cy={BAND_HEIGHT / 2}
            r={5}
            fill={dotColor}
            stroke={colors.surface.surface}
            strokeWidth={1.5}
          />
        ) : null}
      </Svg>
    </View>
  );
}

const styles = StyleSheet.create({
  trackWrap: {
    width: "100%",
    overflow: "hidden",
  },
  emptyRow: {
    paddingVertical: 4,
  },
});
