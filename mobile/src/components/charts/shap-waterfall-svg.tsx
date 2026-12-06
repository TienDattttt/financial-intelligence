import React, { useMemo, useState } from "react";
import { Pressable, StyleSheet, Text, View, type LayoutChangeEvent } from "react-native";
import Svg, { Line, Rect } from "react-native-svg";

import type { ShapExplanationItem } from "@/api/queries/company";
import { sanitizeTextVi } from "@/compliance/legal";
import { getCatalogRatioLabelVi, isCatalogRatioName } from "@/compliance/ratio-lineage-catalog";
import { resolveMlFeatureFormatType } from "@/screens/company/company-dossier-utils";
import { useTheme } from "@/theme/theme-context";
import {
  MINUS_SIGN,
  TABULAR_NUMS_STYLE,
  formatNumberVi,
  formatRatioByTypeVi,
} from "@/utils/format-vn";

export interface ShapWaterfallDriver {
  readonly key: string;
  readonly feature?: string;
  readonly label: string;
  readonly delta: number;
  readonly valueText?: string;
  readonly peerMedianText?: string;
  readonly onPress?: () => void;
}

export interface ShapWaterfallSvgProps {
  readonly drivers: readonly ShapWaterfallDriver[];
  readonly baseValue?: number | null;
  readonly predictionScore?: number | null;
  readonly otherFeaturesDelta?: number | null;
  readonly emptyLabel?: string;
  readonly testID?: string;
}

const FALLBACK_WIDTH = 304;
const TRACK_HEIGHT = 16;
const PAD_X = 4;

function isFiniteNum(v: number | null | undefined): v is number {
  return typeof v === "number" && Number.isFinite(v);
}

function formatSignedDelta(delta: number): string {
  if (!Number.isFinite(delta)) return "—";
  const abs = Math.abs(delta);
  if (abs < 0.0005) return "0,000";
  const formatted = formatNumberVi(abs, 3);
  return delta >= 0 ? `+${formatted}` : `${MINUS_SIGN}${formatted}`;
}

export function buildShapWaterfallDrivers(
  shap: ShapExplanationItem | null | undefined,
  maxPerSide = 4,
): ShapWaterfallDriver[] {
  if (!shap) return [];
  const riskUp = (shap.top_risk_increasing ?? [])
    .filter((d) => Number.isFinite(d.shap_delta))
    .sort((a, b) => b.shap_delta - a.shap_delta)
    .slice(0, maxPerSide);
  const riskDown = (shap.top_risk_decreasing ?? [])
    .filter((d) => Number.isFinite(d.shap_delta))
    .sort((a, b) => a.shap_delta - b.shap_delta)
    .slice(0, maxPerSide);

  return [...riskUp, ...riskDown].map((d, idx) => {
    const fallbackLabel = isCatalogRatioName(d.feature)
      ? getCatalogRatioLabelVi(d.feature)
      : "Nhân tố định lượng";
    const fmt = resolveMlFeatureFormatType(d.feature);
    const valueText = isFiniteNum(d.value) ? formatRatioByTypeVi(d.value, fmt) : undefined;
    const peerMedianText = isFiniteNum(d.peer_median)
      ? formatRatioByTypeVi(d.peer_median, fmt)
      : undefined;
    return {
      key: `${d.feature}-${idx}`,
      feature: d.feature,
      label: sanitizeTextVi(d.display_name_vn, fallbackLabel),
      delta: d.shap_delta,
      valueText,
      peerMedianText,
    };
  });
}

export function ShapWaterfallSvg({
  drivers,
  baseValue,
  predictionScore,
  otherFeaturesDelta,
  emptyLabel = "Chưa có dữ liệu phân rã nhân tố SHAP cho kỳ này.",
  testID = "s12-shap-waterfall",
}: ShapWaterfallSvgProps): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const [canvasWidth, setCanvasWidth] = useState<number>(FALLBACK_WIDTH);

  const handleLayout = (event: LayoutChangeEvent) => {
    const nextW = Math.floor(event.nativeEvent.layout.width);
    if (nextW > 0 && Math.abs(nextW - canvasWidth) >= 2) {
      setCanvasWidth(nextW);
    }
  };

  const finiteDrivers = useMemo(
    () =>
      drivers
        .filter((d) => isFiniteNum(d.delta))
        .map((d) => ({
          ...d,
          label: sanitizeTextVi(d.label, "Nhân tố định lượng"),
        })),
    [drivers],
  );

  const maxAbs = useMemo(() => {
    const peak = finiteDrivers.reduce((acc, d) => Math.max(acc, Math.abs(d.delta)), 0);
    return Number.isFinite(peak) && peak > 0.005 ? peak : 0.05;
  }, [finiteDrivers]);

  const safeWidth =
    Number.isFinite(canvasWidth) && canvasWidth > PAD_X * 4 ? canvasWidth : FALLBACK_WIDTH;
  const centerX = Number((safeWidth / 2).toFixed(2));
  const halfTrack = Math.max(24, Number(((safeWidth - PAD_X * 2) / 2).toFixed(2)));

  const accessibilityLabel = useMemo(() => {
    if (finiteDrivers.length === 0) {
      return `Biểu đồ SHAP: ${emptyLabel}`;
    }
    const items = finiteDrivers
      .slice(0, 6)
      .map((d) => `${d.label} (${formatSignedDelta(d.delta)})`)
      .join(", ");
    return `Biểu đồ SHAP phân rã đóng góp rủi ro quanh trục 0: ${items}.`;
  }, [emptyLabel, finiteDrivers]);

  if (finiteDrivers.length === 0) {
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

  const maxScale = typography.numericRules.dynamicType.bodyMaxScale;

  return (
    <View
      testID={`${testID}-chart`}
      accessible
      accessibilityRole="image"
      accessibilityLabel={accessibilityLabel}
      onLayout={handleLayout}
      style={{ gap: spacing[2] }}
    >
      <View style={[styles.axisLegendRow, { gap: spacing[2], rowGap: spacing[1] }]}>
        <View style={[styles.legendItem, { gap: 4 }]}>
          <View style={[styles.legendDot, { backgroundColor: colors.risk.low, borderRadius: radius.sm }]} />
          <Text
            maxFontSizeMultiplier={1.5}
            style={{
              color: colors.risk.low,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.caption.fontSize,
              fontWeight: "600",
            }}
          >
            Giảm rủi ro
          </Text>
        </View>
        <Text
          maxFontSizeMultiplier={1.4}
          style={[
            TABULAR_NUMS_STYLE,
            {
              color: colors.ink.subtle,
              fontFamily: typography.fontFamily.monoPrimary,
              fontSize: typography.scale.caption.fontSize,
            },
          ]}
        >
          0 (Log-odds)
        </Text>
        <View style={[styles.legendItem, { gap: 4 }]}>
          <View style={[styles.legendDot, { backgroundColor: colors.risk.high, borderRadius: radius.sm }]} />
          <Text
            maxFontSizeMultiplier={1.5}
            style={{
              color: colors.risk.high,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.caption.fontSize,
              fontWeight: "600",
            }}
          >
            Tăng rủi ro
          </Text>
        </View>
      </View>

      <View style={{ gap: spacing["2_5"] }}>
        {finiteDrivers.map((driver, idx) => {
          const isPositive = driver.delta >= 0;
          const barColor = isPositive ? colors.risk.high : colors.risk.low;
          const ratio = Math.min(1, Math.max(0, Math.abs(driver.delta) / maxAbs));
          const rawWidth = ratio * halfTrack;
          const barWidth =
            Math.abs(driver.delta) > 0 && Number.isFinite(rawWidth)
              ? Math.max(4, Number(rawWidth.toFixed(2)))
              : 0;
          const rawX = isPositive ? centerX : centerX - barWidth;
          const barX = Number.isFinite(rawX) ? Number(rawX.toFixed(2)) : centerX;

          const rowInner = (
            <>
              <View style={[styles.driverHeaderRow, { gap: spacing[2] }]}>
                <View style={styles.driverLabelCol}>
                  <Text
                    maxFontSizeMultiplier={maxScale}
                    style={{
                      color: colors.ink.primary,
                      fontFamily: typography.fontFamily.sansPrimary,
                      fontSize: typography.scale.bodyCompact.fontSize,
                      lineHeight: typography.scale.bodyCompact.lineHeight,
                      fontWeight: "600",
                    }}
                  >
                    {driver.label}
                  </Text>
                  {(driver.valueText || driver.peerMedianText) ? (
                    <Text
                      maxFontSizeMultiplier={1.5}
                      style={[
                        TABULAR_NUMS_STYLE,
                        {
                          color: colors.ink.subtle,
                          fontFamily: typography.fontFamily.sansPrimary,
                          fontSize: typography.scale.caption.fontSize,
                        },
                      ]}
                    >
                      {[
                        driver.valueText ? `DN: ${driver.valueText}` : null,
                        driver.peerMedianText ? `TV ngành: ${driver.peerMedianText}` : null,
                      ]
                        .filter(Boolean)
                        .join(" · ")}
                    </Text>
                  ) : null}
                </View>

                <Text
                  selectable
                  maxFontSizeMultiplier={1.5}
                  style={[
                    TABULAR_NUMS_STYLE,
                    {
                      color: barColor,
                      fontFamily: typography.fontFamily.monoPrimary,
                      fontSize: typography.scale.monoCell.fontSize,
                      fontWeight: "700",
                    },
                  ]}
                >
                  {formatSignedDelta(driver.delta)}
                </Text>
              </View>

              <View style={styles.svgTrackWrap}>
                <Svg
                  testID={`${testID}-bar-svg-${idx}`}
                  width={safeWidth}
                  height={TRACK_HEIGHT}
                  viewBox={`0 0 ${safeWidth} ${TRACK_HEIGHT}`}
                >
                  <Rect
                    x={PAD_X}
                    y={3}
                    width={Math.max(20, safeWidth - PAD_X * 2)}
                    height={TRACK_HEIGHT - 6}
                    rx={4}
                    ry={4}
                    fill={colors.surface.surfaceMuted}
                  />
                  <Rect
                    testID={`${testID}-bar-${idx}`}
                    x={barX}
                    y={3}
                    width={barWidth}
                    height={TRACK_HEIGHT - 6}
                    rx={3}
                    ry={3}
                    fill={barColor}
                  />
                  <Line
                    x1={centerX}
                    y1={0}
                    x2={centerX}
                    y2={TRACK_HEIGHT}
                    stroke={colors.border.strong}
                    strokeWidth={1.5}
                  />
                </Svg>
              </View>
            </>
          );

          if (driver.onPress) {
            return (
              <Pressable
                key={driver.key}
                testID={`${testID}-row-${idx}`}
                onPress={driver.onPress}
                accessibilityRole="button"
                accessibilityLabel={`Xem nguồn nhân tố ${driver.label}`}
                style={({ pressed }) => [
                  styles.driverRow,
                  {
                    backgroundColor: pressed ? colors.surface.surfaceHover : "transparent",
                    borderRadius: radius.sm,
                    gap: 4,
                  },
                ]}
              >
                {rowInner}
              </Pressable>
            );
          }

          return (
            <View key={driver.key} testID={`${testID}-row-${idx}`} style={[styles.driverRow, { gap: 4 }]}>
              {rowInner}
            </View>
          );
        })}
      </View>

      {(isFiniteNum(baseValue) || isFiniteNum(otherFeaturesDelta) || isFiniteNum(predictionScore)) ? (
        <View
          style={[
            styles.summaryFooter,
            {
              backgroundColor: colors.surface.surfaceMuted,
              borderColor: colors.border.default,
              borderRadius: radius.md,
              paddingHorizontal: spacing["2_5"],
              paddingVertical: spacing[2],
              gap: spacing[2],
            },
          ]}
        >
          {isFiniteNum(baseValue) ? (
            <Text
              maxFontSizeMultiplier={1.4}
              style={[
                TABULAR_NUMS_STYLE,
                {
                  color: colors.ink.muted,
                  fontFamily: typography.fontFamily.sansPrimary,
                  fontSize: typography.scale.caption.fontSize,
                },
              ]}
            >
              {`Nền: ${formatNumberVi(baseValue, 3)}`}
            </Text>
          ) : null}
          {isFiniteNum(otherFeaturesDelta) ? (
            <Text
              maxFontSizeMultiplier={1.4}
              style={[
                TABULAR_NUMS_STYLE,
                {
                  color: colors.ink.muted,
                  fontFamily: typography.fontFamily.sansPrimary,
                  fontSize: typography.scale.caption.fontSize,
                },
              ]}
            >
              {`Biến khác: ${formatSignedDelta(otherFeaturesDelta)}`}
            </Text>
          ) : null}
          {isFiniteNum(predictionScore) ? (
            <Text
              maxFontSizeMultiplier={1.4}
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
              {`Dự báo: ${formatNumberVi(predictionScore, 3)}`}
            </Text>
          ) : null}
        </View>
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  emptyBox: {
    borderWidth: 1,
    borderCurve: "continuous",
  },
  axisLegendRow: {
    flexDirection: "row",
    flexWrap: "wrap",
    alignItems: "center",
    justifyContent: "space-between",
  },
  legendItem: {
    flexDirection: "row",
    alignItems: "center",
  },
  legendDot: {
    width: 8,
    height: 8,
  },
  driverRow: {
    paddingVertical: 2,
  },
  driverHeaderRow: {
    flexDirection: "row",
    alignItems: "flex-start",
    justifyContent: "space-between",
  },
  driverLabelCol: {
    flex: 1,
    minWidth: 0,
    gap: 1,
  },
  svgTrackWrap: {
    width: "100%",
    overflow: "hidden",
  },
  summaryFooter: {
    flexDirection: "row",
    flexWrap: "wrap",
    alignItems: "center",
    justifyContent: "space-between",
    borderWidth: 1,
    borderCurve: "continuous",
  },
});
