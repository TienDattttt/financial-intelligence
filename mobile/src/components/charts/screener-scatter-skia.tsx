import React, { useCallback, useMemo, useState } from "react";
import {
  Pressable,
  StyleSheet,
  Text,
  View,
  type GestureResponderEvent,
  type LayoutChangeEvent,
} from "react-native";
import { Canvas, Circle, Line, vec } from "@shopify/react-native-skia";

import { useTheme } from "@/theme/theme-context";
import { TABULAR_NUMS_STYLE, formatIntegerVi } from "@/utils/format-vn";
import { triggerFilterToggleHaptic } from "@/utils/haptics";
import {
  SCATTER_PLOT_HEIGHT,
  ScatterFooterLegendAndInspect,
  ScatterHeaderControls,
  buildDashedSegments,
  computeScatterPlotData,
  findNearestScatterPoint,
  type ScatterMetricKey,
  type ScreenerScatterSkiaProps,
} from "./screener-scatter-shared";

export type { ScreenerScatterSkiaProps };

export function ScreenerScatterSkia({
  items,
  onSelectTicker,
  testID,
}: ScreenerScatterSkiaProps): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const [xMetric, setXMetric] = useState<ScatterMetricKey>("altman_z_double_prime");
  const [userYMetric, setUserYMetric] = useState<ScatterMetricKey | null>(null);
  const [editingAxis, setEditingAxis] = useState<"x" | "y">("x");
  const [chartWidth, setChartWidth] = useState<number>(327);
  const [selectedTicker, setSelectedTicker] = useState<string | null>(null);

  const handleLayout = useCallback((event: LayoutChangeEvent) => {
    const nextW = Math.round(event.nativeEvent.layout.width);
    if (nextW > 120) {
      setChartWidth(nextW);
    }
  }, []);

  const grid = useMemo(
    () =>
      computeScatterPlotData(
        items,
        xMetric,
        chartWidth,
        SCATTER_PLOT_HEIGHT,
        colors,
        userYMetric,
      ),
    [chartWidth, colors, items, userYMetric, xMetric],
  );

  const activeYMetric = grid.yMetricMeta.key;

  const selectedPoint = useMemo(
    () =>
      selectedTicker
        ? grid.points.find((pt) => pt.item.ticker === selectedTicker) ?? null
        : null,
    [grid.points, selectedTicker],
  );

  const handleSwapAxes = useCallback(() => {
    const prevX = xMetric;
    const prevY = activeYMetric;
    setXMetric(prevY);
    setUserYMetric(prevX);
    setSelectedTicker(null);
  }, [activeYMetric, xMetric]);

  const handleCanvasPress = useCallback(
    (event: GestureResponderEvent) => {
      const { locationX, locationY } = event.nativeEvent;
      if (typeof locationX !== "number" || typeof locationY !== "number") {
        return;
      }
      const nearest = findNearestScatterPoint(grid.points, locationX, locationY);
      if (nearest) {
        void triggerFilterToggleHaptic();
        setSelectedTicker(nearest.item.ticker);
      } else {
        setSelectedTicker(null);
      }
    },
    [grid.points],
  );

  return (
    <View
      testID={testID ?? "screener-scatter-skia"}
      style={[
        styles.container,
        {
          backgroundColor: colors.surface.surface,
          borderColor: colors.border.default,
          borderRadius: radius.lg,
          padding: spacing.semantic.cardPadding,
          gap: spacing["2_5"],
        },
      ]}
    >
      <ScatterHeaderControls
        xMetric={xMetric}
        yMetric={activeYMetric}
        editingAxis={editingAxis}
        onChangeEditingAxis={setEditingAxis}
        onChangeXMetric={(next) => {
          setXMetric(next);
          setSelectedTicker(null);
        }}
        onChangeYMetric={(next) => {
          setUserYMetric(next);
          setSelectedTicker(null);
        }}
        onSwapAxes={handleSwapAxes}
        grid={grid}
      />

      <View
        onLayout={handleLayout}
        style={[
          styles.plotBox,
          {
            height: SCATTER_PLOT_HEIGHT,
            borderColor: colors.border.default,
            borderRadius: radius.md,
            backgroundColor: colors.surface.canvas,
          },
        ]}
      >
        <Pressable
          testID={testID ? `${testID}-canvas-press` : "screener-scatter-canvas-press"}
          onPress={handleCanvasPress}
          accessibilityRole="imagebutton"
          accessibilityLabel={`Đồ thị phân tán ${formatIntegerVi(grid.points.length)} doanh nghiệp theo ${grid.metricMeta.label} và ${grid.yMetricMeta.label}`}
          style={styles.canvasPressable}
        >
          <View pointerEvents="none" style={styles.canvasInner}>
            <Canvas style={{ width: chartWidth, height: SCATTER_PLOT_HEIGHT }}>
              {grid.yTicks.map((tick, idx) => (
                <Line
                  key={`y-${idx}`}
                  p1={vec(grid.plotLeft, tick.pos)}
                  p2={vec(grid.plotRight, tick.pos)}
                  color={colors.border.chartSplitLine}
                  strokeWidth={1}
                />
              ))}
              {grid.xTicks.map((tick, idx) => (
                <Line
                  key={`x-${idx}`}
                  p1={vec(tick.pos, grid.plotTop)}
                  p2={vec(tick.pos, grid.plotBottom)}
                  color={colors.border.chartSplitLine}
                  strokeWidth={1}
                />
              ))}
              {grid.referenceLines.map((refLine) => {
                const dashes =
                  refLine.axis === "x"
                    ? buildDashedSegments(refLine.pos, grid.plotTop, refLine.pos, grid.plotBottom)
                    : buildDashedSegments(grid.plotLeft, refLine.pos, grid.plotRight, refLine.pos);
                return (
                  <React.Fragment key={refLine.key}>
                    {dashes.map((seg, idx) => (
                      <Line
                        key={`${refLine.key}-d-${idx}`}
                        p1={vec(seg.x1, seg.y1)}
                        p2={vec(seg.x2, seg.y2)}
                        color={refLine.color}
                        strokeWidth={1.2}
                      />
                    ))}
                  </React.Fragment>
                );
              })}
              {grid.points.map((pt) => {
                const isSelected = pt.item.ticker === selectedTicker;
                return (
                  <React.Fragment key={pt.item.ticker}>
                    {isSelected ? (
                      <Circle
                        cx={pt.cx}
                        cy={pt.cy}
                        r={pt.radius + 4}
                        color={colors.brand.accentSoft}
                      />
                    ) : null}
                    <Circle
                      cx={pt.cx}
                      cy={pt.cy}
                      r={isSelected ? pt.radius + 1.5 : pt.radius}
                      color={pt.color}
                    />
                  </React.Fragment>
                );
              })}
            </Canvas>

            {grid.referenceLines.map((refLine) => (
              <Text
                key={`${refLine.key}-lbl`}
                testID={`scatter-ref-label-${refLine.key}`}
                style={[
                  TABULAR_NUMS_STYLE,
                  styles.refLabel,
                  refLine.axis === "x"
                    ? {
                        left: Math.max(grid.plotLeft + 2, Math.min(chartWidth - 36, refLine.pos + 3)),
                        top: grid.plotTop + 1,
                        color: refLine.color,
                        fontFamily: typography.fontFamily.monoPrimary,
                      }
                    : {
                        right: 6,
                        top: Math.max(2, refLine.pos - 12),
                        color: refLine.color,
                        fontFamily: typography.fontFamily.monoPrimary,
                      },
                ]}
              >
                {refLine.label}
              </Text>
            ))}

            {grid.yTicks.map((tick, idx) => (
              <Text
                key={`yl-${idx}`}
                style={[
                  TABULAR_NUMS_STYLE,
                  styles.yTickLabel,
                  {
                    top: Math.max(2, tick.pos - 7),
                    color: colors.ink.subtle,
                    fontFamily: typography.fontFamily.monoPrimary,
                  },
                ]}
              >
                {tick.label}
              </Text>
            ))}

            {grid.xTicks.map((tick, idx) => (
              <Text
                key={`xl-${idx}`}
                style={[
                  TABULAR_NUMS_STYLE,
                  styles.xTickLabel,
                  {
                    left: Math.max(grid.plotLeft, Math.min(chartWidth - 44, tick.pos - 16)),
                    bottom: 4,
                    color: colors.ink.subtle,
                    fontFamily: typography.fontFamily.monoPrimary,
                  },
                ]}
              >
                {tick.label}
              </Text>
            ))}
          </View>
        </Pressable>
      </View>

      <ScatterFooterLegendAndInspect
        grid={grid}
        selectedPoint={selectedPoint}
        onSelectTicker={onSelectTicker}
        onClearSelection={() => setSelectedTicker(null)}
      />
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    borderWidth: 1,
    borderCurve: "continuous",
  },
  plotBox: {
    width: "100%",
    borderWidth: 1,
    borderCurve: "continuous",
    overflow: "hidden",
  },
  canvasPressable: {
    flex: 1,
  },
  canvasInner: {
    flex: 1,
    position: "relative",
  },
  refLabel: {
    position: "absolute",
    // optical: 9.5px chart reference threshold tag
    fontSize: 9.5,
    fontWeight: "700",
  },
  yTickLabel: {
    position: "absolute",
    left: 4,
    // optical: 10px Skia chart axis tick micro-label
    fontSize: 10,
  },
  xTickLabel: {
    position: "absolute",
    // optical: 10px Skia chart axis tick micro-label
    fontSize: 10,
  },
});
