import React, { useCallback, useState } from "react";
import { Linking, Pressable, StyleSheet, Text, View } from "react-native";

import {
  type AuditLogsPageResponse,
  type MyQuotaResponse,
} from "@/api/queries/account";
import {
  formatAuditActionLabelVi,
  formatAuditOutcomeLabelVi,
} from "@/compliance/audit-labels";
import { sanitizeTextVi } from "@/compliance/legal";
import {
  Button,
  ChevronRightIcon,
  EmptyState,
  ErrorRetry,
  SkeletonShimmer,
  useToast,
} from "@/components";
import { useTheme } from "@/theme/theme-context";
import { TABULAR_NUMS_STYLE, formatDateVi, formatIntegerVi } from "@/utils/format-vn";
import { buildPublicWebUrl, formatTimestampVi } from "./profile-parts";

const QUOTA_METER_LABELS_VI: Readonly<Record<string, string>> = {
  xlsx_export: "Xuất báo cáo & biểu mẫu Excel",
  api_call: "Truy vấn dữ liệu API trong ngày",
  pdpl_export: "Xuất dữ liệu cá nhân (JSON)",
  private_credit_parse: "Phân tích hồ sơ DN chưa niêm yết",
  private_credit_score: "Chấm điểm DN chưa niêm yết",
  stress_test: "Mô phỏng kịch bản sốc vĩ mô",
};

function formatQuotaMeterLabelVi(meter: string): string {
  const mapped = QUOTA_METER_LABELS_VI[meter] ?? QUOTA_METER_LABELS_VI[meter.toLowerCase()];
  if (mapped) return mapped;
  if (!meter || /^[a-z0-9_]+$/i.test(meter)) {
    return "Hạn mức sử dụng tài khoản";
  }
  return sanitizeTextVi(meter, "Hạn mức sử dụng tài khoản");
}

function formatAuditActionVi(action: string): string {
  return formatAuditActionLabelVi(action, "Thao tác tài khoản");
}

function formatAuditOutcomeVi(outcome: string): string {
  return formatAuditOutcomeLabelVi(outcome, "Không xác định");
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
            const meterLabel = formatQuotaMeterLabelVi(meter.meter);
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
  const [showAll, setShowAll] = useState(false);
  const items = data?.items ?? [];
  const visibleItems = showAll ? items : items.slice(0, 8);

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
          Nhật ký hoạt động gần đây
        </Text>
        {items.length > 0 ? (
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
            {`${formatIntegerVi(items.length)} mục`}
          </Text>
        ) : null}
      </View>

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
          <View
            style={[
              styles.groupedList,
              {
                backgroundColor: colors.surface.surfaceMuted,
                borderColor: colors.border.default,
                borderRadius: radius.md,
              },
            ]}
          >
            {visibleItems.map((item, idx) => {
              const isSuccess = item.outcome.toUpperCase() === "SUCCESS";
              const isLast = idx === visibleItems.length - 1;
              return (
                <View
                  key={item.audit_id}
                  testID={`s24-activity-row-${item.audit_id}`}
                  style={{
                    paddingHorizontal: spacing[3],
                    paddingVertical: spacing["2_5"],
                    gap: 3,
                    borderBottomWidth: isLast ? 0 : StyleSheet.hairlineWidth,
                    borderBottomColor: colors.border.default,
                  }}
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

          {items.length > 8 ? (
            <Button
              testID="s24-activity-toggle-all"
              title={showAll ? "Thu gọn" : `Xem tất cả (${items.length})`}
              variant="secondary"
              size="sm"
              onPress={() => setShowAll((prev) => !prev)}
            />
          ) : null}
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
              borderBottomWidth: idx === links.length - 1 ? 0 : StyleSheet.hairlineWidth,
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
  groupedList: {
    borderWidth: 1,
    borderCurve: "continuous",
    overflow: "hidden",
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
