import React from "react";
import { Modal, Platform, Pressable, ScrollView, StyleSheet, Text, View } from "react-native";

import { PDPL_PURPOSES_VI } from "@/compliance/legal";
import { Button, ShieldLockIcon } from "@/components";
import { useReducedMotion, useTheme } from "@/theme/theme-context";

export interface PdplAlertConsentModalProps {
  readonly visible: boolean;
  readonly loading?: boolean;
  readonly errorMessage?: string | null;
  readonly onAccept: () => void;
  readonly onCancel: () => void;
}

export function PdplAlertConsentModal({
  visible,
  loading = false,
  errorMessage,
  onAccept,
  onCancel,
}: PdplAlertConsentModalProps): React.ReactElement {
  const { colors, radius, spacing, typography, zIndex } = useTheme();
  const reducedMotion = useReducedMotion();
  const purposeMeta = PDPL_PURPOSES_VI.ALERT_NOTIFICATIONS;

  return (
    <Modal
      transparent
      statusBarTranslucent
      navigationBarTranslucent
      visible={visible}
      animationType={Platform.OS === "web" || reducedMotion ? "none" : "fade"}
      onRequestClose={loading ? undefined : onCancel}
    >
      <View
        style={[
          styles.overlay,
          {
            backgroundColor: colors.surface.scrim,
            padding: spacing[4],
            zIndex: zIndex.modal,
          },
        ]}
      >
        <Pressable
          onPress={loading ? undefined : onCancel}
          accessibilityRole="button"
          accessibilityLabel="Đóng thông báo bảo vệ dữ liệu"
          style={StyleSheet.absoluteFillObject}
        />

        <ScrollView
          style={styles.modalScroll}
          contentContainerStyle={styles.modalScrollContent}
          bounces={false}
          showsVerticalScrollIndicator={false}
        >
          <View
            testID="s18-pdpl-consent-modal"
            accessibilityViewIsModal
            style={[
              styles.card,
              {
                backgroundColor: colors.surface.surface,
                borderColor: colors.border.strong,
                borderRadius: radius.xl,
                padding: spacing[4],
                gap: spacing[3],
              },
            ]}
          >
          <View style={[styles.headerRow, { gap: spacing["2_5"] }]}>
            <View
              style={[
                styles.iconBadge,
                {
                  backgroundColor: colors.brand.accentSoft,
                  borderRadius: radius.pill,
                },
              ]}
            >
              <ShieldLockIcon size={20} color={colors.brand.accentInk} />
            </View>
            <View style={styles.titleCol}>
              <Text
                style={{
                  color: colors.ink.primary,
                  fontFamily: typography.fontFamily.sansPrimary,
                  fontSize: typography.scale.sectionTitle.fontSize,
                  lineHeight: typography.scale.sectionTitle.lineHeight,
                  fontWeight: "700",
                }}
              >
                Đồng thuận Thông báo Cảnh báo
              </Text>
              <Text
                style={{
                  color: colors.ink.muted,
                  fontFamily: typography.fontFamily.sansPrimary,
                  fontSize: typography.scale.caption.fontSize,
                  fontWeight: "600",
                }}
              >
                Luật Bảo vệ dữ liệu cá nhân 91/2025/QH15
              </Text>
            </View>
          </View>

          <View
            style={[
              styles.purposeBox,
              {
                backgroundColor: colors.surface.surfaceMuted,
                borderColor: colors.border.default,
                borderRadius: radius.md,
                padding: spacing[3],
                gap: spacing[1],
              },
            ]}
          >
            <Text
              style={{
                color: colors.ink.primary,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.label.fontSize,
                lineHeight: typography.scale.label.lineHeight,
                fontWeight: "600",
              }}
            >
              {purposeMeta.titleVi}
            </Text>
            <Text
              style={{
                color: colors.ink.muted,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.bodyCompact.fontSize,
                lineHeight: typography.scale.bodyCompact.lineHeight,
              }}
            >
              {purposeMeta.descriptionVi}
            </Text>
          </View>

          <Text
            style={{
              color: colors.ink.muted,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.caption.fontSize,
              lineHeight: typography.scale.caption.lineHeight,
            }}
          >
            Sau khi bạn đồng ý xử lý dữ liệu thông báo cảnh báo, thiết bị sẽ yêu cầu quyền thông báo của thiết bị và đăng ký mã định danh thiết bị nhận thông báo. Bạn có thể rút lại đồng thuận bất cứ lúc nào.
          </Text>

          {errorMessage ? (
            <Text
              selectable
              accessibilityLiveRegion="polite"
              style={{
                color: colors.risk.high,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.caption.fontSize,
              }}
            >
              {errorMessage}
            </Text>
          ) : null}

          <View style={[styles.actionsRow, { gap: spacing[2] }]}>
            <Button
              testID="s18-pdpl-consent-cancel-btn"
              title="Hủy"
              variant="secondary"
              disabled={loading}
              onPress={onCancel}
              style={styles.actionBtn}
            />
            <Button
              testID="s18-pdpl-consent-accept-btn"
              title="Đồng ý & Tiếp tục"
              variant="primary"
              loading={loading}
              onPress={onAccept}
              style={styles.actionBtn}
            />
          </View>
          </View>
        </ScrollView>
      </View>
    </Modal>
  );
}

const styles = StyleSheet.create({
  overlay: {
    flex: 1,
    alignItems: "center",
    justifyContent: "center",
  },
  modalScroll: {
    maxHeight: "88%",
    width: "100%",
    maxWidth: 420,
  },
  modalScrollContent: {
    flexGrow: 1,
    justifyContent: "center",
  },
  card: {
    width: "100%",
    maxWidth: 420,
    borderWidth: 1,
    borderCurve: "continuous",
  },
  headerRow: {
    flexDirection: "row",
    alignItems: "center",
  },
  iconBadge: {
    width: 40,
    height: 40,
    alignItems: "center",
    justifyContent: "center",
  },
  titleCol: {
    flex: 1,
    flexShrink: 1,
    gap: 2,
  },
  purposeBox: {
    borderWidth: 1,
    borderCurve: "continuous",
  },
  actionsRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "flex-end",
  },
  actionBtn: {
    flex: 1,
  },
});
