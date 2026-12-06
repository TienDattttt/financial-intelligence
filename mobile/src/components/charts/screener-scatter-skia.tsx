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
  computeScatterPlotData,
  findNearestScatterPoint,
  type ScatterXMetricKey,
  type ScreenerScatterSkiaProps,
} from "./screener-scatter-shared";

export type { ScreenerScatterSkiaProps };

export function ScreenerScatterSkia({
  items,
  onSelectTicker,
  testID,
}: ScreenerScatterSkiaProps): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const [xMetric, setXMetric] = useState<ScatterXMetricKey>("altman_z_double_prime");
  const [chartWidth, setChartWidth] = useState<number>(327);
  const [selectedTicker, setSelectedTicker] = useState<string | null>(null);

  const handleLayout = useCallback((event: LayoutChangeEvent) => {
    const nextW = Math.round(event.nativeEvent.layout.width);
    if (nextW > 120) {
      setChartWidth(nextW);
    }
  }, []);

  const grid = useMemo(
    () => computeScatterPlotData(items, xMetric, chartWidth, SCATTER_PLOT_HEIGHT, colors),
    [chartWidth, colors, items, xMetric],
  );

  const selectedPoint = useMemo(
    () =>
      selectedTicker
        ? grid.points.find((pt) => pt.item.ticker === selectedTicker) ?? null
        : null,
    [grid.points, selectedTicker],
  );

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
        onChangeXMetric={(next) => {
          setXMetric(next);
          setSelectedTicker(null);
        }}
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
          accessibilityLabel={`Đồ thị phân tán ${formatIntegerVi(grid.points.length)} doanh nghiệp theo ${grid.metricMeta.label} và ${grid.yMode === "piotroski_f_score" ? "điểm số Piotroski F-Score" : "xác suất kiệt quệ 1 năm"}`}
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
