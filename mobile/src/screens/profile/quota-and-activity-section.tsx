import React, { useCallback } from "react";
import { Linking, Pressable, StyleSheet, Text, View } from "react-native";

import {
  type AuditLogsPageResponse,
  type MyQuotaResponse,
} from "@/api/queries/account";
import { sanitizeTextVi } from "@/compliance/legal";
import {
  ChevronRightIcon,
  EmptyState,
  ErrorRetry,
  SkeletonShimmer,
  useToast,
} from "@/components";
import { useTheme } from "@/theme/theme-context";
import { TABULAR_NUMS_STYLE, formatDateVi, formatIntegerVi } from "@/utils/format-vn";
import { buildPublicWebUrl, formatTimestampVi } from "./profile-parts";

const QUOTA_METER_LABELS_VI: Record<"xlsx_export" | "api_call", string> = {
  xlsx_export: "Xuất báo cáo & biểu mẫu Excel",
  api_call: "Truy vấn dữ liệu API trong ngày",
};

const AUDIT_ACTION_LABELS_VI: Record<string, string> = {
  AUTH_REGISTER: "Đăng ký tài khoản mới",
  AUTH_REGISTER_RATE_LIMITED: "Đăng ký bị giới hạn tần suất",
  AUTH_REGISTER_CONFLICT: "Đăng ký trùng email đã tồn tại",
  AUTH_LOGIN: "Đăng nhập phiên Web",
  AUTH_LOGIN_SUCCESS: "Đăng nhập phiên Web thành công",
  AUTH_LOGIN_FAILED: "Đăng nhập thất bại",
  AUTH_LOGIN_LOCKED: "Tài khoản tạm khóa do đăng nhập sai",
  AUTH_LOGIN_RATE_LIMITED: "Đăng nhập bị giới hạn tần suất",
  AUTH_MOBILE_LOGIN: "Đăng nhập ứng dụng di động",
  AUTH_MOBILE_LOGIN_SUCCESS: "Đăng nhập ứng dụng di động thành công",
  AUTH_MOBILE_REFRESH: "Gia hạn phiên di động",
  AUTH_MOBILE_TOKEN_REUSE_REVOKED: "Thu hồi phiên do tái sử dụng token",
  AUTH_LOGOUT: "Đăng xuất thiết bị",
  AUTH_LOGOUT_ALL: "Đăng xuất tất cả thiết bị",
  AUTH_SESSION_REVOKED: "Thu hồi phiên đăng nhập",
  AUTH_PASSWORD_CHANGE: "Đổi mật khẩu tài khoản",
  AUTH_PASSWORD_RESET_REQUEST: "Yêu cầu đặt lại mật khẩu",
  AUTH_PASSWORD_RESET_RATE_LIMITED: "Đặt lại mật khẩu bị giới hạn tần suất",
  AUTH_PASSWORD_RESET_CONFIRM: "Xác nhận đặt lại mật khẩu",
  AUTH_PROFILE_UPDATED: "Cập nhật hồ sơ tài khoản",
  AUTH_CONSENT_UPDATED: "Cập nhật đồng thuận PDPL",
  AUTH_ACCOUNT_DELETE_DENIED: "Từ chối xóa tài khoản",
  AUTH_ACCOUNT_DELETED: "Xóa tài khoản & ẩn danh dữ liệu",
  PDPL_DATA_EXPORT: "Xuất dữ liệu cá nhân PDPL (JSON)",
  PRIVATE_CREDIT_SCORE: "Chấm điểm doanh nghiệp chưa niêm yết",
  PRIVATE_CREDIT_DOSSIER_PARSED: "Phân tích hồ sơ BCTC chưa niêm yết",
  PRIVATE_CREDIT_DOSSIER_DELETED: "Xóa hồ sơ doanh nghiệp chưa niêm yết",
  WORKSPACE_WATCHLIST_CREATE: "Tạo danh sách theo dõi",
  WORKSPACE_WATCHLIST_RENAME: "Đổi tên danh sách theo dõi",
  WORKSPACE_WATCHLIST_DELETE: "Xóa danh sách theo dõi",
  WORKSPACE_WATCHLIST_ITEM_ADD: "Thêm mã vào danh sách theo dõi",
  WORKSPACE_WATCHLIST_ITEM_REMOVE: "Xóa mã khỏi danh sách theo dõi",
  WORKSPACE_WATCHLIST_IMPORT: "Đồng bộ danh sách theo dõi từ thiết bị",
  WORKSPACE_NOTE_CREATE: "Tạo ghi chú phân tích",
  WORKSPACE_NOTE_UPDATE: "Cập nhật ghi chú phân tích",
  WORKSPACE_NOTE_DELETE: "Xóa ghi chú phân tích",
  WORKSPACE_SAVED_SCREEN_UPSERT: "Lưu bộ lọc sàng lọc",
  WORKSPACE_SAVED_SCREEN_DELETE: "Xóa bộ lọc sàng lọc",
  ALERT_SUBSCRIPTION_UPDATED: "Cập nhật cấu hình kênh cảnh báo",
  ALERT_PUSH_DEVICE_REGISTERED: "Đăng ký thiết bị nhận thông báo đẩy",
  ALERT_PUSH_DEVICE_DEACTIVATED: "Gỡ thiết bị nhận thông báo đẩy",
  HITL_FEEDBACK_SUBMITTED: "Gửi phản hồi chuyên gia (HITL)",
};

const AUDIT_OUTCOME_LABELS_VI: Record<string, string> = {
  SUCCESS: "Thành công",
  DENIED: "Bị từ chối",
  FAILURE: "Thất bại",
  FAILED: "Thất bại",
  BLOCKED: "Bị chặn",
  RATE_LIMITED: "Giới hạn tần suất",
};

function formatAuditActionVi(action: string): string {
  const mapped = AUDIT_ACTION_LABELS_VI[action];
  if (mapped) return mapped;
  return sanitizeTextVi(action.replace(/_/g, " "), "Thao tác tài khoản");
}

function formatAuditOutcomeVi(outcome: string): string {
  const normalized = outcome.trim().toUpperCase();
  return AUDIT_OUTCOME_LABELS_VI[normalized] ?? sanitizeTextVi(outcome, "Không xác định");
}

export interface QuotaUsageCardProps {
  readonly data: MyQuotaResponse | undefined;
  readonly isLoading: boolean;
  readonly isError: boolean;
  readonly errorMessage?: string;
  readonly onRetry: () => void;
}

export function QuotaUsageCard({
  data,
  isLoading,
  isError,
  errorMessage,
  onRetry,
}: QuotaUsageCardProps): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();

  return (
    <View
      testID="s24-quota-card"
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
      <View style={styles.metaRow}>
        <Text
          style={{
            color: colors.ink.primary,
            fontFamily: typography.fontFamily.sansPrimary,
            fontSize: typography.scale.sectionTitle.fontSize,
            lineHeight: typography.scale.sectionTitle.lineHeight,
            fontWeight: "700",
          }}
        >
          Hạn mức sử dụng hằng ngày
        </Text>
        {data?.quota_date ? (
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
            {formatDateVi(data.quota_date)}
          </Text>
        ) : null}
      </View>

      {isLoading ? (
        <View style={{ gap: spacing[2] }}>
          <SkeletonShimmer height={44} />
          <SkeletonShimmer height={44} />
        </View>
      ) : isError ? (
        <ErrorRetry
          message={errorMessage ?? "Không tải được hạn mức sử dụng."}
          onRetry={onRetry}
        />
      ) : !data || data.meters.length === 0 ? (
        <EmptyState
          title="Chưa có dữ liệu hạn mức"
          description="Hệ thống sẽ hiển thị mức sử dụng khi bạn thực hiện truy vấn hoặc xuất tệp."
        />
      ) : (
        <View style={{ gap: spacing[2] }}>
          {data.meters.map((meter) => {
            const hasLimit =
              !meter.unlimited &&
              typeof meter.limit === "number" &&
              meter.limit > 0;
            const ratio = hasLimit
              ? Math.min(1, Math.max(0, meter.used / (meter.limit as number)))
              : 0;
            const meterLabel = QUOTA_METER_LABELS_VI[meter.meter] ?? meter.meter;
            const counterText = meter.unlimited
              ? `${formatIntegerVi(meter.used)} · Không giới hạn`
              : `${formatIntegerVi(meter.used)}/${formatIntegerVi(meter.limit ?? 0)}`;

            return (
              <View
                key={meter.meter}
                testID={`s24-quota-meter-${meter.meter}`}
                style={[
                  styles.itemBox,
                  {
                    backgroundColor: colors.surface.surfaceMuted,
                    borderColor: colors.border.default,
                    borderRadius: radius.md,
                    padding: spacing[3],
                    gap: spacing["1_5"],
                  },
                ]}
              >
                <View style={styles.metaRow}>
                  <Text
                    style={[
                      styles.flexOne,
                      {
                        color: colors.ink.primary,
                        fontFamily: typography.fontFamily.sansPrimary,
                        fontSize: typography.scale.bodyCompact.fontSize,
                        fontWeight: "600",
                      },
                    ]}
                  >
                    {meterLabel}
                  </Text>
                  <Text
                    style={[
                      TABULAR_NUMS_STYLE,
                      {
                        color: colors.brand.accentInk,
                        fontFamily: typography.fontFamily.monoPrimary,
                        fontSize: typography.scale.label.fontSize,
                        fontWeight: "700",
                      },
                    ]}
                  >
                    {counterText}
                  </Text>
                </View>

                {hasLimit ? (
                  <View
                    style={[
                      styles.progressTrack,
                      {
                        backgroundColor: colors.border.default,
                        borderRadius: radius.pill,
                      },
                    ]}
                  >
                    <View
                      style={[
                        styles.progressFill,
                        {
                          width: `${Math.round(ratio * 100)}%`,
                          backgroundColor:
                            ratio >= 0.9 ? colors.risk.high : colors.brand.primary,
                          borderRadius: radius.pill,
                        },
                      ]}
                    />
                  </View>
                ) : null}
              </View>
            );
          })}

          <Text
            style={{
              color: colors.ink.subtle,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.caption.fontSize,
            }}
          >
            {`Làm mới lúc: ${formatTimestampVi(data.reset_at)} (${data.timezone})`}
          </Text>
        </View>
      )}
    </View>
  );
}

export interface RecentActivityCardProps {
  readonly data: AuditLogsPageResponse | undefined;
  readonly isLoading: boolean;
  readonly isError: boolean;
  readonly errorMessage?: string;
  readonly onRetry: () => void;
}

export function RecentActivityCard({
  data,
  isLoading,
  isError,
  errorMessage,
  onRetry,
}: RecentActivityCardProps): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const items = data?.items ?? [];

  return (
    <View
      testID="s24-activity-card"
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
        Nhật ký hoạt động gần đây
      </Text>

      {isLoading ? (
        <View style={{ gap: spacing[2] }}>
          <SkeletonShimmer height={48} />
          <SkeletonShimmer height={48} />
        </View>
      ) : isError ? (
        <ErrorRetry
          message={errorMessage ?? "Không tải được nhật ký hoạt động."}
          onRetry={onRetry}
        />
      ) : items.length === 0 ? (
        <EmptyState
          title="Chưa có hoạt động nào được ghi nhận"
          description="Các sự kiện đăng nhập, đổi mật khẩu và xuất dữ liệu PDPL sẽ hiển thị tại đây."
        />
      ) : (
        <View style={{ gap: spacing[2] }}>
          {items.slice(0, 8).map((item) => {
            const isSuccess = item.outcome.toUpperCase() === "SUCCESS";
            return (
              <View
                key={item.audit_id}
                testID={`s24-activity-row-${item.audit_id}`}
                style={[
                  styles.itemBox,
                  {
                    backgroundColor: colors.surface.surfaceMuted,
                    borderColor: colors.border.default,
                    borderRadius: radius.md,
                    padding: spacing[3],
                    gap: 4,
                  },
                ]}
              >
                <View style={styles.metaRow}>
                  <Text
                    style={[
                      styles.flexOne,
                      {
                        color: colors.ink.primary,
                        fontFamily: typography.fontFamily.sansPrimary,
                        fontSize: typography.scale.bodyCompact.fontSize,
                        fontWeight: "600",
                      },
                    ]}
                  >
                    {formatAuditActionVi(item.action)}
                  </Text>
                  <Text
                    style={{
                      color: isSuccess ? colors.risk.low : colors.risk.high,
                      fontFamily: typography.fontFamily.monoPrimary,
                      fontSize: typography.scale.caption.fontSize,
                      fontWeight: "700",
                    }}
                  >
                    {formatAuditOutcomeVi(item.outcome)}
                  </Text>
                </View>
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
                  {formatTimestampVi(item.created_at)}
                </Text>
              </View>
            );
          })}
        </View>
      )}
    </View>
  );
}

export function PublicLegalLinksCard(): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const { showToast } = useToast();

  const handleOpenLink = useCallback(
    async (path: "/privacy" | "/account-deletion") => {
      const targetUrl = buildPublicWebUrl(path);
      try {
        await Linking.openURL(targetUrl);
      } catch {
        showToast("Không thể mở liên kết trình duyệt trên thiết bị này.", "error");
      }
    },
    [showToast],
  );

  const links: readonly {
    readonly testID: string;
    readonly path: "/privacy" | "/account-deletion";
    readonly title: string;
    readonly subtitle: string;
  }[] = [
    {
      testID: "s24-link-privacy",
      path: "/privacy",
      title: "Chính sách bảo mật & Quyền PDPL",
      subtitle: "Xem điều khoản xử lý dữ liệu cá nhân công khai trên cổng Web FinIntel.",
    },
    {
      testID: "s24-link-account-deletion",
      path: "/account-deletion",
      title: "Hướng dẫn xóa tài khoản & dữ liệu",
      subtitle: "Quy trình xóa tài khoản và thời hạn xử lý theo Luật 91/2025/QH15.",
    },
  ];

  return (
    <View
      testID="s24-legal-links-card"
      style={[
        styles.card,
        {
          backgroundColor: colors.surface.surface,
          borderColor: colors.border.default,
          borderRadius: radius.lg,
          overflow: "hidden",
        },
      ]}
    >
      {links.map((item, idx) => (
        <Pressable
          key={item.path}
          testID={item.testID}
          onPress={() => {
            void handleOpenLink(item.path);
          }}
          accessibilityRole="link"
          accessibilityLabel={item.title}
          style={({ pressed }) => [
            styles.linkRow,
            {
              paddingHorizontal: spacing[4],
              paddingVertical: spacing[3],
              gap: spacing[2],
              borderBottomWidth: idx === links.length - 1 ? 0 : 1,
              borderBottomColor: colors.border.default,
              backgroundColor: pressed
                ? colors.surface.surfaceHover
                : colors.surface.surface,
            },
          ]}
        >
          <View style={styles.flexOne}>
            <Text
              style={{
                color: colors.ink.primary,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.bodyCompact.fontSize,
                fontWeight: "600",
              }}
            >
              {item.title}
            </Text>
            <Text
              style={{
                color: colors.ink.muted,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.caption.fontSize,
                marginTop: 2,
              }}
            >
              {item.subtitle}
            </Text>
          </View>
          <ChevronRightIcon size={18} color={colors.ink.subtle} />
        </Pressable>
      ))}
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
  metaRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    gap: 8,
  },
  itemBox: {
    borderWidth: 1,
    borderCurve: "continuous",
  },
  progressTrack: {
    height: 6,
    overflow: "hidden",
    width: "100%",
  },
  progressFill: {
    height: "100%",
  },
  linkRow: {
    minHeight: 58,
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
  },
});
