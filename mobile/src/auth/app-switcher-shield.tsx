import React from "react";
import { Modal, Platform, StyleSheet, Text, View } from "react-native";
import Svg, { Path, Rect } from "react-native-svg";

import { useTheme } from "@/theme/theme-context";

export interface AppSwitcherShieldProps {
  readonly visible: boolean;
  /**
   * Render inside a dedicated native `<Modal>` window so other modals or sheets
   * cannot paint above the privacy veil. Set to `false` when already nested inside
   * a top-level native lock modal to prevent nested UIKit modal conflicts on iOS.
   */
  readonly useModal?: boolean;
}

/**
 * Opaque privacy veil rendered immediately when `AppState !== "active"` for signed-in sessions
 * so iOS/Android App Switcher snapshots never expose portfolio, watchlist, or dossier data.
 */
export function AppSwitcherShield({
  visible,
  useModal = Platform.OS !== "web",
}: AppSwitcherShieldProps): React.ReactElement | null {
  const { colors, radius, spacing, typography, zIndex } = useTheme();

  if (!visible) {
    return null;
  }

  const content = (
    <View
      testID="app-switcher-shield"
      pointerEvents="auto"
      accessibilityViewIsModal
      importantForAccessibility="yes"
      accessibilityLabel="Màn hình bảo vệ quyền riêng tư FinIntel"
      style={[
        useModal ? styles.modalFill : StyleSheet.absoluteFillObject,
        styles.overlay,
        {
          backgroundColor: colors.surface.canvas,
          zIndex: zIndex.modal + 10,
          padding: spacing[6],
        },
      ]}
    >
      <View
        style={[
          styles.badgeBox,
          {
            backgroundColor: colors.brand.primary,
            borderRadius: radius.xl,
          },
        ]}
      >
        <Svg width={28} height={28} viewBox="0 0 24 24" fill="none">
          <Rect
            x={5}
            y={11}
            width={14}
            height={10}
            rx={2.5}
            stroke={colors.brand.primaryForeground}
            strokeWidth={1.8}
          />
          <Path
            d="M8 11V7.5a4 4 0 0 1 8 0V11"
            stroke={colors.brand.primaryForeground}
            strokeWidth={1.8}
            strokeLinecap="round"
          />
        </Svg>
      </View>
      <Text
        style={[
          styles.title,
          {
            color: colors.ink.primary,
            fontFamily: typography.fontFamily.sansPrimary,
            fontSize: typography.scale.screenTitle.fontSize,
            lineHeight: typography.scale.screenTitle.lineHeight,
            marginTop: spacing[4],
          },
        ]}
      >
        FinIntel Continuity
      </Text>
      <Text
        style={[
          styles.subtitle,
          {
            color: colors.ink.muted,
            fontFamily: typography.fontFamily.sansPrimary,
            fontSize: typography.scale.bodyCompact.fontSize,
            lineHeight: typography.scale.bodyCompact.lineHeight,
            marginTop: spacing["1_5"],
          },
        ]}
      >
        Dữ liệu phiên làm việc đang được ẩn để bảo vệ quyền riêng tư
      </Text>
    </View>
  );

  if (useModal) {
    return (
      <Modal
        visible
        transparent={false}
        presentationStyle="overFullScreen"
        statusBarTranslucent
        navigationBarTranslucent
        animationType="none"
        onRequestClose={() => {
          // Non-dismissable while AppState !== "active".
        }}
      >
        {content}
      </Modal>
    );
  }

  return content;
}

const styles = StyleSheet.create({
  modalFill: {
    flex: 1,
  },
  overlay: {
    alignItems: "center",
    justifyContent: "center",
  },
  badgeBox: {
    width: 60,
    height: 60,
    alignItems: "center",
    justifyContent: "center",
  },
  title: {
    fontWeight: "700",
    textAlign: "center",
  },
  subtitle: {
    textAlign: "center",
    maxWidth: 280,
  },
});
