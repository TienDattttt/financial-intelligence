import React, { useCallback, useEffect, useState } from "react";
import {
  KeyboardAvoidingView,
  Modal,
  Platform,
  Pressable,
  StyleSheet,
  Text,
  View,
} from "react-native";

import { useReducedMotion, useTheme } from "@/theme/theme-context";
import { triggerDestructiveWarningHaptic } from "@/utils/haptics";
import { Button } from "./button";
import { FormField } from "./form-field";
import { AlertTriangleIcon } from "./icons";

export interface DestructiveConfirmDialogProps {
  readonly visible: boolean;
  readonly title: string;
  readonly description: string;
  readonly stepOneActionLabel?: string;
  readonly confirmLabel?: string;
  readonly cancelLabel?: string;
  readonly requirePassword?: boolean;
  readonly passwordLabel?: string;
  readonly loading?: boolean;
  readonly errorMessage?: string | null;
  readonly onCancel: () => void;
  readonly onConfirm: (password?: string) => void | Promise<void>;
  readonly testID?: string;
}

export function DestructiveConfirmDialog({
  visible,
  title,
  description,
  stepOneActionLabel = "Tôi hiểu rủi ro, tiếp tục",
  confirmLabel = "Xác nhận thực hiện",
  cancelLabel = "Hủy",
  requirePassword = false,
  passwordLabel = "Nhập mật khẩu xác nhận",
  loading = false,
  errorMessage,
  onCancel,
  onConfirm,
  testID,
}: DestructiveConfirmDialogProps): React.ReactElement {
  const { colors, radius, spacing, typography, zIndex } = useTheme();
  const reducedMotion = useReducedMotion();
  const [step, setStep] = useState<1 | 2>(1);
  const [password, setPassword] = useState("");
  const [localError, setLocalError] = useState<string | null>(null);

  useEffect(() => {
    if (!visible) {
      setStep(1);
      setPassword("");
      setLocalError(null);
    }
  }, [visible]);

  const handleAdvanceStep = useCallback(() => {
    void triggerDestructiveWarningHaptic();
    setLocalError(null);
    setStep(2);
  }, []);

  const handleFinalConfirm = useCallback(() => {
    if (requirePassword && !password.trim()) {
      setLocalError("Vui lòng nhập mật khẩu hiện tại để xác nhận.");
      return;
    }
    setLocalError(null);
    void triggerDestructiveWarningHaptic();
    void onConfirm(requirePassword ? password : undefined);
  }, [onConfirm, password, requirePassword]);

  const resolvedError = errorMessage || localError;
  const dialogId = testID ?? "destructive-confirm-dialog";

  return (
    <Modal
      transparent
      visible={visible}
      animationType={reducedMotion ? "none" : "fade"}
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
          accessibilityLabel="Đóng hộp thoại"
          style={StyleSheet.absoluteFillObject}
        />

        <KeyboardAvoidingView
          behavior={Platform.OS === "ios" ? "padding" : "height"}
          style={styles.keyboardAvoider}
        >
          <View
            testID={dialogId}
            accessibilityViewIsModal
            style={[
              styles.dialogCard,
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
                  backgroundColor: colors.risk.highSoft,
                  borderRadius: radius.pill,
                },
              ]}
            >
              <AlertTriangleIcon size={20} color={colors.risk.high} />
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
                {title}
              </Text>
              <Text
                style={{
                  color: colors.ink.muted,
                  fontFamily: typography.fontFamily.sansPrimary,
                  fontSize: typography.scale.caption.fontSize,
                  fontWeight: "600",
                }}
              >
                {`Bước ${step}/2 · Xác nhận thao tác nhạy cảm`}
              </Text>
            </View>
          </View>

          <Text
            style={{
              color: colors.ink.muted,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.bodyCompact.fontSize,
              lineHeight: typography.scale.bodyCompact.lineHeight,
            }}
          >
            {description}
          </Text>

          {step === 2 && requirePassword ? (
            <FormField
              testID={`${dialogId}-password-input`}
              label={passwordLabel}
              variant="password"
              value={password}
              onChangeText={(next) => {
                setPassword(next);
                if (localError) setLocalError(null);
              }}
              placeholder="••••••••"
              errorText={resolvedError}
            />
          ) : resolvedError ? (
            <Text
              accessibilityLiveRegion="polite"
              style={{
                color: colors.risk.high,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.caption.fontSize,
              }}
            >
              {resolvedError}
            </Text>
          ) : null}

          <View style={[styles.actionsRow, { gap: spacing[2] }]}>
            <Button
              testID={`${dialogId}-cancel-btn`}
              title={cancelLabel}
              variant="secondary"
              disabled={loading}
              onPress={onCancel}
              style={styles.actionBtn}
            />

            {step === 1 ? (
              <Button
                testID={`${dialogId}-step1-btn`}
                title={stepOneActionLabel}
                variant="destructive"
                disabled={loading}
                onPress={handleAdvanceStep}
                style={styles.actionBtn}
              />
            ) : (
              <Button
                testID={`${dialogId}-confirm-btn`}
                title={confirmLabel}
                variant="destructive"
                loading={loading}
                onPress={handleFinalConfirm}
                style={styles.actionBtn}
              />
            )}
          </View>
          </View>
        </KeyboardAvoidingView>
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
  keyboardAvoider: {
    width: "100%",
    maxWidth: 400,
    alignItems: "center",
  },
  dialogCard: {
    width: "100%",
    maxWidth: 400,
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
  actionsRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "flex-end",
    marginTop: 4,
  },
  actionBtn: {
    flex: 1,
  },
});
