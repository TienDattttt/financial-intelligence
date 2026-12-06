import React, { useCallback, useEffect, useState } from "react";
import { Pressable, StyleSheet, Text, View } from "react-native";
import { useLocalSearchParams, useRouter } from "expo-router";

import { ApiError } from "@/api/client";
import { sanitizeClientError } from "@/api/sanitizer";
import {
  RESET_TOKEN_EXPECTED_LENGTH,
  isValidEmail,
  validatePasswordStrengthVi,
} from "@/auth/auth-validation";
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

function extractQueryParam(raw: string | string[] | undefined): string {
  if (typeof raw === "string") return raw.trim();
  if (Array.isArray(raw) && typeof raw[0] === "string") return raw[0].trim();
  return "";
}

export function ResetPasswordScreen(): React.ReactElement {
  const router = useRouter();
  const params = useLocalSearchParams<{ token?: string | string[] }>();
  const { colors, spacing, typography } = useTheme();
  const { requestPasswordReset, confirmPasswordReset } = useSession();

  const paramToken = extractQueryParam(params?.token);

  const [email, setEmail] = useState("");
  const [resetToken, setResetToken] = useState(paramToken);
  const [newPassword, setNewPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [requestBusy, setRequestBusy] = useState(false);
  const [confirmBusy, setConfirmBusy] = useState(false);
  const [requestMessage, setRequestMessage] = useState<string | null>(null);
  const [confirmMessage, setConfirmMessage] = useState<string | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  useEffect(() => {
    if (paramToken) {
      setResetToken(paramToken);
    }
  }, [paramToken]);

  const handleBack = useCallback(() => {
    if (router.canGoBack()) {
      router.back();
    } else {
      router.replace("/(auth)/login");
    }
  }, [router]);

  const handleRequestReset = useCallback(async () => {
    if (requestBusy) return;
    if (!isValidEmail(email)) {
      setErrorMessage("Vui lòng nhập địa chỉ email hợp lệ để nhận mã đặt lại.");
      return;
    }

    setRequestBusy(true);
    setErrorMessage(null);
    setRequestMessage(null);
    try {
      const res = await requestPasswordReset(email);
      setRequestMessage(res.message);
    } catch (err) {
      const msg =
        err instanceof ApiError
          ? err.message
          : sanitizeClientError(err instanceof Error ? err.message : "", 0);
      setErrorMessage(msg);
    } finally {
      setRequestBusy(false);
    }
  }, [email, requestBusy, requestPasswordReset]);

  const handleConfirmReset = useCallback(async () => {
    if (confirmBusy) return;
    const cleanedToken = resetToken.trim();
    if (cleanedToken.length < 10) {
      setErrorMessage("Vui lòng dán mã xác thực đặt lại mật khẩu từ email (43 ký tự).");
      return;
    }
    const passwordErr = validatePasswordStrengthVi(newPassword);
    if (passwordErr) {
      setErrorMessage(passwordErr);
      return;
    }

    setConfirmBusy(true);
    setErrorMessage(null);
    setConfirmMessage(null);
    try {
      const res = await confirmPasswordReset(cleanedToken, newPassword);
      setConfirmMessage(res.message);
    } catch (err) {
      const msg =
        err instanceof ApiError
          ? err.message
          : sanitizeClientError(err instanceof Error ? err.message : "", 0);
      setErrorMessage(msg);
    } finally {
      setConfirmBusy(false);
    }
  }, [confirmBusy, confirmPasswordReset, newPassword, resetToken]);

  const tokenLen = resetToken.trim().length;

  return (
    <AuthScreenShell>
      <AuthHeader
        title="Khôi phục Mật khẩu"
        subtitle="Yêu cầu email đặt lại hoặc dán mã xác thực 43 ký tự từ liên kết khôi phục"
        onBack={handleBack}
        backTestID="s04-back-btn"
      />

      <View style={{ gap: spacing[3] }}>
        {errorMessage ? (
          <AuthBanner testID="s04-error-banner" message={errorMessage} tone="error" />
        ) : null}

        <AuthCard>
          <Text
            style={{
              color: colors.ink.primary,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.sectionTitle.fontSize,
              lineHeight: typography.scale.sectionTitle.lineHeight,
              fontWeight: "600",
            }}
          >
            Bước 1 · Gửi yêu cầu qua email
          </Text>

          {requestMessage ? (
            <AuthBanner testID="s04-request-success" message={requestMessage} tone="info" />
          ) : null}

          <AuthField
            testID="s04-request-email-input"
            label="Email tài khoản"
            value={email}
            onChangeText={setEmail}
            placeholder="ten@congty.vn"
            keyboardType="email-address"
            autoCapitalize="none"
            autoCorrect={false}
          />

          <AuthButton
            testID="s04-request-submit-btn"
            label="Gửi mã đặt lại mật khẩu"
            variant="soft"
            onPress={handleRequestReset}
            loading={requestBusy}
          />
        </AuthCard>

        <AuthCard>
          <Text
            style={{
              color: colors.ink.primary,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.sectionTitle.fontSize,
              lineHeight: typography.scale.sectionTitle.lineHeight,
              fontWeight: "600",
            }}
          >
            Bước 2 · Nhập mã đặt lại &amp; mật khẩu mới
          </Text>

          {confirmMessage ? (
            <AuthBanner testID="s04-confirm-success" message={confirmMessage} tone="success" />
          ) : null}

          <AuthField
            testID="s04-token-input"
            label="Mã đặt lại mật khẩu (43 ký tự)"
            value={resetToken}
            onChangeText={setResetToken}
            placeholder="Dán mã 43 ký tự từ email hoặc liên kết"
            autoCapitalize="none"
            autoCorrect={false}
            monospace
            rightAction={
              <Text
                style={[
                  styles.tokenCounter,
                  {
                    color: colors.ink.muted,
                    fontFamily: typography.fontFamily.monoPrimary,
                    fontSize: typography.scale.caption.fontSize,
                  },
                ]}
              >
                {tokenLen}/{RESET_TOKEN_EXPECTED_LENGTH}
              </Text>
            }
          />

          <AuthField
            testID="s04-new-password-input"
            label="Mật khẩu mới"
            value={newPassword}
            onChangeText={setNewPassword}
            placeholder="Tối thiểu 12 ký tự"
            secureTextEntry={!showPassword}
            autoCapitalize="none"
            autoCorrect={false}
            textContentType="newPassword"
            helperText="Tối thiểu 12 ký tự, kết hợp chữ cái và chữ số hoặc ký tự đặc biệt."
          />

          <Pressable
            testID="s04-toggle-password"
            onPress={() => setShowPassword((prev) => !prev)}
            accessibilityRole="button"
            accessibilityLabel={showPassword ? "Ẩn mật khẩu mới" : "Hiện mật khẩu mới"}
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

          <AuthButton
            testID="s04-confirm-submit-btn"
            label="Xác nhận đặt lại mật khẩu"
            onPress={handleConfirmReset}
            loading={confirmBusy}
          />

          {confirmMessage ? (
            <AuthButton
              testID="s04-go-login-btn"
              label="Đăng nhập với mật khẩu mới"
              variant="soft"
              onPress={() => router.replace("/(auth)/login")}
            />
          ) : null}
        </AuthCard>
      </View>

      <AuthLegalDisclaimer />
    </AuthScreenShell>
  );
}

const styles = StyleSheet.create({
  tokenCounter: {
    fontVariant: ["tabular-nums"],
  },
  toggleBtn: {
    minHeight: 44,
    flexDirection: "row",
    alignItems: "center",
    alignSelf: "flex-start",
    paddingRight: 8,
  },
});
