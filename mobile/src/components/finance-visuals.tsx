import React from "react";
import { Pressable, StyleSheet, Text, View } from "react-native";

import { useTheme } from "@/theme/theme-context";
import { TABULAR_NUMS_STYLE, formatIntegerVi, formatNumberVi } from "@/utils/format-vn";

export type MetricDirection = "HIGHER_IS_BETTER" | "LOWER_IS_BETTER" | "NEUTRAL" | string;

export interface ScoreDotsProps {
  readonly score: number | null | undefined;
  readonly validComponents?: number | null;
  readonly naReason?: string | null;
  readonly max?: number;
  readonly testID?: string;
}

/**
 * 9-dot Piotroski F-Score visual indicator (token-compliant, tabular-nums).
 */
export function ScoreDots({
  score,
  validComponents,
  naReason,
  max = 9,
  testID,
}: ScoreDotsProps): React.ReactElement {
  const { colors, radius, typography } = useTheme();

  if (score === null || score === undefined || !Number.isFinite(score)) {
    const caption =
      naReason === "INSUFFICIENT_HISTORY"
        ? "Thiếu chuỗi lịch sử so sánh YoY"
        : validComponents !== null &&
            validComponents !== undefined &&
            validComponents < max
          ? `Đạt ${validComponents}/${max} tiêu chí`
          : "Chưa đủ dữ liệu tính F-Score";
    return (
      <Text
        testID={testID}
        style={{
          color: colors.ink.subtle,
          fontFamily: typography.fontFamily.sansPrimary,
          fontSize: typography.scale.caption.fontSize,
          lineHeight: typography.scale.caption.lineHeight,
        }}
      >
        {caption}
      </Text>
    );
  }

  const clamped = Math.max(0, Math.min(max, Math.round(score)));
  const fillColor =
    clamped >= 7
      ? colors.risk.low
      : clamped >= 4
        ? colors.risk.mid
        : colors.risk.high;

  return (
    <View
      testID={testID}
      accessible
      accessibilityRole="image"
      accessibilityLabel={`Điểm Piotroski ${clamped} trên ${max}`}
      style={styles.dotsRow}
    >
      <View style={styles.dotsTrack}>
        {Array.from({ length: max }).map((_, idx) => (
          <View
            key={idx}
            style={[
              styles.dot,
              {
                backgroundColor: idx < clamped ? fillColor : colors.border.strong,
                borderRadius: radius.pill,
              },
            ]}
          />
        ))}
      </View>
      {validComponents !== null &&
      validComponents !== undefined &&
      validComponents < max ? (
        <Text
          style={[
            TABULAR_NUMS_STYLE,
            {
              color: colors.risk.mid,
              fontFamily: typography.fontFamily.monoPrimary,
              fontSize: typography.scale.caption.fontSize,
            },
          ]}
        >
          {validComponents}/{max}
        </Text>
      ) : null}
    </View>
  );
}

export interface PercentileBarProps {
  readonly percentile: number | null | undefined;
  readonly direction?: MetricDirection;
  readonly peerCount?: number;
  readonly lowSample?: boolean;
  readonly width?: number;
  readonly testID?: string;
}

function resolveQuintileLevel(
  percentile: number,
  direction: MetricDirection,
): 1 | 2 | 3 | 4 | 5 {
  const effective = direction === "LOWER_IS_BETTER" ? 100 - percentile : percentile;
  if (effective >= 80) return 5;
  if (effective >= 60) return 4;
  if (effective >= 40) return 3;
  if (effective >= 20) return 2;
  return 1;
}

/**
 * Quintile-colored horizontal percentile bar with P25 / P50 / P75 tick dividers.
 */
export function PercentileBar({
  percentile,
  direction = "HIGHER_IS_BETTER",
  peerCount = 0,
  lowSample = false,
  width = 76,
  testID,
}: PercentileBarProps): React.ReactElement {
  const { colors, radius, typography } = useTheme();

  if (percentile === null || percentile === undefined || !Number.isFinite(percentile)) {
    return (
      <Text
        testID={testID}
        style={[
          TABULAR_NUMS_STYLE,
          {
            color: colors.ink.subtle,
            fontFamily: typography.fontFamily.monoPrimary,
            fontSize: typography.scale.caption.fontSize,
          },
        ]}
      >
        —
      </Text>
    );
  }

  const clamped = Math.max(0, Math.min(100, percentile));
  const effectivePct = direction === "LOWER_IS_BETTER" ? 100 - clamped : clamped;
  const quintile = resolveQuintileLevel(clamped, direction);
  const quintileColor =
    quintile === 5
      ? colors.quintile.q5
      : quintile === 4
        ? colors.quintile.q4
        : quintile === 3
          ? colors.quintile.q3
          : quintile === 2
            ? colors.quintile.q2
            : colors.quintile.q1;
  const isSmallSample = lowSample || (peerCount > 0 && peerCount < 5);

  return (
    <View
      testID={testID}
      accessible
      accessibilityRole="image"
      accessibilityLabel={`Phân vị ngành ${formatNumberVi(clamped, 0)}%`}
      style={styles.percentileWrap}
    >
      <View
        style={[
          styles.percentileTrack,
          {
            width,
            backgroundColor: colors.surface.surfaceMuted,
            borderColor: colors.border.default,
            borderRadius: radius.sm,
          },
        ]}
      >
        <View
          style={[
            styles.percentileFill,
            {
              width: `${Math.max(5, effectivePct)}%`,
              backgroundColor: quintileColor,
            },
          ]}
        />
        <View
          pointerEvents="none"
          style={[
            styles.percentileTick,
            { left: "25%", backgroundColor: colors.surface.surface },
          ]}
        />
        <View
          pointerEvents="none"
          style={[
            styles.percentileTick,
            { left: "50%", backgroundColor: colors.surface.surface },
          ]}
        />
        <View
          pointerEvents="none"
          style={[
            styles.percentileTick,
            { left: "75%", backgroundColor: colors.surface.surface },
          ]}
        />
      </View>
      <Text
        style={[
          TABULAR_NUMS_STYLE,
          {
            color: colors.ink.muted,
            fontFamily: typography.fontFamily.monoPrimary,
            fontSize: typography.scale.caption.fontSize,
            fontWeight: "600",
            minWidth: 32,
            textAlign: "right",
          },
        ]}
      >
        {formatNumberVi(clamped, 0)}%
      </Text>
      {isSmallSample ? (
        <Text
          style={{
            color: colors.risk.mid,
            fontFamily: typography.fontFamily.sansPrimary,
            fontSize: typography.scale.caption.fontSize,
            fontWeight: "700",
          }}
        >
          *
        </Text>
      ) : null}
    </View>
  );
}

export interface RiskDistributionSegment {
  readonly key: string;
  readonly label: string;
  readonly count: number;
  readonly tone: "low" | "mid" | "high" | "neutral" | "accent";
  readonly onPress?: () => void;
  readonly testID?: string;
}

export interface RiskDistributionBarProps {
  readonly segments: readonly RiskDistributionSegment[];
  readonly total?: number;
  readonly height?: number;
  readonly showLegend?: boolean;
  readonly testID?: string;
}

/**
 * Compact stacked proportional ribbon bar for Market Health (Altman Z″) or Portfolio R1–R5 breakdown.
 */
export function RiskDistributionBar({
  segments,
  total,
  height = 8,
  showLegend = true,
  testID,
}: RiskDistributionBarProps): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const computedTotal =
    total && total > 0
      ? total
      : segments.reduce((acc, item) => acc + Math.max(0, item.count), 0);

  const resolveColor = (tone: RiskDistributionSegment["tone"]): string => {
    switch (tone) {
      case "low":
        return colors.risk.low;
      case "mid":
        return colors.risk.mid;
      case "high":
        return colors.risk.high;
      case "accent":
        return colors.brand.accentInk;
      default:
        return colors.border.strong;
    }
  };

  return (
    <View testID={testID} style={{ gap: spacing[2] }}>
      <View
        style={[
          styles.ribbonTrack,
          {
            height,
            backgroundColor: colors.surface.surfaceMuted,
            borderRadius: radius.pill,
          },
        ]}
      >
        {computedTotal > 0
          ? segments
              .filter((seg) => seg.count > 0)
              .map((seg) => {
                const pct = (seg.count / computedTotal) * 100;
                return (
                  <View
                    key={seg.key}
                    style={{
                      width: `${Math.max(1.5, pct)}%`,
                      height: "100%",
                      backgroundColor: resolveColor(seg.tone),
                    }}
                  />
                );
              })
          : null}
      </View>

      {showLegend ? (
        <View style={[styles.legendRow, { gap: spacing[2] }]}>
          {segments
            .filter((seg) => seg.count > 0)
            .map((seg) => {
              const pct =
                computedTotal > 0 ? Math.round((seg.count / computedTotal) * 100) : 0;
              const pillBody = (
                <View style={styles.legendItem}>
                  <View
                    style={[
                      styles.legendDot,
                      {
                        backgroundColor: resolveColor(seg.tone),
                        borderRadius: radius.pill,
                      },
                    ]}
                  />
                  <Text
                    style={{
                      color: colors.ink.muted,
                      fontFamily: typography.fontFamily.sansPrimary,
                      fontSize: typography.scale.caption.fontSize,
                    }}
                  >
                    {seg.label}
                  </Text>
                  <Text
                    style={[
                      TABULAR_NUMS_STYLE,
                      {
                        color: colors.ink.primary,
                        fontFamily: typography.fontFamily.monoPrimary,
                        fontSize: typography.scale.caption.fontSize,
                        fontWeight: "600",
                      },
                    ]}
                  >
                    {formatIntegerVi(seg.count)} ({pct}%)
                  </Text>
                </View>
              );

              if (seg.onPress) {
                return (
                  <Pressable
                    key={seg.key}
                    testID={seg.testID}
                    onPress={seg.onPress}
                    accessibilityRole="button"
                    accessibilityLabel={`Lọc ${seg.label}: ${seg.count} doanh nghiệp`}
                    style={({ pressed }) => [
                      styles.legendPressable,
                      {
                        backgroundColor: pressed
                          ? colors.surface.surfaceHover
                          : colors.surface.surfaceMuted,
                        borderRadius: radius.pill,
                        paddingHorizontal: spacing[2],
                        paddingVertical: 4,
                      },
                    ]}
                  >
                    {pillBody}
                  </Pressable>
                );
              }
              return <View key={seg.key}>{pillBody}</View>;
            })}
        </View>
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  dotsRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    gap: 6,
  },
  dotsTrack: {
    flexDirection: "row",
    alignItems: "center",
    gap: 4,
  },
  dot: {
    width: 7,
    height: 7,
  },
  percentileWrap: {
    flexDirection: "row",
    alignItems: "center",
    gap: 5,
  },
  percentileTrack: {
    height: 8,
    overflow: "hidden",
    borderWidth: StyleSheet.hairlineWidth,
    position: "relative",
  },
  percentileFill: {
    height: "100%",
  },
  percentileTick: {
    position: "absolute",
    top: 0,
    bottom: 0,
    width: 1,
    opacity: 0.75,
  },
  ribbonTrack: {
    flexDirection: "row",
    overflow: "hidden",
    gap: 1.5,
  },
  legendRow: {
    flexDirection: "row",
    flexWrap: "wrap",
    alignItems: "center",
  },
  legendPressable: {
    minHeight: 28,
    justifyContent: "center",
  },
  legendItem: {
    flexDirection: "row",
    alignItems: "center",
    gap: 4,
  },
  legendDot: {
    width: 7,
    height: 7,
  },
});
