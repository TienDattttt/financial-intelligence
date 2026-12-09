import React, { useCallback, useState } from "react";
import { StyleSheet, Switch, Text, View } from "react-native";
import Constants from "expo-constants";
import { useRouter, type Href } from "expo-router";

import { ApiError, apiRequest } from "@/api/client";
import {
  type AuthActionMessageResponse,
  type ConsentStatusItem,
  useUpdateAccountProfileMutation,
} from "@/api/queries/account";
import { sanitizeClientError } from "@/api/sanitizer";
import { useSession, type UserProfileResponse } from "@/auth/session-provider";
import { PDPL_PURPOSES_VI, sanitizeTextVi } from "@/compliance/legal";
import {
  Button,
  FormField,
  ShieldLockIcon,
  useToast,
} from "@/components";
import { useTheme } from "@/theme/theme-context";
import type { components } from "@/types/api.generated";
import { TABULAR_NUMS_STYLE, formatDateVi, formatIntegerVi } from "@/utils/format-vn";
import {
  triggerErrorHaptic,
  triggerFilterToggleHaptic,
  triggerPrimaryActionHaptic,
} from "@/utils/haptics";

type UserRole = components["schemas"]["UserRole"];

export const ROLE_LABELS_VI: Record<UserRole, string> = {
  USER: "Nhà đầu tư",
  RESEARCHER: "Nhà nghiên cứu",
  INTERNAL_OPS: "Vận hành nội bộ",
};

function normalizeOriginFromDomainInput(rawInput: string): string | null {
  const trimmed = rawInput.trim();
  if (!trimmed) return null;
  const hasScheme = /^https?:\/\//i.test(trimmed);
  const bareHostProbe =
    trimmed.replace(/^https?:\/\//i, "").split("/")[0]?.toLowerCase() ?? "";
  const isLocalHost =
    bareHostProbe.startsWith("localhost") ||
    bareHostProbe.startsWith("127.0.0.1") ||
    bareHostProbe.startsWith("[::1]");
  const candidate = hasScheme
    ? trimmed
    : `${isLocalHost ? "http" : "https"}://${trimmed}`;
  try {
    const parsed = new URL(candidate);
    if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
      return null;
    }
    return parsed.origin;
  } catch {
    return null;
  }
}

export function resolvePublicWebBaseUrl(): string {
  const envRaw = process.env.EXPO_PUBLIC_WEB_DOMAIN?.trim() ?? "";
  if (envRaw) {
    const envOrigin = normalizeOriginFromDomainInput(envRaw);
    if (envOrigin) {
      return envOrigin;
    }
  }
  const extraDomain =
    typeof Constants.expoConfig?.extra?.webDomain === "string"
      ? Constants.expoConfig.extra.webDomain.trim()
      : "";
  if (extraDomain) {
    const extraOrigin = normalizeOriginFromDomainInput(extraDomain);
    if (extraOrigin) {
      return extraOrigin;
    }
  }
  return "https://app.finintel.vn";
}

export function buildPublicWebUrl(path: "/privacy" | "/account-deletion"): string {
  const suffix =
    process.env.EXPO_PUBLIC_LEGAL_PATH_SUFFIX?.trim() === ".html" ? ".html" : "";
  return `${resolvePublicWebBaseUrl()}${path}${suffix}`;
}

export function formatTimestampVi(iso: string | null | undefined): string {
  if (!iso) return "—";
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) {
    return formatDateVi(iso);
  }
  const hours = String(parsed.getHours()).padStart(2, "0");
  const minutes = String(parsed.getMinutes()).padStart(2, "0");
  const day = String(parsed.getDate()).padStart(2, "0");
  const month = String(parsed.getMonth() + 1).padStart(2, "0");
  const year = parsed.getFullYear();
  return `${hours}:${minutes} · ${day}/${month}/${year}`;
}

function resolveConsentActive(
  consents: readonly ConsentStatusItem[] | undefined,
  purpose: "ACCOUNT_CORE" | "ALERT_NOTIFICATIONS",
): ConsentStatusItem | undefined {
  return consents?.find((item) => item.purpose === purpose);
}

export interface ProfileIdentityCardProps {
  readonly profile: UserProfileResponse;
}

export function ProfileIdentityCard({
  profile,
}: ProfileIdentityCardProps): React.ReactElement {
  const router = useRouter();
  const { colors, radius, spacing, typography } = useTheme();
  const { showToast } = useToast();
  const session = useSession();
  const updateProfileMutation = useUpdateAccountProfileMutation();

  const [isEditingName, setIsEditingName] = useState(false);
  const [draftName, setDraftName] = useState(profile.display_name);
  const [nameError, setNameError] = useState<string | null>(null);
  const [signingOut, setSigningOut] = useState(false);
  const [sendingVerify, setSendingVerify] = useState(false);

  const handleRequestEmailVerification = useCallback(async () => {
    if (sendingVerify) return;
    setSendingVerify(true);
    try {
      const res = session.requestEmailVerification
        ? await session.requestEmailVerification()
        : await apiRequest<AuthActionMessageResponse>(
            "/api/v3/auth/verify-email/request",
            { method: "POST" },
            { skipSnapshotPin: true },
          );
      void triggerPrimaryActionHaptic();
      showToast(
        sanitizeTextVi(res.message, "Đã gửi hướng dẫn xác thực địa chỉ email."),
        "success",
      );
    } catch (err) {
      void triggerErrorHaptic();
      showToast(
        err instanceof ApiError ? err.message : sanitizeClientError("", 500),
        "error",
      );
    } finally {
      setSendingVerify(false);
    }
  }, [sendingVerify, session, showToast]);

  const handleSignOutDevice = useCallback(async () => {
    if (signingOut) return;
    setSigningOut(true);
    try {
      await session.signOut();
      void triggerPrimaryActionHaptic();
      showToast("Đã đăng xuất an toàn khỏi thiết bị này.", "info");
    } catch (err) {
      void triggerErrorHaptic();
      showToast(
        err instanceof ApiError ? err.message : sanitizeClientError("", 500),
        "error",
      );
    } finally {
      setSigningOut(false);
    }
  }, [session, showToast, signingOut]);

  const [prevProfileSyncKey, setPrevProfileSyncKey] = useState(
    `${isEditingName ? "1" : "0"}|${profile.display_name}`,
  );
  const currentProfileSyncKey = `${isEditingName ? "1" : "0"}|${profile.display_name}`;
  if (prevProfileSyncKey !== currentProfileSyncKey) {
    setPrevProfileSyncKey(currentProfileSyncKey);
    if (!isEditingName) {
      setDraftName(profile.display_name);
    }
  }

  const handleSaveName = useCallback(async () => {
    if (updateProfileMutation.isPending) return;
    const trimmed = draftName.trim();
    if (!trimmed || trimmed.length > 80) {
      void triggerErrorHaptic();
      setNameError("Tên hiển thị cần từ 1 đến 80 ký tự.");
      return;
    }
    setNameError(null);
    try {
      await updateProfileMutation.mutateAsync({ display_name: trimmed });
      setIsEditingName(false);
      void triggerPrimaryActionHaptic();
      showToast("Đã cập nhật tên hiển thị hồ sơ.", "success");
    } catch (err) {
      void triggerErrorHaptic();
      const msg =
        err instanceof ApiError
          ? err.message
          : sanitizeClientError("", 500);
      setNameError(msg);
    }
  }, [draftName, showToast, updateProfileMutation]);

  return (
    <View
      testID="s24-identity-card"
      style={[
        styles.card,
        {
          backgroundColor: colors.surface.surface,
          borderColor: colors.border.default,
          borderRadius: radius.lg,
          padding: spacing[4],
          gap: spacing[3],
        },
      ]}
    >
      <View style={styles.identityHeader}>
        <View style={styles.flexOne}>
          <Text
            selectable
            style={{
              color: colors.ink.primary,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.sectionTitle.fontSize,
              lineHeight: typography.scale.sectionTitle.lineHeight,
              fontWeight: "700",
            }}
          >
            {sanitizeTextVi(profile.display_name, profile.email)}
          </Text>
          <Text
            selectable
            style={{
              color: colors.ink.muted,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.bodyCompact.fontSize,
              lineHeight: typography.scale.bodyCompact.lineHeight,
            }}
          >
            {profile.email}
          </Text>
        </View>

        <View
          testID="s24-role-badge"
          style={[
            styles.pillBadge,
            {
              backgroundColor: colors.brand.accentSoft,
              borderColor: colors.brand.accentInk,
              borderRadius: radius.pill,
              paddingHorizontal: spacing["2_5"],
              paddingVertical: 4,
            },
          ]}
        >
          <Text
            style={{
              color: colors.brand.accentInk,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.caption.fontSize,
              fontWeight: "700",
            }}
          >
            {ROLE_LABELS_VI[profile.role]}
          </Text>
        </View>
      </View>

      <View
        style={[
          styles.metaGrid,
          {
            backgroundColor: colors.surface.surfaceMuted,
            borderColor: colors.border.default,
            borderRadius: radius.md,
            paddingHorizontal: spacing[3],
          },
        ]}
      >
        <View
          style={[
            styles.metaRow,
            {
              paddingVertical: spacing["2_5"],
              borderBottomWidth: StyleSheet.hairlineWidth,
              borderBottomColor: colors.border.default,
            },
          ]}
        >
          <Text
            style={{
              color: colors.ink.muted,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.caption.fontSize,
              flexShrink: 1,
            }}
          >
            Ngày tạo tài khoản
          </Text>
          <Text
            style={[
              TABULAR_NUMS_STYLE,
              {
                color: colors.ink.primary,
                fontFamily: typography.fontFamily.monoPrimary,
                fontSize: typography.scale.caption.fontSize,
                fontWeight: "600",
              },
            ]}
          >
            {formatDateVi(profile.created_at)}
          </Text>
        </View>
        <View
          style={[
            styles.metaRow,
            {
              paddingVertical: spacing["2_5"],
              borderBottomWidth: StyleSheet.hairlineWidth,
              borderBottomColor: colors.border.default,
            },
          ]}
        >
          <Text
            style={{
              color: colors.ink.muted,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.caption.fontSize,
              flexShrink: 1,
            }}
          >
            Trạng thái email
          </Text>
          <Text
            testID="s24-email-verified-status"
            style={{
              color: profile.email_verified ? colors.risk.low : colors.risk.mid,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.caption.fontSize,
              fontWeight: "700",
            }}
          >
            {profile.email_verified ? "Đã xác thực" : "Chưa xác thực"}
          </Text>
        </View>
        <View style={[styles.metaRow, { paddingVertical: spacing["2_5"] }]}>
          <Text
            style={{
              color: colors.ink.muted,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.caption.fontSize,
              flexShrink: 1,
            }}
          >
            Số phiên đang hoạt động
          </Text>
          <Text
            style={[
              TABULAR_NUMS_STYLE,
              {
                color: colors.ink.primary,
                fontFamily: typography.fontFamily.monoPrimary,
                fontSize: typography.scale.caption.fontSize,
                fontWeight: "700",
              },
            ]}
          >
            {formatIntegerVi(profile.active_sessions_count)}
          </Text>
        </View>
      </View>

      {!profile.email_verified ? (
        <View style={[styles.inlineActions, { gap: spacing[2] }]}>
          <Button
            testID="s24-request-verify-email-btn"
            title="Gửi email xác thực"
            variant="secondary"
            size="sm"
            loading={sendingVerify}
            onPress={() => {
              void handleRequestEmailVerification();
            }}
          />
          <Button
            testID="s24-open-verify-email-btn"
            title="Nhập mã xác thực"
            variant="ghost"
            size="sm"
            onPress={() => router.push("/(auth)/verify-email" as Href)}
          />
        </View>
      ) : null}

      {isEditingName ? (
        <View style={{ gap: spacing[2] }}>
          <FormField
            testID="s24-display-name-input"
            label="Tên hiển thị mới"
            value={draftName}
            onChangeText={(next) => {
              setDraftName(next);
              if (nameError) setNameError(null);
            }}
            placeholder="Nhập tên hiển thị"
            maxLength={80}
            errorText={nameError}
          />
          <View style={[styles.inlineActions, { gap: spacing[2] }]}>
            <Button
              testID="s24-cancel-name-btn"
              title="Hủy"
              variant="secondary"
              size="sm"
              disabled={updateProfileMutation.isPending}
              onPress={() => {
                setIsEditingName(false);
                setNameError(null);
              }}
            />
            <Button
              testID="s24-save-name-btn"
              title="Lưu tên hiển thị"
              variant="primary"
              size="sm"
              loading={updateProfileMutation.isPending}
              onPress={() => {
                void handleSaveName();
              }}
            />
          </View>
        </View>
      ) : (
        <View style={[styles.inlineActions, { gap: spacing[2] }]}>
          <Button
            testID="s24-edit-name-btn"
            title="Chỉnh sửa tên hiển thị"
            variant="secondary"
            size="sm"
            onPress={() => setIsEditingName(true)}
          />
          <Button
            testID="s24-signout-device-btn"
            title="Đăng xuất thiết bị này"
            variant="ghost"
            size="sm"
            loading={signingOut}
            onPress={() => {
              void handleSignOutDevice();
            }}
          />
        </View>
      )}
    </View>
  );
}

export interface PdplConsentsCardProps {
  readonly profile: UserProfileResponse;
}

export function PdplConsentsCard({
  profile,
}: PdplConsentsCardProps): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const { showToast } = useToast();
  const updateProfileMutation = useUpdateAccountProfileMutation();

  const coreConsent = resolveConsentActive(profile.consents, "ACCOUNT_CORE");
  const alertConsent = resolveConsentActive(profile.consents, "ALERT_NOTIFICATIONS");
  const isAlertEnabled = Boolean(alertConsent?.active && alertConsent?.granted);

  const handleToggleAlertConsent = useCallback(
    async (nextValue: boolean) => {
      if (updateProfileMutation.isPending) return;
      void triggerFilterToggleHaptic();
      try {
        await updateProfileMutation.mutateAsync({
          consents: { ALERT_NOTIFICATIONS: nextValue },
        });
        showToast(
          nextValue
            ? "Đã bật đồng thuận thông báo cảnh báo rủi ro."
            : "Đã rút lại đồng thuận thông báo cảnh báo.",
          "success",
        );
      } catch (err) {
        void triggerErrorHaptic();
        showToast(
          err instanceof ApiError ? err.message : sanitizeClientError("", 500),
          "error",
        );
      }
    },
    [showToast, updateProfileMutation],
  );

  return (
    <View
      testID="s24-pdpl-consents-card"
      style={[
        styles.card,
        {
          backgroundColor: colors.surface.surface,
          borderColor: colors.border.default,
          borderRadius: radius.lg,
          padding: spacing[4],
          gap: spacing[3],
        },
      ]}
    >
      <View style={[styles.sectionTitleRow, { gap: spacing[2] }]}>
        <ShieldLockIcon size={18} color={colors.brand.accentInk} />
        <Text
          style={{
            color: colors.ink.primary,
            fontFamily: typography.fontFamily.sansPrimary,
            fontSize: typography.scale.sectionTitle.fontSize,
            lineHeight: typography.scale.sectionTitle.lineHeight,
            fontWeight: "700",
          }}
        >
          Đồng thuận dữ liệu PDPL (2 mục đích)
        </Text>
      </View>

      <View
        style={[
          styles.consentBox,
          {
            backgroundColor: colors.surface.surfaceMuted,
            borderColor: colors.border.default,
            borderRadius: radius.md,
            padding: spacing[3],
            gap: spacing["1_5"],
          },
        ]}
      >
        <View style={styles.consentHeaderRow}>
          <Text
            style={[
              styles.flexOne,
              {
                color: colors.ink.primary,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.label.fontSize,
                lineHeight: typography.scale.label.lineHeight,
                fontWeight: "700",
              },
            ]}
          >
            {PDPL_PURPOSES_VI.ACCOUNT_CORE.titleVi}
          </Text>
          <View
            testID="s24-consent-account-core-badge"
            style={[
              styles.statusChip,
              {
                backgroundColor: colors.risk.lowSoft,
                borderColor: colors.risk.low,
                borderRadius: radius.pill,
                paddingHorizontal: spacing[2],
                paddingVertical: 2,
              },
            ]}
          >
            <Text
              style={{
                color: colors.risk.low,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.caption.fontSize,
                fontWeight: "700",
              }}
            >
              Bắt buộc · Đang bật
            </Text>
          </View>
        </View>
        <Text
          style={{
            color: colors.ink.muted,
            fontFamily: typography.fontFamily.sansPrimary,
            fontSize: typography.scale.caption.fontSize,
            lineHeight: typography.scale.caption.lineHeight,
          }}
        >
          {PDPL_PURPOSES_VI.ACCOUNT_CORE.descriptionVi}
        </Text>
        <Text
          style={{
            color: colors.ink.subtle,
            fontFamily: typography.fontFamily.monoPrimary,
            fontSize: typography.scale.caption.fontSize,
          }}
        >
          {`Phiên bản: ${coreConsent?.policy_version ?? "2026.01"} · Ghi nhận: ${formatDateVi(coreConsent?.recorded_at)}`}
        </Text>
      </View>

      <View
        style={[
          styles.consentBox,
          {
            backgroundColor: colors.surface.surfaceMuted,
            borderColor: colors.border.default,
            borderRadius: radius.md,
            padding: spacing[3],
            gap: spacing["1_5"],
          },
        ]}
      >
        <View style={styles.consentHeaderRow}>
          <Text
            style={[
              styles.flexOne,
              {
                color: colors.ink.primary,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.label.fontSize,
                lineHeight: typography.scale.label.lineHeight,
                fontWeight: "700",
              },
            ]}
          >
            {PDPL_PURPOSES_VI.ALERT_NOTIFICATIONS.titleVi}
          </Text>
          <Switch
            testID="s24-consent-alert-switch"
            value={isAlertEnabled}
            disabled={updateProfileMutation.isPending}
            onValueChange={(next) => {
              void handleToggleAlertConsent(next);
            }}
            accessibilityLabel="Bật hoặc rút lại đồng thuận thông báo cảnh báo"
            trackColor={{
              false: colors.border.strong,
              true: colors.brand.primary,
            }}
          />
        </View>
        <Text
          style={{
            color: colors.ink.muted,
            fontFamily: typography.fontFamily.sansPrimary,
            fontSize: typography.scale.caption.fontSize,
            lineHeight: typography.scale.caption.lineHeight,
          }}
        >
          {PDPL_PURPOSES_VI.ALERT_NOTIFICATIONS.descriptionVi}
        </Text>
        <Text
          style={{
            color: colors.ink.subtle,
            fontFamily: typography.fontFamily.monoPrimary,
            fontSize: typography.scale.caption.fontSize,
          }}
        >
          {isAlertEnabled
            ? `Đang kích hoạt · Phiên bản ${alertConsent?.policy_version ?? "2026.01"}`
            : "Đã tắt · Không gửi thông báo đẩy"}
        </Text>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  flexOne: {
    flex: 1,
    minWidth: 0,
  },
  card: {
    borderWidth: 1,
    borderCurve: "continuous",
  },
  identityHeader: {
    flexDirection: "row",
    alignItems: "flex-start",
    justifyContent: "space-between",
    gap: 10,
  },
  pillBadge: {
    borderWidth: 1,
    borderCurve: "continuous",
  },
  metaGrid: {
    borderWidth: 1,
    borderCurve: "continuous",
  },
  metaRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    gap: 8,
  },
  inlineActions: {
    flexDirection: "row",
    alignItems: "center",
    flexWrap: "wrap",
  },
  sectionTitleRow: {
    flexDirection: "row",
    alignItems: "center",
  },
  consentBox: {
    borderWidth: 1,
    borderCurve: "continuous",
  },
  consentHeaderRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    gap: 10,
  },
  statusChip: {
    borderWidth: 1,
    borderCurve: "continuous",
  },
});
