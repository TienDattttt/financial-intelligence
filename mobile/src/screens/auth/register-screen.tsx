import React, { useCallback, useState } from "react";
import { Pressable, StyleSheet, Text, View } from "react-native";
import { useRouter } from "expo-router";

import { ApiError, apiRequest } from "@/api/client";
import { sanitizeClientError } from "@/api/sanitizer";
import { isValidEmail, validatePasswordStrengthVi } from "@/auth/auth-validation";
import { useSession, type UserProfileResponse } from "@/auth/session-provider";
import {
  CURRENT_CONSENT_POLICY_VERSION,
  PDPL_PURPOSES_VI,
  type PdplPurposeMeta,
} from "@/compliance/legal";
import { useTheme } from "@/theme/theme-context";
import {
  AuthBanner,
  AuthButton,
  AuthCard,
  AuthField,
  AuthHeader,
  AuthLegalDisclaimer,
  AuthScreenShell,
  CheckMarkIcon,
  EyeIcon,
} from "./auth-shared";
import { GoogleOAuthButton } from "./google-oauth-button";

function PdplConsentCheckbox({
  meta,
  checked,
  onToggle,
  testID,
}: {
  readonly meta: PdplPurposeMeta;
  readonly checked: boolean;
  readonly onToggle: () => void;
  readonly testID: string;
}): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();

  return (
    <Pressable
      testID={testID}
      onPress={onToggle}
      accessibilityRole="checkbox"
      accessibilityState={{ checked }}
      accessibilityLabel={`${meta.titleVi} (${meta.required ? "Bắt buộc" : "Tùy chọn"})`}
      style={({ pressed }) => [
        styles.checkboxRow,
        {
          backgroundColor: pressed
            ? colors.surface.surfaceHover
            : colors.surface.surfaceMuted,
          borderColor: checked ? colors.brand.primary : colors.border.default,
          borderRadius: radius.lg,
          padding: spacing[3],
          gap: spacing["2_5"],
        },
      ]}
    >
      <View
        style={[
          styles.checkboxBox,
          {
            backgroundColor: checked ? colors.brand.primary : colors.surface.surface,
            borderColor: checked ? colors.brand.primary : colors.border.strong,
            borderRadius: radius.sm,
          },
        ]}
      >
        {checked ? <CheckMarkIcon size={14} color={colors.brand.primaryForeground} /> : null}
      </View>
      <View style={styles.checkboxTextWrap}>
        <View style={[styles.checkboxTitleRow, { gap: spacing["1_5"] }]}>
          <Text
            style={[
              styles.checkboxTitle,
              {
                color: colors.ink.primary,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.label.fontSize,
                lineHeight: typography.scale.label.lineHeight,
              },
            ]}
          >
            {meta.titleVi}
          </Text>
          <View
            style={[
              styles.badge,
              {
                backgroundColor: meta.required
                  ? colors.brand.accentSoft
                  : colors.surface.surface,
                borderRadius: radius.sm,
                paddingHorizontal: spacing["1_5"],
                paddingVertical: 2,
              },
            ]}
          >
            <Text
              style={{
                color: meta.required ? colors.brand.accentInk : colors.ink.muted,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.caption.fontSize,
                fontWeight: "600",
              }}
            >
              {meta.required ? "Bắt buộc" : "Tùy chọn"}
            </Text>
          </View>
        </View>
        <Text
          style={{
            color: colors.ink.muted,
            fontFamily: typography.fontFamily.sansPrimary,
            fontSize: typography.scale.caption.fontSize,
            lineHeight: typography.scale.caption.lineHeight,
            marginTop: spacing[1],
          }}
        >
          {meta.descriptionVi}
        </Text>
      </View>
    </Pressable>
  );
}

export function RegisterScreen(): React.ReactElement {
  const router = useRouter();
  const { colors, spacing, typography } = useTheme();
  const { login } = useSession();

  const [displayName, setDisplayName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [acceptAccountCore, setAcceptAccountCore] = useState(false);
  const [acceptAlertNotifications, setAcceptAlertNotifications] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [registeredEmail, setRegisteredEmail] = useState<string | null>(null);
  const [accountCreatedNotice, setAccountCreatedNotice] = useState<string | null>(null);

  const handleBack = useCallback(() => {
    if (router.canGoBack()) {
      router.back();
    } else {
      router.replace("/(auth)/login");
    }
  }, [router]);

  const handleSubmit = useCallback(async () => {
    if (submitting) return;
    const normalizedEmail = email.trim();
    if (!isValidEmail(normalizedEmail)) {
      setErrorMessage("Địa chỉ email không hợp lệ.");
      return;
    }
    const passwordErr = validatePasswordStrengthVi(password);
    if (passwordErr) {
      setErrorMessage(passwordErr);
      return;
    }
    if (!acceptAccountCore) {
      setErrorMessage(
        "Bạn cần đồng ý xử lý dữ liệu tài khoản cốt lõi theo Luật PDPL 91/2025/QH15.",
      );
      return;
    }

    setSubmitting(true);
    setErrorMessage(null);
    setAccountCreatedNotice(null);
    let createdInThisAttemptOrPrior = registeredEmail === normalizedEmail;
    try {
      if (!createdInThisAttemptOrPrior) {
        await apiRequest<UserProfileResponse>(
          "/api/v3/auth/register",
          {
            method: "POST",
            body: JSON.stringify({
              email: normalizedEmail,
              password,
              display_name: displayName.trim(),
              accepted_consent_version: CURRENT_CONSENT_POLICY_VERSION,
              accept_account_core: acceptAccountCore,
              accept_alert_notifications: acceptAlertNotifications,
            }),
          },
          { skipAuthRefresh: true, skipSnapshotPin: true },
        );
        setRegisteredEmail(normalizedEmail);
        createdInThisAttemptOrPrior = true;
      }

      try {
        await login({ email: normalizedEmail, password });
        router.replace("/");
      } catch (loginErr) {
        const loginMsg =
          loginErr instanceof ApiError
            ? loginErr.message
            : sanitizeClientError(loginErr instanceof Error ? loginErr.message : "", 0);
        setAccountCreatedNotice(
          `Tài khoản đã được tạo thành công, nhưng chưa thể tự động đăng nhập (${loginMsg}). Vui lòng chuyển sang màn hình Đăng nhập.`,
        );
      }
    } catch (err) {
      const msg =
        err instanceof ApiError
          ? err.message
          : sanitizeClientError(err instanceof Error ? err.message : "", 0);
      setErrorMessage(msg);
    } finally {
      setSubmitting(false);
    }
  }, [
    acceptAccountCore,
    acceptAlertNotifications,
    displayName,
    email,
    login,
    password,
    registeredEmail,
    router,
    submitting,
  ]);

  return (
    <AuthScreenShell>
      <AuthHeader
        title="Đăng ký Tài khoản"
        subtitle="Đồng bộ không gian phân tích theo Luật Bảo vệ dữ liệu cá nhân 91/2025/QH15"
        onBack={handleBack}
        backTestID="s03-back-btn"
      />

      <AuthCard>
        {errorMessage ? (
          <AuthBanner testID="s03-error-banner" message={errorMessage} tone="error" />
        ) : null}

        {accountCreatedNotice ? (
          <View style={{ gap: spacing[2] }}>
            <AuthBanner
              testID="s03-created-login-notice"
              message={accountCreatedNotice}
              tone="info"
            />
            <AuthButton
              testID="s03-go-login-after-register-btn"
              label="Chuyển sang Đăng nhập"
              variant="soft"
              onPress={() => router.replace("/(auth)/login")}
            />
          </View>
        ) : null}

        <AuthField
          testID="s03-display-name-input"
          label="Họ và tên"
          value={displayName}
          onChangeText={setDisplayName}
          placeholder="Nguyễn Văn A"
          maxLength={80}
          autoCapitalize="words"
        />

        <AuthField
          testID="s03-email-input"
          label="Email công việc"
          value={email}
          onChangeText={(next) => {
            setEmail(next);
            if (accountCreatedNotice && next.trim() !== registeredEmail) {
              setAccountCreatedNotice(null);
            }
          }}
          placeholder="ten@congty.vn"
          keyboardType="email-address"
          autoCapitalize="none"
          autoCorrect={false}
          autoComplete="email"
          textContentType="emailAddress"
        />

        <AuthField
          testID="s03-password-input"
          label="Mật khẩu"
          value={password}
          onChangeText={setPassword}
          placeholder="Tối thiểu 12 ký tự"
          secureTextEntry={!showPassword}
          autoCapitalize="none"
          autoCorrect={false}
          textContentType="newPassword"
          helperText="Tối thiểu 12 ký tự, kết hợp chữ cái và chữ số hoặc ký tự đặc biệt."
        />

        <Pressable
          testID="s03-toggle-password"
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

        <View style={{ gap: spacing[2] }}>
          <PdplConsentCheckbox
            testID="s03-consent-account-core"
            meta={PDPL_PURPOSES_VI.ACCOUNT_CORE}
            checked={acceptAccountCore}
            onToggle={() => setAcceptAccountCore((prev) => !prev)}
          />
          <PdplConsentCheckbox
            testID="s03-consent-alert-notifications"
            meta={PDPL_PURPOSES_VI.ALERT_NOTIFICATIONS}
            checked={acceptAlertNotifications}
            onToggle={() => setAcceptAlertNotifications((prev) => !prev)}
          />
        </View>

        <AuthButton
          testID="s03-submit-btn"
          label="Hoàn tất đăng ký"
          onPress={handleSubmit}
          loading={submitting}
        />

        <GoogleOAuthButton
          testID="s03-google-oauth-btn"
          disabled={submitting}
          onError={setErrorMessage}
        />

        <View style={styles.footerRow}>
          <Text
            style={{
              color: colors.ink.muted,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.bodyCompact.fontSize,
            }}
          >
            Đã có tài khoản?
          </Text>
          <Pressable
            testID="s03-login-link"
            onPress={() => router.replace("/(auth)/login")}
            accessibilityRole="button"
            accessibilityLabel="Đăng nhập ngay"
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
              Đăng nhập
            </Text>
          </Pressable>
        </View>
      </AuthCard>

      <AuthLegalDisclaimer />
    </AuthScreenShell>
  );
}

const styles = StyleSheet.create({
  toggleBtn: {
    minHeight: 44,
    flexDirection: "row",
    alignItems: "center",
    alignSelf: "flex-start",
    paddingRight: 8,
  },
  checkboxRow: {
    minHeight: 44,
    borderWidth: 1,
    flexDirection: "row",
    alignItems: "flex-start",
  },
  checkboxBox: {
    width: 22,
    height: 22,
    borderWidth: 1.5,
    alignItems: "center",
    justifyContent: "center",
    marginTop: 2,
  },
  checkboxTextWrap: {
    flex: 1,
    flexShrink: 1,
  },
  checkboxTitleRow: {
    flexDirection: "row",
    alignItems: "center",
    flexWrap: "wrap",
  },
  checkboxTitle: {
    fontWeight: "600",
    flexShrink: 1,
  },
  badge: {
    alignSelf: "flex-start",
  },
  footerRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
  },
  inlineLinkHit: {
    minHeight: 44,
    justifyContent: "center",
    paddingHorizontal: 4,
  },
});
