import React, { useCallback, useEffect, useRef, useState } from "react";
import { View } from "react-native";
import { useLocalSearchParams, useRouter, type Href } from "expo-router";

import { ApiError, apiRequest } from "@/api/client";
import { sanitizeClientError } from "@/api/sanitizer";
import { useSession } from "@/auth/session-provider";
import { sanitizeTextVi } from "@/compliance/legal";
import { useTheme } from "@/theme/theme-context";
import type { components } from "@/types/api.generated";
import {
  AuthBanner,
  AuthButton,
  AuthCard,
  AuthField,
  AuthHeader,
  AuthLegalDisclaimer,
  AuthScreenShell,
} from "./auth-shared";

type EmailVerificationConfirmResponse =
  components["schemas"]["EmailVerificationConfirmResponse"];
type AuthActionMessageResponse = components["schemas"]["AuthActionMessageResponse"];

function extractQueryParam(raw: string | string[] | undefined): string {
  if (typeof raw === "string") return raw.trim();
  if (Array.isArray(raw) && typeof raw[0] === "string") return raw[0].trim();
  return "";
}

export function VerifyEmailScreen(): React.ReactElement {
  const router = useRouter();
  const params = useLocalSearchParams<{ token?: string | string[] }>();
  const { spacing } = useTheme();
  const session = useSession();

  const paramToken = extractQueryParam(params?.token);
  const [token, setToken] = useState(paramToken);
  const [prevParamToken, setPrevParamToken] = useState(paramToken);
  const [confirmBusy, setConfirmBusy] = useState(Boolean(paramToken));
  const [requestBusy, setRequestBusy] = useState(false);
  const [verifiedMessage, setVerifiedMessage] = useState<string | null>(null);
  const [infoMessage, setInfoMessage] = useState<string | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const autoAttemptedRef = useRef<string | null>(null);

  if (prevParamToken !== paramToken) {
    setPrevParamToken(paramToken);
    if (paramToken) {
      setToken(paramToken);
    }
  }

  const handleBack = useCallback(() => {
    if (router.canGoBack()) {
      router.back();
    } else if (session.isAuthenticated) {
      router.replace("/profile" as Href);
    } else {
      router.replace("/(auth)/login");
    }
  }, [router, session.isAuthenticated]);

  const runConfirm = useCallback(
    async (rawToken: string) => {
      const cleaned = rawToken.trim();
      if (cleaned.length < 16) {
        setErrorMessage("Vui lòng dán mã xác thực email hợp lệ nhận từ hộp thư.");
        return;
      }
      setConfirmBusy(true);
      setErrorMessage(null);
      setInfoMessage(null);
      try {
        if (session.confirmEmailVerification) {
          await session.confirmEmailVerification(cleaned);
        } else {
          await apiRequest<EmailVerificationConfirmResponse>(
            "/api/v3/auth/verify-email/confirm",
            {
              method: "POST",
              body: JSON.stringify({ token: cleaned }),
            },
            { skipAuthRefresh: true, skipSnapshotPin: true },
          );
        }
        setVerifiedMessage("Địa chỉ email của bạn đã được xác thực thành công.");
      } catch (err) {
        const msg =
          err instanceof ApiError
            ? err.message
            : sanitizeClientError(err instanceof Error ? err.message : "", 0);
        setErrorMessage(msg);
      } finally {
        setConfirmBusy(false);
      }
    },
    [session],
  );

  const confirmEmailVerification = session.confirmEmailVerification;

  useEffect(() => {
    if (!paramToken || autoAttemptedRef.current === paramToken) {
      return;
    }
    autoAttemptedRef.current = paramToken;
    let active = true;
    const confirmCall = confirmEmailVerification
      ? confirmEmailVerification(paramToken)
      : apiRequest<EmailVerificationConfirmResponse>(
          "/api/v3/auth/verify-email/confirm",
          {
            method: "POST",
            body: JSON.stringify({ token: paramToken }),
          },
          { skipAuthRefresh: true, skipSnapshotPin: true },
        );

    confirmCall
      .then(() => {
        if (active) {
          setVerifiedMessage("Địa chỉ email của bạn đã được xác thực thành công.");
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
          setConfirmBusy(false);
        }
      });

    return () => {
      active = false;
    };
  }, [confirmEmailVerification, paramToken]);

  const handleResend = useCallback(async () => {
    if (requestBusy) return;
    setRequestBusy(true);
    setErrorMessage(null);
    setInfoMessage(null);
    try {
      const res = session.requestEmailVerification
        ? await session.requestEmailVerification()
        : await apiRequest<AuthActionMessageResponse>(
            "/api/v3/auth/verify-email/request",
            { method: "POST" },
            { skipSnapshotPin: true },
          );
      setInfoMessage(
        sanitizeTextVi(res.message, "Đã gửi hướng dẫn xác thực địa chỉ email."),
      );
    } catch (err) {
      const msg =
        err instanceof ApiError
          ? err.message
          : sanitizeClientError(err instanceof Error ? err.message : "", 0);
      setErrorMessage(msg);
    } finally {
      setRequestBusy(false);
    }
  }, [requestBusy, session]);

  return (
    <AuthScreenShell>
      <AuthHeader
        title="Xác thực Email"
        subtitle="Xác nhận quyền sở hữu địa chỉ email để bảo vệ tài khoản và nhận cảnh báo sớm"
        onBack={handleBack}
        backTestID="s05-verify-back-btn"
      />

      <AuthCard>
        {verifiedMessage ? (
          <View style={{ gap: spacing[3] }}>
            <AuthBanner
              testID="s05-verified-banner"
              message={verifiedMessage}
              tone="success"
            />
            <AuthButton
              testID="s05-go-profile-btn"
              label={session.isAuthenticated ? "Về trang Tài khoản" : "Đi tới Đăng nhập"}
              onPress={() => {
                if (session.isAuthenticated) {
                  router.replace("/profile" as Href);
                } else {
                  router.replace("/(auth)/login");
                }
              }}
            />
          </View>
        ) : (
          <>
            {infoMessage ? (
              <AuthBanner testID="s05-info-banner" message={infoMessage} tone="info" />
            ) : null}
            {errorMessage ? (
              <AuthBanner testID="s05-error-banner" message={errorMessage} tone="error" />
            ) : null}

            <AuthField
              testID="s05-verify-token-input"
              label="Mã xác thực từ email"
              value={token}
              onChangeText={(next) => {
                setToken(next);
                if (errorMessage) setErrorMessage(null);
              }}
              placeholder="Dán mã xác thực nhận từ email"
              autoCapitalize="none"
              autoCorrect={false}
            />

            <AuthButton
              testID="s05-confirm-verify-btn"
              label="Xác nhận mã email"
              loading={confirmBusy}
              onPress={() => {
                void runConfirm(token);
              }}
            />

            {session.isAuthenticated ? (
              <AuthButton
                testID="s05-resend-verify-btn"
                label="Gửi lại email xác thực"
                variant="soft"
                loading={requestBusy}
                disabled={confirmBusy}
                onPress={() => {
                  void handleResend();
                }}
              />
            ) : null}
          </>
        )}
      </AuthCard>

      <AuthLegalDisclaimer />
    </AuthScreenShell>
  );
}
