import React from "react";
import {
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  View,
  type StyleProp,
  type ViewStyle,
} from "react-native";

import { useTheme } from "@/theme/theme-context";
import { TABULAR_NUMS_STYLE } from "@/utils/format-vn";
import { triggerTabSwitchHaptic } from "@/utils/haptics";

export interface TabOption<T extends string = string> {
  readonly key: T;
  readonly label: string;
  readonly badge?: string | number;
  readonly testID?: string;
  readonly accessibilityLabel?: string;
}

export interface SegmentedTabsProps<T extends string = string> {
  readonly options: readonly TabOption<T>[];
  readonly value: T;
  readonly onChange: (key: T) => void;
  readonly style?: StyleProp<ViewStyle>;
  readonly testID?: string;
}

export function SegmentedTabs<T extends string = string>({
  options,
  value,
  onChange,
  style,
  testID,
}: SegmentedTabsProps<T>): React.ReactElement {
  const { colors, mode, radius, spacing, typography } = useTheme();
  const maxScale = typography.numericRules.dynamicType.chromeMaxScale;
  const activeBackgroundColor =
    mode === "dark" ? colors.brand.accentSoft : colors.surface.surface;
  const activeBorderColor =
    mode === "dark" ? colors.brand.accentInk : colors.border.default;

  return (
    <View
      testID={testID}
      accessibilityRole="tablist"
      style={[
        styles.segmentedContainer,
        {
          backgroundColor: colors.surface.surfaceMuted,
          borderColor: colors.border.default,
          borderRadius: radius.md,
          padding: 3,
          gap: 3,
        },
        style,
      ]}
    >
      {options.map((option) => {
        const isActive = option.key === value;
        return (
          <Pressable
            key={option.key}
            testID={option.testID ?? (testID ? `${testID}-${option.key}` : undefined)}
            onPress={() => {
              if (!isActive) {
                void triggerTabSwitchHaptic();
                onChange(option.key);
              }
            }}
            hitSlop={{ top: 4, bottom: 4 }}
            accessibilityRole="tab"
            accessibilityLabel={option.accessibilityLabel ?? option.label}
            accessibilityState={{ selected: isActive }}
            style={({ pressed }) => [
              styles.segmentItem,
              {
                backgroundColor: isActive
                  ? activeBackgroundColor
                  : pressed
                    ? colors.surface.surfaceHover
                    : "transparent",
                borderColor: isActive ? activeBorderColor : "transparent",
                borderRadius: radius.sm,
                paddingHorizontal: spacing[2],
                gap: spacing[1],
              },
            ]}
          >
            <Text
              numberOfLines={1}
              maxFontSizeMultiplier={maxScale}
              style={{
                color: isActive ? colors.brand.accentInk : colors.ink.muted,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.label.fontSize,
                lineHeight: typography.scale.label.lineHeight,
                fontWeight: isActive ? "700" : "600",
                flexShrink: 1,
              }}
            >
              {option.label}
            </Text>
            {option.badge !== undefined ? (
              <Text
                maxFontSizeMultiplier={maxScale}
                style={[
                  TABULAR_NUMS_STYLE,
                  {
                    color: isActive ? colors.brand.accentInk : colors.ink.subtle,
                    fontFamily: typography.fontFamily.monoPrimary,
                    fontSize: typography.scale.caption.fontSize,
                    fontWeight: "600",
                  },
                ]}
              >
                {String(option.badge)}
              </Text>
            ) : null}
          </Pressable>
        );
      })}
    </View>
  );
}

export interface ScrollablePillTabsProps<T extends string = string> {
  readonly options: readonly TabOption<T>[];
  readonly value: T;
  readonly onChange: (key: T) => void;
  readonly style?: StyleProp<ViewStyle>;
  readonly testID?: string;
}

export function ScrollablePillTabs<T extends string = string>({
  options,
  value,
  onChange,
  style,
  testID,
}: ScrollablePillTabsProps<T>): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const maxScale = typography.numericRules.dynamicType.chromeMaxScale;

  return (
    <ScrollView
      testID={testID}
      horizontal
      showsHorizontalScrollIndicator={false}
      accessibilityRole="tablist"
      style={[styles.pillScrollView, style]}
      contentContainerStyle={[styles.pillListContent, { gap: spacing[2] }]}
    >
      {options.map((option) => {
        const isActive = option.key === value;
        return (
          <Pressable
            key={option.key}
            testID={option.testID ?? (testID ? `${testID}-${option.key}` : undefined)}
            onPress={() => {
              if (!isActive) {
                void triggerTabSwitchHaptic();
                onChange(option.key);
              }
            }}
            hitSlop={{ top: 6, bottom: 6 }}
            accessibilityRole="tab"
            accessibilityLabel={option.accessibilityLabel ?? option.label}
            accessibilityState={{ selected: isActive }}
            style={({ pressed }) => [
              styles.pillItem,
              {
                backgroundColor: isActive
                  ? colors.brand.accentSoft
                  : pressed
                    ? colors.surface.surfaceHover
                    : colors.surface.surface,
                borderColor: isActive ? colors.brand.accentInk : colors.border.default,
                borderRadius: radius.pill,
                paddingHorizontal: spacing[3],
                gap: spacing["1_5"],
              },
            ]}
          >
            <Text
              numberOfLines={1}
              maxFontSizeMultiplier={maxScale}
              style={{
                color: isActive ? colors.brand.accentInk : colors.ink.muted,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.label.fontSize,
                lineHeight: typography.scale.label.lineHeight,
                fontWeight: isActive ? "700" : "600",
              }}
            >
              {option.label}
            </Text>
            {option.badge !== undefined ? (
              <Text
                maxFontSizeMultiplier={maxScale}
                style={[
                  TABULAR_NUMS_STYLE,
                  {
                    color: isActive ? colors.brand.accentInk : colors.ink.subtle,
                    fontFamily: typography.fontFamily.monoPrimary,
                    fontSize: typography.scale.caption.fontSize,
                    fontWeight: "600",
                  },
                ]}
              >
                {String(option.badge)}
              </Text>
            ) : null}
          </Pressable>
        );
      })}
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  segmentedContainer: {
    flexDirection: "row",
    alignItems: "center",
    borderWidth: 1,
    borderCurve: "continuous",
  },
  segmentItem: {
    flex: 1,
    minHeight: 38,
    minWidth: 44,
    borderWidth: 1,
    borderCurve: "continuous",
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "center",
  },
  pillScrollView: {
    flexGrow: 0,
    flexShrink: 0,
  },
  pillListContent: {
    flexDirection: "row",
    alignItems: "center",
    paddingVertical: 4,
  },
  pillItem: {
    minHeight: 32,
    minWidth: 44,
    borderWidth: 1,
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "center",
  },
});
