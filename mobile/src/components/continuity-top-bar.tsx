import React, { useContext } from "react";
import {
  Pressable,
  StyleSheet,
  Text,
  View,
  useWindowDimensions,
} from "react-native";
import { useRouter, type Href } from "expo-router";
import { SafeAreaInsetsContext } from "react-native-safe-area-context";

import { useOptionalOverlays } from "@/screens/overlays/overlay-provider";
import { useTheme } from "@/theme/theme-context";
import { TABULAR_NUMS_STYLE } from "@/utils/format-vn";
import { ContextPill } from "./context-pill";
import { ArrowLeftIcon, BellIcon, SearchIcon } from "./icons";

const ZERO_INSETS = { top: 0, bottom: 0, left: 0, right: 0 };

export interface ContinuityTopBarProps {
  readonly variant?: "root" | "push";
  readonly title?: string;
  readonly subtitle?: string;
  readonly unreadAlertsCount?: number;
  readonly showContextPill?: boolean;
  readonly showSearch?: boolean;
  readonly showAlerts?: boolean;
  readonly onBack?: () => void;
  readonly onPressContext?: () => void;
  readonly onPressSearch?: () => void;
  readonly onPressAlerts?: () => void;
  readonly rightExtra?: React.ReactNode;
  readonly testID?: string;
}

export function ContinuityTopBar({
  variant = "root",
  title,
  subtitle,
  unreadAlertsCount = 0,
  showContextPill = true,
  showSearch = true,
  showAlerts = true,
  onBack,
  onPressContext,
  onPressSearch,
  onPressAlerts,
  rightExtra,
  testID,
}: ContinuityTopBarProps): React.ReactElement {
  const router = useRouter();
  const { width } = useWindowDimensions();
  const insets = useContext(SafeAreaInsetsContext) ?? ZERO_INSETS;
  const { colors, platform, radius, spacing, typography, zIndex } = useTheme();
  const overlays = useOptionalOverlays();
  const handleContextPress = onPressContext ?? overlays?.openContextSheet;
  const handleSearchPress = onPressSearch ?? overlays?.openCommandSearch;

  const maxScale = typography.numericRules.dynamicType.chromeMaxScale;
  const isCompactPhone = width <= platform.breakpoints.compactPhone + 8;

  const handleBack = () => {
    if (onBack) {
      onBack();
      return;
    }
    if (router.canGoBack()) {
      router.back();
    } else {
      router.replace("/" as Href);
    }
  };

  const handleAlertsPress = () => {
    if (onPressAlerts) {
      onPressAlerts();
      return;
    }
    router.push("/alerts" as Href);
  };

  const badgeLabel =
    unreadAlertsCount > 99 ? "99+" : unreadAlertsCount > 0 ? String(unreadAlertsCount) : null;

  return (
    <View
      testID={testID ?? "continuity-top-bar"}
      style={[
        styles.wrapper,
        {
          paddingTop: insets.top,
          backgroundColor: colors.surface.surface,
          borderBottomColor: colors.border.default,
          zIndex: zIndex.topBar,
        },
      ]}
    >
      <View
        style={[
          styles.bar,
          {
            height: platform.chrome.topBarHeight,
            paddingHorizontal: isCompactPhone
              ? spacing.semantic.gutterCompact375
              : spacing.semantic.gutterStandard390,
            gap: spacing[2],
          },
        ]}
      >
        <View style={[styles.leftCluster, { gap: spacing[2] }]}>
          {variant === "push" ? (
            <>
              <Pressable
                testID="top-bar-back-btn"
                onPress={handleBack}
                accessibilityRole="button"
                accessibilityLabel="Quay lại"
                style={({ pressed }) => [
                  styles.iconBtn,
                  {
                    borderRadius: radius.md,
                    backgroundColor: pressed ? colors.surface.surfaceHover : "transparent",
                  },
                ]}
              >
                <ArrowLeftIcon size={20} color={colors.ink.primary} />
              </Pressable>
              <View style={styles.pushTitleWrap}>
                <Text
                  numberOfLines={1}
                  maxFontSizeMultiplier={maxScale}
                  style={{
                    color: colors.ink.primary,
                    fontFamily: typography.fontFamily.sansPrimary,
                    fontSize: typography.scale.sectionTitle.fontSize,
                    lineHeight: typography.scale.sectionTitle.lineHeight,
                    fontWeight: "700",
                  }}
                >
                  {title ?? "Chi tiết"}
                </Text>
                {subtitle ? (
                  <Text
                    numberOfLines={1}
                    maxFontSizeMultiplier={maxScale}
                    style={{
                      color: colors.ink.muted,
                      fontFamily: typography.fontFamily.sansPrimary,
                      fontSize: typography.scale.caption.fontSize,
                      lineHeight: typography.scale.caption.lineHeight,
                    }}
                  >
                    {subtitle}
                  </Text>
                ) : null}
              </View>
            </>
          ) : (
            <View style={[styles.brandCluster, { gap: spacing["1_5"] }]}>
              <View
                style={[
                  styles.brandMark,
                  {
                    backgroundColor: colors.brand.primary,
                    borderRadius: radius.md,
                  },
                ]}
              >
                <Text
                  maxFontSizeMultiplier={maxScale}
                  style={[
                    TABULAR_NUMS_STYLE,
                    {
                      color: colors.brand.primaryForeground,
                      fontFamily: typography.fontFamily.monoPrimary,
                      fontSize: typography.scale.label.fontSize,
                      fontWeight: "700",
                    },
                  ]}
                >
                  FI
                </Text>
              </View>
              <Text
                numberOfLines={1}
                maxFontSizeMultiplier={maxScale}
                style={{
                  color: colors.ink.primary,
                  fontFamily: typography.fontFamily.sansPrimary,
                  fontSize: typography.scale.sectionTitle.fontSize,
                  lineHeight: typography.scale.sectionTitle.lineHeight,
                  fontWeight: "700",
                }}
              >
                {title ?? "FinIntel"}
              </Text>
            </View>
          )}
        </View>

        <View style={[styles.rightCluster, { gap: spacing[1] }]}>
          {showContextPill ? (
            <ContextPill onPress={handleContextPress} testID="top-bar-context-pill" />
          ) : null}

          {showSearch ? (
            <Pressable
              testID="top-bar-search-btn"
              onPress={handleSearchPress}
              hitSlop={!isCompactPhone ? { top: 4, bottom: 4, left: 0, right: 0 } : undefined}
              accessibilityRole="button"
              accessibilityLabel="Tìm kiếm doanh nghiệp hoặc mở bảng lệnh"
              style={({ pressed }) => [
                isCompactPhone ? styles.iconBtn : styles.searchComboBtn,
                {
                  borderRadius: radius.md,
                  backgroundColor: pressed ? colors.surface.surfaceHover : colors.surface.surfaceMuted,
                  borderColor: colors.border.default,
                  paddingHorizontal: isCompactPhone ? 0 : spacing[2],
                  gap: spacing[1],
                },
              ]}
            >
              <SearchIcon size={18} color={colors.ink.primary} />
              {!isCompactPhone ? (
                <Text
                  maxFontSizeMultiplier={maxScale}
                  style={[
                    TABULAR_NUMS_STYLE,
                    {
                      color: colors.ink.subtle,
                      fontFamily: typography.fontFamily.monoPrimary,
                      fontSize: typography.scale.caption.fontSize,
                      fontWeight: "600",
                    },
                  ]}
                >
                  ⌘K
                </Text>
              ) : null}
            </Pressable>
          ) : null}

          {showAlerts ? (
            <Pressable
              testID="top-bar-alerts-btn"
              onPress={handleAlertsPress}
              accessibilityRole="button"
              accessibilityLabel={
                unreadAlertsCount > 0
                  ? `Thông báo cảnh báo, ${unreadAlertsCount} chưa đọc`
                  : "Thông báo cảnh báo"
              }
              style={({ pressed }) => [
                styles.iconBtn,
                {
                  borderRadius: radius.md,
                  backgroundColor: pressed ? colors.surface.surfaceHover : "transparent",
                },
              ]}
            >
              <BellIcon size={19} color={colors.ink.primary} />
              {badgeLabel ? (
                <View
                  testID="top-bar-alerts-badge"
                  style={[
                    styles.alertBadge,
                    {
                      backgroundColor: colors.risk.highSoft,
                      borderColor: colors.risk.high,
                      borderRadius: radius.pill,
                    },
                  ]}
                >
                  <Text
                    maxFontSizeMultiplier={1.1}
                    style={[
                      TABULAR_NUMS_STYLE,
                      {
                        color: colors.risk.high,
                        fontFamily: typography.fontFamily.monoPrimary,
                        // optical: 9.5px micro-badge counter inside 18px alert pill
                        fontSize: 9.5,
                        lineHeight: 12,
                        fontWeight: "700",
                      },
                    ]}
                  >
                    {badgeLabel}
                  </Text>
                </View>
              ) : null}
            </Pressable>
          ) : null}

          {rightExtra}
        </View>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  wrapper: {
    borderBottomWidth: 1,
    width: "100%",
  },
  bar: {
    width: "100%",
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
  },
  leftCluster: {
    flexDirection: "row",
    alignItems: "center",
    flex: 1,
    flexShrink: 1,
    minWidth: 0,
  },
  brandCluster: {
    flexDirection: "row",
    alignItems: "center",
    flexShrink: 1,
  },
  brandMark: {
    width: 28,
    height: 28,
    borderCurve: "continuous",
    alignItems: "center",
    justifyContent: "center",
  },
  pushTitleWrap: {
    flex: 1,
    flexShrink: 1,
    minWidth: 0,
  },
  rightCluster: {
    flexDirection: "row",
    alignItems: "center",
    flexShrink: 0,
  },
  iconBtn: {
    width: 44,
    height: 44,
    borderCurve: "continuous",
    alignItems: "center",
    justifyContent: "center",
  },
  searchComboBtn: {
    minWidth: 44,
    height: 36,
    marginVertical: 4,
    borderWidth: 1,
    borderCurve: "continuous",
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "center",
  },
  alertBadge: {
    position: "absolute",
    top: 6,
    right: 5,
    minWidth: 16,
    height: 16,
    paddingHorizontal: 3,
    borderWidth: 1.5,
    alignItems: "center",
    justifyContent: "center",
  },
});
