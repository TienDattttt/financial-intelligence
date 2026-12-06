import React from "react";
import { Pressable, StyleSheet, Text, View, type StyleProp, type ViewStyle } from "react-native";

import { useTheme } from "@/theme/theme-context";
import { ChevronRightIcon, CloseIcon, FileCheckIcon } from "./icons";

export interface DesktopHandoffBannerProps {
  readonly ticker?: string | null;
  readonly routeLabel?: string | null;
  readonly updatedAtLabel?: string | null;
  readonly visible?: boolean;
  readonly onResume: () => void;
  readonly onDismiss?: () => void;
  readonly style?: StyleProp<ViewStyle>;
  readonly testID?: string;
}

export function DesktopHandoffBanner({
  ticker,
  routeLabel,
  updatedAtLabel,
  visible = true,
  onResume,
  onDismiss,
  style,
  testID,
}: DesktopHandoffBannerProps): React.ReactElement | null {
  const { colors, radius, spacing, typography } = useTheme();

  if (!visible) {
    return null;
  }

  const contextSummary = [
    ticker ? `Mã ${ticker.toUpperCase()}` : null,
    routeLabel || null,
    updatedAtLabel || null,
  ]
    .filter((part): part is string => Boolean(part))
    .join(" · ");

  return (
    <View
      testID={testID ?? "desktop-handoff-banner"}
      style={[
        styles.banner,
        {
          backgroundColor: colors.brand.accentSoft,
          borderColor: colors.border.strong,
          borderRadius: radius.lg,
          padding: spacing[3],
          gap: spacing["2_5"],
        },
        style,
      ]}
    >
      <Pressable
        testID={testID ? `${testID}-resume` : "desktop-handoff-resume"}
        onPress={onResume}
        accessibilityRole="button"
        accessibilityLabel={`Tiếp tục phiên làm việc từ FinIntel Web${contextSummary ? `: ${contextSummary}` : ""}`}
        style={({ pressed }) => [
          styles.mainPressArea,
          {
            gap: spacing["2_5"],
            opacity: pressed ? 0.8 : 1,
          },
        ]}
      >
        <View
          style={[
            styles.iconBox,
            {
              backgroundColor: colors.surface.surface,
              borderColor: colors.border.default,
              borderRadius: radius.md,
            },
          ]}
        >
          <FileCheckIcon size={18} color={colors.brand.accentInk} />
        </View>

        <View style={styles.textWrap}>
          <Text
            numberOfLines={1}
            style={{
              color: colors.ink.primary,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.cardTitle.fontSize,
              lineHeight: typography.scale.cardTitle.lineHeight,
              fontWeight: "600",
            }}
          >
            Tiếp tục từ FinIntel Web
          </Text>
          {contextSummary ? (
            <Text
              numberOfLines={2}
              style={{
                color: colors.ink.muted,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.bodyCompact.fontSize,
                lineHeight: typography.scale.bodyCompact.lineHeight,
              }}
            >
              {contextSummary}
            </Text>
          ) : null}
        </View>

        <View style={[styles.actionLabelRow, { gap: spacing[1] }]}>
          <Text
            style={{
              color: colors.brand.accentInk,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.label.fontSize,
              fontWeight: "600",
            }}
          >
            Mở tiếp
          </Text>
          <ChevronRightIcon size={15} color={colors.brand.accentInk} />
        </View>
      </Pressable>

      {onDismiss ? (
        <Pressable
          testID={testID ? `${testID}-dismiss` : "desktop-handoff-dismiss"}
          onPress={onDismiss}
          accessibilityRole="button"
          accessibilityLabel="Ẩn thông báo khôi phục phiên từ web"
          style={({ pressed }) => [
            styles.dismissBtn,
            {
              borderRadius: radius.md,
              backgroundColor: pressed ? colors.surface.surfaceHover : "transparent",
            },
          ]}
        >
          <CloseIcon size={16} color={colors.ink.muted} />
        </Pressable>
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  banner: {
    flexDirection: "row",
    alignItems: "center",
    borderWidth: 1,
    borderCurve: "continuous",
  },
  mainPressArea: {
    flex: 1,
    minHeight: 44,
    flexDirection: "row",
    alignItems: "center",
  },
  iconBox: {
    width: 34,
    height: 34,
    borderWidth: 1,
    borderCurve: "continuous",
    alignItems: "center",
    justifyContent: "center",
  },
  textWrap: {
    flex: 1,
    flexShrink: 1,
    minWidth: 0,
  },
  actionLabelRow: {
    flexDirection: "row",
    alignItems: "center",
  },
  dismissBtn: {
    width: 44,
    height: 44,
    borderCurve: "continuous",
    alignItems: "center",
    justifyContent: "center",
  },
});
