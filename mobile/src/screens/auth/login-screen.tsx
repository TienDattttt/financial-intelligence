import React, { useCallback, useState } from "react";
import { Pressable, StyleSheet, Text, View } from "react-native";
import { useRouter } from "expo-router";

import { ApiError } from "@/api/client";
import { sanitizeClientError } from "@/api/sanitizer";
import { isValidEmail } from "@/auth/auth-validation";
import { useSession } from "@/auth/session-provider";
import { useTheme } from "@/theme/theme-context";
import {
  AuthBanner,
  AuthButton,
  AuthCard,
  AuthField,
  AuthHeader,
  AuthLegalDisclaimer,
  AuthScreenShell,
  EyeIcon,
} from "./auth-shared";
import { GoogleOAuthButton } from "./google-oauth-button";

export function LoginScreen(): React.ReactElement {
  const router = useRouter();
  const { colors, spacing, typography } = useTheme();
  const { login } = useSession();

  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const handleSubmit = useCallback(async () => {
    if (submitting) return;
    if (!isValidEmail(email)) {
      setErrorMessage("Vui lòng nhập địa chỉ email hợp lệ.");
      return;
    }
    if (!password) {
      setErrorMessage("Vui lòng nhập mật khẩu.");
      return;
    }

    setSubmitting(true);
    setErrorMessage(null);
    try {
      await login({ email, password });
      router.replace("/");
    } catch (err) {
      const msg =
        err instanceof ApiError
          ? err.message
          : sanitizeClientError(err instanceof Error ? err.message : "", 0);
      setErrorMessage(msg);
    } finally {
      setSubmitting(false);
    }
  }, [email, login, password, router, submitting]);

  const handleContinueAsGuest = useCallback(() => {
    if (router.canGoBack()) {
      router.back();
    } else {
      router.replace("/");
    }
  }, [router]);

  const canGoBack = router.canGoBack();

  return (
    <AuthScreenShell>
      <AuthHeader
        title="Đăng nhập FinIntel"
        subtitle="Đồng bộ danh sách theo dõi, bộ lọc và cảnh báo định lượng"
        onBack={canGoBack ? () => router.back() : undefined}
        backTestID="s02-back-btn"
      />

      <AuthCard>
        {errorMessage ? (
          <AuthBanner testID="s02-error-banner" message={errorMessage} tone="error" />
        ) : null}

        <AuthField
          testID="s02-email-input"
          label="Email công việc"
          value={email}
          onChangeText={setEmail}
          placeholder="ten@congty.vn"
          keyboardType="email-address"
          autoCapitalize="none"
          autoCorrect={false}
          autoComplete="email"
          textContentType="emailAddress"
        />

        <AuthField
          testID="s02-password-input"
          label="Mật khẩu"
          value={password}
          onChangeText={setPassword}
          placeholder="Nhập mật khẩu"
          secureTextEntry={!showPassword}
          autoCapitalize="none"
          autoCorrect={false}
          autoComplete="password"
          textContentType="password"
          rightAction={
            <Pressable
              testID="s02-forgot-password-btn"
              onPress={() => router.push("/(auth)/reset-password")}
              accessibilityRole="button"
              accessibilityLabel="Quên mật khẩu"
              hitSlop={10}
              style={styles.inlineLinkHit}
            >
              <Text
                style={{
                  color: colors.brand.accentInk,
                  fontFamily: typography.fontFamily.sansPrimary,
                  fontSize: typography.scale.label.fontSize,
                  fontWeight: "600",
                }}
              >
                Quên mật khẩu?
              </Text>
            </Pressable>
          }
        />

        <View style={[styles.toggleRow, { gap: spacing[2] }]}>
          <Pressable
            testID="s02-toggle-password"
            onPress={() => setShowPassword((prev) => !prev)}
            accessibilityRole="button"
            accessibilityLabel={showPassword ? "Ẩn mật khẩu" : "Hiện mật khẩu"}
            style={styles.toggleBtn}
          >
            <EyeIcon color={colors.ink.muted} visible={showPassword} />
            <Text
              style={{
                color: colors.ink.muted,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.caption.fontSize,
                marginLeft: spacing["1_5"],
              }}
            >
              {showPassword ? "Ẩn mật khẩu" : "Hiện mật khẩu"}
            </Text>
          </Pressable>
        </View>

        <AuthButton
          testID="s02-submit-btn"
          label="Đăng nhập"
          onPress={handleSubmit}
          loading={submitting}
        />

        <GoogleOAuthButton disabled={submitting} onError={setErrorMessage} />

        <AuthButton
          testID="s02-guest-btn"
          label="Tiếp tục với chế độ Khách"
          variant="soft"
          onPress={handleContinueAsGuest}
          disabled={submitting}
        />

        <View style={[styles.footerLinks, { paddingTop: spacing[1] }]}>
          <Text
            style={{
              color: colors.ink.muted,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.bodyCompact.fontSize,
            }}
          >
            Chưa có tài khoản?
          </Text>
          <Pressable
            testID="s02-register-link"
            onPress={() => router.push("/(auth)/register")}
            accessibilityRole="button"
            accessibilityLabel="Tạo tài khoản mới"
            style={styles.inlineLinkHit}
          >
            <Text
              style={{
                color: colors.brand.accentInk,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.bodyCompact.fontSize,
                fontWeight: "700",
              }}
            >
              Tạo tài khoản mới
            </Text>
          </Pressable>
        </View>
      </AuthCard>

      <AuthLegalDisclaimer />
    </AuthScreenShell>
  );
}

const styles = StyleSheet.create({
  inlineLinkHit: {
    minHeight: 44,
    justifyContent: "center",
    paddingHorizontal: 4,
  },
  toggleRow: {
    flexDirection: "row",
    alignItems: "center",
  },
  toggleBtn: {
    minHeight: 44,
    flexDirection: "row",
    alignItems: "center",
    paddingRight: 8,
  },
  footerLinks: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
  },
});
