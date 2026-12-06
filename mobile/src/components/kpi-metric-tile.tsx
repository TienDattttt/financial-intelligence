import React from "react";
import {
  Pressable,
  StyleSheet,
  Text,
  View,
  type StyleProp,
  type ViewStyle,
} from "react-native";

import { useTheme } from "@/theme/theme-context";
import { TABULAR_NUMS_STYLE } from "@/utils/format-vn";
import { FileCheckIcon } from "./icons";

export type KpiDeltaTone = "up" | "down" | "neutral" | "low" | "mid" | "high";
export type KpiDeltaDirection = "up" | "down" | "flat";

export interface KpiMetricTileProps {
  readonly label: string;
  readonly value: string;
  readonly subtitle?: string | null;
  readonly deltaText?: string | null;
  readonly deltaTone?: KpiDeltaTone;
  readonly deltaDirection?: KpiDeltaDirection;
  readonly onPress?: () => void;
  readonly sourceHintLabel?: string;
  readonly style?: StyleProp<ViewStyle>;
  readonly testID?: string;
}

export function KpiMetricTile({
  label,
  value,
  subtitle,
  deltaText,
  deltaTone = "neutral",
  deltaDirection,
  onPress,
  sourceHintLabel = "Nguồn",
  style,
  testID,
}: KpiMetricTileProps): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();

  const resolveDeltaColor = (): string => {
    switch (deltaTone) {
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
      default:
        return colors.ink.muted;
    }
  };

  const directionPrefix =
    deltaDirection === "up"
      ? "▲ "
      : deltaDirection === "down"
        ? "▼ "
        : deltaDirection === "flat"
          ? "• "
          : "";

  const deltaColor = resolveDeltaColor();
  const deltaHasProse = Boolean(deltaText && /[A-Za-zÀ-ỹ]/.test(deltaText));

  const body = (
    <>
      <View style={[styles.headerRow, { gap: spacing["1_5"] }]}>
        <Text
          numberOfLines={2}
          style={{
            color: colors.ink.muted,
            fontFamily: typography.fontFamily.sansPrimary,
            fontSize: typography.scale.caption.fontSize,
            lineHeight: typography.scale.caption.lineHeight,
            fontWeight: "600",
            flex: 1,
            flexShrink: 1,
          }}
        >
          {label}
        </Text>
        {onPress ? (
          <View style={[styles.sourceChip, { gap: 3 }]}>
            <FileCheckIcon size={13} color={colors.brand.accentInk} />
            <Text
              style={{
                color: colors.brand.accentInk,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.caption.fontSize,
                fontWeight: "600",
              }}
            >
              {sourceHintLabel}
            </Text>
          </View>
        ) : null}
      </View>

      <Text
        testID={testID ? `${testID}-value` : undefined}
        numberOfLines={1}
        selectable={!onPress}
        style={[
          TABULAR_NUMS_STYLE,
          {
            color: colors.ink.primary,
            fontFamily: typography.fontFamily.monoPrimary,
            fontSize: typography.scale.monoKpi.fontSize,
            lineHeight: typography.scale.monoKpi.lineHeight,
            fontWeight: "700",
            marginTop: spacing["1_5"],
          },
        ]}
      >
        {value}
      </Text>

      {deltaText ? (
        <Text
          testID={testID ? `${testID}-delta` : undefined}
          numberOfLines={1}
          style={[
            TABULAR_NUMS_STYLE,
            {
              color: deltaColor,
              fontFamily: deltaHasProse
                ? typography.fontFamily.sansPrimary
                : typography.fontFamily.monoPrimary,
              fontSize: typography.scale.caption.fontSize,
              lineHeight: typography.scale.caption.lineHeight,
              fontWeight: "600",
              marginTop: spacing[1],
            },
          ]}
        >
          {`${directionPrefix}${deltaText}`}
        </Text>
      ) : null}

      {subtitle ? (
        <Text
          numberOfLines={2}
          style={{
            color: colors.ink.subtle,
            fontFamily: typography.fontFamily.sansPrimary,
            fontSize: typography.scale.caption.fontSize,
            lineHeight: typography.scale.caption.lineHeight,
            marginTop: spacing[1],
          }}
        >
          {subtitle}
        </Text>
      ) : null}
    </>
  );

  if (onPress) {
    return (
      <Pressable
        testID={testID}
        onPress={onPress}
        accessibilityRole="button"
        accessibilityLabel={`${label}: ${value}${deltaText ? `, biến động ${deltaText}` : ""}`}
        accessibilityHint="Chạm để mở ngăn kéo truy nguồn dữ liệu và công thức"
        style={({ pressed }) => [
          styles.tile,
          {
            backgroundColor: pressed ? colors.surface.surfaceHover : colors.surface.surface,
            borderColor: colors.border.default,
            borderRadius: radius.md,
            padding: spacing.semantic.cardPadding,
          },
          style,
        ]}
      >
        {body}
      </Pressable>
    );
  }

  return (
    <View
      testID={testID}
      style={[
        styles.tile,
        {
          backgroundColor: colors.surface.surface,
          borderColor: colors.border.default,
          borderRadius: radius.md,
          padding: spacing.semantic.cardPadding,
        },
        style,
      ]}
    >
      {body}
    </View>
  );
}

const styles = StyleSheet.create({
  tile: {
    minHeight: 44,
    borderWidth: 1,
    borderCurve: "continuous",
  },
  headerRow: {
    flexDirection: "row",
    alignItems: "flex-start",
    justifyContent: "space-between",
  },
  sourceChip: {
    flexDirection: "row",
    alignItems: "center",
  },
});
