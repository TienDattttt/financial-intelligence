import React, { useCallback, useMemo, useRef, useState } from "react";
import {
  Pressable,
  StyleSheet,
  Text,
  View,
  type GestureResponderEvent,
  type LayoutChangeEvent,
} from "react-native";
import Svg, { Circle, Line } from "react-native-svg";

import { useTheme } from "@/theme/theme-context";
import { TABULAR_NUMS_STYLE, formatIntegerVi } from "@/utils/format-vn";
import { triggerFilterToggleHaptic } from "@/utils/haptics";
import {
  SCATTER_PLOT_HEIGHT,
  ScatterFooterLegendAndInspect,
  ScatterHeaderControls,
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
  const plotBoxRef = useRef<React.ComponentRef<typeof View> | null>(null);

  const handleSelectPoint = useCallback((ticker: string) => {
    void triggerFilterToggleHaptic();
    setSelectedTicker(ticker);
  }, []);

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

  const handleSurfacePress = useCallback(
    (event: GestureResponderEvent) => {
      const native = event.nativeEvent as unknown as {
        locationX?: number;
        locationY?: number;
        offsetX?: number;
        offsetY?: number;
        clientX?: number;
        clientY?: number;
        pageX?: number;
        pageY?: number;
        changedTouches?: readonly { clientX?: number; clientY?: number; pageX?: number; pageY?: number }[];
        touches?: readonly { clientX?: number; clientY?: number; pageX?: number; pageY?: number }[];
        currentTarget?: { getBoundingClientRect?: () => { left: number; top: number } };
      };
      const directEvent = event as unknown as {
        clientX?: number;
        clientY?: number;
        changedTouches?: readonly { clientX?: number; clientY?: number; pageX?: number; pageY?: number }[];
        currentTarget?: { getBoundingClientRect?: () => { left: number; top: number } };
      };

      let tapX: number | null =
        typeof native?.locationX === "number"
          ? native.locationX
          : typeof native?.offsetX === "number"
            ? native.offsetX
            : null;
      let tapY: number | null =
        typeof native?.locationY === "number"
          ? native.locationY
          : typeof native?.offsetY === "number"
            ? native.offsetY
            : null;

      if (tapX === null || tapY === null) {
        const touch = native?.changedTouches?.[0] ?? native?.touches?.[0] ?? directEvent.changedTouches?.[0];
        const clientX = touch?.clientX ?? native?.clientX ?? directEvent.clientX ?? touch?.pageX ?? native?.pageX;
        const clientY = touch?.clientY ?? native?.clientY ?? directEvent.clientY ?? touch?.pageY ?? native?.pageY;
        const hostNode = plotBoxRef.current as unknown as { getBoundingClientRect?: () => { left: number; top: number } } | null;
        const rectSource = hostNode?.getBoundingClientRect
          ? hostNode
          : native?.currentTarget ?? directEvent.currentTarget;
        const rect = rectSource?.getBoundingClientRect?.();
        if (typeof clientX === "number" && typeof clientY === "number" && rect) {
          tapX = clientX - rect.left;
          tapY = clientY - rect.top;
        }
      }

      if (tapX === null || tapY === null) {
        return;
      }

      const nearest = findNearestScatterPoint(grid.points, tapX, tapY);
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
        ref={plotBoxRef}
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
          onPress={handleSurfacePress}
          accessibilityRole="imagebutton"
          accessibilityLabel={`Đồ thị phân tán ${formatIntegerVi(grid.points.length)} doanh nghiệp theo ${grid.metricMeta.label} và ${grid.yMetricMeta.label}`}
          style={styles.canvasPressable}
        >
          <View style={styles.canvasInner}>
            <Svg width={chartWidth} height={SCATTER_PLOT_HEIGHT}>
              {grid.yTicks.map((tick, idx) => (
                <Line
                  key={`y-${idx}`}
                  x1={grid.plotLeft}
                  y1={tick.pos}
                  x2={grid.plotRight}
                  y2={tick.pos}
                  stroke={colors.border.chartSplitLine}
                  strokeWidth={1}
                />
              ))}
              {grid.xTicks.map((tick, idx) => (
                <Line
                  key={`x-${idx}`}
                  x1={tick.pos}
                  y1={grid.plotTop}
                  x2={tick.pos}
                  y2={grid.plotBottom}
                  stroke={colors.border.chartSplitLine}
                  strokeWidth={1}
                />
              ))}
              {grid.referenceLines.map((refLine) =>
                refLine.axis === "x" ? (
                  <Line
                    key={refLine.key}
                    x1={refLine.pos}
                    y1={grid.plotTop}
                    x2={refLine.pos}
                    y2={grid.plotBottom}
                    stroke={refLine.color}
                    strokeWidth={1.2}
                    strokeDasharray="4,4"
                  />
                ) : (
                  <Line
                    key={refLine.key}
                    x1={grid.plotLeft}
                    y1={refLine.pos}
                    x2={grid.plotRight}
                    y2={refLine.pos}
                    stroke={refLine.color}
                    strokeWidth={1.2}
                    strokeDasharray="4,4"
                  />
                ),
              )}
              {grid.points.map((pt) => {
                const isSelected = pt.item.ticker === selectedTicker;
                return (
                  <React.Fragment key={pt.item.ticker}>
                    {isSelected ? (
                      <Circle
                        cx={pt.cx}
                        cy={pt.cy}
                        r={pt.radius + 4}
                        fill={colors.brand.accentSoft}
                      />
                    ) : null}
                    <Circle
                      cx={pt.cx}
                      cy={pt.cy}
                      r={isSelected ? pt.radius + 1.5 : pt.radius}
                      fill={pt.color}
                      onPress={() => handleSelectPoint(pt.item.ticker)}
                    />
                    <Circle
                      cx={pt.cx}
                      cy={pt.cy}
                      r={14}
                      fill="transparent"
                      onPress={() => handleSelectPoint(pt.item.ticker)}
                    />
                  </React.Fragment>
                );
              })}
            </Svg>

            <View pointerEvents="none" style={StyleSheet.absoluteFill}>
              {grid.referenceLines.map((refLine) => (
                <Text
                  key={`${refLine.key}-lbl`}
                  testID={`scatter-ref-label-${refLine.key}`}
                  style={[
                    TABULAR_NUMS_STYLE,
                    styles.refLabel,
                    refLine.axis === "x"
                      ? {
                          left: Math.max(
                            grid.plotLeft + 2,
                            Math.min(chartWidth - 36, refLine.pos + 3),
                          ),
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
