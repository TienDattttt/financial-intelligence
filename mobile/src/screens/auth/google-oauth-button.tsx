import React, { useCallback, useState } from "react";
import { Linking, StyleSheet, Text, View } from "react-native";

import { apiRequest } from "@/api/client";
import { resolveApiBaseUrl } from "@/api/config";
import { buildNonPiiDeviceLabel } from "@/auth/auth-validation";
import { useTheme } from "@/theme/theme-context";
import { AuthButton } from "./auth-shared";

interface GoogleStatusPayload {
  readonly enabled?: boolean;
}

export function formatMobileGoogleOAuthErrorVi(rawCode: string | null | undefined): string {
  switch ((rawCode ?? "").trim().toLowerCase()) {
    case "cancelled":
      return "Bạn đã hủy thao tác xác thực với Google.";
    case "invalid_state":
      return "Phiên xác thực Google đã hết hạn hoặc không hợp lệ. Vui lòng thử lại.";
    case "unverified_email":
      return "Tài khoản Google chưa xác thực địa chỉ email nên không thể đăng nhập.";
    case "account_disabled":
      return "Tài khoản này hiện đang bị tạm khóa hoặc vô hiệu hóa.";
    default:
      return "Không thể hoàn tất xác thực với Google lúc này. Vui lòng thử lại.";
  }
}

export function GoogleOAuthButton({
  disabled = false,
  onError,
  testID = "google-oauth-btn",
}: {
  readonly disabled?: boolean;
  readonly onError?: (message: string) => void;
  readonly testID?: string;
}): React.ReactElement {
  const { colors, spacing, typography } = useTheme();
  const [opening, setOpening] = useState(false);

  const handleOpenGoogle = useCallback(async () => {
    if (disabled || opening) return;
    setOpening(true);
    try {
      const status = await apiRequest<GoogleStatusPayload>(
        "/api/v3/auth/google/status",
        { method: "GET" },
        { skipAuthRefresh: true, skipSnapshotPin: true, noRetry: true },
      );
      if (!status?.enabled) {
        onError?.(
          "Đăng nhập Google OAuth hiện chưa được cấu hình trên máy chủ.",
        );
        return;
      }
      const base = resolveApiBaseUrl().replace(/\/+$/, "");
      const label = encodeURIComponent(buildNonPiiDeviceLabel());
      const startUrl = `${base}/api/v3/auth/google/start?platform=mobile&device_label=${label}`;
      await Linking.openURL(startUrl);
    } catch {
      onError?.("Không thể mở trình duyệt xác thực Google lúc này.");
    } finally {
      setOpening(false);
    }
  }, [disabled, onError, opening]);

  return (
    <View style={{ gap: spacing[2] }}>
      <View style={[styles.dividerRow, { gap: spacing[2] }]}>
        <View style={[styles.dividerLine, { backgroundColor: colors.border.default }]} />
        <Text
          style={{
            color: colors.ink.subtle,
            fontFamily: typography.fontFamily.sansPrimary,
            fontSize: typography.scale.caption.fontSize,
            fontWeight: "600",
            textTransform: "uppercase",
          }}
        >
          Hoặc
        </Text>
        <View style={[styles.dividerLine, { backgroundColor: colors.border.default }]} />
      </View>

      <AuthButton
        testID={testID}
        label="Tiếp tục với Google"
        variant="soft"
        loading={opening}
        disabled={disabled}
        onPress={() => {
          void handleOpenGoogle();
        }}
      />
    </View>
  );
}

const styles = StyleSheet.create({
  dividerRow: {
    flexDirection: "row",
    alignItems: "center",
  },
  dividerLine: {
    flex: 1,
    height: StyleSheet.hairlineWidth,
  },
});
