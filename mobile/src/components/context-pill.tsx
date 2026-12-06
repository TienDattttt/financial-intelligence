import React from "react";
import { Pressable, StyleSheet, Text, View, type StyleProp, type ViewStyle } from "react-native";

import { useGlobalContext, type StatementScope } from "@/context/global-context";
import { useTheme } from "@/theme/theme-context";
import { TABULAR_NUMS_STYLE, formatCompactPeriodVi } from "@/utils/format-vn";
import { ChevronDownIcon } from "./icons";

export interface ContextPillProps {
  readonly onPress?: () => void;
  readonly scopeOverride?: StatementScope;
  readonly periodLabelOverride?: string;
  readonly style?: StyleProp<ViewStyle>;
  readonly testID?: string;
}

export function ContextPill({
  onPress,
  scopeOverride,
  periodLabelOverride,
  style,
  testID,
}: ContextPillProps): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const globalCtx = useGlobalContext();

  const activeScope = scopeOverride ?? globalCtx.scope;
  const scopeShort = activeScope === "SEPARATE" ? "CTM" : "HN";
  const periodText =
    periodLabelOverride ??
    (globalCtx.periodEndDate
      ? formatCompactPeriodVi(globalCtx.periodEndDate, globalCtx.periodType)
      : globalCtx.periodLabel);

  const hasFreshSnapshot = Boolean(globalCtx.freshness?.bctc_snapshot_id);
  const maxScale = typography.numericRules.dynamicType.chromeMaxScale;

  return (
    <Pressable
      testID={testID ?? "global-context-pill"}
      onPress={onPress}
      hitSlop={{ top: 6, bottom: 6, left: 4, right: 4 }}
      pressRetentionOffset={{ top: 8, bottom: 8, left: 6, right: 6 }}
      accessibilityRole="button"
      accessibilityLabel={`Bối cảnh dữ liệu: ${
        activeScope === "SEPARATE" ? "Công ty mẹ" : "Hợp nhất"
      }, kỳ ${periodText}. Chạm để thay đổi.`}
      style={({ pressed }) => [
        styles.pill,
        {
          backgroundColor: pressed ? colors.surface.surfaceHover : colors.brand.accentSoft,
          borderColor: colors.border.strong,
          borderRadius: radius.pill,
          paddingHorizontal: spacing["2_5"],
          gap: spacing["1_5"],
        },
        style,
      ]}
    >
      <View
        style={[
          styles.freshDot,
          {
            backgroundColor: hasFreshSnapshot ? colors.market.up : colors.brand.accentInk,
            borderRadius: radius.pill,
          },
        ]}
      />
      <Text
        numberOfLines={1}
        maxFontSizeMultiplier={maxScale}
        style={[
          TABULAR_NUMS_STYLE,
          {
            color: colors.brand.accentInk,
            fontFamily: typography.fontFamily.monoPrimary,
            fontSize: typography.scale.label.fontSize,
            lineHeight: typography.scale.label.lineHeight,
            fontWeight: "600",
            flexShrink: 1,
          },
        ]}
      >
        {scopeShort} · {periodText}
      </Text>
      <ChevronDownIcon size={14} color={colors.brand.accentInk} />
    </Pressable>
  );
}

const styles = StyleSheet.create({
  pill: {
    minHeight: 32,
    maxWidth: 150,
    flexDirection: "row",
    alignItems: "center",
    borderWidth: 1,
  },
  freshDot: {
    width: 6,
    height: 6,
  },
});
