import React, { useCallback, useState } from "react";
import { StyleSheet, Text, View } from "react-native";
import { usePathname, useRouter } from "expo-router";

import { useSession } from "@/auth/session-provider";
import { DestructiveConfirmDialog } from "@/components/destructive-confirm-dialog";
import { useTheme } from "@/theme/theme-context";
import {
  AuthBanner,
  AuthButton,
  AuthCard,
  AuthLegalDisclaimer,
  AuthScreenShell,
  BiometricIcon,
  BrandShieldIcon,
} from "./auth-shared";

function mapBiometricErrorVi(errorCode?: string): string {
  if (errorCode === "session_expired") {
    return "Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại.";
  }
  if (errorCode === "user_cancel" || errorCode === "system_cancel") {
    return "Đã hủy xác thực sinh trắc học. Bạn có thể thử lại hoặc dùng mật mã thiết bị.";
  }
  if (
    errorCode === "not_enrolled" ||
    errorCode === "passcode_not_set" ||
    errorCode === "not_available"
  ) {
    return "Thiết bị chưa thiết lập sinh trắc học hoặc mã PIN. Vui lòng chọn đăng nhập bằng tài khoản khác.";
  }
  if (errorCode === "lockout") {
    return "Sinh trắc học tạm khóa do thử quá nhiều lần. Vui lòng dùng mật mã thiết bị hoặc đăng nhập lại.";
  }
  return "Xác thực không thành công. Vui lòng thử lại hoặc đăng nhập bằng tài khoản khác.";
}

export function UnlockScreen(): React.ReactElement {
  const router = useRouter();
  const pathname = usePathname();
  const { colors, radius, spacing, typography } = useTheme();
  const { lockedEmail, user, isPrivacyShieldVisible, unlockWithBiometrics, signOut } = useSession();

  const [busy, setBusy] = useState(false);
  const [switchingAccount, setSwitchingAccount] = useState(false);
  const [confirmSwitchVisible, setConfirmSwitchVisible] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const activeEmail = lockedEmail ?? user?.email ?? null;
  const [prevPrivacyShield, setPrevPrivacyShield] = useState(isPrivacyShieldVisible);

  if (prevPrivacyShield !== isPrivacyShieldVisible) {
    setPrevPrivacyShield(isPrivacyShieldVisible);
    if (isPrivacyShieldVisible) {
      setConfirmSwitchVisible(false);
    }
  }

  const handleBiometricOrPinUnlock = useCallback(async () => {
    if (busy || switchingAccount) return;
    setBusy(true);
    setErrorMessage(null);
    try {
      const result = await unlockWithBiometrics();
      if (result.success) {
        if (pathname === "/unlock" || pathname === "/(auth)/unlock") {
          router.replace("/");
        }
      } else {
        setErrorMessage(mapBiometricErrorVi(result.error));
      }
    } finally {
      setBusy(false);
    }
  }, [busy, pathname, router, switchingAccount, unlockWithBiometrics]);

  const handleRequestSwitchAccount = useCallback(() => {
    if (busy || switchingAccount) return;
    setErrorMessage(null);
    setConfirmSwitchVisible(true);
  }, [busy, switchingAccount]);

  const handleCancelSwitchAccount = useCallback(() => {
    if (switchingAccount) return;
    setConfirmSwitchVisible(false);
  }, [switchingAccount]);

  const handleConfirmSwitchAccount = useCallback(async () => {
    if (busy || switchingAccount) return;
    setSwitchingAccount(true);
    setErrorMessage(null);
    try {
      await signOut({ revokeRemote: true });
      setConfirmSwitchVisible(false);
      router.replace("/(auth)/login");
    } finally {
      setSwitchingAccount(false);
    }
  }, [busy, router, signOut, switchingAccount]);

  return (
    <View style={styles.root}>
      <AuthScreenShell>
      <View style={[styles.hero, { marginBottom: spacing[5], gap: spacing["2_5"] }]}>
        <View
          style={[
            styles.brandSquare,
            {
              backgroundColor: colors.brand.primary,
              borderRadius: radius.xl,
            },
          ]}
        >
          <BrandShieldIcon size={30} color={colors.brand.primaryForeground} />
        </View>
        <Text
          style={{
            color: colors.ink.primary,
            fontFamily: typography.fontFamily.sansPrimary,
            fontSize: typography.scale.screenTitle.fontSize,
            lineHeight: typography.scale.screenTitle.lineHeight,
            fontWeight: "700",
            textAlign: "center",
          }}
        >
          FinIntel Continuity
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
          Phiên làm việc được bảo vệ sau thời gian chờ trên thiết bị
        </Text>
      </View>

      <AuthCard>
        <View style={[styles.lockHeader, { gap: spacing[2] }]}>
          <View
            style={[
              styles.bioBadge,
              {
                backgroundColor: colors.brand.accentSoft,
                borderRadius: radius.pill,
              },
            ]}
          >
            <BiometricIcon size={26} color={colors.brand.accentInk} />
          </View>
          <Text
            style={{
              color: colors.ink.primary,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.sectionTitle.fontSize,
              lineHeight: typography.scale.sectionTitle.lineHeight,
              fontWeight: "600",
              textAlign: "center",
            }}
          >
            Mở khóa phiên đã xác thực
          </Text>
          {activeEmail ? (
            <Text
              testID="s01-active-email"
              style={{
                color: colors.ink.muted,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.bodyCompact.fontSize,
                lineHeight: typography.scale.bodyCompact.lineHeight,
                textAlign: "center",
              }}
            >
              Phiên của {activeEmail} đang tạm khóa
            </Text>
          ) : null}
        </View>

        {errorMessage ? (
          <AuthBanner testID="s01-error-banner" message={errorMessage} tone="error" />
        ) : null}

        <AuthButton
          testID="s01-biometric-unlock-btn"
          label="Mở khóa bằng sinh trắc học"
          onPress={handleBiometricOrPinUnlock}
          loading={busy}
          disabled={switchingAccount}
        />

        <AuthButton
          testID="s01-pin-fallback-btn"
          label="Dùng mật mã / PIN thiết bị"
          variant="soft"
          onPress={handleBiometricOrPinUnlock}
          disabled={busy || switchingAccount}
        />

        <AuthButton
          testID="s01-switch-account-btn"
          label="Đăng nhập bằng tài khoản khác"
          variant="destructive"
          onPress={handleRequestSwitchAccount}
          loading={switchingAccount}
          disabled={busy}
        />
      </AuthCard>

      <AuthLegalDisclaimer />
      </AuthScreenShell>

      <DestructiveConfirmDialog
        testID="s01-switch-account-dialog"
        visible={confirmSwitchVisible}
        inlineOverlay
        title="Đăng nhập bằng tài khoản khác?"
        description="Phiên hiện tại sẽ bị đăng xuất khỏi thiết bị và toàn bộ dữ liệu đệm phiên sẽ được xóa sạch trước khi chuyển sang màn hình đăng nhập."
        stepOneActionLabel="Tiếp tục đăng xuất"
        confirmLabel="Xác nhận đổi tài khoản"
        cancelLabel="Ở lại"
        loading={switchingAccount}
        onCancel={handleCancelSwitchAccount}
        onConfirm={handleConfirmSwitchAccount}
      />
    </View>
  );
}

const styles = StyleSheet.create({
  root: {
    flex: 1,
  },
  hero: {
    alignItems: "center",
  },
  brandSquare: {
    width: 56,
    height: 56,
    alignItems: "center",
    justifyContent: "center",
  },
  lockHeader: {
    alignItems: "center",
  },
  bioBadge: {
    width: 52,
    height: 52,
    alignItems: "center",
    justifyContent: "center",
  },
});
