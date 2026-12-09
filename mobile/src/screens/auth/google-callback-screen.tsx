import React, { useEffect, useRef, useState } from "react";
import { ActivityIndicator, Text, View } from "react-native";
import { useLocalSearchParams, useRouter } from "expo-router";

import { ApiError } from "@/api/client";
import { sanitizeClientError } from "@/api/sanitizer";
import { useSession } from "@/auth/session-provider";
import { useTheme } from "@/theme/theme-context";
import {
  AuthBanner,
  AuthButton,
  AuthCard,
  AuthHeader,
  AuthLegalDisclaimer,
  AuthScreenShell,
} from "./auth-shared";
import { formatMobileGoogleOAuthErrorVi } from "./google-oauth-button";

function extractQueryParam(raw: string | string[] | undefined): string {
  if (typeof raw === "string") return raw.trim();
  if (Array.isArray(raw) && typeof raw[0] === "string") return raw[0].trim();
  return "";
}

export function GoogleCallbackScreen(): React.ReactElement {
  const router = useRouter();
  const params = useLocalSearchParams<{
    ticket?: string | string[];
    error?: string | string[];
  }>();
  const { colors, spacing, typography } = useTheme();
  const session = useSession();

  const ticket = extractQueryParam(params?.ticket);
  const upstreamError = extractQueryParam(params?.error);

  const completeGoogleLogin = session.completeGoogleLogin;
  const [exchanging, setExchanging] = useState(
    Boolean(ticket && !upstreamError && completeGoogleLogin),
  );
  const [errorMessage, setErrorMessage] = useState<string | null>(() => {
    if (upstreamError) {
      return formatMobileGoogleOAuthErrorVi(upstreamError);
    }
    if (!ticket) {
      return "Không tìm thấy mã trao đổi phiên Google hợp lệ.";
    }
    if (!completeGoogleLogin) {
      return "Phiên ứng dụng chưa sẵn sàng để hoàn tất đăng nhập Google.";
    }
    return null;
  });
  const handledTicketRef = useRef<string | null>(null);

  useEffect(() => {
    if (
      upstreamError ||
      !ticket ||
      !completeGoogleLogin ||
      handledTicketRef.current === ticket
    ) {
      return;
    }

    handledTicketRef.current = ticket;
    let active = true;

    completeGoogleLogin(ticket)
      .then(() => {
        if (active) {
          router.replace("/");
        }
      })
      .catch((err) => {
        if (!active) return;
        const msg =
          err instanceof ApiError
            ? err.message
            : sanitizeClientError(err instanceof Error ? err.message : "", 0);
        setErrorMessage(msg);
      })
      .finally(() => {
        if (active) {
          setExchanging(false);
        }
      });

    return () => {
      active = false;
    };
  }, [completeGoogleLogin, router, ticket, upstreamError]);

  return (
    <AuthScreenShell>
      <AuthHeader
        title="Đăng nhập với Google"
        subtitle="Đang thiết lập phiên bảo mật trên thiết bị này"
        onBack={() => router.replace("/(auth)/login")}
        backTestID="s06-google-back-btn"
      />

      <AuthCard>
        {exchanging ? (
          <View
            testID="s06-google-loading"
            style={{
              alignItems: "center",
              paddingVertical: spacing[4],
              gap: spacing[3],
            }}
          >
            <ActivityIndicator size="large" color={colors.brand.accentInk} />
            <Text
              style={{
                color: colors.ink.muted,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.bodyCompact.fontSize,
                textAlign: "center",
              }}
            >
              Đang xác thực và đồng bộ không gian làm việc...
            </Text>
          </View>
        ) : (
          <View style={{ gap: spacing[3] }}>
            {errorMessage ? (
              <AuthBanner
                testID="s06-google-error-banner"
                message={errorMessage}
                tone="error"
              />
            ) : null}
            <AuthButton
              testID="s06-google-return-login-btn"
              label="Quay lại Đăng nhập"
              onPress={() => router.replace("/(auth)/login")}
            />
          </View>
        )}
      </AuthCard>

      <AuthLegalDisclaimer />
    </AuthScreenShell>
  );
}
