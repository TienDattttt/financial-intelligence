import React, { useCallback, useState } from "react";
import { StyleSheet, Text, View } from "react-native";
import { useRouter, type Href } from "expo-router";

import { ApiError } from "@/api/client";
import {
  type SessionsListResponse,
  useChangePasswordMutation,
  useDeleteAccountMutation,
  useExportPdplDataMutation,
  useLogoutAllSessionsMutation,
  useRevokeSessionMutation,
} from "@/api/queries/account";
import { sanitizeClientError } from "@/api/sanitizer";
import { validatePasswordStrengthVi } from "@/auth/auth-validation";
import { sanitizeTextVi } from "@/compliance/legal";
import {
  Button,
  DestructiveConfirmDialog,
  EmptyState,
  ErrorRetry,
  FormField,
  SkeletonShimmer,
  useToast,
} from "@/components";
import { useTheme } from "@/theme/theme-context";
import { TABULAR_NUMS_STYLE } from "@/utils/format-vn";
import {
  triggerDestructiveWarningHaptic,
  triggerErrorHaptic,
  triggerPrimaryActionHaptic,
} from "@/utils/haptics";
import { exportPdplJsonFile } from "./pdpl-export-file";
import { formatTimestampVi } from "./profile-parts";

export interface ActiveSessionsCardProps {
  readonly data: SessionsListResponse | undefined;
  readonly isLoading: boolean;
  readonly isError: boolean;
  readonly errorMessage?: string;
  readonly onRetry: () => void;
}

export function ActiveSessionsCard({
  data,
  isLoading,
  isError,
  errorMessage,
  onRetry,
}: ActiveSessionsCardProps): React.ReactElement {
  const router = useRouter();
  const { colors, radius, spacing, typography } = useTheme();
  const { showToast } = useToast();
  const revokeMutation = useRevokeSessionMutation();
  const logoutAllMutation = useLogoutAllSessionsMutation();
  const [revokingId, setRevokingId] = useState<string | null>(null);
  const [pendingRevokeSession, setPendingRevokeSession] = useState<{
    readonly sessionId: string;
    readonly deviceLabel: string;
  } | null>(null);
  const [revokeDialogError, setRevokeDialogError] = useState<string | null>(null);
  const [logoutAllConfirmVisible, setLogoutAllConfirmVisible] = useState(false);
  const [logoutAllError, setLogoutAllError] = useState<string | null>(null);

  const sessions = data?.sessions ?? [];

  const handleConfirmRevokeSession = useCallback(async () => {
    if (!pendingRevokeSession || revokeMutation.isPending) return;
    const { sessionId } = pendingRevokeSession;
    setRevokingId(sessionId);
    setRevokeDialogError(null);
    void triggerDestructiveWarningHaptic();
    try {
      await revokeMutation.mutateAsync(sessionId);
      setPendingRevokeSession(null);
      showToast("Đã thu hồi phiên đăng nhập trên thiết bị.", "success");
    } catch (err) {
      void triggerErrorHaptic();
      const msg =
        err instanceof ApiError
          ? err.message
          : sanitizeClientError(err instanceof Error ? err.message : "", 0);
      setRevokeDialogError(msg);
      showToast(msg, "error");
    } finally {
      setRevokingId(null);
    }
  }, [pendingRevokeSession, revokeMutation, showToast]);

  const handleConfirmLogoutAll = useCallback(async () => {
    if (logoutAllMutation.isPending) return;
    setLogoutAllError(null);
    void triggerDestructiveWarningHaptic();
    try {
      const res = await logoutAllMutation.mutateAsync();
      setLogoutAllConfirmVisible(false);
      showToast(
        sanitizeTextVi(res.message, "Đã đăng xuất tất cả thiết bị."),
        "info",
      );
      router.replace("/(tabs)" as Href);
    } catch (err) {
      void triggerErrorHaptic();
      const msg =
        err instanceof ApiError
          ? err.message
          : sanitizeClientError(err instanceof Error ? err.message : "", 0);
      setLogoutAllError(msg);
      showToast(msg, "error");
    }
  }, [logoutAllMutation, router, showToast]);

  return (
    <View
      testID="s24-sessions-card"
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
      <Text
        style={{
          color: colors.ink.primary,
          fontFamily: typography.fontFamily.sansPrimary,
          fontSize: typography.scale.sectionTitle.fontSize,
          lineHeight: typography.scale.sectionTitle.lineHeight,
          fontWeight: "700",
        }}
      >
        Phiên đăng nhập & Thiết bị
      </Text>

      {isLoading ? (
        <View style={{ gap: spacing[2] }}>
          <SkeletonShimmer height={64} />
          <SkeletonShimmer height={64} />
        </View>
      ) : isError ? (
        <ErrorRetry
          message={errorMessage ?? "Không tải được danh sách phiên."}
          onRetry={onRetry}
        />
      ) : sessions.length === 0 ? (
        <EmptyState
          title="Chưa có phiên hoạt động"
          description="Phiên đăng nhập hợp lệ trên thiết bị sẽ hiển thị tại đây."
        />
      ) : (
        <View style={{ gap: spacing[2] }}>
          {sessions.map((item) => (
            <View
              key={item.session_id}
              testID={`s24-session-row-${item.session_id}`}
              style={[
                styles.sessionBox,
                {
                  backgroundColor: colors.surface.surfaceMuted,
                  borderColor: colors.border.default,
                  borderRadius: radius.md,
                  padding: spacing[3],
                  gap: spacing["1_5"],
                },
              ]}
            >
              <View style={styles.sessionTopRow}>
                <Text
                  style={[
                    styles.flexOne,
                    {
                      color: colors.ink.primary,
                      fontFamily: typography.fontFamily.sansPrimary,
                      fontSize: typography.scale.bodyCompact.fontSize,
                      fontWeight: "700",
                    },
                  ]}
                >
                  {sanitizeTextVi(item.device_label, "Thiết bị di động")}
                </Text>

                {item.is_current ? (
                  <View
                    style={[
                      styles.currentPill,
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
                      Phiên hiện tại
                    </Text>
                  </View>
                ) : (
                  <Button
                    testID={`s24-revoke-session-${item.session_id}`}
                    title="Thu hồi"
                    variant="destructive"
                    size="sm"
                    loading={revokingId === item.session_id}
                    onPress={() => {
                      setRevokeDialogError(null);
                      setPendingRevokeSession({
                        sessionId: item.session_id,
                        deviceLabel: sanitizeTextVi(item.device_label, "Thiết bị di động"),
                      });
                    }}
                  />
                )}
              </View>

              <Text
                style={[
                  TABULAR_NUMS_STYLE,
                  {
                    color: colors.ink.muted,
                    fontFamily: typography.fontFamily.monoPrimary,
                    fontSize: typography.scale.caption.fontSize,
                  },
                ]}
              >
                {`Hoạt động gần nhất: ${formatTimestampVi(item.last_seen_at)}`}
              </Text>
              <Text
                style={[
                  TABULAR_NUMS_STYLE,
                  {
                    color: colors.ink.subtle,
                    fontFamily: typography.fontFamily.monoPrimary,
                    fontSize: typography.scale.caption.fontSize,
                  },
                ]}
              >
                {`Hết hạn: ${formatTimestampVi(item.expires_at)}`}
              </Text>
            </View>
          ))}

          <Button
            testID="s24-logout-all-btn"
            title="Đăng xuất tất cả thiết bị"
            variant="secondary"
            loading={logoutAllMutation.isPending}
            onPress={() => {
              setLogoutAllError(null);
              setLogoutAllConfirmVisible(true);
            }}
          />
        </View>
      )}

      <DestructiveConfirmDialog
        testID="s24-revoke-session-dialog"
        visible={pendingRevokeSession !== null}
        title="Thu hồi phiên đăng nhập?"
        description={
          pendingRevokeSession
            ? `Thiết bị "${pendingRevokeSession.deviceLabel}" sẽ bị đăng xuất ngay lập tức và cần đăng nhập lại để tiếp tục sử dụng.`
            : ""
        }
        confirmLabel="Thu hồi phiên"
        loading={revokeMutation.isPending}
        errorMessage={revokeDialogError}
        onCancel={() => {
          if (!revokeMutation.isPending) {
            setPendingRevokeSession(null);
            setRevokeDialogError(null);
          }
        }}
        onConfirm={() => {
          void handleConfirmRevokeSession();
        }}
      />

      <DestructiveConfirmDialog
        testID="s24-logout-all-dialog"
        visible={logoutAllConfirmVisible}
        title="Đăng xuất tất cả thiết bị?"
        description="Thao tác này thu hồi mọi phiên đang hoạt động trên điện thoại và trình duyệt, đồng thời đăng xuất khỏi thiết bị hiện tại."
        confirmLabel="Đăng xuất tất cả"
        loading={logoutAllMutation.isPending}
        errorMessage={logoutAllError}
        onCancel={() => {
          if (!logoutAllMutation.isPending) {
            setLogoutAllConfirmVisible(false);
            setLogoutAllError(null);
          }
        }}
        onConfirm={() => {
          void handleConfirmLogoutAll();
        }}
      />
    </View>
  );
}

export function PasswordChangeCard({
  hasPassword = true,
}: {
  readonly hasPassword?: boolean;
} = {}): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const { showToast } = useToast();
  const changePasswordMutation = useChangePasswordMutation();

  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [formError, setFormError] = useState<string | null>(null);

  const handleChangePassword = useCallback(async () => {
    if (changePasswordMutation.isPending) return;
    if (hasPassword && !currentPassword) {
      void triggerErrorHaptic();
      setFormError("Vui lòng nhập mật khẩu hiện tại.");
      return;
    }
    const strengthErr = validatePasswordStrengthVi(newPassword);
    if (strengthErr) {
      void triggerErrorHaptic();
      setFormError(strengthErr);
      return;
    }
    if (newPassword !== confirmPassword) {
      void triggerErrorHaptic();
      setFormError("Mật khẩu mới nhập lại chưa khớp.");
      return;
    }

    setFormError(null);
    try {
      const res = await changePasswordMutation.mutateAsync({
        current_password: hasPassword ? currentPassword : "",
        new_password: newPassword,
      });
      setCurrentPassword("");
      setNewPassword("");
      setConfirmPassword("");
      void triggerPrimaryActionHaptic();
      showToast(
        sanitizeTextVi(
          res.message,
          hasPassword ? "Đổi mật khẩu thành công." : "Thiết lập mật khẩu thành công.",
        ),
        "success",
      );
    } catch (err) {
      void triggerErrorHaptic();
      setFormError(
        err instanceof ApiError
          ? err.message
          : sanitizeClientError(err instanceof Error ? err.message : "", 0),
      );
    }
  }, [changePasswordMutation, confirmPassword, currentPassword, hasPassword, newPassword, showToast]);

  return (
    <View
      testID="s24-password-card"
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
      <Text
        style={{
          color: colors.ink.primary,
          fontFamily: typography.fontFamily.sansPrimary,
          fontSize: typography.scale.sectionTitle.fontSize,
          lineHeight: typography.scale.sectionTitle.lineHeight,
          fontWeight: "700",
        }}
      >
        {hasPassword ? "Bảo mật & Đổi mật khẩu" : "Thiết lập mật khẩu đăng nhập"}
      </Text>

      {!hasPassword ? (
        <Text
          style={{
            color: colors.ink.muted,
            fontFamily: typography.fontFamily.sansPrimary,
            fontSize: typography.scale.caption.fontSize,
            lineHeight: typography.scale.caption.lineHeight,
          }}
        >
          Tài khoản đăng nhập qua Google chưa có mật khẩu riêng. Bạn có thể thiết lập mật khẩu mới để đăng nhập song song bằng email.
        </Text>
      ) : (
        <FormField
          testID="s24-current-password-input"
          label="Mật khẩu hiện tại"
          variant="password"
          value={currentPassword}
          onChangeText={(next) => {
            setCurrentPassword(next);
            if (formError) setFormError(null);
          }}
          placeholder="••••••••••••"
        />
      )}
      <FormField
        testID="s24-new-password-input"
        label="Mật khẩu mới (tối thiểu 12 ký tự)"
        variant="password"
        value={newPassword}
        onChangeText={(next) => {
          setNewPassword(next);
          if (formError) setFormError(null);
        }}
        placeholder="Kết hợp chữ cái và chữ số/ký tự đặc biệt"
      />
      <FormField
        testID="s24-confirm-new-password-input"
        label="Xác nhận mật khẩu mới"
        variant="password"
        value={confirmPassword}
        onChangeText={(next) => {
          setConfirmPassword(next);
          if (formError) setFormError(null);
        }}
        placeholder="Nhập lại mật khẩu mới"
        errorText={formError}
      />

      <Button
        testID="s24-change-password-btn"
        title="Cập nhật mật khẩu"
        variant="secondary"
        loading={changePasswordMutation.isPending}
        onPress={() => {
          void handleChangePassword();
        }}
      />
    </View>
  );
}

export function PdplExportAndDeletionCard({
  hasPassword = true,
  accountEmail = "",
}: {
  readonly hasPassword?: boolean;
  readonly accountEmail?: string;
} = {}): React.ReactElement {
  const router = useRouter();
  const { colors, radius, spacing, typography } = useTheme();
  const { showToast } = useToast();
  const exportMutation = useExportPdplDataMutation();
  const deleteAccountMutation = useDeleteAccountMutation();

  const [deleteModalVisible, setDeleteModalVisible] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);

  const handleExportPdpl = useCallback(async () => {
    if (exportMutation.isPending) return;
    try {
      const payload = await exportMutation.mutateAsync();
      const outcome = await exportPdplJsonFile(payload);
      void triggerPrimaryActionHaptic();
      showToast(
        outcome.status === "downloaded"
          ? "Đã tải xuống bản sao dữ liệu cá nhân (JSON)."
          : "Đã xuất bản sao dữ liệu cá nhân (JSON).",
        "success",
      );
    } catch (err) {
      void triggerErrorHaptic();
      const message =
        err instanceof ApiError
          ? err.message
          : sanitizeClientError(err instanceof Error ? err.message : "", 0);
      showToast(message, "error");
    }
  }, [exportMutation, showToast]);

  const handleDeleteConfirm = useCallback(
    async (credential?: string) => {
      if (!credential || deleteAccountMutation.isPending) return;
      setDeleteError(null);
      try {
        if (hasPassword) {
          await deleteAccountMutation.mutateAsync(credential);
        } else {
          if (
            accountEmail &&
            credential.trim().toLowerCase() !== accountEmail.trim().toLowerCase()
          ) {
            setDeleteError("Vui lòng nhập chính xác địa chỉ email tài khoản để xác nhận xóa.");
            return;
          }
          await deleteAccountMutation.mutateAsync({ confirmEmail: credential.trim() });
        }
        setDeleteModalVisible(false);
        showToast("Tài khoản và dữ liệu cục bộ đã được xóa hoàn toàn.", "info");
        router.replace("/(tabs)" as Href);
      } catch (err) {
        void triggerErrorHaptic();
        setDeleteError(
          err instanceof ApiError
            ? err.message
            : sanitizeClientError(err instanceof Error ? err.message : "", 0),
        );
      }
    },
    [accountEmail, deleteAccountMutation, hasPassword, router, showToast],
  );

  return (
    <View
      testID="s24-pdpl-actions-card"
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
      <View style={{ gap: spacing[1] }}>
        <Text
          style={{
            color: colors.ink.primary,
            fontFamily: typography.fontFamily.sansPrimary,
            fontSize: typography.scale.sectionTitle.fontSize,
            lineHeight: typography.scale.sectionTitle.lineHeight,
            fontWeight: "700",
          }}
        >
          Quyền dữ liệu cá nhân & Xóa tài khoản
        </Text>
        <Text
          style={{
            color: colors.ink.muted,
            fontFamily: typography.fontFamily.sansPrimary,
            fontSize: typography.scale.caption.fontSize,
            lineHeight: typography.scale.caption.lineHeight,
          }}
        >
          Theo Luật Bảo vệ dữ liệu cá nhân 91/2025/QH15, bạn có quyền tải bản sao dữ liệu JSON (tối đa 5 lần/giờ) hoặc xóa vĩnh viễn tài khoản khỏi hệ thống.
        </Text>
      </View>

      <Button
        testID="s24-pdpl-export-btn"
        title="Xuất dữ liệu cá nhân (JSON)"
        variant="secondary"
        loading={exportMutation.isPending}
        onPress={() => {
          void handleExportPdpl();
        }}
      />

      <View
        style={[
          styles.dangerZone,
          {
            backgroundColor: colors.risk.highSoft,
            borderColor: colors.risk.high,
            borderRadius: radius.md,
            padding: spacing[3],
            gap: spacing[2],
          },
        ]}
      >
        <Text
          style={{
            color: colors.risk.high,
            fontFamily: typography.fontFamily.sansPrimary,
            fontSize: typography.scale.label.fontSize,
            fontWeight: "700",
          }}
        >
          Vùng thao tác không thể hoàn tác
        </Text>
        <Text
          style={{
            color: colors.ink.primary,
            fontFamily: typography.fontFamily.sansPrimary,
            fontSize: typography.scale.caption.fontSize,
            lineHeight: typography.scale.caption.lineHeight,
          }}
        >
          Xóa vĩnh viễn hồ sơ, danh sách theo dõi, ghi chú, cảnh báo và toàn bộ bộ nhớ đệm riêng tư trên thiết bị.
        </Text>
        <Button
          testID="s24-delete-account-btn"
          title="Xóa vĩnh viễn tài khoản"
          variant="destructive"
          onPress={() => {
            setDeleteError(null);
            setDeleteModalVisible(true);
          }}
        />
      </View>

      <DestructiveConfirmDialog
        testID="s24-delete-dialog"
        visible={deleteModalVisible}
        title="Xóa vĩnh viễn tài khoản"
        description="Thao tác này xóa toàn bộ dữ liệu cá nhân, danh sách theo dõi, ghi chú phân tích và đăng xuất khỏi mọi thiết bị ngay lập tức. Không thể khôi phục sau khi xác nhận."
        stepOneActionLabel="Tôi hiểu rủi ro, tiếp tục"
        confirmLabel="Xóa tài khoản vĩnh viễn"
        requirePassword
        passwordLabel={
          hasPassword
            ? "Nhập mật khẩu hiện tại để xác thực"
            : `Nhập chính xác email (${accountEmail}) để xác nhận xóa`
        }
        loading={deleteAccountMutation.isPending}
        errorMessage={deleteError}
        onCancel={() => {
          if (!deleteAccountMutation.isPending) {
            setDeleteModalVisible(false);
            setDeleteError(null);
          }
        }}
        onConfirm={handleDeleteConfirm}
      />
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
  sessionBox: {
    borderWidth: 1,
    borderCurve: "continuous",
  },
  sessionTopRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    gap: 8,
  },
  currentPill: {
    borderWidth: 1,
    borderCurve: "continuous",
  },
  dangerZone: {
    borderWidth: 1,
    borderCurve: "continuous",
  },
});
