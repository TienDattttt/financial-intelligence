import React, { useMemo, useState } from "react";
import { StyleSheet, Text, View, type LayoutChangeEvent } from "react-native";
import Svg, { Circle, Line, Path, Polyline } from "react-native-svg";

import { useTheme } from "@/theme/theme-context";

export type SparklineTone =
  | "brand"
  | "up"
  | "down"
  | "neutral"
  | "low"
  | "mid"
  | "high";

export interface SparklinePoint {
  readonly label?: string | null;
  readonly value: number | null | undefined;
}

export interface SparklineSvgProps {
  readonly points: readonly (number | null | undefined | SparklinePoint)[];
  readonly width?: number;
  readonly height?: number;
  readonly tone?: SparklineTone;
  readonly strokeWidth?: number;
  readonly showArea?: boolean;
  readonly showEndDot?: boolean;
  readonly accessibilityLabel: string;
  readonly emptyLabel?: string;
  readonly testID?: string;
}

interface CleanPoint {
  readonly value: number;
  readonly label: string | null;
}

const DEFAULT_WIDTH = 140;
const DEFAULT_HEIGHT = 40;
const PAD_X = 4;
const PAD_Y = 5;

function extractCleanPoints(
  rawPoints: readonly (number | null | undefined | SparklinePoint)[],
): CleanPoint[] {
  const result: CleanPoint[] = [];
  for (const item of rawPoints) {
    if (typeof item === "number") {
      if (Number.isFinite(item)) {
        result.push({ value: item, label: null });
      }
      continue;
    }
    if (item && typeof item === "object") {
      const val = item.value;
      if (typeof val === "number" && Number.isFinite(val)) {
        result.push({ value: val, label: item.label ?? null });
      }
    }
  }
  return result;
}

export function SparklineSvg({
  points,
  width,
  height = DEFAULT_HEIGHT,
  tone = "brand",
  strokeWidth = 2,
  showArea = true,
  showEndDot = true,
  accessibilityLabel,
  emptyLabel = "Chưa đủ điểm dữ liệu xu hướng",
  testID,
}: SparklineSvgProps): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const [measuredWidth, setMeasuredWidth] = useState<number>(width ?? DEFAULT_WIDTH);

  const resolvedWidth =
    typeof width === "number" && Number.isFinite(width) && width > 0
      ? width
      : Math.max(80, measuredWidth);
  const resolvedHeight =
    typeof height === "number" && Number.isFinite(height) && height > 12
      ? height
      : DEFAULT_HEIGHT;

  const handleLayout = (event: LayoutChangeEvent) => {
    if (typeof width === "number" && width > 0) return;
    const nextW = Math.floor(event.nativeEvent.layout.width);
    if (nextW > 0 && Math.abs(nextW - measuredWidth) >= 2) {
      setMeasuredWidth(nextW);
    }
  };

  const strokeColor = useMemo(() => {
    switch (tone) {
      case "up":
        return colors.market.up;
      case "down":
        return colors.market.down;
      case "low":
        return colors.risk.low;
      case "mid":
        return colors.risk.mid;
      case "high":
        return colors.risk.high;
      case "neutral":
        return colors.ink.muted;
      case "brand":
      default:
        return colors.brand.accentInk;
    }
  }, [colors, tone]);

  const cleanPoints = useMemo(() => extractCleanPoints(points), [points]);
  const safeA11yLabel =
    accessibilityLabel.trim().length > 0
      ? accessibilityLabel.trim()
      : "Biểu đồ xu hướng chỉ số định lượng";

  const geometry = useMemo(() => {
    if (cleanPoints.length === 0) {
      return null;
    }
    const usableW = Math.max(12, resolvedWidth - PAD_X * 2);
    const usableH = Math.max(8, resolvedHeight - PAD_Y * 2);
    const midY = Number((resolvedHeight / 2).toFixed(2));

    if (cleanPoints.length === 1) {
      const cx = Number((resolvedWidth / 2).toFixed(2));
      return {
        kind: "single" as const,
        cx,
        cy: midY,
      };
    }

    const values = cleanPoints.map((pt) => pt.value);
    const minVal = Math.min(...values);
    const maxVal = Math.max(...values);
    const span = maxVal - minVal;
    const denom = cleanPoints.length - 1;

    const coords = cleanPoints.map((pt, idx) => {
      const x = Number((PAD_X + (idx / denom) * usableW).toFixed(2));
      const y =
        span === 0
          ? midY
          : Number((PAD_Y + (1 - (pt.value - minVal) / span) * usableH).toFixed(2));
      return { x, y };
    });

    const polylinePoints = coords.map((pt) => `${pt.x},${pt.y}`).join(" ");
    const first = coords[0];
    const last = coords[coords.length - 1];
    const bottomY = Number((resolvedHeight - PAD_Y).toFixed(2));
    const areaPath =
      `M ${first.x} ${bottomY} ` +
      coords.map((pt) => `L ${pt.x} ${pt.y}`).join(" ") +
      ` L ${last.x} ${bottomY} Z`;

    return {
      kind: "series" as const,
      polylinePoints,
      areaPath,
      lastX: last.x,
      lastY: last.y,
    };
  }, [cleanPoints, resolvedHeight, resolvedWidth]);

  if (!geometry) {
    return (
      <View
        testID={testID ?? "sparkline"}
        accessible
        accessibilityRole="image"
        accessibilityLabel={safeA11yLabel}
        onLayout={handleLayout}
        style={[
          styles.emptyContainer,
          {
            height: resolvedHeight,
            backgroundColor: colors.surface.surfaceMuted,
            borderColor: colors.border.default,
            borderRadius: radius.sm,
            paddingHorizontal: spacing[2],
          },
        ]}
      >
        <Text
          testID={testID ? `${testID}-empty` : "sparkline-empty"}
          numberOfLines={1}
          style={{
            color: colors.ink.subtle,
            fontFamily: typography.fontFamily.sansPrimary,
            fontSize: typography.scale.caption.fontSize,
          }}
        >
          {emptyLabel}
        </Text>
      </View>
    );
  }

  return (
    <View
      testID={testID ?? "sparkline"}
      accessible
      accessibilityRole="image"
      accessibilityLabel={safeA11yLabel}
      onLayout={handleLayout}
      style={[styles.canvasWrap, { width: width ?? "100%", height: resolvedHeight }]}
    >
      <Svg
        testID={testID ? `${testID}-svg` : "sparkline-svg"}
        width={resolvedWidth}
        height={resolvedHeight}
        viewBox={`0 0 ${resolvedWidth} ${resolvedHeight}`}
      >
        {geometry.kind === "single" ? (
          <>
            <Line
              x1={PAD_X}
              y1={geometry.cy}
              x2={resolvedWidth - PAD_X}
              y2={geometry.cy}
              stroke={colors.border.chartSplitLine}
              strokeWidth={1}
              strokeDasharray="3 3"
            />
            <Circle cx={geometry.cx} cy={geometry.cy} r={3.5} fill={strokeColor} />
          </>
        ) : (
          <>
            <Line
              x1={PAD_X}
              y1={resolvedHeight - PAD_Y}
              x2={resolvedWidth - PAD_X}
              y2={resolvedHeight - PAD_Y}
              stroke={colors.border.chartSplitLine}
              strokeWidth={1}
            />
            {showArea ? (
              <Path d={geometry.areaPath} fill={strokeColor} fillOpacity={0.14} />
            ) : null}
            <Polyline
              points={geometry.polylinePoints}
              fill="none"
              stroke={strokeColor}
              strokeWidth={strokeWidth}
              strokeLinecap="round"
              strokeLinejoin="round"
            />
            {showEndDot ? (
              <Circle
                cx={geometry.lastX}
                cy={geometry.lastY}
                r={3}
                fill={strokeColor}
                stroke={colors.surface.surface}
                strokeWidth={1.2}
              />
            ) : null}
          </>
        )}
      </Svg>
    </View>
  );
}

const styles = StyleSheet.create({
  canvasWrap: {
    overflow: "hidden",
    justifyContent: "center",
  },
  emptyContainer: {
    borderWidth: 1,
    borderCurve: "continuous",
    alignItems: "center",
    justifyContent: "center",
  },
});
