import React, { useContext } from "react";
import { StyleSheet, Text, View } from "react-native";
import { useRouter } from "expo-router";
import { SafeAreaInsetsContext } from "react-native-safe-area-context";

import { ArrowLeftIcon, Button, SearchIcon } from "@/components";
import { useTheme } from "@/theme/theme-context";

const ZERO_INSETS = { top: 0, bottom: 0, left: 0, right: 0 };

export function NotFoundScreen(): React.ReactElement {
  const router = useRouter();
  const { colors, radius, spacing, typography } = useTheme();
  const insets = useContext(SafeAreaInsetsContext) ?? ZERO_INSETS;
  const canGoBack = typeof router.canGoBack === "function" ? router.canGoBack() : false;

  return (
    <View
      testID="route-not-found-screen"
      style={[
        styles.container,
        {
          backgroundColor: colors.surface.canvas,
          paddingTop: insets.top + spacing[6],
          paddingBottom: insets.bottom + spacing[6],
          paddingHorizontal: spacing[4],
        },
      ]}
    >
      <View
        style={[
          styles.card,
          {
            backgroundColor: colors.surface.surface,
            borderColor: colors.border.default,
            borderRadius: radius.xl,
            padding: spacing[6],
            gap: spacing[3],
          },
        ]}
      >
        <View
          style={[
            styles.iconCircle,
            {
              backgroundColor: colors.brand.accentSoft,
              borderRadius: radius.pill,
            },
          ]}
        >
          <SearchIcon size={24} color={colors.brand.accentInk} />
        </View>

        <View
          style={[
            styles.codeBadge,
            {
              backgroundColor: colors.surface.surfaceMuted,
              borderColor: colors.border.default,
              borderRadius: radius.pill,
              paddingHorizontal: spacing["2_5"],
              paddingVertical: spacing[1],
            },
          ]}
        >
          <Text
            style={{
              color: colors.brand.accentInk,
              fontFamily: typography.fontFamily.monoPrimary,
              fontSize: typography.scale.monoBadge.fontSize,
              lineHeight: typography.scale.monoBadge.lineHeight,
              fontWeight: "700",
              letterSpacing: typography.scale.monoBadge.letterSpacing,
            }}
          >
            404 · KHÔNG TÌM THẤY TRANG
          </Text>
        </View>

        <Text
          accessibilityRole="header"
          style={{
            color: colors.ink.primary,
            fontFamily: typography.fontFamily.sansPrimary,
            fontSize: typography.scale.screenTitle.fontSize,
            lineHeight: typography.scale.screenTitle.lineHeight,
            fontWeight: "700",
            letterSpacing: typography.scale.screenTitle.letterSpacing,
            textAlign: "center",
          }}
        >
          Không tìm thấy trang
        </Text>

        <Text
          style={{
            color: colors.ink.muted,
            fontFamily: typography.fontFamily.sansPrimary,
            fontSize: typography.scale.bodyCompact.fontSize,
            lineHeight: typography.scale.bodyCompact.lineHeight,
            textAlign: "center",
          }}
        >
          Đường dẫn bạn vừa mở không tồn tại hoặc đã được chuyển sang mục khác trong FinIntel.
        </Text>

        <View style={[styles.actions, { marginTop: spacing[2], gap: spacing[2] }]}>
          <Button
            testID="route-not-found-home-btn"
            title="Quay về Tổng quan"
            variant="primary"
            fullWidth
            onPress={() => router.replace("/")}
          />
          {canGoBack ? (
            <Button
              testID="route-not-found-back-btn"
              title="Quay lại trang trước"
              variant="secondary"
              fullWidth
              leftIcon={<ArrowLeftIcon size={18} color={colors.ink.primary} />}
              onPress={() => router.back()}
            />
          ) : null}
        </View>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    flex: 1,
    alignItems: "center",
    justifyContent: "center",
  },
  card: {
    width: "100%",
    maxWidth: 420,
    borderWidth: 1,
    borderCurve: "continuous",
    alignItems: "center",
  },
  iconCircle: {
    width: 52,
    height: 52,
    alignItems: "center",
    justifyContent: "center",
  },
  codeBadge: {
    borderWidth: 1,
    borderCurve: "continuous",
  },
  actions: {
    width: "100%",
  },
});
